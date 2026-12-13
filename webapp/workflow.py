"""
Automation (Phase 1): TallyPrime connection test, GSTR-2B auto-pickup from
the Downloads folder, and phone notifications through ntfy.

Switched on per machine by an Automation key (app/licensing.py
is_workflow_enabled); without it none of this runs and the UI hides it.

Storage: four small tables in the same encrypted database as everything
else, created on unlock (ensure_workflow_tables):
  wf_settings      key/value settings for this machine
  wf_client_tally  which Tally company holds each client's books per FY
  wf_seen_files    files the auto-pickup has already handled (by content hash)
  wf_events        activity log shown in the Automation panel
All db access goes through run_db (the single db-worker thread).
"""
import datetime as _dt
import json
import os
import re
import subprocess
import sys
import threading
import time
import traceback
import zipfile

import webview

from app import autopickup, db, licensing, notify, tally
from app.fy_utils import fy_label_for_date
from webapp.dbthread import _threaded, run_db

SCAN_INTERVAL_SECONDS = 20
MAX_EVENTS = 300

DEFAULT_SETTINGS = {
    "tally_host": tally.DEFAULT_HOST,
    "tally_port": str(tally.DEFAULT_PORT),
    "watch_enabled": "0",
    "watch_folder": "",          # blank = the Downloads folder
    "watch_since": "",           # ISO time; files older than this are left alone
    "ntfy_enabled": "0",
    "ntfy_server": notify.DEFAULT_SERVER,
    "ntfy_topic": "",
}

_TABLES = """
CREATE TABLE IF NOT EXISTS wf_settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS wf_client_tally (
    client_id INTEGER NOT NULL, fy_label TEXT NOT NULL, company TEXT NOT NULL,
    PRIMARY KEY (client_id, fy_label));
CREATE TABLE IF NOT EXISTS wf_seen_files (
    sha256 TEXT PRIMARY KEY, filename TEXT, status TEXT, client_id INTEGER,
    detail TEXT, seen_at TEXT);
CREATE TABLE IF NOT EXISTS wf_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, level TEXT, message TEXT, client_id INTEGER);
"""


# ---------------- storage (db-worker thread only) ----------------

def ensure_workflow_tables():
    conn = db.get_conn()
    conn.executescript(_TABLES)
    conn.commit()
    db.persist()


def _get_settings():
    rows = db.get_conn().execute("SELECT key, value FROM wf_settings").fetchall()
    out = dict(DEFAULT_SETTINGS)
    out.update({r["key"]: r["value"] for r in rows})
    return out


def _put_settings(values):
    conn = db.get_conn()
    for k, v in values.items():
        if k in DEFAULT_SETTINGS:
            conn.execute("INSERT OR REPLACE INTO wf_settings (key, value) VALUES (?, ?)", (k, str(v)))
    conn.commit()
    db.persist()


def _log_event(message, level="info", client_id=None):
    conn = db.get_conn()
    conn.execute("INSERT INTO wf_events (at, level, message, client_id) VALUES (?, ?, ?, ?)",
                 (_dt.datetime.now().isoformat(timespec="seconds"), level, message, client_id))
    conn.execute("DELETE FROM wf_events WHERE id NOT IN "
                 "(SELECT id FROM wf_events ORDER BY id DESC LIMIT ?)", (MAX_EVENTS,))
    conn.commit()
    db.persist()


def _recent_events(limit=60):
    rows = db.get_conn().execute(
        "SELECT id, at, level, message, client_id FROM wf_events ORDER BY id DESC LIMIT ?",
        (limit,)).fetchall()
    return [dict(r) for r in rows]


def _seen_status(sha):
    row = db.get_conn().execute("SELECT status FROM wf_seen_files WHERE sha256=?", (sha,)).fetchone()
    return row["status"] if row else None


def _mark_seen(sha, filename, status, client_id=None, detail=""):
    conn = db.get_conn()
    conn.execute("INSERT OR REPLACE INTO wf_seen_files (sha256, filename, status, client_id, detail, seen_at)"
                 " VALUES (?, ?, ?, ?, ?, ?)",
                 (sha, filename, status, client_id, detail, _dt.datetime.now().isoformat(timespec="seconds")))
    conn.commit()
    db.persist()


def _clients_by_gstin():
    out = {}
    for r in db.list_clients():
        g = (r["gstin"] or "").strip().upper()
        if g:
            out.setdefault(g, []).append({"id": r["client_id"], "name": r["name"]})
    return out


