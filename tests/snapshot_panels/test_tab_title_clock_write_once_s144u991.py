"""S144-U-991: the browser tab title names the header's clock, and is
written only when its words change.

tests/snapshot_panels/test_tab_title_clock_write_once_s144u991.py

web/js/main.js renderHeader ends by authoring document.title as
"RC . <champion> . <MODE> . <time>". Two defects, measured on HEAD before the
fix:

- THE CLOCK. The header pill #game-time-val reads the live feed's seconds
  first, the coach's seconds second, the coach's "M:SS" string last
  (S144-U-726, active_match.js amGameClockSeconds), but the title read only
  the coach's raw p.game_time string. A coach that writes only game_time_s
  (the SR and Arena rows, fixtures/sr.json and arena_served.json) left the
  title with NO clock beside a header that showed one; an ARAM row whose
  live summary had moved past the coach's last write named the coach's
  older time in the tab and the live time in the header, on one page.
- THE WRITES. document.title was assigned on every /api/state tick, and
  each assignment replaces the <title> text node even when the words are
  the same (HTML "string replace all"), so a still feed took one <title>
  write per tick.

The contract pinned here:

- the title's clock is the header pill's own words, in SR (game_time_s
  only), Arena (game_time_s plus a newer live summary) and ARAM (a coach
  "M:SS" string behind a newer live summary);
- over a 7 s window with a still feed (at least one tick read in it, else
  the test fails as unmeasured) the <title> element takes no write;
- positive control: a moved live clock rewrites the title to the new words.

Synthetic values only (RM-906).
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_FIX = Path(__file__).parent / "fixtures"
_DOT = " \u00b7 "

_POLLS = """(() => {
  const f = window.fetch;
  window.__u991_polls = 0;
  window.fetch = function (u, ...rest) {
    const s = typeof u === 'string' ? u : (u && u.url) || '';
    if (s.split('?')[0].endsWith('/api/state')) window.__u991_polls++;
    return f.call(this, u, ...rest);
  };
})();"""

# Count writes into <title> (its text node swaps); records are buffered in
# the callback, as S144-U-984 measured a no-op callback drops them.
_WATCH = """() => {
  const t = document.querySelector('head > title');
  const st = window.__u991 = {writes: 0, seen: []};
  const obs = new MutationObserver((recs) => {
    for (const r of recs) {
      st.writes++;
      if (st.seen.length < 8) st.seen.push(document.title);
    }
  });
  obs.observe(t, {subtree: true, childList: true, characterData: true});
  window.__u991_obs = obs;
}"""

_READ = """() => ({
  title: document.title,
  clock: (document.getElementById('game-time-val') || {}).textContent.trim(),
})"""


def _load(name: str) -> dict:
    return json.loads((_FIX / name).read_text(encoding="utf-8"))


def _open(pw_browser, mock_server, data: dict, mode: str):
    mock_server._store["data"] = data
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_POLLS)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + "/#active-match", wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        f"document.body.dataset.mode === '{mode}'"
        " && (document.getElementById('game-time-val')?.textContent || '').trim() !== ''"
        " && window.__u991_polls >= 2",
        timeout=15_000,
    )
    base = page.evaluate("window.__u991_polls")
    page.wait_for_function(f"window.__u991_polls >= {base + 1}", timeout=15_000)
    page.wait_for_timeout(400)
    return ctx, page, errors


def _arena_live() -> dict:
    data = copy.deepcopy(_load("arena_served.json"))
    data["liveclient"] = {"game_time_s": 1110, "game_time": "18:30"}
    return data


def _aram_live() -> dict:
    data = copy.deepcopy(_load("aram_served.json"))
    assert data["coach"]["game_time"] == "17:07", data["coach"].get("game_time")
    data["liveclient"] = {"game_time_s": 1030.4, "game_time": "17:10"}
    return data


_CASES = {
    # mode, champion, header clock
    "sr": (lambda: _load("sr.json"), "sr", "Jinx", "5:30"),
    "arena": (_arena_live, "arena", "Vayne", "18:30"),
    "aram": (_aram_live, "aram", "Caitlyn", "17:10"),
}


@pytest.mark.parametrize("case", sorted(_CASES))
def test_title_names_the_header_clock(case, mock_server, pw_browser):
    make, mode, champ, clock = _CASES[case]
    ctx, page, errors = _open(pw_browser, mock_server, make(), mode)
    try:
        got = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [{case}]: {errors[:3]}"
    assert got["clock"] == clock, f"[{case}] premise: header clock {got}"
    want = _DOT.join(["RC", champ, mode.upper(), clock])
    assert got["title"] == want, f"[{case}] tab title {got['title']!r} beside header clock {clock!r}"


def test_still_feed_takes_no_title_write(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, _load("sr.json"), "sr")
    try:
        start = page.evaluate("document.title")
        page.evaluate(_WATCH)
        polls0 = page.evaluate("window.__u991_polls")
        page.wait_for_timeout(7000)
        polls = page.evaluate("window.__u991_polls") - polls0
        seen = page.evaluate("(() => { window.__u991_obs.takeRecords(); return window.__u991; })()")
        end = page.evaluate("document.title")
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    assert polls >= 1, "no /api/state tick in the window, so nothing was measured"
    assert end == start, (start, end)
    assert seen["writes"] == 0, f"{seen['writes']} <title> writes over {polls} still ticks: {seen['seen']}"


def test_moved_clock_rewrites_the_title(mock_server, pw_browser):
    data = _arena_live()
    ctx, page, errors = _open(pw_browser, mock_server, data, "arena")
    try:
        page.evaluate(_WATCH)
        moved = copy.deepcopy(data)
        moved["liveclient"] = {"game_time_s": 1125, "game_time": "18:45"}
        mock_server._store["data"] = moved
        page.wait_for_function("document.title.endsWith('18:45')", timeout=10_000)
        page.wait_for_timeout(3000)
        seen = page.evaluate("(() => { window.__u991_obs.takeRecords(); return window.__u991; })()")
        got = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    assert got == {"title": _DOT.join(["RC", "Vayne", "ARENA", "18:45"]), "clock": "18:45"}, got
    assert seen["writes"] >= 1, seen
    assert set(seen["seen"]) == {got["title"]}, seen
