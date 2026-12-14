"""
tests/snapshot_panels/test_arena_served_sub_clock_s144u661.py
S144-U-661 (lane uiux, s144): the Active Match subtitle names the game
clock on a live Arena row.

Every coach serves game_time_s (seconds): coaches/_base_coach.py
mirror_live_stats maps the coach state's game_seconds onto it, and the
header #game-time pill (web/js/main.js) reads it first. Only the ARAM and
Brawl coaches also write a "M:SS" game_time string. The Arena coach does
not, and web/js/panels/active_match.js built the #am-sub subtitle from
game_time alone. MEASURED headless at 1920x920 on #active-match, before the
fix: "ARENA - Vayne - - - phase InProgress" in #am-sub while #game-time read
18:28. The ui_mock twin web/data/ui_mock/active_match_arena.json hid it:
its coach carries an invented game_time string the Arena coach never sends.

The new fixture tests/snapshot_panels/fixtures/arena_served.json is the
recorded Arena coach row (data/arena_coaching_data.json, round "~11",
Vayne, game_time_s 1107.7) as /api/state serves it while the game is live:
the eight B4 fields dashboard/_state_builder.py LIVE_SUPPRESSED_FIELDS
blanks are null (choices []), game_id is dropped, and its two non-ASCII
glyphs are spelled " -> " and " - ". The envelope is cut to what the
subtitle and header read (mode_key, health, coach, lcu phase); there is no
liveclient block.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_FIXTURE = Path(__file__).parent / "fixtures" / "arena_served.json"

# dashboard/_state_builder.py LIVE_SUPPRESSED_FIELDS, as served live.
_B4 = ("action", "immediate", "fight_rule", "next", "risk",
       "target_priority", "round_strategy")


def _load() -> dict:
    return json.loads(_FIXTURE.read_text(encoding="utf-8"))


def _keys(o):
    if isinstance(o, dict):
        for k, v in o.items():
            yield k
            yield from _keys(v)
    elif isinstance(o, list):
        for v in o:
            yield from _keys(v)


def test_fixture_is_ascii_lf():
    raw = _FIXTURE.read_bytes()
    assert all(b < 128 for b in raw), "non-ASCII byte in arena_served.json"
    assert b"\r" not in raw, "CR in arena_served.json"


def test_fixture_is_the_served_live_arena_row():
    d = _load()
    assert d["mode_key"] == "arena"
    assert d["health"]["has_game"] is True
    assert d["lcu"] == {"phase": "InProgress", "game_queue_id": 1700}
    c = d["coach"]
    assert c["mode"] == "arena" and c["champion"] == "Vayne"
    # The clock shape this pin is about: seconds only, no M:SS string.
    assert c["game_time_s"] == pytest.approx(1107.7168, abs=1e-3)
    assert "game_time" not in c
    # Arena's own value shapes, as recorded.
    assert c["round"] == "~11" and c["rank"] == "?"
    assert (c["wins"], c["losses"], c["alive_teams"]) == (5, 9, 6)
    assert len(c["teams"]) == 18
    # B4 as served live: the suppression blanks only the keys the row
    # carries (the Arena coach writes no immediate / next), so every
    # imperative present is null and choices is empty.
    assert {k for k in _B4 if k in c} == {
        "action", "fight_rule", "risk", "target_priority", "round_strategy"}
    for k in _B4:
        assert c.get(k) is None, k
    assert c["choices"] == []


def test_fixture_carries_no_real_identifier():
    banned = {"game_id", "summoner_id", "puuid", "gameName", "tagLine",
              "riot_id", "lcu_port", "matchId", "match_id"}
    found = set(_keys(_load())) & banned
    assert not found, found


def _open(pw_browser, mock_server):
    mock_server.set_fixture("arena_served")
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + "/#active-match",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "document.body.dataset.mode === 'arena'"
        " && (document.getElementById('am-sub')?.textContent || '')"
        ".indexOf('phase InProgress') >= 0"
        " && (document.getElementById('game-time-val')?.textContent || '')"
        ".trim() !== ''",
        timeout=10_000,
    )
    return ctx, page, errors


def test_subtitle_names_the_clock_the_header_shows(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        sub = page.evaluate(
            "document.getElementById('am-sub').textContent.trim()")
        clock = page.evaluate(
            "document.getElementById('game-time-val').textContent.trim()")
        # S144-U-725: 1107.7 s is 18:27 elapsed (floor), as the game HUD.
        assert clock == "18:27"
        assert sub == "ARENA - Vayne - 18:27 - phase InProgress"
        assert page.locator("#am-sub").is_visible()
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [arena_served]: {errors[:3]}"