def _client_name(client_id):
    row = db.get_client(client_id)
    return row["name"] if row else f"client #{client_id}"


def _get_client_tally(client_id):
    rows = db.get_conn().execute(
        "SELECT fy_label, company FROM wf_client_tally WHERE client_id=? ORDER BY fy_label DESC",
        (client_id,)).fetchall()
    return [{"fy_label": r["fy_label"], "company": r["company"]} for r in rows]


def _set_client_tally(client_id, rows):
    conn = db.get_conn()
    conn.execute("DELETE FROM wf_client_tally WHERE client_id=?", (client_id,))
    for r in rows:
        conn.execute("INSERT OR REPLACE INTO wf_client_tally (client_id, fy_label, company) VALUES (?, ?, ?)",
                     (client_id, r["fy_label"], r["company"]))
    conn.commit()
    db.persist()


def _all_client_tally():
    rows = db.get_conn().execute(
        "SELECT t.client_id, c.name, t.fy_label, t.company FROM wf_client_tally t "
        "JOIN clients c ON c.client_id = t.client_id ORDER BY c.name, t.fy_label DESC").fetchall()
    return [dict(r) for r in rows]


# ---------------- notifications ----------------

def send_phone_notification(message, title=None, priority=3, tags=None):
    """Best effort: logs failures to the activity list, never raises.
    Call from any thread except the db-worker (it waits on run_db)."""
    try:
        s = run_db(_get_settings)
    except Exception:
        return False
    if s["ntfy_enabled"] != "1" or not s["ntfy_topic"]:
        return False
    try:
        notify.send(s["ntfy_server"], s["ntfy_topic"], message, title=title,
                    priority=priority, tags=tags)
        return True
    except notify.NotifyError as e:
        try:
            run_db(_log_event, f"Phone notification not sent: {e}", "warn")
        except Exception:
            pass
        return False


# ---------------- GSTR-2B auto-pickup ----------------

