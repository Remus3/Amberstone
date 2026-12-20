"""S144-U-1006: a dropped live-feed tick never blinks the panels that read it.

tests/snapshot_panels/test_live_feed_stall_keeps_the_panels_s144u1006.py

/api/state serves ``liveclient: {}`` for one failed relay poll as well as for a
frame over 5 s old (dashboard/_liveclient.py liveclient_summary, ``snap.data is
None or snap.age_s > 5``; core/liveclient_cache.py _fetch_once). Measured on
HEAD in headless Chromium, one live tick then one empty one, LCU InProgress:
- dashboard: the DS MATCHUP card (365 px) and the item value bar went away, so
  everything under the card jumped up 374 px, and back on the next live tick;
- overlay: the stats panel, NEXT BUY and the objective timers left the field.

The fix is web/js/lib/live_directive_gate.js liveFeedBlock: the last block is
kept for FEED_HOLD_MS inside the same match. Its limits are pinned by
web/js/lib/live_feed_block_hold.test.mjs.

Synthetic values only (RM-906).
"""

from __future__ import annotations

import copy

import pytest

from tests.snapshot_panels.test_live_feed_stall_holds_the_game_s144u1005 import (
    _LIVE,
    _TICK_MS,
    _open,
    _row,
    _serve,
)
from itertools import starmap

_POS = ("TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY")
_ALLIES = ("Ornn", "Viego", "Orianna", "Jinx", "Thresh")
_ENEMIES = ("Garen", "LeeSin", "Ahri", "Caitlyn", "Leona")


def _player(i: int, name: str) -> dict:
    ally = i < 5
    return {
        "championName": name,
        "team": "ORDER" if ally else "CHAOS",
        "summonerName": f"Player {i}",
        "position": _POS[i % 5],
        "isDead": False,
        "level": 13,
        "items": [{"itemID": 3031 if ally else 3071, "displayName": "item", "count": 1, "slot": 0}],
        "scores": {"kills": 1, "deaths": 1, "assists": 1, "creepScore": 100},
    }


# The liveclient_summary() shape, for the keys the panels under test read.
_BLOCK = {
    **_LIVE,
    "champion": "Jinx",
    "game_mode": "CLASSIC",
    "kill_participation_pct": "58%",
    "owned_items": ["Infinity Edge"],
    "owned_item_ids": [3031],
    "sr_items": [
        {"name": "Infinity Edge", "owned": True},
        {"name": "Phantom Dancer", "owned": False, "next": True},
    ],
    "objective_events": [{"name": "dragon", "t": 1000.0, "stolen": False}],
    "allPlayers": list(starmap(_player, enumerate(_ALLIES + _ENEMIES))),
    "activePlayer": {"summonerName": "Player 3"},
    "players": [
        {
            "position": _POS[i % 5],
            "team": "ORDER" if i < 5 else "CHAOS",
            "creep_score": 100,
            "is_active": i == 3,
        }
        for i in range(10)
    ],
}

# A shift for Date.now(), so the bound is tested without waiting it out.
_SHIFT = "(() => { const now = Date.now.bind(Date); Date.now = () => now() + (window.__shift || 0); })()"

_BOXES = """(ids) => {
  const out = {};
  for (const id of ids) {
    const el = document.getElementById(id);
    const r = el ? el.getBoundingClientRect() : null;
    out[id] = r && r.width && r.height
      ? [Math.round(r.x), Math.round(r.y + scrollY), Math.round(r.width),
         Math.round(r.height), el.textContent.replace(/\\s+/g, ' ').trim()]
      : null;
  }
  return out;
}"""

_DASHBOARD = ("csv-sugg-ds-matchup", "gold-diff", "csv-sugg-ds-combo", "csv-ds-knobs")
_OVERLAY = ("am-statspanel", "am-next-buy", "am-obj-gauges")


def _live_row(kda: str, *, live: bool = True, phase: str = "InProgress") -> dict:
    data = _row("sr.json", "sr", kda, phase=phase, live=live)
    if live:
        data["liveclient"] = copy.deepcopy(_BLOCK)
    return data


@pytest.mark.parametrize(
    ("path", "ids"),
    [("/#active-match", _DASHBOARD), ("/?overlay=1#active-match", _OVERLAY)],
    ids=["dashboard", "overlay"],
)
def test_one_empty_tick_moves_nothing_and_the_hold_ends(mock_server, pw_browser, path, ids):
    ctx, page, errors = _open(pw_browser, mock_server, _live_row("5/2/7"), path)
    try:
        page.evaluate(_SHIFT)
        page.wait_for_function(
            "(ids) => ids.every((id) => (document.getElementById(id)?.getBoundingClientRect().height || 0) > 0)",
            arg=list(ids),
            timeout=_TICK_MS,
        )
        # A second live tick: the boxes have settled, so a change is the stall's.
        _serve(page, mock_server, _live_row("5/2/8"))
        live = page.evaluate(_BOXES, list(ids))
        _serve(page, mock_server, _live_row("5/2/9", live=False))
        stalled = page.evaluate(_BOXES, list(ids))
        # The bound: a feed that stays away does not leave old numbers up.
        page.evaluate("window.__shift = 60000")
        _serve(page, mock_server, _live_row("6/2/9", live=False))
        expired = page.evaluate(_BOXES, list(ids))
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    assert all(live.values()), f"premise: every panel is drawn on a live tick: {live}"
    assert stalled == live, f"one empty tick changed the panels: {live} -> {stalled}"
    assert expired[ids[0]] is None, f"the hold never ended: {expired[ids[0]]}"


def test_the_next_match_never_shows_the_last_ones_panels(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, _live_row("5/2/7"), "/?overlay=1#active-match")
    try:
        page.wait_for_function(
            "() => document.getElementById('am-statspanel').getBoundingClientRect().height > 0",
            timeout=_TICK_MS,
        )
        _serve(page, mock_server, _live_row("0/0/0", live=False, phase="GameStart"))
        _serve(page, mock_server, _live_row("0/0/1", live=False))
        loading = page.evaluate(_BOXES, list(_OVERLAY))
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    assert not any(loading.values()), f"the loading screen kept the last match's panels: {loading}"
