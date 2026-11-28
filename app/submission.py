"""
Submission advisor (D24, scope D64, 2026-11-28).

Dan applies for new LoTW credits only when a submission would earn a new
award or endorsement. This module answers "would submitting now earn
anything?" for every award he tracks:

  * Mixed, CW, Phone, Digital and each profile band (ARRL sticker levels
    from app/data/award_levels.csv),
  * the DXCC Challenge (band points 160-6 m),
  * 5-Band DXCC (100 on 80/40/20/15/10 m, band endorsements at 100 on
    160/30/17/12/6/2 m),
  * Honor Roll (within the top 10 of the current entities) and #1 Honor Roll
    (all of them), for Mixed, Phone, CW and Digital.

Rules:
  * Credited counts come from the current matrix, current entities only
    (deleted entities don't count toward these awards).
  * Pending = awaiting marks plus paper cards in hand or submitted, counted
    once per slot even when a mark and a card both cover it, and only where
    the slot isn't already credited. Won't-submit marks and WORKED contacts
    are left out. Pending is never credit: the page shows "if submitted".
  * The next level is the first level above the credited count, which is the
    sticker already earned whether or not it was claimed.
  * "Held" is the user's own note that an award was issued. It never changes
    a count; it only decides HELD vs EARNED (not claimed).
"""

import csv
from pathlib import Path

from .categories import BANDS, CW, DIGITAL, LABELS, MIXED, PHONE, SAT
from .marks import AWAITING

LEVELS_FILE = Path(__file__).parent / "data" / "award_levels.csv"
CLOSE = 10                                   # "within 10 of the next level" (D64)
LOWBAND = {"160M", "80M", "6M", "2M", SAT}   # ARRL's second sticker scale
CHALLENGE_BANDS = ("160M", "80M", "40M", "30M", "20M", "17M", "15M", "12M", "10M", "6M")
FIVE_BAND = ("80M", "40M", "20M", "15M", "10M")
FIVE_BAND_ENDORSE = ("160M", "30M", "17M", "12M", "6M", "2M")
HONOR_ROLL_MODES = (MIXED, CW, PHONE, DIGITAL)
FIVE_BAND_MIN, CHALLENGE_MIN, AWARD_MIN = 100, 1000, 100
HR_BELOW_TOP = 9                             # 331 of 340: "within the top 10"
GROUPS = ("standard", "lowband", "challenge")


def load_levels(path=LEVELS_FILE):
    """{group: [(from, to, step), ...]} from the data file. A bad row stops
    start-up, as the other data files do."""
    out = {g: [] for g in GROUPS}
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            g = row["group"].strip()
            lo, hi, step = int(row["from"]), int(row["to"]), int(row["step"])
            if g not in out or lo <= 0 or hi < lo or step < 0 or (step == 0 and hi != lo):
                raise ValueError(f"award_levels.csv: bad row {row}")
            out[g].append((lo, hi, step))
    for g, rows in out.items():
        if not rows:
            raise ValueError(f"award_levels.csv: no rows for {g}")
    return out


def level_list(rows, cap):
    """Every sticker level, sorted, up to cap (the number of current entities
    for the entity awards)."""
    levels = set()
    for lo, hi, step in rows:
        if step == 0:
            levels.add(lo)
            continue
        levels.update(range(lo, min(hi, cap) + 1, step))
    return sorted(x for x in levels if x <= cap)


def next_level(levels, count):
    """First level above count, or None (all reached, or beyond the known rule)."""
    return next((x for x in levels if x > count), None)


def crossed(levels, before, after):
    """Levels reached by going from before to after (both inclusive of after)."""
    return [x for x in levels if before < x <= after]


def group_of(cat):
    return "lowband" if cat in LOWBAND else "standard"


def pending_slots(marks, cards, credits, current):
    """{(dxcc, category)} that a submission would credit: awaiting marks and
    paper cards (in hand or submitted), not already credited, current only."""
    out = set()
    for m in marks:
        if m.state == AWAITING and m.dxcc in current:
            out.add((m.dxcc, m.category))
    for c in cards:
        if c.dxcc in current:
            out.update((c.dxcc, cat) for cat in c.categories)
    return {(d, cat) for d, cat in out if cat not in credits.get(d, frozenset())}


def award_ids(profile):
    """Every award the page can show, for validating the Held setting."""
    cats = (MIXED, CW, PHONE, DIGITAL) + tuple(b for b in BANDS if b in profile.bands)
    if SAT in profile.modes:
        cats += (SAT,)
    return list(cats) + ["CHALLENGE", "5BDXCC"] + [f"HR_{m}" for m in HONOR_ROLL_MODES]


