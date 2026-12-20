"""S144-U-997: the Home hero motif is written only when it changes, a payload
with no champion clears it, and it re-points when the champions index lands
late.

tests/snapshot_panels/test_home_hero_motif_write_once_s144u997.py

The Home hero card carries a faded champion motif (#home-hero-bg, an inline
background-image set by web/js/main.js `_homeUpdateHeroMotif` from this
week's top champion, else the most recent match). Three defects:

- the Home summary tick (`_homeFetchAndRender`, every 20 s) re-assigned the
  inline background-image on every tick with nothing changed (MEASURED a
  no-op in headless Chromium: an equal inline value queues no mutation
  record, so the still-feed case passed before the fix and is kept as a
  guard, not claimed as a fixed defect);
- a payload with no champion at all (a mode tab with no games: an empty
  this_week and an empty recent) returned early and kept the PREVIOUS
  payload's champion on the hero, beside a RECENT list reading "no matches
  yet" (the fetch-failure path already cleared it);
- a paint that ran before the champions index landed drew the raw display
  name ("Kai'Sa.png", no such file) and nothing re-pointed it until the
  next 20 s tick (S144-U-989 re-pointed the RECENT and pick portraits, not
  the motif).

The contract pinned here:

- a still feed, on the ui_mock path and on the live /api/home/summary path
  (a new but equal payload each tick), over two Home ticks (counted, else
  the test fails as unmeasured): no attribute write on #home-hero-bg and the
  same motif at the end;
- positive control: a changed top champion is written once, then holds;
- a payload with no champion clears the motif, then holds; a champion
  coming back draws it again;
- with the index held back the motif draws the raw name (the precondition,
  asserted); once the index is released, with the Home clock stopped (no
  tick can run), the motif names the resolved file.

The routed live payloads reuse the ui_mock Home fixture's own rows.
Champion names are public champion names. Synthetic values only (RM-906).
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
  window.__u997_ticks = 0;
  window.setInterval = function (fn, ms, ...rest) {
    if (typeof fn === 'function' && fn.name === '_homeFetchAndRender') {
      const g = fn;
      fn = function (...a) { window.__u997_ticks++; return g.apply(this, a); };
    }
    return si.call(this, fn, ms, ...rest);
  };
})();"""

# Count every attribute write on the motif node (an inline style write is a
# style-attribute mutation record).
_WATCH = """() => {
  const st = window.__u997 = {n: 0};
  new MutationObserver((recs) => { st.n += recs.length; })
    .observe(document.getElementById('home-hero-bg'), {attributes: true});
}"""

# The file the motif names, or "" when there is none.
_MOTIF = """() => {
  const v = document.getElementById('home-hero-bg').style.backgroundImage || '';
  const m = /\\/img\\/champion\\/([^/]+?\\.png)/.exec(v);
  return m ? decodeURIComponent(m[1]) : (v ? '?' + v : '');
}"""


def _payload(**over) -> dict:
    body = copy.deepcopy(_HOME)
    body.update(copy.deepcopy(over))
    return body


def _week_first(champ: str) -> list:
    """The fixture's this_week rows with CHAMP moved to the top."""
    rows = copy.deepcopy(_HOME["this_week"])
    rows.sort(key=lambda r: r.get("champion") != champ)
    assert rows[0]["champion"] == champ, champ
    return rows


class _Home:
    """The Home view on Playwright's clock: the ui_mock path when LIVE is
    False, else /api/home/summary answered from self.body. With HOLD the
    champions index is held back until release()."""

    def __init__(self, mock_server, pw_browser, live: bool, body: dict | None = None, hold: bool = False):
        self.body = body if body is not None else _payload()
        self.asks = 0
        self.held: list = []
        self.errors: list[str] = []
        mock_server._store["data"] = {}
        self.ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
        page = self.page = self.ctx.new_page()
        page.clock.install()
        page.add_init_script(_WS_STUB)
        page.add_init_script(_TICKS)
        page.add_init_script("try { localStorage.setItem('rc-home-mode-tab', 'ALL'); } catch (_) {}")
        page.on("pageerror", lambda err: self.errors.append(str(err)))
        if hold:
            page.route(re.compile(r"/data/(champions_index|champion_aliases)\.json"),
                       lambda route, _req: self.held.append(route))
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

    def release(self) -> None:
        held, self.held = self.held, []
        for route in held:
            route.continue_()

    def ticks(self) -> int:
        return self.page.evaluate("window.__u997_ticks")

    def watch(self) -> str:
        self.page.evaluate(_WATCH)
        return self.motif()

    def motif(self) -> str:
        return self.page.evaluate(_MOTIF)

    def writes(self) -> int:
        return self.page.evaluate("window.__u997.n")

    def close(self) -> None:
        try:
            self.page.close()
        finally:
            self.ctx.close()


