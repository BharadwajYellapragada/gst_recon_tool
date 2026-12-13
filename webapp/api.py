"""
Python <-> JS bridge for the pywebview frontend. Every method here is callable
from JS as `pywebview.api.<method_name>(...)`, returns a JSON-serializable
dict, and is a thin wrapper around the existing app.* business-logic modules
(db, security, licensing, parsers, service) -- none of which are modified by
this file. Covers activation/PIN unlock, client CRUD, upload + conflict
resolution, the sidebar's merged upload-history list, and reconciliation
report generation/listing.

Threading note: pywebview invokes js_api methods on a worker thread that can
differ CALL TO CALL (confirmed empirically -- not documented behavior to rely
on). app/db.py's sqlite3 connection is opened once (in unlock_or_init) and can
only be touched from the thread that opened it, so every method below that
touches db.py's connection is marshaled onto one dedicated worker thread via
@_threaded, guaranteeing all db.* calls happen on the same thread regardless
of which thread pywebview called us from. Can't fix this in db.py itself
(sqlite3.connect(..., check_same_thread=False)) without modifying existing
code, which is off the table for this rewrite.
"""
import sys
import os
import json
import functools
import traceback
import datetime as _dt
from concurrent.futures import ThreadPoolExecutor

import webview

# Make the sibling `app` package importable when running frozen or from source.
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import db, security, licensing, parsers, service  # noqa: E402

_EXCEL_FILE_TYPES = ("Excel files (*.xls;*.xlsx)", "All files (*.*)")
_XLSX_FILE_TYPES = ("Excel workbook (*.xlsx)",)

_HISTORY_EXPORTERS = {
    "gstr2a": service.export_gstr2a_snapshot,
    "purchase": service.export_purchase_batch,
    "credit": service.export_note_batch,
    "debit": service.export_note_batch,
}
_HISTORY_DELETERS = {
    "gstr2a": db.delete_gstr2a_snapshot,
    "purchase": db.delete_purchase_batch,
    "credit": db.delete_note_batch,
    "debit": db.delete_note_batch,
}
_HISTORY_FILE_PREFIX = {
    "gstr2a": "GSTR2A_2B_snapshot", "purchase": "PurchaseRegister_batch",
    "credit": "CreditNoteRegister_batch", "debit": "DebitNoteRegister_batch",
}

# Kept independent of app/gui.py's CHANGELOG (not imported) so this new app
# stays fully decoupled from the old Tkinter GUI's module -- importing
# app.gui here would pull in Tkinter and matplotlib just for two constants.
APP_VERSION = "2.1.1"
CHANGELOG = [
    ("2.1.1", "Housekeeping", [
        "Removed unused groundwork added in 2.1.0. Nothing changes in how the app works.",
    ]),
    ("2.0.0", "New look: redesigned app interface", [
        "This app now runs on a redesigned interface with a modern look and in-app "
        "animations. Pick a client from a full-screen list, then upload files right from "
        "the sidebar (GSTR-2A/2B, Purchase Register, Credit/Debit Note Register — each "
        "color-coded) and check past uploads in the sidebar's History section. The main "
        "area now generates reconciliation reports and lists past ones. More is coming in "
        "upcoming updates.",
    ]),
    ("1.1.4", "Fixed: unable to set PIN on some displays", [
        "The first-run PIN setup screen could cut off the Confirm PIN field and submit "
        "button on some displays, blocking setup entirely. Fixed.",
    ]),
    ("1.1.0", "Credit/Debit Note reconciliation", [
        "Upload your Tally Credit Note Register and Debit Note Register, and reconcile "
        "them against the credit/debit notes in your GSTR-2B.",
    ]),
]


# Module-level (not per-Api-instance): every window gets its own Api
# instance (each needs its own self._window for file dialogs), but they all
# must funnel db.py-touching calls through the SAME single worker thread --
# db.py's sqlite3 connection has thread affinity to whichever thread first
# opened it (see module docstring), and that must stay true across windows,
# not just across calls on one window's Api instance.
_DB_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="db-worker")


def _threaded(method):
    """Marshals a call onto the shared db-worker thread (see module
    docstring). Apply to every method that touches db.py's connection,
    directly or indirectly (via security.py, which db.py calls into for the
    same connection lifecycle)."""
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        return _DB_EXECUTOR.submit(method, self, *args, **kwargs).result()
    return wrapper


