"""Submission advisor (D24, D64). Synthetic data only; the counts copy Dan's
LoTW Account Status of 2026-11-27 so the expected answers are known."""

import pytest

from app import submission as sub
from app.categories import CW, DIGITAL, MIXED, PHONE, SAT, Profile
from app.marks import Mark
from app.paper import PaperQSL

LEVELS = sub.load_levels()
STANDARD = sub.level_list(LEVELS["standard"], 340)
LOWBAND = sub.level_list(LEVELS["lowband"], 340)

# Dan's DXCC Credits Awarded on 2026-11-27 (profile categories).
DAN = {MIXED: 277, CW: 158, PHONE: 155, DIGITAL: 273, "160M": 41, "80M": 142, "40M": 203,
       "30M": 202, "20M": 236, "17M": 221, "15M": 222, "12M": 179, "10M": 174, "6M": 47}


def build(reference, counts):
    """Credits giving exactly counts[cat] current entities per category."""
    cur = [e.dxcc for e in reference.current]
    out = {d: set() for d in cur}
    for cat, n in counts.items():
        for d in cur[:n]:
            out[d].add(cat)
    return {d: frozenset(c) for d, c in out.items() if c}


def advise(reference, credits, marks=(), cards=(), held=(), profile=Profile()):
    return sub.advise(credits=credits, profile=profile, reference=reference, marks=list(marks),
                      cards=list(cards), held=held, levels=LEVELS)


def by_id(result):
    return {r["id"]: r for r in result["rows"]}


# ---------- level rules ----------

def test_standard_levels():
    assert STANDARD[:8] == [100, 150, 200, 250, 275, 300, 305, 310]
    assert STANDARD[-1] == 340
    assert sub.next_level(STANDARD, 273) == 275
    assert sub.next_level(STANDARD, 277) == 300
    assert sub.next_level(STANDARD, 340) is None
    assert sub.crossed(STANDARD, 273, 278) == [275]


def test_lowband_levels():
    assert LOWBAND == [100, 125, 150, 175, 200, 210, 220, 230, 240, 250, 255, 260, 265,
                       270, 275, 280, 285, 290, 295, 300]
    assert sub.next_level(LOWBAND, 41) == 100
    assert sub.next_level(LOWBAND, 142) == 150
    assert sub.next_level(LOWBAND, 300) is None          # ARRL's rule above 300 is unclear


def test_challenge_levels():
    ch = sub.level_list(LEVELS["challenge"], 10 ** 6)
    assert ch[:3] == [1000, 1500, 2000]
    assert sub.next_level(ch, 1667) == 2000


def test_bad_levels_file_is_refused(tmp_path):
    p = tmp_path / "l.csv"
    p.write_text("group,from,to,step,note\nstandard,100,50,25,x\nlowband,100,100,0,x\n"
                 "challenge,1000,2000,500,x\n")
    with pytest.raises(ValueError):
        sub.load_levels(p)
    p.write_text("group,from,to,step,note\nstandard,100,250,50,x\n")
    with pytest.raises(ValueError, match="no rows"):
        sub.load_levels(p)


# ---------- Dan's numbers ----------

def test_dans_account_status_numbers(reference):
    credits = build(reference, DAN)
    r = advise(reference, credits)
    rows = by_id(r)
    assert rows[DIGITAL]["next"] == 275 and rows[DIGITAL]["to_go"] == 2
    assert rows[DIGITAL]["status"] == "close"
    assert rows["80M"]["next"] == 150 and rows["80M"]["status"] == "close"
    assert rows["160M"]["next"] == 100 and not rows["160M"]["earned"]
    assert rows[MIXED]["next"] == 300 and rows[MIXED]["earned"]
    assert rows["CHALLENGE"]["credited"] == sum(DAN[b] for b in sub.CHALLENGE_BANDS)
    assert rows["CHALLENGE"]["next"] == 2000
    assert r["crossing"] == [] and r["pending_total"] == 0
    assert r["five_band"]["qualified"]
    assert [x["band"] for x in r["five_band"]["endorsements"] if x["done"]] == ["30M", "17M", "12M"]
    hr = {h["id"]: h for h in r["honor_roll"]}
    assert hr["HR_MIXED"]["honor_roll"] == 331 and hr["HR_MIXED"]["hr_to_go"] == 54
    assert hr["HR_MIXED"]["one_to_go"] == 63


def _new_slot(credits, cat, n, reference=None):
    """n current entities lacking cat, in a stable order."""
    from app.reference import load_reference
    cur = sorted(e.dxcc for e in (reference or load_reference()).current)
    return [d for d in cur if cat not in credits.get(d, frozenset())][:n]


def test_pending_crosses_a_level_and_banner_lists_it(reference):
    credits = build(reference, DAN)
    marks = [Mark(d, DIGITAL, "awaiting") for d in _new_slot(credits, DIGITAL, 2)]
    r = advise(reference, credits, marks=marks)
    rows = by_id(r)
    assert rows[DIGITAL]["crosses"] == [275] and rows[DIGITAL]["status"] == "cross"
    assert r["crossing"] == ["Digital → 275"] and r["pending_total"] == 2


def test_pending_counted_once_and_rules(reference):
    credits = build(reference, DAN)
    d1, d2, d3 = _new_slot(credits, "17M", 3)
    marks = [Mark(d1, "17M", "awaiting"), Mark(d2, "17M", "wont_submit")]
    cards = [PaperQSL(d1, "17M", CW),                         # same slot as the mark
             PaperQSL(d3, "17M", CW, state="submitted")]      # submitted cards count
    r = advise(reference, credits, marks=marks, cards=cards)
    rows = by_id(r)
    assert rows["17M"]["pending"] == 2                         # d1 once, d3; not d2 (won't submit)
    # Cards also fill CW where it isn't credited.
    want_cw = sum(1 for d in (d1, d3) if CW not in credits.get(d, frozenset()))
    assert rows[CW]["pending"] == want_cw


