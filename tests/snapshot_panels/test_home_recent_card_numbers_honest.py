"""
tests/snapshot_panels/test_home_recent_card_numbers_honest.py
S144-U-464 (s144 uiux): the Home RECENT card (web/js/main.js
`_homeRenderRecent`) reads the stored game length, CS total and CS rate only
when each is an honest number, and the shipped ui_mock Home fixture carries
the builder's timestamp shape.

THE DEFECT. `_homeRenderRecent` read the three numbers raw:
  - `(m.cs_per_min || 0).toFixed(1)` ran whenever `m.cs > 0`, so a string
    rate "6.6" THREW out of `_homeRenderRecent` and the Home render after it
    (THIS WEEK, trends, TONIGHT'S PICK, snapshot) never ran; a missing or 0
    rate beside a real CS total painted a made-up "0.0/min";
  - `m.cs > 0` accepted "212" and true, so a string or boolean painted as
    "212 CS" / "true CS" on the card tooltip;
  - `m.duration_s` only had to be truthy: "900" painted "15m", a list [1500]
    "25m", an object "NaNm" and -60 "-1m".
  Also web/data/ui_mock/home.json carried `timestamp: "3:42 PM"`, not the
  builder's "YYYY-MM-DD HH:MM:SS", so the shipped mock card tooltip time read
  "PM" and the card stored "3:42 PM" as its History deep-link key.

THE RULING. dashboard/builders_home.py writes `duration_s` and `cs` as
integers (`int(... or 0)`) and `cs_per_min` as a float (`float(... or 0.0)`).
The length paints only for a finite number above 0; the CS parts only for a
positive integer CS total; the rate (compact chip and tooltip) only for a
finite number above 0 beside that total - a 0 rate is the builder's
"not recorded", never a measured 0.0/min. A junk number drops its own part
and nothing else.

WHAT IS MEASURED (headless Chromium, rendered DOM, never a grep): each card's
meta line and tooltip, that the Home render ran past the RECENT cards (the
TONIGHT'S PICK card painted) and zero page errors. Junk rows are synthetic;
no game data.
"""
import json
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
MOCK = ROOT / "web" / "data" / "ui_mock"
DOT = " " + chr(0xB7) + " "  # the meta separator, " U+00B7 "
TS = "2025-01-16 18:05:00"
WHEN = "6:05 PM"

# (duration_s, cs, cs_per_min) -> (meta tail after the mode, tooltip tail
# after the mode and time). Absent keys are written as missing.
_MISSING = object()
_CASES = [
    # honest baseline, the builder's own shape
    ((1925, 212, 6.6), ["32m", "6.6/min"], ["32m", "212 CS" + DOT + "6.6/min"]),
    # a string rate threw out of the Home render
    ((1925, 212, "6.6"), ["32m"], ["32m", "212 CS"]),
    # a missing / 0 rate beside a real total painted "0.0/min"
    ((1925, 212, None), ["32m"], ["32m", "212 CS"]),
    ((1925, 212, 0.0), ["32m"], ["32m", "212 CS"]),
    ((1925, 212, _MISSING), ["32m"], ["32m", "212 CS"]),
    ((1925, 212, -3.0), ["32m"], ["32m", "212 CS"]),
    ((1925, 212, [6.6]), ["32m"], ["32m", "212 CS"]),
    # a string / boolean / fractional / list CS total painted as given
    ((1925, "212", 6.6), ["32m"], ["32m"]),
    ((1925, True, 6.6), ["32m"], ["32m"]),
    ((1925, 212.5, 6.6), ["32m"], ["32m"]),
    ((1925, [212], 6.6), ["32m"], ["32m"]),
    ((1925, 0, 0.0), ["32m"], ["32m"]),
    # a junk length painted "15m" / "25m" / "NaNm" / "-1m"
    (("900", 212, 6.6), ["6.6/min"], ["212 CS" + DOT + "6.6/min"]),
    (([1500], 212, 6.6), ["6.6/min"], ["212 CS" + DOT + "6.6/min"]),
    (({"s": 1}, 212, 6.6), ["6.6/min"], ["212 CS" + DOT + "6.6/min"]),
    ((-60, 212, 6.6), ["6.6/min"], ["212 CS" + DOT + "6.6/min"]),
    ((True, 212, 6.6), ["6.6/min"], ["212 CS" + DOT + "6.6/min"]),
    ((None, None, None), [], []),
]