# Module-level (not per-Api-instance, same reasoning as _DB_EXECUTOR): which
# client each currently-open window is showing, so a client can't be opened
# in two windows at once. {client_id: webview.Window}. A window registers
# itself once (Api.register_window_client, called by the frontend's
# selectClient()) and is dropped automatically when it closes.
_client_windows = {}

# The very first window (main.py's main(), not one spawned via "open in new
# window"). A window opened for a specific client uses this to bring that
# first window to the front instead of leaving its own client to show a
# picker in-place -- see Api.focus_picker_window().
_main_window = None


def set_main_window(window):
    global _main_window
    _main_window = window


def _register_client_window(client_id, window):
    _client_windows[client_id] = window

    def _cleanup():
        if _client_windows.get(client_id) is window:
            del _client_windows[client_id]
    window.events.closed += _cleanup


class Api:
    def __init__(self, initial_client_id=None):
        self._window = None  # set by main.py after window creation, for dialogs
        self._window_opener = None  # set by main.py; opens a new OS window for a client
        # Set when this window was opened via "open in new window" for a
        # specific client -- the frontend asks for this once on startup and
        # jumps straight to that client's workspace instead of the picker.
        self._initial_client_id = initial_client_id

    def set_window(self, window):
        self._window = window

    def set_window_opener(self, fn):
        self._window_opener = fn

    def get_initial_client_id(self):
        return self._initial_client_id

    def register_window_client(self, client_id):
        """Called once by the frontend's selectClient() the moment this
        window commits to showing a client, so open_client_window() and
        get_open_client_ids() know it's taken. Not @_threaded -- only
        touches the module-level _client_windows dict, not db.py."""
        if self._window is not None:
            _register_client_window(int(client_id), self._window)
        return {"ok": True}

    def unregister_window_client(self, client_id):
        """The inverse of register_window_client -- called by backToClients()
        when a window navigates from a client back to the picker in place
        (the "same window" case), so that client is no longer considered
        open anywhere and can be picked again (by this window or another).
        Only clears the entry if IT still points at this window, so a stale
        call can't accidentally free a client another window has since
        claimed."""
        client_id = int(client_id)
        if _client_windows.get(client_id) is self._window:
            del _client_windows[client_id]
        return {"ok": True}

    def get_open_client_ids(self):
        """Backs the picker's "already open elsewhere" card state."""
        return list(_client_windows.keys())

    def focus_picker_window(self):
        """"< All Clients" from a window opened via "open in new window":
        that window stays on its own client (per user decision -- it
        doesn't get pulled away from what it's showing), this just brings
        the first window (main.py's main(), wherever it currently is --
        the picker, or a client it was separately navigated to) to the
        front instead. A no-op if this window IS the first window."""
        if _main_window is not None and _main_window is not self._window:
            try:
                _main_window.restore()
                _main_window.show()
            except Exception:
                pass
        return {"ok": True}

    def open_client_window(self, client_id):
        """Opens a new OS window landed directly on this client's workspace,
        so multiple clients can be worked on side by side -- unless that
        client already has a window open, in which case that window is
        brought to the front instead of opening a duplicate. Not @_threaded
        itself -- create_window()/restore()/show() don't touch db.py -- but
        looks up the client's name first via the threaded _get_client so a
        newly-opened window's title can show it."""
        client_id = int(client_id)
        existing = _client_windows.get(client_id)
        if existing is not None:
            try:
                existing.restore()
                existing.show()
            except Exception:
                pass
            return {"ok": True, "focused_existing": True}
        client = self._get_client(client_id)
        name = client["name"] if client else None
        if self._window_opener:
            self._window_opener(client_id, name)
        return {"ok": True, "focused_existing": False}

    # ---------------- bootstrap ----------------

    @_threaded
    def get_bootstrap_state(self):
        """Tells the frontend which screen to show first. already_unlocked
        lets a second/third window skip the PIN screen entirely when the
        process is already unlocked from another window -- it's the same
        in-memory db connection either way, just a different UI on it."""
        activated = licensing.is_activated()
        return {
            "activated": activated,
            "fingerprint": licensing.current_fingerprint() if not activated else None,
            "needs_pin_setup": db.needs_setup() if activated else None,
            "already_unlocked": db.is_unlocked(),
        }

    @_threaded
    def activate(self, activation_key):
        try:
            licensing.activate(activation_key)
            return {"ok": True}
        except licensing.LicenseError as e:
            return {"ok": False, "error": str(e)}
        except Exception as e:
            return {"ok": False, "error": f"Unexpected error: {e}"}

    @_threaded
    def unlock(self, pin, pin_confirm=None):
        if not pin:
            return {"ok": False, "error": "PIN cannot be empty."}
        if db.needs_setup():
            if pin != pin_confirm:
                return {"ok": False, "error": "PINs do not match."}
            if len(pin) < 4:
                return {"ok": False, "error": "Use at least 4 characters."}
        try:
            db.unlock_or_init(pin)
            self._ensure_webapp_columns()
            return {"ok": True}
        except security.SecurityError:
            return {"ok": False, "error": "Incorrect PIN, or this data was created on a different computer."}
        except Exception as e:
            return {"ok": False, "error": f"Could not unlock: {e}"}

    def _ensure_webapp_columns(self):
        """Adds columns webapp/ needs that app/db.py's own schema doesn't
        define, via a runtime ALTER TABLE on the same connection -- mirrors
        db.py's own lazy-migration pattern (its 'fy_label' backfill) instead
        of editing app/db.py's source, per this rewrite's constraint. Must
        run after db.unlock_or_init() (the table doesn't exist before that)."""
        conn = db.get_conn()
        existing = {row["name"] for row in conn.execute("PRAGMA table_info(clients)")}
        if "default_report_dir" not in existing:
            conn.execute("ALTER TABLE clients ADD COLUMN default_report_dir TEXT")
            conn.commit()
            db.persist()

    # ---------------- clients ----------------

    @_threaded
    def list_clients(self):
        rows = db.list_clients()
        return [
            {"id": r["client_id"], "name": r["name"], "gstin": r["gstin"],
             "default_report_dir": r["default_report_dir"] or ""}
            for r in rows
        ]

    @_threaded
    def add_client(self, name, gstin, default_report_dir=""):
        name = (name or "").strip()
        if not name:
            return {"ok": False, "error": "Please enter a client name."}
        default_report_dir = (default_report_dir or "").strip()
        try:
            client_id = db.add_client(name, (gstin or "").strip())
            if default_report_dir:
                conn = db.get_conn()
                conn.execute(
                    "UPDATE clients SET default_report_dir=? WHERE client_id=?",
                    (default_report_dir, client_id),
                )
                conn.commit()
                db.persist()
            return {"ok": True, "client": {
                "id": client_id, "name": name, "gstin": gstin or "", "default_report_dir": default_report_dir,
            }}
        except Exception as e:
            return {"ok": False, "error": f"A client with this name may already exist.\n{e}"}

    @_threaded
    def delete_client(self, client_id):
        try:
            db.delete_client(int(client_id))
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    @_threaded
    def update_client(self, client_id, name, gstin, default_report_dir=""):
        """Renames a client / edits its GSTIN / default report folder. db.py
        has no update function (only add/list/get/delete) and isn't modified
        here -- this uses only its existing public get_conn()/persist() so
        the write still goes through the same connection + encrypted-persist
        lifecycle as every other write in the app."""
        name = (name or "").strip()
        if not name:
            return {"ok": False, "error": "Client name cannot be empty."}
        try:
            conn = db.get_conn()
            conn.execute(
                "UPDATE clients SET name=?, gstin=?, default_report_dir=? WHERE client_id=?",
                (name, (gstin or "").strip(), (default_report_dir or "").strip(), int(client_id)),
            )
            conn.commit()
            db.persist()
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": f"A client with this name may already exist.\n{e}"}

    def pick_folder(self):
        """Native folder picker for the Manage Clients 'default report
        location' field. Not @_threaded -- doesn't touch db.py."""
        result = self._window.create_file_dialog(webview.FileDialog.FOLDER)
        if not result:
            return {"ok": True, "cancelled": True}
        return {"ok": True, "path": result[0]}

    # ---------------- upload ----------------
    # File pickers are NOT @_threaded: pywebview's create_file_dialog talks to
    # the OS toolkit directly and handles its own thread marshaling regardless
    # of which worker thread the js_api call landed on (see module docstring).
    # Once files are chosen, the actual parsing/db work is handed off to a
    # dedicated @_threaded helper so every db.py touch stays on one thread.

    def upload_gstr2a(self, client_id):
        paths = self._window.create_file_dialog(
            webview.FileDialog.OPEN, allow_multiple=True, file_types=_EXCEL_FILE_TYPES,
        )
        if not paths:
            return {"ok": True, "cancelled": True}
        return self._process_gstr2a_uploads(int(client_id), paths)

    @_threaded
    def _process_gstr2a_uploads(self, client_id, paths):
        log = []
        errors = []
        missing_generation_date = []
        total_rows = total_notes = 0
        periods = []
        for path in paths:
            name = os.path.basename(path)
            try:
                df, gen_date = parsers.parse_gstr2a(path)
                snap_id = db.add_gstr2a_snapshot(client_id, name, gen_date, df)
                file_periods = sorted(df["Period"].unique())
                periods.extend(file_periods)
                total_rows += len(df)
                note_msg = ""
                cdnr_df, _ = parsers.parse_gstr2b_cdnr(path)
                if len(cdnr_df):
                    db.add_gstr2b_cdnr_notes(client_id, snap_id, cdnr_df)
                    total_notes += len(cdnr_df)
                    note_msg = f", {len(cdnr_df)} credit/debit note rows (B2B-CDNR)"
                log.append(
                    f"{name}: {len(df)} invoice rows{note_msg}, periods "
                    f"{file_periods[0]}–{file_periods[-1]}, portal generation date "
                    f"{gen_date or 'n/a'}. Saved as snapshot #{snap_id}."
                )
                if not gen_date:
                    missing_generation_date.append({"snapshot_id": snap_id, "filename": name, "current": ""})
            except parsers.ParseError as e:
                errors.append(f"{name}: {e}")
                log.append(f"{name}: FAILED — {e}")
            except Exception as e:
                errors.append(f"{name}: {e}")
                log.append(f"{name}: FAILED — {e}\n{traceback.format_exc()[-800:]}")
        return {
            "ok": True, "cancelled": False, "log": log, "errors": errors,
            "files_count": len(paths), "total_rows": total_rows, "total_notes": total_notes,
            "period_min": min(periods) if periods else None, "period_max": max(periods) if periods else None,
            "missing_generation_date": missing_generation_date,
        }

    def upload_purchase(self, client_id):
        paths = self._window.create_file_dialog(
            webview.FileDialog.OPEN, allow_multiple=True, file_types=_EXCEL_FILE_TYPES,
        )
        if not paths:
            return {"ok": True, "cancelled": True}
        return self._process_purchase_uploads(int(client_id), paths)

    @_threaded
    def _process_purchase_uploads(self, client_id, paths):
        log, errors = [], []
        total_new = total_skipped = total_conflicts = 0
        for path in paths:
            name = os.path.basename(path)
            try:
                entries = parsers.parse_purchase_register(path)
                result = db.add_purchase_batch(client_id, name, entries)
                log.append(
                    f"{name}: {result['total_in_file']} rows read → {result['new_rows']} new, "
                    f"{result['duplicate_rows_skipped']} already stored (skipped), "
                    f"{result['pending_conflicts']} flagged as amount conflicts for review."
                )
                total_new += result["new_rows"]
                total_skipped += result["duplicate_rows_skipped"]
                total_conflicts += result["pending_conflicts"]
            except parsers.ParseError as e:
                errors.append(f"{name}: {e}")
                log.append(f"{name}: FAILED — {e}")
            except Exception as e:
                errors.append(f"{name}: {e}")
                log.append(f"{name}: FAILED — {e}\n{traceback.format_exc()[-800:]}")
        return {
            "ok": True, "cancelled": False, "log": log, "errors": errors, "files_count": len(paths),
            "total_new": total_new, "total_skipped": total_skipped, "total_conflicts": total_conflicts,
        }

    def upload_note(self, client_id, note_type):
        label = "Credit Note" if note_type == "credit" else "Debit Note"
        paths = self._window.create_file_dialog(
            webview.FileDialog.OPEN, allow_multiple=True, file_types=_EXCEL_FILE_TYPES,
        )
        if not paths:
            return {"ok": True, "cancelled": True}
        return self._process_note_uploads(int(client_id), note_type, label, paths)

    @_threaded
    def _process_note_uploads(self, client_id, note_type, label, paths):
        log, errors = [], []
        total_new = total_skipped = total_conflicts = 0
        for path in paths:
            name = os.path.basename(path)
            try:
                entries = parsers.parse_note_register(path, note_type)
                result = db.add_note_batch(client_id, note_type, name, entries)
                log.append(
                    f"{name}: {result['total_in_file']} rows read → {result['new_rows']} new, "
                    f"{result['duplicate_rows_skipped']} already stored (skipped), "
                    f"{result['pending_conflicts']} flagged as amount conflicts for review."
                )
                total_new += result["new_rows"]
                total_skipped += result["duplicate_rows_skipped"]
                total_conflicts += result["pending_conflicts"]
            except parsers.ParseError as e:
                errors.append(f"{name}: {e}")
                log.append(f"{name}: FAILED — {e}")
            except Exception as e:
                errors.append(f"{name}: {e}")
                log.append(f"{name}: FAILED — {e}\n{traceback.format_exc()[-800:]}")
        return {
            "ok": True, "cancelled": False, "log": log, "errors": errors, "files_count": len(paths),
            "label": label, "total_new": total_new, "total_skipped": total_skipped,
            "total_conflicts": total_conflicts,
        }

    # ---------------- pending conflicts ----------------
    # entity: 'purchase' or 'note'. One dialog/component serves both on the
    # frontend, same as ConflictResolutionDialog did in the Tkinter app.

    @_threaded
    def list_pending_conflicts(self, client_id, entity):
        list_fn = db.list_pending_conflicts if entity == "purchase" else db.list_pending_note_conflicts
        ref_key = "invoice_no" if entity == "purchase" else "voucher_no"
        rows = list_fn(int(client_id))
        out = []
        for item in rows:
            p, s = item["pending"], item["stored"]
            out.append({
                "id": p["id"], "ref_no": p[ref_key], "particulars": p["particulars"], "gstin": p["gstin"],
                "stored_gross": s["gross_total"] if s else None, "new_gross": p["gross_total"],
                "stored_cgst": s["cgst"] if s else None, "new_cgst": p["cgst"],
                "stored_sgst": s["sgst"] if s else None, "new_sgst": p["sgst"],
                "stored_igst": s["igst"] if s else None, "new_igst": p["igst"],
            })
        return out

    @_threaded
    def resolve_conflict(self, pending_id, action, entity):
        resolve_fn = db.resolve_conflict if entity == "purchase" else db.resolve_note_conflict
        try:
            resolve_fn(int(pending_id), action)
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    @_threaded
    def resolve_all_conflicts(self, client_id, action, entity):
        resolve_all_fn = db.resolve_all_conflicts if entity == "purchase" else db.resolve_all_note_conflicts
        try:
            resolve_all_fn(int(client_id), action)
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    @_threaded
    def get_conflict_counts(self, client_id):
        """Backs the header's notification bell -- just counts, not full rows,
        so it's cheap to refresh after every upload/resolve action."""
        client_id = int(client_id)
        return {
            "purchase": len(db.list_pending_conflicts(client_id)),
            "note": len(db.list_pending_note_conflicts(client_id)),
        }

    # ---------------- generation date ----------------

    @_threaded
    def set_generation_dates(self, entries):
        """entries: list of {snapshot_id, date} (date may be '' to skip that row).
        Validates every non-blank date before saving any of them, matching the
        Tkinter GenerationDateDialog's all-or-nothing behaviour."""
        bad = []
        to_save = []
        for e in entries:
            text = (e.get("date") or "").strip()
            if not text:
                continue
            try:
                _dt.datetime.strptime(text, "%d/%m/%Y")
            except ValueError:
                bad.append(text)
                continue
            to_save.append((e["snapshot_id"], text))
        if bad:
            return {"ok": False, "error": f"Couldn't understand: {', '.join(bad)}. Use DD/MM/YYYY, e.g. 14/10/2025."}
        for snapshot_id, text in to_save:
            db.update_snapshot_generation_date(snapshot_id, text)
        return {"ok": True, "saved": len(to_save)}

    # ---------------- history (sidebar accordion) ----------------
    # Merges the 3 separate upload-history tables (GSTR-2A/2B snapshots,
    # Purchase Register batches, Note Register batches) into one
    # chronological list for the sidebar's compact History section, tagged
    # with a `kind` the frontend uses for icon/color and for routing
    # download/delete actions to the right underlying table.

    @_threaded
    def get_history(self, client_id):
        client_id = int(client_id)
        items = []
        for s in db.list_snapshots(client_id):
            items.append({
                "kind": "gstr2a", "id": s["snapshot_id"], "filename": s["source_filename"],
                "uploaded_at": s["uploaded_at"],
                "detail": f"{s['row_count']} invoice rows · periods {s['period_min']}–{s['period_max']}",
                "generation_date": s["generation_date"] or None,
            })
        for b in db.list_purchase_batches(client_id):
            conflict_note = f" · {b['conflict_rows']} conflicts" if b["conflict_rows"] else ""
            items.append({
                "kind": "purchase", "id": b["batch_id"], "filename": b["source_filename"],
                "uploaded_at": b["uploaded_at"],
                "detail": f"{b['new_rows']} new · {b['duplicate_rows_skipped']} skipped{conflict_note}",
            })
        for b in db.list_note_batches(client_id):
            conflict_note = f" · {b['conflict_rows']} conflicts" if b["conflict_rows"] else ""
            items.append({
                "kind": "credit" if b["note_type"] == "credit" else "debit",
                "id": b["batch_id"], "filename": b["source_filename"], "uploaded_at": b["uploaded_at"],
                "detail": f"{b['new_rows']} new · {b['duplicate_rows_skipped']} skipped{conflict_note}",
            })
        items.sort(key=lambda x: x["uploaded_at"], reverse=True)
        return items

    def download_history_item(self, kind, item_id):
        default_name = f"{_HISTORY_FILE_PREFIX.get(kind, 'export')}_{item_id}.xlsx"
        result = self._window.create_file_dialog(
            webview.FileDialog.SAVE, save_filename=default_name, file_types=_XLSX_FILE_TYPES,
        )
        if not result:
            return {"ok": True, "cancelled": True}
        return self._process_download_history_item(kind, item_id, result[0])

    @_threaded
    def _process_download_history_item(self, kind, item_id, path):
        exporter = _HISTORY_EXPORTERS.get(kind)
        if exporter is None:
            return {"ok": False, "error": f"Unknown item type: {kind}"}
        try:
            exporter(int(item_id), path)
            return {"ok": True, "path": path}
        except Exception as e:
            return {"ok": False, "error": f"{e}\n\n{traceback.format_exc()[-800:]}"}

    @_threaded
    def delete_history_item(self, kind, item_id):
        deleter = _HISTORY_DELETERS.get(kind)
        if deleter is None:
            return {"ok": False, "error": f"Unknown item type: {kind}"}
        try:
            deleter(int(item_id))
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    # ---------------- reconciliation reports ----------------

    @_threaded
    def list_available_fys(self, client_id):
        return service.list_available_fys(int(client_id))

    def generate_report(self, client_id, fy_label):
        client_id = int(client_id)
        client = self._get_client(client_id)
        default_name = f"{(client['name'] if client else 'Client').replace(' ', '_')}_GST_Reconciliation_FY{fy_label}_{_dt.datetime.now().strftime('%Y%m%d')}.xlsx"
        default_dir = (client["default_report_dir"] or "").strip() if client else ""
        if default_dir and os.path.isdir(default_dir):
            # Client has a default save folder set (Manage Clients) -- save
            # straight there, no dialog, per the user's request.
            return self._process_generate_report(client_id, fy_label, os.path.join(default_dir, default_name))
        result = self._window.create_file_dialog(
            webview.FileDialog.SAVE, directory=default_dir, save_filename=default_name,
            file_types=_XLSX_FILE_TYPES,
        )
        if not result:
            return {"ok": True, "cancelled": True}
        return self._process_generate_report(client_id, fy_label, result[0])

    @_threaded
    def _get_client(self, client_id):
        return db.get_client(client_id)

    @_threaded
    def _process_generate_report(self, client_id, fy_label, output_path):
        try:
            outcome = service.export_fy_reconciliation(client_id, fy_label, output_path)
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        except Exception as e:
            return {"ok": False, "error": f"{e}\n\n{traceback.format_exc()[-800:]}"}
        r = outcome["results"]
        meta = outcome["meta"]
        summary = {
            "matched_clean": len(r["matched_clean"]), "value_tax_mismatches": len(r["value_tax_mismatches"]),
            "probable_matches": len(r["probable_matches"]), "only_in_gstr2a": len(r["only_in_gstr2a"]),
            "only_in_purchase_register": len(r["only_in_purchase_register"]),
            "pending_conflicts": meta["pending_conflicts_count"],
        }
        return {"ok": True, "path": output_path, "summary": summary, "fy_label": meta["fy_label"]}

    @_threaded
    def list_reports(self, client_id):
        runs = db.list_recon_runs(int(client_id))
        out = []
        for r in runs:
            try:
                summary = json.loads(r["summary_json"]) if r["summary_json"] else {}
            except (TypeError, ValueError):
                summary = {}
            out.append({
                "run_id": r["run_id"],
                "run_at": r["run_at"], "fy_label": r["fy_label"] or "n/a",
                "purchase_asof": r["purchase_asof"], "report_path": r["report_path"],
                "file_exists": os.path.isfile(r["report_path"]), "summary": summary,
            })
        return out

    def open_report(self, path):
        try:
            os.startfile(path)
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": f"Could not open this file: {e}"}

    @_threaded
    def rename_report(self, run_id, new_name):
        """Renames a past report's .xlsx file on disk (in place, same folder)
        and keeps recon_runs.report_path in sync. db.py has no lookup/update
        for a single run by id -- raw SQL on db.get_conn(), same pattern as
        update_client()."""
        new_name = (new_name or "").strip()
        if not new_name:
            return {"ok": False, "error": "Enter a name for the report."}
        # Strip characters Windows filenames can't contain.
        for ch in '<>:"/\\|?*':
            new_name = new_name.replace(ch, "")
        new_name = new_name.strip().rstrip(".")
        if not new_name:
            return {"ok": False, "error": "That name isn't valid for a file."}
        if not new_name.lower().endswith(".xlsx"):
            new_name += ".xlsx"

        conn = db.get_conn()
        row = conn.execute("SELECT * FROM recon_runs WHERE run_id=?", (int(run_id),)).fetchone()
        if row is None:
            return {"ok": False, "error": "This report no longer exists."}
        old_path = row["report_path"]
        if not os.path.isfile(old_path):
            return {"ok": False, "error": "This report's file no longer exists at its saved location."}

        new_path = os.path.join(os.path.dirname(old_path), new_name)
        if os.path.abspath(new_path) == os.path.abspath(old_path):
            return {"ok": True, "path": old_path}
        if os.path.exists(new_path):
            return {"ok": False, "error": f"A file named \"{new_name}\" already exists there."}
        try:
            os.rename(old_path, new_path)
        except OSError as e:
            return {"ok": False, "error": f"Could not rename the file: {e}"}
        conn.execute("UPDATE recon_runs SET report_path=? WHERE run_id=?", (new_path, int(run_id)))
        conn.commit()
        db.persist()
        return {"ok": True, "path": new_path}

    @_threaded
    def delete_report(self, run_id):
        """Deletes a past report: both its recon_runs row and its .xlsx file
        on disk. If the file is missing already, just drops the row. If the
        file exists but can't be removed (e.g. open in Excel), the row is
        left alone too, so the list and disk never drift out of sync."""
        conn = db.get_conn()
        row = conn.execute("SELECT * FROM recon_runs WHERE run_id=?", (int(run_id),)).fetchone()
        if row is None:
            return {"ok": True}  # already gone -- nothing to do
        path = row["report_path"]
        if path and os.path.isfile(path):
            try:
                os.remove(path)
            except OSError as e:
                return {"ok": False, "error": f"Could not delete the file (is it open elsewhere?): {e}"}
        conn.execute("DELETE FROM recon_runs WHERE run_id=?", (int(run_id),))
        conn.commit()
        db.persist()
        return {"ok": True}

    # ---------------- misc ----------------

    def get_changelog(self):
        return {
            "app_version": APP_VERSION,
            "entries": [{"version": v, "title": t, "notes": n} for v, t, n in CHANGELOG],
        }
