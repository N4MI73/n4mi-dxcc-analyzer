"""
Retake the user guide's screenshots (images/*.png) from the real app running
on made-up data (callsign N0CALL). Development use only; never run it against
real data.

  python tools/make_guide_screenshots.py            # writes images/*.png

It starts the app on a temporary database, imports two synthetic matrices,
adds a few marks, paper cards and WORKED contacts, fakes Club Log and DX
Monitor, uploads a synthetic ADIF log, and photographs each page with the
pre-installed Chromium (Python Playwright). Sizes follow the guide's layout.
"""

import hashlib
import json
import sys
import tempfile
import threading
import time
from datetime import date
from pathlib import Path

import httpx
import uvicorn

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from app.categories import MATRIX_CATEGORIES, MIXED  # noqa: E402
from app.main import create_app  # noqa: E402
from app.reference import load_reference  # noqa: E402
from conftest import render_paste  # noqa: E402

PORT = 8097
BASE = f"http://127.0.0.1:{PORT}"
TODAY = date(2026, 11, 28)
OUT = ROOT / "images"
REF = load_reference()


def h(*parts):
    return int(hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest(), 16)


CURRENT = [e for e in REF.entities if not e.deleted]
RANK = {e.dxcc: i + 1 for i, e in enumerate(sorted(CURRENT, key=lambda e: h("mw", e.dxcc)))}
NEVER = {d for d, r in RANK.items() if r <= 48 or h("easy", d) % 29 == 0}


