"""S144-U-1009: a definite LCU ``Reconnect`` is not the end of the game.

tests/snapshot_panels/test_reconnect_is_still_the_game_s144u1009.py

``Reconnect`` means the match is still running while the client is out of it.
The overlay phase, the B4 gate and every server-side in-game set count it; Active
Match did not. Its CALL pane read "no in-game session - waiting for next game"
and the operator's item overrides were dropped, even on a tick whose live feed
still answered, and a TFT board with the client up left the panes.

Fix: live_directive_gate.js liveMatchPhase reads ``Reconnect`` as the match while
the feed answers or is bridged; active_match.js amStickyPhase's caller does the
same for TFT while the server sees the TFT client; past that the pane says it is
reconnecting and the overrides stay until the game ends.

Synthetic values only (RM-906).
"""

from __future__ import annotations

import copy

import pytest

from tests.snapshot_panels.test_live_feed_and_phase_drop_together_s144u1007 import (
    _PIN,
    _PINS,
    _SUB,
)
from tests.snapshot_panels.test_live_feed_stall_holds_the_game_s144u1005 import (
    _CALL,
    _open,
    _row,
    _serve,
    _wait_call,
)
from tests.snapshot_panels.test_live_feed_stall_keeps_the_panels_s144u1006 import (
    _SHIFT,
    _live_row,
)
from tests.snapshot_panels.test_tft_game_start_screen_read_status_s144u808 import _ROW4
from tests.snapshot_panels.test_tft_none_block_coach_values_s144u812 import (
    _producer_none_block,
)

_RECONNECTING = "reconnecting - no in-game prompts yet"


def _phase(data: dict, phase: str) -> dict:
    data["lcu"] = dict(data.get("lcu") or {}, phase=phase)
    return data


def _read(page) -> tuple:
    return page.evaluate(_CALL), page.evaluate(_SUB), page.evaluate(_PINS)


@pytest.mark.parametrize("path", ["/#active-match", "/?overlay=1#active-match"], ids=["dashboard", "overlay"])
def test_reconnect_keeps_the_call_then_says_reconnecting(mock_server, pw_browser, path):
    ctx, page, errors = _open(pw_browser, mock_server, _live_row("5/2/7"), path)
    try:
        page.evaluate(_SHIFT)
        _wait_call(page, _row("sr.json", "sr", "5/2/7")["coach"]["objective"])
        page.evaluate(_PIN)
        live = _read(page)
        _serve(page, mock_server, _phase(_live_row("5/2/8"), "Reconnect"))
        feed_up = _read(page)
        _serve(page, mock_server, _phase(_live_row("5/2/9", live=False), "Reconnect"))
        one_drop = _read(page)
        page.evaluate("window.__shift = 60000")
        _serve(page, mock_server, _phase(_live_row("6/2/9", live=False), "Reconnect"))
        out = _read(page)
        mock_server._store["data"] = _phase(_live_row("7/2/9", live=False), "EndOfGame")
        _wait_call(page, "no in-game session")
        ended = page.evaluate(_PINS)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    assert live[2] is True, "premise: the override is set"
    assert feed_up == live, f"Reconnect with the feed up ended the game: {live} -> {feed_up}"
    assert one_drop == live, f"one dropped tick in Reconnect changed the pane: {live} -> {one_drop}"
    assert _RECONNECTING in out[0], out
    assert "no in-game session" not in out[0], out
    assert out[1] == "SR - Reconnecting to the game - waiting for in-game data", out
    assert out[2] is True, "Reconnect dropped the operator's item overrides"
    assert ended is False, "the end of the game drops the overrides"


def _tft(kda: str, phase: str, *, client: bool = True) -> dict:
    data = copy.deepcopy(_ROW4)
    data["coach"]["kda"] = kda
    if not client:
        data["coach"]["tft_live"] = _producer_none_block()
        data["liveclient"] = {}
    return _phase(data, phase)


def test_a_tft_reconnect_keeps_the_board_only_while_the_client_is_up(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, _tft("1/0/0", "InProgress"), "/#active-match")
    try:
        _wait_call(page, "TFT LIVE DATA")
        page.evaluate(_PIN)
        live = _read(page)
        _serve(page, mock_server, _tft("2/0/0", "Reconnect"))
        up = _read(page)
        _serve(page, mock_server, _tft("3/0/0", "Reconnect", client=False))
        gone = _read(page)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    assert up == live, f"Reconnect with the client up left the TFT panes: {live} -> {up}"
    assert _RECONNECTING in gone[0], gone
    assert gone[1] == "TFT - Reconnecting to the game - waiting for in-game data", gone
    assert gone[2] is True, "Reconnect dropped the operator's item overrides"
