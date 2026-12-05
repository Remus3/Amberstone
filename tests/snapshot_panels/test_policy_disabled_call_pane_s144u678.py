"""
tests/snapshot_panels/test_policy_disabled_call_pane_s144u678.py
S144-U-678 (lane uiux, s144): the Active Match CALL pane says live coaching
is off when the mode's live_coaching is disabled by policy.

THE DEFECT. With live_coaching "disable" for a mode (config/feature_flags.json),
the coach writes the neutral placeholder (core/feature_policy.py
_disabled_payload_for: action "COACHING DISABLED", immediate "Live coaching
is currently disabled by policy.", no clock) and stops ticking. While the
game is live the server blanks action / immediate / next (B4,
dashboard/_state_builder.py suppress_live_directives), so the CALL pane
(#am-call-body) read "RIGHT NOW - waiting for coach tick..." for the whole
game - a coach that will never tick - and, with a clock on the row, "COACH -
running - live calls are off in game", a coach that is not running.
Measured headless before the fix on the row below: "RIGHT NOW waiting for
coach tick...".

THE FIX. The server marks the served copy coaching_disabled = True
(_mark_policy_disabled, asked per build of core.feature_policy.is_allowed),
and _amCallIdleLine reads "COACH - off - live coaching is disabled" for it.

The served row is built by the producers, not typed: the recorded served
Arena row (fixtures/arena_served.json, S144-U-661) with its own game's
derived liveclient (S144-U-668), whose coach is replaced by
_disabled_payload_for("arena") passed through the real B4 sweep and the
real mark with the arena policy off.
"""
import copy
import json
from pathlib import Path

import core.feature_policy as fp
from dashboard import _state_builder as sb
from tests.snapshot_panels.conftest import _WS_STUB

_HERE = Path(__file__).parent
_SERVED = _HERE / "fixtures" / "arena_served.json"
_LIVE = _HERE.parent.parent / "web" / "data" / "ui_mock" / "active_match_arena_live.json"

_OFF = "COACH off - live coaching is disabled"
_WAITING = "waiting for coach tick"
_RUNNING = "running - "


def _served_disabled(monkeypatch, clock: bool = False) -> dict:
    d = json.loads(_SERVED.read_text(encoding="utf-8"))
    d["liveclient"] = json.loads(_LIVE.read_text(encoding="utf-8"))["liveclient"]
    coach = fp._disabled_payload_for("arena")
    if clock:
        # A coach that ticked before the policy flipped mid-game.
        coach["game_time_s"] = d["coach"]["game_time_s"]
    coach = sb.suppress_live_directives(coach, d["health"])
    monkeypatch.setattr(
        fp, "is_allowed",
        lambda mode, feature: not (mode == "arena" and feature == "live_coaching"))
    coach = sb._mark_policy_disabled(coach, d["mode_key"])
    d["coach"] = coach
    return d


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
        lines = page.evaluate(
            "() => Array.from(document.querySelectorAll("
            "'#am-call-body > div[data-call-line]')).map((r) => ["
            "r.dataset.callLine, Array.from(r.children)"
            " .filter((c) => !c.classList.contains('am-call-sr')).map((c) =>"
            " (c.textContent || '').replace(/\\s+/g, ' ').trim()).join(' ')])")
        text = page.evaluate(
            "() => document.getElementById('am-call-body').textContent")
        style = page.evaluate(
            "() => { const v = document.querySelector("
            "'#am-call-body > div[data-call-line] > span:last-child');"
            " const s = getComputedStyle(v);"
            " return [s.fontSize, s.fontWeight, s.color]; }")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return lines, text, style


def test_the_served_row_is_the_blanked_placeholder_marked(monkeypatch):
    c = _served_disabled(monkeypatch)["coach"]
    assert c["coaching_disabled"] is True
    assert c["mode"] == "arena"
    for k in ("action", "immediate", "next", "fight_rule", "risk"):
        assert c[k] is None, k
    assert "game_time_s" not in c and "game_time" not in c


def test_policy_off_row_says_coaching_is_off(mock_server, pw_browser, monkeypatch):
    lines, text, _ = _render(pw_browser, mock_server, _served_disabled(monkeypatch))
    assert _WAITING not in text, text
    assert lines == [["coach", _OFF]], lines


def test_policy_off_row_with_a_clock_is_not_running(mock_server, pw_browser,
                                                    monkeypatch):
    lines, text, _ = _render(pw_browser, mock_server,
                             _served_disabled(monkeypatch, clock=True))
    assert _RUNNING not in text, text
    assert lines == [["coach", _OFF]], lines


def test_policy_off_row_on_the_overlay(mock_server, pw_browser, monkeypatch):
    lines, text, style = _render(pw_browser, mock_server,
                                 _served_disabled(monkeypatch), overlay=True)
    assert _WAITING not in text.lower(), text
    assert lines == [["coach", _OFF]], lines
    # S144-U-744: the overlay line is read after a hidden .am-call-sr prefix
    # naming its kind, left out of the painted `lines` above.
    assert "COACHCoach:off - live coaching is disabled" in text, text
    # The COACH status line's quiet tier (S144-U-662, web/css/overlay.css).
    size, weight, color = style
    assert (size, weight) == ("12px", "400"), style
    assert color.startswith("rgba(") and color.endswith(", 0.62)"), style


def test_control_unmarked_placeholder_still_waits(mock_server, pw_browser,
                                                  monkeypatch):
    """Positive control: the same row without the mark paints the old
    waiting line, so the pin depends on the field."""
    d = _served_disabled(monkeypatch)
    d = copy.deepcopy(d)
    d["coach"].pop("coaching_disabled")
    lines, _, _ = _render(pw_browser, mock_server, d)
    assert lines == [["right-now", "RIGHT NOW " + _WAITING + "..."]], lines
