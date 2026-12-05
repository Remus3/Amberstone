"""
tests/snapshot_panels/test_arena_served_call_pane_s144u662.py
S144-U-662 (session 144, lane uiux): the Active Match CALL pane never says
"waiting for coach tick..." on a live Arena row whose coach has ticked.

THE DEFECT. renderActiveMatch (web/js/panels/active_match.js) paints the
CALL pane (#am-call-body) from four coach fields: immediate, action, next
(B4 live-suppressed, dashboard/_state_builder.py LIVE_SUPPRESSED_FIELDS)
and objective (not suppressed). With all four empty it painted "RIGHT NOW -
waiting for coach tick...". The Arena coach (coaches/arena_coach.py) never
writes objective, and while a game is live the server blanks the other
three, so on every live Arena tick the pane - and the overlay's w-call
widget, which shows the same node - claimed the coach had not ticked,
for the whole game, while the same row carried the clock, the round, the
record and the teams. Measured headless on the recorded Arena row
(fixtures/arena_served.json, S144-U-661): "RIGHT NOW waiting for coach
tick..." on the dashboard and "WAITING FOR COACH TICK..." on ?overlay=1.

THE FIX. The empty branch asks whether the coach has ticked (the clock the
subtitle reads, _amSubClock, is not "-"). A ticked coach with nothing to
paint shows a COACH status line instead: "running - live calls are off in
game" while the B4 client gate is closed (directivesAllowed false), else
"running - no call this tick". A coach with no clock keeps the waiting
line (positive control). On the overlay the status line takes the OBJECTIVE
line's quiet tier (web/css/overlay.css); unstyled it painted 22px full
white, louder than the ACTION verb (5-phase audit HIERARCHY, this cycle).
"""
import copy
import json
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

_HERE = Path(__file__).parent
_SERVED = _HERE / "fixtures" / "arena_served.json"
_LIVE = _HERE.parent.parent / "web" / "data" / "ui_mock" / "active_match_arena_live.json"

_WAITING = "waiting for coach tick"
_LIVE_OFF = "running - live calls are off in game"
_NO_CALL = "running - no call this tick"


def _served() -> dict:
    return json.loads(_SERVED.read_text(encoding="utf-8"))


def _with_feed(d: dict) -> dict:
    """The served row plus its own game's derived liveclient block (the
    served-shape twin, S144-U-668 / S144-U-673), so the client B4 predicate
    (isLiveGame: mode_key arena + non-empty liveclient) reads live, as it
    does on a real live tick."""
    out = copy.deepcopy(d)
    lc = json.loads(_LIVE.read_text(encoding="utf-8"))["liveclient"]
    out["liveclient"] = lc
    return out


def _call_lines(page) -> list:
    return page.evaluate(
        "() => Array.from(document.querySelectorAll("
        "'#am-call-body > div[data-call-line]')).map((r) => ["
        "r.dataset.callLine, Array.from(r.children)"
        " .filter((c) => !c.classList.contains('am-call-sr')).map((c) =>"
        " (c.textContent || '').replace(/\\s+/g, ' ').trim()).join(' ')])")


def _render(pw_browser, mock_server, data, overlay=False):
    mock_server._store["data"] = data
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(mock_server.url + ("/?overlay=1" if overlay else "/")
                  + "#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(document.getElementById('am-sub')?.textContent || '')"
            ".indexOf('phase InProgress') >= 0"
            " && document.querySelectorAll("
            "'#am-call-body > div[data-call-line]').length > 0",
            timeout=10_000)
        lines = _call_lines(page)
        text = page.evaluate(
            "() => document.getElementById('am-call-body').textContent")
        shown = page.evaluate(
            "() => document.getElementById('am-call-body').innerText")
        style = page.evaluate(
            "() => { const v = document.querySelector("
            "'#am-call-body > div[data-call-line] > span:last-child');"
            " const s = getComputedStyle(v);"
            " return [s.fontSize, s.fontWeight, s.color]; }")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return lines, text, shown, style


def test_live_arena_tick_says_live_calls_are_off(mock_server, pw_browser):
    lines, text, _, _ = _render(pw_browser, mock_server, _with_feed(_served()))
    assert _WAITING not in text, text
    assert lines == [["coach", "COACH " + _LIVE_OFF]], lines


def test_live_arena_tick_on_the_overlay(mock_server, pw_browser):
    lines, text, shown, style = _render(pw_browser, mock_server,
                                        _with_feed(_served()), overlay=True)
    assert _WAITING not in text.lower(), text
    assert lines == [["coach", "COACH " + _LIVE_OFF]], lines
    # S144-U-744: the overlay line is read after a hidden .am-call-sr prefix
    # naming its kind, left out of the painted `lines` above.
    assert "COACHCoach:" + _LIVE_OFF in text, text
    assert _LIVE_OFF in shown.lower(), shown
    # A status, not a call: the OBJECTIVE line's quiet tier (overlay.css,
    # --fs-ov-sigil 12px, weight 400, --ovx-text at 0.62), never louder
    # than the 14px / 700 full-white ACTION verb.
    size, weight, color = style
    assert (size, weight) == ("12px", "400"), style
    assert color.startswith("rgba(") and color.endswith(", 0.62)"), style


def test_ticked_arena_row_without_feed_says_no_call(mock_server, pw_browser):
    # The served row with the :2999 relay down: the client gate reads not
    # live, so "live calls are off" would not be the client's own reading.
    lines, text, _, _ = _render(pw_browser, mock_server, _served())
    assert _WAITING not in text, text
    assert lines == [["coach", "COACH " + _NO_CALL]], lines


def test_coach_without_a_clock_still_waits(mock_server, pw_browser):
    d = _with_feed(_served())
    d["coach"].pop("game_time_s", None)
    d["coach"].pop("game_time", None)
    lines, text, _, _ = _render(pw_browser, mock_server, d)
    assert lines == [["right-now", "RIGHT NOW " + _WAITING + "..."]], lines


def test_objective_still_paints_on_a_ticked_row(mock_server, pw_browser):
    d = _with_feed(_served())
    d["coach"]["objective"] = "Stay top 4 this round"
    lines, _, _, _ = _render(pw_browser, mock_server, d)
    assert lines == [["objective", "OBJECTIVE Stay top 4 this round"]], lines
