"""
Log check: worked, not confirmed (decision D62, 2026-11-21; N4MI only,
2026-11-27).

Dan uploads ADIF exports of his log. Each contact is placed by its ADIF DXCC
number (never guessed from the callsign), given a DXCC mode category, and
checked against the current matrix, the operating profile, pending marks,
paper cards and the WORKED contacts already added. The result is a review
list: contacts that would fill a still-needed slot if confirmed. Dan ticks
the ones worth chasing and adds them as WORKED (stored like a paper card);
nothing else from the log is kept.

Rules:
  * Only contacts made under the account's callsign (from the matrix paste)
    are considered. Others are counted as skipped (Dan: N1ADM contacts are
    too old to be worth chasing). A contact with no station callsign is
    taken to be the account's.
  * One contact counts toward Mixed, its mode category and its band; a
    Satellite contact (PROP_MODE SAT) counts toward Satellite only.
  * Only Mixed and the profile's slots count as needed. Bands and modes
    outside the profile are left out.
  * Won't-submit marks don't cover a slot (that confirmation will never be
    used), awaiting marks, paper cards and WORKED contacts do.
  * "Mark it": a contact the log shows as LoTW-confirmed whose slot is
    neither credited nor covered is listed separately, because it is
    probably awaiting credit. The matrix stays the authority.
  * No check of QSO dates against an entity's start date (D62, noted in the
    guide).
  * WORKED is never a credit. It clears when an import shows every category
    its contact covers credited (as paper cards do).
"""

from dataclasses import dataclass
from datetime import date

from .adif import DV, UNKNOWN
from .categories import BANDS, LABELS, MIXED, PROFILE_MODES, SAT
from .marks import AWAITING

CALL_MAX, DATE_LEN = 20, 10


@dataclass(frozen=True)
class Worked:
    """A logged contact Dan chose to chase (a WORKED pill)."""
    dxcc: int
    band: str | None          # None for a Satellite contact
    mode: str                 # CW, PHONE, DIGITAL or SAT
    call: str
    qso_date: str             # YYYY-MM-DD
    time_on: str = ""         # HHMM

    @property
    def categories(self):
        if self.mode == SAT:
            return [SAT]
        return [MIXED, self.mode, self.band]

    @property
    def key(self):
        return (self.call, self.qso_date, self.band or "", self.time_on, self.mode)


def check_worked(w, reference):
    """None if the WORKED contact's fields are valid, otherwise a reason."""
    ent = reference.by_dxcc.get(w.dxcc)
    if ent is None or ent.deleted:
        return "Not a current DXCC entity."
    if w.mode not in PROFILE_MODES:
        return f"Unknown mode category {w.mode!r}."
    if w.mode == SAT:
        if w.band is not None:
            return "A Satellite contact has no band."
    elif w.band not in BANDS:
        return f"Unknown band {w.band!r}."
    bare = w.call.replace("/", "")
    if not w.call or len(w.call) > CALL_MAX or not (bare.isascii() and bare.isalnum()):
        return "A callsign is required."
    try:
        ok = len(w.qso_date) == DATE_LEN and date.fromisoformat(w.qso_date).year >= 1945
    except ValueError:
        ok = False
    if not ok:
        return "A QSO date (YYYY-MM-DD) is required."
    if w.time_on and not (len(w.time_on) == 4 and w.time_on.isdigit()):
        return "The time must be HHMM."
    return None


def needed_fills(categories, dxcc, credits, profile):
    """Categories this contact would add that are still needed: not credited,
    and Mixed or in the profile."""
    have = credits.get(dxcc, frozenset())
    keep = (MIXED,) + profile.slot_categories
    return [c for c in categories if c not in have and c in keep]


def is_cleared(w, credits):
    """True once an import shows every category the contact covers credited."""
    have = credits.get(w.dxcc, frozenset())
    return all(c in have for c in w.categories)


