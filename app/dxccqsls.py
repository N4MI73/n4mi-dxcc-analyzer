"""
LoTW's DXCC QSLs download (DXA-021, stage 1, 2026-11-29).

On the LoTW DXCC Account page, the left menu's "DXCC QSL Download" gives an
ADIF file (PROGRAMID "LoTW qslcards.php") with one record per contact that
earned a DXCC credit, paper cards included. Each record names the entity
(DXCC number), the contact (call, QSO date, band, mode group), the awards it
is credited toward (APP_LOTW_CREDIT_GRANTED, e.g. "DXCC-M,DXCC-RTTY,DXCC-17,
DXCC-CHAL,DXCC-5B-17") and the date ARRL processed it.

Checked against Dan's account on 2026-11-29: counting entities per award code
reproduced LoTW's "DXCC Credits Awarded" in every category.

Stage 1 rules:
  * The file is optional and never changes credits, counts or exports; the
    matrix stays the authority. It adds the grant date and the crediting
    contact to the entity report, and is cross-checked against the matrix.
  * Only the latest file is kept; each upload replaces the last.
  * Validated completely before anything is stored: a file that isn't a
    DXCC QSLs download, or names an unknown entity, changes nothing.
"""

import re
from dataclasses import dataclass
from datetime import date

from . import adif
from .categories import CW, DIGITAL, MATRIX_CATEGORIES, MIXED, PHONE, SAT

# LoTW award code -> the app's category. Other codes (Honor Roll, Challenge,
# 5-Band) are derived from these and ignored. DXCC-70 (70 cm) isn't a matrix
# category, so it's reported for information only.
CODES = {"DXCC-M": MIXED, "DXCC-CW": CW, "DXCC-PH": PHONE, "DXCC-RTTY": DIGITAL,
         "DXCC-SAT": SAT, "DXCC-160": "160M", "DXCC-80": "80M", "DXCC-60": "60M",
         "DXCC-40": "40M", "DXCC-30": "30M", "DXCC-20": "20M", "DXCC-17": "17M",
         "DXCC-15": "15M", "DXCC-12": "12M", "DXCC-10": "10M", "DXCC-6": "6M",
         "DXCC-2": "2M", "DXCC-70": "70CM"}
INFO_ONLY = {"70CM", "60M"}
MAX_RECORDS = 20_000          # Dan's account: 1,902; #1 Honor Roll everywhere is far below this


class DXCCQSLError(ValueError):
    """The file can't be used; the message is shown to the user."""


@dataclass(frozen=True)
class Credit:
    dxcc: int
    category: str
    call: str
    qso_date: str             # YYYY-MM-DD or ''
    band: str
    modegroup: str            # DATA / PHONE / CW / ...
    granted: str              # YYYY-MM-DD or '' (date ARRL processed it)
    application: str


def _iso(v):
    v = re.sub(r"\D", "", v or "")[:8]
    try:
        return date(int(v[:4]), int(v[4:6]), int(v[6:8])).isoformat() if len(v) == 8 else ""
    except ValueError:
        return ""


def parse(data: bytes, reference):
    """All credits in a DXCC QSLs file, validated. Raises DXCCQSLError."""
    try:
        header, records, partial = adif.read_records(data)
    except adif.ADIFError as e:
        raise DXCCQSLError(str(e)) from None
    if partial:
        raise DXCCQSLError("The file ends part-way through a record. Download it again.")
    if len(records) > MAX_RECORDS:
        raise DXCCQSLError(f"More than {MAX_RECORDS:,} records; this isn't a DXCC QSLs file.")
    if not any("APP_LOTW_CREDIT_GRANTED" in r for r in records) or \
            "qslcards" not in header.lower():
        raise DXCCQSLError("This isn't LoTW's DXCC QSLs download. On your LoTW DXCC Account "
                           "page, use DXCC QSL Download in the left menu.")
    credits = {}
    for i, r in enumerate(records, 1):
        dx = (r.get("DXCC") or "").strip()
        if not dx.isdigit() or int(dx) not in reference.by_dxcc:
            raise DXCCQSLError(f"Record {i} names DXCC entity {dx or '(blank)'!r}, which isn't "
                               "in the app's entity table. Nothing was changed.")
        codes = [c.strip().upper() for c in (r.get("APP_LOTW_CREDIT_GRANTED") or "").split(",")]
        mode = (r.get("APP_LOTW_MODE") or r.get("MODE") or "").strip()
        for code in codes:
            cat = CODES.get(code)
            if not cat:
                continue
            c = Credit(int(dx), cat, (r.get("CALL") or "").strip().upper()[:20],
                       _iso(r.get("QSO_DATE")), adif.band_of(r.get("BAND"))[:6],
                       (r.get("APP_LOTW_MODEGROUP") or mode).strip().upper()[:10],
                       _iso(r.get("APP_LOTW_DXCC_PROCESSED_DTG")),
                       (r.get("APP_LOTW_DXCC_APPLICATION_NR") or "").strip()[:10])
            key = (c.dxcc, cat)
            prev = credits.get(key)
            # Keep one contact per slot: the earliest grant (then QSO) date.
            if prev is None or (c.granted or "9999", c.qso_date) < (prev.granted or "9999",
                                                                      prev.qso_date):
                credits[key] = c
    if not credits:
        raise DXCCQSLError("The file lists no DXCC credits.")
    return list(credits.values())


def check(file_credits, matrix_credits, reference):
    """Compare the file with the current matrix, current entities only.
    Returns per-category counts and every slot where they disagree."""
    current = {e.dxcc for e in reference.current}
    in_file = {(c.dxcc, c.category) for c in file_credits if c.dxcc in current}
    in_matrix = {(d, cat) for d, cats in (matrix_credits or {}).items() if d in current
                 for cat in cats}
    cats = [c for c in MATRIX_CATEGORIES]
    counts = []
    for cat in cats:
        f = sum(1 for d, c in in_file if c == cat)
        m = sum(1 for d, c in in_matrix if c == cat)
        if f or m:
            counts.append({"category": cat, "file": f, "matrix": m})
    info = [{"category": cat, "file": sum(1 for d, c in in_file if c == cat)}
            for cat in sorted(INFO_ONLY) if any(c == cat for _, c in in_file)]
    only_matrix = sorted(s for s in in_matrix - in_file if s[1] in cats)
    only_file = sorted(s for s in in_file - in_matrix if s[1] in cats)
    by = {(c.dxcc, c.category): c for c in file_credits}
    diffs = [{"dxcc": d, "name": reference.by_dxcc[d].lotw_name, "category": cat,
              "matrix": True, "file": None} for d, cat in only_matrix]
    diffs += [{"dxcc": d, "name": reference.by_dxcc[d].lotw_name, "category": cat,
               "matrix": False, "file": by[(d, cat)].granted or "listed"} for d, cat in only_file]
    order = {c: i for i, c in enumerate(cats)}
    diffs.sort(key=lambda x: (x["name"], order[x["category"]]))
    return {"matches": not diffs, "counts": counts, "info": info, "differences": diffs}
