"""ADIF reading and the Log check (D62). Synthetic logs only; the formats
copy what Dan's real N3FJP ACLog and QRZ.com exports look like."""

import pytest
from fastapi.testclient import TestClient

from app import adif, db, logcheck
from app.adif import ADIFError, merge, mode_category, read_adif
from app.categories import CW, DIGITAL, MIXED, PHONE, SAT, Profile
from app.main import create_app
from app.marks import Mark
from app.paper import PaperQSL
from conftest import render_paste


def f(name, value):
    return f"<{name}:{len(value)}>{value}"


def rec(call, date, band, mode, dxcc, *, sub="", time="1200", station="N0CALL", lotw="",
        extra=""):
    parts = [f("CALL", call), f("QSO_DATE", date), f("TIME_ON", time), f("BAND", band),
             f("MODE", mode)]
    if sub:
        parts.append(f("SUBMODE", sub))
    if dxcc is not None:
        parts.append(f("DXCC", str(dxcc)))
    if station:
        parts.append(f("STATION_CALLSIGN", station))
    if lotw:
        parts.append(f("LOTW_QSL_RCVD", lotw))
    return " ".join(parts) + extra + " <EOR>"


def log(*records, header=True, eol="\n"):
    head = f"Synthetic log{eol}{f('PROGRAMID', 'TEST')}{eol}<EOH>{eol}" if header else ""
    return (head + eol.join(records) + eol).encode("utf-8")


# ---------- reading ----------

def test_reads_aclog_style_crlf_with_submode():
    r = read_adif(log(rec("A51AA", "20240102", "20M", "MFSK", 306, sub="FT4"),
                      rec("K1AA", "20240103", "40M", "SSB", 291, sub="USB"), eol="\r\n"))
    a, b = r.contacts
    assert (a.call, a.qso_date, a.band, a.category, a.mode, a.dxcc) == \
        ("A51AA", "2024-01-02", "20M", DIGITAL, "MFSK/FT4", 306)
    assert b.category == PHONE and r.records == 2 and not r.partial


def test_reads_qrz_style_character_lengths_with_non_ascii():
    # QRZ counts characters, not bytes: "Zoë Müller" is 10 characters, 12 bytes.
    name = "Zoë Müller"
    r = read_adif(log(rec("DL1AA", "20250505", "20m", "FT8", 230, extra=" " + f("NAME", name)),
                      rec("JA1AA", "20250506", "15m", "FT4", 339)))
    assert [c.band for c in r.contacts] == ["20M", "15M"]
    assert [c.category for c in r.contacts] == [DIGITAL, DIGITAL]


def test_reads_byte_length_files_too():
    # A program that counts bytes: the NAME length is the UTF-8 byte count.
    name = "Zoë Müller"
    bad = f"<NAME:{len(name.encode())}>{name}"
    data = log(rec("DL1AA", "20250505", "20M", "FT8", 230, extra=" " + bad),
               rec("JA1AA", "20250506", "15M", "FT8", 339))
    assert [c.call for c in read_adif(data).contacts] == ["DL1AA", "JA1AA"]


def test_no_header_bom_and_lower_case_tags():
    data = b"\xef\xbb\xbf" + "<call:5>A51AA <qso_date:8>20240102 <band:3>20m <mode:3>FT8 " \
                             "<dxcc:3>306 <eor>".encode()
    (c,) = read_adif(data).contacts
    assert c.call == "A51AA" and c.dxcc == 306 and c.station == ""


def test_refuses_files_that_cant_be_read_safely():
    with pytest.raises(ADIFError, match="no <EOH>"):
        read_adif(b"just some text\n<CALL:4>K1AA <EOR>")
    with pytest.raises(ADIFError, match="No contacts"):
        read_adif(log())
    with pytest.raises(ADIFError, match="lengths"):
        read_adif(log("<CALL:2>K1AA <QSO_DATE:8>20240101 <EOR>"))   # wrong length either way
    with pytest.raises(ADIFError, match="larger than"):
        read_adif(b"x" * (adif.MAX_FILE + 1))
    with pytest.raises(ADIFError, match="claims"):
        read_adif(log(f"<COMMENT:{adif.MAX_FIELD + 1}>x <EOR>"))


