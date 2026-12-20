"""S144-U-994: the Home hero sub-line, headline and rank box are written only
when they change.

tests/snapshot_panels/test_home_hero_today_rank_write_once_s144u994.py

The Home summary tick (web/js/main.js `_homeFetchAndRender`, every 20 s,
`_HOME.intervalMs`) re-paints the Home panels from the same payload.
`_homeRenderToday` re-assigned the visible sub-line (#home-hero-sub) and the
headline's textContent and removed then re-added its direction class on
every tick, and `_homeRenderRank` re-assigned the rank box's data-tier and
both of its spans, with nothing changed. Each textContent write throws the
old text node away, so a reading position on the sub-line (a screen
reader's, or any live DOM Range) is lost every 20 s.

The contract pinned here:

- a still feed, on the ui_mock path and on the live /api/home/summary path
  (a new but equal payload each tick), over two Home ticks (counted, else
  the test fails as unmeasured): no node added to or removed from the sub-
  line, the headline or the rank box, no text or attribute write in them,
  the same words at the end, and a live DOM Range held over the sub-line
  still covers its text;
- positive control: a changed day (games, streaks) and a changed rank are
  written once (new words, one direction class, the new tier), then hold;
- an unranked rank after a ranked one clears the tier and the win rate,
  then holds.

The routed live payloads reuse the ui_mock Home fixture's own rows.
Synthetic values only (RM-906).
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
_HOME = json.loads((ROOT / "web" / "data" / "ui_mock" / "home.json").read_text(encoding="utf-8"))

_RANKED = {
    "ranked": True,
    "tier": "GOLD",
    "division": "II",
    "lp": 40,
    "win_rate_pct": 54,
    "display": "Gold II - 40 LP",
}

# Count the Home summary ticks: the interval is set with the named function.
_TICKS = """(() => {
  const si = window.setInterval;
  window.__u994_ticks = 0;
  window.setInterval = function (fn, ms, ...rest) {
    if (typeof fn === 'function' && fn.name === '_homeFetchAndRender') {
      const g = fn;
      fn = function (...a) { window.__u994_ticks++; return g.apply(this, a); };
    }
    return si.call(this, fn, ms, ...rest);
  };
})();"""

_IDS = ("home-hero-sub", "home-hero-headline", "home-hero-rank")

# Buffer every write in the three hosts.
_WATCH = """(ids) => {
  const st = window.__u994 = {n: 0, keys: {}};
  const note = (k) => { st.n++; st.keys[k] = (st.keys[k] || 0) + 1; };
  const mo = new MutationObserver((recs) => {
    for (const r of recs) {
      const id = (r.target.nodeType === 1 ? r.target : r.target.parentNode).closest('[id]').id;
      note(id + ':' + r.type + (r.attributeName ? ':' + r.attributeName : ''));
    }
  });
  for (const id of ids) {
    mo.observe(document.getElementById(id),
               {subtree: true, childList: true, characterData: true, attributes: true});
  }
}"""

_PAINT = """() => {
  const h = document.getElementById('home-hero-headline');
  const box = document.getElementById('home-hero-rank');
  return {
    sub: document.getElementById('home-hero-sub').textContent,
    head: h.textContent,
    dirs: ['up', 'down', 'flat'].filter((c) => h.classList.contains(c)),
    head_hidden: h.hidden,
    tier: box.dataset.tier,
    rank: document.getElementById('home-hero-rank-tier').textContent,
    wr: document.getElementById('home-hero-rank-wr').textContent,
    box_hidden: box.hidden,
  };
}"""

# Hold a live DOM Range over the sub-line; a Range whose nodes are removed
# collapses to empty.
_SELECT = """() => {
  const r = window.__u994_range = document.createRange();
  r.selectNodeContents(document.getElementById('home-hero-sub'));
  return r.toString();
}"""


def _payload(**over) -> dict:
    body = copy.deepcopy(_HOME)
    body.update(copy.deepcopy(over))
    return body


class _Home:
    """The Home view on Playwright's clock: the ui_mock path when LIVE is
    False, else /api/home/summary answered from self.body."""

    def __init__(self, mock_server, pw_browser, live: bool, body: dict | None = None):
        self.body = body if body is not None else _payload(rank=_RANKED)
        self.asks = 0
        self.errors: list[str] = []
        mock_server._store["data"] = {}
        self.ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
        page = self.page = self.ctx.new_page()
        page.clock.install()
        page.add_init_script(_WS_STUB)
        page.add_init_script(_TICKS)
        page.add_init_script("try { localStorage.setItem('rc-home-mode-tab', 'ALL'); } catch (_) {}")
        page.on("pageerror", lambda err: self.errors.append(str(err)))
        if live:
            page.route(re.compile(r"/api/home/summary"), self._answer)
            url = "/#home"
        else:
            url = "/?ui_mock=1#home"
        page.goto(mock_server.url + url, wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function("document.body.dataset.view === 'home'", timeout=10_000)
        self.step(3_000)
        page.wait_for_function(
            "(() => { const h = document.getElementById('home-week-list');"
            " return !!h && h.children.length > 0 && !/loading/i.test(h.textContent); })()",
            timeout=10_000,
        )
        self.step(1_000)

    def _answer(self, route, _request):
        self.asks += 1
        route.fulfill(status=200, content_type="application/json", body=json.dumps(self.body))

    def step(self, ms: int) -> None:
        for _ in range(ms // 1000):
            self.page.clock.run_for(1000)
            self.page.wait_for_timeout(40)
        self.page.wait_for_timeout(400)

    def ticks(self) -> int:
        return self.page.evaluate("window.__u994_ticks")

    def watch(self) -> dict:
        self.page.evaluate(_WATCH, list(_IDS))
        return self.page.evaluate(_PAINT)

    def read(self) -> tuple[dict, dict]:
        return self.page.evaluate("window.__u994"), self.page.evaluate(_PAINT)

    def close(self) -> None:
        try:
            self.page.close()
        finally:
            self.ctx.close()


_FIXTURE_SUB = "4 games today \u00b7 5-day play streak \u00b7 2 S/A in a row"


@pytest.mark.parametrize("live", [False, True], ids=["ui_mock", "live"])
def test_still_hero_is_not_rewritten(live, mock_server, pw_browser):
    pg = _Home(mock_server, pw_browser, live)
    try:
        start = pg.watch()
        picked = pg.page.evaluate(_SELECT)
        t0, a0 = pg.ticks(), pg.asks
        pg.step(45_000)  # two Home ticks
        ticks, asks = pg.ticks() - t0, pg.asks - a0
        seen, end = pg.read()
        kept = pg.page.evaluate("window.__u994_range.toString()")
    finally:
        pg.close()
    assert not pg.errors, f"JS errors: {pg.errors[:3]}"
    assert ticks >= 2, f"{ticks} Home ticks in the window, so nothing was measured"
    if live:
        assert asks >= 2, f"{asks} summary asks in the window"
    assert start["sub"] == _FIXTURE_SUB, start
    assert start["head"] == "4 games \u00b7 4.67 avg KDA" and start["dirs"] == ["flat"], start
    assert start["head_hidden"] and start["box_hidden"], start
    if live:
        assert (start["tier"], start["rank"], start["wr"]) == ("gold", "Gold II - 40 LP", "54% WR"), start
    else:
        assert (start["tier"], start["rank"], start["wr"]) == ("", "Unranked", ""), start
    assert picked == _FIXTURE_SUB, picked
    assert seen["n"] == 0, f"{seen['n']} writes on a still feed: {seen['keys']}"
    assert end == start, (start, end)
    assert kept == picked, f"the held Range collapsed: {kept!r}"


def test_changed_day_and_rank_write_once_then_hold(mock_server, pw_browser):
    pg = _Home(mock_server, pw_browser, live=True)
    try:
        start = pg.watch()
        today = dict(_HOME["today"], games=0)
        rank = dict(_RANKED, tier="PLATINUM", display="Platinum IV - 0 LP", win_rate_pct=51)
        pg.body = _payload(today=today, streaks={"play_days": 3, "good_grades": 0}, rank=rank)
        pg.step(22_000)  # one tick takes the new day and rank
        seen1, mid = pg.read()
        pg.page.evaluate(_WATCH, list(_IDS))
        t0 = pg.ticks()
        pg.step(45_000)  # the same payload again
        ticks = pg.ticks() - t0
        seen2, end = pg.read()
    finally:
        pg.close()
    assert not pg.errors, f"JS errors: {pg.errors[:3]}"
    assert ticks >= 2, f"{ticks} Home ticks in the window, so nothing was measured"
    assert start["sub"] == _FIXTURE_SUB and start["dirs"] == ["flat"], start
    assert mid["sub"] == "3-day play streak", mid
    # Idle day: the headline is the momentum verdict, with exactly one dir.
    assert mid["head"] and "avg KDA" not in mid["head"], mid
    assert len(mid["dirs"]) == 1, mid
    assert (mid["tier"], mid["rank"], mid["wr"]) == ("platinum", "Platinum IV - 0 LP", "51% WR"), mid
    assert seen1["n"] > 0, seen1
    assert seen2["n"] == 0, f"{seen2['n']} writes after the change settled: {seen2['keys']}"
    assert end == mid, (mid, end)


def test_unranked_after_ranked_clears_then_holds(mock_server, pw_browser):
    pg = _Home(mock_server, pw_browser, live=True)
    try:
        start = pg.page.evaluate(_PAINT)
        pg.body = _payload(today=dict(_HOME["today"], games=2), rank={"ranked": False})
        pg.step(22_000)  # one tick takes the unranked payload
        pg.page.evaluate(_WATCH, list(_IDS))
        mid = pg.page.evaluate(_PAINT)
        t0 = pg.ticks()
        pg.step(45_000)  # and holds there
        ticks = pg.ticks() - t0
        seen, end = pg.read()
    finally:
        pg.close()
    assert not pg.errors, f"JS errors: {pg.errors[:3]}"
    assert ticks >= 2, f"{ticks} Home ticks in the window, so nothing was measured"
    assert start["tier"] == "gold" and start["wr"] == "54% WR", start
    assert (mid["tier"], mid["rank"], mid["wr"]) == ("", "Unranked", ""), mid
    # 1-2 games today: the headline is emptied and carries no direction.
    assert mid["head"] == "" and mid["dirs"] == [], mid
    assert mid["sub"].startswith("2 games today"), mid
    assert seen["n"] == 0, f"{seen['n']} writes on a still payload: {seen['keys']}"
    assert end == mid, (mid, end)
