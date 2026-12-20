"""S144-U-980: the STATS grid values are written only when their words change.

tests/snapshot_panels/test_stats_setv_write_once_s144u980.py

Measured in s144 uiux cycle 914's MutationObserver census (headless
Chromium, a whole-page observer, 6 s per route, ?ui_mock=1 Active Match in
every mode) and re-measured here: web/js/panels/right_now.js renderStats
runs on every state tick (main.js onState, the 2 s /api/state poll and the
SSE stream), and its shared setter

    const setv = (id, v) => { ... e.textContent = v ... };

set the textContent of all 90 #st-* value spans on every tick, so each
span swapped its text node for one carrying the same words - about 90 DOM
mutation records per tick for every observer on the page, and a style /
layout invalidation of the STATS grid, for words that did not change. Same
write-once family as S144-U-975 / S144-U-976 / S144-U-978 / S144-U-979.

The contract pinned here, over a 9 s window per route (at least one
/api/state tick read in it, else the test fails as unmeasured) with a state that
does not move:

- no text swap inside a .stats-group carries the same words;
- the grid's words and its visible rows are the same at the end as at the
  start (the write-once gate changes no rendered output);
- positive control (the witness the grid still follows the feed): when two
  stat values move (CS @ 10 and kill participation), exactly those two
  spans repaint to the new words, and a row whose value turns empty hides.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_FIXTURE = Path(__file__).parent / "fixtures" / "sr.json"

_ROUTES = {
    "aram": "/?ui_mock=1&mode=aram#active-match",
    "arena": "/?ui_mock=1&mode=arena#active-match",
    "sr": "/?ui_mock=1&mode=sr#active-match",
}

# A few STATS producers carrying values (the shapes core/aftergame_summary.py
# reads: kill participation and CS @ 10 as bare integers); every other row
# stays on the "-" sentinel, which is the common live case.
_STATS = {
    "cs_at_10": 78,
    "kill_participation_pct": 65,
    "time_dead_summary": "28s dead",
    "time_alive_pct": "96%",
    "xp_to_next": 120,
}

_WATCH = """() => {
  const st = window.__u980 = {swaps: 0, same: 0, ids: {}, samples: []};
  new MutationObserver((recs) => {
    for (const r of recs) {
      if (r.type !== 'childList') continue;
      const t = r.target;
      if (!(t instanceof Element) || !t.closest('.stats-group')) continue;
      const rm = [...r.removedNodes].map((n) => n.textContent).join('');
      const ad = [...r.addedNodes].map((n) => n.textContent).join('');
      st.swaps++;
      st.ids[t.id || t.className] = ad;
      if (rm === ad) {
        st.same++;
        if (st.samples.length < 6) st.samples.push((t.id || t.className) + ' ' + JSON.stringify(ad));
      }
    }
  }).observe(document.body, {subtree: true, childList: true, characterData: true});
}"""

# Tick witness: count the /api/state answers the page reads, so a still
# window that saw no state tick at all fails instead of passing empty.
_POLLS = """(() => {
  const f = window.fetch;
  window.__u980_polls = 0;
  window.fetch = function (u, ...rest) {
    const s = typeof u === 'string' ? u : (u && u.url) || '';
    if (s.split('?')[0].endsWith('/api/state')) window.__u980_polls++;
    return f.call(this, u, ...rest);
  };
})();"""

_GRID = """() => [...document.querySelectorAll('.stats-group .stats-row')].map((r) => {
  const v = r.querySelector('.stats-val');
  return (v ? v.id : '') + '|' + (v ? v.textContent : '') + '|' + (r.style.display || 'shown');
})"""


def _state() -> dict:
    data = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    data["coach"].update(copy.deepcopy(_STATS))
    return data


def _open(pw_browser, mock_server, route: str, data: dict):
    mock_server._store["data"] = data
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_POLLS)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + _ROUTES[route], wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "(document.getElementById('st-cs-at-10') || {}).textContent === '78'",
        timeout=10_000,
    )
    page.wait_for_timeout(1000)
    return ctx, page, errors


@pytest.mark.parametrize("route", sorted(_ROUTES))
def test_stats_grid_writes_only_changes(route, mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, route, _state())
    try:
        start = page.evaluate(_GRID)
        page.evaluate(_WATCH)
        polls0 = page.evaluate("window.__u980_polls")
        page.wait_for_timeout(9000)
        polls = page.evaluate("window.__u980_polls") - polls0
        seen = page.evaluate("window.__u980")
        end = page.evaluate(_GRID)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [{route}]: {errors[:3]}"
    assert polls >= 1, f"[{route}] no /api/state tick in the window, so nothing was measured"
    assert len(start) >= 80, f"[{route}] the STATS grid did not render: {len(start)} rows"
    assert start == end, f"[{route}] the STATS grid moved on a still state"
    assert seen["same"] == 0, (
        f"[{route}] {seen['same']} of {seen['swaps']} STATS text swaps carried the same words: {seen['samples']}"
    )


def test_stats_grid_still_follows_a_moving_feed(mock_server, pw_browser):
    """Positive control: two moved values repaint, an emptied row hides."""
    data = _state()
    ctx, page, errors = _open(pw_browser, mock_server, "sr", data)
    try:
        assert page.evaluate("document.getElementById('st-time-dead').closest('.stats-row').style.display") != "none"
        page.evaluate(_WATCH)
        moved = copy.deepcopy(data)
        moved["coach"]["cs_at_10"] = 81
        moved["coach"]["kill_participation_pct"] = 66
        moved["coach"]["time_dead_summary"] = ""
        moved["coach"]["time_alive_pct"] = ""
        mock_server._store["data"] = moved
        page.wait_for_function(
            "(document.getElementById('st-cs-at-10') || {}).textContent === '81'",
            timeout=10_000,
        )
        page.wait_for_timeout(2500)
        seen = page.evaluate("window.__u980")
        out = page.evaluate(
            """() => ({
              cs: document.getElementById('st-cs-at-10').textContent,
              kp: document.getElementById('st-kp').textContent,
              dead: document.getElementById('st-time-dead').textContent,
              deadRow: document.getElementById('st-time-dead').closest('.stats-row').style.display})"""
        )
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    assert out == {"cs": "81", "kp": "66", "dead": "-", "deadRow": "none"}, out
    assert seen["same"] == 0, f"same-words STATS swaps: {seen}"
    assert set(seen["ids"]) == {"st-cs-at-10", "st-kp", "st-time-dead"}, seen["ids"]
