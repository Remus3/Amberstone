"""S144-U-1007: a tick with neither the live feed nor the LCU phase is a blink.

tests/snapshot_panels/test_live_feed_and_phase_drop_together_s144u1007.py

The live block (core/liveclient_cache.py) and the LCU fallback snapshot
(dashboard/_liveclient.py lcu_summary, ``{}`` on a failed or over 5 s old read)
both come through the one :8889 relay, so one bad relay read can serve a tick
with ``liveclient: {}`` AND ``lcu: {}``. The holds of S144-U-1005 and
S144-U-1006 asked for an in-match LCU phase, so on that tick the panels left the
page. A blank phase ALONE, with the feed still up, was worse: the CALL pane read
"no in-game session - waiting for next game", the subtitle went idle and the
operator's item overrides were dropped (active_match.js ``isLive``).

Fix: web/js/lib/live_directive_gate.js bridges a blank phase for FEED_HOLD_MS
after the last live block, in the same feed mode, and liveMatchPhase reads a
blank phase as the match while the feed answers. Limits are pinned by
web/js/lib/live_feed_blank_phase_hold.test.mjs.

Synthetic values only (RM-906).
"""

from __future__ import annotations

import pytest

from tests.snapshot_panels.test_live_feed_stall_holds_the_game_s144u1005 import (
    _CALL,
    _TICK_MS,
    _open,
    _row,
    _serve,
    _wait_call,
)
from tests.snapshot_panels.test_live_feed_stall_keeps_the_panels_s144u1006 import (
    _BOXES,
    _DASHBOARD,
    _OVERLAY,
    _SHIFT,
    _live_row,
)


def _blank(data: dict) -> dict:
    data["lcu"] = {}
    return data


@pytest.mark.parametrize(
    ("path", "ids", "gone"),
    # What is gone once the hold ends. The matchup card is not: between games the
    # dashboard render returns before that card, so it keeps its last paint.
    [("/#active-match", _DASHBOARD, "gold-diff"), ("/?overlay=1#active-match", _OVERLAY, "am-statspanel")],
    ids=["dashboard", "overlay"],
)
def test_one_tick_with_no_feed_and_no_phase_moves_nothing(mock_server, pw_browser, path, ids, gone):
    ctx, page, errors = _open(pw_browser, mock_server, _live_row("5/2/7"), path)
    try:
        page.evaluate(_SHIFT)
        page.wait_for_function(
            "(ids) => ids.every((id) => (document.getElementById(id)?.getBoundingClientRect().height || 0) > 0)",
            arg=list(ids),
            timeout=_TICK_MS,
        )
        # The phase goes first, with the feed still up: that alone is no change.
        _serve(page, mock_server, _blank(_live_row("5/2/8")))
        live = page.evaluate(_BOXES, list(ids))
        _serve(page, mock_server, _blank(_live_row("5/2/9", live=False)))
        stalled = page.evaluate(_BOXES, list(ids))
        page.evaluate("window.__shift = 60000")
        _serve(page, mock_server, _blank(_live_row("6/2/9", live=False)))
        expired = page.evaluate(_BOXES, list(ids))
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    assert all(live.values()), f"premise: every panel is drawn on a live tick: {live}"
    assert stalled == live, f"one blank tick changed the panels: {live} -> {stalled}"
    assert expired[gone] is None, f"the hold never ended: {expired[gone]}"


_SUB = "() => document.getElementById('am-sub').textContent"
_PIN = """async () => {
  const m = await import('/js/lib/item_overrides.js');
  m.silenceItem(3031);
}"""
_PINS = """async () => {
  const m = await import('/js/lib/item_overrides.js');
  return m.isSilenced(3031);
}"""


def test_a_blank_phase_with_the_feed_up_is_still_the_game(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, _live_row("5/2/7"), "/#active-match")
    try:
        _wait_call(page, _row("sr.json", "sr", "5/2/7")["coach"]["objective"])
        call, sub = page.evaluate(_CALL), page.evaluate(_SUB)
        page.evaluate(_PIN)
        _serve(page, mock_server, _blank(_live_row("5/2/8")))
        blank = (page.evaluate(_CALL), page.evaluate(_SUB), page.evaluate(_PINS))
        # The game ends for real: the pane says so and the overrides go.
        # The route leaves Active Match here, so wait on the pane, not the header.
        mock_server._store["data"] = _row("sr.json", "sr", "5/2/9", phase="EndOfGame", live=False)
        _wait_call(page, "no in-game session")
        ended = page.evaluate(_PINS)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    assert blank == (call, sub, True), f"a blank phase ended the game: {(call, sub)} -> {blank}"
    assert ended is False, "premise: the end of the game drops the overrides"


def test_a_blank_tick_never_paints_a_directive_mid_game(mock_server, pw_browser):
    live = _row("sr.json", "sr", "5/2/7")
    coach = live["coach"]
    directives = [coach[k] for k in ("immediate", "action", "next")]
    assert all(directives), "premise: the fixture coach is unblanked"
    ctx, page, errors = _open(pw_browser, mock_server, live, "/#active-match")
    try:
        _wait_call(page, coach["objective"])
        _serve(page, mock_server, _blank(_row("sr.json", "sr", "5/2/8", live=False)))
        blank = page.evaluate(_CALL)
        # The loading screen is a definite phase: pre-game coaching is back at once.
        _serve(page, mock_server, _row("sr.json", "sr", "0/0/0", phase="GameStart", live=False))
        _serve(page, mock_server, _row("sr.json", "sr", "0/0/1", live=False))
        loading = page.evaluate(_CALL)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    for text in directives:
        assert text not in blank, f"a blank tick painted {text!r} mid-game: {blank}"
        assert text in loading, f"the loading screen lost its coaching: {loading}"
    assert coach["objective"] in blank, blank
