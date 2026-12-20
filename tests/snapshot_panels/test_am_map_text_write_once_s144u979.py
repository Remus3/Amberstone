"""S144-U-979: the Active Match map text (status line + enemy roster) is written only when it changes.

tests/snapshot_panels/test_am_map_text_write_once_s144u979.py

Measured in s144 uiux cycle 914 (headless Chromium, a MutationObserver over
the whole page, 6 s per route, ?ui_mock=1 Arena / Arena live / ARAM /
Mayhem / Brawl Active Match): web/js/panels/active_match.js
_amUpdateMapText runs on every 500 ms vision tick (_AM_TICK_MS, a fresh
answer or the cached one) and

- set #am-map-status textContent on every tick, so the status line swapped
  its text node twice a second although its words ("12:34 - 1 on bridge -
  1 dead") change only when the vision clock or a count moves - 16 of 16
  swaps in 6 s carried the same words on the Arena route;
- rebuilt the whole #am-map-roster (replaceChildren of a fresh fragment) on
  every tick, so every enemy row, name, level and state span was thrown
  away and re-made twice a second with the same words and state.

Each is a DOM mutation record for every observer on the page and a style /
layout invalidation of the map pane, for text that did not change. Same
write-once family as S144-U-975 / S144-U-976 / S144-U-978.

The contract pinned here, over a 3 s window per route with a vision answer
that does not move:

- no text swap on #am-map-status carries the same words;
- the roster is not rebuilt at all (no childList record on #am-map-roster
  or inside it) while its rows' words and states hold;
- positive control (the witness the text still follows the feed): when the
  answer moves (clock, a respawn countdown, an enemy's zone) the status
  line and the roster repaint to the new words within the window, once
  each per change, and the row nodes are the new rows.
"""

from __future__ import annotations

import copy
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_ROUTES = {
    "aram": "/?ui_mock=1&mode=aram#active-match",
    "arena": "/?ui_mock=1&mode=arena#active-match",
    "sr": "/?ui_mock=1&mode=sr#active-match",
}

# Synthetic vision answer (champion names only, no player ids), shaped like
# the /api/vision-state answer test_active_match_view.py pins.
_VS = {
    "t_now": 0,
    "game_time": 754.2,
    "game_mode": "KIWI",
    "active_team": "ORDER",
    "enemies": {
        "Viktor": {
            "champion": "Viktor",
            "summoner_name": "x",
            "team": "CHAOS",
            "level": 14,
            "is_dead": False,
            "respawn_in_s": None,
            "visible": True,
            "missing_for_s": None,
            "last_seen_pos": None,
            "last_seen_t": 754.0,
            "last_seen_zone": "on_bridge",
        },
        "Jinx": {
            "champion": "Jinx",
            "summoner_name": "y",
            "team": "CHAOS",
            "level": 13,
            "is_dead": True,
            "respawn_in_s": 21.4,
            "visible": False,
            "missing_for_s": None,
            "last_seen_pos": None,
            "last_seen_t": 700.0,
            "last_seen_zone": "on_bridge",
        },
    },
    "summary": {"visible_count": 1, "missing_count": 0, "dead_count": 1, "total": 2},
}

_WATCH = """() => {
  const st = window.__u979 = {statusSwaps: 0, sameStatus: 0, rosterRecs: 0,
    statusWords: [], samples: []};
  const status = document.getElementById('am-map-status');
  const roster = document.getElementById('am-map-roster');
  new MutationObserver((recs) => {
    for (const r of recs) {
      if (r.type !== 'childList') continue;
      if (r.target === status) {
        const rm = [...r.removedNodes].map((n) => n.textContent).join('');
        const ad = [...r.addedNodes].map((n) => n.textContent).join('');
        st.statusSwaps++;
        st.statusWords.push(ad);
        if (rm === ad) {
          st.sameStatus++;
          if (st.samples.length < 6) st.samples.push('status ' + JSON.stringify(ad));
        }
      } else if (roster && roster.contains(r.target)) {
        st.rosterRecs++;
        if (st.samples.length < 6) st.samples.push('roster ' + r.target.className);
      }
    }
  }).observe(document.body, {subtree: true, childList: true});
}"""