class Coverage:
    """What already covers a slot: an awaiting mark, a paper card or WORKED."""

    def __init__(self, marks, cards, worked, credits, profile):
        self.slots = {}
        for m in marks:
            if m.state == AWAITING:
                self.slots.setdefault((m.dxcc, m.category), set()).add("awaiting")
        for c in cards:
            for cat in needed_fills(c.categories, c.dxcc, credits, profile):
                self.slots.setdefault((c.dxcc, cat), set()).add("card")
        for w in worked:
            for cat in needed_fills(w.categories, w.dxcc, credits, profile):
                self.slots.setdefault((w.dxcc, cat), set()).add("worked")

    def of(self, dxcc, cat):
        return sorted(self.slots.get((dxcc, cat), ()))


def _categories(c):
    if c.category == SAT:
        return [SAT]
    return [MIXED, c.category, c.band]


def analyse(contacts, *, account, credits, profile, reference, marks, cards, worked):
    """Build the Log check report from merged contacts. Pure: no database."""
    account = (account or "").upper()
    worked_keys = {w.key for w in worked}
    cover = Coverage(marks, cards, worked, credits, profile)
    report = {"read": len(contacts), "skipped_calls": {}, "outside": 0, "credited": 0,
              "unplaced": [], "candidates": [], "mark_it": []}
    for c in contacts:
        if c.station and account and c.station != account:
            report["skipped_calls"][c.station] = report["skipped_calls"].get(c.station, 0) + 1
            continue
        reason = None
        ent = reference.by_dxcc.get(c.dxcc) if c.dxcc else None
        if c.dxcc is None:
            reason = "no DXCC number in the log"
        elif ent is None:
            reason = f"DXCC {c.dxcc} isn't a known entity"
        elif ent.deleted:
            reason = f"{ent.lotw_name} is a deleted entity"
        elif c.category == DV:
            reason = f"{c.mode} is digital voice, not yet mapped to a DXCC mode"
        elif c.category == UNKNOWN:
            reason = f"mode {c.mode or '(blank)'} isn't recognised"
        elif not c.call or not c.qso_date:
            reason = "callsign or QSO date missing"
        elif c.category != SAT and not c.band:
            reason = "no band in the log"
        elif c.category != SAT and c.band not in BANDS:
            report["outside"] += 1          # 60 m, 70 cm and other non-DXCC-matrix bands
            continue
        if reason:
            report["unplaced"].append({"call": c.call, "qso_date": c.qso_date, "band": c.band,
                                       "mode": c.mode, "dxcc": c.dxcc, "reason": reason})
            continue
        cats = _categories(c)
        fills = needed_fills(cats, c.dxcc, credits, profile)
        if not fills:
            if any(x not in credits.get(c.dxcc, ()) for x in cats):
                report["outside"] += 1       # adds credit only outside the profile
            else:
                report["credited"] += 1
            continue
        covered = {cat: cover.of(c.dxcc, cat) for cat in fills}
        open_ = [cat for cat in fills if not covered[cat]]
        mode = SAT if c.category == SAT else c.category
        row = {"dxcc": c.dxcc, "name": ent.lotw_name, "prefix": ent.prefix, "call": c.call,
               "qso_date": c.qso_date, "time_on": c.time_on,
               "band": None if mode == SAT else c.band, "mode": mode, "logged_mode": c.mode,
               "fills": fills, "open": open_, "covered": {k: v for k, v in covered.items() if v},
               "new": MIXED in fills, "lotw": c.lotw,
               "added": Worked(c.dxcc, None if mode == SAT else c.band, mode, c.call,
                               c.qso_date, c.time_on).key in worked_keys}
        if c.lotw and open_ and not row["added"]:
            report["mark_it"].append(row)
        else:
            report["candidates"].append(row)
    def order(r):
        return (not r["new"], r["name"], r["qso_date"], r["time_on"], r["call"])

    report["candidates"].sort(key=order)
    report["mark_it"].sort(key=order)
    report["unplaced"].sort(key=lambda r: (r["reason"], r["qso_date"], r["call"]))
    report["new_entities"] = len({r["dxcc"] for r in report["candidates"] if r["new"]})
    return report


def fills_label(fills):
    return ", ".join(LABELS.get(f, f) for f in fills)
