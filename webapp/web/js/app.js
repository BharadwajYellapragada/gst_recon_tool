// Activation/login, a full-screen client picker, and per-client workspace
// (sidebar uploads + history, main-content report generation/history).
// Talks to Python exclusively via pywebview.api.* (see webapp/api.py).

// Deterministic per-client color + initials, so clients are visually
// distinguishable at a glance (not just by name text) without needing any
// new persisted field -- derived from the client's stable id.
const AVATAR_COLORS = ['#2a78d6', '#1baf7a', '#eda100', '#e34948', '#4a3aa7', '#0d9488', '#c2410c', '#7c3aed', '#0891b2', '#be185d'];
function avatarColor(id) {
  const n = typeof id === 'number' ? id : String(id).split('').reduce((a, c) => a + c.charCodeAt(0), 0);
  return AVATAR_COLORS[Math.abs(n) % AVATAR_COLORS.length];
}
function initials(name) {
  const parts = (name || '').trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return '?';
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[1][0]).toUpperCase();
}

function appState() {
  return {
    // ---- bootstrap ----
    screen: 'loading',        // loading | activation | login | main
    busy: false,
    fingerprint: '',
    needsPinSetup: false,

    // ---- theme ---- ('light'/'dark' once the user picks explicitly, else
    // follows the OS via prefers-color-scheme -- see isDark getter). The
    // <head> inline script already applied any saved choice before first
    // paint; this just keeps Alpine's icon/title in sync with it.
    theme: localStorage.getItem('theme'),

    // ---- activation ----
    activationKey: '',
    activationError: '',

    // ---- login ----
    pin: '',
    pinConfirm: '',
    loginError: '',

    // ---- clients ----
    clients: [],
    clientSearch: '',
    selectedClientId: null,
    openClientIds: [], // clients already open in another window -- picker cards for these are blocked
    wasOpenedForSpecificClient: false, // true if this window was spawned via "open in new window"

    // ---- manage clients modal ----
    showManageClients: false,
    mcNewName: '',
    mcNewGstin: '',
    mcNewReportDir: '',
    mcAddError: '',
    mcEditingId: null,
    mcEditName: '',
    mcEditGstin: '',
    mcEditReportDir: '',
    mcEditError: '',
    mcConfirmDeleteId: null,

    // ---- client settings (right drawer, inside a client's workspace) ----
    settingsName: '',
    settingsGstin: '',
    settingsReportDir: '',
    settingsError: '',

    // ---- Automation (Tally, GSTR-2B auto-pickup, ntfy) ----
    wfEnabled: false,
    wfFingerprint: '',
    wfKey: '',
    wfError: '',
    wfBusy: false,
    wfSettings: null,
    wfDownloads: '',
    wfWatcher: {},
    wfEvents: [],
    wfTesting: false,
    wfTallyResult: null,
    wfTestCompany: '',
    wfScanning: false,
    wfLastEventId: null,   // newest activity id already seen, for toasts on new pickups
    wfCompanies: [],
    wfCompaniesNote: '',
    settingsTallyRows: [],

    // ---- right-side drawer (notifications / info / settings) ----
    rightDrawer: null,      // null | 'notifications' | 'info' | 'settings' | 'automation'
    infoTab: 'whatsnew',    // 'whatsnew' | 'guide'
    notifTab: 'conflicts',  // 'conflicts' | 'messages'
    notifMessages: [],      // every toast ever shown this session, newest first -- see toast()
    changelogEntries: [],
    changelogVersion: '',
    openFaqs: new Set(),
    faqs: [
      {
        q: 'How do I upload data?',
        a: 'Open a client\'s workspace, then use the four upload buttons in the sidebar: GSTR-2A/2B ' +
           '(from the GST portal), Purchase Register, Credit Note Register, and Debit Note Register ' +
           '(all three from Tally). Each opens a file picker and you can select multiple files at ' +
           'once. Re-uploading the same file is safe — rows already stored are skipped automatically.',
      },
      {
        q: 'What does the reconciliation report contain?',
        a: 'A Summary sheet, plus one sheet per category: Matched_Clean (fully agree), ' +
           'Value_Tax_Mismatches (same invoice, different amount), Probable_Matches (GSTIN, date and ' +
           'amount agree but the invoice number differs), Only_In_GSTR2A (supplier filed it, not in ' +
           'your books), Only_In_PurchaseRegister (in your books, supplier hasn\'t filed — ITC at ' +
           'risk), Duplicates_GSTR2A, MultiRate_Reference, and Pending_Conflicts. If the client has ' +
           'credit/debit note data, matching Notes_* sheets are added for that side too.',
      },
      {
        q: 'What columns are mandatory in the files I upload?',
        a: 'GSTR-2A/2B (from the GST portal): the B2B sheet needs Period, GSTIN, Invoice No, Invoice ' +
           'Date, Invoice Value, Taxable Value, IGST, CGST and SGST — upload the file exactly as ' +
           'downloaded and these are found automatically regardless of column order. Purchase ' +
           'Register / Credit Note Register / Debit Note Register (from Tally): each needs Date, ' +
           'GSTIN/UIN, Gross Total, and a reference number column (Supplier Invoice No. or Voucher ' +
           'Ref. No.). CGST/SGST/IGST columns are detected automatically even when Tally splits them ' +
           'out by tax rate.',
      },
      {
        q: 'What happens if I upload the same file twice?',
        a: 'Rows that exactly match something already stored are skipped automatically — it\'s safe ' +
           'to re-upload a file by mistake. If the same invoice or voucher number reappears with a ' +
           'DIFFERENT amount, it\'s held as a conflict instead of silently overwriting.',
      },
      {
        q: 'What is a "conflict" and how do I resolve one?',
        a: 'When a re-upload has the same reference number as something already stored but a ' +
           'different amount, it\'s excluded from reconciliation until you decide: Overwrite (use the ' +
           'new upload) or Ignore (keep what\'s stored). The bell icon in the header shows how many ' +
           'are waiting — open it to resolve them as cards, with an "overwrite/ignore all" option per ' +
           'register type.',
      },
      {
        q: 'Where can I see everything I\'ve uploaded?',
        a: 'Expand History in the sidebar (open by default) — it lists every GSTR-2A/2B snapshot and ' +
           'Purchase/Note Register batch for this client, with options to download a copy or delete ' +
           'an upload.',
      },
      {
        q: 'Can I rename or delete a generated report?',
        a: 'Yes — open the kebab (⋮) menu on any report card in Past Generated Reports.',
      },
      {
        q: 'Can reports save automatically without asking where each time?',
        a: 'Yes — set a Default Report Location for the client (via the settings icon in the ' +
           'workspace, or Manage Clients on the home screen) and new reports save straight there ' +
           'without a save dialog.',
      },
      {
        q: 'Can I work on more than one client at the same time?',
        a: 'Yes — hover a client\'s card on the home screen and click the open-in-new-window icon. A ' +
           'client already open in another window is shown greyed out and can\'t be opened a second ' +
           'time; clicking it switches to its existing window instead.',
      },
      {
        q: 'A report won\'t delete — what do I do?',
        a: 'Windows won\'t allow deleting a file that\'s currently open elsewhere (e.g. in Excel) — ' +
           'close it first, then try again. The confirm button stays put so you don\'t need to reopen ' +
           'the menu.',
      },
      {
        q: 'Does the app remember my theme choice?',
        a: 'Yes — pick light or dark when you first set your PIN, or switch anytime with the sun/moon ' +
           'icon; your choice is remembered the next time you open the app.',
      },
    ],

    // ---- sidebar uploads ----
    uploading: { gstr2a: false, purchase: false, credit: false, debit: false },

    // ---- sidebar history accordion ----
    historyExpanded: true,
    historyItems: [],
    historyLoading: false,
    historyDeleteConfirm: null,

    // ---- main content: reports ----
    availableFys: [],
    selectedFy: '',
    generatingReport: false,
    reportSummary: null,
    pastReports: [],
    reportsLoading: false,
    renamingReportId: null,
    renameValue: '',
    reportDeleteConfirm: null,
    reportMenuOpenId: null,
    reportSearch: '',
    reportSort: 'date_desc', // date_desc | date_asc | name_asc | name_desc

    // ---- conflicts (resolved as cards inside the notifications drawer,
    // not a separate modal -- see rightDrawer) ----
    conflictCounts: { purchase: 0, note: 0 },   // cheap counts, for the bell badge
    notifConflicts: { purchase: [], note: [] }, // full row detail, loaded when the drawer opens
    notifLoading: false,
    bulkConfirm: null, // null | {entity: 'purchase'|'note', action: 'overwrite'|'ignore'}

    // ---- generation date modal ----
    showGenDate: false,
    genDateRows: [],
    genDateError: '',
    genDateToday: '',
    genDateYesterday: '',

    // ---- toasts ----
    toasts: [],
    _toastId: 0,

    get filteredClients() {
      const q = this.clientSearch.trim().toLowerCase();
      if (!q) return this.clients;
      return this.clients.filter(c => c.name.toLowerCase().includes(q));
    },

    get selectedClient() {
      return this.clients.find(c => c.id === this.selectedClientId) || null;
    },

    get totalConflicts() {
      return this.conflictCounts.purchase + this.conflictCounts.note;
    },

    get filteredSortedReports() {
      const q = this.reportSearch.trim().toLowerCase();
      let list = this.pastReports;
      if (q) {
        list = list.filter(r =>
          this.reportFilename(r.report_path).toLowerCase().includes(q) ||
          String(r.fy_label).toLowerCase().includes(q));
      }
      list = [...list];
      const nameOf = r => this.reportFilename(r.report_path).toLowerCase();
      if (this.reportSort === 'date_asc') list.sort((a, b) => a.run_at.localeCompare(b.run_at));
      else if (this.reportSort === 'name_asc') list.sort((a, b) => nameOf(a).localeCompare(nameOf(b)));
      else if (this.reportSort === 'name_desc') list.sort((a, b) => nameOf(b).localeCompare(nameOf(a)));
      else list.sort((a, b) => b.run_at.localeCompare(a.run_at)); // date_desc, default
      return list;
    },

    get isDark() {
      if (this.theme) return this.theme === 'dark';
      return window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
    },

    setTheme(choice) {
      this.theme = choice;
      localStorage.setItem('theme', choice);
      document.documentElement.setAttribute('data-theme', choice);
    },

    toggleTheme() {
      this.setTheme(this.isDark ? 'light' : 'dark');
    },

    async init() {
      // Messages persist across app restarts (not per-client -- one shared
      // log for the whole app) via localStorage, which now actually
      // survives restarts since main.py sets private_mode=False. Loaded
      // once here; toast() re-saves on every new message.
      try {
        this.notifMessages = JSON.parse(localStorage.getItem('notifMessages') || '[]');
      } catch (e) {
        this.notifMessages = [];
      }

      // Keeps the picker's "already open elsewhere" card state fresh if
      // another window opens/closes a client while this window is still
      // sitting on the picker (no polling -- only reacts to actually
      // regaining focus).
      window.addEventListener('focus', () => {
        if (this.screen === 'main' && !this.selectedClientId) this.refreshOpenClientIds();
      });

      // Ctrl+Shift+A opens the Automation panel even before it's switched on
      // (that's where the Automation key is entered). Deliberately not a
      // visible button: other customers' copies don't offer Automation.
      window.addEventListener('keydown', (e) => {
        if (e.ctrlKey && e.shiftKey && (e.key === 'A' || e.key === 'a') && this.screen === 'main') {
          e.preventDefault();
          this.openAutomationDrawer();
        }
      });

      await this._waitForBridge();
      const state = await pywebview.api.get_bootstrap_state();
      this.fingerprint = state.fingerprint || '';
      if (!state.activated) {
        this.screen = 'activation';
        this.$nextTick(() => this.$refs.activationInput?.focus());
        return;
      }
      if (state.already_unlocked) {
        // Unlocked already in another window (same process, same in-memory
        // db) -- e.g. this window was opened via "open in new window".
        // Skip the PIN prompt entirely, it's the same data either way.
        await this.enterMainApp();
        return;
      }
      this.needsPinSetup = !!state.needs_pin_setup;
      this.screen = 'login';
      this.$nextTick(() => this.$refs.pinInput?.focus());
    },

    _waitForBridge() {
      if (window.pywebview && window.pywebview.api) return Promise.resolve();
      return new Promise(resolve => {
        window.addEventListener('pywebviewready', () => resolve(), { once: true });
      });
    },

    // ---------------- activation ----------------
    async copyFingerprint() {
      try {
        await navigator.clipboard.writeText(this.fingerprint);
        this.toast('Machine ID copied', 'success');
      } catch (e) {
        this.toast('Could not copy automatically — select and copy manually.', 'error');
      }
    },

    async submitActivation() {
      if (!this.activationKey.trim()) {
        this.activationError = 'Paste the activation key you were given.';
        return;
      }
      this.activationError = '';
      this.busy = true;
      try {
        const res = await pywebview.api.activate(this.activationKey.trim());
        if (!res.ok) { this.activationError = res.error; return; }
        this.needsPinSetup = true; // freshly activated machine is always also a first run
        this.screen = 'login';
        this.$nextTick(() => this.$refs.pinInput?.focus());
      } finally {
        this.busy = false;
      }
    },

    // ---------------- login ----------------
    async submitLogin() {
      this.loginError = '';
      this.busy = true;
      try {
        const res = await pywebview.api.unlock(this.pin, this.pinConfirm);
        if (!res.ok) { this.loginError = res.error; return; }
        await this.enterMainApp();
      } finally {
        this.busy = false;
      }
    },

    async enterMainApp() {
      this.clients = await pywebview.api.list_clients();
      this.screen = 'main';
      this.wfEnabled = (await pywebview.api.wf_is_enabled()).enabled;
      if (this.wfEnabled) this.startAutomationPolling();
      this.refreshOpenClientIds();
      // "Open in new window" gives this window an initial client to land on
      // directly, bypassing the picker -- set once by main.py, read once here.
      // Bypasses pickClient()'s "already open" guard deliberately: Python
      // already decided (in open_client_window) that this client wasn't
      // open anywhere before spawning this window. Also remembered for
      // backToClients(): a window opened this way stays pinned to its
      // client rather than navigating away from it -- see there.
      const initialClientId = await pywebview.api.get_initial_client_id();
      this.wasOpenedForSpecificClient = initialClientId != null && this.clients.some(c => c.id === initialClientId);
      if (this.wasOpenedForSpecificClient) {
        await this.selectClient(initialClientId);
      }
    },

    async refreshOpenClientIds() {
      this.openClientIds = await pywebview.api.get_open_client_ids();
    },

    // "< All Clients" in the workspace sidebar. A window opened via "open in
    // new window" is meant to stay showing its client -- per user decision,
    // clicking this there doesn't navigate it away, it just brings the
    // first/main window to the front instead. The first window itself (the
    // one that started on the picker) just goes back to the picker in place.
    async backToClients() {
      if (this.wasOpenedForSpecificClient) {
        await pywebview.api.focus_picker_window();
        return;
      }
      // Free up this client -- it's no longer open in this (or any) window
      // now that we're back at the picker, so it can be picked again.
      await pywebview.api.unregister_window_client(this.selectedClientId);
      this.selectedClientId = null;
      this.refreshOpenClientIds();
    },

    // ---------------- clients: selection / workspace ----------------
    // pickClient() is what the picker's client cards call -- it blocks
    // clients already open in another window. selectClient() itself has no
    // such guard since it's also used for the "open in new window" initial
    // jump above, which Python has already cleared.
    pickClient(id) {
      if (this.openClientIds.includes(id)) {
        const name = this.clients.find(c => c.id === id)?.name || 'This client';
        this.toast(`${name} is already open in another window.`, 'info');
        return;
      }
      this.selectClient(id);
    },

    async selectClient(id) {
      this.selectedClientId = id;
      this.historyExpanded = true;
      this.historyItems = [];
      this.historyDeleteConfirm = null;
      this.reportSummary = null;
      await pywebview.api.register_window_client(id);
      await Promise.all([this.loadFysAndReports(), this.loadHistory()]);
    },

    async loadFysAndReports() {
      this.reportsLoading = true;
      try {
        const [fys, reports, counts] = await Promise.all([
          pywebview.api.list_available_fys(this.selectedClientId),
          pywebview.api.list_reports(this.selectedClientId),
          pywebview.api.get_conflict_counts(this.selectedClientId),
        ]);
        this.availableFys = fys;
        if (!fys.includes(this.selectedFy)) this.selectedFy = fys[0] || '';
        this.pastReports = reports;
        this.conflictCounts = counts;
      } finally {
        this.reportsLoading = false;
      }
    },

    async openClientInNewWindow(id) {
      const name = this.clients.find(c => c.id === id)?.name || 'This client';
      const res = await pywebview.api.open_client_window(id);
      if (!res.ok) { this.toast(res.error || `Could not open a new window for ${name}.`, 'error'); return; }
      if (res.focused_existing) this.toast(`${name} is already open — switched to its window.`, 'info');
      this.refreshOpenClientIds();
    },

    // ---------------- manage clients modal ----------------
    openManageClients() {
      this.mcNewName = '';
      this.mcNewGstin = '';
      this.mcNewReportDir = '';
      this.mcAddError = '';
      this.mcEditingId = null;
      this.mcConfirmDeleteId = null;
      this.showManageClients = true;
    },

    async pickReportDir(target) {
      const res = await pywebview.api.pick_folder();
      if (res.cancelled || !res.ok) return;
      if (target === 'new') this.mcNewReportDir = res.path;
      else if (target === 'edit') this.mcEditReportDir = res.path;
      else if (target === 'settings') this.settingsReportDir = res.path;
    },

    // ---------------- client settings (workspace right drawer) ----------------
    openSettingsDrawer() {
      const c = this.selectedClient;
      if (!c) return;
      this.settingsName = c.name;
      this.settingsGstin = c.gstin;
      this.settingsReportDir = c.default_report_dir || '';
      this.settingsError = '';
      this.settingsTallyRows = [];
      this.rightDrawer = 'settings';
      if (this.wfEnabled) this.loadClientTally(c.id);
    },

    async loadClientTally(clientId) {
      const res = await pywebview.api.wf_get_client_tally(clientId);
      this.settingsTallyRows = res.rows.length ? res.rows : [{ fy_label: res.current_fy, company: '' }];
      this.wfCompaniesNote = 'Looking for open companies in TallyPrime...';
      const comp = await pywebview.api.wf_list_tally_companies();
      this.wfCompanies = comp.companies || [];
      this.wfCompaniesNote = comp.ok
        ? (this.wfCompanies.length ? 'Suggestions come from the companies open in TallyPrime.' : 'No company is open in TallyPrime; type the name exactly as Tally shows it.')
        : 'TallyPrime isn\'t reachable right now; type the company name exactly as Tally shows it.';
    },

    addTallyRow() {
      const years = this.settingsTallyRows.map(r => parseInt((r.fy_label || '').slice(0, 4))).filter(n => !isNaN(n));
      const next = years.length ? Math.min(...years) - 1 : new Date().getFullYear() - (new Date().getMonth() < 3 ? 1 : 0);
      this.settingsTallyRows.push({ fy_label: next + '-' + String(next + 1).slice(-2), company: '' });
    },

    async saveClientSettings() {
      if (!this.settingsName.trim()) {
        this.settingsError = 'Client name cannot be empty.';
        return;
      }
      const res = await pywebview.api.update_client(
        this.selectedClientId, this.settingsName, this.settingsGstin, this.settingsReportDir,
      );
      if (!res.ok) { this.settingsError = res.error; return; }
      if (this.wfEnabled) {
        const t = await pywebview.api.wf_set_client_tally(this.selectedClientId, this.settingsTallyRows);
        if (!t.ok) { this.settingsError = t.error; return; }
      }
      const c = this.clients.find(x => x.id === this.selectedClientId);
      if (c) {
        c.name = this.settingsName.trim();
        c.gstin = (this.settingsGstin || '').trim();
        c.default_report_dir = (this.settingsReportDir || '').trim();
      }
      this.toast(`Settings saved for "${c ? c.name : this.settingsName}"`, 'success');
      this.closeDrawer();
    },

    async submitAddClientMc() {
      if (!this.mcNewName.trim()) {
        this.mcAddError = 'Please enter a client name.';
        return;
      }
      const res = await pywebview.api.add_client(this.mcNewName, this.mcNewGstin, this.mcNewReportDir);
      if (!res.ok) { this.mcAddError = res.error; return; }
      this.mcAddError = '';
      this.clients.push(res.client);
      this.clients.sort((a, b) => a.name.localeCompare(b.name));
      this.mcNewName = '';
      this.mcNewGstin = '';
      this.mcNewReportDir = '';
      this.toast(`Client "${res.client.name}" added`, 'success');
    },

    startEditClient(c) {
      this.mcConfirmDeleteId = null;
      this.mcEditingId = c.id;
      this.mcEditName = c.name;
      this.mcEditGstin = c.gstin;
      this.mcEditReportDir = c.default_report_dir || '';
      this.mcEditError = '';
    },

    cancelEditClient() {
      this.mcEditingId = null;
    },

    async saveEditClient() {
      if (!this.mcEditName.trim()) {
        this.mcEditError = 'Client name cannot be empty.';
        return;
      }
      const res = await pywebview.api.update_client(
        this.mcEditingId, this.mcEditName, this.mcEditGstin, this.mcEditReportDir,
      );
      if (!res.ok) { this.mcEditError = res.error; return; }
      const c = this.clients.find(x => x.id === this.mcEditingId);
      if (c) {
        c.name = this.mcEditName.trim();
        c.gstin = (this.mcEditGstin || '').trim();
        c.default_report_dir = (this.mcEditReportDir || '').trim();
      }
      this.clients.sort((a, b) => a.name.localeCompare(b.name));
      this.mcEditingId = null;
      this.toast(`Client "${c ? c.name : this.mcEditName}" updated`, 'success');
    },

    askDeleteClient(id) {
      this.mcEditingId = null;
      this.mcConfirmDeleteId = id;
    },

    cancelDeleteClient() {
      this.mcConfirmDeleteId = null;
    },

    async doDeleteClient(id) {
      const client = this.clients.find(c => c.id === id);
      const res = await pywebview.api.delete_client(id);
      this.mcConfirmDeleteId = null;
      if (!res.ok) { this.toast(res.error || `Could not delete "${client?.name}".`, 'error'); return; }
      this.clients = this.clients.filter(c => c.id !== id);
      if (this.selectedClientId === id) this.selectedClientId = null;
      this.toast(`Client "${client?.name}" deleted`, 'info');
    },

    // ---------------- right-side drawer (notifications / info) ----------------
    closeDrawer() {
      this.rightDrawer = null;
      this.bulkConfirm = null;
    },

    async openInfoDrawer() {
      this.rightDrawer = 'info';
      if (this.changelogEntries.length === 0) {
        const data = await pywebview.api.get_changelog();
        this.changelogVersion = data.app_version;
        this.changelogEntries = data.entries;
      }
    },

    toggleFaq(idx) {
      if (this.openFaqs.has(idx)) this.openFaqs.delete(idx);
      else this.openFaqs.add(idx);
      this.openFaqs = new Set(this.openFaqs);
    },

    async openNotifDrawer() {
      this.rightDrawer = 'notifications';
      this.notifTab = 'conflicts';
      this.bulkConfirm = null;
      this.notifLoading = true;
      try {
        const [purchase, note] = await Promise.all([
          this.conflictCounts.purchase > 0
            ? pywebview.api.list_pending_conflicts(this.selectedClientId, 'purchase') : [],
          this.conflictCounts.note > 0
            ? pywebview.api.list_pending_conflicts(this.selectedClientId, 'note') : [],
        ]);
        this.notifConflicts = { purchase, note };
      } finally {
        this.notifLoading = false;
      }
    },

    // ---------------- sidebar uploads ----------------
    // Uploads no longer keep a persistent text log (there's no Upload tab to
    // hold one) -- the toast summarizes each upload, and the History
    // accordion (real snapshot/batch data) is the lasting record, so it's
    // refreshed after every upload if the user already has it open.
    async _afterUpload() {
      await this.loadFysAndReports();
      if (this.historyExpanded) await this.loadHistory();
    },

    async uploadGstr2a() {
      this.uploading.gstr2a = true;
      try {
        const res = await pywebview.api.upload_gstr2a(this.selectedClientId);
        if (res.cancelled) return;
        if (res.total_rows) {
          this.toast(
            `GSTR-2A/2B: ${res.files_count} file(s), ${res.total_rows} invoice rows, ${res.total_notes} note rows saved` +
            (res.period_min ? ` (periods ${res.period_min}–${res.period_max})` : ''),
            res.errors.length ? 'error' : 'success',
          );
        } else {
          this.toast('GSTR-2A/2B: no files were successfully processed.', 'error');
        }
        if (res.missing_generation_date && res.missing_generation_date.length) {
          this.openGenDateDialog(res.missing_generation_date);
        }
        await this._afterUpload();
      } finally {
        this.uploading.gstr2a = false;
      }
    },

    async uploadPurchase() {
      this.uploading.purchase = true;
      try {
        const res = await pywebview.api.upload_purchase(this.selectedClientId);
        if (res.cancelled) return;
        let msg = `Purchase Register: ${res.files_count} file(s), ${res.total_new} new, ${res.total_skipped} already stored (skipped)`;
        if (res.total_conflicts) msg += `, ${res.total_conflicts} amount conflict(s) — check the notifications bell`;
        this.toast(msg, res.errors.length ? 'error' : (res.total_conflicts ? 'info' : 'success'));
        await this._afterUpload();
      } finally {
        this.uploading.purchase = false;
      }
    },

    async uploadNote(noteType) {
      const key = noteType === 'credit' ? 'credit' : 'debit';
      this.uploading[key] = true;
      try {
        const res = await pywebview.api.upload_note(this.selectedClientId, noteType);
        if (res.cancelled) return;
        const label = noteType === 'credit' ? 'Credit Note Register' : 'Debit Note Register';
        let msg = `${label}: ${res.files_count} file(s), ${res.total_new} new, ${res.total_skipped} already stored (skipped)`;
        if (res.total_conflicts) msg += `, ${res.total_conflicts} amount conflict(s) — check the notifications bell`;
        this.toast(msg, res.errors.length ? 'error' : (res.total_conflicts ? 'info' : 'success'));
        await this._afterUpload();
      } finally {
        this.uploading[key] = false;
      }
    },

    // ---------------- sidebar history accordion ----------------
    async toggleHistory() {
      this.historyExpanded = !this.historyExpanded;
      if (this.historyExpanded && this.historyItems.length === 0) {
        await this.loadHistory();
      }
    },

    async loadHistory() {
      this.historyLoading = true;
      try {
        this.historyItems = await pywebview.api.get_history(this.selectedClientId);
      } finally {
        this.historyLoading = false;
      }
    },

    async downloadHistoryItem(item) {
      const res = await pywebview.api.download_history_item(item.kind, item.id);
      if (res.cancelled) return;
      if (!res.ok) { this.toast(res.error || `Could not download "${item.filename}".`, 'error'); return; }
      this.toast(`Downloaded "${item.filename}" to ${this.reportFilename(res.path)}`, 'success');
    },

    async deleteHistoryItem(item) {
      const res = await pywebview.api.delete_history_item(item.kind, item.id);
      this.historyDeleteConfirm = null;
      if (!res.ok) { this.toast(res.error || `Could not delete "${item.filename}".`, 'error'); return; }
      this.historyItems = this.historyItems.filter(i => !(i.kind === item.kind && i.id === item.id));
      this.toast(`Deleted "${item.filename}" from History`, 'info');
      await this.loadFysAndReports();
    },

    // ---------------- reports ----------------
    async generateReport() {
      if (!this.selectedFy) return;
      this.generatingReport = true;
      try {
        const res = await pywebview.api.generate_report(this.selectedClientId, this.selectedFy);
        if (res.cancelled) return;
        if (!res.ok) { this.toast(`Could not generate the FY ${this.selectedFy} report: ${res.error}`, 'error'); return; }
        this.reportSummary = res.summary;
        this.toast(`Report generated: ${this.reportDisplayName(res.path)} (FY ${res.fy_label})`, 'success');
        this.pastReports = await pywebview.api.list_reports(this.selectedClientId);
      } finally {
        this.generatingReport = false;
      }
    },

    async openReport(path) {
      const res = await pywebview.api.open_report(path);
      if (!res.ok) this.toast(res.error || `Could not open "${this.reportFilename(path)}".`, 'error');
    },

    // The whole card is the "open" action -- but not while the name is being
    // renamed, the delete confirm is showing, or the kebab menu is open, all
    // of which live inside the same card and shouldn't be shadowed by it.
    handleReportCardClick(r) {
      if (this.renamingReportId === r.run_id) return;
      if (this.reportDeleteConfirm === r.run_id) return;
      if (this.reportMenuOpenId === r.run_id) return;
      if (!r.file_exists) {
        this.toast(`"${this.reportFilename(r.report_path)}" no longer exists at its saved location.`, 'error');
        return;
      }
      this.openReport(r.report_path);
    },

    reportFilename(path) {
      return (path || '').split(/[\\/]/).pop();
    },

    reportDisplayName(path) {
      return this.reportFilename(path).replace(/\.xlsx$/i, '').toUpperCase();
    },

    startRenameReport(r) {
      this.renamingReportId = r.run_id;
      this.renameValue = this.reportFilename(r.report_path).replace(/\.xlsx$/i, '');
      this.$nextTick(() => this.$refs.renameInput?.focus());
    },

    cancelRenameReport() {
      this.renamingReportId = null;
    },

    async saveRenameReport(r) {
      const oldName = this.reportDisplayName(r.report_path);
      const res = await pywebview.api.rename_report(r.run_id, this.renameValue);
      if (!res.ok) { this.toast(res.error || `Could not rename "${oldName}".`, 'error'); return; }
      r.report_path = res.path;
      this.renamingReportId = null;
      this.toast(`Renamed "${oldName}" to "${this.reportDisplayName(res.path)}"`, 'success');
    },

    async deleteReport(r) {
      const name = this.reportDisplayName(r.report_path);
      const res = await pywebview.api.delete_report(r.run_id);
      if (!res.ok) {
        // Leave the confirm banner open on failure (most commonly: the file
        // is still open in Excel, since clicking a card now opens it) so
        // the user can just close the file and click Delete again right
        // there, instead of having to re-open the kebab menu from scratch.
        this.toast(res.error || `Could not delete "${name}".`, 'error');
        return;
      }
      this.reportDeleteConfirm = null;
      this.pastReports = this.pastReports.filter(x => x.run_id !== r.run_id);
      this.toast(`Report deleted: ${name} (FY ${r.fy_label})`, 'info');
    },

    // ---------------- pending conflicts (resolved as cards, in-drawer) ----------------
    async resolveConflictCard(row, action, entity) {
      const res = await pywebview.api.resolve_conflict(row.id, action, entity);
      const label = entity === 'purchase' ? 'invoice' : 'voucher';
      if (!res.ok) { this.toast(res.error || `Could not resolve the conflict for ${label} ${row.ref_no}.`, 'error'); return; }
      this.notifConflicts[entity] = this.notifConflicts[entity].filter(r => r.id !== row.id);
      this.conflictCounts[entity] = this.notifConflicts[entity].length;
      const verb = action === 'overwrite' ? 'Overwrote' : 'Ignored';
      this.toast(`${verb} ${label} ${row.ref_no} (${row.particulars})`, 'success');
    },

    async resolveAllGroup(entity, action) {
      this.bulkConfirm = null;
      const count = this.notifConflicts[entity].length;
      const groupLabel = entity === 'purchase' ? 'Purchase Register' : 'Credit/Debit Note';
      const res = await pywebview.api.resolve_all_conflicts(this.selectedClientId, action, entity);
      if (!res.ok) { this.toast(res.error || `Could not resolve the ${groupLabel} conflicts.`, 'error'); return; }
      this.notifConflicts[entity] = [];
      this.conflictCounts[entity] = 0;
      const verb = action === 'overwrite' ? 'Overwrote' : 'Ignored';
      this.toast(`${verb} all ${count} ${groupLabel} conflict(s)`, 'success');
    },

    // ---------------- generation date ----------------
    openGenDateDialog(missing) {
      const today = new Date();
      const yesterday = new Date(today.getTime() - 86400000);
      const fmt = d => `${String(d.getDate()).padStart(2, '0')}/${String(d.getMonth() + 1).padStart(2, '0')}/${d.getFullYear()}`;
      this.genDateToday = fmt(today);
      this.genDateYesterday = fmt(yesterday);
      this.genDateRows = missing.map(m => ({ snapshot_id: m.snapshot_id, filename: m.filename, value: m.current || '' }));
      this.genDateError = '';
      this.showGenDate = true;
    },

    async saveGenDates() {
      this.genDateError = '';
      this.busy = true;
      try {
        const entries = this.genDateRows.map(r => ({ snapshot_id: r.snapshot_id, date: r.value }));
        const res = await pywebview.api.set_generation_dates(entries);
        if (!res.ok) { this.genDateError = res.error; return; }
        this.showGenDate = false;
        if (res.saved) {
          const savedNames = this.genDateRows.filter(r => r.value.trim()).map(r => r.filename);
          const desc = savedNames.length <= 2 ? savedNames.join(' and ') : `${savedNames.length} files`;
          this.toast(`Portal generation date saved for ${desc}`, 'success');
          if (this.historyExpanded) await this.loadHistory();
        }
      } finally {
        this.busy = false;
      }
    },

    // ---------------- Automation ----------------
    async openAutomationDrawer() {
      this.wfError = '';
      this.rightDrawer = 'automation';
      await this.refreshAutomation();
    },

    async refreshAutomation() {
      const st = await pywebview.api.wf_status();
      this.wfEnabled = st.enabled;
      if (!st.enabled) { this.wfFingerprint = st.fingerprint; return; }
      // Don't overwrite fields the user is editing; only fill them the first time.
      if (!this.wfSettings || this.rightDrawer !== 'automation') this.wfSettings = st.settings;
      this.wfDownloads = st.downloads_folder;
      this.wfWatcher = st.watcher;
      this.wfEvents = st.events;
      return st;
    },

    async activateAutomation() {
      if (!this.wfKey.trim()) { this.wfError = 'Paste the Automation key first.'; return; }
      this.wfBusy = true;
      this.wfError = '';
      try {
        const res = await pywebview.api.wf_activate(this.wfKey.trim());
        if (!res.ok) { this.wfError = res.error; return; }
        this.wfKey = '';
        this.wfSettings = null;
        await this.refreshAutomation();
        this.startAutomationPolling();
        this.toast('Automation is switched on for this computer.', 'success');
      } finally {
        this.wfBusy = false;
      }
    },

    async saveAutomation() {
      this.wfBusy = true;
      this.wfError = '';
      try {
        const res = await pywebview.api.wf_save_settings(this.wfSettings);
        if (!res.ok) { this.wfError = res.error; return; }
        this.wfSettings = res.settings;
        this.toast('Automation settings saved.', 'success');
      } finally {
        this.wfBusy = false;
      }
    },

    async testTally() {
      this.wfTesting = true;
      try {
        // Test with the host/port on screen, even before Save.
        const save = await pywebview.api.wf_save_settings(this.wfSettings);
        if (!save.ok) { this.wfError = save.error; return; }
        this.wfSettings = save.settings;
        this.wfTallyResult = await pywebview.api.wf_test_tally(this.wfTestCompany || null);
        this.wfTestCompany = this.wfTallyResult.company || '';
        this.toast(this.wfTallyResult.ok ? 'Tally connection works.' : 'Tally connection test failed — see the steps in the Automation panel.',
                   this.wfTallyResult.ok ? 'success' : 'error');
        await this.refreshAutomation();
      } finally {
        this.wfTesting = false;
      }
    },

    async pickWatchFolder() {
      const res = await pywebview.api.wf_pick_watch_folder();
      if (res.ok && !res.cancelled) this.wfSettings.watch_folder = res.path;
    },

    async scanNow(includeOlder) {
      this.wfScanning = true;
      try {
        const res = await pywebview.api.wf_scan_now(!!includeOlder);
        if (!res.ok) { this.toast(res.error, 'error'); return; }
        const parts = [`${res.imported} picked up`];
        if (res.problems) parts.push(`${res.problems} need attention`);
        this.toast('Checked the folder: ' + parts.join(', ') + '.', res.problems ? 'error' : 'success');
        await this.refreshAutomation();
        if (res.imported && this.selectedClientId) this.loadHistory();
      } finally {
        this.wfScanning = false;
      }
    },

    async newTopic() {
      const res = await pywebview.api.wf_new_topic();
      this.wfSettings.ntfy_topic = res.topic;
      this.toast('New topic made. Subscribe to it again in the ntfy app.', 'info');
    },

    async testNotification() {
      const save = await pywebview.api.wf_save_settings(this.wfSettings);
      if (!save.ok) { this.wfError = save.error; return; }
      this.wfSettings = save.settings;
      const res = await pywebview.api.wf_test_notification();
      this.toast(res.ok ? 'Test notification sent — check the phone.' : res.error, res.ok ? 'success' : 'error');
    },

    async openPath(path) {
      const res = await pywebview.api.wf_open_path(path);
      if (!res.ok) this.toast(res.error, 'error');
    },

    async copyText(text, okMsg) {
      try {
        await navigator.clipboard.writeText(text);
        this.toast(okMsg, 'success');
      } catch (e) {
        this.toast('Could not copy automatically — select and copy manually.', 'error');
      }
    },

    wfTime(iso) {
      if (!iso) return '';
      const d = new Date(iso);
      return isNaN(d) ? iso : d.toLocaleString();
    },

    // Every 30 s: new auto-pickup activity shows as a toast, and the open
    // client's history refreshes if a file was just filed under it.
    startAutomationPolling() {
      if (this._wfPoll) return;
      const tick = async () => {
        if (this.screen !== 'main' || !this.wfEnabled) return;
        let st;
        try { st = await this.refreshAutomation(); } catch (e) { return; }
        if (!st || !st.events) return;
        const newest = st.events.length ? st.events[0].id : 0;
        if (this.wfLastEventId !== null) {
          const fresh = st.events.filter(e => e.id > this.wfLastEventId && (e.level === 'success' || e.level === 'warn' || e.level === 'error'));
          for (const e of fresh.reverse()) {
            this.toast(e.message, e.level === 'success' ? 'success' : 'error');
            if (e.client_id && e.client_id === this.selectedClientId && e.level === 'success') this.loadHistory();
          }
        }
        this.wfLastEventId = newest;
      };
      tick();
      this._wfPoll = setInterval(tick, 30000);
    },

    // ---------------- toasts ----------------
    toast(message, type = 'info') {
      const id = ++this._toastId;
      this.toasts.push({ id, message, type });
      setTimeout(() => { this.toasts = this.toasts.filter(t => t.id !== id); }, 4000);
      // Also logged to the notifications drawer's Messages tab, since toasts
      // themselves vanish after 4s -- errors especially are worth being able
      // to go back and re-read. Persisted to localStorage (shared across
      // clients and app restarts, not scoped to any one client) so it's
      // still there next time the app opens.
      this.notifMessages.unshift({ id, message, type, time: new Date().toLocaleString() });
      if (this.notifMessages.length > 50) this.notifMessages.length = 50;
      try {
        localStorage.setItem('notifMessages', JSON.stringify(this.notifMessages));
      } catch (e) { /* storage full or unavailable -- messages just won't persist this time */ }
    },
  };
}