def _fulfil(text):
    def handler(route):
        route.fulfill(status=200, content_type="application/json", body=text)
    return handler


_READY = (
    "document.body.dataset.view === 'home' && document.querySelectorAll("
    "'#home-recent-list .home-recent-card').length === 3")

_READ = r"""() => ({
  cards: Array.from(document.querySelectorAll(
    '#home-recent-list .home-recent-card')).map((c) => ({
      meta: c.querySelector('.home-recent-meta').textContent,
      title: c.title,
      role: c.getAttribute('role'),
  })),
  pickHidden: document.getElementById('home-coach-pick').hidden,
  pickChamp: document.getElementById('home-coach-pick-champ').textContent,
})"""


def _load(mock_server, pw_browser, body):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/data/ui_mock/home.json", _fulfil(json.dumps(body)))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#home",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(_READY, timeout=12_000)
        got = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return got


def _home():
    return json.loads((MOCK / "home.json").read_text(encoding="utf-8"))


def _pick_champ(body):
    c = (body.get("tonight_pick") or {}).get("champion")
    return c.strip() if isinstance(c, str) else ""


def test_home_recent_card_numbers_read_only_when_honest(
        mock_server, pw_browser):
    for i in range(0, len(_CASES), 3):
        chunk = _CASES[i:i + 3]
        while len(chunk) < 3:
            chunk = chunk + [_CASES[0]]
        body = _home()
        rows = []
        for (dur, cs, rate), _meta, _title in chunk:
            row = dict(body["recent"][0])
            row.update({"mode": "SR", "timestamp": TS})
            row.pop("mode_subtype", None)
            # S144-U-658: the shipped row carries the builder's numbers, so
            # each case starts from none of them ("missing" means absent).
            for key in ("duration_s", "cs", "cs_per_min"):
                row.pop(key, None)
            row.update({key: val for key, val in (("duration_s", dur), ("cs", cs),
                                                  ("cs_per_min", rate))
                        if val is not _MISSING})
            rows.append(row)
        body["recent"] = rows
        got = _load(mock_server, pw_browser, body)
        for j, ((dur, cs, rate), meta, title) in enumerate(chunk):
            card = got["cards"][j]
            case = (dur if dur is not _MISSING else "missing",
                    cs, rate if rate is not _MISSING else "missing")
            assert card["meta"] == DOT.join(["SR"] + meta), (case, card)
            assert card["title"] == DOT.join(["SR", WHEN] + title), (
                case, card)
        # The Home render ran past the RECENT cards: the pick painted.
        champ = _pick_champ(body)
        assert champ and got["pickHidden"] is False, got
        assert got["pickChamp"] == champ, got


def test_shipped_home_fixture_carries_the_builder_timestamp_shape():
    rows = _home()["recent"]
    assert rows, "home.json recent is empty"
    for row in rows:
        ts = row.get("timestamp")
        # dashboard/builders_home.py passes match_history.db's
        # "YYYY-MM-DD HH:MM:SS" text through unchanged.
        assert isinstance(ts, str) and len(ts) == 19, row
        assert ts[4] == "-" and ts[7] == "-" and ts[10] == " ", row
        assert ts[13] == ":" and ts[16] == ":", row
        digits = ts[:4] + ts[5:7] + ts[8:10] + ts[11:13] + ts[14:16] + ts[17:]
        assert digits.isdigit(), row


def test_shipped_home_fixture_cards_paint_their_time(mock_server, pw_browser):
    body = _home()
    got = _load(mock_server, pw_browser, body)
    for row, card in zip(body["recent"][:3], got["cards"]):
        hh, mm = row["timestamp"][11:16].split(":")
        h = int(hh) % 12 or 12
        when = f"{h}:{mm} {'PM' if int(hh) >= 12 else 'AM'}"
        # S144-U-658: the shipped rows carry the builder's length and CS, so
        # the tooltip is the full meta (web/js/main.js `_homeRenderRecent`).
        mode = " ".join(x for x in (row["mode"], row.get("mode_subtype")) if x)
        tail = [f"{row['duration_s'] // 60}m"]
        if row["cs"] > 0:
            cs_part = f"{row['cs']} CS"
            if row["cs_per_min"] > 0:
                cs_part += DOT + f"{row['cs_per_min']:.1f}/min"
            tail.append(cs_part)
        assert card["title"] == DOT.join([mode, when] + tail), (row, card)
        assert card["role"] == "button", card
