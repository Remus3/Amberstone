"""S144-U-1010: a blank LCU read mid-TFT never takes the board and lobby away.

tests/snapshot_panels/test_tft_round_file_rides_out_lcu_blink_s144u1010.py

The TFT client answers nothing on :2999, so the server builds the TFT live block
only while the LCU snapshot says a TFT match is running. A snapshot over 5 s old
is dropped (dashboard/_liveclient.py lcu_summary), and that tick is served with
liveclient {} and the raw coach file. The dashboard then said "Units appear after
the TFT client writes its first round" at stage 3-5 and dropped the placement;
the overlay lost its lobby panel and ran its clock back.

Fix: live_directive_gate.js holdTftRound answers the row with the last round file
for at most 15 s, inside the same match.

The blink row is built by the server's own producers. Synthetic ids (RM-906).
"""

from __future__ import annotations

import copy
import json

import pytest

from dashboard import _state_builder
from tests.snapshot_panels.test_live_feed_stall_holds_the_game_s144u1005 import (
    _FIX,
    _open,
    _serve,
)
from tests.snapshot_panels.test_tft_none_block_coach_values_s144u812 import (
    _producer_none_block,
)

_TEXT = "(id) => (document.getElementById(id)?.innerText || '').trim()"
_DASH_IDS = ("am-sub", "am-call-body", "am-build-body", "am-map-body")
_OVERLAY_IDS = ("ovt-hud", "ovt-board", "ovt-lobby")
# Every drawn element with an id: its box, by id.
_BOXES = """() => {
  const out = {};
  for (const e of document.querySelectorAll('[id]')) {
    const r = e.getBoundingClientRect();
    if (r.width && r.height && getComputedStyle(e).visibility !== 'hidden') {
      out[e.id] = [r.x, r.y, r.width, r.height].map(Math.round);
    }
  }
  delete out['kda'];
  return out;
}"""


def _live(kda: str) -> dict:
    data = json.loads((_FIX / "tft.json").read_text(encoding="utf-8"))
    data["coach"]["kda"] = kda  # the row's marker, painted by the header
    return data


def _blink(kda: str, phase: str = "") -> dict:
    """Build the row served when the LCU snapshot is gone: raw coach file, no live block."""
    data = _live(kda)
    for _, key in _state_builder._TFT_STANDALONE_COACH_FILL:
        if key not in ("health", "game_time_s", "board_str"):  # the engine's own keys
            data["coach"].pop(key, None)
    data["coach"]["tft_live"] = _producer_none_block()
    data["liveclient"] = {}
    data["lcu"] = {"phase": phase} if phase else {}
    return data


def _texts(page, ids) -> dict:
    return {i: page.evaluate(_TEXT, i) for i in ids}


def test_fill_keys_match_the_server():
    """The client list is the server's fill list, so a new key cannot be missed."""
    src = (_FIX.parents[2] / "web/js/lib/live_directive_gate.js").read_text(encoding="utf-8")
    block = src.split("const TFT_ROUND_KEYS = Object.freeze([", 1)[1].split("]", 1)[0]
    client = {k.strip().strip('"') for k in block.split(",") if k.strip()}
    assert client == {dst for _, dst in _state_builder._TFT_STANDALONE_COACH_FILL}


@pytest.mark.parametrize(
    ("path", "ids"),
    [("/#active-match", _DASH_IDS), ("/?overlay=1#active-match", _OVERLAY_IDS)],
    ids=["dashboard", "overlay"],
)
def test_a_blank_lcu_read_keeps_the_round_file_on_screen(mock_server, pw_browser, path, ids):
    ctx, page, errors = _open(pw_browser, mock_server, _live("1/1/1"), path)
    try:
        _serve(page, mock_server, _live("1/1/2"))
        before, boxes = _texts(page, ids), page.evaluate(_BOXES)
        _serve(page, mock_server, _blink("1/1/3"))
        after, boxes_after = _texts(page, ids), page.evaluate(_BOXES)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    assert all(before.values()), f"premise: every pane is painted: {before}"
    assert "17:27" in " ".join(before.values()), "premise: the as-of clock is on screen"
    assert after == before
    assert boxes_after == boxes


def test_the_end_of_the_match_still_takes_it_away(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, _live("1/1/1"), "/?overlay=1#active-match")
    try:
        _serve(page, mock_server, _live("1/1/2"))
        assert page.evaluate(_TEXT, "ovt-lobby")
        _serve(page, mock_server, _blink("1/1/3", phase="EndOfGame"))
        ended = page.evaluate("() => document.getElementById('ovt-lobby').hidden")
        _serve(page, mock_server, copy.deepcopy(_blink("1/1/4")))
        after = page.evaluate("() => document.getElementById('ovt-lobby').hidden")
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    assert ended is True
    assert after is True, "a blink after the match brought the old lobby back"
