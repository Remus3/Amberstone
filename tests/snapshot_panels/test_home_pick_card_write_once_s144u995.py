"""S144-U-995: the Home Tonight's Pick card is written only when it changes.

tests/snapshot_panels/test_home_pick_card_write_once_s144u995.py

The Home summary tick (web/js/main.js `_homeFetchAndRender`, every 20 s,
`_HOME.intervalMs`) re-paints the Home panels from the same payload.
`_homeRenderCoach` re-assigned the champion button's textContent,
data-champion and aria-label, the reason line's textContent and all three
Good / Bad / Ugly tip values on every tick, with nothing changed; with no
pick it re-set the hidden attribute on the card and on #home-combo. Each
textContent write throws the old text node away, so a reading position on
the reason line or a tip (a screen reader's, or any live DOM Range) is lost
every 20 s.

The contract pinned here:

- a still feed, on the ui_mock path and on the live /api/home/summary path
  (a new but equal payload each tick), over two Home ticks (counted, else
  the test fails as unmeasured): no node added to or removed from #home-combo,
  no text or attribute write in it, the same words at the end, and a live
  DOM Range held over the reason line still covers its text;
- positive control: a changed pick (champion, reason, modes, grade, a
  suppressed tip) is written once (new words, the dim "-" tip with
  is-empty, the new aria-label), then holds;
- a payload with no pick hides the card and #home-combo, then holds; a pick
  coming back shows them again.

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

# Count the Home summary ticks: the interval is set with the named function.
_TICKS = """(() => {
  const si = window.setInterval;
  window.__u995_ticks = 0;
  window.setInterval = function (fn, ms, ...rest) {
    if (typeof fn === 'function' && fn.name === '_homeFetchAndRender') {
      const g = fn;
      fn = function (...a) { window.__u995_ticks++; return g.apply(this, a); };
    }
    return si.call(this, fn, ms, ...rest);
  };
})();"""

# Buffer every write in #home-combo (the card, its portrait, words and tips).
_WATCH = """() => {
  const st = window.__u995 = {n: 0, keys: {}};
  const note = (k) => { st.n++; st.keys[k] = (st.keys[k] || 0) + 1; };
  const mo = new MutationObserver((recs) => {
    for (const r of recs) {
      const el = r.target.nodeType === 1 ? r.target : r.target.parentNode;
      const id = (el.closest('[id]') || {id: '?'}).id;
      note(id + ':' + r.type + (r.attributeName ? ':' + r.attributeName : ''));
    }
  });
  mo.observe(document.getElementById('home-combo'),
             {subtree: true, childList: true, characterData: true, attributes: true});
}"""

_PAINT = """() => {
  const $ = (id) => document.getElementById(id);
  const champ = $('home-coach-pick-champ');
  const tip = (id) => [$(id).textContent, $(id).classList.contains('is-empty'),
                       $(id).closest('.home-pick-tip-row').hidden];
  return {
    combo_hidden: $('home-combo').hidden,
    card_hidden: $('home-coach-pick').hidden,
    champ: champ.textContent,
    data_champ: champ.dataset.champion || '',
    aria: champ.getAttribute('aria-label') || '',
    reason: $('home-coach-pick-reason').textContent,
    good: tip('home-pick-good'),
    bad: tip('home-pick-bad'),
    ugly: tip('home-pick-ugly'),
    src: $('home-coach-pick-img').getAttribute('src') || '',
  };
}"""

# Hold a live DOM Range over the reason line; a Range whose nodes are
# removed collapses to empty.
_SELECT = """() => {
  const r = window.__u995_range = document.createRange();
  r.selectNodeContents(document.getElementById('home-coach-pick-reason'));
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
        return self.page.evaluate("window.__u995_ticks")

    def watch(self) -> dict:
        self.page.evaluate(_WATCH)
        return self.page.evaluate(_PAINT)

    def read(self) -> tuple[dict, dict]:
        return self.page.evaluate("window.__u995"), self.page.evaluate(_PAINT)

    def close(self) -> None:
        try:
            self.page.close()
        finally:
            self.ctx.close()


_FIXTURE_REASON = "9.2 KDA over 6 games this week \u00b7 ARAM/SR \u00b7 best S"

_NEW_PICK = {
    "champion": "Ahri",
    "avg_kda": 7.0,
    "games": 4,
    "grade": "A",
    "modes": ["SR"],
    "reason": "7.0 KDA over 4 games this week",
    "tips": {"good": "", "bad": "1.5 deaths per game", "ugly": "6.1 CS/min to sharpen"},
}


@pytest.mark.parametrize("live", [False, True], ids=["ui_mock", "live"])
def test_still_pick_card_is_not_rewritten(live, mock_server, pw_browser):
    pg = _Home(mock_server, pw_browser, live)
    try:
        start = pg.watch()
        picked = pg.page.evaluate(_SELECT)
        t0, a0 = pg.ticks(), pg.asks
        pg.step(45_000)  # two Home ticks
        ticks, asks = pg.ticks() - t0, pg.asks - a0
        seen, end = pg.read()
        kept = pg.page.evaluate("window.__u995_range.toString()")
    finally:
        pg.close()
    assert not pg.errors, f"JS errors: {pg.errors[:3]}"
    assert ticks >= 2, f"{ticks} Home ticks in the window, so nothing was measured"
    if live:
        assert asks >= 2, f"{asks} summary asks in the window"
    assert not start["combo_hidden"] and not start["card_hidden"], start
    assert start["champ"] == "Jinx" and start["data_champ"] == "Jinx", start
    assert start["aria"] == "Jinx, open in History", start
    assert start["reason"] == _FIXTURE_REASON, start
    assert start["good"] == ["9.2 avg KDA over 6 games", False, False], start
    assert start["bad"] == ["2.0 deaths per game", False, False], start
    assert start["ugly"] == ["7.4 CS/min to sharpen", False, False], start
    assert picked == _FIXTURE_REASON, picked
    assert seen["n"] == 0, f"{seen['n']} writes on a still feed: {seen['keys']}"
    assert end == start, (start, end)
    assert kept == picked, f"the held Range collapsed: {kept!r}"


def test_changed_pick_writes_once_then_holds(mock_server, pw_browser):
    pg = _Home(mock_server, pw_browser, live=True)
    try:
        start = pg.watch()
        pg.body = _payload(tonight_pick=_NEW_PICK)
        pg.step(22_000)  # one tick takes the new pick
        seen1, mid = pg.read()
        pg.page.evaluate(_WATCH)
        t0 = pg.ticks()
        pg.step(45_000)  # the same payload again
        ticks = pg.ticks() - t0
        seen2, end = pg.read()
    finally:
        pg.close()
    assert not pg.errors, f"JS errors: {pg.errors[:3]}"
    assert ticks >= 2, f"{ticks} Home ticks in the window, so nothing was measured"
    assert start["champ"] == "Jinx", start
    assert mid["champ"] == "Ahri" and mid["data_champ"] == "Ahri", mid
    assert mid["aria"] == "Ahri, open in History", mid
    assert mid["reason"] == "7.0 KDA over 4 games this week \u00b7 SR \u00b7 best A", mid
    # A suppressed tip keeps its slot with the dim "-" sentinel.
    assert mid["good"] == ["-", True, False], mid
    assert mid["bad"] == ["1.5 deaths per game", False, False], mid
    assert mid["ugly"] == ["6.1 CS/min to sharpen", False, False], mid
    assert mid["src"].endswith("/Ahri.png"), mid
    assert not mid["combo_hidden"] and not mid["card_hidden"], mid
    assert seen1["n"] > 0, seen1
    assert seen2["n"] == 0, f"{seen2['n']} writes after the change settled: {seen2['keys']}"
    assert end == mid, (mid, end)


def test_no_pick_hides_then_holds_and_a_pick_shows_again(mock_server, pw_browser):
    pg = _Home(mock_server, pw_browser, live=True)
    try:
        start = pg.page.evaluate(_PAINT)
        pg.body = _payload(tonight_pick=None)
        pg.step(22_000)  # one tick takes the empty pick
        pg.page.evaluate(_WATCH)
        mid = pg.page.evaluate(_PAINT)
        t0 = pg.ticks()
        pg.step(45_000)  # and holds there
        ticks = pg.ticks() - t0
        seen, end = pg.read()
        pg.body = _payload()
        pg.step(22_000)  # the fixture's pick comes back
        back = pg.page.evaluate(_PAINT)
    finally:
        pg.close()
    assert not pg.errors, f"JS errors: {pg.errors[:3]}"
    assert ticks >= 2, f"{ticks} Home ticks in the window, so nothing was measured"
    assert not start["combo_hidden"] and not start["card_hidden"], start
    assert mid["combo_hidden"] and mid["card_hidden"], mid
    assert seen["n"] == 0, f"{seen['n']} writes on a still empty pick: {seen['keys']}"
    assert end == mid, (mid, end)
    assert not back["combo_hidden"] and not back["card_hidden"], back
    assert back["champ"] == "Jinx" and back["reason"] == _FIXTURE_REASON, back
