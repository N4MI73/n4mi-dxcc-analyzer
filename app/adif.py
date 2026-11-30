"""
Read an ADIF log export into contacts for the Log check (decision D62).

ADIF is a tagged text format: <NAME:LENGTH>value ... <EOR> per contact,
with an optional header ending in <EOH>. Checked against Dan's real exports
(2026-11-21 and 2026-11-27):

  * N3FJP ACLog: header, CRLF, plain ASCII, MODE plus SUBMODE (MFSK/FT4).
  * QRZ.com: header, LF, UTF-8 text with non-ASCII names, BAND in mixed case
    (20m / 20M), no SUBMODE (FT4, USB, LSB, VARA HF written as MODE).

Lengths: the ADIF specification counts characters, and QRZ does; some
programs count bytes. The two agree for plain ASCII. So the file is read
counting characters first; if any field then fails to end at a tag, it is
read again counting bytes, and whichever reading is clean wins. If neither
is clean the file is refused rather than half-read: a value landing in the
wrong field would be worse than a rejected file.

Nothing here touches the database. logcheck.py decides what a contact is
worth.
"""

import re
from datetime import datetime
from dataclasses import dataclass, field

from .categories import CW, DIGITAL, PHONE, SAT

MAX_FILE = 25 * 1024 * 1024        # Dan's largest export is 13 MB (QRZ, 12,000 QSOs)
MAX_RECORDS = 250_000
MAX_FIELD = 100_000                # one field's declared length

_TAG = re.compile(r"<([A-Za-z][A-Za-z0-9_]*)(?::(\d{1,9})(?::[A-Za-z])?)?>")
_TAG_B = re.compile(rb"<([A-Za-z][A-Za-z0-9_]*)(?::(\d{1,9})(?::[A-Za-z])?)?>")

# ---------- DXCC mode categories (rules confirmed by Dan, D62) ----------
# CW -> CW; SSB, AM, FM -> Phone; RTTY, FT8, FT4 (MFSK), PSK, JT65 and other
# data modes -> Digital. Digital voice and SSTV -> Phone (D63, 2026-11-28:
# ARRL DXCC Rule 1d says digital voice counts for Phone; ARRL's DXCC manager
# ruled SSTV counts as Phone, as reported by Club Log). Anything not listed,
# including FAX and ATV, is "unknown mode": listed, never guessed.
_DIGITAL_VOICE = {"DIGITALVOICE", "DSTAR", "C4FM", "DMR", "FREEDV", "M17", "DV"}
_PHONE = {"SSB", "USB", "LSB", "AM", "FM", "PHONE", "SSTV"} | _DIGITAL_VOICE
_DIGITAL = {
    "FT8", "FT4", "MFSK", "RTTY", "PSK", "PSK31", "PSK63", "PSK125", "QPSK31", "QPSK63",
    "JT65", "JT9", "JT4", "JT6M", "JT44", "Q65", "MSK144", "FSK441", "ISCAT", "JTMS",
    "OLIVIA", "CONTESTI", "DOMINO", "HELL", "THOR", "THRB", "ROS", "PKT", "PACTOR",
    "CLOVER", "AMTOR", "GTOR", "MT63", "OPERA", "JS8", "FST4", "DYNAMIC", "VARA HF",
    "VARA", "ARDOP", "DIG", "DATA", "DIGI", "FSK", "AFSK",
    "ASCI", "BPSK", "CHIP", "PAX", "PSKFEC", "TOR", "V4", "WINMOR",
}
UNKNOWN = "UNKNOWN"


def mode_category(mode, submode=""):
    """DXCC mode category for an ADIF MODE/SUBMODE: CW, PHONE, DIGITAL or
    UNKNOWN."""
    m, s = (mode or "").strip().upper(), (submode or "").strip().upper()
    if m in _DIGITAL_VOICE or s in _DIGITAL_VOICE:
        return PHONE
    if m == "CW":
        return CW
    if m in _PHONE:
        return PHONE
    if m in _DIGITAL or (not m and s in _DIGITAL):
        return DIGITAL
    if m == "" and s in _PHONE:
        return PHONE
    return UNKNOWN


def band_of(value):
    """'20m' / '20M' / ' 20 m ' -> '20M'; anything else upper-cased as given."""
    return re.sub(r"\s+", "", (value or "")).upper()


# ---------- reading the file ----------

class ADIFError(ValueError):
    """The file can't be read as ADIF; the message is shown to the user."""


@dataclass(frozen=True)
class Contact:
    call: str
    qso_date: str           # YYYY-MM-DD, or '' if missing/invalid
    time_on: str            # HHMM, or ''
    band: str               # normalised, e.g. '20M'
    mode: str               # as logged, e.g. 'MFSK/FT4'
    category: str           # CW / PHONE / DIGITAL / SAT / UNKNOWN
    dxcc: int | None
    station: str            # STATION_CALLSIGN, else OPERATOR, else ''
    lotw: bool              # the log says LoTW-confirmed (LOTW_QSL_RCVD Y)

    @property
    def key(self):
        """Same contact in two files: call, date, band, minute and mode."""
        return (self.call, self.qso_date, self.band, self.time_on, self.category, self.station)


