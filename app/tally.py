"""
Read-only connection to TallyPrime over its built-in XML/HTTP server.

TallyPrime answers XML requests on http://localhost:9000 once its
Connectivity setting is on (F1 Help > Settings > Connectivity > Client/Server
configuration: "TallyPrime acts as" = Both, Port = 9000). Every request here
is an Export (read); nothing in this module writes to Tally.

Tally's XML has a few habits handled below:
  - control characters encoded as &#4; and similar, which are not legal XML
  - occasionally a UTF-16 response with a BOM instead of UTF-8
  - amounts are signed: negative = debit, positive = credit
  - a Collection of Company only lists companies currently loaded in Tally
"""
import datetime as _dt
import re
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

DEFAULT_HOST = "localhost"
DEFAULT_PORT = 9000
TIMEOUT_SECONDS = 30


class TallyError(Exception):
    pass


# Character references XML 1.0 forbids (C0 controls except tab/LF/CR).
_BAD_CHAR_REF = re.compile(r"&#(?:x0*[0-8bBcCeEfF]|x0*1[0-9a-fA-F]|0*(?:[0-8]|1[124-9]|2[0-9]|3[01]));")
_BAD_RAW_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _decode(raw):
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text = raw.decode("utf-16")
    else:
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("latin-1")
    text = _BAD_CHAR_REF.sub("", text)
    return _BAD_RAW_CHARS.sub("", text)


def _esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def tally_date(d):
    """date -> '1-Apr-2025', the form Tally's static variables accept."""
    return f"{d.day}-{d.strftime('%b')}-{d.year}"


def parse_tally_date(s):
    """'20250402' -> date(2025, 4, 2); anything else -> None."""
    s = (s or "").strip()
    try:
        return _dt.datetime.strptime(s, "%Y%m%d").date()
    except ValueError:
        return None


def _num(s):
    s = (s or "").strip().replace(",", "")
    if not s:
        return 0.0
    # Foreign-currency amounts look like "-100.00 @ 1 = -100.00"; keep the base value.
    if "=" in s:
        s = s.split("=")[-1].strip()
    m = re.match(r"^-?\d+(?:\.\d+)?", s)
    return float(m.group(0)) if m else 0.0


def _text(el, tag):
    child = el.find(tag)
    return (child.text or "").strip() if child is not None and child.text else ""


def _collection_request(coll_id, coll_type, fetch, company=None, from_date=None, to_date=None,
                        filters=None):
    """Builds an Export/Collection envelope with an inline TDL collection."""
    statics = ["<SVEXPORTFORMAT>$$SysName:XML</SVEXPORTFORMAT>"]
    if company:
        statics.append(f"<SVCURRENTCOMPANY>{_esc(company)}</SVCURRENTCOMPANY>")
    if from_date:
        statics.append(f"<SVFROMDATE>{tally_date(from_date)}</SVFROMDATE>")
    if to_date:
        statics.append(f"<SVTODATE>{tally_date(to_date)}</SVTODATE>")
    filter_xml = ""
    formulae = ""
    if filters:
        filter_xml = "<FILTERS>" + ", ".join(name for name, _ in filters) + "</FILTERS>"
        formulae = "".join(f'<SYSTEM TYPE="Formulae" NAME="{name}">{expr}</SYSTEM>'
                           for name, expr in filters)
    return (
        "<ENVELOPE><HEADER><VERSION>1</VERSION><TALLYREQUEST>Export</TALLYREQUEST>"
        f"<TYPE>Collection</TYPE><ID>{coll_id}</ID></HEADER><BODY><DESC>"
        f"<STATICVARIABLES>{''.join(statics)}</STATICVARIABLES>"
        "<TDL><TDLMESSAGE>"
        f'<COLLECTION NAME="{coll_id}" ISMODIFY="No"><TYPE>{coll_type}</TYPE>'
        f"<FETCH>{fetch}</FETCH>{filter_xml}</COLLECTION>{formulae}"
        "</TDLMESSAGE></TDL></DESC></BODY></ENVELOPE>"
    )


