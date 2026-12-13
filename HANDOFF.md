# GST Reconciliation Tool — Handoff Notes

Picking this up in Claude Code. Read the session log first — it's the current
state. The "Baseline" section below it is the original handoff from before
this session and is mostly superseded (kept for product-decision history).

## Session Log — 2026-12-13 (v2.1.0: Automation Phase 1, for the user's father-in-law)

The user is building a workflow for their father-in-law (a Tally-using
accountant; the only Automation user — other customers must not see it).
Planned over voice notes in Telugu; agreed plan, in 4 phases, each tested on
his Windows PC before the next:
  1. Tally read connection + GSTR-2B auto-pickup + ntfy notifications (THIS)
  2. Purchases: Tally purchase vouchers prepared from GSTR-2B (+ client
     statement comparison), approve screen, write to Tally with undo
  3. Gmail intake (app password, sender email -> client), sales from
     Colloq's ROC Excel and Merge's PDF invoices
  4. Deadline calendar: reminders on the 8th (GSTR-1, 11th) and 17th (3B, 20th)
His rules (from his answers): only GSTR-2B goes into Tally; a bill not in
2B waits on a "supplier hasn't filed" list; reverse charge + no-ITC shown
separately; voucher no. continues 1,2,3 per FY; voucher date = invoice date,
but a previous-FY invoice goes into last year's books dated 31 March;
head of account = supplier's usual one, else "GST Purchases", tool learns
his corrections; new supplier ledgers only with approval; physical invoice
decides amount mismatches; nothing written without approval.

What v2.1.0 adds (all new modules; existing recon code untouched):
- `app/tally.py` — read-only TallyPrime XML/HTTP client (companies,
  ledgers incl. GSTIN from LEDGSTREGDETAILS, purchase/sales vouchers via
  $$IsPurchase/$$IsSales filters). Handles &#4;-style bad char refs and
  UTF-16 replies. **Never tested against a real TallyPrime** (Windows-only);
  verified against a fake server. The "Test Tally connection" button saves a
  zip of every raw request/response (`%LOCALAPPDATA%\GSTReconTool\diagnostics`)
  — get that zip from his PC before writing Phase 2's import XML.
- `app/autopickup.py` — recognises portal GSTR-2A/2B downloads by name
  (`MMYYYY_GSTIN_GSTR2B_DDMMYYYY.xlsx`), GSTIN from the Read me sheet
  (beats the file name) or the name; generation date from Read me or name.
- `app/notify.py` — ntfy publishing (JSON, so Unicode titles work), random
  topic `gstrecon-...`. Messages carry client name + counts only.
- `webapp/workflow.py` — encrypted-DB tables `wf_settings`,
  `wf_client_tally` (client -> Tally company per FY), `wf_seen_files`
  (sha256 dedupe), `wf_events` (activity); one background watcher thread
  (every 20 s, only while unlocked + enabled; only files that arrived after
  auto-pickup was switched on, unless "Pick up older files"); the
  `wf_*` JS-bridge methods. `webapp/dbthread.py` now holds the shared
  db-worker thread (moved out of api.py so workflow.py can use it).
- Gating: `licensing.is_workflow_enabled()` — a second Ed25519 key over
  `"workflow|" + fingerprint`, stored in `workflow.json`. Issue with
  `python vendor_tools/generate_license.py --workflow "<fingerprint>"`.
  Hidden UI: **Ctrl+Shift+A** on the main screen opens the Automation panel
  (shows Machine ID + key box). Once on, an "Automation" button appears on the
  home screen and a lightning icon in the workspace header; client settings
  gain "Tally company for each financial year".
- Tests: backend test with a fake Tally server + the real Colloq GSTR-2B
  sample (31 checks pass); UI checked in headless Chrome with a mocked bridge.

## Session Log — 2026-12-03 (moved to Linux; Windows-free builds)

- The Windows PC is no longer used day to day. The project now lives on the
  user's external SSD at `/run/media/bharadwaj/SSD/Projects/gst_recon_tool`
  (Linux). The old Windows install is still on this PC's Windows partition
  (`C:\Users\bhara\Projects\gst_recon_tool`, mount read-only with
  `udisksctl mount -b /dev/nvme0n1p3 -o ro`).
- **Signing key:** `vendor_tools/vendor_private_key.pem` was briefly thought
  lost; found on the Windows partition and verified against
  `VENDOR_PUBLIC_KEY_HEX`. Copies now: Windows partition + SSD. Keep a third,
  offsite copy (password manager / encrypted cloud). Never rotate it without
  keeping the old public key accepted, or every activated customer breaks.
- **Builds no longer need Windows:** `.github/workflows/release.yml` builds the
  PyInstaller app + Inno Setup installer on GitHub's `windows-latest` runner
  and publishes the Release when a `vX.Y.Z` tag is pushed. The tag must equal
  `APP_VERSION` in `webapp/api.py` and `MyAppVersion` in `installer.iss`
  (workflow fails fast otherwise). New release flow from Linux:
  bump both versions -> commit -> `git tag vX.Y.Z && git push origin master vX.Y.Z`.
- `GST-Reconciliation-Tool.spec` is now tracked in git (un-ignored), since CI
  needs it and it carries the `web\<relpath>` datas-rebasing fix.
- Runs on Linux for local testing: pywebview GTK/WebKit2 backend, fingerprint
  `linux:<machine-id>`, data in `~/.local/share/GSTReconTool`. Launcher
  `run_linux.sh` (git-excluded), venv `~/.venvs/gst_recon` (venvs can't live on
  the exFAT SSD).

## Session Log — 2026-07-24 continued (v1.1.0 → v1.1.2: post-release fixes)