def test_partial_record_after_last_eor_is_noted():
    r = read_adif(log(rec("K1AA", "20240101", "20M", "CW", 291)) + b"<CALL:4>K2AA")
    assert r.records == 1 and r.partial


@pytest.mark.parametrize("mode,sub,want", [
    ("CW", "", CW), ("SSB", "", PHONE), ("SSB", "LSB", PHONE), ("USB", "", PHONE),
    ("LSB", "", PHONE), ("FM", "", PHONE), ("AM", "", PHONE),
    ("FT8", "", DIGITAL), ("FT4", "", DIGITAL), ("MFSK", "FT4", DIGITAL), ("RTTY", "", DIGITAL),
    ("JT65", "", DIGITAL), ("JT9", "", DIGITAL), ("PSK31", "", DIGITAL), ("PSK", "PSK63", DIGITAL),
    ("DIG", "", DIGITAL), ("VARA HF", "", DIGITAL), ("DYNAMIC", "VARA HF", DIGITAL),
    ("DSTAR", "", PHONE), ("DIGITALVOICE", "FREEDV", PHONE), ("C4FM", "", PHONE),
    ("SSTV", "", PHONE), ("FAX", "", adif.UNKNOWN), ("ATV", "", adif.UNKNOWN),
    ("WHATEVER", "", adif.UNKNOWN), ("", "", adif.UNKNOWN),
])
def test_mode_categories(mode, sub, want):
    assert mode_category(mode, sub) == want


def test_satellite_contacts_count_toward_satellite_only():
    (c,) = read_adif(log(rec("XE1AA", "20240101", "2M", "FM", 50,
                             extra=" " + f("PROP_MODE", "SAT")))).contacts
    assert c.category == SAT


def test_merge_drops_duplicates_and_keeps_lotw_from_any_file():
    a = read_adif(log(rec("A51AA", "20240102", "20M", "FT8", 306, lotw="Y"),
                      rec("JT1AA", "20240103", "20M", "FT8", 363, time="0101")))
    b = read_adif(log(rec("A51AA", "20240102", "20m", "FT8", 306, lotw="N"),
                      rec("JT1AA", "20240103", "20M", "FT8", 363, time="0101", lotw="Y"),
                      rec("JT1AA", "20240103", "20M", "FT8", 363, time="0102")))
    merged = {(c.call, c.time_on): c for c in merge([a, b])}
    assert len(merged) == 3
    assert merged[("A51AA", "1200")].lotw and merged[("JT1AA", "0101")].lotw


# ---------- analysis ----------

BHUTAN, MONGOLIA, IRAN, KUWAIT, USA, DELETED = 306, 363, 330, 348, 291, 196
PROFILE = Profile()


def run(contacts, credits, *, marks=(), cards=(), worked=(), reference=None, profile=PROFILE):
    return logcheck.analyse(contacts, account="N0CALL", credits=credits, profile=profile,
                            reference=reference, marks=list(marks), cards=list(cards),
                            worked=list(worked))


def contacts(*records):
    return read_adif(log(*records)).contacts


def test_new_entity_and_band_slot_candidates(reference):
    credits = {KUWAIT: frozenset({MIXED, DIGITAL, "20M"}), USA: frozenset({MIXED, CW, "20M"})}
    rep = run(contacts(rec("A51AA", "20190302", "20M", "FT8", BHUTAN),
                       rec("9K2AA", "20210619", "17M", "FT8", KUWAIT),
                       rec("9K2AB", "20210620", "20M", "FT8", KUWAIT),      # nothing new
                       rec("K1AA", "20240101", "60M", "FT8", USA)),         # not a DXCC band
              credits, reference=reference)
    first, second = rep["candidates"]
    assert first["name"] == "BHUTAN" and first["new"] and first["fills"] == [MIXED, DIGITAL, "20M"]
    assert second["name"] == "KUWAIT" and not second["new"] and second["fills"] == ["17M"]
    assert rep["credited"] == 1 and rep["outside"] == 1 and rep["new_entities"] == 1