class TallyClient:
    def __init__(self, host=DEFAULT_HOST, port=DEFAULT_PORT, timeout=TIMEOUT_SECONDS):
        self.host = (host or DEFAULT_HOST).strip()
        self.port = int(port or DEFAULT_PORT)
        self.timeout = timeout
        # Raw request/response pairs from this client, kept for the
        # diagnostics file -- lets the vendor see Tally's real output.
        self.transcript = []

    @property
    def url(self):
        return f"http://{self.host}:{self.port}"

    def _post(self, body, label):
        req = urllib.request.Request(
            self.url, data=body.encode("utf-8"),
            headers={"Content-Type": "text/xml;charset=utf-8"}, method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read()
        except urllib.error.URLError as e:
            self.transcript.append((label, body, f"CONNECTION FAILED: {e}"))
            raise TallyError(
                f"Couldn't reach TallyPrime at {self.url}. Is TallyPrime open, and is "
                f"Connectivity turned on (F1 Help > Settings > Connectivity, port {self.port})?"
            ) from e
        except OSError as e:
            self.transcript.append((label, body, f"CONNECTION FAILED: {e}"))
            raise TallyError(f"Couldn't reach TallyPrime at {self.url}: {e}") from e
        text = _decode(raw)
        self.transcript.append((label, body, text))
        return text

    def _parse(self, text):
        try:
            root = ET.fromstring(text)
        except ET.ParseError as e:
            raise TallyError(f"TallyPrime sent a reply this tool couldn't read ({e}).") from e
        # Tally reports request problems inside the envelope rather than via HTTP status.
        err = root.find(".//LINEERROR")
        if err is not None and (err.text or "").strip():
            raise TallyError(f"TallyPrime said: {err.text.strip()}")
        return root

    def ping(self):
        """True when the server answers. A plain GET returns
        '<RESPONSE>TallyPrime Server is Running</RESPONSE>'."""
        try:
            with urllib.request.urlopen(self.url, timeout=min(self.timeout, 5)) as resp:
                text = _decode(resp.read())
        except (urllib.error.URLError, OSError) as e:
            self.transcript.append(("ping", "GET /", f"CONNECTION FAILED: {e}"))
            return False, str(e)
        self.transcript.append(("ping", "GET /", text))
        return True, re.sub(r"<[^>]+>", "", text).strip()

    def list_companies(self):
        """Companies currently loaded in TallyPrime: [{name, books_from, starting_from}]."""
        body = _collection_request("GSTReconCompanies", "Company", "Name, StartingFrom, BooksFrom")
        root = self._parse(self._post(body, "companies"))
        out = []
        for el in root.iter("COMPANY"):
            name = el.get("NAME") or _text(el, "NAME")
            if not name:
                continue
            out.append({
                "name": name,
                "books_from": parse_tally_date(_text(el, "BOOKSFROM")),
                "starting_from": parse_tally_date(_text(el, "STARTINGFROM")),
            })
        return out

    def list_ledgers(self, company):
        """[{name, parent, gstin, state}] for every ledger in the company."""
        body = _collection_request(
            "GSTReconLedgers", "Ledger",
            "Name, Parent, PartyGSTIN, LedStateName, StateName, LedGSTRegDetails",
            company=company,
        )
        root = self._parse(self._post(body, f"ledgers:{company}"))
        out = []
        for el in root.iter("LEDGER"):
            name = el.get("NAME") or _text(el, "NAME")
            if not name:
                continue
            gstin = _text(el, "PARTYGSTIN")
            if not gstin:
                # TallyPrime 3.0+ keeps GST registration in a dated sub-list.
                for reg in el.iter("LEDGSTREGDETAILS.LIST"):
                    gstin = _text(reg, "GSTIN")
                    if gstin:
                        break
            out.append({
                "name": name,
                "parent": _text(el, "PARENT"),
                "gstin": gstin.upper(),
                "state": _text(el, "LEDSTATENAME") or _text(el, "STATENAME"),
            })
        return out

    def list_vouchers(self, company, from_date, to_date, kind="purchase"):
        """Purchase (or sales) vouchers in a date range, cancelled and
        optional ones left out. Each: {date, voucher_type, voucher_number,
        reference, reference_date, party, party_gstin, master_id, guid,
        ledger_entries: [{ledger, amount}]}  (amount: negative = debit)."""
        predicate = {"purchase": "$$IsPurchase:$VoucherTypeName",
                     "sales": "$$IsSales:$VoucherTypeName"}[kind]
        body = _collection_request(
            f"GSTRecon{kind.title()}Vouchers", "Voucher",
            "Date, VoucherTypeName, VoucherNumber, Reference, ReferenceDate, PartyLedgerName, "
            "PartyGSTIN, MasterID, GUID, IsCancelled, IsOptional, AllLedgerEntries, LedgerEntries",
            company=company, from_date=from_date, to_date=to_date,
            filters=[("GSTReconKind", predicate)],
        )
        root = self._parse(self._post(body, f"{kind}-vouchers:{company}"))
        out = []
        for el in root.iter("VOUCHER"):
            if _text(el, "ISCANCELLED") == "Yes" or _text(el, "ISOPTIONAL") == "Yes":
                continue
            entries = []
            for tag in ("ALLLEDGERENTRIES.LIST", "LEDGERENTRIES.LIST"):
                for le in el.findall(tag):
                    ledger = _text(le, "LEDGERNAME")
                    if ledger:
                        entries.append({"ledger": ledger, "amount": _num(_text(le, "AMOUNT"))})
            out.append({
                "date": parse_tally_date(_text(el, "DATE")),
                "voucher_type": _text(el, "VOUCHERTYPENAME") or el.get("VCHTYPE", ""),
                "voucher_number": _text(el, "VOUCHERNUMBER"),
                "reference": _text(el, "REFERENCE"),
                "reference_date": parse_tally_date(_text(el, "REFERENCEDATE")),
                "party": _text(el, "PARTYLEDGERNAME"),
                "party_gstin": _text(el, "PARTYGSTIN").upper(),
                "master_id": _text(el, "MASTERID"),
                "guid": _text(el, "GUID"),
                "ledger_entries": entries,
            })
        return out
