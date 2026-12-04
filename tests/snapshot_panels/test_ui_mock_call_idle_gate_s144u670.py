"""
tests/snapshot_panels/test_ui_mock_call_idle_gate_s144u670.py
S144-U-670 (session 144, lane uiux): under ?ui_mock=1 the Active Match
CALL pane's idle line asks the B4 client gate about the game the page
DEPICTS (the fixture), not the page's own /api/state.

THE GAP (filed by cycle 621, S144-U-668). renderActiveMatch picks the idle
wording with _amCallIdleLine(p, directivesAllowed(state.latest)). On the
mock path state.latest is the page's /api/state, which carries no live
game, so the gate read "allowed" and the served-shape Arena twin
(?ui_mock=1&mode=arena_live, the recorded live coach row with every B4
imperative null) said "running - no call this tick". A real live Arena tick
says "running - live calls are off in game" (pinned on the served row by
test_arena_served_call_pane_s144u662.py), so the one audit page built to
show a real Arena tick showed wording no live game shows.

THE RULING (recorded in docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md). The mock
dispatch (web/js/main.js _amMockDispatch) passes ctx.gate, a state-shaped
{mode_key, liveclient, lcu.phase} built from the fixture, and the idle line
reads that when present. The directive blanking (gp) keeps reading
state.latest: it guards the replayed SERVED cache, and a fixture is not
one; the six League audit fixtures carry authored directive lines that the
overlay contrast and layout pins read, so they keep painting.

Reverses if: the audit fixtures stop carrying directive lines (then gp may
read ctx.gate too), or the live path starts passing ctx.gate.
"""
import copy
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_ROOT = Path(__file__).resolve().parent.parent.parent
_MOCK = _ROOT / "web" / "data" / "ui_mock"
_TWIN = _MOCK / "active_match_arena_live.json"

_OFF = "COACHrunning - live calls are off in game"
_NONE = "COACHrunning - no call this tick"

# The League ?mode= values whose fixture carries authored directive lines
# (web/js/panels/active_match.js AM_MOCK_FIXTURES).
_DIRECTIVE_MODES = {
    "sr": "active_match_sr.json",
    "aram": "active_match_aram.json",
    "arena": "active_match_arena.json",
    "mayhem": "active_match_aram_mayhem.json",
    "complete": "active_match_complete.json",
    "brawl": "active_match_brawl.json",
}


def _render(pw_browser, mock_server, mode, twin_override=None):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    if twin_override is not None:
        body = json.dumps(twin_override)
        page.route(
            "**/data/ui_mock/active_match_arena_live.json",
            lambda route: route.fulfill(status=200,
                                        content_type="application/json",
                                        body=body))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=" + mode
                  + "#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(document.getElementById('am-sub')?.textContent || '')"
            ".indexOf('InProgress') >= 0"
            " && (document.getElementById('am-call-body')?.textContent"
            " || '').trim().length > 0",
            timeout=10_000)
        page.wait_for_timeout(800)
        call = page.evaluate(
            "(document.getElementById('am-call-body').textContent || '')"
            ".replace(/\\s+/g, ' ').trim()")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return call


def test_served_arena_twin_reads_live_calls_are_off(mock_server, pw_browser):
    assert _render(pw_browser, mock_server, "arena_live") == _OFF


def test_control_twin_without_a_liveclient_reads_no_call(mock_server,
                                                         pw_browser):
    """The same twin with an empty liveclient is not a live game to the
    gate (live_directive_gate.js isLiveGame: a feed mode needs a non-empty
    liveclient), so the wording turns on the fixture, not on a constant."""
    twin = copy.deepcopy(json.loads(_TWIN.read_text(encoding="utf-8")))
    twin["liveclient"] = {}
    assert _render(pw_browser, mock_server, "arena_live",
                   twin_override=twin) == _NONE


@pytest.mark.parametrize("mode", sorted(_DIRECTIVE_MODES))
def test_audit_fixtures_keep_their_directive_lines(mock_server, pw_browser,
                                                   mode):
    coach = json.loads((_MOCK / _DIRECTIVE_MODES[mode]).read_text(
        encoding="utf-8"))["coach"]
    call = _render(pw_browser, mock_server, mode)
    assert call.startswith("RIGHT NOW"), call
    assert "ACTION" in call, call
    assert " ".join(str(coach["action"]).split())[:24] in call, call
    assert "live calls are off" not in call, call