def advise(*, credits, profile, reference, marks, cards, held, levels):
    """The whole Submission page as one dict. Pure: no database."""
    current = {e.dxcc for e in reference.current}
    total = len(current)
    held = set(held or ())
    pend = pending_slots(marks, cards, credits, current)

    def credited(cat):
        return sum(1 for d in current if cat in credits.get(d, frozenset()))

    def pending(cat):
        return sum(1 for d, c in pend if c == cat)

    lists = {g: level_list(rows, total if g != "challenge" else 10 ** 6)
             for g, rows in levels.items()}

    def row(award_id, label, have, more, lv, base, group):
        after = have + more
        nxt = next_level(lv, have)
        hits = crossed(lv, have, after)
        earned = have >= base
        status = "cross" if hits else ("close" if nxt and nxt - after <= CLOSE else "far")
        return {"id": award_id, "label": label, "group": group, "credited": have,
                "pending": more, "if_submitted": after, "next": nxt,
                "to_go": (nxt - after) if nxt and not hits else 0, "crosses": hits,
                "status": status if nxt or hits else "done", "base": base,
                "earned": earned, "held": award_id in held,
                "unknown_above": group == "lowband" and nxt is None and have < total}

    rows = []
    modes = (MIXED, CW, PHONE, DIGITAL)
    for cat in modes:
        rows.append(row(cat, LABELS[cat], credited(cat), pending(cat), lists["standard"],
                        AWARD_MIN, "mode"))
    for cat in [b for b in BANDS if b in profile.bands] + ([SAT] if SAT in profile.modes else []):
        g = group_of(cat)
        rows.append(row(cat, LABELS[cat], credited(cat), pending(cat), lists[g],
                        AWARD_MIN, "band"))
    chal = sum(credited(b) for b in CHALLENGE_BANDS)
    chal_p = sum(pending(b) for b in CHALLENGE_BANDS)
    rows.append(row("CHALLENGE", "Challenge", chal, chal_p, lists["challenge"],
                    CHALLENGE_MIN, "challenge"))

    def band_box(b):
        have, more = credited(b), pending(b)
        return {"band": b, "label": LABELS[b], "credited": have, "if_submitted": have + more,
                "done": have >= FIVE_BAND_MIN, "crosses": have < FIVE_BAND_MIN <= have + more,
                "to_go": max(0, FIVE_BAND_MIN - have - more)}
    base = [band_box(b) for b in FIVE_BAND]
    endorse = [band_box(b) for b in FIVE_BAND_ENDORSE if b in profile.bands]
    qualified = all(x["done"] for x in base)
    five = {"id": "5BDXCC", "qualified": qualified, "held": "5BDXCC" in held,
            "crosses": not qualified and all(x["done"] or x["crosses"] for x in base),
            "bands": base, "endorsements": endorse}

    hr_need, top = total - HR_BELOW_TOP, total
    honor = []
    for m in HONOR_ROLL_MODES:
        have, more = credited(m), pending(m)
        honor.append({"id": f"HR_{m}", "label": LABELS[m], "credited": have,
                      "if_submitted": have + more, "honor_roll": hr_need, "number_one": top,
                      "hr_to_go": max(0, hr_need - have - more),
                      "one_to_go": max(0, top - have - more),
                      "earned": have >= hr_need, "held": f"HR_{m}" in held,
                      "crosses_hr": have < hr_need <= have + more,
                      "crosses_one": have < top <= have + more})

    crossing = [f"{r['label']} → {r['crosses'][-1]:,}" for r in rows if r["crosses"]]
    if five["crosses"]:
        crossing.append("5-Band DXCC")
    if qualified or five["crosses"]:     # endorsements only mean something with the award
        crossing += [f"5BDXCC {x['label']} endorsement" for x in endorse if x["crosses"]]
    crossing += [f"{h['label']} Honor Roll" for h in honor if h["crosses_hr"]]
    crossing += [f"{h['label']} #1 Honor Roll" for h in honor if h["crosses_one"]]
    close = sorted((r for r in rows if r["status"] == "close"), key=lambda r: r["to_go"])
    return {"rows": rows, "five_band": five, "honor_roll": honor,
            "pending_total": len(pend), "crossing": crossing,
            "closest": [{"label": r["label"], "to_go": r["to_go"], "next": r["next"]}
                        for r in close[:3]],
            "current_entities": total, "close": CLOSE}
