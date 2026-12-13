"""
Recognises GSTR-2B / GSTR-2A files the accountant downloads from the GST
portal, so they can be filed under the right client without an upload click.

Only files whose name says GSTR2B / GSTR2A are considered: portal downloads
are named like 042025_36ACQFS1575G1ZP_GSTR2B_06072026.xlsx (tax period,
GSTIN, generation date). A copy that arrived by email and was saved under
another name is deliberately ignored -- the accountant trusts only his own
portal download. Such files can still be uploaded by hand.
"""
import ctypes
import datetime as _dt
import hashlib
import os
import re
import sys

EXCEL_EXTS = (".xlsx", ".xls")
TEMP_MARKERS = (".crdownload", ".part", ".tmp", ".partial")

_KIND_RE = re.compile(r"GSTR[\s_-]?(2A|2B)", re.IGNORECASE)
_GSTIN_RE = re.compile(r"(?<![0-9A-Z])(\d{2}[A-Z]{5}\d{4}[A-Z][0-9A-Z]Z[0-9A-Z])(?![0-9A-Z])")
# 042025_<GSTIN>_GSTR2B_06072026
_PORTAL_NAME_RE = re.compile(
    r"(?P<period>\d{6})_(?P<gstin>\d{2}[A-Z]{5}\d{4}[A-Z][0-9A-Z]Z[0-9A-Z])_GSTR(?P<kind>2[AB])_(?P<gen>\d{8})",
    re.IGNORECASE,
)


def downloads_folder():
    """The user's real Downloads folder. On Windows it can be moved (e.g.
    into OneDrive), so ask the shell rather than assuming ~/Downloads."""
    if sys.platform == "win32":
        try:
            from ctypes import wintypes

            class GUID(ctypes.Structure):
                _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                            ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]

            # FOLDERID_Downloads {374DE290-123F-4565-9164-39C4925E467B}
            fid = GUID(0x374DE290, 0x123F, 0x4565,
                       (ctypes.c_ubyte * 8)(0x91, 0x64, 0x39, 0xC4, 0x92, 0x5E, 0x46, 0x7B))
            path_ptr = ctypes.c_wchar_p()
            if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(fid), 0, None,
                                                          ctypes.byref(path_ptr)) == 0:
                path = path_ptr.value
                ctypes.windll.ole32.CoTaskMemFree(path_ptr)
                if path and os.path.isdir(path):
                    return path
        except Exception:
            pass
    return os.path.join(os.path.expanduser("~"), "Downloads")


def looks_like_portal_file(filename):
    low = filename.lower()
    if not low.endswith(EXCEL_EXTS) or low.startswith("~$"):
        return False
    if any(m in low for m in TEMP_MARKERS):
        return False
    return bool(_KIND_RE.search(filename))


def file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _readme_details(path):
    """GSTIN and generation date from the 'Read me' sheet (newer portal
    format). Older downloads have no such sheet -- returns blanks then."""
    gstin = gen_date = ""
    try:
        if path.lower().endswith(".xlsx"):
            import openpyxl
            wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
            try:
                if "Read me" not in wb.sheetnames:
                    return gstin, gen_date
                rows = wb["Read me"].iter_rows(max_row=15, values_only=True)
                rows = [list(r) for r in rows]
            finally:
                wb.close()
        else:
            import xlrd
            wb = xlrd.open_workbook(path)
            if "Read me" not in wb.sheet_names():
                return gstin, gen_date
            sh = wb.sheet_by_name("Read me")
            rows = [sh.row_values(i) for i in range(min(15, sh.nrows))]
    except Exception:
        return gstin, gen_date
    for row in rows:
        cells = [c for c in row if c not in (None, "")]
        if len(cells) < 2:
            continue
        label = str(cells[0]).strip().lower()
        value = str(cells[-1]).strip()
        if label == "gstin" and not gstin:
            gstin = value.upper()
        elif "generation" in label and not gen_date:
            gen_date = value
    return gstin, gen_date


def identify(path):
    """Details of a portal GSTR-2A/2B file, or None when the name doesn't
    look like one: {kind: '2A'|'2B', gstin, period: 'MMYYYY'|'', gen_date:
    'DD/MM/YYYY'|''}. gstin can be '' when neither the name nor the file
    says which business it belongs to."""
    name = os.path.basename(path)
    if not looks_like_portal_file(name):
        return None
    kind = _KIND_RE.search(name).group(1).upper()
    gstin = period = gen_date = ""
    m = _PORTAL_NAME_RE.search(name)
    if m:
        gstin = m.group("gstin").upper()
        period = m.group("period")
        g = m.group("gen")
        try:
            gen_date = _dt.datetime.strptime(g, "%d%m%Y").strftime("%d/%m/%Y")
        except ValueError:
            gen_date = ""
    else:
        m2 = _GSTIN_RE.search(name.upper())
        if m2:
            gstin = m2.group(1)
    rm_gstin, rm_date = _readme_details(path)
    return {
        "kind": kind,
        # The file's own Read me sheet beats the file name (names can be edited).
        "gstin": rm_gstin or gstin,
        "period": period,
        "gen_date": rm_date or gen_date,
    }


def period_label(period):
    """'042025' -> 'Apr 2025'."""
    try:
        return _dt.datetime.strptime(period, "%m%Y").strftime("%b %Y")
    except (ValueError, TypeError):
        return ""
