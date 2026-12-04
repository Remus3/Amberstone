"""
tests/snapshot_panels/test_policy_disabled_build_pane_s144u679.py
S144-U-679 (lane uiux, s144): the Active Match BUILD pane says live coaching
is off when the mode's live_coaching is disabled by policy.

THE DEFECT. The BUILD pane's picks and orders are keyed on the coach row's
champion. With live_coaching "disable" the coach writes the neutral
placeholder (core/feature_policy.py _disabled_payload_for: no champion) and
stops ticking, so nothing ever lands and the pane (#am-build-body) read
"BUILD - waiting for live data..." for the whole game, dashboard and
overlay. S144-U-678 fixed the CALL pane on the same row and filed this one.
Measured headless before the fix on the row below: "BUILD waiting for live
data..." on /#active-match and /?overlay=1.

THE FIX. web/js/panels/active_match.js _amBuildEmptyLine reads
"BUILD - off - live coaching is disabled" for a row marked
coaching_disabled === true, and the retain-last-good guard
(_amBuildRetainable) keeps an empty line only while it is still the right
one, so a policy flip mid-game repaints instead of keeping the stale line.

The served row is S144-U-678's builder: the recorded served Arena row with
its own game's derived liveclient, whose coach is _disabled_payload_for
("arena") passed through the real B4 sweep and the real mark.

The Right Now panel (#right-now) was checked on the same row and needs no
change: the live view pin leaves it undrawn (0 px tall) while the game is
live, and off a live game B4 does not blank the placeholder, whose own
"COACHING DISABLED" action says so (ruling in
docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md). The last test pins that it stays
undrawn here.
"""
import copy

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_policy_disabled_call_pane_s144u678 import (
    _served_disabled,
)

_OFF = "BUILD off - live coaching is disabled"
_WAITING = "BUILD waiting for live data..."

# The pane's status lines; the THREATS eyebrow (its value is the strip
# below it) is the roster's, not a status, and is left out.
_LINES = (
    "() => Array.from(document.querySelectorAll("
    "'#am-build-body > div[data-call-line]:not([data-call-line=threats])'))"
    ".map((r) => ["
    "r.dataset.callLine, Array.from(r.children).map((c) =>"
    " (c.textContent || '').replace(/\\s+/g, ' ').trim()).join(' ')])"
)

# Re-render the live module with the next tick's coach row: the same
# renderActiveMatch entry point main.js calls on every state event.
_TICK = """async ([coach, lc]) => {
    const m = await import('/js/panels/active_match.js');
    m.renderActiveMatch(coach, {
        mode: 'arena', lcuPhase: 'InProgress', liveclient: lc,
    });
}"""


def _unmarked(d: dict) -> dict:
    d = copy.deepcopy(d)
    d["coach"].pop("coaching_disabled")
    return d


def _open(pw_browser, mock_server, data, overlay=False):
    mock_server._store["data"] = data
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + ("/?overlay=1" if overlay else "/")
              + "#active-match",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "(document.getElementById('am-sub')?.textContent || '')"
        ".indexOf('phase InProgress') >= 0"
        " && document.querySelectorAll("
        "'#am-build-body > div[data-call-line=build]').length > 0",
        timeout=10_000)
    return ctx, page, errors


def _build_lines(pw_browser, mock_server, data, overlay=False):
    ctx, page, errors = _open(pw_browser, mock_server, data, overlay)
    try:
        lines = page.evaluate(_LINES)
        text = page.evaluate(
            "() => document.getElementById('am-build-body').textContent")
        stamp = page.evaluate(
            "() => document.getElementById('am-build-body')"
            ".dataset.amBuildEmpty || null")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return lines, text, stamp


def test_policy_off_row_build_pane_says_off(mock_server, pw_browser,
                                             monkeypatch):
    lines, text, stamp = _build_lines(pw_browser, mock_server,
                                      _served_disabled(monkeypatch))
    assert "waiting" not in text.lower(), text
    assert lines == [["build", _OFF]], lines
    assert stamp == "off"


def test_policy_off_row_build_pane_on_the_overlay(mock_server, pw_browser,
                                                  monkeypatch):
    lines, text, _ = _build_lines(pw_browser, mock_server,
                                  _served_disabled(monkeypatch), overlay=True)
    assert "waiting" not in text.lower(), text
    assert lines == [["build", _OFF]], lines


def test_control_unmarked_row_still_waits(mock_server, pw_browser,
                                          monkeypatch):
    """Positive control: the same row without the mark paints the old
    waiting line, so the pin depends on the field."""
    lines, _, stamp = _build_lines(pw_browser, mock_server,
                                   _unmarked(_served_disabled(monkeypatch)))
    assert lines == [["build", _WAITING]], lines
    assert stamp == "waiting"


def test_a_policy_flip_mid_game_repaints_the_empty_line(mock_server,
                                                        pw_browser,
                                                        monkeypatch):
    """The retain-last-good guard keeps a painted pane on an empty tick. An
    empty LINE is not a good render to keep across a flip: waiting -> off on
    the next tick (the owned items have resolved by then, which must not hide
    the off line), and the off line goes when the coach is allowed again."""
    marked = _served_disabled(monkeypatch)
    plain = _unmarked(marked)
    ctx, page, errors = _open(pw_browser, mock_server, plain)
    try:
        assert page.evaluate(_LINES) == [["build", _WAITING]]
        page.evaluate(_TICK, [marked["coach"], marked["liveclient"]])
        assert page.evaluate(_LINES) == [["build", _OFF]]
        # A second identical tick short-circuits on the sig and keeps it.
        page.evaluate(_TICK, [marked["coach"], marked["liveclient"]])
        assert page.evaluate(_LINES) == [["build", _OFF]]
        page.evaluate(_TICK, [plain["coach"], plain["liveclient"]])
        # Back on: the off line goes and the waiting line returns. Since
        # S144-U-680 that no longer depends on the owned item names having
        # resolved by now (no module is drawn, so the pane waits).
        assert page.evaluate(_LINES) == [["build", _WAITING]]
        assert page.evaluate(
            "() => document.getElementById('am-build-body')"
            ".dataset.amBuildEmpty || null") == "waiting"
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]


def test_right_now_stays_undrawn_on_the_live_policy_off_row(mock_server,
                                                            pw_browser,
                                                            monkeypatch):
    ctx, page, errors = _open(pw_browser, mock_server,
                              _served_disabled(monkeypatch))
    try:
        h = page.evaluate(
            "() => document.getElementById('right-now')"
            ".getBoundingClientRect().height")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert h == 0, h
