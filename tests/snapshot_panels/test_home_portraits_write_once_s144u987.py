"""S144-U-987: the Home view asks for a champion portrait only when it changes.

tests/snapshot_panels/test_home_portraits_write_once_s144u987.py

The Home summary tick (web/js/main.js `_homeFetchAndRender`, every 20 s,
`_HOME.intervalMs`) re-paints the Home panels from the same rows. Two of its
writers asked for portraits again on every tick, with nothing changed (the
dashboard answers no-store, so nothing is reused):

- `_homeRenderRecent` emptied #home-recent-list and built three new cards,
  each a new champion portrait <img> and up to six new item icon <img>s;
- `_homeRenderCoach` re-assigned the same src to #home-coach-pick-img, which
  re-runs the image load.

MEASURED headless (ui_mock Home, 1920x920, Playwright clock, s144 cycle 921):
4 portrait requests in a 30 s still window - Senna, Kaisa and Renata from the
rebuilt RECENT cards, and Jinx from Tonight's Pick.

The contract pinned here:

- a still feed, on the ui_mock path and on the live /api/home/summary path
  (a new but equal payload each tick), over two Home ticks (counted, else
  the test fails as unmeasured): no champion portrait or item icon request,
  no node added to or removed from #home-recent-list, no src / alt write on
  the pick portrait, the same card nodes and the same text at the end;
- positive control: a changed RECENT row rebuilds the cards once (three
  cards built, all three portraits drawn), then holds; a changed Tonight's
  Pick writes its src once (one request for the new champion), then holds;
- another writer of the list (the did-not-load line a failed tab switch
  paints) re-arms the rebuild: the next good answer paints the cards back
  even though its rows equal the last ones drawn.

S144-U-1115: a rebuild is counted in cards built, not in image requests.
Chromium 160 draws an image the page already holds without asking for it
again, no-store or not (measured headless: 1 request for 4 builds of one
src), so a rebuild asks only for the portrait that is new. For the same
reason an empty request log alone does not prove a still list: the node
and src watch does.

Champion names are public champion names; the routed live payloads reuse
the ui_mock Home fixture's own rows. Synthetic values only (RM-906).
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
CARDS = "#home-recent-list .home-recent-card"

# Count the Home summary ticks: the interval is set with the named function.
_TICKS = """(() => {
  const si = window.setInterval;
  window.__u987_ticks = 0;
  window.setInterval = function (fn, ms, ...rest) {
    if (typeof fn === 'function' && fn.name === '_homeFetchAndRender') {
      const g = fn;
      fn = function (...a) { window.__u987_ticks++; return g.apply(this, a); };
    }
    return si.call(this, fn, ms, ...rest);
  };
})();"""

# Buffer every write to the RECENT list and the pick portrait; mark the
# start nodes so the end read can prove they are the same nodes.
_WATCH = """(sel) => {
  const st = window.__u987 = {n: 0, keys: {}, built: 0};
  const ul = document.getElementById('home-recent-list');
  const img = document.getElementById('home-coach-pick-img');
  document.querySelectorAll(sel).forEach((c) => { c.__u987 = 1; });
  const note = (k) => { st.n++; st.keys[k] = (st.keys[k] || 0) + 1; };
  new MutationObserver((recs) => {
    for (const r of recs) {
      note('list:' + r.type);
      // By class, not by sel: a card replaced in the same task has left the list.
      for (const a of r.addedNodes) {
        if (a.classList && a.classList.contains('home-recent-card')) st.built++;
      }
    }
  }).observe(ul, {subtree: true, childList: true, characterData: true});
  new MutationObserver((recs) => {
    for (const r of recs) note('pick:' + r.attributeName);
  }).observe(img, {attributes: true, attributeFilter: ['src', 'alt']});
}"""

_PAINT = """(sel) => {
  const cards = [...document.querySelectorAll(sel)];
  const ul = document.getElementById('home-recent-list');
  const img = document.getElementById('home-coach-pick-img');
  return {
    n: cards.length,
    champs: cards.map((c) => c.querySelector('.home-recent-champ').textContent),
    text: ul.textContent.replace(/\\s+/g, ' ').trim(),
    same: cards.map((c) => c.__u987 === 1),
    drawn: cards.map((c) => {
      const p = c.querySelector('img.home-recent-img');
      const ok = p.complete && p.naturalWidth > 0 && p.style.visibility !== 'hidden';
      return ok ? p.getAttribute('src').split('/').pop() : 'not drawn';
    }),
    pickSrc: img.getAttribute('src'),
    pickAlt: img.alt,
  };
}"""


_RESOLVED = """() => [...document.querySelectorAll('#home-recent-list img.home-recent-img')]
  .map((i) => (i.getAttribute('src') || '').split('/').pop()).join(',')
  === 'Senna.png,Kaisa.png,Renata.png'"""


def _payload(**over) -> dict:
    body = copy.deepcopy(_HOME)
    body.update(copy.deepcopy(over))
    return body


class _Home:
    """The Home view on Playwright's clock: the ui_mock path when LIVE is
    False, else /api/home/summary answered from self.body (or failed while
    self.fail is set)."""

    def __init__(self, mock_server, pw_browser, live: bool):
        self.body = _payload()
        self.fail = False
        self.asks = 0
        self.errors: list[str] = []
        self.reqs: list[str] = []
        mock_server._store["data"] = {}
        self.ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
        page = self.page = self.ctx.new_page()
        page.clock.install()
        page.add_init_script(_WS_STUB)
        page.add_init_script(_TICKS)
        page.on("pageerror", lambda err: self.errors.append(str(err)))
        page.on(
            "request",
            lambda r: self.reqs.append(r.url) if ("/img/champion/" in r.url or "/img/item/" in r.url) else None,
        )
        if live:
            page.route(re.compile(r"/api/home/summary"), self._answer)
            url = "/#home"
        else:
            url = "/?ui_mock=1#home"
        page.goto(mock_server.url + url, wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function("document.body.dataset.view === 'home'", timeout=10_000)
        self.step(3_000)
        page.wait_for_function(f"document.querySelectorAll('{CARDS}').length === 3", timeout=10_000)
        # A first paint that ran before the champions index landed drew raw
        # names ("Kai'Sa.png"); the next tick redraws the resolved ids (the
        # sig carries them). Settle on the resolved paint before any window.
        for _ in range(30):
            if page.evaluate(_RESOLVED):
                break
            self.step(1_000)
        assert page.evaluate(_RESOLVED), "the RECENT portraits never resolved"
        self.step(1_000)

    def _answer(self, route, _request):
        self.asks += 1
        if self.fail:
            route.fulfill(status=502, content_type="application/json", body='{"error": "synthetic"}')
            return
        route.fulfill(status=200, content_type="application/json", body=json.dumps(self.body))

    def step(self, ms: int) -> None:
        for _ in range(ms // 1000):
            self.page.clock.run_for(1000)
            self.page.wait_for_timeout(40)
        self.page.wait_for_timeout(400)

    def ticks(self) -> int:
        return self.page.evaluate("window.__u987_ticks")

    def watch(self) -> dict:
        self.page.evaluate(_WATCH, CARDS)
        return self.page.evaluate(_PAINT, CARDS)

    def read(self) -> tuple[dict, dict]:
        return self.page.evaluate("window.__u987"), self.page.evaluate(_PAINT, CARDS)

    def close(self) -> None:
        try:
            self.page.close()
        finally:
            self.ctx.close()


def _portrait(url: str) -> str:
    return url.rsplit("/", 1)[-1]


@pytest.mark.parametrize("live", [False, True], ids=["ui_mock", "live"])
def test_still_home_asks_for_no_portrait(live, mock_server, pw_browser):
    pg = _Home(mock_server, pw_browser, live)
    try:
        start = pg.watch()
        t0, a0, n0 = pg.ticks(), pg.asks, len(pg.reqs)
        pg.step(45_000)  # two Home ticks
        ticks, asks = pg.ticks() - t0, pg.asks - a0
        seen, end = pg.read()
        fetched = [_portrait(u) for u in pg.reqs[n0:]]
    finally:
        pg.close()
    assert not pg.errors, f"JS errors: {pg.errors[:3]}"
    assert ticks >= 2, f"{ticks} Home ticks in the window, so nothing was measured"
    if live:
        assert asks >= 2, f"{asks} summary asks in the window"
    assert start["champs"] == [r["champion"] for r in _HOME["recent"][:3]], start
    assert start["pickSrc"] and start["pickSrc"].endswith("/img/champion/Jinx.png"), start
    assert fetched == [], f"portraits / icons asked for again on a still feed: {fetched}"
    assert seen["n"] == 0, f"{seen['n']} writes on a still feed: {seen['keys']}"
    assert end["same"] == [True, True, True], end
    assert end == start | {"same": [True, True, True]}, (start, end)


def test_changed_rows_rebuild_once_then_hold(mock_server, pw_browser):
    pg = _Home(mock_server, pw_browser, live=True)
    try:
        pg.watch()
        n0 = len(pg.reqs)
        rows = copy.deepcopy(_HOME["recent"][:3])
        rows[0]["champion"] = "Ahri"
        pg.body = _payload(recent=rows)
        pg.step(22_000)  # one tick takes the new rows
        seen1, mid = pg.read()
        fetched1 = [_portrait(u) for u in pg.reqs[n0:]]
        pg.page.evaluate(_WATCH, CARDS)
        n1 = len(pg.reqs)
        pg.step(22_000)  # the same new rows again
        seen2, end = pg.read()
        fetched2 = pg.reqs[n1:]
    finally:
        pg.close()
    assert not pg.errors, f"JS errors: {pg.errors[:3]}"
    assert mid["champs"] == ["Ahri", "Kai'Sa", "Renata Glasc"], mid
    assert mid["same"] == [False, False, False], ("no rebuild ran", mid)
    assert seen1["built"] == 3, ("not one rebuild of three cards", seen1)
    assert mid["drawn"] == ["Ahri.png", "Kaisa.png", "Renata.png"], mid
    # The browser may draw the two it holds without asking (S144-U-1115).
    portraits = sorted(u for u in fetched1 if not u[:-4].isdigit())
    assert portraits.count("Ahri.png") == 1, fetched1
    assert set(portraits) <= set(mid["drawn"]) and len(portraits) == len(set(portraits)), fetched1
    assert seen2["n"] == 0 and fetched2 == [], (seen2, fetched2)
    assert end["same"] == [True, True, True], end


def test_changed_pick_writes_its_src_once_then_holds(mock_server, pw_browser):
    pg = _Home(mock_server, pw_browser, live=True)
    try:
        pg.watch()
        n0 = len(pg.reqs)
        pick = copy.deepcopy(_HOME["tonight_pick"])
        pick["champion"] = "Ahri"
        pg.body = _payload(tonight_pick=pick)
        pg.step(44_000)  # two ticks with the new pick
        seen, end = pg.read()
        fetched = [_portrait(u) for u in pg.reqs[n0:]]
    finally:
        pg.close()
    assert not pg.errors, f"JS errors: {pg.errors[:3]}"
    assert end["pickSrc"].endswith("/img/champion/Ahri.png") and end["pickAlt"] == "Ahri", end
    assert fetched == ["Ahri.png"], fetched
    assert seen["keys"] == {"pick:src": 1, "pick:alt": 1}, seen
    assert end["same"] == [True, True, True], end


def test_did_not_load_line_rearms_the_rebuild(mock_server, pw_browser):
    pg = _Home(mock_server, pw_browser, live=True)
    try:
        pg.fail = True
        pg.page.click('.home-mode-tab[data-hmode="SR"]')
        pg.step(1_000)
        failed = pg.page.evaluate(_PAINT, CARDS)
        pg.fail = False
        pg.step(22_000)  # the next tick answers the same rows as before
        back = pg.page.evaluate(_PAINT, CARDS)
    finally:
        pg.close()
    assert not pg.errors, f"JS errors: {pg.errors[:3]}"
    assert failed["n"] == 0 and failed["text"] == "matches did not load - retrying", failed
    assert back["champs"] == [r["champion"] for r in _HOME["recent"][:3]], back
