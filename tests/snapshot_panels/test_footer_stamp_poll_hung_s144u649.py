"""
tests/snapshot_panels/test_footer_stamp_poll_hung_s144u649.py
S144-U-649 (s144 uiux): the footer build stamp and the auto-reload poll in
web/js/main.js (autoReload -> check / fetchRcVersion) recover from a failed
or hung answer.

check() runs every 4 s. Measured on the parent with this file:
- it AWAITED fetchRcVersion's bare /api/health fetch before it asked
  /api/ui-version, with no timeout and no latch. A hung /api/health ask
  therefore held the ui-version poll for good: the footer stamp was never
  painted, the auto-reload on a new asset hash never fired, and every 4 s
  tick started ANOTHER pending /api/health ask behind the hung one;
- a hung /api/ui-version ask piled up the same way, one more per tick;
- a first /api/health ask that failed (5xx) left the RC version off the
  stamp for the page life: the stamp is painted once, on the first
  ui-version answer, and a later /api/health answer set rcVer but never
  repainted it.

Now both asks are bounded by STATE_POLL_TIMEOUT_MS (8 s, the bound
S144-U-647 / U-648 gave the /api/state pollers; it covers the body read),
each holds an inflight latch cleared in its finally, the version ask runs
beside the ui-version poll instead of in front of it, and a version that
lands after the first stamp repaints it.

Drive path: ?ui_mock=1#home, the conftest WebSocket stub, time on
Playwright's clock. Each /api/health ask from fetchRcVersion is tagged by an
init script that reads the caller's name off the stack (prior art:
test_http_fallback_hung_pair_s144u648.py); other /api/health askers fall
through to the mock server. Values are synthetic. Text-first: ask counts
and the stamp's text.
"""
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_RC_VERSION = "9.8.7"
_UI_HASH = "0a1b2c3d"
_UI_HASH_NEW = "4e5f6a7b"

# Tags every /api/health ask with its caller, read off the stack (which
# runs synchronously from the poll function up to the fetch).
_TAG_CALLER = """
(function () {
  const orig = window.fetch.bind(window);
  window.fetch = function (input, init) {
    const url = typeof input === 'string' ? input : ((input && input.url) || '');
    if (!url.split('?')[0].endsWith('/api/health')) return orig(input, init);
    const stack = new Error().stack || '';
    const opts = Object.assign({}, init || {});
    const h = new Headers(opts.headers || {});
    h.set('x-rc-test-caller',
          /\\bfetchRcVersion\\b/.test(stack) ? 'fetchRcVersion' : 'other');
    opts.headers = h;
    return orig(input, opts);
  };
})();
"""