Same-day follow-up after the v1.1.0 credit/debit note feature shipped, driven by
the user actually using it against real data and reporting issues (with
screenshots, saved under `debug/` — gitignored, user's own working files).

1. **v1.1.1** — Pending-conflict views (both `ConflictResolutionDialog` in the
   GUI and the `Pending_Conflicts`/`Notes_Pending_Conflicts` Excel sheets) added
   a Particulars/supplier-name column, since GSTIN + invoice/voucher number
   alone wasn't enough to identify a conflict at a glance. Also added an in-app
   "What's New" button/window (`ChangelogWindow`, backed by a `CHANGELOG`
   constant in `gui.py`) plus an `APP_VERSION` constant shown in the title bar —
   there was no in-app version/changelog visibility before this.

2. **v1.1.2, bug report #1 — "GST Sales" rows falsely reconciled.** The user's
   real Credit Note Register (and potentially Debit Note Register) contains
   rows that are actually **sales-side** transactions (Tally exports every
   ledger touched by that voucher type register, including a 'GST Sales'
   column for rows unrelated to purchases). These were being parsed and
   reconciled as if they were purchase-side notes, showing up as false
   "only in Note Register" mismatches since GSTR-2B's B2B-CDNR only covers
   inward supplies. Fixed in `parse_note_register`: any row with a populated
   'GST Sales' cell is now skipped at parse time. Verified against the user's
   real Credit Note Register file: excludes exactly 10 rows, all of which had
   otherwise-valid GSTIN/date/refno (i.e. weren't already being dropped for
   another reason).

3. **v1.1.2, bug report #2 — a real GSTR-2B/Note Register match showed as
   unmatched.** Root-caused by reproducing with the user's own files
   (`sample_data/`): the pipeline logic itself was correct — the same voucher,
   run in isolation against MAY-GSTR2B.xlsx + Credit Note Register, landed in
   `matched_clean` as expected. The user's production database had multiple/
   repeated GSTR-2B uploads for testing; re-uploading the correct file fixed it
   (consistent with `get_merged_gstr2b_cdnr_notes`'s "latest snapshot wins"
   dedup behaving as designed once given complete data). **No code changed for
   this one** — confirmed working-as-intended, not a bug.

4. **v1.1.2, bug report #3 — "Portal Generation Date" showing n/a.** Also
   root-caused by inspecting the user's actual files: some GSTR-2B downloads
   (`APR25-GSTR2B.xlsx`, `MAY-GSTR2B.xlsx`, and apparently `JUNE`/`DEC25` too)
   genuinely have only `['B2B', 'B2B-CDNR']` sheets — **no 'Read me' sheet at
   all** — while others (`SEP25`, `OCT25`, `JULY`, `MAR26`) do. This is a GST
   portal export-format difference (the user confirmed: "some clients opt for
   the new format, some stayed with the old one"), not a parsing bug — checked
   both the B2B sheet's own header rows and the xlsx file's core.xml properties
   for a recoverable date; neither carries it (core.xml `created`/`modified`
   just reflects local file-copy time, not the portal's generation event, so
   it's actively misleading and was NOT used). Considered inferring an
   approximate date from the max `GSTR-1/IFF/GSTR-5 Filing Date` across rows
   (would land within ~1-2 days of the real generation date based on the
   sample data) but the user suggested manual entry instead — simpler and
   doesn't risk a silently-wrong inferred value. Built `GenerationDateDialog`:
   prompts (batched, one dialog per multi-file upload rather than one popup per
   file) when a GSTR-2A/2B upload is missing the date, with "Today"/
   "Yesterday" quick-fill buttons per row since that's very likely correct for
   how these files get downloaded and immediately uploaded. Also added a
   "Set Generation Date..." button in the History tab's snapshot section for
   fixing already-uploaded snapshots stuck at n/a. New db function:
   `update_snapshot_generation_date(snapshot_id, generation_date)`.

5. **v1.1.3 — installer "Start fresh" option.** New `[Tasks]` checkbox in
   `installer.iss`, unchecked by default: "Start fresh — do NOT carry forward
   clients, uploads, or reports saved by a previous install on this computer."
   When checked, a `[Code]` `CurStepChanged(ssPostInstall)` handler archives
   (timestamped rename, matching `security.reset_password_lock()`'s existing
   behavior/naming — not a delete) `security.json` and `gst_recon.db.enc` under
   `%LOCALAPPDATA%\GSTReconTool\`, forcing a fresh PIN setup on next launch.
   Deliberately does NOT touch `license.json` (the activation key) — verified
   by reading `licensing.py`: activation is keyed purely to
   `security.get_machine_fingerprint()`, stored in its own file, with no
   dependency on the password-derived key or the encrypted DB, so re-activation
   is never required by a fresh start. Confirmation `MsgBox` before proceeding
   (`NextButtonClick` on the tasks page) since this is a real, if archived-not-
   deleted, action a user could trigger by mistake. Verified the Pascal script
   compiles cleanly (ISCC does real semantic checks, not just syntax — caught
   an invalid `sLineBreak` identifier during iteration) but could NOT
   dynamically test the compiled installer's actual run behavior: Windows
   Defender quarantined a disposable unsigned test build as a
   "virus/potentially unwanted software" before it could even execute — a
   live, first-hand demonstration of the exact SmartScreen/AV reputation
   problem flagged in the deferred app-redesign discussion below. **If
   anything about the fresh-start checkbox misbehaves in practice, that's the
   one piece of this change that only got static verification, not a live
   run — worth a manual click-through test before relying on it with a real
   client machine.**

6. **v1.1.4 — first-run PIN setup was completely blocked on some displays.**
   User-reported with a screenshot: the "set a PIN" screen showed the title,
   description, and "New PIN" field, then just... stopped. No "Confirm PIN"
   field, no submit button. Root cause: `ActivationScreen` and `LoginScreen`
   both used a hardcoded `.geometry("WxH")` pixel size with
   `resizable(False, False)`. `_apply_dpi_scaling()` scales fonts/padding to
   match the real display DPI, but never touches these hardcoded geometry
   strings — on a scaled display, the actual content needs more vertical room
   than the fixed window allows, silently pushing the bottom of the form below
   the visible, non-resizable window with **no scrollbar and no way to
   resize** into view. `_add_client_dialog` had the identical pattern
   (same risk, not yet reported). Fixed with a new shared
   `_fit_window_to_content(window, min_w, min_h)` helper — calls
   `update_idletasks()` then sizes the window to its real `winfo_reqwidth()`/
   `winfo_reqheight()` (which correctly reflects whatever the DPI scaling
   actually produced) instead of a hardcoded guess, called after all widgets
   are packed rather than before. Applied to `ActivationScreen`,
   `LoginScreen`, `_add_client_dialog`, and (proactively, same latent risk
   even though not reported) `GenerationDateDialog` from v1.1.2. Verified by
   launching `LoginScreen` directly in first-run mode and screenshotting —
   Confirm PIN + submit button both fully visible after the fix, confirming
   the specific reported symptom is resolved.

### In progress: pywebview-based UI redesign (separate `webapp/` folder)

Picked up the deferred app-redesign discussion (see below) and got a decision:
**keep the Python backend entirely untouched, rebuild the UI as an HTML/CSS/JS
frontend running inside a `pywebview` window** (native OS window via
Windows' WebView2/Edge-Chromium engine, no internet required, no browser
chrome visible — looks like a native app). User's own idea, validated as a
strong fit over the previously-discussed PySide6/qfluentwidgets option because
HTML/CSS gives far more design flexibility for the "modern UI with animations/
effects/notifications/icons" priority, while still reusing 100% of the
existing business logic.

**Hard constraint from the user: nothing in the existing `app/` folder, or any
existing file, gets modified.** All new code lives in a new top-level
`webapp/` folder (sibling to `app/`), which only *imports* `app.db`,
`app.security`, `app.licensing` etc. as a library. The old Tkinter app
(`main.py` -> `app/gui.py`) keeps working unmodified and un-touched throughout
this rewrite — the two apps coexist until the new one is feature-complete.

**Stack decided:**
- Frontend: vanilla HTML/CSS/JS, no Node/build-step framework. Alpine.js
  (vendored locally at `webapp/web/js/alpine.min.js`, fetched once via curl
  during dev, ships offline) for reactivity without a bundler.
- Charts: Chart.js planned for later phases (replacing matplotlib) for
  animated/interactive charts — not yet added.
- Icons: a small self-hosted subset of Lucide SVGs, inlined as JS template
  strings in `webapp/web/js/icons.js` (`icon('name')` helper) — no CDN/font
  dependency.
- Bridge: pywebview's built-in `js_api` (`webapp/api.py`'s `Api` class) —
  JS calls `pywebview.api.method_name(...)`, gets a Promise resolving to
  whatever the Python method returns (JSON-serialized automatically). No
  separate Flask/FastAPI server process.
- Packaging: same PyInstaller pipeline as today, extended later to bundle
  `webapp/web/*` as data files. `pywebview>=6.0` added to a *separate*
  `webapp/requirements.txt` (not the root `requirements.txt`, to keep the two
  apps' dependency lists cleanly separated during coexistence) — installed via
  `pip install pywebview` into the same shared `.venv` (unavoidable single
  touchpoint; doesn't modify any existing file).

**Original phased plan** (agreed with user, Phases 1-2 built as tabs — see
below): 1. Foundation, 2. Upload tab + conflicts, 3. History tab, 4.
Reconciliation tab, 5. Past Reports tab, 6. polish/animations, 7. packaging +
release. **Superseded after Phase 2** by an IA redesign the user asked for
directly (see "IA redesign" entry below) — there is no tab bar anymore, so
phases 3/4/5 as originally scoped (separate History/Reconciliation/Past
Reports *tabs*) don't apply as planned; their functionality landed instead as
part of the redesign (History as a sidebar accordion; Reconciliation +
Past Reports merged into one main-content view). Remaining open items:
Chart.js Insights (category-detail drill-down / charts, not yet built in the
new app), native notifications, and Phase 7 packaging/release.

**Phase 1 is DONE and verified working** (`webapp/`):
- `requirements.txt` — `pywebview>=6.0` (installed into the same shared `.venv`)
- `__init__.py` — empty, makes `webapp` a proper package
- `web/css/app.css` — full design system: light/dark CSS variables (brand
  blue matches the existing report's `#1F4E78`), buttons/inputs/tables/
  modals/toasts/badges, animations (`rise`/`pop`/`fade`/`toast-in`/`spin`)
- `web/js/alpine.min.js` — vendored Alpine.js 3.14.1 (fetched via curl during
  dev, ships offline)
- `web/js/icons.js` — ~20 self-hosted Lucide icons, `icon('name')` helper
- `web/index.html` + `web/js/app.js` — the actual screens: activation
  (machine ID + copy button + key entry), login/PIN setup+unlock (branches on
  `needs_pin_setup`, matches old app's two modes exactly), main shell
  (sidebar client list + search + Add/Delete, header with What's New +
  disabled conflict buttons, 4-tab nav with Phase-2+ placeholder cards), Add
  Client modal, Delete Client confirm modal, Changelog modal, toast
  notifications (auto-dismiss, success/error/info variants)
- `api.py` — `Api` class: `get_bootstrap_state()`, `activate()`, `unlock()`,
  `list_clients()`, `add_client()`, `delete_client()`, `get_changelog()`.
  Deliberately duplicates a small `APP_VERSION`/`CHANGELOG` rather than
  importing `app.gui`'s (would pull in Tkinter + matplotlib for two
  constants — not worth it for a decoupled new app).
- `main.py` — pywebview entry point (`python webapp/main.py` from repo root)

**Critical non-obvious finding, will affect every future phase**: pywebview
invokes `js_api` methods (JS calling into Python) on a worker thread that
**differs call-to-call** — confirmed empirically, not something to assume away.
`app/db.py`'s sqlite3 connection is opened once (in `unlock_or_init`, on
whatever thread first calls it) and — per Python's sqlite3 module — can only
be touched from that same thread afterward. Without a fix, the very first
`list_clients()` call after `unlock()` throws
`sqlite3.ProgrammingError: SQLite objects created in a thread can only be
used in that same thread`. Real bug, not a test artifact — caught by
actually running the full flow (screenshots alone wouldn't have caught it,
had to check for exceptions in the process output too). Since `app/db.py`
can't be touched (`sqlite3.connect(..., check_same_thread=False)` would be
the fix if it could be), solved from the `webapp/` side instead:
`api.py`'s `Api` class owns a `ThreadPoolExecutor(max_workers=1)`, and a
`@_threaded` decorator marshals any method touching `db.*` onto that one
dedicated worker thread, guaranteeing thread affinity regardless of which
thread pywebview happened to call from. **Every new `Api` method added in
later phases that touches `db.py` (directly or via `security.py`) must be
decorated `@_threaded`** — easy to forget and the failure mode only
surfaces at runtime on the second+ call, not the first, since the first
db-touching call is whatever thread happens to open the connection.

Verified end-to-end by scripting the full flow (not just screenshotting a
static screen): real activation using the vendor's actual signing key
(`vendor_tools/generate_license.py`) against this machine's real fingerprint,
PIN setup, landing on the main shell, adding a client via the modal, seeing
it appear in the sidebar + a success toast, opening the changelog modal —
all via `Alpine.$data(root).<method>()` calls through pywebview's
`evaluate_js`, with screenshots at each step. No mocking of the pywebview
layer itself, only `db.get_data_dir()`/`security.get_data_dir()` redirected
to a scratch folder (same pattern used for testing the Tkinter app all
session).

**Phase 2 is DONE and verified working** (`webapp/`):
- `api.py` — new methods: `upload_gstr2a()`/`upload_purchase()`/`upload_note(note_type)`
  (each opens a native multi-select file dialog via `self._window.create_file_dialog`,
  then hands the chosen paths to an `@_threaded` `_process_*_uploads` helper that
  mirrors the old GUI's parse → `db.add_*` → log-lines flow exactly, including the
  B2B-CDNR credit/debit-note side-load on GSTR-2A/2B upload); `list_pending_conflicts`/
  `resolve_conflict`/`resolve_all_conflicts` (entity-parameterized: `'purchase'` or
  `'note'`, one set of methods serves both like the old `ConflictResolutionDialog`
  did); `set_generation_dates(entries)` (batch save, all-or-nothing DD/MM/YYYY
  validation before writing any row, same as the old `GenerationDateDialog`).
  **Important split**: the file-dialog-opening wrapper methods (`upload_gstr2a` etc.)
  are deliberately NOT `@_threaded` — `create_file_dialog` needs to talk to the OS
  toolkit and pywebview handles that regardless of calling thread — only the
  actual `db.py`-touching `_process_*` helpers are, keeping the thread-affinity
  rule from Phase 1 intact.
- `web/index.html` / `web/js/app.js` — Upload Data tab (4 step cards + a
  scrolling monospace upload log, mirroring the Tkinter tab's copy almost
  verbatim), wired the header's Resolve Purchase/Note Conflicts buttons, added
  the Conflict Resolution modal (checkbox-select rows, Overwrite/Ignore
  Selected, Overwrite/Ignore All with an inline confirm banner instead of a
  blocking `confirm()` — deliberately avoided native JS dialogs inside the
  embedded webview) and the Generation Date modal (Today/Yesterday quick-fill
  per row, batched save).
- `web/css/app.css` — `.modal-xl` (1080px, for the conflict table's 11 columns),
  `.upload-step-num`/`.upload-log`, `.inline-confirm`, `.gen-date-rows`.

Verified two ways:
1. **Backend, headless, against real sample data** (`sample_data/`): scripted
   `Api._process_gstr2a_uploads/_process_purchase_uploads/_process_note_uploads`
   directly (bypassing the file dialog) against the actual APR25/MAY-GSTR2B,
   APR25-PUR, and Credit/Debit Note Register files — correct row counts, correct
   dedup on re-upload (582/582 rows skipped second time), correct B2B-CDNR
   side-load. Then synthesized a same-invoice/different-amount row via `db.
   add_purchase_batch` to force a real `pending_conflict` and exercised
   `list_pending_conflicts` / `resolve_conflict` / `resolve_all_conflicts` /
   `set_generation_dates` (both the reject-bad-date and save-good-date paths)
   end to end.
2. **Full GUI, scripted** (same `Alpine.$data(...)` + `evaluate_js` + screenshot
   technique as Phase 1's verification): real activation, PIN setup, add
   client, Upload tab render, conflict modal (empty state, populated state,
   row-select, bulk-confirm banner), generation-date modal with quick-fill —
   all via a real running `pywebview` window, checking `window.__lastError`
   after each step. **Caught one real bug this way**: the bulk-confirm banner
   (`.inline-confirm`) had no explicit text color, so in dark mode `var(--text)`
   (near-white) sat on the banner's light-amber background and was essentially
   unreadable — fixed with a fixed dark text color on that element specifically
   (same reasoning as the existing `.badge-amber` treatment). Screenshots also
   surfaced a false alarm worth remembering: a screenshot taken immediately
   after a state change can race the CSS `fade`-in animation (150ms) and catch
   the modal at ~0% opacity even though the DOM/state is already fully correct
   — not a real bug, just means test scripts need a short sleep after opening
   a modal before screenshotting it.

### IA redesign — client picker + sidebar workspace (replaces the tab bar)

Right after Phase 2 shipped, the user asked to restructure the navigation
directly (not a phase originally planned this way): no more tab bar; a
full-screen client picker as the post-PIN home screen; a per-client
"workspace" with uploads + history moved into the sidebar; main content
merged into "Generate New Report" + "Past Generated Reports". Implemented and
verified working (`webapp/`):

- **Client picker (`screen === 'main' && !selectedClientId`)** — full-screen
  grid of client cards (avatar, name, GSTIN), search box, What's
  New/Manage Clients/Add Client actions in a header. Clicking a card calls
  `selectClient(id)` and enters the workspace. "Manage Clients" (the existing
  Phase-1 modal, untouched) is still where add/edit/delete actually happens —
  the grid itself is just for browsing/selecting.
- **Client workspace (`screen === 'main' && selectedClientId`)** — sidebar +
  main content, replacing the old always-visible client-list sidebar:
  - Sidebar: app logo/brand at the top (matches the picker), a "‹ All
    Clients" back button (`backToClients()`), then 4 upload buttons — one per
    file type, each an icon-chip + title + subtitle, color-coded via a
    `type-gstr2a`/`type-purchase`/`type-credit`/`type-debit` class (blue/
    green/amber/red icon-chip backgrounds) so they're visually distinct even
    though (per user feedback) they all use the same `upload` icon glyph —
    distinction is by color only, not icon shape. Below that, a collapsible
    "History" accordion (`historyExpanded`, toggled by `toggleHistory()`)
    showing a new `Api.get_history(client_id)` merge of all 3 upload-history
    tables (GSTR-2A/2B snapshots, Purchase batches, Note batches) sorted by
    upload time, each row with inline Download/Delete icon-buttons (trash
    swaps to a confirm/cancel pair inline, no native `confirm()`) and, for
    GSTR-2A/2B rows missing a portal generation date, a "Set generation date"
    link reusing the existing gen-date modal. Lazy-loaded on first expand,
    refreshed after every upload and after any generation-date save.
  - Main content: "Generate New Report" (FY dropdown from the new
    `Api.list_available_fys`, "Generate Report" button that opens a native
    Save dialog then calls `Api.generate_report` → `service.
    export_fy_reconciliation` — the exact same function the old Tkinter
    Reconciliation tab's "Export Full Report to Excel" used, so report
    content/formatting is unchanged — and shows the result's category counts
    inline) and "Past Generated Reports" (table from the new `Api.
    list_reports`, wrapping `db.list_recon_runs`, with an "Open" button per
    row that calls `Api.open_report` → `os.startfile`, disabled if the file
    no longer exists on disk).
  - The Resolve Purchase/Note Conflicts buttons stay in the main-header, now
    unconditionally enabled (always inside a selected client's workspace when
    visible, so the old `:disabled="!selectedClientId"` guard was removed).
- **`api.py` additions**: `get_history`, `download_history_item` /
  `_process_download_history_item`, `delete_history_item`,
  `list_available_fys`, `generate_report` / `_process_generate_report`,
  `list_reports`, `open_report`, plus a small `_get_client` threaded helper.
  Same file-dialog-vs-`@_threaded` split as Phase 2's upload methods.
  Switched the whole file from the deprecated `webview.OPEN_DIALOG` /
  `SAVE_DIALOG` constants to `webview.FileDialog.OPEN`/`.SAVE`.
- Removed now-dead CSS from the old tab/sidebar-client-list UI (`.tabs`,
  `.tab`, `.client-list`, `.client-item`, `.sidebar-actions`, the old
  `.upload-step-num`/`.upload-log*` from the Upload tab) and added the new
  picker/workspace styles (`.client-picker`, `.client-grid`, `.client-card`,
  `.upload-btn` + per-type color variants, `.history-*`, `.report-summary`).

**Two bugs caught by verification, both fixed**:
1. Same dark-mode-contrast class of issue as Phase 2's inline-confirm banner:
   the native `<select>` dropdown popup (Financial Year picker) rendered with
   the OS/Chromium default (dark text) regardless of the page's dark theme,
   reported directly by the user while watching a test run live. Fixed with
   an explicit `select.input option { background: var(--surface); color:
   var(--text); }` rule — Chromium/WebView2 honors `<option>` styling even
   though the popup itself is otherwise browser-chrome-rendered.
2. The sidebar History row's "Set generation date" link was rendered (just
   `x-show`-hidden, not `x-if`-removed) for every row regardless of kind —
   harmless for a real mouse click (CSS `display:none` blocks pointer
   events) but sloppy: an automated test's blind `querySelector('.link-btn')`
   found the *first* matching element in DOM order regardless of visibility
   and triggered the wrong row's dialog. Switched to `<template x-if>` so
   non-`gstr2a` rows don't render the link element at all.

Also two more direct user-feedback rounds after the first pass, both applied:
sidebar top now shows the app logo (was just the back button) since the
client name/GSTIN is redundant there — it's already in the main-header; and
all 4 upload buttons + history-row icons were unified to the same `upload`
glyph (were `download`/`upload`/`plus`/`file` before) per the user's explicit
preference for color-only differentiation.

**Follow-up round, same session**: user added a light/dark toggle button
request plus a real screenshot (`debug/Screenshot (8).png`, gitignored) showing
the 4 sidebar upload-button *titles* invisible (black-on-dark). Root cause:
`<button>` elements don't inherit `color` from ancestors in browsers (their
own UA stylesheet sets a default, effectively black) — `.upload-btn-sub` had
an explicit `color: var(--text-faint)` so it was fine, but `.upload-btn-title`
and the `.upload-btn` button itself never got an explicit color, so titles
fell back to the browser default. Fixed by adding `color: var(--text)` to
`.upload-btn` itself. Re-checked every other custom (non-`.btn`) button in the
app for the same gap (`.history-toggle` already had explicit color, so it
wasn't affected) — this class of bug is specific to *unstyled* buttons, not a
CSS-variable/dark-mode problem like the earlier `.inline-confirm` and
`<select>`-option fixes.

Added the theme toggle: `theme` (`'light'`/`'dark'`/unset-follows-system) in
`app.js`, persisted to `localStorage['theme']`; an inline script in
`index.html`'s `<head>` applies any saved value to `<html data-theme>` before
first paint (the CSS already had light/dark override blocks keyed on
`data-theme`, unused until now) so there's no flash of the wrong theme on
launch. `isDark` getter falls back to `prefers-color-scheme` when the user
hasn't chosen explicitly. Sun/moon icons added to `icons.js`; toggle button
placed in both the picker header and the workspace main-header (sun icon when
currently dark = "switch to light", moon when currently light = "switch to
dark").

Verified with the same two-pronged approach as Phase 1/2 (headless backend
script against real `sample_data/` exercising every new `Api` method
including a deliberate FY-with-no-data failure path, plus a scripted GUI run
with screenshots at each step checking `window.__lastError`) — both scripts
are throwaway, left in the session's scratchpad, not part of the repo.

### Follow-up round, same session: default report folder, rename, multi-window, notification drawer

A dense back-to-back round of user-driven feature requests (not a planned
phase), all implemented and verified:

1. **Per-client default report folder.** Manage Clients has a new "Default
   Report Location" field (add + edit forms, native folder picker via
   `Api.pick_folder()`). When set, `generate_report()` saves straight there
   with no save dialog; otherwise the dialog still appears (backward
   compatible). Storage: **not** a new column in `app/db.py`'s schema source
   -- `Api._ensure_webapp_columns()` runs a runtime `ALTER TABLE clients ADD
   COLUMN default_report_dir TEXT` on `db.get_conn()` once per unlock
   (idempotent, checked via `PRAGMA table_info`), mirroring db.py's own
   lazy-migration pattern (its `fy_label` backfill) instead of editing
   db.py's source, per this rewrite's hard constraint. `db.get_client()`/
   `list_clients()` already `SELECT *`, so the new column shows up in both
   with no other db.py touch needed.

2. **Rename a past report.** `Api.rename_report(run_id, new_name)` actually
   renames the `.xlsx` file on disk (same folder) and updates
   `recon_runs.report_path` via raw SQL (same "no db.py update fn, use
   get_conn() directly" pattern as `update_client`). Sanitizes Windows-illegal
   characters, keeps/adds `.xlsx`, refuses to silently overwrite an existing
   file. Past Generated Reports table has an inline rename (pencil icon ->
   text input -> save/cancel), no dialog.

3. **Multi-window ("one window per client").** Each client card in the
   picker has an "open in new window" icon (`Api.open_client_window`) that
   spawns a second OS window landed directly on that client's workspace.
   Critical change this required: `_DB_EXECUTOR` (the single worker thread
   db.py's sqlite3 connection is pinned to) moved from a **per-Api-instance**
   attribute to a **module-level singleton** in `api.py` -- every window gets
   its own `Api` instance (each needs its own `self._window` for file
   dialogs), but they all now funnel db-touching calls through the same
   thread regardless of which window instance issued the call. Without this
   change, a second window's first db call would open a second
   sqlite3-thread-affinity conflict, reproducing the exact bug Phase 1 fixed.
   A new window also skips the PIN prompt if the process is already unlocked
   (`get_bootstrap_state().already_unlocked`, backed by `db.is_unlocked()`)
   since it's the same in-memory connection either way. `main.py` restructured
   around a shared `_open_window()` helper and an `_open_client_window()`
   callback wired into every `Api` via `set_window_opener()`.
   **Per user decision**: clicking a card still opens in the *same* window by
   default (picker -> workspace navigation unchanged) -- the new-window icon
   is an additional explicit action, not the default. Also per a later user
   message, the workspace sidebar's "‹ All Clients" back link was **removed
   entirely** ("since having one window per client, there is no point") --
   there is now no in-window way back to the picker; `backToClients()` was
   deleted as dead code. Window now launches **maximized** by default
   (`maximized=True` in `webview.create_window`).

4. **Conflicts moved out of a modal, into the right-side notification
   drawer, as cards.** Per explicit user decision (asked directly rather than
   guessed): conflict resolution is the *only* modal that moved -- Manage
   Clients and the Generation Date dialog stay as centered modals (short
   one-time forms, not something reviewed over time). The old `.modal-xl`
   checkbox-table `ConflictResolutionDialog`-style UI is gone; conflicts now
   render as `.conflict-card`s (ref no, particulars, GSTIN, stored→new gross)
   directly inside a new right-side sliding drawer (`.right-drawer`, always
   in the DOM with a `transform: translateX(100%)`→`translateX(0)`
   transition + a `.drawer-backdrop` fade, so it animates instead of popping;
   closes on backdrop click or its own × button). Each card has per-row
   Overwrite/Ignore; each entity group (purchase / note) also has an
   "Overwrite all / Ignore all" link that shows an inline confirm banner
   (reusing the `.inline-confirm` component from Phase 2) before calling
   `resolve_all_conflicts`. The header's two "Resolve Purchase/Note
   Conflicts" buttons are gone, replaced by a single bell icon
   (`notif-badge`, red count, hidden at 0) backed by a new cheap
   `Api.get_conflict_counts()` (counts only; full row detail is fetched
   on-demand only when the drawer actually opens, via `openNotifDrawer()`).
   The same right-drawer component is reused for a second purpose: an info
   icon (replacing the old "What's New" text button) opens it with a
   `drawer-tabs` switcher between "What's New" (the existing changelog data)
   and a new "User Guide" tab (static in-app help text covering clients,
   uploads, conflicts, history, reports, multi-window, and theme).

5. **`localStorage` persistence fix.** Found while addressing "remember the
   last theme choice": pywebview defaults `private_mode=True`, which wipes
   `localStorage` (and cookies) on every app restart -- so the Phase-2.x
   theme toggle *looked* like it worked within a session but silently reset
   on next launch. Fixed with `webview.start(..., private_mode=False)` in
   `main.py`. Verified empirically with two sequential subprocess launches
   sharing a `storage_path`, confirming a value written in process 1 reads
   back correctly in process 2 (matters because `html=` inline content runs
   in an opaque origin where `localStorage` throws `SecurityError` --
   verification must load via a real `file://` path like the app does, not
   inline HTML, or the test is meaningless).

**Two more feature ideas raised, deliberately not started, both "someday"
maybes, not committed to**: emailing reports out from the app, and
cloud-backup/sync (e.g. Google Drive) plus a license-export flow for moving
to a new PC. Told the user both need real design discussion before touching
code (auth, credentials storage, conflict handling for sync, etc.) --
noted here so the context isn't lost, not because either is scheduled.

### Follow-up round, same session: one-window-per-client dedup + in-workspace Settings

Two more user requests after trying the multi-window feature:

1. **A client can no longer be open in two windows at once.** New
   module-level dict in `api.py`, `_client_windows = {client_id: window}`
   (same "module-level not per-Api-instance" reasoning as `_DB_EXECUTOR` --
   shared across every window's `Api` instance in the process).
   `Api.register_window_client(client_id)` is called once by the frontend's
   `selectClient()` the moment a window commits to a client (covers both the
   first window's normal card click and a spawned window's initial-client
   jump), and registers `window.events.closed += <cleanup>` so the entry is
   dropped automatically when that window closes -- no polling needed.
   `open_client_window()` now checks this dict first: if the client already
   has a window, it calls `.restore()` + `.show()` on the *existing* window
   instead of spawning a duplicate, and returns `focused_existing: True/False`
   so the frontend can toast accordingly. The picker's client cards read a
   new `Api.get_open_client_ids()` (frontend state `openClientIds`, refreshed
   on `enterMainApp()` and again on the native `window` `focus` event so a
   window idling on the picker notices if another window opens/closes a
   client meanwhile) -- an already-open client's card is dimmed with an
   "Open in another window" badge and `pickClient()` blocks the click with a
   toast instead of navigating (`selectClient()` itself has no such guard,
   since it's also reused for the initial-client-jump path that Python has
   already cleared).
2. **Client Settings, inside the workspace.** A new settings icon in the
   workspace header opens the same right-drawer component (third
   `rightDrawer` value, `'settings'`) with editable Name/GSTIN/Default Report
   Location for the *current* client -- reuses the existing `update_client`
   API method (no new backend endpoint needed) via new dedicated
   `settingsName`/`settingsGstin`/`settingsReportDir`/`settingsError` state
   and `openSettingsDrawer()`/`saveClientSettings()` methods (kept separate
   from the Manage Clients modal's `mcEdit*` fields/`saveEditClient()` even
   though they do almost the same thing, since the two edit contexts have
   different exit behavior -- conflating them risked one flow's cleanup step
   firing in the other's context). This also closes a gap from the earlier
   "remove All Clients back-link" change: since a workspace window can no
   longer reach the picker (and therefore never reaches Manage Clients),
   Settings is now the only way to edit a client's own name/GSTIN/report
   folder from inside its own window.

Verified with a headless backend script (a `FakeWindow` stand-in exercising
register/focus-vs-spawn/close-cleanup end to end, plus `update_client` via
the settings path) and a scripted GUI run (blocked-click toast count,
settings drawer prefill/save, drawer auto-closes after save, zero JS errors
throughout) -- both scripts stayed in the session scratchpad, not the repo.
**Screenshot-based visual verification was abandoned partway through this
session**: `ImageGrab` bbox capture twice grabbed an unrelated on-screen
window instead of the test app (once exposing the user's real WhatsApp Web
content, which was flagged to the user and not used for anything) --
happened with both maximized and explicitly-positioned non-maximized test
windows, so it isn't a maximized-window-geometry quirk specifically, more
likely a focus/z-order issue with this environment. Fell back to DOM-state
assertions only (`window.evaluate_js` reads of Alpine state + real API
return values cross-checked against each other) for the remainder of the
session -- worth knowing before trying screenshot-based UI verification
again on this project.

### Follow-up: delete a past report

`Api.delete_report(run_id)` -- removes both the `recon_runs` row and the
`.xlsx` file on disk. Deliberately keeps them in sync: if the file exists but
can't be removed (locked/open in Excel -- `OSError`), the row is left alone
too and an error is returned, rather than deleting the row and leaving an
orphan file un-tracked. A missing file (already deleted some other way) or a
`run_id` that's already gone are both treated as a harmless no-op, `ok: True`.
Past Generated Reports gets a trash icon per row with the same inline
confirm/cancel swap used for History-item delete (no modal, no native
`confirm()`) -- `reportDeleteConfirm` (holds the pending run_id) +
`deleteReport()`. Verified headless (including the locked-file case, using a
real open file handle on Windows to force `os.remove` to fail) and via a
scripted GUI run confirming the confirm-step doesn't delete prematurely.

### Follow-up: Past Generated Reports as cards, with search/sort

Replaced the `table.grid` layout with a `.report-grid` of `.report-card`s
(same visual language as `.client-card`/`.conflict-card`) -- each card:
green file-spreadsheet icon, filename (inline rename still there, unchanged
from before), run date/FY/purchase-as-of meta line, summary badges, and
Open/Delete actions (Delete uses the same confirm/cancel inline swap as
before, just restyled as `.btn-danger` text buttons instead of icon-only, to
fit the card's action row). Added a search box + sort `<select>`
(`reportSearch`/`reportSort`, backing a new `filteredSortedReports` getter --
searches filename + FY label, sorts by date asc/desc or name asc/desc) above
the grid; search box and sort control only render once there's at least one
report, and there's a distinct empty state for "no reports at all" vs. "no
reports match your search". The Open button's icon changed from `download`
to a new hand-authored `fileSpreadsheet` icon (Lucide-style file + grid-lines
glyph, tinted green) added to `icons.js` -- not the literal Excel logo
(trademark), just a generic spreadsheet glyph that reads as "Excel-like".
History's own "Download" button still correctly uses the original `download`
icon -- different feature, intentionally untouched.

Verified with a scripted GUI run: generated + renamed 3 reports to
alphabetically/temporally distinguishable names, confirmed cards render
(`.report-card` present, no `table.grid` anywhere on the page), search
narrows to the matching one, both name and date sort orders come back
correct, and the rename/delete affordances still work inside the new card
layout.

### Follow-up: report-card polish + a real CSS bug + Messages in the drawer

User feedback on a real screenshot (`debug/Screenshot (9).png`, gitignored)
caught two things and asked for a third:

1. **Report card redesign.** Background changed from the muted `--surface-2`
   tint to plain `--surface` (matches the outer `.card`, no longer looks
   "dull"/boxed-within-a-box). Filename display now strips the `.xlsx`
   extension and uppercases it (`test.xlsx` -> `TEST`) via a new
   `reportDisplayName()`; the real filename (with extension) is still there
   as the element's `title` tooltip, and `reportFilename()` (unstripped) is
   still what search/sort/rename-prefill use internally. The always-visible
   `badge-red/amber/green` count row is gone -- replaced by three small
   colored dots (`.dot-red/amber/green`, only the ones with a nonzero count
   render) with the full "Mismatches: N · Probable: N · Matched: N" text
   only as a `title` tooltip, so it's zero visual noise until you hover.
   Rename/Delete moved off the card face entirely into a kebab
   (`icon('moreVertical')`, new in `icons.js`) menu top-right
   (`reportMenuOpenId`, closes on outside click); delete still confirms
   inline (`.inline-confirm`, same component used for bulk conflict
   actions) rather than a popup. **The Open button is gone** -- per a
   same-turn follow-up message, the whole card is now the open action
   (`handleReportCardClick()`, guarded so it's a no-op while renaming/
   confirming-delete/kebab-open, and shows a toast instead of opening if
   `file_exists` is false). The date/FY/purchase-as-of meta line moved to a
   `.report-card-footer` at the bottom (bordered off, per another same-turn
   follow-up: "have that as footer").
2. **Real toast-overflow CSS bug, not a request**: `.toast-msg` had no
   `min-width: 0`, so as a flex child of `.toast` it refused to shrink below
   its content's intrinsic width -- a long unbroken string (a Windows file
   path with no spaces, from the delete-file-locked error) blew straight
   through the toast's fixed 320px box instead of wrapping. Fixed with
   `min-width: 0` + `overflow-wrap: anywhere`. Applied the identical fix to
   the new `.notif-message-text` (see below) preemptively, same failure mode.
3. **Messages tab in the notifications drawer.** The bell's drawer now has
   `drawer-tabs` (Conflicts / Messages, mirroring the info drawer's
   What's-New/User-Guide tabs) instead of jumping straight to conflict
   cards. `toast()` now also unshifts every message (success/error/info,
   capped at 50) into a new `notifMessages` array, so anything that would've
   otherwise vanished after 4 seconds -- errors especially -- stays
   reviewable. Conflicts tab behavior/content unchanged, just now one tab
   among two instead of the drawer's only content.

Verified with a scripted GUI run covering all of the above end-to-end
(display name transform + title tooltip, card background matches the outer
card's computed color, no literal "mismatches" text in the DOM but the
tooltip has it, no Open button, kebab present, whole-card click opens,
footer text present, kebab Edit enters rename mode, kebab Delete shows an
inline confirm with zero `.modal-overlay` on the page, drawer tab count is
2, a logged message appears in the Messages tab, and the `.toast-msg` CSS
rule itself has both `overflow-wrap: anywhere` and `min-width: 0`).

### Follow-up: "still can't delete" + count chips + footer layout

1. **"Still cannot able to delete" -- investigated, not a code bug.**
   Reproduced the full kebab -> Edit/Delete -> inline-confirm -> confirm
   click chain via real DOM click dispatch (not direct Alpine state
   mutation, which an earlier test round had used and which could have
   masked an event-wiring bug) -- it works correctly. Then deliberately
   reproduced the most likely real cause: since the whole card now opens
   the report (previous round's change), a report you just viewed is still
   open in Excel when you try to delete it moments later, and Windows
   refuses the file removal (`WinError 32`) -- `delete_report()` correctly
   declines rather than deleting the db row and leaving an orphan file. This
   was likely always correct behavior but easy to mistake for "delete is
   broken" if the resulting toast wasn't legible -- which the previous
   round's overflow fix addressed, but the *confirm banner also used to
   disappear on failure*, forcing a trip back through the kebab menu to
   retry. Fixed: `deleteReport()` now only clears `reportDeleteConfirm` on
   success; on failure the confirm banner (and its Delete button) stays put
   so closing the file and clicking Delete again is a single extra click,
   not a re-navigation. Verified both the clean-delete and locked-file paths
   end-to-end through real clicks (including holding an actual open file
   handle on Windows to force the lock, confirming the resulting toast text
   fits the box and also lands in the Messages tab).
2. **Count chips instead of dots.** The hover-only colored dots from the
   previous round ("looks very awkward" per direct feedback) are gone --
   replaced with small colored pill chips showing the actual number
   (`.count-chip.red/amber/green`, e.g. "1", "14", "540"), visible by
   default. The full "Mismatches: N · Probable: N · Matched: N" text is
   still available as a `title` tooltip on the chip row, just no longer the
   *only* way to see the counts.
3. **Footer: date left, FY right, purchase-as-of removed entirely.**
   `.report-card-footer` is now `justify-content: space-between` with
   exactly two spans (`r.run_at` and `'FY ' + r.fy_label`) -- the
   "Purchase data as of ..." text from the previous round is gone per direct
   request, not just visually deprioritized.

Verified with a scripted GUI run: chip text is numeric (not empty dots),
no `.dot` elements remain in the DOM, footer has exactly 2 spans with FY
second and computed `justify-content: space-between`, no "Purchase data as
of" substring anywhere in the footer, and the full kebab-delete click chain
still completes successfully on this build.

### Follow-up: audited every toast message for "understandable and deducible" text

User flagged one message ("Report deleted" with no name -- `debug/Screenshot
(10).png`, gitignored) but explicitly asked for the fix to apply everywhere,
not just that one. Audited every `this.toast(...)` call site in `app.js`
(about 20) and rewrote each to name the actual entity involved instead of a
bare verb:
- Client add/update/delete/settings-save: already had or gained the client
  name (`Client "X" added/updated/deleted`, `Settings saved for "X"`).
- Uploads: each now prefixed with which register it was (`GSTR-2A/2B: ...`,
  `Purchase Register: ...`, `Credit Note Register: ...` /
  `Debit Note Register: ...`) instead of a bare file/row count. Also fixed a
  **stale reference**: the conflict-count sub-message used to say `see
  "Resolve Purchase Conflicts"`, a button that no longer exists since the
  conflicts-in-a-drawer redesign -- now says "check the notifications bell".
- History download/delete: now names the file (`Downloaded "X" to Y` /
  `Deleted "X" from History`).
- Reports: generate/rename/delete all name the report
  (`Report generated: NAME (FY ...)`, `Renamed "X" to "Y"`, `Report deleted:
  NAME (FY ...)` -- this last one is the one from the screenshot).
- Conflict resolution: now names the invoice/voucher number and particulars
  per-row (`Overwrote invoice SIN2526WS-28 (Sumeet Interior Needs)`), and the
  bulk action names the register type and count (`Overwrote all 3 Purchase
  Register conflict(s)`).
- Generation date save: now lists the actual filename(s) saved (or a count
  if more than 2) instead of a bare number.
- Multi-window: "already open" messages now name the client.

Verified with a scripted GUI run driving each flow for real (add/edit
client, settings save, upload, generate/rename/delete report, resolve a
manufactured conflict) and asserting the exact resulting toast text --
caught one test-setup bug along the way (manufacturing a conflict directly
at the DB layer, bypassing the app's own upload path, left the cached
`conflictCounts` stale so the drawer skipped fetching conflict rows -- not
an app bug, just meant the test needed to call `loadFysAndReports()` itself
first, same as `_afterUpload()` always does after a real upload).

### Follow-up: history-open-by-default, theme at setup, workspace header, FAQ

Five small-to-medium requests in one round:

1. **History expanded by default.** `historyExpanded` now defaults to
   `true` (was `false`), and `selectClient()` proactively calls
   `loadHistory()` alongside `loadFysAndReports()` (via `Promise.all`)
   instead of waiting for a manual toggle click -- previously history data
   only loaded lazily on first expand.
2. **Theme choice at first-run PIN setup.** New `.theme-choice` Light/Dark
   button pair on the login screen, shown only when `needsPinSetup` is true.
   Refactored `toggleTheme()` to delegate to a new `setTheme(choice)` (same
   localStorage + `data-theme` write as before) so both the setup-time
   picker and the header's sun/moon toggle share one code path.
3. **Client name uppercase in the workspace header.** CSS-only
   (`text-transform: uppercase` on `.main-header .client-name`) -- display
   only, doesn't touch the stored name (so search/sort/rename logic
   elsewhere, which use the real casing, are unaffected).
4. **GSTIN under the client name, with an "assign" prompt when missing.**
   Previously rendered as an empty string when a client had no GSTIN. Now
   shows "Assign GST number to display" styled as a link
   (`.client-gstin.assign-link`) that opens the Settings drawer
   (`openSettingsDrawer()`) directly -- consistent with the History
   accordion's existing "Set generation date" link pattern.
5. **FAQs in the User Guide**, collapsible accordion items
   (`.faq-item`/`.faq-question`/`.faq-answer`, `openFaqs` Set +
   `toggleFaq(idx)`, same expand/collapse pattern as the History
   accordion), rendered as a new "Frequently Asked Questions" section
   **before** the existing Clients/Uploading/Conflicts/etc. definition
   sections. 11 questions written from actually reading `parsers.py` and
   `report.py` rather than guessing -- e.g. the "what columns are
   mandatory" answer lists the exact required-column set each parser checks
   for (`required = [...]` in `parse_gstr2a`/`parse_gstr2b_cdnr`, and the
   `if None in (i_date, i_invno, i_gstin, i_gross)` checks in
   `parse_purchase_register`/`parse_note_register`), and the "what's in the
   report" answer lists the exact sheet names `report.py`'s
   `wb.create_sheet(...)` calls create.

Verified with a scripted GUI run: theme-choice UI only appears on first-run
login and clicking Dark updates `theme`/`data-theme`/`localStorage` in sync;
`historyExpanded` is `true` immediately on entering a workspace and the
history list is actually in the DOM; the client name's computed
`text-transform` is `uppercase`; the GSTIN prompt shows the exact fallback
text, is a real link, opens Settings, and switches to the normal "GSTIN ..."
display once one is saved; the FAQ section is first, all answers are
collapsed by default, and clicking a question toggles that one answer's
visibility on and back off.

### Follow-up: persistent messages + smarter "All Clients" back button

1. **Messages persist across app restarts, not per-client.** `notifMessages`
   now round-trips through `localStorage['notifMessages']` -- loaded once in
   `init()`, re-saved on every `toast()` call (still capped at 50, oldest
   dropped). Works now specifically *because* of the earlier `private_mode=
   False` fix; without that this would silently no-op every restart. One
   shared key, not scoped by client_id, per the user's explicit "not client
   specific" -- so it's genuinely one log for the whole app, visible from
   any client's workspace. Verified with the same two-subprocess techique as
   the original `private_mode` proof: process 1 activates + sets up a PIN +
   logs a message through the real UI flow (not a direct API call -- the
   frontend's own screen-transition logic gates when `activate`/`unlock`
   actually apply), process 2 launches fresh against the same `storage_path`
   and confirms both `needsPinSetup` is now `False` *and* the message is
   still in `notifMessages` -- i.e. actually simulates close-then-reopen,
   not just "the localStorage key exists".

2. **"‹ All Clients" is back**, but not as a plain undo of the earlier
   removal -- it now branches on how *this* window came to exist
   (`wasOpenedForSpecificClient`, set in `enterMainApp()` from whether
   `get_initial_client_id()` returned something). Per explicit user
   instruction: a window opened via "open in new window" **stays pinned to
   its client** when this is clicked -- it calls a new
   `Api.focus_picker_window()` which brings `main.py`'s original window
   (tracked via a new module-level `_main_window` / `set_main_window()`,
   set once in `main()`) to the front via `.restore()`+`.show()`, instead of
   navigating itself away. The original window (opened normally, not via the
   multi-window feature) just goes back to the picker in place, like a
   normal single-window app.
   **Bug caught while writing the verification test, fixed before it shipped**:
   going "back" from the original window never released that window's claim
   on the client in `_client_windows` (the dict `open_client_window()` and
   the picker's greyed-out-card state both read) -- so a client, once
   opened and then backed-out-of, would stay marked "open" forever, wrongly
   blocking it from ever being opened again (by that window or a new one).
   Fixed with a new `Api.unregister_window_client()`, called from
   `backToClients()` right before clearing `selectedClientId` (only in the
   "same window" branch -- a pinned secondary window never owns the picker's
   registration to begin with).

Verified end-to-end with a real two-window test (both created in one
pywebview process, exactly like `main.py` supports): window1 behaves as the
first window (`wasOpenedForSpecificClient: False`), picks a client, goes
back -- `selectedClientId` clears. `open_client_window()` for that same
client afterward correctly reports `focused_existing: False` (proving the
unregister fix actually freed it) and spawns a real second OS window.
Window2 reports `wasOpenedForSpecificClient: True`, and clicking its own
"All Clients" leaves its `selectedClientId` completely unchanged while
window1's real `.restore()`/`.show()` methods (instrumented with call
counters for the test) each fire at least once.

**Next**: no fixed "next phase" -- candidates are Chart.js Insights/
category-detail drill-down, native notifications, activation dialog polish,
the two "someday" ideas above (email reports; cloud backup/sync + license
export for machine migration), and eventually packaging/release. Ask the user.

**Still not committed to git** — `webapp/` remains untracked. Ask before
committing; no established release workflow for it yet since it's not wired
into `main.py` or the installer (that's the packaging phase).

### Follow-up: packaged the webapp UI as the shipping product (v2.0.0)

User asked to build+release; chose "New webapp UI" over the old Tkinter app
when asked which to ship (Tkinter app stays in the repo, untouched, no
longer the default entry point).

1. **`main.py`** (root entry point) now calls `webapp.main.main()` instead of
   `app.gui.main()`. Old Tkinter app still runs directly via
   `python -c "from app.gui import main; main()"` if ever needed.
2. **`GST-Reconciliation-Tool.spec`**: PyInstaller's import-graph analysis
   can't discover `webapp/web/` (HTML/CSS/JS, not Python) on its own, so it's
   walked and added to `datas` explicitly. **Non-obvious fix caught before
   building**: `webapp/main.py`'s `_web_dir()` expects the bundle root to
   contain `web/...` directly (`sys._MEIPASS/web`), not `webapp/web/...` —
   so the `datas` entries rebase each file's dest to `web\<relpath>`, not a
   literal mirror of the source tree. Getting this wrong would have shipped
   an installer whose window opens to a blank/missing page. pywebview's and
   pythonnet's own native DLLs (WebView2Loader.dll etc.) need no manual
   listing — both ship official PyInstaller hooks discovered automatically
   via package entry points.
   **This fix lives only in the local `.spec` file** — `*.spec` is
   gitignored (pre-existing repo convention, same file never previously
   tracked), so it is NOT in git history. If rebuilding on a different
   machine or after `.spec` is regenerated, this `datas`-rebasing fix must
   be re-applied by hand; noted in memory (`gst_recon_tool_build_setup`) for
   future sessions.
3. Build verified for real, not assumed: ran the actual frozen
   `dist\GST-Reconciliation-Tool\GST-Reconciliation-Tool.exe`, confirmed via
   `Get-Process` that a real window opened with a real title
   (`"GST Reconciliation Tool — Test client"`, pulled from this machine's
   actual persisted app data) and `Responding: True` — not just "process
   didn't crash in the first second."
4. `installer.iss` version bumped `1.1.4` → `2.0.0` (matches
   `webapp/api.py`'s `APP_VERSION` and reflects the major UI overhaul, not a
   patch). No structural changes needed — it already packages
   `dist\GST-Reconciliation-Tool\*` generically.
5. `webapp/` committed to git for the first time this round (previously
   untracked through the whole build-out, per the note above) since it's now
   the actual shipping product, not an in-progress side effort.

Released as `v2.0.0` via `gh release create`
(https://github.com/BharadwajYellapragada/gst_recon_tool/releases/tag/v2.0.0),
installer attached as `GST-Reconciliation-Tool-Setup.exe` (43.3 MB). Code
pushed to `origin/master` first (commit `5606061`) so the release tag lines
up with the shipped source. Stable download link (auto-updates to latest
release, no docs changes needed) checked with a real `curl -L` and confirmed
`200`:
`https://github.com/BharadwajYellapragada/gst_recon_tool/releases/latest/download/GST-Reconciliation-Tool-Setup.exe`

This is the first-ever installer build of the webapp UI — previously only
the Tkinter app had ever been packaged/shipped. Treat the next bug report
against the installed app with that in mind (i.e. don't assume prior
installer-level testing exists for pywebview-specific packaging issues like
WebView2 runtime availability on a clean machine, multi-window behavior
outside a dev environment, etc. — only the dev-mode `python main.py` path
and this one frozen-exe smoke test have been verified so far).

### Deferred: broader app redesign discussion

User asked about converting the whole tool into a "proper Windows app" — native
modern UI (animations/effects/notifications/icons), plus fixing the Windows
SmartScreen "Don't run" warning that's a real concern given the app is shared
with finance-industry users professionally. Discussed but **not decided or
started**:
- SmartScreen fix requires code signing; EV certificate (~$300-600/yr, instant
  trust) is the clean fix, Microsoft Trusted Signing (~$10/mo) is a cheaper
  maybe-eligible alternative, Microsoft Store/MSIX distribution sidesteps it
  entirely but needs Windows 10+ (incompatible with Win7 support).
- User has now said Windows 7 compatibility can be dropped — modern UI/UX
  (animations, notifications, icons) matters more. This opens up MSIX
  packaging and Qt6/Fluent-capable toolkits that were previously ruled out.
- Recommended keeping the Python backend (all the hard-won parsing/reconcile/
  security logic) and only replacing the GUI layer with PySide6 +
  `qfluentwidgets` (a Fluent Design clone for Qt) rather than a full native
  C#/WinUI3 rewrite — lower risk, faster, keeps everything already
  battle-tested. Not yet confirmed by the user.
- Also floated additional finance-team features as a separate track (TDS
  reconciliation, GSTR-3B vs GSTR-1 vs books 3-way ITC check, bank statement
  reconciliation, compliance due-date calendar) — not prioritized yet.
- **Next session: pick up this thread** — needs the user's decision on UI
  framework, distribution/signing approach, and which (if any) new feature
  modules to build, before any implementation starts.

## Session Log — 2026-07-24 (v1.0.7 → v1.1.0: Credit/Debit Note reconciliation)

User provided real sample files (`sample_data/`, gitignored) showing two things
the tool didn't handle: GSTR-2B exports carry a second sheet `B2B-CDNR` (credit/
debit notes, alongside the already-handled `B2B` invoice sheet), and the client
also has separate Tally-exported **Credit Note Register** / **Debit Note
Register** files that were never uploaded anywhere. Built a full second
reconciliation pipeline for these, mirroring the existing invoice pipeline
end-to-end (parser → db tables → reconcile → report → GUI).

**Critical semantics, confirmed by user**: GSTR classifies a note from the
*supplier's* filing side; Tally classifies it from the *buyer's* books side —
the two are opposite. A Tally "Credit Note" register entry matches a supplier's
GSTR "Debit Note" filing, and vice versa. `parsers.TALLY_TO_GSTR_NOTE_TYPE` encodes
this flip; `reconcile.run_note_reconciliation()` applies it before matching
(builds a `type_key` = match_key + GSTR-equivalent-type on both sides, so a
credit note can never accidentally match against another credit note).

**Two latent bugs found and fixed while building this** (both in
`parse_purchase_register`, pre-existing, unrelated to the new feature but same
code path being touched):
1. IGST was only picked up from a column literally named `IGST` — never matched
   `IGST@18%` (rate-suffixed) or Tally's expanded ledger names like `IN: Intgrted
   GST OP 18.00 %`. CGST/SGST already summed every `CGST*`/`SGST*`-prefixed
   column but IGST didn't get the same treatment, so every interstate purchase
   silently reconciled with IGST=0. Fixed with a unified `_gst_bucket()`
   classifier (in `parsers.py`) used for all three tax heads, matching by
   normalized content (`central`/`state`/`integ`/`intgr` keywords) not just a
   fixed prefix — verified against real files, this recovered ~₹50K of
   previously-dropped IGST on one test month alone.
2. `db.unlock_or_init()` never re-ran the schema against an *existing* encrypted
   database — new tables (like the ones this session added) would silently
   never get created for a user with a pre-existing `gst_recon.db.enc`, since
   `conn.executescript(SCHEMA)` only ran on the fresh-DB branch. Fixed by
   re-running the (all `IF NOT EXISTS`) schema on every unlock, before
   `_ensure_columns()`.

### What's new

- **Parsers** (`app/parsers.py`): `parse_gstr2b_cdnr(path)` reads the `B2B-CDNR`
  sheet (same two-row merged-header pattern as `parse_gstr2a`, empty result if
  absent rather than an error — older exports won't have it). `parse_note_register(path,
  note_type)` reads a Tally Credit/Debit Note Register export (same
  letterhead+header-by-content pattern as `parse_purchase_register`, refactored
  the header-locating logic into `_locate_tally_register_header()` shared by both).
- **DB** (`app/db.py`): `gstr2b_cdnr_notes` table (FK to the *same*
  `gstr2a_snapshots` row as the B2B invoices from that upload — one file upload,
  one snapshot, two child row sets). `note_batches`/`note_entries` tables mirror
  `purchase_batches`/`purchase_entries` exactly, including the same
  conflict-detection rules (identical re-upload skipped; same voucher +
  different amount → `pending_conflict` requiring Overwrite/Ignore), scoped by
  `(client_id, note_type, match_key)` so a Credit Note and Debit Note sharing a
  voucher number are never confused.
- **Reconcile** (`app/reconcile.py`): `run_note_reconciliation(cdnr_df, notes_df)`
  — same category shape as invoice reconciliation (matched_clean,
  value_tax_mismatches, probable_matches) plus `only_in_gstr2b_cdnr`/
  `only_in_note_register`, with the Tally↔GSTR flip applied via a `type_key`
  built from each side before merging.
- **Service** (`app/service.py`): `run_fy_note_reconciliation()` mirrors
  `run_fy_reconciliation()` but treats "no note data" as normal (returns
  `meta['has_data']=False` instead of raising) since a client may simply have no
  credit/debit notes for a period. `export_fy_reconciliation()` now runs both
  and bundles everything into **one** Excel report per FY (user's explicit
  choice — one holistic file per FY, not two separate reports).
- **Report** (`app/report.py`): `build_report()` takes optional
  `note_results`/`note_meta`; when given, adds a "Credit / Debit Note
  Reconciliation" section to the Summary sheet plus `Notes_Value_Tax_Mismatches`/
  `Notes_Probable_Matches`/`Notes_Only_In_GSTR2B_CDNR`/`Notes_Only_In_NoteRegister`/
  `Notes_Matched_Clean`/`Notes_Pending_Conflicts` sheets.
- **GUI** (`app/gui.py`): Upload tab gained Step 3/4 buttons (Credit Note
  Register, Debit Note Register — separate buttons per user's explicit
  preference over one auto-detecting button, "explicit beats implicit"). GSTR-2A/2B
  upload (Step 1) now also parses+stores the `B2B-CDNR` sheet transparently, no
  new button needed there. History tab gained a combined "Credit/Debit Note
  Register Upload Batches" table (Type column distinguishes CN/DN rather than two
  separate tables). `ConflictResolutionDialog` generalized with an `entity=
  "purchase"|"note"` parameter rather than duplicating the class. New
  "Credit/Debit Notes" sub-tab under Reconciliation (own category filter/table,
  per user's explicit choice over netting into the existing ITC KPIs) — no
  Insights charts for notes in this pass (scope decision, can revisit).
  `ReportViewerWindow` (past-report viewer) does NOT show note sheets when
  reopening an old report — same acceptable-limitation pattern as the existing
  monthly-trend-chart omission, not fixed this session.

### Known limitations / things to revisit

- Past-report viewer doesn't surface Notes_* data (only reads
  `_REPORT_SHEET_ORDER`'s fixed invoice-sheet list).
- No Insights charts (KPI tiles/graphs) for credit/debit note reconciliation yet
  — only the Category Details-style table. Purely a scope call for this session,
  not a technical blocker.
- Fuzzy-match fallback for notes doesn't have multi-rate-split detection (invoice
  side's `find_multi_rate_invoices`) — not clearly applicable to notes and not
  requested, so intentionally omitted.

## Session Log — 2026-07-06 (v1.0.0 baseline → v1.0.7)

User is Sai Srinivasa Bharadwaj (BharadwajYellapragada on GitHub), the
developer/vendor of this tool, not an end client — he tests it himself and
relays what he sees on screen (often via screenshots) rather than describing
bugs abstractly. Repo: https://github.com/BharadwajYellapragada/gst_recon_tool.

### Standing workflow (established this session, keep using it)

Whenever a code change is made to this project: rebuild the PyInstaller app →
rebuild the installer → git commit + push → publish a GitHub Release with the
installer attached → give the user the download link. Do this automatically,
without asking for confirmation on each step — the user said so explicitly
("I don't want to repeat this all again whenever I want to make the change").

Exact commands:
```
".venv/Scripts/python.exe" -m PyInstaller --noconfirm GST-Reconciliation-Tool.spec
"C:\Users\bhara\AppData\Local\Programs\Inno Setup 6\ISCC.exe" installer.iss
git add <files> && git commit -m "..." && git push origin master
gh release create vX.Y.Z installer_output/GST-Reconciliation-Tool-Setup.exe installer_output/README.txt --title "..." --notes "..."
```
Gotchas:
- Calling `.venv/Scripts/pyinstaller.exe` directly fails silently (exit 1, no
  output) in this shell — always use `python -m PyInstaller` instead.
- Before rebuilding, check `tasklist | grep -i reconciliation` — if the app is
  running from `dist/`, the build fails (locked files). The user's own test
  runs are usually from `C:\Program Files\GST Reconciliation Tool\`, a
  different path that doesn't block the `dist/` rebuild.
- Inno Setup lives at `C:\Users\bhara\AppData\Local\Programs\Inno Setup 6\ISCC.exe`
  (installed via winget under the user profile, NOT in PATH, NOT in Program Files).
- `docs/index.html` (GitHub Pages) links to the stable URL
  `.../releases/latest/download/GST-Reconciliation-Tool-Setup.exe` — any new
  release just needs the asset named exactly `GST-Reconciliation-Tool-Setup.exe`
  and not marked prerelease; no docs update needed per release.
- Release tags are `vX.Y.Z`, bump patch per release (currently at v1.0.7).

### What happened, chronologically

1. **v1.0.1 — Purchase Register upload silently rejected every row.**
   `app/parsers.py::parse_purchase_register` filtered the Date column with
   `isinstance(date_val, (int, float))`. openpyxl returns `datetime.datetime`
   (not a numeric serial) for cells that are *date-formatted*, which Tally
   exports always are — so every row got skipped and the tool reported "No
   valid data rows were found." Fixed with a `_to_pydate()` helper that
   accepts both representations.

2. **v1.0.2 — Garbled/blank button text on high-DPI displays + multi-file upload.**
   The app never declared DPI awareness, so Windows bitmap-stretched the whole
   window on scaled displays. That specifically mangles `ttk.Button` text
   (rendered natively via the Windows theme engine) while leaving Tk-drawn
   labels crisp — explaining screenshots where every button showed blank/
   fragmented text but labels were fine. Fixed with `_enable_dpi_awareness()`
   (`SetProcessDpiAwareness`/`SetProcessDPIAware`, called once before any Tk
   root) + `_apply_dpi_scaling(root)` (sets `tk scaling` to match real DPI,
   called in each of the three Tk root windows: ActivationScreen, LoginScreen,
   App). Also added multi-file selection (`askopenfilenames`) to both the
   GSTR-2A/2B and Purchase Register upload buttons — continues past a single
   bad file in the batch instead of aborting the rest.

3. **v1.0.3 — GSTR-2B support + Download/Delete for uploads.**
   User uploaded a **GSTR-2B** export (not GSTR-2A) and got "Could not read
   file" with garbage in the Periods column and generation date = None.
   GSTR-2A and GSTR-2B both use a sheet named `B2B` but with *different
   column layouts* (2B has no leading Period column; adds IRN/Source columns).
   The old code assumed a fixed column position. Rewrote
   `parse_gstr2a` to locate every column by header text (scans for the header
   row anchored on "GSTIN of supplier", combines the two-row merged header,
   matches columns by keyword) instead of a hardcoded index — now handles
   both formats. Also found and fixed a second bug on the way: GSTR-2A spells
   the period `APR-22`, GSTR-2B spells it `Apr'25` — the FY-window
   reconciliation filter only recognized the first form, so GSTR-2B rows
   would silently be excluded from every reconciliation run even after a
   "successful" upload. Added `_normalize_period()` to canonicalize both to
   `MMM-YY`. Also added Download/Delete actions for GSTR-2A/2B snapshots and
   Purchase Register upload batches in the History tab (the original upload
   file itself was never stored, so Download re-exports the stored rows to a
   user-chosen path via a save dialog; Delete removes a mistaken upload and
   all its rows).

4. **v1.0.4 — Reconciliation preview showed NaN; History got row numbers.**
   `gui.py::_render_category` blindly showed `df.columns[:12]` of the raw
   outer-merge DataFrame. Since the GSTR-2A side's columns come first in the
   merge, categories dominated by Purchase-Register-only rows (e.g. "Only in
   books") showed nothing but `nan` on screen even though the underlying
   counts and the *exported Excel report* were correct all along (report.py
   already picked the right side's columns per category). Added
   `_CATEGORY_COLUMNS` mapping mirroring report.py's column choices per
   category, used by the live preview too. Also caught that
   `value_tax_mismatches` has 17 columns but the preview silently capped at
   12 — raised the cap and added a horizontal scrollbar. Added a
   Snapshot #/Batch # column to History's two tables so a row can be
   identified before Download/Delete.

5. **v1.0.5 — UI restyle.** User asked to make it "clean and beautiful" and
   stop text clipping. Added one shared style function (`_configure_style`,
   called by all three Tk roots) switching Arial → Segoe UI with consistent
   named styles (Title/Header/Section/Muted/Error/Summary), a reusable
   `_make_scrollable_tree()` (every table got vertical+horizontal scrollbars,
   replacing ad-hoc `ttk.Treeview` construction repeated 5x), and a
   content-aware `_col_width()` heuristic (supplier names/filenames/
   timestamps were clipped to a flat 120/150/180px regardless of content).

6. **v1.0.6 — Reconciliation Insights (charts) + Indian number formatting +
   maximized launch.** User asked about WinUI3/Fluent Design for a more
   "modern Windows app" look — **not achievable from Python** (WinUI3 is
   C#/.NET+XAML only); `qfluentwidgets` (PySide6/PyQt6) is the closest real
   alternative but means a full GUI rewrite. User chose to stay in
   Tkinter and just add an Analysis tab with charts (matplotlib) instead of
   attempting that migration — **this decision may be revisited later if the
   user wants to schedule the PySide6 rewrite as its own project.**
   Added an "Insights" **sub-tab inside Reconciliation** (user explicitly
   rejected a separate top-level "Analysis" tab — "having it separated is not
   suitable"): KPI tiles (Total Purchase Value, Matched Value, ITC at Risk,
   Mismatch Value) + 3 charts (category counts — categorical color, one per
   the dataviz skill's method; monthly Purchase Register totals and top
   suppliers not yet in GSTR-2A/2B — both single-hue sequential, since they're
   magnitude/ranking not identity). Charts live in a scrollable frame
   (`_make_scrollable_frame`) since 3 stacked charts don't fit one screen —
   first attempt crammed them side-by-side and the supplier chart came out
   "crunched" per user feedback; fixed by stacking full-width + scrolling.
   Also: all currency now uses **Indian digit grouping** (`₹54,25,630` not
   `₹5,425,630`) via `format_inr()`/`format_inr_short()` (lakh/crore, for
   compact chart labels/axes) — this also fixed matplotlib's ugly `1e7`
   scientific-notation axis and a value-label clipping bug on the supplier
   chart. App now launches maximized (`self.state("zoomed")`). Fixed a few
   labels (notably the reconciliation summary line) that wrapped to 2 lines
   even at full window width because of a hardcoded `wraplength` — replaced
   with `_bind_dynamic_wraplength()` which tracks the container's real width
   on `<Configure>`.

7. **v1.0.7 — Report viewer.** User wanted to reopen a past exported report
   (double-click in Past Reports) and see the same Insights/Details view, in
   a new window. Built `ReportViewerWindow(tk.Toplevel)` that reads the
   **saved .xlsx back**, not a live re-run — because Purchase Register data
   can change after a report was exported (new uploads, deletions), a live
   re-run would show different numbers than what was actually reported;
   reading the frozen file guarantees it matches exactly. Real bug caught
   here (user: "column names are not in sync check once"): several report
   sheets have a note sentence written above the real header —
   `Probable_Matches` always, `Only_In_PurchaseRegister`/`Pending_Conflicts`
   only *conditionally* (report.py calls `ws.insert_rows(1)` only when a
   `past_6_month_window` column happens to be present) — so a naive
   `pd.read_excel` (header=0 default) sometimes grabbed the note text as
   column headers and miscounted rows by one. Fixed with `_load_report_sheets()`,
   which scans the first 10 rows per sheet for the real header by content (a
   header is several short text cells; a note is one long sentence alone in
   column A) instead of assuming a fixed row. Wired to both a double-click on
   the Past Reports tree and a new "View Insights & Details..." button; the
   original "Open Selected Report" (opens the raw file in Excel) still exists
   alongside it, unchanged.

### Current known state / things to watch

- No known open bugs as of v1.0.7.
- `ReportViewerWindow`'s Insights only has 2 of the 3 live charts (category
  counts + top suppliers) — the monthly-trend chart isn't reconstructable
  from the saved file (no month-level sheet is exported), so it's correctly
  omitted rather than faked.
- Matplotlib (`matplotlib>=3.8`) is now a project dependency
  (`requirements.txt`) — bundles into the PyInstaller build fine with no
  extra hidden-imports/hooks needed.
- Test files used this session (still in `~/Downloads` as of this writing):
  `APR25.xlsx`/`MAY25.xlsx`/`JUNE25.xlsx` (Purchase Register, DEEPIKA client,
  FY2025-26), `042025_36ACQFS1575G1ZP_GSTR2B_06072026.xlsx` (a real GSTR-2B
  export — the one that surfaced the v1.0.3 bugs), and the original
  `SRINIVASA EXCLUSIVE-GSTR2A.xls`/`SRINIVASA EXCLUSIVE-GSTR2A (1).xls`
  (real GSTR-2A, 5909 B2B rows, FY2022-23 era, portal generation date
  12/12/2023) referenced in the original baseline below.

## Baseline (pre-session handoff, superseded but kept for history)

### What's built and verified

- `app/security.py` — Password + machine-fingerprint key derivation
  (PBKDF2-HMAC-SHA256, 200k iterations). Windows uses registry `MachineGuid`,
  macOS uses `IOPlatformUUID` (via `ioreg`), Linux uses `/etc/machine-id`,
  with a hostname-only last resort. `reset_password_lock()` is the
  vendor-side "forgot PIN" reset — archives (doesn't delete) old files and
  forces a fresh first-run setup. Does NOT recover old data by design.

- `app/db.py` — SQLite database that lives ONLY in memory during a session
  (`sqlite3.connect(":memory:")` + `.serialize()`/`.deserialize()`). On disk
  it exists only as `gst_recon.db.enc`, a Fernet-encrypted blob, rewritten
  atomically after every write via `persist()`. Call `db.unlock_or_init(pin)`
  once at startup before any other db.* call — raises `security.SecurityError`
  on wrong PIN or wrong machine (deliberately the same error for both).
  `db.needs_setup()` tells you whether to show "set a new PIN" vs "enter PIN"
  on the login screen.

  Purchase Register conflict handling: re-uploading an identical row is
  auto-skipped. Re-uploading the same invoice with a DIFFERENT amount creates
  a `status='pending_conflict'` row, excluded from all reconciliation until
  `db.resolve_conflict(id, "overwrite"|"ignore")` is called. This gap is now
  closed — `ConflictResolutionDialog` in `gui.py` is the resolution screen.

- `app/parsers.py` — Reads real GSTR-2A/2B portal exports (`B2B` sheet,
  columns located by header text — see Session Log #3) and Tally-style
  Purchase Register exports (auto-detects header row, sums scattered
  `Cgst@9%`/`Cgst@6%`/etc. columns). Tags every purchase row with
  `entry_fy` / `entry_month` at parse time.

- `app/reconcile.py` — Matches GSTIN + normalized invoice number, aggregating
  multi-rate line-splits before comparing (verified: real multi-rate
  invoices reconcile correctly). Categories: matched_clean,
  value_tax_mismatches, probable_matches (fuzzy GSTIN+date+amount fallback
  when invoice numbers don't match), only_in_gstr2a, only_in_purchase_register,
  true_duplicates_gstr2a (should always be 0 — multi-rate splits are NOT
  duplicates), multi_rate_reference.

- `app/fy_utils.py` — Indian FY math (Apr–Mar). `fy_period_window(fy_label,
  extra_months=6)` returns the GSTR-2A period window to check against
  (FY + 6 months late-filing allowance, per client's stated business rule —
  NOT the actual Section 16(4) legal cutoff, flagged to the client once).

- `app/service.py` — The orchestration layer the GUI calls.
  `run_fy_reconciliation(client_id, fy_label)` and `export_fy_reconciliation(...)`
  are the main entry points. `export_purchase_month(...)` pulls one month
  back out of a full-year upload.

- `app/report.py` — Builds the formatted multi-sheet Excel output
  (Summary, Pending_Conflicts, Value_Tax_Mismatches, Probable_Matches,
  Only_In_GSTR2A, Only_In_PurchaseRegister, Duplicates_GSTR2A,
  MultiRate_Reference, Matched_Clean). Several sheets have a note row above
  the real header — see Session Log #7 if writing anything that reads these
  sheets back.

- `app/gui.py` — Full Tkinter GUI, built out over this session (see log
  above): PIN login, client list, Upload/History/Reconciliation(+Insights
  sub-tab)/Past Reports tabs, conflict resolution dialog, report viewer.

- `vendor_tools/reset_lock.py` — Standalone script, deliberately NOT bundled
  into the end-user app/exe, for the "customer forgot their PIN" paid support
  flow.

## Product decisions already made (don't re-litigate these)

- Data storage: local machine only, no shared/network folder.
- Purchase Register uploads: monthly incremental (full-year-at-once also
  supported, auto-split by month/FY on parse). Multi-file select supported
  for both GSTR-2A/2B and Purchase Register uploads.
- PIN required every app open, in addition to the automatic machine-lock.
- No data-preserving password recovery (explicitly decided against, twice).
  Forgot-PIN = vendor-run reset = customer starts fresh, re-uploads sources.
- Late-filing window = FY + 6 months, exactly as the client described it
  (flagged once as a simplification vs actual GST law, not revisited since).
- Target platforms: Windows (primary, Tally-using accountants) AND macOS now
  in scope too. PyInstaller can't cross-compile — build natively on each OS
  (GitHub Actions `windows-latest` runner is the no-Windows-PC option for the
  .exe).
- Both GSTR-2A and GSTR-2B portal exports must be accepted (GSTR-2B is
  arguably the more commonly used one now; column layout differs from 2A).
- The uploaded source files themselves are never stored, only the parsed
  rows — Download re-exports an equivalent file from stored data, not the
  original bytes.
- Insights/Analysis belongs *inside* the Reconciliation tab (a sub-tab), not
  as its own top-level tab — explicit user preference.
- Past reports are viewed by reading the frozen exported file back, not by
  re-running reconciliation against current (possibly since-changed) data.
- Staying on Tkinter, not migrating to PySide6/qfluentwidgets for a
  WinUI3/Fluent look — a real option if revisited, but declined for now in
  favor of shipping features faster in the current stack.

## Test data used throughout

`SRINIVASA_EXCLUSIVE-GSTR2A.xls` (5,909 B2B rows) and
`SRINIVASA_EXCLUSIVE-PURCHASES-INPUT-FY22-23.xls` (5,745 rows), FY 2022-23.
Known-correct reconciliation counts to regression-test against:
matched_clean=5333–5337 (varies slightly by conflict resolution state),
value_tax_mismatches=36–40, probable_matches=196, only_in_gstr2a=236,
only_in_purchase_register=162, true_duplicates_gstr2a=0, multi_rate_reference
rows=204, purchase register conflicts=8 (6 exact dupes auto-skip + 8 real
conflicts, distinct from the mismatch count above).

Also (this session, DEEPIKA client, FY2025-26): `APR25.xlsx`/`MAY25.xlsx`/
`JUNE25.xlsx` Purchase Register + `042025_36ACQFS1575G1ZP_GSTR2B_06072026.xlsx`
GSTR-2B. Known-correct counts as of v1.0.7: matched_clean=559,
value_tax_mismatches=0, probable_matches=19, only_in_gstr2a=20,
only_in_purchase_register=1282, pending_conflicts=1.