class _Watcher:
    """One background thread for the whole app (not per window). Runs only
    while the database is unlocked, Automation is enabled and auto-pickup
    is switched on."""

    def __init__(self):
        self._thread = None
        self._wake = threading.Event()
        self._lock = threading.Lock()   # one scan at a time
        self._sizes = {}                # path -> (size, mtime) from the previous look
        self.last_scan = None
        self.last_error = ""

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._loop, name="gstr2b-watcher", daemon=True)
        self._thread.start()

    def poke(self):
        self._wake.set()

    @property
    def running(self):
        return bool(self._thread and self._thread.is_alive())

    def _loop(self):
        while True:
            self._wake.wait(SCAN_INTERVAL_SECONDS)
            self._wake.clear()
            try:
                if not db.is_unlocked() or not licensing.is_workflow_enabled():
                    continue
                s = run_db(_get_settings)
                if s["watch_enabled"] == "1":
                    self.scan(s)
            except Exception as e:
                self.last_error = str(e)
                try:
                    run_db(_log_event, f"Auto-pickup hit an error: {e}", "error")
                except Exception:
                    pass

    def scan(self, settings=None, include_older=False):
        """Looks through the watch folder once. include_older: also files
        from before auto-pickup was switched on, and retry files that
        couldn't be matched to a client earlier. Returns a short summary."""
        with self._lock:
            s = settings or run_db(_get_settings)
            folder = s["watch_folder"] or autopickup.downloads_folder()
            self.last_scan = _dt.datetime.now().isoformat(timespec="seconds")
            if not os.path.isdir(folder):
                self.last_error = f"Folder not found: {folder}"
                return {"imported": 0, "skipped": 0, "problems": 1, "error": self.last_error}
            since = None
            if s["watch_since"] and not include_older:
                try:
                    since = _dt.datetime.fromisoformat(s["watch_since"]).timestamp()
                except ValueError:
                    since = None
            summary = {"imported": 0, "skipped": 0, "problems": 0}
            now = time.time()
            for name in sorted(os.listdir(folder)):
                path = os.path.join(folder, name)
                if not os.path.isfile(path) or not autopickup.looks_like_portal_file(name):
                    continue
                try:
                    st = os.stat(path)
                except OSError:
                    continue
                # On Windows st_ctime is when the file appeared here, which is
                # the download time even if the browser kept the server's mtime.
                arrived = max(st.st_mtime, st.st_ctime)
                if since and arrived < since:
                    continue
                # Still being written? Ready once its size held still between
                # two looks, or it hasn't changed for 10 seconds.
                prev = self._sizes.get(path)
                self._sizes[path] = (st.st_size, st.st_mtime)
                settled = prev == (st.st_size, st.st_mtime) or now - st.st_mtime > 10
                if not include_older and not settled:
                    continue
                outcome = self._handle(path, name, include_older)
                if outcome in summary:
                    summary[outcome] += 1
            self.last_error = ""
            return summary

    def _handle(self, path, name, retry):
        try:
            sha = autopickup.file_sha256(path)
        except OSError:
            return "skipped"
        status = run_db(_seen_status, sha)
        if status == "imported" or (status and not retry):
            return "skipped"
        info = autopickup.identify(path)
        if info is None:
            return "skipped"
        label = f"GSTR-{info['kind']}"
        period = autopickup.period_label(info["period"])
        if not info["gstin"]:
            msg = f"{name}: looks like a {label} file, but it doesn't say which GSTIN it belongs to."
            run_db(_mark_seen, sha, name, "unmatched", None, msg)
            run_db(_log_event, msg + " Upload it by hand from the client's workspace.", "warn")
            send_phone_notification(f"A {label} file couldn't be matched to a client. Open the tool to upload it.",
                                    title="GST tool: file needs you", tags=["warning"])
            return "problems"
        clients = run_db(_clients_by_gstin).get(info["gstin"], [])
        if len(clients) != 1:
            why = ("no client has this GSTIN" if not clients
                   else "more than one client has this GSTIN")
            msg = f"{name}: {label} for GSTIN {info['gstin']}, but {why}."
            run_db(_mark_seen, sha, name, "unmatched", None, msg)
            run_db(_log_event, msg + " Fix the client's GSTIN, then use \"Pick up older files\".", "warn")
            send_phone_notification(f"A {label} file{(' for ' + period) if period else ''} didn't match any "
                                    "client's GSTIN. Open the tool to fix it.",
                                    title="GST tool: file needs you", tags=["warning"])
            return "problems"
        client = clients[0]
        from webapp.api import Api   # late import: api.py imports this module
        result = Api()._process_gstr2a_uploads(client["id"], [path])
        if result.get("errors"):
            err = result["errors"][0]
            run_db(_mark_seen, sha, name, "failed", client["id"], err)
            run_db(_log_event, f"Couldn't read {label} {name} for {client['name']}: {err}", "error", client["id"])
            send_phone_notification(f"{client['name']}: a {label} file couldn't be read. Open the tool.",
                                    title="GST tool: file needs you", tags=["warning"])
            return "problems"
        # Older portal downloads have no 'Read me' sheet: use the date from the file name.
        for missing in result.get("missing_generation_date", []):
            if info["gen_date"]:
                run_db(db.update_snapshot_generation_date, missing["snapshot_id"], info["gen_date"])
        rows = result.get("total_rows", 0)
        run_db(_mark_seen, sha, name, "imported", client["id"], f"{rows} rows")
        run_db(_log_event, f"Picked up {label}{(' ' + period) if period else ''} for {client['name']} "
                           f"({rows} invoices) from {name}.", "success", client["id"])
        send_phone_notification(f"{client['name']}: {label}{(' ' + period) if period else ''} picked up "
                                f"({rows} invoices).", title="GST tool", tags=["inbox_tray"])
        return "imported"


_watcher = _Watcher()


def start_watcher():
    _watcher.start()
    _watcher.poke()


# ---------------- Tally connection test ----------------

def _diagnostics_dir():
    path = os.path.join(db.get_data_dir(), "diagnostics")
    os.makedirs(path, exist_ok=True)
    return path


def _write_diagnostics(client, summary):
    """Zip of every raw request/response from the test, for the vendor to
    see exactly what this TallyPrime returns. Contains Tally data -- it is
    saved locally and only shared if the user chooses to send it."""
    stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    path = os.path.join(_diagnostics_dir(), f"tally-test-{stamp}.zip")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("summary.json", json.dumps(summary, indent=2, default=str))
        for i, (label, request, response) in enumerate(client.transcript, 1):
            safe = re.sub(r"[^A-Za-z0-9._-]+", "_", label)[:60]
            z.writestr(f"{i:02d}-{safe}-request.xml", request)
            z.writestr(f"{i:02d}-{safe}-response.xml", response[:2_000_000])
    return path