def test_marks_on_credited_or_deleted_slots_are_ignored(reference):
    credits = build(reference, DAN)
    have = next(d for d, c in credits.items() if "20M" in c)
    deleted = next(e.dxcc for e in reference.entities if e.deleted)
    r = advise(reference, credits, marks=[Mark(have, "20M", "awaiting"),
                                          Mark(deleted, "20M", "awaiting")])
    assert by_id(r)["20M"]["pending"] == 0


def test_five_band_crossing_and_honor_roll_crossing(reference):
    counts = dict(DAN, **{"10M": 99})
    credits = build(reference, counts)
    d = _new_slot(credits, "10M", 1)[0]
    r = advise(reference, credits, marks=[Mark(d, "10M", "awaiting")])
    assert not r["five_band"]["qualified"] and r["five_band"]["crosses"]
    assert "5-Band DXCC" in r["crossing"]
    credits = build(reference, dict(DAN, **{MIXED: 330}))
    d = _new_slot(credits, MIXED, 1)[0]
    r = advise(reference, credits, marks=[Mark(d, MIXED, "awaiting")])
    assert "Mixed Honor Roll" in r["crossing"] and "Mixed #1 Honor Roll" not in r["crossing"]
    # Already on the Honor Roll: reaching all 340 is #1 Honor Roll, not Honor Roll.
    credits = build(reference, dict(DAN, **{MIXED: 335}))
    marks = [Mark(d, MIXED, "awaiting") for d in _new_slot(credits, MIXED, 5)]
    r = advise(reference, credits, marks=marks)
    assert "Mixed #1 Honor Roll" in r["crossing"] and "Mixed Honor Roll" not in r["crossing"]


def test_endorsement_listed_only_with_the_award(reference):
    credits = build(reference, dict(DAN, **{"10M": 50, "6M": 99}))     # not 5BDXCC qualified
    d = _new_slot(credits, "6M", 1)[0]
    r = advise(reference, credits, marks=[Mark(d, "6M", "awaiting")])
    assert "6 m → 100" in r["crossing"]
    assert not any("endorsement" in c for c in r["crossing"])
    credits = build(reference, dict(DAN, **{"6M": 99}))                # qualified
    r = advise(reference, credits, marks=[Mark(_new_slot(credits, "6M", 1)[0], "6M", "awaiting")])
    assert "5BDXCC 6 m endorsement" in r["crossing"]


def test_standard_scale_has_no_gaps():
    assert STANDARD == [100, 150, 200, 250, 275] + list(range(300, 341, 5))


def test_held_never_changes_counts(reference):
    credits = build(reference, DAN)
    a = advise(reference, credits)
    b = advise(reference, credits, held=["MIXED", "5BDXCC"])
    assert by_id(b)[MIXED]["held"] and b["five_band"]["held"]
    for x, y in zip(a["rows"], b["rows"]):
        assert {k: v for k, v in x.items() if k != "held"} == {k: v for k, v in y.items() if k != "held"}


def test_profile_controls_rows(reference):
    credits = build(reference, DAN)
    prof = Profile(bands=("20M", "2M"), modes=(CW, PHONE, DIGITAL, SAT))
    ids = [r["id"] for r in advise(reference, credits, profile=prof)["rows"]]
    assert ids == [MIXED, CW, PHONE, DIGITAL, "20M", "2M", SAT, "CHALLENGE"]
    assert "HR_DIGITAL" in sub.award_ids(prof) and "160M" not in sub.award_ids(prof)


# ---------- API ----------

@pytest.fixture
def client(tmp_path, reference):
    from fastapi.testclient import TestClient
    from app.main import create_app
    app = create_app(db_path=tmp_path / "d.db", reference=reference,
                     clublog_fetch=lambda: b"{}", dxmon_fetch=lambda url: b"{}")
    with TestClient(app) as c:
        yield c


def test_api_before_and_after_import(client, reference):
    from conftest import render_paste
    assert client.get("/api/submission").json() == {"no_data": True}
    credits = build(reference, DAN)
    p = client.post("/api/import/preview", data={"text": render_paste(reference, credits)}).json()
    assert client.post(f"/api/import/{p['id']}/save", json={"save_anyway": True}).status_code == 200
    d = _new_slot(credits, DIGITAL, 2)
    for x in d:
        client.post("/api/marks", json={"dxcc": x, "category": DIGITAL, "state": "awaiting"})
    r = client.get("/api/submission").json()
    assert r["crossing"] == ["Digital → 275"] and r["held"] == []


def test_api_held_setting(client):
    r = client.put("/api/settings/held", json={"held": ["5BDXCC", "MIXED", "MIXED", "HR_CW"]})
    assert r.json() == {"held": ["MIXED", "5BDXCC", "HR_CW"]}          # canonical order, no repeats
    assert client.put("/api/settings/held", json={"held": ["BOGUS"]}).status_code == 422
    assert client.put("/api/settings/held", json={"held": ["x"] * 500}).status_code == 422


def test_submission_page_route(client):
    r = client.get("/submission")
    assert r.status_code == 200 and b"submission.js" in r.content
    assert client.get("/submission", params={"page": "../app/main.py"}).content == r.content
