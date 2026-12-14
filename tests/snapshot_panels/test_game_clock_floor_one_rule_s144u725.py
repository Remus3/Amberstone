"""
tests/snapshot_panels/test_game_clock_floor_one_rule_s144u725.py
S144-U-725 (session 144, lane uiux): every League / TFT game clock RC paints
counts whole elapsed seconds, the way the game's own HUD clock does.

THE SPLIT. The dashboard header pill #game-time (web/js/main.js via
web/js/panels/map_state.js _fmtMMSS) and the Active Match subtitle #am-sub
(web/js/panels/active_match.js _amSubClock, S144-U-661) ROUNDED the coach's
game_time_s, while every other clock in the product FLOORS it:
  - the Live Client summary (dashboard/_liveclient.py liveclient_summary,
    int() of gameData.gameTime) that the overlay reads;
  - the ARAM and Brawl coaches' own "M:SS" strings
    (coaches/aram_coach.py, coaches/brawl_coach.py: int(game_time // 60),
    int(game_time % 60));
  - the Active Match vision clock (active_match.js _amClock, Math.floor);
  - the TFT overlay vitals clock (web/js/lib/overlay_tft.js fmtClock).
Measured before the fix, on recorded served rows:
  - Arena (arena_served.json, game_time_s 1107.7): header and subtitle
    "18:28", the game HUD and the Arena live twin's liveclient "18:27";
  - ARAM (aram_served.json, game_time_s 1027.998, the coach's own string
    "17:07"): subtitle "17:08", one second ahead of the coach that wrote it;
  - TFT (tft_overlay_feed.json, 1704.9): the overlay vitals clock "28:24".
So for half of every second the dashboard named a second the game had not
reached, and two screens read one clock two ways.

THE RULE. A game clock is floor(seconds) as M:SS, negatives clamp to 0:00;
the coach's "M:SS" string stays the fallback when no usable seconds arrive.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_FIX = Path(__file__).parent / "fixtures"
_MOCK = Path(__file__).resolve().parents[2] / "web" / "data" / "ui_mock"


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _floor_mmss(seconds: float) -> str:
    t = max(0, int(seconds // 1))
    return f"{t // 60}:{t % 60:02d}"


def test_recorded_rows_carry_a_fractional_clock():
    """Guard the premise: each served row's clock has a fractional part that
    rounds UP, so a round-vs-floor split would show on it."""
    arena = _load(_FIX / "arena_served.json")["coach"]["game_time_s"]
    aram = _load(_FIX / "aram_served.json")["coach"]
    for s in (arena, aram["game_time_s"]):
        assert s % 1 >= 0.5, s
    # The ARAM coach's own string is the floored clock.
    assert aram["game_time"] == _floor_mmss(aram["game_time_s"]) == "17:07"
    # The Arena live twin's liveclient is the floored clock of its coach.
    twin = _load(_MOCK / "active_match_arena_live.json")
    assert twin["liveclient"]["game_time"] == _floor_mmss(
        twin["coach"]["game_time_s"]) == "18:27"


def _read_clocks(pw_browser, mock_server, fixture, mode):
    mock_server.set_fixture(fixture)
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(mock_server.url + "/#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            f"document.body.dataset.mode === '{mode}'"
            " && (document.getElementById('am-sub')?.textContent || '')"
            ".indexOf('phase InProgress') >= 0"
            " && (document.getElementById('game-time-val')?.textContent || '')"
            ".trim() !== ''",
            timeout=10_000,
        )
        got = page.evaluate(
            "() => ({sub: document.getElementById('am-sub')"
            ".textContent.trim(), clock: document.getElementById("
            "'game-time-val').textContent.trim()})")
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [{fixture}]: {errors[:3]}"
    return got


@pytest.mark.parametrize(("fixture", "mode", "want", "sub"), [
    ("arena_served", "arena", "18:27",
     "ARENA - Vayne - 18:27 - phase InProgress"),
    ("aram_served", "aram", "17:07",
     "ARAM - Caitlyn - 17:07 - phase InProgress"),
])
def test_header_and_subtitle_read_the_game_clock(
        fixture, mode, want, sub, mock_server, pw_browser):
    got = _read_clocks(pw_browser, mock_server, fixture, mode)
    assert got == {"sub": sub, "clock": want}, got


def test_arena_twin_subtitle_reads_its_own_liveclient_clock(
        mock_server, pw_browser):
    twin = _load(_MOCK / "active_match_arena_live.json")
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=arena_live#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(document.getElementById('am-sub')?.textContent || '')"
            ".indexOf('InProgress') >= 0", timeout=10_000)
        sub = page.evaluate(
            "document.getElementById('am-sub').textContent.trim()")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert sub == (
        f"ARENA - Vayne - {twin['liveclient']['game_time']} - phase InProgress")


def test_tft_header_clock_reads_the_overlay_vitals_clock(
        mock_server, pw_browser):
    """TFT: the dashboard header pill and the overlay vitals clock
    (overlay_tft.js fmtClock, floor) name one clock (1704.9 s -> 28:24)."""
    feed = _load(_FIX / "tft_overlay_feed.json")
    assert feed["coach"]["game_time_s"] == pytest.approx(1704.9)
    mock_server.set_fixture("tft_overlay_feed")
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(mock_server.url + "/#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "document.body.dataset.mode === 'tft'"
            " && (document.getElementById('game-time-val')?.textContent || '')"
            ".trim() !== ''", timeout=10_000)
        clock = page.evaluate(
            "document.getElementById('game-time-val').textContent.trim()")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert clock == "28:24", clock
