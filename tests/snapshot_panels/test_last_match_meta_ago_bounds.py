"""
tests/snapshot_panels/test_last_match_meta_ago_bounds.py
S144-U-456 (s144 uiux): the LoL / ARAM / Arena / brawl Post Game Review meta
line, and the archived-match review's meta line, say how long ago the game
ended only when the stored time is an honest local time stamp that is not in
the future, and otherwise leave the time out.

WHY. web/js/panels/last_match.js _setMeta painted
[m.mode, _fmtAgo(m.timestamp), "baseline ..."] and web/js/panels/
historical_pgr.js _setMeta painted [m.mode, _fmtAgo(m.timestamp), "archived
match"]. Both _fmtAgo copies run Date.parse over String(timestamp) and read
any delta under a minute as "just now", so a stamp in the future (clock skew,
or a junk value that parses) read "just now" however far ahead it was, the
year alone "2026" parsed as 1 Jan, "12345" parsed as the year 12345, a list
holding a stamp parsed through its String() form, a rolled-over day
("2026-02-30" is 2 Mar) read as a real day, a stamp from before League
existed read "<thousands>d ago", and a missing one painted a dangling "-"
part. S144-U-455 closed the same class for the TFT meta line.

Bound. match_history.db rows are stamped by core/match_db.py with
datetime.now().strftime("%Y-%m-%d %H:%M:%S") in local time
(dashboard/builders_last_match.py passes the row's timestamp on). A stamp is
honest when it is a string of exactly that shape (a "T" separator is also
read, as the ui_mock fixtures carry), its fields name a real local time (no
roll-over), its year is 2009 or later (League shipped in 2009) and it is at
most 300 s in the future (clock skew reads "just now"). Anything else leaves
the time out of the meta line; the mode and the baseline / "archived match"
parts stay.

The page clock is frozen (Date.now) at 2026-11-14 12:00:00 in a UTC browser
context, so every case is deterministic.
"""
import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_MOCK = Path(__file__).resolve().parents[2] / "web" / "data" / "ui_mock"

_NOW = datetime(2026, 11, 14, 12, 0, 0)
_NOW_MS = 1794657600000  # Date.UTC(2026, 10, 14, 12, 0, 0)
_FREEZE = f"Date.now = () => {_NOW_MS};"

_DOT = " - "  # last_match.js joins its meta parts with " - " (ASCII, s185)

_HIST_TS = "2026-05-30 21:15:00"


def _stamp(dt, sep=" "):
    return dt.strftime(f"%Y-%m-%d{sep}%H:%M:%S")


def _ago_days(ts):
    then = datetime.strptime(ts.replace("T", " "), "%Y-%m-%d %H:%M:%S")
    return f"{int((_NOW - then).total_seconds() // 86400)}d ago"


def _context(pw_browser):
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920},
                                 timezone_id="UTC")
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_FREEZE)
    return ctx, page


def _render_live(mock_server, pw_browser, body, mode="sr"):
    mock_server._store["data"] = {}
    ctx, page = _context(pw_browser)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route(
        f"**/data/ui_mock/last_match_{mode}.json",
        lambda route: route.fulfill(status=200, content_type="application/json",
                                    body=json.dumps(body)),
    )
    champ = body["match"]["champion"]
    try:
        page.goto(mock_server.url + f"/?ui_mock=1&mode={mode}#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(c) => document.getElementById('lm-champion-name').textContent === c",
            arg=champ, timeout=10_000,
        )
        out = {
            "meta": page.evaluate("document.getElementById('lm-meta').textContent"),
            "champ": page.evaluate(
                "document.getElementById('lm-champion-name').textContent"),
        }
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return out


def _render_archived(mock_server, pw_browser, ts):
    mock_server._store["data"] = {}
    ctx, page = _context(pw_browser)
    page.add_init_script(
        f"sessionStorage.setItem('rc-hpgr-match-ts', {json.dumps(_HIST_TS)});")
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    body = {
        "found": True, "history_count": 5,
        "match": {
            "id": 412, "timestamp": ts, "mode": "SR", "champion": "Orianna",
            "grade": "S", "kda_str": "12/2/14", "kda_ratio": 13.0,
            "duration_s": 1600, "kills": 12, "deaths": 2, "assists": 14,
            "cs": 230, "cs_per_min": 8.6, "gold": 15800, "gold_per_min": 593,
            "kp_pct": 72, "label": "", "ds_picks": [], "enriched": None,
        },
        "quick_review": {"right": [], "wrong_team": [], "my_chronic": []},
    }
    page.route(
        "**/api/last-match*",
        lambda route: route.fulfill(status=200, content_type="application/json",
                                    body=json.dumps(body)),
    )
    try:
        page.goto(mock_server.url + "/#historical-pgr",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "document.getElementById('hpgr-champion-name').textContent === 'Orianna'",
            timeout=10_000,
        )
        meta = page.evaluate("document.getElementById('hpgr-meta').textContent")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return meta


