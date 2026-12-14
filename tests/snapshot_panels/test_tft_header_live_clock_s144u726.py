"""
tests/snapshot_panels/test_tft_header_live_clock_s144u726.py
S144-U-726 (session 144, lane uiux): the dashboard header clock names the
live feed's game clock, the one the in-game overlay names, never the clock
of the coach's last write.

THE SPLIT. The TFT engine writes data/tft_coaching_data.json only when its
advice changes (tft/tft_coach_engine.py, the _WATCH "advice unchanged,
skipping overlay write" return), and that write's game_time_s is the reader
state of THAT call. The server fills only BLANK coach keys from the live
standalone summary (dashboard/_state_builder.py tft_coach_for_standalone,
"a fresh TFT-engine write always wins"), so one served row carries two
clocks: coach.game_time_s = the last advice write, liveclient.game_time_s =
the game now. Measured on the recorded served row (fixtures/tft.json, the
VERBATIM run 20261025-162857 row 52, also web/data/ui_mock/
active_match_tft_round.json): coach.game_time_s 1074.7 beside
liveclient.game_time_s 1086.8 / game_time "18:06". The header pill
#game-time (web/js/main.js renderHeader) read the coach seconds and said
"17:54" while the overlay vitals clock (web/js/lib/overlay_tft.js, lc first)
said "18:06" - twelve seconds behind the game, on the same page load.

THE RULE. A game clock reads the live feed's game_time_s first (the
/api/state liveclient summary, whole seconds), the coach's game_time_s
second, the coach's "M:SS" string last; floor, as S144-U-725 ruled. The
Active Match subtitle (active_match.js _amSubClock) takes the same order, so
header and subtitle still never disagree (S144-U-661).
"""
import copy
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_FIX = Path(__file__).parent / "fixtures"
_MOCK = Path(__file__).resolve().parents[2] / "web" / "data" / "ui_mock"


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_the_recorded_row_carries_two_clocks():
    """Guard the premise: the served TFT row's coach clock trails its live
    clock by more than a second, so a coach-first header shows the split."""
    for path in (_FIX / "tft.json", _MOCK / "active_match_tft_round.json"):
        d = _load(path)
        coach, lc = d["coach"], d["liveclient"]
        assert coach["game_time_s"] == pytest.approx(1074.7), path
        assert lc["game_time_s"] == pytest.approx(1086.8), path
        assert lc["game_time"] == "18:06", path
        assert int(lc["game_time_s"]) - int(coach["game_time_s"]) >= 2


def _read(pw_browser, mock_server, data, mode, need_sub):
    mock_server._store["data"] = data
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    wait = (f"document.body.dataset.mode === '{mode}'"
            " && (document.getElementById('game-time-val')?.textContent || '')"
            ".trim() !== ''")
    if need_sub:
        wait += (" && (document.getElementById('am-sub')?.textContent || '')"
                 ".indexOf('phase InProgress') >= 0")
    try:
        page.goto(mock_server.url + "/#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(wait, timeout=10_000)
        got = page.evaluate(
            "() => ({sub: document.getElementById('am-sub')"
            ".textContent.trim(), clock: document.getElementById("
            "'game-time-val').textContent.trim()})")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return got


def test_tft_header_reads_the_live_clock_not_the_last_advice_write(
        mock_server, pw_browser):
    got = _read(pw_browser, mock_server, _load(_FIX / "tft.json"), "tft",
                need_sub=False)
    assert got["clock"] == "18:06", got


def test_league_header_and_subtitle_follow_a_newer_live_clock(
        mock_server, pw_browser):
    """The rule is not TFT-only: a League row whose live summary has moved
    on past the coach's last tick names the live clock in BOTH the header
    and the subtitle. The served Arena row carries no liveclient block; a
    summary-shaped one (dashboard/_liveclient.py liveclient_summary keys
    game_time_s / game_time) two seconds ahead of its coach is added."""
    data = copy.deepcopy(_load(_FIX / "arena_served.json"))
    assert data["coach"]["game_time_s"] == pytest.approx(1107.7, abs=0.1)
    data["liveclient"] = {"game_time_s": 1110, "game_time": "18:30"}
    got = _read(pw_browser, mock_server, data, "arena", need_sub=True)
    assert got == {"clock": "18:30",
                   "sub": "ARENA - Vayne - 18:30 - phase InProgress"}, got


def test_no_live_clock_keeps_the_coach_clock(mock_server, pw_browser):
    """No liveclient block: the coach's own clock still names the time."""
    got = _read(pw_browser, mock_server, _load(_FIX / "arena_served.json"),
                "arena", need_sub=True)
    assert got == {"clock": "18:27",
                   "sub": "ARENA - Vayne - 18:27 - phase InProgress"}, got