class _Page:
    """One dashboard page whose fetchRcVersion /api/health asks and
    /api/ui-version asks are answered by the test. hang_* = how many of the
    first asks are parked (never answered by the route); fail_health = how
    many asks after those get a 500; ui_hashes = the hash per ui-version
    answer (the last one repeats)."""

    def __init__(self, mock_server, pw_browser, hang_health=0, fail_health=0,
                 hang_ui=0, ui_hashes=(_UI_HASH,)):
        self.hang_health = hang_health
        self.fail_health = fail_health
        self.hang_ui = hang_ui
        self.ui_hashes = list(ui_hashes)
        self.health_asks = 0
        self.ui_asks = 0
        self.ui_answers = 0
        self.navs = 0
        self.parked: list = []
        self.errors: list[str] = []
        mock_server._store["data"] = {}
        self.ctx = pw_browser.new_context(
            ignore_https_errors=True, viewport={"width": 1920, "height": 920})
        page = self.page = self.ctx.new_page()
        page.clock.install()
        page.add_init_script(_WS_STUB)
        page.add_init_script(_TAG_CALLER)
        page.on("pageerror", lambda err: self.errors.append(str(err)))
        page.on("framenavigated", self._nav)
        # String-glob matchers, one call each (RM-1506).
        page.route("**/api/health", self._health)
        page.route("**/api/ui-version", self._ui)
        page.goto(mock_server.url + "/?ui_mock=1#home",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function("document.body.dataset.view === 'home'",
                               timeout=10_000)
        page.wait_for_timeout(300)

    def _nav(self, frame):
        if frame == self.page.main_frame:
            self.navs += 1

    def _health(self, route, request):
        if request.headers.get("x-rc-test-caller") != "fetchRcVersion":
            route.fallback()
            return
        self.health_asks += 1
        n = self.health_asks
        if n <= self.hang_health:
            self.parked.append(route)
            return
        if n <= self.hang_health + self.fail_health:
            route.fulfill(status=500, content_type="application/json",
                          body='{"error": "synthetic"}')
            return
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps({"alive": True,
                                       "rc_version": _RC_VERSION}))

    def _ui(self, route, request):
        self.ui_asks += 1
        if self.ui_asks <= self.hang_ui:
            self.parked.append(route)
            return
        i = min(self.ui_answers, len(self.ui_hashes) - 1)
        self.ui_answers += 1
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps({"v": self.ui_hashes[i]}))

    def step(self, ms):
        # 1 s slices, so each timer's promise chain settles before the next
        # one is due.
        for _ in range(ms // 1000):
            self.page.clock.run_for(1000)
            self.page.wait_for_timeout(30)
        self.page.wait_for_timeout(400)

    def stamp(self):
        return self.page.evaluate(
            "(() => { const e = document.querySelector('footer .ui-version');"
            " return e ? e.textContent : null; })()")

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


_FULL = f"RC {_RC_VERSION} \u00b7 ui {_UI_HASH}"


def test_answered_asks_stamp_once_and_keep_the_four_second_cadence(make_page):
    # Control: the version is asked once, the ui hash every 4 s.
    pg = make_page()
    pg.step(1_000)
    assert pg.stamp() == _FULL, pg.stamp()
    pg.step(20_000)
    assert not pg.errors, pg.errors[:3]
    assert pg.health_asks == 1, pg.health_asks
    assert pg.ui_asks >= 5, pg.ui_asks
    assert pg.navs == 1, pg.navs
    assert pg.stamp() == _FULL, pg.stamp()


def test_a_hung_version_ask_does_not_hold_the_stamp_or_pile_up(make_page):
    pg = make_page(hang_health=1)
    pg.step(1_000)
    # The ui hash paints while the version ask is still pending.
    assert pg.stamp() == f"ui {_UI_HASH}", (
        f"a hung /api/health held the footer stamp: {pg.stamp()!r}")
    pg.step(6_000)
    # Ticks at 4 s start no second version ask behind the pending one, and
    # the ui-version poll keeps its cadence.
    assert pg.health_asks == 1, (
        f"fetchRcVersion piled up asks behind a hung one: {pg.health_asks}")
    assert pg.ui_asks >= 2, pg.ui_asks
    pg.step(6_000)                  # past the 8 s timeout + one 4 s tick
    assert not pg.errors, pg.errors[:3]
    assert pg.health_asks >= 2, (
        f"a hung /api/health pinned the version ask: {pg.health_asks}")
    assert pg.stamp() == _FULL, pg.stamp()


def test_a_failed_first_version_ask_is_repainted_when_one_answers(make_page):
    pg = make_page(fail_health=1)
    pg.step(1_000)
    assert pg.stamp() == f"ui {_UI_HASH}", pg.stamp()
    pg.step(5_000)
    assert not pg.errors, pg.errors[:3]
    assert pg.health_asks >= 2, pg.health_asks
    assert pg.stamp() == _FULL, (
        f"the RC version never reached the stamp: {pg.stamp()!r}")


def test_a_hung_ui_version_ask_holds_one_then_is_given_up(make_page):
    pg = make_page(hang_ui=1)
    pg.step(7_000)
    assert pg.ui_asks == 1, (
        f"check piled up ui-version asks behind a hung one: {pg.ui_asks}")
    assert pg.stamp() is None, pg.stamp()
    pg.step(6_000)                  # past the 8 s timeout + one 4 s tick
    assert not pg.errors, pg.errors[:3]
    assert pg.ui_asks >= 2, (
        f"a hung /api/ui-version pinned the poll: {pg.ui_asks}")
    assert pg.stamp() == _FULL, pg.stamp()


def test_a_new_asset_hash_still_reloads_the_page(make_page):
    # Control for the reload half: the second answer carries a new hash.
    pg = make_page(ui_hashes=(_UI_HASH, _UI_HASH_NEW))
    pg.step(1_000)
    assert pg.stamp() == _FULL, pg.stamp()
    assert pg.navs == 1, pg.navs
    pg.step(5_000)
    assert pg.navs >= 2, f"a new asset hash did not reload: {pg.navs}"