def test_only_the_accounts_callsign_counts(reference):
    rep = run(contacts(rec("A51AA", "20190302", "20M", "FT8", BHUTAN, station="N0OLD"),
                       rec("JT1AA", "20240101", "20M", "FT8", MONGOLIA, station=""),
                       rec("JT1AB", "20240102", "20M", "FT8", MONGOLIA)), {}, reference=reference)
    assert rep["skipped_calls"] == {"N0OLD": 1}
    assert [r["call"] for r in rep["candidates"]] == ["JT1AA", "JT1AB"]


def test_unplaced_contacts_are_listed_not_guessed(reference):
    rep = run(contacts(rec("K1AA", "20240101", "20M", "FT8", None),
                       rec("ZC6AA", "20240101", "20M", "FT8", DELETED),
                       rec("XX1AA", "20240101", "20M", "FT8", 9999),
                       rec("A51AA", "20240101", "20M", "FAX", BHUTAN),
                       rec("A51AB", "20240101", "20M", "OOK", BHUTAN)), {}, reference=reference)
    reasons = " | ".join(u["reason"] for u in rep["unplaced"])
    for want in ("no DXCC number", "deleted entity", "isn't a known entity", "mode FAX",
                 "mode OOK"):
        assert want in reasons
    assert rep["candidates"] == []


def test_coverage_by_marks_cards_and_worked(reference):
    credits = {KUWAIT: frozenset({MIXED, DIGITAL})}
    marks = [Mark(KUWAIT, "17M", "awaiting"), Mark(KUWAIT, "15M", "wont_submit")]
    cards = [PaperQSL(KUWAIT, "12M", PHONE)]
    worked = [logcheck.Worked(KUWAIT, "10M", DIGITAL, "9K2ZZ", "2020-01-01", "0000")]
    rep = run(contacts(rec("9K2AA", "20210619", "17M", "FT8", KUWAIT),
                       rec("9K2AB", "20210620", "15M", "FT8", KUWAIT),
                       rec("9K2AC", "20210621", "12M", "FT8", KUWAIT),
                       rec("9K2ZZ", "20200101", "10M", "FT8", KUWAIT, time="0000")),
              credits, marks=marks, cards=cards, worked=worked, reference=reference)
    by = {r["band"]: r for r in rep["candidates"]}
    assert by["17M"]["covered"] == {"17M": ["awaiting"]} and by["17M"]["open"] == []
    assert by["15M"]["open"] == ["15M"]                 # won't submit doesn't cover a slot
    assert by["12M"]["covered"] == {"12M": ["card"]}
    assert by["10M"]["added"] and by["10M"]["covered"] == {"10M": ["worked"]}


def test_mark_it_when_log_shows_lotw_confirmed(reference):
    credits = {KUWAIT: frozenset({MIXED, DIGITAL})}
    rep = run(contacts(rec("9K2AA", "20261101", "17M", "FT8", KUWAIT, lotw="Y"),
                       rec("9K2AB", "20261102", "15M", "FT8", KUWAIT, lotw="Y")),
              credits, marks=[Mark(KUWAIT, "15M", "awaiting")], reference=reference)
    assert [r["band"] for r in rep["mark_it"]] == ["17M"]     # 15 m is already marked
    assert [r["band"] for r in rep["candidates"]] == ["15M"]


def test_satellite_follows_the_profile(reference):
    sat = contacts(rec("XE1AA", "20240101", "2M", "FM", BHUTAN, extra=" " + f("PROP_MODE", "SAT")))
    assert run(sat, {}, reference=reference)["outside"] == 1
    with_sat = Profile(modes=(CW, PHONE, DIGITAL, SAT))
    (row,) = run(sat, {}, reference=reference, profile=with_sat)["candidates"]
    assert row["fills"] == [SAT] and row["band"] is None and not row["new"]


