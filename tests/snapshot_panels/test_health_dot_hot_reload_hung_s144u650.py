"""
tests/snapshot_panels/test_health_dot_hot_reload_hung_s144u650.py
S144-U-650 (s144 uiux): the footer health dot (web/js/main.js
rcAuditUiEnhancements -> refreshHealth, every 15 s) and the asset-stamp hot
reload (_hotReloadInit -> tick, every 3 s) recover from a failed or hung
answer.

Measured on the parent with this file:
- both pollers fired a bare fetch with no timeout and no latch, so a hung
  /api/health/all or /api/asset-stamp ask stayed pending for good while
  every tick started ANOTHER one behind it (3 asset-stamp asks out at 7 s,
  2 health asks out at 16 s);
- a failed or hung /api/health/all ask was swallowed by `.catch(() => {})`,
  so the dot kept whatever it last showed: "Loading..." yellow before the
  first answer, or a confident GREEN with a tooltip from the last good
  answer while the health route was down.

Now each ask is aborted after STATE_POLL_TIMEOUT_MS (8 s, the bound
S144-U-647 / U-648 / U-649 gave the other background polls; it covers the
body read), each poller holds an inflight latch cleared in its finally, and
a failed, malformed or timed-out health ask paints the dot with the Y-13
"unknown" ring and a tooltip that says the check failed, until the next
answer repaints it.

Drive path: ?ui_mock=1#home, the conftest WebSocket stub, time on
Playwright's clock (prior art: test_footer_stamp_poll_hung_s144u649.py).
Both routes are only asked by these two pollers. Values are synthetic.
Text-first: ask counts, the dot's class list and its tooltip text.
"""
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

# Counts the /api/health/all and /api/asset-stamp asks the page holds
# pending at once (incremented on the call, decremented when the fetch
# promise settles, an abort included) and keeps the peak per path.
_COUNT_PENDING = """
(function () {
  const orig = window.fetch.bind(window);
  const now = {}, peak = {};
  window.__rcPending = { now: now, peak: peak };
  window.fetch = function (input, init) {
    const url = typeof input === 'string' ? input : ((input && input.url) || '');
    const path = new URL(url, location.href).pathname;
    if (path !== '/api/health/all' && path !== '/api/asset-stamp') {
      return orig(input, init);
    }
    now[path] = (now[path] || 0) + 1;
    peak[path] = Math.max(peak[path] || 0, now[path]);
    const done = () => { now[path] -= 1; };
    const p = orig(input, init);
    p.then(done, done);
    return p;
  };
})();
"""

_HEALTH_OK = {
    "status": "green",
    "rc_version": "9.8.7",
    "rc": {"alive": True, "pid": 4242},
    "supervisor": {"pid": 4141, "run_id": "abcdef0123", "oslock_present": True},
    "vision": {"alive": True, "uptime_s": 600},
    "daemon_slayer": {"alive": True, "engine_version": "1.2.3",
                      "items": 10, "champions": 20},
    "cost": {"today_usd": 0.5, "banner": "ok"},
}