def _sr_with(ts):
    body = json.loads((_MOCK / "last_match_sr.json").read_text(encoding="utf-8"))
    body["match"]["timestamp"] = ts
    return body


def _sr_meta(ago):
    parts = ["SR"] + ([ago] if ago else []) + ["baseline - 20 prior games"]
    return _DOT.join(parts)


def test_the_frozen_clock_is_the_one_the_cases_are_built_on():
    assert int((_NOW - datetime(1970, 1, 1)).total_seconds() * 1000) == _NOW_MS


@pytest.mark.parametrize("mode", ["sr", "aram", "arena", "brawl"])
def test_the_stored_games_keep_their_time(mock_server, pw_browser, mode):
    body = json.loads((_MOCK / f"last_match_{mode}.json").read_text(encoding="utf-8"))
    m = body["match"]
    out = _render_live(mock_server, pw_browser, body, mode)
    # S144-U-895: the brawl fixture is a URF game (enriched game_mode "URF"),
    # so its stored "BRAWL" reads as the game's own name.
    word = "URF" if mode == "brawl" else m["mode"]
    want = _DOT.join([word, _ago_days(m["timestamp"]),
                      f"baseline - {body['history_count']} prior games"])
    assert out["meta"] == want, out


@pytest.mark.parametrize(("delta_s", "want"), [
    (0, "just now"),
    (59, "just now"),
    (60, "1m ago"),
    (5 * 60, "5m ago"),
    (3 * 3600, "3h ago"),
    (2 * 86400 + 5, "2d ago"),
    (400 * 86400, "400d ago"),
    (-60, "just now"),
    (-300, "just now"),
])
def test_an_honest_stamp_says_how_long_ago(mock_server, pw_browser, delta_s, want):
    out = _render_live(mock_server, pw_browser,
                       _sr_with(_stamp(_NOW - timedelta(seconds=delta_s))))
    assert out["meta"] == _sr_meta(want), (delta_s, out)


def test_a_t_separated_stamp_is_read_the_same(mock_server, pw_browser):
    out = _render_live(mock_server, pw_browser,
                       _sr_with(_stamp(_NOW - timedelta(hours=3), sep="T")))
    assert out["meta"] == _sr_meta("3h ago"), out


def test_a_stamp_from_the_first_league_year_still_reads(mock_server, pw_browser):
    out = _render_live(mock_server, pw_browser, _sr_with("2009-10-27 12:00:00"))
    assert out["meta"] == _sr_meta(_ago_days("2009-10-27 12:00:00")), out


_JUNK_TS = [
    _stamp(_NOW + timedelta(seconds=301)),
    _stamp(_NOW + timedelta(hours=1)),
    "2099-01-01 00:00:00",
    "2008-12-31 23:59:59",
    "1970-01-01 00:00:00",
    "2026-02-30 10:00:00",
    "2026-11-14 24:00:00",
    "2026-11-14 10:00:00Z",
    "2026-11-14 10:00:00.123",
    " 2026-11-14 10:00:00",
    "2026-11-14",
    "2026",
    "12345",
    "abc",
    "",
    None,
    True,
    1794657600,
    {"ts": "2026-11-14 10:00:00"},
    ["2026-11-14 10:00:00"],
]


@pytest.mark.parametrize("junk", _JUNK_TS)
def test_a_stamp_that_is_no_honest_time_leaves_the_time_out(mock_server, pw_browser, junk):
    out = _render_live(mock_server, pw_browser, _sr_with(junk))
    assert out["meta"] == _sr_meta(""), (junk, out)
    assert out["champ"] == "Ahri", out


@pytest.mark.parametrize(("ts", "want"), [
    (_HIST_TS, f"SR - {_ago_days(_HIST_TS)} - archived match"),
    (_stamp(_NOW - timedelta(hours=3), sep="T"), "SR - 3h ago - archived match"),
    (_stamp(_NOW + timedelta(seconds=120)), "SR - just now - archived match"),
])
def test_the_archived_review_keeps_an_honest_time(mock_server, pw_browser, ts, want):
    assert _render_archived(mock_server, pw_browser, ts) == want


@pytest.mark.parametrize("junk", [
    _stamp(_NOW + timedelta(hours=1)),
    "2026-02-30 10:00:00",
    "2008-12-31 23:59:59",
    "2026",
    "",
    None,
    ["2026-11-14 10:00:00"],
])
def test_the_archived_review_leaves_a_junk_time_out(mock_server, pw_browser, junk):
    assert _render_archived(mock_server, pw_browser, junk) == "SR - archived match"
