"""S144-U-983: the header row-1 pills are written only when their words or band change.

tests/snapshot_panels/test_header_pills_write_once_s144u983.py

web/js/main.js renderHeader and web/js/panels/map_state.js renderZonePill
run on every state tick (main.js onState: the 2 s /api/state poll and the
SSE stream). On every tick, with nothing changed, they:

- set the textContent of #game-time-val, #lvl-val, #cs-val, #kda and
  #win-pct-val with the same words (a textContent write swaps the text node
  even for the same words);
- wrote #cs-val TWICE per tick past minute one (the bare count "72" first,
  then "72 . 13.1/m"), so the CS value flipped through the bare count inside
  every render;
- re-assigned the className of #cs-pill and #win-pill, re-ran
  classList.remove / add on #vis-pill, #kda and #win-pill, and, with no
  positions in the feed, re-set #zone-pill's className and #zone-label's
  "-" placeholder (each one a class attribute mutation or a text swap);
- outside the Active Match view, re-added .hidden to the in-game pills and
  re-blanked #game-time-val.

(#lvl-pill / #lvl-val have no node in web/index.html; their writes are
guarded the same way but there is nothing to watch.)

Every swap is a MutationObserver delivery into header_pill_say.js
(wirePillSpeech re-derives the spoken line per tick) and a dropped text
selection; the zone pill is an aria-live region. Same write-once family as
S144-U-975 .. S144-U-981.

The contract pinned here, over a 7 s window per route (at least one
/api/state tick read in it, else the test fails as unmeasured) with a state
that does not move:

- no text node is swapped and no class attribute is written inside the
  watched pills at all;
- the painted words and classes are the same at the end as at the start
  (the write-once gate changes no rendered output);
- positive control: a moved win chance and CS repaint exactly those values
  once each (the CS value straight to its final "N . x/m" words, never
  through the bare count), and the win pill's band class once.

Synthetic values only (RM-906).
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_FIXTURES = Path(__file__).parent / "fixtures"

# route -> (fixture, url)
_ROUTES = {
    "aram": ("aram", "/?ui_mock=1&mode=aram#active-match"),
    "arena": ("arena", "/?ui_mock=1&mode=arena#active-match"),
    "sr": ("sr", "/?ui_mock=1&mode=sr#active-match"),
    "tft": ("tft", "/?ui_mock=1&mode=tft#active-match"),
    # Outside the Active Match view: the hide-the-lot path.
    "sr-home": ("sr", "/?ui_mock=1&mode=sr#home"),
}

_PILLS = ("vis-pill", "cs-pill", "kda", "win-pill", "zone-pill", "game-time")

_WATCH = """() => {
  const st = window.__u983 = {swaps: 0, keys: {}, samples: []};
  const ids = ['vis-pill', 'cs-pill', 'kda', 'win-pill', 'zone-pill', 'game-time'];
  const obs = new MutationObserver((recs) => {
    for (const r of recs) {
      const t = r.target instanceof Element ? r.target : r.target.parentElement;
      let what;
      if (r.type === 'attributes') {
        what = t.getAttribute('class');
      } else {
        what = [...r.addedNodes].map((n) => n.textContent).join('');
      }
      const key = (t.id || t.className) + ':' + (r.type === 'attributes' ? 'class' : 'text');
      st.swaps++;
      (st.keys[key] = st.keys[key] || []).push(what);
      if (st.samples.length < 10) st.samples.push(key + ' -> ' + JSON.stringify(what));
    }
  });
  for (const i of ids) {
    const n = document.getElementById(i);
    if (n) obs.observe(n, {subtree: true, childList: true, characterData: true,
                           attributes: true, attributeFilter: ['class']});
  }
}"""

# Tick witness: count the /api/state answers the page reads, so a still
# window that saw no state tick at all fails instead of passing empty.
_POLLS = """(() => {
  const f = window.fetch;
  window.__u983_polls = 0;
  window.fetch = function (u, ...rest) {
    const s = typeof u === 'string' ? u : (u && u.url) || '';
    if (s.split('?')[0].endsWith('/api/state')) window.__u983_polls++;
    return f.call(this, u, ...rest);
  };
})();"""

_PAINT = """() => {
  const ids = ['vis-pill', 'cs-pill', 'kda', 'win-pill', 'zone-pill', 'game-time'];
  const out = {};
  for (const i of ids) {
    const n = document.getElementById(i);
    out[i] = n ? [n.className, n.textContent.replace(/\\s+/g, ' ').trim()] : null;
  }
  return out;
}"""


def _state(name: str) -> dict:
    return json.loads((_FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def _open(pw_browser, mock_server, url: str, data: dict):
    mock_server._store["data"] = data
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_POLLS)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + url, wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function("window.__u983_polls >= 2", timeout=15_000)
    page.wait_for_timeout(1500)
    return ctx, page, errors


@pytest.mark.parametrize("route", sorted(_ROUTES))
def test_header_pills_write_only_changes(route, mock_server, pw_browser):
    fixture, url = _ROUTES[route]
    ctx, page, errors = _open(pw_browser, mock_server, url, _state(fixture))
    try:
        start = page.evaluate(_PAINT)
        page.evaluate(_WATCH)
        polls0 = page.evaluate("window.__u983_polls")
        page.wait_for_timeout(7000)
        polls = page.evaluate("window.__u983_polls") - polls0
        seen = page.evaluate("window.__u983")
        end = page.evaluate(_PAINT)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [{route}]: {errors[:3]}"
    assert polls >= 1, f"[{route}] no /api/state tick in the window, so nothing was measured"
    assert all(start[i] is not None for i in _PILLS), f"[{route}] a pill is missing: {start}"
    if route != "sr-home":
        assert "Game clock" in start["game-time"][1], f"[{route}] the clock did not render: {start}"
    assert start == end, f"[{route}] the header pills moved on a still state: {start} -> {end}"
    assert seen["swaps"] == 0, f"[{route}] {seen['swaps']} pill writes on a still state: {seen['samples']}"


def test_header_pills_still_follow_a_moving_feed(mock_server, pw_browser):
    """Positive control: a moved win chance and CS repaint those values once."""
    data = _state("sr")
    ctx, page, errors = _open(pw_browser, mock_server, _ROUTES["sr"][1], data)
    try:
        before = page.evaluate(_PAINT)
        page.evaluate(_WATCH)
        moved = copy.deepcopy(data)
        moved["coach"]["win_pct"] = 72
        moved["coach"]["cs"] = 90
        mock_server._store["data"] = moved
        page.wait_for_function(
            "(document.getElementById('win-pct-val') || {}).textContent === '72%'",
            timeout=10_000,
        )
        page.wait_for_timeout(4500)
        seen = page.evaluate("window.__u983")
        out = page.evaluate(_PAINT)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    assert before["win-pill"][0] == "win-pill win-lead", before
    assert out["win-pill"][0] == "win-pill win-strong", out
    assert out["cs-pill"][0] == before["cs-pill"][0] == "cs-pill cs-excellent", (before, out)
    want_cs = "90 \u00b7 16.4/m"
    want = {
        "win-pct-val:text": ["72%"],
        "win-pill:class": ["win-pill win-strong"],
        "cs-val:text": [want_cs],
    }
    got = {k: v for k, v in seen["keys"].items() if not k.startswith("pill-sr")}
    assert got == want, seen
    # The spoken lines followed the paint (header_pill_say.js observer).
    sr = {k: v for k, v in seen["keys"].items() if k.startswith("pill-sr")}
    assert sr == {"pill-sr:text": ["Win chance 72 percent", "Creep score 90, 16.4 per minute"]}, sr