def run_tally_test(host, port, company=None):
    """Read-only checks, in order, stopping at the first that fails:
    server answers -> loaded companies -> ledgers -> purchase and sales
    vouchers of the last 3 months. Returns {ok, steps[], companies[],
    company, diagnostics_path}."""
    client = tally.TallyClient(host, port)
    steps = []
    result = {"ok": False, "steps": steps, "companies": [], "company": company or ""}

    def step(name, ok, detail):
        steps.append({"name": name, "ok": ok, "detail": detail})

    try:
        ok, detail = client.ping()
        step("TallyPrime answers", ok, detail if ok else
             f"No answer from {client.url}. Open TallyPrime and turn on Connectivity "
             f"(F1 Help > Settings > Connectivity > Client/Server configuration: "
             f"TallyPrime acts as = Both, Port = {client.port}), then restart TallyPrime.")
        if not ok:
            return result
        companies = client.list_companies()
        result["companies"] = [c["name"] for c in companies]
        step("Open companies", bool(companies),
             f"{len(companies)} open: " + ", ".join(result["companies"]) if companies else
             "TallyPrime has no company open. Open (load) the client's company in TallyPrime and test again.")
        if not companies:
            return result
        if not company or company not in result["companies"]:
            company = result["companies"][0]
        result["company"] = company
        ledgers = client.list_ledgers(company)
        with_gstin = [l for l in ledgers if l["gstin"]]
        step("Ledgers", bool(ledgers),
             f"{len(ledgers)} ledgers in {company}, {len(with_gstin)} with a GSTIN.")
        today = _dt.date.today()
        start = (today.replace(day=1) - _dt.timedelta(days=62)).replace(day=1)
        for kind in ("purchase", "sales"):
            vouchers = client.list_vouchers(company, start, today, kind)
            sample = ""
            if vouchers:
                v = vouchers[-1]
                sample = (f" Latest: No. {v['voucher_number'] or '?'} dated {v['date']}, "
                          f"{len(v['ledger_entries'])} ledger lines.")
            step(f"{kind.title()} vouchers", True,
                 f"{len(vouchers)} {kind} vouchers from {start:%d %b %Y} to {today:%d %b %Y}.{sample}")
        result["ok"] = True
        return result
    except tally.TallyError as e:
        step("Reading from TallyPrime", False, str(e))
        return result
    except Exception as e:
        step("Reading from TallyPrime", False, f"Unexpected error: {e}")
        result["traceback"] = traceback.format_exc()[-1500:]
        return result
    finally:
        try:
            result["diagnostics_path"] = _write_diagnostics(client, {k: v for k, v in result.items()
                                                                     if k != "diagnostics_path"})
        except Exception:
            result["diagnostics_path"] = ""


def open_in_file_manager(path):
    folder = path if os.path.isdir(path) else os.path.dirname(path)
    if sys.platform == "win32":
        if os.path.isfile(path):
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
        else:
            os.startfile(folder)  # noqa: S606 -- local folder the app itself created
    else:
        subprocess.Popen(["xdg-open", folder])


# ---------------- JS bridge ----------------

def _fy_ok(label):
    return bool(re.fullmatch(r"\d{4}-\d{2}", label or "")) and \
        (int(label[:4]) + 1) % 100 == int(label[5:])