def test_worked_validation_and_clearing(reference):
    ok = logcheck.Worked(BHUTAN, "20M", DIGITAL, "A51AA", "2019-03-02", "1200")
    assert logcheck.check_worked(ok, reference) is None
    for bad, msg in [(ok.__class__(DELETED, "20M", DIGITAL, "X", "2019-03-02"), "current"),
                     (ok.__class__(BHUTAN, "60M", DIGITAL, "X", "2019-03-02"), "band"),
                     (ok.__class__(BHUTAN, None, SAT, "X", "2019-03-02"), None),
                     (ok.__class__(BHUTAN, "20M", SAT, "X", "2019-03-02"), "no band"),
                     (ok.__class__(BHUTAN, "20M", DIGITAL, "", "2019-03-02"), "callsign"),
                     (ok.__class__(BHUTAN, "20M", DIGITAL, "A51AA", "20190302"), "date")]:
        problem = logcheck.check_worked(bad, reference)
        assert (problem is None) if msg is None else (msg in problem)
    assert not logcheck.is_cleared(ok, {BHUTAN: frozenset({MIXED, "20M"})})
    assert logcheck.is_cleared(ok, {BHUTAN: frozenset({MIXED, "20M", DIGITAL})})


# ---------- API ----------

@pytest.fixture
def client(tmp_path, reference):
    app = create_app(db_path=tmp_path / "d.db", reference=reference,
                     clublog_fetch=lambda: b"{}", dxmon_fetch=lambda url: b"{}")
    with TestClient(app) as c:
        yield c, tmp_path / "d.db"


def _import(c, reference, credits, save_anyway=False):
    p = c.post("/api/import/preview", data={"text": render_paste(reference, credits)}).json()
    assert c.post(f"/api/import/{p['id']}/save", json={"save_anyway": save_anyway}).status_code == 200


def _upload(c, *datas):
    return c.post("/api/logcheck", files=[("files", (f"log{i}.adi", d, "text/plain"))
                                          for i, d in enumerate(datas)])


def test_api_needs_an_import_first(client):
    c, _ = client
    assert _upload(c, log(rec("A51AA", "20190302", "20M", "FT8", BHUTAN))).status_code == 409
    assert c.get("/api/logcheck").json() == {"last_import": None, "worked": 0}


def test_api_report_stores_only_the_import_date(client, reference, credits):
    c, path = client
    credits = dict(credits)
    credits.pop(BHUTAN, None)
    _import(c, reference, credits)
    one = log(rec("A51AA", "20190302", "20M", "FT8", BHUTAN), rec("ZZ", "2019", "20M", "FT8", 1))
    r = _upload(c, one, one)
    assert r.status_code == 200, r.text
    rep = r.json()
    assert rep["account"] == "N0CALL" and rep["duplicates"] == 2 and rep["records"] == 4
    assert rep["candidates"][0]["name"] == "BHUTAN" and rep["candidates"][0]["new"]
    assert c.get("/api/logcheck").json()["last_import"] == rep["last_import"]
    conn = db.connect(path)
    assert conn.execute("SELECT COUNT(*) FROM worked_qsos").fetchone()[0] == 0
    assert "A51AA" not in str(conn.execute("SELECT * FROM settings").fetchall())
    conn.close()


def test_api_bad_file_is_refused_with_its_name(client, reference, credits):
    c, _ = client
    _import(c, reference, credits)
    r = c.post("/api/logcheck", files=[("files", ("broken.adi", b"not adif", "text/plain"))])
    assert r.status_code == 422 and "broken.adi" in r.json()["detail"]
    assert c.get("/api/logcheck").json()["last_import"] is None