@dataclass
class ReadResult:
    contacts: list = field(default_factory=list)
    partial: bool = False          # data after the last <EOR> was ignored
    records: int = 0


def _scan(body, tag_re, as_text):
    """Return (records, suspect_count). Each record is a dict of upper-cased
    field names. A field is 'suspect' when its value isn't followed by a tag,
    whitespace or the end of the file: the length was counted differently."""
    lt, ws = ("<", " \t\r\n") if as_text else (b"<", b" \t\r\n")
    records, cur, pos, suspect = [], {}, 0, 0
    n = len(body)
    while True:
        m = tag_re.search(body, pos)
        if not m:
            break
        name = m.group(1).upper() if as_text else m.group(1).decode("ascii").upper()
        if name == "EOR":
            records.append(cur)
            if len(records) > MAX_RECORDS:
                raise ADIFError(f"More than {MAX_RECORDS:,} contacts in one file.")
            cur, pos = {}, m.end()
            continue
        if m.group(2) is None:          # <EOH> or a bare tag
            pos = m.end()
            continue
        length = int(m.group(2))
        if length > MAX_FIELD:
            raise ADIFError(f"A {name} field claims {length:,} characters, which isn't a real log.")
        start, end = m.end(), m.end() + length
        if end > n:
            suspect += 1
            break
        nxt = body[end:end + 1]
        if nxt and nxt != lt and nxt not in ws:
            suspect += 1
        val = body[start:end]
        cur[name] = val if as_text else val.decode("utf-8", "replace")
        pos = end
    return records, suspect, bool(cur)


def _split_header(text):
    """ADIF: a file whose first character is '<' has no header."""
    if text[:1] == "<":
        return 0
    i = text.lower().find("<eoh>")
    if i < 0:
        raise ADIFError("This isn't an ADIF file: there's no <EOH> after the header. "
                        "Export your log as ADIF (.adi).")
    return i + 5


def _date(v):
    v = (v or "").strip()
    if not re.fullmatch(r"\d{8}", v) or not "1945" <= v[:4] <= "2100":
        return ""
    try:
        return datetime.strptime(v, "%Y%m%d").date().isoformat()
    except ValueError:
        return ""


def _contact(r):
    dx = (r.get("DXCC") or "").strip()
    mode, sub = (r.get("MODE") or "").strip(), (r.get("SUBMODE") or "").strip()
    sat = (r.get("PROP_MODE") or "").strip().upper() == "SAT"
    station = (r.get("STATION_CALLSIGN") or r.get("OPERATOR") or "").strip().upper()
    time_on = re.sub(r"\D", "", r.get("TIME_ON") or "")[:4]
    return Contact(
        call=(r.get("CALL") or "").strip().upper(),
        qso_date=_date(r.get("QSO_DATE")),
        time_on=time_on if len(time_on) == 4 else "",
        band=band_of(r.get("BAND")),
        mode=f"{mode}/{sub}" if sub else mode,
        category=SAT if sat else mode_category(mode, sub),
        dxcc=int(dx) if dx.isdigit() and int(dx) > 0 else None,
        station=station,
        lotw=(r.get("LOTW_QSL_RCVD") or "").strip().upper() in ("Y", "V"),
    )


def read_records(data: bytes):
    """Parse one ADIF file into (header_text, records, partial), each record a
    dict of upper-cased field names. Raises ADIFError if it can't be read
    cleanly. Shared by the Log check and the DXCC QSLs import."""
    if len(data) > MAX_FILE:
        raise ADIFError(f"This file is larger than {MAX_FILE // (1024 * 1024)} MB. "
                        "Export a shorter date range.")
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    text = data.decode("utf-8", "replace")
    start = _split_header(text)
    records, suspect, partial = _scan(text[start:], _TAG, True)
    if suspect:
        bstart = data.lower().find(b"<eoh>")
        bstart = 0 if data[:1] == b"<" else bstart + 5
        b_records, b_suspect, b_partial = _scan(data[bstart:], _TAG_B, False)
        if b_suspect:
            raise ADIFError("Some fields in this file don't match their stated lengths, so it "
                            "can't be read safely. Try exporting it again.")
        records, partial = b_records, b_partial
    if not records:
        raise ADIFError("No contacts found in this file (no <EOR> markers).")
    return text[:start], records, partial


def read_adif(data: bytes) -> ReadResult:
    """Parse one log file into contacts. Raises ADIFError if it can't be read cleanly."""
    _, records, partial = read_records(data)
    return ReadResult(contacts=[_contact(r) for r in records], partial=partial,
                      records=len(records))


def merge(results):
    """Combine several files' contacts, dropping duplicates (same call, date,
    band, minute and station). A contact counts as LoTW-confirmed if any file
    says so (Dan's two N4MI exports disagreed on 7 contacts)."""
    out = {}
    for res in results:
        for c in res.contacts:
            prev = out.get(c.key)
            if prev is None:
                out[c.key] = c
            elif c.lotw and not prev.lotw:
                out[c.key] = Contact(**{**prev.__dict__, "lotw": True})
    return list(out.values())

