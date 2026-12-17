"""S144-U-992: the Home W/L pip strip is written only when its pips change.

tests/snapshot_panels/test_home_wl_strip_write_once_s144u992.py

The Home summary tick (web/js/main.js `_homeFetchAndRender`, every 20 s,
`_HOME.intervalMs`) re-paints the Home panels from the same payload.
`_homeRenderWlStrip` re-assigned #home-hero-rank-wl's innerHTML (20 pips
plus the "W-L (WR%)" form line) and re-wrote its class and hidden state on
each tick with nothing changed. Each rebuild throws the strip's nodes away,
so a reading position on the form line (a screen reader's, or any live DOM
Range) is lost every 20 s, and the strip is laid out again for nothing.
(The page body is user-select: none, so a mouse text selection is not the
case measured here.)

The contract pinned here:

- a still feed, on the ui_mock path and on the live /api/home/summary path
  (a new but equal payload each tick), over two Home ticks (counted, else
  the test fails as unmeasured): no node added to or removed from the
  strip, no text or attribute write on it or inside it, the same nodes and
  the same text at the end, and a live DOM Range held over the form line
  still covers its text;
- positive control: a changed last20 rewrites the strip once (new words),
  then holds;
- a strip whose nodes were replaced by anything else is painted again on
  the next tick, even though the payload equals the last one drawn;
- the two empty shapes hold too: no history on the ALL tab (row hidden)
  and a tab that filtered every row away (slot reserved, not hidden).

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
_L20 = _HOME["last20"]


def _js(v) -> str:
    """A JSON number as a JS template literal prints it (65.0 -> "65")."""
    return str(int(v)) if float(v).is_integer() else str(v)


_FORM = f"{_js(_L20['wins'])}-{_js(_L20['losses'])} ({_js(_L20['win_rate'])}%)"

# Count the Home summary ticks: the interval is set with the named function.
_TICKS = """(() => {
  const si = window.setInterval;
  window.__u992_ticks = 0;
  window.setInterval = function (fn, ms, ...rest) {
    if (typeof fn === 'function' && fn.name === '_homeFetchAndRender') {
      const g = fn;
      fn = function (...a) { window.__u992_ticks++; return g.apply(this, a); };
    }
    return si.call(this, fn, ms, ...rest);
  };
})();"""

# Buffer every write on the strip and inside it; mark the start nodes so the
# end read can prove they are the same nodes.
_WATCH = """() => {
  const st = window.__u992 = {n: 0, keys: {}};
  const host = document.getElementById('home-hero-rank-wl');
  host.querySelectorAll('*').forEach((c) => { c.__u992 = 1; });
  const note = (k) => { st.n++; st.keys[k] = (st.keys[k] || 0) + 1; };
  new MutationObserver((recs) => {
    for (const r of recs) note(r.type + (r.attributeName ? ':' + r.attributeName : ''));
  }).observe(host, {subtree: true, childList: true, characterData: true, attributes: true});
}"""

_PAINT = """() => {
  const host = document.getElementById('home-hero-rank-wl');
  const form = host.querySelector('.home-wl-form');
  return {
    pips: host.querySelectorAll('.home-wl-pip').length,
    results: [...host.querySelectorAll('.home-wl-pip')].map((p) => p.dataset.result).join(''),
    form: form ? form.textContent : null,
    hidden: host.hidden,
    reserved: host.classList.contains('is-reserved'),
    same: [...host.querySelectorAll('*')].map((c) => c.__u992 === 1),
  };
}"""

# Hold a live DOM Range over the form line (a reading or selection position);
# a Range whose nodes are removed collapses to empty.
_SELECT = """() => {
  const el = document.querySelector('#home-hero-rank-wl .home-wl-form');
  const r = window.__u992_range = document.createRange();
  r.selectNodeContents(el);
  return r.toString();
}"""


def _payload(**over) -> dict:
    body = copy.deepcopy(_HOME)
    body.update(copy.deepcopy(over))
    return body


class _Home:
    """The Home view on Playwright's clock: the ui_mock path when LIVE is
    False, else /api/home/summary answered from self.body."""

    def __init__(self, mock_server, pw_browser, live: bool, body: dict | None = None, tab: str = "ALL"):
        self.body = body if body is not None else _payload()
        self.asks = 0
        self.errors: list[str] = []
        mock_server._store["data"] = {}
        self.ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
        page = self.page = self.ctx.new_page()
        page.clock.install()
        page.add_init_script(_WS_STUB)
        page.add_init_script(_TICKS)
        page.add_init_script(f"try {{ localStorage.setItem('rc-home-mode-tab', {json.dumps(tab)}); }} catch (_) {{}}")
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
        return self.page.evaluate("window.__u992_ticks")

    def watch(self) -> dict:
        self.page.evaluate(_WATCH)
        return self.page.evaluate(_PAINT)

    def read(self) -> tuple[dict, dict]:
        return self.page.evaluate("window.__u992"), self.page.evaluate(_PAINT)

    def close(self) -> None:
        try:
            self.page.close()
        finally:
            self.ctx.close()


@pytest.mark.parametrize("live", [False, True], ids=["ui_mock", "live"])
def test_still_strip_is_not_rewritten(live, mock_server, pw_browser):
    pg = _Home(mock_server, pw_browser, live)
    try:
        start = pg.watch()
        picked = pg.page.evaluate(_SELECT)
        t0, a0 = pg.ticks(), pg.asks
        pg.step(45_000)  # two Home ticks
        ticks, asks = pg.ticks() - t0, pg.asks - a0
        seen, end = pg.read()
        kept = pg.page.evaluate("window.__u992_range.toString()")
    finally:
        pg.close()
    assert not pg.errors, f"JS errors: {pg.errors[:3]}"
    assert ticks >= 2, f"{ticks} Home ticks in the window, so nothing was measured"
    if live:
        assert asks >= 2, f"{asks} summary asks in the window"
    assert start["pips"] == 20 and start["results"] == "".join(_L20["results"]), start
    assert start["form"] == _FORM and not start["hidden"] and not start["reserved"], start
    assert picked == _FORM, picked
    assert seen["n"] == 0, f"{seen['n']} writes on a still feed: {seen['keys']}"
    assert end["same"] and all(end["same"]), end
    assert end == start, (start, end)
    assert kept == picked, f"the held Range collapsed: {kept!r}"


def test_changed_strip_rewrites_once_then_holds(mock_server, pw_browser):
    pg = _Home(mock_server, pw_browser, live=True)
    try:
        start = pg.watch()
        l20 = copy.deepcopy(_L20)
        l20["results"] = ["L", *l20["results"][:19]]
        l20.update(wins=12, losses=8, win_rate=60.5)
        pg.body = _payload(last20=l20)
        pg.step(22_000)  # one tick takes the new last20
        seen1, mid = pg.read()
        pg.page.evaluate(_WATCH)
        pg.step(22_000)  # the same new last20 again
        seen2, end = pg.read()
    finally:
        pg.close()
    assert not pg.errors, f"JS errors: {pg.errors[:3]}"
    assert start["form"] == _FORM, start
    assert mid["form"] == "12-8 (60.5%)" and mid["results"].startswith("LW"), mid
    assert seen1["n"] > 0, seen1
    assert seen2["n"] == 0, f"{seen2['n']} writes after the change settled: {seen2['keys']}"
    assert end["same"] and all(end["same"]), end
    assert end["form"] == mid["form"] and end["results"] == mid["results"], (mid, end)


def test_replaced_strip_is_painted_again(mock_server, pw_browser):
    pg = _Home(mock_server, pw_browser, live=True)
    try:
        start = pg.page.evaluate(_PAINT)
        pg.page.evaluate("document.getElementById('home-hero-rank-wl').innerHTML = '<span class=\"x\">other</span>'")
        pg.step(22_000)  # the next tick answers the same last20 as before
        back = pg.page.evaluate(_PAINT)
    finally:
        pg.close()
    assert not pg.errors, f"JS errors: {pg.errors[:3]}"
    assert back["form"] == _FORM and back["pips"] == 20, back
    assert back["results"] == start["results"], (start, back)


@pytest.mark.parametrize(
    ("tab", "hidden", "reserved"),
    [("ALL", True, False), ("SR", False, True)],
    ids=["all_tab_hidden", "filtered_tab_reserved"],
)
def test_empty_strip_holds(tab, hidden, reserved, mock_server, pw_browser):
    body = _payload(last20={"results": [], "wins": 0, "losses": 0, "win_rate": 0})
    pg = _Home(mock_server, pw_browser, live=True, body=body, tab=tab)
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
    assert start["pips"] == 0 and start["form"] is None, start
    assert start["hidden"] is hidden and start["reserved"] is reserved, start
    assert seen["n"] == 0, f"{seen['n']} writes on a still empty strip: {seen['keys']}"
    assert end == start, (start, end)