def test_api_add_list_remove_and_clear_on_import(client, reference, credits):
    c, path = client
    credits = dict(credits)
    credits.pop(BHUTAN, None)
    _import(c, reference, credits)
    item = {"dxcc": BHUTAN, "band": "20M", "mode": DIGITAL, "call": "a51aa",
            "qso_date": "2019-03-02", "time_on": "1200"}
    assert c.post("/api/worked", json={"contacts": [item, item]}).json() == {"added": 1}
    assert c.post("/api/worked", json={"contacts": [item]}).json() == {"added": 0}
    (w,) = c.get("/api/worked").json()["worked"]
    assert w["call"] == "A51AA" and w["fills"] == [MIXED, DIGITAL, "20M"] and w["name"] == "BHUTAN"
    # One bad contact adds nothing; a contact that adds no needed credit is refused.
    bad = dict(item, call="A51AB", band="60M")
    r = c.post("/api/worked", json={"contacts": [dict(item, call="A51AC"), bad]})
    assert r.status_code == 422 and len(c.get("/api/worked").json()["worked"]) == 1
    have = next(d for d, cats in credits.items() if {MIXED, DIGITAL, "20M"} <= cats)
    nothing = {"dxcc": have, "band": "20M", "mode": DIGITAL, "call": "K1AA",
               "qso_date": "2020-01-01"}
    r = c.post("/api/worked", json={"contacts": [nothing]})
    assert r.status_code == 422 and "no needed credit" in r.json()["detail"]
    # The report shows it as added; an import crediting everything clears it.
    rep = _upload(c, log(rec("A51AA", "20190302", "20M", "FT8", BHUTAN))).json()
    assert rep["candidates"][0]["added"]
    more = dict(credits)
    more[BHUTAN] = frozenset({MIXED, DIGITAL, "20M"})
    _import(c, reference, more)
    assert c.get("/api/worked").json()["worked"] == []
    # Remove by hand.
    item2 = dict(item, dxcc=MONGOLIA, call="JT1AA")
    credits2 = dict(more)
    credits2.pop(MONGOLIA, None)
    _import(c, reference, credits2, save_anyway=True)
    c.post("/api/worked", json={"contacts": [item2]})
    (w2,) = c.get("/api/worked").json()["worked"]
    assert c.delete(f"/api/worked/{w2['id']}").status_code == 200
    assert c.delete(f"/api/worked/{w2['id']}").status_code == 404


def test_api_limits(client, reference, credits):
    c, _ = client
    _import(c, reference, credits)
    data = log(rec("A51AA", "20190302", "20M", "FT8", BHUTAN))
    assert c.post("/api/logcheck", files=[("files", (f"{i}.adi", data, "text/plain"))
                                          for i in range(6)]).status_code == 422


def test_log_page_route_is_parameter_free(client):
    c, _ = client
    r = c.get("/log")
    assert r.status_code == 200 and b"log.js" in r.content
    assert c.get("/log", params={"page": "../app/main.py"}).content == r.content


# ---------- review fixes ----------

def test_no_callsign_in_the_import_is_refused(client, reference, credits):
    c, _ = client
    text = "\n".join(x for x in render_paste(reference, credits).splitlines() if "N0CALL" not in x)
    p = c.post("/api/import/preview", data={"text": text}).json()
    assert c.post(f"/api/import/{p['id']}/save", json={"save_anyway": False}).status_code == 200
    r = _upload(c, log(rec("A51AA", "20190302", "20M", "FT8", BHUTAN)))
    assert r.status_code == 409 and "callsign" in r.json()["detail"]


def test_dates_bands_and_modes_are_checked_strictly(reference):
    (c,) = contacts(rec("A51AA", "20261399", "20M", "FT8", BHUTAN))
    assert c.qso_date == ""
    rep = run(contacts(rec("A51AA", "20190302", "", "FT8", BHUTAN),
                       rec("A51AB", "20190302", "20M", "FAX", BHUTAN)), {}, reference=reference)
    assert sorted(u["reason"] for u in rep["unplaced"]) == ["mode FAX isn't recognised",
                                                            "no band in the log"]
    for bad in ("2026-99-99", "abcd-ef-gh"):
        w = logcheck.Worked(BHUTAN, "20M", DIGITAL, "A51AA", bad)
        assert "date" in logcheck.check_worked(w, reference)
    assert "callsign" in logcheck.check_worked(
        logcheck.Worked(BHUTAN, "20M", DIGITAL, "A51ÄA", "2019-03-02"), reference)


def test_same_minute_different_mode_is_two_contacts():
    one = read_adif(log(rec("A51AA", "20190302", "20M", "FT8", BHUTAN),
                        rec("A51AA", "20190302", "20M", "CW", BHUTAN)))
    assert len(merge([one])) == 2
    a = logcheck.Worked(BHUTAN, "20M", DIGITAL, "A51AA", "2019-03-02", "1200")
    b = logcheck.Worked(BHUTAN, "20M", CW, "A51AA", "2019-03-02", "1200")
    assert a.key != b.key