class _Page:
    """One dashboard page whose /api/health/all and /api/asset-stamp asks
    are answered by the test. health_plan / stamp_plan: one entry per ask,
    "hang" (parked, never answered by the route), "fail" (500), or a dict
    answered as JSON 200; the last entry repeats."""

    def __init__(self, mock_server, pw_browser, health_plan=(_HEALTH_OK,),
                 stamp_plan=({"mtime": 100.0},)):
        self.health_plan = list(health_plan)
        self.stamp_plan = list(stamp_plan)
        self.health_asks = 0
        self.stamp_asks = 0
        self.navs = 0
        self.parked: list = []
        self.errors: list[str] = []
        mock_server._store["data"] = {}
        self.ctx = pw_browser.new_context(
            ignore_https_errors=True, viewport={"width": 1920, "height": 920})
        page = self.page = self.ctx.new_page()
        page.clock.install()
        page.add_init_script(_WS_STUB)
        page.add_init_script(_COUNT_PENDING)
        page.on("pageerror", lambda err: self.errors.append(str(err)))
        page.on("framenavigated", self._nav)
        # String-glob matchers, one call each (RM-1506).
        page.route("**/api/health/all", self._health)
        page.route("**/api/asset-stamp", self._stamp)
        page.goto(mock_server.url + "/?ui_mock=1#home",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function("document.body.dataset.view === 'home'",
                               timeout=10_000)
        page.wait_for_timeout(300)

    def _nav(self, frame):
        if frame == self.page.main_frame:
            self.navs += 1

    def _answer(self, route, plan, n):
        step = plan[min(n - 1, len(plan) - 1)]
        if step == "hang":
            self.parked.append(route)
            return
        if step == "fail":
            route.fulfill(status=500, content_type="application/json",
                          body='{"error": "synthetic"}')
            return
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(step))

    def _health(self, route, request):
        self.health_asks += 1
        self._answer(route, self.health_plan, self.health_asks)

    def _stamp(self, route, request):
        self.stamp_asks += 1
        self._answer(route, self.stamp_plan, self.stamp_asks)

    def step(self, ms):
        # 1 s slices, so each timer's promise chain settles before the next
        # one is due.
        for _ in range(ms // 1000):
            self.page.clock.run_for(1000)
            self.page.wait_for_timeout(30)
        self.page.wait_for_timeout(400)

    def dot(self):
        return self.page.evaluate(
            "(() => { const d = document.querySelector('.health-dot');"
            " if (!d) return null;"
            " return {cls: Array.from(d.classList).filter(c => c !== 'health-dot')"
            "               .sort(),"
            "         tt: d.getAttribute('data-tt') || ''}; })()")

    def pending(self):
        return self.page.evaluate("window.__rcPending")

    def close(self):
        try:
            for route in self.parked:
                try:
                    route.abort("failed")
                except Exception:  # noqa: BLE001 - request may be gone
                    pass
            self.page.close()
        finally:
            self.ctx.close()


@pytest.fixture
def make_page(mock_server, pw_browser):
    made: list[_Page] = []

    def _make(**kw):
        pg = _Page(mock_server, pw_browser, **kw)
        made.append(pg)
        return pg

    yield _make
    for pg in made:
        pg.close()


def test_answered_asks_paint_green_and_keep_their_cadence(make_page):
    # Control: health every 15 s, asset stamp every 3 s, no reload.
    pg = make_page()
    pg.step(1_000)
    d = pg.dot()
    assert d is not None, "the footer health dot was never inserted"
    assert d["cls"] == ["green"], d
    assert "RC 9.8.7" in d["tt"], d
    pg.step(30_000)
    assert not pg.errors, pg.errors[:3]
    assert pg.health_asks == 3, pg.health_asks
    assert pg.stamp_asks >= 10, pg.stamp_asks
    assert pg.navs == 1, pg.navs
    assert pg.dot()["cls"] == ["green"], pg.dot()


def test_a_hung_health_ask_holds_one_then_paints_unknown(make_page):
    pg = make_page(health_plan=("hang", _HEALTH_OK))
    pg.step(6_000)
    assert pg.dot()["cls"] == ["yellow"], pg.dot()
    pg.step(4_000)                  # past the 8 s timeout
    d = pg.dot()
    assert d["cls"] == ["unknown"], (
        f"a hung /api/health/all left the dot as it was: {d}")
    assert "failed" in d["tt"], d
    # The ring renders (computed, not grepped): hollow, with a resolved
    # inset ring, at the dot's 11 px size, inside the footer row.
    cs = pg.page.evaluate(
        "(() => { const d = document.querySelector('.health-dot');"
        " const s = getComputedStyle(d); const r = d.getBoundingClientRect();"
        " return {bg: s.backgroundColor, sh: s.boxShadow, w: r.width,"
        "         h: r.height, inFooter: !!d.closest('footer'),"
        "         shown: s.display !== 'none' && s.visibility !== 'hidden'}; })()")
    assert cs["bg"] == "rgba(0, 0, 0, 0)", cs
    # An undefined ring colour token would compute the shadow to "none";
    # --text-dim resolves through oklch() in themes.css, so accept either.
    assert cs["sh"].endswith("inset"), cs
    assert cs["sh"].startswith(("rgb", "oklch")), cs
    assert (cs["w"], cs["h"]) == (11, 11), cs
    assert cs["inFooter"] and cs["shown"], cs
    pg.step(7_000)                  # the 15 s tick asks again, it answers
    assert not pg.errors, pg.errors[:3]
    assert pg.health_asks == 2, pg.health_asks
    assert pg.dot()["cls"] == ["green"], pg.dot()


def test_a_still_hung_health_ask_is_not_stacked_behind(make_page):
    # Every ask hangs: one pending at a time, never one per tick on top.
    pg = make_page(health_plan=("hang",))
    pg.step(46_000)                 # ticks at 0, 15, 30 and 45 s
    assert not pg.errors, pg.errors[:3]
    assert pg.health_asks >= 4, pg.health_asks
    p = pg.pending()
    assert p["peak"].get("/api/health/all") == 1, (
        f"hung /api/health/all asks stacked up: {p}")
    assert pg.dot()["cls"] == ["unknown"], pg.dot()


def test_a_failed_health_ask_does_not_keep_a_stale_green(make_page):
    pg = make_page(health_plan=(_HEALTH_OK, "fail", _HEALTH_OK))
    pg.step(1_000)
    assert pg.dot()["cls"] == ["green"], pg.dot()
    pg.step(15_000)                 # the second ask fails
    d = pg.dot()
    assert d["cls"] == ["unknown"], (
        f"a failed /api/health/all kept the last verdict: {d}")
    assert "RC 9.8.7" not in d["tt"], d
    pg.step(15_000)                 # the third answers
    assert not pg.errors, pg.errors[:3]
    assert pg.dot()["cls"] == ["green"], pg.dot()


def test_a_hung_asset_stamp_ask_holds_one_then_is_given_up(make_page):
    pg = make_page(stamp_plan=("hang", {"mtime": 100.0}))
    pg.step(7_000)
    assert pg.stamp_asks == 1, (
        f"the hot reload piled up asks behind a hung one: {pg.stamp_asks}")
    pg.step(5_000)                  # past the 8 s timeout + one 3 s tick
    assert not pg.errors, pg.errors[:3]
    assert pg.stamp_asks >= 2, (
        f"a hung /api/asset-stamp pinned the hot reload: {pg.stamp_asks}")
    assert pg.pending()["peak"].get("/api/asset-stamp") == 1, pg.pending()
    assert pg.navs == 1, pg.navs


def test_a_newer_asset_stamp_still_reloads_the_page(make_page):
    # Control for the reload half: the second answer carries a newer mtime.
    pg = make_page(stamp_plan=({"mtime": 100.0}, {"mtime": 200.0}))
    pg.step(1_000)
    assert pg.navs == 1, pg.navs
    pg.step(4_000)
    assert pg.navs >= 2, f"a newer asset stamp did not reload: {pg.navs}"