class WorkflowApiMixin:
    """Methods pywebview exposes as pywebview.api.wf_*; mixed into Api."""

    def wf_is_enabled(self):
        return {"enabled": licensing.is_workflow_enabled()}

    @_threaded
    def wf_activate(self, key):
        try:
            licensing.activate_workflow((key or "").strip())
        except licensing.LicenseError as e:
            return {"ok": False, "error": str(e)}
        if db.is_unlocked():
            ensure_workflow_tables()
            _log_event("Automation switched on for this computer.", "success")
        threading.Thread(target=start_watcher, daemon=True).start()
        return {"ok": True}

    def wf_status(self):
        enabled = licensing.is_workflow_enabled()
        out = {"enabled": enabled}
        if not enabled:
            out["fingerprint"] = licensing.current_fingerprint()
            return out
        s = run_db(_get_settings)
        out.update({
            "settings": s,
            "downloads_folder": autopickup.downloads_folder(),
            "watcher": {"running": _watcher.running, "last_scan": _watcher.last_scan,
                        "last_error": _watcher.last_error},
            "events": run_db(_recent_events),
            "client_tally": run_db(_all_client_tally),
        })
        return out

    def wf_save_settings(self, values):
        values = dict(values or {})
        current = run_db(_get_settings)
        port = str(values.get("tally_port", current["tally_port"])).strip()
        if not port.isdigit() or not (0 < int(port) < 65536):
            return {"ok": False, "error": "Tally port must be a number, usually 9000."}
        values["tally_port"] = port
        if values.get("watch_enabled") == "1" and current["watch_enabled"] != "1":
            # Switching auto-pickup on: only files that arrive from now on,
            # so years of old downloads aren't imported in one go.
            values["watch_since"] = _dt.datetime.now().isoformat(timespec="seconds")
        if values.get("ntfy_enabled") == "1" and not (values.get("ntfy_topic") or current["ntfy_topic"]):
            values["ntfy_topic"] = notify.new_topic()
        folder = (values.get("watch_folder") or "").strip()
        if folder and not os.path.isdir(folder):
            return {"ok": False, "error": f"Folder not found: {folder}"}
        run_db(_put_settings, values)
        _watcher.poke()
        return {"ok": True, "settings": run_db(_get_settings)}

    def wf_new_topic(self):
        topic = notify.new_topic()
        run_db(_put_settings, {"ntfy_topic": topic})
        return {"ok": True, "topic": topic}

    def wf_test_notification(self):
        s = run_db(_get_settings)
        if not s["ntfy_topic"]:
            return {"ok": False, "error": "Switch phone notifications on first."}
        try:
            notify.send(s["ntfy_server"], s["ntfy_topic"],
                        "Test from the GST tool. If you can read this, notifications work.",
                        title="GST tool: test", tags=["white_check_mark"])
        except notify.NotifyError as e:
            return {"ok": False, "error": str(e)}
        run_db(_log_event, "Test notification sent.", "info")
        return {"ok": True}

    def wf_test_tally(self, company=None):
        s = run_db(_get_settings)
        result = run_tally_test(s["tally_host"], s["tally_port"], company or None)
        passed = sum(1 for st in result["steps"] if st["ok"])
        run_db(_log_event,
               f"Tally connection test: {'passed' if result['ok'] else 'failed'} "
               f"({passed}/{len(result['steps'])} checks)" + (f", company {result['company']}" if result["company"] else "")
               + ".", "success" if result["ok"] else "warn")
        return result

    def wf_list_tally_companies(self):
        s = run_db(_get_settings)
        try:
            return {"ok": True, "companies": [c["name"] for c in
                                              tally.TallyClient(s["tally_host"], s["tally_port"], timeout=8).list_companies()]}
        except tally.TallyError as e:
            return {"ok": False, "companies": [], "error": str(e)}

    def wf_pick_watch_folder(self):
        result = self._window.create_file_dialog(webview.FileDialog.FOLDER)
        if not result:
            return {"ok": True, "cancelled": True}
        return {"ok": True, "path": result[0]}

    def wf_scan_now(self, include_older=False):
        if not db.is_unlocked():
            return {"ok": False, "error": "Unlock the app first."}
        summary = _watcher.scan(include_older=bool(include_older))
        if summary.get("error"):
            return {"ok": False, "error": summary["error"]}
        return {"ok": True, **summary}

    def wf_get_client_tally(self, client_id):
        return {"ok": True, "rows": run_db(_get_client_tally, int(client_id)),
                "current_fy": fy_label_for_date(_dt.date.today())}

    def wf_set_client_tally(self, client_id, rows):
        clean, seen = [], set()
        for r in rows or []:
            fy = (r.get("fy_label") or "").strip()
            company = (r.get("company") or "").strip()
            if not fy and not company:
                continue
            if not _fy_ok(fy):
                return {"ok": False, "error": f"\"{fy}\" isn't a financial year like 2025-26."}
            if not company:
                return {"ok": False, "error": f"Pick the Tally company for {fy}."}
            if fy in seen:
                return {"ok": False, "error": f"{fy} is listed twice."}
            seen.add(fy)
            clean.append({"fy_label": fy, "company": company})
        run_db(_set_client_tally, int(client_id), clean)
        return {"ok": True}

    def wf_open_path(self, path):
        try:
            open_in_file_manager(path)
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": str(e)}
