"""S144-U-990: the Home THIS WEEK chart is rebuilt only when its rows change.

tests/snapshot_panels/test_home_week_write_once_s144u990.py

The Home summary tick (web/js/main.js `_homeFetchAndRender`, every 20 s,
`_HOME.intervalMs`) re-paints the Home panels from the same rows.
`_homeRenderWeek` emptied #home-week-list and built every bar row again on
each tick, with nothing changed. It asks for no image, but each rebuild
throws away the row nodes, so a reading position inside the chart (a
screen reader's, or any live DOM Range) is lost every 20 s, and the chart
is laid out again for nothing. (The page body is user-select: none, so a
mouse text selection is not the case measured here.)

MEASURED headless (ui_mock Home, 1920x920, Playwright clock, s144 cycle 923,
before the fix): the chart's rows were replaced on every tick of a still
window: 4 childList writes per tick, 8 over two ticks; 4 per tick after a
changed row settled; 4 per tick on an empty week.

The contract pinned here:

- a still feed, on the ui_mock path and on the live /api/home/summary path
  (a new but equal payload each tick), over two Home ticks (counted, else
  the test fails as unmeasured): no node added to or removed from
  #home-week-list, no text or attribute write inside it, the same row nodes
  and the same text at the end, and a live DOM Range held over a row
  (a reading or selection position) still covers its text;
- positive control: a changed week row rebuilds the chart once (new text),
  then holds;
- another writer of the list (the did-not-load line a failed tab switch
  paints) re-arms the rebuild: the next good answer paints the rows back
  even though they equal the last ones drawn;
- an empty week paints "no games this week" once, then holds.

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
ROWS = "#home-week-list .home-week-bar-row"

# Count the Home summary ticks: the interval is set with the named function.
_TICKS = """(() => {
  const si = window.setInterval;
  window.__u990_ticks = 0;
  window.setInterval = function (fn, ms, ...rest) {
    if (typeof fn === 'function' && fn.name === '_homeFetchAndRender') {
      const g = fn;
      fn = function (...a) { window.__u990_ticks++; return g.apply(this, a); };
    }
    return si.call(this, fn, ms, ...rest);
  };
})();"""

# Buffer every write inside the chart; mark the start nodes so the end read
# can prove they are the same nodes.
_WATCH = """(sel) => {
  const st = window.__u990 = {n: 0, keys: {}};
  const host = document.getElementById('home-week-list');
  host.querySelectorAll('*').forEach((c) => { c.__u990 = 1; });
  const note = (k) => { st.n++; st.keys[k] = (st.keys[k] || 0) + 1; };
  new MutationObserver((recs) => {
    for (const r of recs) note(r.type + (r.attributeName ? ':' + r.attributeName : ''));
  }).observe(host, {subtree: true, childList: true, characterData: true, attributes: true});
}"""

_PAINT = """(sel) => {
  const host = document.getElementById('home-week-list');
  const rows = [...document.querySelectorAll(sel)];
  return {
    n: rows.length,
    champs: rows.map((r) => r.querySelector('.home-week-bar-name').textContent),
    text: host.textContent.replace(/\\s+/g, ' ').trim(),
    same: [...host.querySelectorAll('*')].map((c) => c.__u990 === 1),
  };
}"""

# Hold a live DOM Range over the first row's champion name (a reading or
# selection position); a Range whose nodes are removed collapses to empty.
_SELECT = """() => {
  const el = document.querySelector('#home-week-list .home-week-bar-name');
  const r = window.__u990_range = document.createRange();
  r.selectNodeContents(el);
  return r.toString();
}"""


def _payload(**over) -> dict:
    body = copy.deepcopy(_HOME)
    body.update(copy.deepcopy(over))
    return body


class _Home:
    """The Home view on Playwright's clock: the ui_mock path when LIVE is
    False, else /api/home/summary answered from self.body (or failed while
    self.fail is set)."""

    def __init__(self, mock_server, pw_browser, live: bool, body: dict | None = None):
        self.body = body if body is not None else _payload()
        self.fail = False
        self.asks = 0
        self.errors: list[str] = []
        mock_server._store["data"] = {}
        self.ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
        page = self.page = self.ctx.new_page()
        page.clock.install()
        page.add_init_script(_WS_STUB)
        page.add_init_script(_TICKS)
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
        return self.page.evaluate("window.__u990_ticks")

    def watch(self) -> dict:
        self.page.evaluate(_WATCH, ROWS)
        return self.page.evaluate(_PAINT, ROWS)

    def read(self) -> tuple[dict, dict]:
        return self.page.evaluate("window.__u990"), self.page.evaluate(_PAINT, ROWS)

    def close(self) -> None:
        try:
            self.page.close()
        finally:
            self.ctx.close()


@pytest.mark.parametrize("live", [False, True], ids=["ui_mock", "live"])
def test_still_week_is_not_rebuilt(live, mock_server, pw_browser):
    pg = _Home(mock_server, pw_browser, live)
    try:
        start = pg.watch()
        picked = pg.page.evaluate(_SELECT)
        t0, a0 = pg.ticks(), pg.asks
        pg.step(45_000)  # two Home ticks
        ticks, asks = pg.ticks() - t0, pg.asks - a0
        seen, end = pg.read()
        kept = pg.page.evaluate("window.__u990_range.toString()")
    finally:
        pg.close()
    assert not pg.errors, f"JS errors: {pg.errors[:3]}"
    assert ticks >= 2, f"{ticks} Home ticks in the window, so nothing was measured"
    if live:
        assert asks >= 2, f"{asks} summary asks in the window"
    assert start["champs"] == [r["champion"] for r in _HOME["this_week"][:3]], start
    assert picked == _HOME["this_week"][0]["champion"], picked
    assert seen["n"] == 0, f"{seen['n']} writes on a still feed: {seen['keys']}"
    assert end["same"] and all(end["same"]), end
    assert end == start, (start, end)
    assert kept == picked, f"the held Range collapsed: {kept!r}"


def test_changed_week_rebuilds_once_then_holds(mock_server, pw_browser):
    pg = _Home(mock_server, pw_browser, live=True)
    try:
        start = pg.watch()
        rows = copy.deepcopy(_HOME["this_week"][:3])
        rows[0]["games"] = 7
        pg.body = _payload(this_week=rows)
        pg.step(22_000)  # one tick takes the new rows
        seen1, mid = pg.read()
        pg.page.evaluate(_WATCH, ROWS)
        pg.step(22_000)  # the same new rows again
        seen2, end = pg.read()
    finally:
        pg.close()
    assert not pg.errors, f"JS errors: {pg.errors[:3]}"
    assert "6 games" in start["text"], start
    assert "7 games" in mid["text"] and "6 games" not in mid["text"], mid
    assert seen1["n"] > 0, seen1
    assert seen2["n"] == 0, f"{seen2['n']} writes after the change settled: {seen2['keys']}"
    assert end["same"] and all(end["same"]), end
    assert end["text"] == mid["text"], (mid, end)


def test_did_not_load_line_rearms_the_rebuild(mock_server, pw_browser):
    pg = _Home(mock_server, pw_browser, live=True)
    try:
        start = pg.page.evaluate(_PAINT, ROWS)
        pg.fail = True
        pg.page.click('.home-mode-tab[data-hmode="SR"]')
        pg.step(1_000)
        failed = pg.page.evaluate(_PAINT, ROWS)
        pg.fail = False
        pg.step(22_000)  # the next tick answers the same rows as before
        back = pg.page.evaluate(_PAINT, ROWS)
    finally:
        pg.close()
    assert not pg.errors, f"JS errors: {pg.errors[:3]}"
    assert failed["n"] == 0 and failed["text"] == "week did not load - retrying", failed
    assert back["champs"] == [r["champion"] for r in _HOME["this_week"][:3]], back
    assert back["text"] == start["text"], (start, back)


def test_empty_week_paints_once_then_holds(mock_server, pw_browser):
    pg = _Home(mock_server, pw_browser, live=True, body=_payload(this_week=[]))
    try:
        start = pg.watch()
        t0 = pg.ticks()
        pg.step(45_000)
        ticks = pg.ticks() - t0
        seen, end = pg.read()
    finally:
        pg.close()
    assert not pg.errors, f"JS errors: {pg.errors[:3]}"
    assert ticks >= 2, f"{ticks} Home ticks in the window, so nothing was measured"
    assert start["text"] == "no games this week", start
    assert seen["n"] == 0, f"{seen['n']} writes on a still empty week: {seen['keys']}"
    assert end == start, (start, end)
