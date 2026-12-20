"""S144-U-993: the Home 14-day trend chips are written only when they change.

tests/snapshot_panels/test_home_trend_chips_write_once_s144u993.py

The Home summary tick (web/js/main.js `_homeFetchAndRender`, every 20 s,
`_HOME.intervalMs`) re-paints the Home panels from the same payload.
`_homeRenderTrends` emptied each hero chip's sparkline svg
(`svg.innerHTML = ""`) and appended a fresh area path, line path and dot,
and re-assigned the chip value's textContent, on every tick with nothing
changed. Each rebuild throws the chip's nodes away, so a reading position on
the chip value (a screen reader's, or any live DOM Range) is lost every 20 s
and the svg is laid out again for nothing.

A second defect in the same function: a payload whose series has no value at
all (a mode tab with no games in 14 days, or a window that rolled past the
last game) emptied the sparkline but left the chip value at the LAST number
drawn, so the chip read a number the payload no longer carried.

The contract pinned here:

- a still feed, on the ui_mock path and on the live /api/home/summary path
  (a new but equal payload each tick), over two Home ticks (counted, else
  the test fails as unmeasured): no node added to or removed from the chip
  row, no text or attribute write in it, the same nodes and the same words
  at the end, and a live DOM Range held over the CS/min value still covers
  its text;
- positive control: a changed series rewrites the chips once (new value,
  new line), then holds;
- a sparkline whose nodes were replaced by anything else is drawn again on
  the next tick, even though the payload equals the last one drawn;
- a series with no value reads "-" on its chip with an empty sparkline, never
  the last number drawn, and holds there; one value reads that value with no
  line (a line needs two points).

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
_TRENDS = _HOME["trends"]


def _last(metric: str) -> str:
    vals = [p["value"] for p in _TRENDS[metric] if p and p.get("value") is not None]
    return f"{vals[-1]:.1f}"


# Count the Home summary ticks: the interval is set with the named function.
_TICKS = """(() => {
  const si = window.setInterval;
  window.__u993_ticks = 0;
  window.setInterval = function (fn, ms, ...rest) {
    if (typeof fn === 'function' && fn.name === '_homeFetchAndRender') {
      const g = fn;
      fn = function (...a) { window.__u993_ticks++; return g.apply(this, a); };
    }
    return si.call(this, fn, ms, ...rest);
  };
})();"""

# Buffer every write in the chip row; mark the start nodes so the end read
# can prove they are the same nodes.
_WATCH = """() => {
  const st = window.__u993 = {n: 0, keys: {}};
  const host = document.querySelector('.home-hero-chips');
  host.querySelectorAll('*').forEach((c) => { c.__u993 = 1; });
  const note = (k) => { st.n++; st.keys[k] = (st.keys[k] || 0) + 1; };
  new MutationObserver((recs) => {
    for (const r of recs) note(r.type + (r.attributeName ? ':' + r.attributeName : ''));
  }).observe(host, {subtree: true, childList: true, characterData: true, attributes: true});
}"""

_PAINT = """() => {
  const chip = (m) => {
    const c = document.querySelector(`.home-hero-chip[data-metric="${m}"]`);
    const svg = c.querySelector('.home-hero-spark');
    const line = svg.querySelector('.spark-line');
    return {
      val: c.querySelector('.home-hero-chip-val').textContent,
      nodes: [...svg.children].map((n) => n.getAttribute('class')).join(','),
      line: line ? line.getAttribute('d') : null,
    };
  };
  const host = document.querySelector('.home-hero-chips');
  return {
    cs: chip('cs_per_min'),
    kda: chip('kda'),
    same: [...host.querySelectorAll('*')].map((c) => c.__u993 === 1),
  };
}"""

# Hold a live DOM Range over the CS/min value (a reading or selection
# position); a Range whose nodes are removed collapses to empty.
_SELECT = """() => {
  const el = document.getElementById('home-hero-cs');
  const r = window.__u993_range = document.createRange();
  r.selectNodeContents(el);
  return r.toString();
}"""

_DRAWN = "spark-area,spark-line,spark-dot"


def _payload(**over) -> dict:
    body = copy.deepcopy(_HOME)
    body.update(copy.deepcopy(over))
    return body


def _trends(cs: list, kda: list | None = None) -> dict:
    t = copy.deepcopy(_TRENDS)
    for metric, vals in (("cs_per_min", cs), ("kda", kda)):
        if vals is None:
            continue
        t[metric] = [{"date": p["date"], "value": v} for p, v in zip(t[metric], vals, strict=True)]
    return t


class _Home:
    """The Home view on Playwright's clock: the ui_mock path when LIVE is
    False, else /api/home/summary answered from self.body."""

    def __init__(self, mock_server, pw_browser, live: bool, body: dict | None = None):
        self.body = body if body is not None else _payload()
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
        return self.page.evaluate("window.__u993_ticks")

    def watch(self) -> dict:
        self.page.evaluate(_WATCH)
        return self.page.evaluate(_PAINT)

    def read(self) -> tuple[dict, dict]:
        return self.page.evaluate("window.__u993"), self.page.evaluate(_PAINT)

    def close(self) -> None:
        try:
            self.page.close()
        finally:
            self.ctx.close()


@pytest.mark.parametrize("live", [False, True], ids=["ui_mock", "live"])
def test_still_chips_are_not_rewritten(live, mock_server, pw_browser):
    pg = _Home(mock_server, pw_browser, live)
    try:
        start = pg.watch()
        picked = pg.page.evaluate(_SELECT)
        t0, a0 = pg.ticks(), pg.asks
        pg.step(45_000)  # two Home ticks
        ticks, asks = pg.ticks() - t0, pg.asks - a0
        seen, end = pg.read()
        kept = pg.page.evaluate("window.__u993_range.toString()")
    finally:
        pg.close()
    assert not pg.errors, f"JS errors: {pg.errors[:3]}"
    assert ticks >= 2, f"{ticks} Home ticks in the window, so nothing was measured"
    if live:
        assert asks >= 2, f"{asks} summary asks in the window"
    assert start["cs"]["val"] == _last("cs_per_min") and start["cs"]["nodes"] == _DRAWN, start
    assert start["kda"]["val"] == _last("kda") and start["kda"]["nodes"] == _DRAWN, start
    assert picked == _last("cs_per_min"), picked
    assert seen["n"] == 0, f"{seen['n']} writes on a still feed: {seen['keys']}"
    assert end["same"] and all(end["same"]), end
    assert end == start, (start, end)
    assert kept == picked, f"the held Range collapsed: {kept!r}"


def test_changed_series_rewrites_once_then_holds(mock_server, pw_browser):
    pg = _Home(mock_server, pw_browser, live=True)
    try:
        start = pg.watch()
        cs = [p["value"] for p in _TRENDS["cs_per_min"]]
        cs[-1] = 9.25
        pg.body = _payload(trends=_trends(cs))
        pg.step(22_000)  # one tick takes the new series
        seen1, mid = pg.read()
        pg.page.evaluate(_WATCH)
        pg.step(22_000)  # the same new series again
        seen2, end = pg.read()
    finally:
        pg.close()
    assert not pg.errors, f"JS errors: {pg.errors[:3]}"
    assert start["cs"]["val"] == _last("cs_per_min"), start
    assert mid["cs"]["val"] == "9.3" and mid["cs"]["nodes"] == _DRAWN, mid
    assert mid["cs"]["line"] != start["cs"]["line"], (start, mid)
    assert mid["kda"] == start["kda"], (start, mid)
    assert seen1["n"] > 0, seen1
    assert seen2["n"] == 0, f"{seen2['n']} writes after the change settled: {seen2['keys']}"
    assert end["same"] and all(end["same"]), end
    assert end["cs"] == mid["cs"] and end["kda"] == mid["kda"], (mid, end)


def test_replaced_sparkline_is_drawn_again(mock_server, pw_browser):
    pg = _Home(mock_server, pw_browser, live=True)
    try:
        start = pg.page.evaluate(_PAINT)
        pg.page.evaluate(
            "document.querySelector('.home-hero-chip[data-metric=\"cs_per_min\"] .home-hero-spark')"
            '.innerHTML = \'<circle class="x" r="1"></circle>\''
        )
        pg.step(22_000)  # the next tick answers the same series as before
        back = pg.page.evaluate(_PAINT)
    finally:
        pg.close()
    assert not pg.errors, f"JS errors: {pg.errors[:3]}"
    assert back["cs"] == start["cs"], (start, back)
    assert back["cs"]["nodes"] == _DRAWN, back


def test_series_without_values_reads_dash_not_the_last_number(mock_server, pw_browser):
    pg = _Home(mock_server, pw_browser, live=True)
    try:
        start = pg.page.evaluate(_PAINT)
        n = len(_TRENDS["cs_per_min"])
        one = [None] * (n - 1) + [7.04]
        pg.body = _payload(trends=_trends([None] * n, one))
        pg.step(22_000)  # one tick takes the empty CS series
        pg.page.evaluate(_WATCH)
        mid = pg.page.evaluate(_PAINT)
        t0 = pg.ticks()
        pg.step(45_000)  # and holds there
        ticks = pg.ticks() - t0
        seen, end = pg.read()
    finally:
        pg.close()
    assert not pg.errors, f"JS errors: {pg.errors[:3]}"
    assert ticks >= 2, f"{ticks} Home ticks in the window, so nothing was measured"
    assert start["cs"]["val"] == _last("cs_per_min"), start
    assert mid["cs"] == {"val": "-", "nodes": "", "line": None}, mid
    assert mid["kda"] == {"val": "7.0", "nodes": "", "line": None}, mid
    assert seen["n"] == 0, f"{seen['n']} writes on a still empty series: {seen['keys']}"
    assert end["same"] and all(end["same"]), end
    assert end["cs"] == mid["cs"] and end["kda"] == mid["kda"], (mid, end)