@pytest.mark.parametrize("live", [False, True], ids=["ui_mock", "live"])
def test_still_motif_is_not_rewritten(live, mock_server, pw_browser):
    pg = _Home(mock_server, pw_browser, live)
    try:
        start = pg.watch()
        t0, a0 = pg.ticks(), pg.asks
        pg.step(45_000)  # two Home ticks
        ticks, asks = pg.ticks() - t0, pg.asks - a0
        n, end = pg.writes(), pg.motif()
    finally:
        pg.close()
    assert not pg.errors, f"JS errors: {pg.errors[:3]}"
    assert ticks >= 2, f"{ticks} Home ticks in the window, so nothing was measured"
    if live:
        assert asks >= 2, f"{asks} summary asks in the window"
    assert start == "Jinx.png", start
    assert n == 0, f"{n} attribute writes on the motif on a still feed"
    assert end == start, (start, end)


def test_changed_motif_writes_once_then_holds(mock_server, pw_browser):
    pg = _Home(mock_server, pw_browser, live=True)
    try:
        start = pg.watch()
        pg.body = _payload(this_week=_week_first("Tristana"))
        pg.step(22_000)  # one tick takes the new top champion
        n1, mid = pg.writes(), pg.motif()
        pg.page.evaluate(_WATCH)
        t0 = pg.ticks()
        pg.step(45_000)  # the same payload again
        ticks = pg.ticks() - t0
        n2, end = pg.writes(), pg.motif()
    finally:
        pg.close()
    assert not pg.errors, f"JS errors: {pg.errors[:3]}"
    assert ticks >= 2, f"{ticks} Home ticks in the window, so nothing was measured"
    assert start == "Jinx.png", start
    assert mid == "Tristana.png", mid
    assert n1 >= 1, n1
    assert n2 == 0, f"{n2} writes after the change settled"
    assert end == mid, (mid, end)


def test_no_champion_clears_motif_then_holds(mock_server, pw_browser):
    pg = _Home(mock_server, pw_browser, live=True)
    try:
        start = pg.motif()
        pg.body = _payload(this_week=[], recent=[])
        pg.step(22_000)  # one tick takes the empty payload
        pg.page.evaluate(_WATCH)
        mid = pg.motif()
        empty_list = pg.page.evaluate("document.getElementById('home-recent-list').textContent.trim()")
        t0 = pg.ticks()
        pg.step(45_000)  # and holds there
        ticks = pg.ticks() - t0
        n, end = pg.writes(), pg.motif()
        pg.body = _payload()
        pg.step(22_000)  # the fixture's champions come back
        back = pg.motif()
    finally:
        pg.close()
    assert not pg.errors, f"JS errors: {pg.errors[:3]}"
    assert ticks >= 2, f"{ticks} Home ticks in the window, so nothing was measured"
    assert start == "Jinx.png", start
    assert empty_list == "no matches yet", empty_list
    assert mid == "", f"the previous payload's motif stayed on an empty Home: {mid!r}"
    assert n == 0, f"{n} writes on a still empty Home"
    assert end == mid, (mid, end)
    assert back == "Jinx.png", back


def test_late_index_repoints_motif(mock_server, pw_browser):
    pg = _Home(mock_server, pw_browser, live=True, body=_payload(this_week=_week_first("Kai'Sa")), hold=True)
    try:
        assert len(pg.held) >= 1, f"{len(pg.held)} index asks held, so the late landing was not staged"
        before = pg.motif()
        t0 = pg.ticks()
        pg.release()
        # Real time only: the Home clock is stopped, so no tick can repaint.
        pg.page.wait_for_timeout(2_500)
        ticks_between = pg.ticks() - t0
        after = pg.motif()
    finally:
        pg.close()
    assert not pg.errors, f"JS errors: {pg.errors[:3]}"
    assert before == "Kai'Sa.png", f"precondition: the held index should leave the raw name, got {before!r}"
    assert ticks_between == 0, f"{ticks_between} Home ticks ran, so the re-point is not shown in place"
    assert after == "Kaisa.png", after