def _open(pw_browser, mock_server, route: str, answer: dict):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    calls = [0]

    def _answer(r):
        # t_now advances per answer, so the feed never reads as stalled
        # (_AM_MAP_STALE_S); the words only move when the test moves them.
        calls[0] += 1
        vs = dict(answer["vs"], t_now=calls[0])
        r.fulfill(status=200, content_type="application/json", body=json.dumps(vs))

    page.route("**/api/vision-state*", _answer)
    page.goto(mock_server.url + _ROUTES[route], wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "document.querySelectorAll('#am-map-roster .am-mr-row').length === 2"
        " && (document.getElementById('am-map-status').textContent || '')"
        ".indexOf('12:34') >= 0",
        timeout=10_000,
    )
    page.wait_for_timeout(1000)
    return ctx, page, errors


def _text(page) -> dict:
    return page.evaluate(
        """() => ({
          status: document.getElementById('am-map-status').textContent,
          rows: [...document.querySelectorAll('#am-map-roster .am-mr-row')]
            .map((r) => r.dataset.state + '|' + r.textContent)})"""
    )


@pytest.mark.parametrize("route", sorted(_ROUTES))
def test_map_text_writes_only_changes(route, mock_server, pw_browser):
    answer = {"vs": copy.deepcopy(_VS)}
    ctx, page, errors = _open(pw_browser, mock_server, route, answer)
    try:
        start = _text(page)
        page.evaluate(_WATCH)
        page.wait_for_timeout(3000)
        seen = page.evaluate("window.__u979")
        end = _text(page)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [{route}]: {errors[:3]}"
    assert start == end, f"[{route}] the map text moved on a still answer: {start} -> {end}"
    assert seen["sameStatus"] == 0, (
        f"[{route}] {seen['sameStatus']} of {seen['statusSwaps']} #am-map-status"
        f" text swaps carried the same words: {seen['samples']}"
    )
    assert seen["rosterRecs"] == 0, (
        f"[{route}] the enemy roster was rebuilt {seen['rosterRecs']} times with the same rows: {seen['samples']}"
    )


def test_map_text_still_follows_a_moving_feed(mock_server, pw_browser):
    """Positive control: a moved answer repaints the line and the rows."""
    answer = {"vs": copy.deepcopy(_VS)}
    ctx, page, errors = _open(pw_browser, mock_server, "aram", answer)
    try:
        page.evaluate(_WATCH)
        first_row = page.evaluate("() => document.querySelector('#am-map-roster .am-mr-row')")
        assert first_row is not None
        page.evaluate("window.__u979_old = document.querySelector('#am-map-roster .am-mr-row')")
        moved = copy.deepcopy(_VS)
        moved["game_time"] = 760.2
        moved["enemies"]["Jinx"]["respawn_in_s"] = 15.2
        answer["vs"] = moved
        page.wait_for_function(
            "(document.getElementById('am-map-status').textContent || '').indexOf('12:40') >= 0",
            timeout=5_000,
        )
        page.wait_for_timeout(1500)
        seen = page.evaluate("window.__u979")
        end = _text(page)
        replaced = page.evaluate("() => !document.getElementById('am-map-roster').contains(window.__u979_old)")
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    assert "12:40" in end["status"] and "1 on bridge - 1 dead" in end["status"], end
    assert any("DEAD 16s" in r for r in end["rows"]), end
    assert any(r.startswith("ok|") and "on bridge" in r for r in end["rows"]), end
    assert seen["statusSwaps"] >= 1, f"the status line did not repaint: {seen}"
    assert seen["sameStatus"] == 0, f"same-words status swaps: {seen}"
    assert seen["rosterRecs"] >= 1 and replaced, f"the roster did not repaint: {seen}"