def credits(extra=0):
    """Every current entity except NEVER: Mixed plus most bands and modes.
    extra > 0 adds a few credits, so the second import has something new."""
    out = {}
    for e in CURRENT:
        if e.dxcc in NEVER:
            continue
        cats = {MIXED}
        for i, c in enumerate(MATRIX_CATEGORIES):
            if c == MIXED:
                continue
            if c in ("SAT", "2M"):
                keep = h("c", e.dxcc, c) % 40 == 0
            else:   # the more wanted the entity, the more gaps it has
                keep = h("c", e.dxcc, c) % max(2, 7 - RANK[e.dxcc] // 60) != 0
            if keep or (extra and h("x", extra, e.dxcc, c) % 53 == 0):
                cats.add(c)
        out[e.dxcc] = frozenset(cats)
    return out


def by_name(name):
    return next(e for e in CURRENT if e.lotw_name == name)


def adxo_name(e):
    return e.adif_name.title()


def fake_dxmon():
    never = sorted(NEVER, key=lambda d: RANK[d])
    a, b, c = (REF.by_dxcc[d] for d in never[5:8])
    credited = by_name("FIJI ISLANDS")
    entries = [
        {"id": "x1", "dxcc": adxo_name(a), "callsign": "XX1DX", "begin": "2026-11-20",
         "end": "2026-12-04", "active": True, "qsl": "LoTW", "source": "demo", "info": ""},
        {"id": "x2", "dxcc": adxo_name(b), "callsign": "XX2DX", "begin": "2026-12-10",
         "end": "2026-12-20", "active": False, "qsl": "LoTW", "source": "demo", "info": ""},
        {"id": "x3", "dxcc": adxo_name(c), "callsign": "XX3DX", "begin": "2027-02-01",
         "end": "2027-02-14", "active": False, "qsl": "OQRS", "source": "demo", "info": ""},
        {"id": "x4", "dxcc": adxo_name(credited), "callsign": "3D2XX", "begin": "2026-11-25",
         "end": "2026-12-08", "active": True, "qsl": "LoTW", "source": "demo", "info": ""},
    ]
    adxo = {"updated": "2026-11-28T08:00:00-05:00", "entry_count": len(entries),
            "entries": entries}
    watched = {"count": 1, "entries": [{"id": "w1", "callsign": "XX1DX", "dxcc": adxo_name(a),
                                         "source_adxo_id": "x1", "note": ""}]}
    needed = {"count": 2, "entries": [
        {"id": "n1", "entity": adxo_name(a), "dxcc": a.dxcc, "band": "", "mode": "",
         "note": "", "added": "x"},
        {"id": "n2", "entity": "China", "dxcc": by_name("CHINA").dxcc, "band": "40m",
         "mode": "cw", "note": "", "added": "x"}]}

    def fetch(url, timeout=5):
        for path, body in (("/api/adxo", adxo), ("/api/watched", watched),
                           ("/api/needed", needed)):
            if url.endswith(path):
                return json.dumps(body).encode()
        raise ValueError(url)
    return fetch


def clublog():
    return json.dumps({str(r): d for d, r in RANK.items()}).encode()


def f(name, value):
    return f"<{name}:{len(value)}>{value}"


def adif_log(cred):
    """A small synthetic log: some contacts that would fill needed slots."""
    recs, n = [], 0
    for e in sorted(CURRENT, key=lambda e: h("log", e.dxcc))[:90]:
        have = cred.get(e.dxcc, frozenset())
        for band in ("40M", "20M", "17M", "15M"):
            if band in have and e.dxcc not in NEVER and h("b", e.dxcc, band) % 3:
                continue
            n += 1
            mode = ("FT8", "CW", "SSB")[h("m", e.dxcc, band) % 3]
            call = f"{e.prefix.split(',')[0].strip()[:3] or 'X'}{n % 10}XX".replace(" ", "")
            day = f"2025{(n % 12) + 1:02d}{(n % 27) + 1:02d}"
            lotw = "Y" if h("l", e.dxcc, band) % 9 == 0 else ""
            parts = [f("CALL", call), f("QSO_DATE", day), f("TIME_ON", f"{n % 24:02d}{n % 60:02d}"),
                     f("BAND", band), f("MODE", mode), f("DXCC", str(e.dxcc)),
                     f("STATION_CALLSIGN", "N0CALL")]
            if lotw:
                parts.append(f("LOTW_QSL_RCVD", "Y"))
            recs.append(" ".join(parts) + " <EOR>")
            break
    return ("Synthetic log\n<PROGRAMID:4>DEMO\n<EOH>\n" + "\n".join(recs) + "\n").encode()


def dxcc_qsls_file(cred):
    """A synthetic LoTW DXCC QSLs download matching the credits exactly."""
    from app.dxccqsls import CODES
    code = {cat: c for c, cat in CODES.items()}
    recs = []
    for d, cats in sorted(cred.items()):
        e = REF.by_dxcc[d]
        call = f"{e.prefix.split(',')[0].strip()[:3] or 'X'}1QS".replace(" ", "")
        for cat in sorted(cats):
            if cat not in code:
                continue
            n = h("q", d, cat)
            band = cat if cat.endswith("M") else ("20M", "17M", "15M", "40M")[n % 4]
            group = {"CW": "CW", "PHONE": "PHONE"}.get(cat, ("DATA", "CW", "PHONE")[n % 3])
            qso = f"{2012 + n % 13}{n % 12 + 1:02d}{n % 27 + 1:02d}"
            granted = f"{int(qso[:4]) + 1}-{(n // 7) % 12 + 1:02d}-{(n // 3) % 27 + 1:02d} 12:00:00"
            recs.append(" ".join([f("CALL", call), f("QSO_DATE", qso), f("APP_LOTW_MODEGROUP", group),
                                  f("BAND", band), f("DXCC", str(d)),
                                  f("APP_LOTW_CREDIT_GRANTED", code[cat]),
                                  f("APP_LOTW_DXCC_PROCESSED_DTG", granted)]) + " <EOR>")
    return ("Generated by LoTW (synthetic)\n<PROGRAMID:17>LoTW qslcards.php\n<EOH>\n"
            + "\n".join(recs) + "\n").encode()


def serve(app):
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(50):
        try:
            httpx.get(BASE + "/healthz")
            return server
        except httpx.HTTPError:
            time.sleep(0.1)
    raise SystemExit("server did not start")


def seed(c):
    def imp(cred, save=True):
        p = c.post("/api/import/preview", data={"text": render_paste(REF, cred)}).json()
        if save:
            r = c.post(f"/api/import/{p['id']}/save", json={"save_anyway": True})
            r.raise_for_status()
        return p
    first, second = credits(), credits(extra=1)
    imp(first)
    imp(second)
    c.post("/api/clublog/refresh").raise_for_status()
    c.put("/api/settings/dxmon", json={"url": "http://dxmon.lan:8083"}).raise_for_status()
    c.post("/api/dxmon/refresh")
    gaps = [(d, cat) for d, cats in sorted(second.items()) for cat in ("CW", "17M", "12M")
            if cat not in cats]
    for d, cat in gaps[:4]:
        c.post("/api/marks", json={"dxcc": d, "category": cat, "state": "awaiting",
                                   "note": "LoTW 2026-11"})
    d, cat = gaps[5]
    c.post("/api/marks", json={"dxcc": d, "category": cat, "state": "wont_submit",
                               "note": "Remote station, won't submit"})
    never = sorted(NEVER, key=lambda d: RANK[d])
    c.post("/api/paper", json={"dxcc": never[10], "band": "20M", "mode": "PHONE",
                               "call": "XX5XX", "qso_date": "2025-06-14", "state": "in_hand"})
    c.post("/api/paper", json={"dxcc": never[12], "band": "15M", "mode": "CW",
                               "call": "XX6XX", "qso_date": "2024-03-02", "state": "submitted"})
    rep = c.post("/api/logcheck", files=[("files", ("n0call.adi", adif_log(second),
                                                    "text/plain"))]).json()
    open_ = [r for r in rep["candidates"] if r["open"]]
    pick = open_[:2] + [next(r for r in open_[2:] if second.get(r["dxcc"]))]
    c.post("/api/worked", json={"contacts": [
        {k: r[k] for k in ("dxcc", "band", "mode", "call", "qso_date", "time_on")} for r in pick]})
    c.post("/api/dxccqsls", files=[("file", ("DXCC_QSLs.adi", dxcc_qsls_file(second),
                                             "text/plain"))]).raise_for_status()
    # Most awards marked held; 160 m, 6 m and the Challenge left unticked to
    # show the "earned, not claimed" state.
    c.put("/api/settings/held", json={"held": ["MIXED", "CW", "PHONE", "DIGITAL", "80M", "40M",
                                               "30M", "20M", "17M", "15M", "12M", "10M",
                                               "5BDXCC"]}).raise_for_status()
    # The entity report shows a credited entity with a WORKED contact, so its
    # grant dates (from the DXCC QSLs file) and the worked panel both appear.
    shown = pick[2]["dxcc"]
    return second, shown


def shots(cred, entity):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        b = pw.chromium.launch()

        def page(w, hgt):
            return b.new_page(viewport={"width": w, "height": hgt})

        def snap(path, name, hgt, before=None, wait=900):
            p = page(1280, hgt)
            p.goto(BASE + path)
            p.wait_for_timeout(wait)
            if before:
                before(p)
            p.screenshot(path=str(OUT / name))
            p.close()

        snap("/", "missing_entities.png", 1250)
        snap("/slots", "missing_band_slots.png", 1000)
        snap("/matrix", "full_matrix.png", 900)
        snap("/advisor", "suggestions.png", 2100, wait=1500)
        snap("/paper", "paper_qsls.png", 884)
        snap("/submission", "submission.png", 1500, wait=1200)
        snap("/settings", "settings.png", 1768, wait=1500)

        def imp(p):
            later = {d: cats | credits(extra=2).get(d, frozenset()) for d, cats in cred.items()}
            p.fill("#paste-box", render_paste(REF, later))   # only gains: ready to save
            p.click("#check")
            p.wait_for_timeout(900)
        snap("/import", "import_preview.png", 906, before=imp)
        p = page(1280, 1600)
        p.goto(BASE + "/import")
        p.wait_for_timeout(900)
        p.locator("section[aria-labelledby=qsl-h]").screenshot(path=str(OUT / "dxcc_qsls.png"))
        p.close()

        def search(p):
            p.click(".ebox input")
            p.keyboard.type("vp8")
            p.wait_for_timeout(700)
        snap("/", "entity_search.png", 560, before=search)
        snap(f"/entity#{entity}", "entity_report.png", 1394, wait=1500)

        def log(p):
            p.set_input_files("#files", files=[{"name": "n0call.adi", "mimeType": "text/plain",
                                                "buffer": adif_log(cred)}])
            p.click("#run")
            p.wait_for_selector(".stats")
            p.wait_for_timeout(400)
        snap("/log", "log_check.png", 1300, before=log)

        p = page(1280, 900)
        p.goto(BASE + "/")
        p.wait_for_timeout(1200)
        p.locator("button.ent[data-dxcc]").first.click()
        p.wait_for_timeout(400)
        p.locator("dialog form.menu").screenshot(path=str(OUT / "mark_menu.png"))
        b.close()


def main():
    with tempfile.TemporaryDirectory() as tmp:
        app = create_app(db_path=Path(tmp) / "demo.db", reference=REF, clublog_fetch=clublog,
                         dxmon_fetch=fake_dxmon(), today=lambda: TODAY)
        server = serve(app)
        with httpx.Client(base_url=BASE, timeout=30) as c:
            cred, entity = seed(c)
        shots(cred, entity)
        server.should_exit = True
    print("written:", ", ".join(sorted(p.name for p in OUT.glob("*.png"))))


if __name__ == "__main__":
    main()
