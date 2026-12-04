"""
tests/snapshot_panels/test_advisory_badge_poller_s144u654.py
S144-U-654 (s144 uiux): the footer advisory badge's poller
(web/js/main.js setupAdvisoryBadge, /api/advisories every 20 s) asks only
while the badge can be drawn, and recovers from a failed, hung or malformed
answer when it does ask.

Measured on the parent with this file:
- #advisory-badge ships with the `hidden` attribute (web/index.html; its
  visible pill was retired 2026-04-29 and the footer health dot carries the
  advisory signal) and no code removes it - refresh() toggles a CLASS - yet
  the poller asked /api/advisories at load and every 20 s for the page life,
  for a box that is never drawn;
- each ask was a bare fetch with no timeout and no latch, so a hung ask
  stayed pending for good while every tick started ANOTHER one behind it;
- a failed answer left the badge as if just confirmed, and an answer whose
  "advisories" was not a list (or missing) silently read as zero and hid the
  badge;
- the badge is role="button" with no tabindex, so a revived badge could not
  be reached from the keyboard.

Now a hidden badge (the attribute) does not ask; removing the attribute
revives the poll with no JS change. When it asks, the ask and its body read
are aborted after ADVISORY_POLL_TIMEOUT_MS (8 s, the bound S144-U-647..653
gave the other background polls), one ask is out at a time (an inflight
latch cleared in finally), and a failed, hung or malformed answer keeps the
last count but says so in the title. Non-object list entries are skipped.
The badge carries tabindex="0".

Drive path: ?ui_mock=1#home, the conftest WebSocket stub, time on
Playwright's clock (prior art: test_champion_fallback_poller_s144u653.py).
/api/advisories is only asked by this poller. Champion names are public
champion names; advisory ids and messages are synthetic.
Text-first: ask counts and the badge's text, class, title and tabIndex.
"""
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

# Counts the /api/advisories asks the page holds pending at once
# (incremented on the call, decremented when the fetch promise settles, an
# abort included) and keeps the peak.
_COUNT_PENDING = """
(function () {
  const orig = window.fetch.bind(window);
  const st = { now: 0, peak: 0 };
  window.__rcPending = st;
  window.fetch = function (input, init) {
    const url = typeof input === 'string' ? input : ((input && input.url) || '');
    const path = new URL(url, location.href).pathname;
    if (path !== '/api/advisories') return orig(input, init);
    st.now += 1;
    st.peak = Math.max(st.peak, st.now);
    const done = () => { st.now -= 1; };
    const p = orig(input, init);
    p.then(done, done);
    return p;
  };
})();
"""

_TWO_READY = {"advisories": [
    {"id": "adv-1", "status": "ready", "champion": "Jinx", "mode": "aram",
     "message": "Synthetic advisory one."},
    {"id": "adv-2", "status": "ready", "champion": "Ahri", "mode": "sr",
     "message": "Synthetic advisory two."},
    {"id": "adv-3", "status": "completed", "champion": "Lux", "mode": "sr",
     "message": "Synthetic advisory three."},
]}
_ONE_READY = {"advisories": [
    {"id": "adv-9", "status": "ready", "champion": "Lux", "mode": "arena",
     "message": "Synthetic advisory nine."},
]}
_NONE_READY = {"advisories": []}

_STALE_TITLE = ("advisories - last check failed, showing the last answer"
                " - retrying")


class _Page:
    """One dashboard page whose /api/advisories asks are answered by the
    test. plan: one entry per ask, "hang" (parked, never answered by the
    route), "fail" (502), "garbage" (200, not JSON), or a JSON value
    answered as 200; the last entry repeats."""

    def __init__(self, mock_server, pw_browser, plan=(_TWO_READY,)):
        self.plan = list(plan)
        self.asks = 0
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
        # String-glob matcher, one call (RM-1506).
        page.route("**/api/advisories", self._answer)
        page.goto(mock_server.url + "/?ui_mock=1#home",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function("document.body.dataset.view === 'home'",
                               timeout=10_000)
        page.wait_for_timeout(300)

    def _answer(self, route, request):
        self.asks += 1
        step = self.plan[min(self.asks - 1, len(self.plan) - 1)]
        if step == "hang":
            self.parked.append(route)
            return
        if step == "fail":
            route.fulfill(status=502, content_type="application/json",
                          body='{"error": "synthetic"}')
            return
        if step == "garbage":
            route.fulfill(status=200, content_type="application/json",
                          body="<html>not json</html>")
            return
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(step))

    def step(self, ms):
        # 1 s slices, so each timer's promise chain settles before the next
        # one is due.
        for _ in range(ms // 1000):
            self.page.clock.run_for(1000)
            self.page.wait_for_timeout(30)
        self.page.wait_for_timeout(400)

    def revive(self):
        self.page.evaluate(
            "document.getElementById('advisory-badge').removeAttribute('hidden')")

    def rehide(self):
        self.page.evaluate(
            "document.getElementById('advisory-badge').setAttribute('hidden', '')")

    def badge(self):
        return self.page.evaluate(
            "(() => { const b = document.getElementById('advisory-badge');"
            " const c = document.getElementById('advisory-count');"
            " return {count: c.textContent, cls: b.className,"
            "         title: b.getAttribute('title'), tab: b.tabIndex,"
            "         shown: getComputedStyle(b).display !== 'none'}; })()")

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


def _assert_two(b, why=""):
    assert b["count"] == "2", (why, b)
    assert "hidden" not in b["cls"].split(), (why, b)
    assert b["title"] is None, (why, b)


def _assert_two_stale(b, why):
    assert b["count"] == "2", (why, b)
    assert "hidden" not in b["cls"].split(), (why, b)
    assert b["title"] == _STALE_TITLE, (why, b)


def test_a_hidden_badge_does_not_ask(make_page):
    # As shipped: the attribute is on, nothing removes it, nothing is drawn.
    pg = make_page()
    b = pg.badge()
    assert b["shown"] is False, b
    pg.step(61_000)                 # ticks at 20, 40 and 60 s
    assert not pg.errors, pg.errors[:3]
    assert pg.asks == 0, (
        f"a hidden advisory badge asked /api/advisories {pg.asks} times")
    assert pg.badge()["shown"] is False


def test_a_revived_badge_lights_with_the_ready_count(make_page):
    pg = make_page()
    pg.revive()
    pg.step(21_000)                 # the 20 s tick asks
    assert not pg.errors, pg.errors[:3]
    assert pg.asks == 1, pg.asks
    b = pg.badge()
    _assert_two(b)
    assert b["shown"] is True, b
    assert "pulse" in b["cls"].split(), b
    pg.step(20_000)                 # cadence holds at one ask per 20 s
    assert pg.asks == 2, pg.asks


def test_a_rehidden_badge_stops_asking(make_page):
    pg = make_page()
    pg.revive()
    pg.step(21_000)
    assert pg.asks == 1, pg.asks
    pg.rehide()
    pg.step(60_000)
    assert pg.asks == 1, pg.asks


def test_an_answered_none_ready_hides_the_count(make_page):
    pg = make_page(plan=(_TWO_READY, _NONE_READY))
    pg.revive()
    pg.step(21_000)
    _assert_two(pg.badge())
    pg.step(20_000)
    assert not pg.errors, pg.errors[:3]
    b = pg.badge()
    assert b["count"] == "0", b
    assert "hidden" in b["cls"].split(), b
    assert "pulse" not in b["cls"].split(), b
    assert b["title"] is None, b


def test_a_hung_ask_holds_one_then_says_so(make_page):
    # Ask 2 at 40 s hangs and is given up at ~48 s; ask 3 at 60 s answers.
    pg = make_page(plan=(_TWO_READY, "hang", _ONE_READY))
    pg.revive()
    pg.step(21_000)
    _assert_two(pg.badge())
    pg.step(22_000)                 # ask 2 at 40 s hangs
    assert pg.asks == 2, pg.asks
    pg.step(8_000)                  # given up at ~48 s
    _assert_two_stale(pg.badge(), "a hung ask kept the badge as confirmed")
    assert pg.asks == 2, (
        f"the advisory poller piled up asks: {pg.asks}")
    assert pg.pending()["peak"] == 1, pg.pending()
    pg.step(10_000)                 # ask 3 at 60 s answers
    assert not pg.errors, pg.errors[:3]
    b = pg.badge()
    assert b["count"] == "1" and b["title"] is None, b


def test_a_still_hung_ask_is_not_stacked_behind(make_page):
    pg = make_page(plan=("hang",))
    pg.revive()
    pg.step(81_000)                 # ticks at 20, 40, 60 and 80 s
    assert not pg.errors, pg.errors[:3]
    assert pg.asks >= 3, pg.asks
    assert pg.pending()["peak"] == 1, (
        f"hung /api/advisories asks stacked up: {pg.pending()}")
    b = pg.badge()
    assert b["count"] == "0", b
    assert b["title"] == _STALE_TITLE, b


def test_a_failed_ask_keeps_the_count_and_says_so(make_page):
    pg = make_page(plan=(_TWO_READY, "fail", _TWO_READY))
    pg.revive()
    pg.step(21_000)
    _assert_two(pg.badge())
    pg.step(20_000)                 # the second ask fails
    _assert_two_stale(pg.badge(), "a failed ask")
    pg.step(20_000)                 # the third answers
    assert not pg.errors, pg.errors[:3]
    _assert_two(pg.badge(), "a good answer after a failure")


@pytest.mark.parametrize("bad", [
    "garbage", None, [1, 2], "a string", {},
    {"advisories": "two"},
    {"advisories": {"adv-1": {"status": "ready"}}},
    {"advisories": None},
])
def test_a_malformed_answer_keeps_the_count_and_says_so(make_page, bad):
    pg = make_page(plan=(_TWO_READY, bad, _TWO_READY))
    pg.revive()
    pg.step(21_000)
    _assert_two(pg.badge())
    pg.step(20_000)                 # the second answer is malformed
    _assert_two_stale(pg.badge(), f"a malformed answer {bad!r}")
    pg.step(20_000)
    assert not pg.errors, pg.errors[:3]
    _assert_two(pg.badge(), "a good answer after a malformed one")


def test_non_object_entries_are_skipped(make_page):
    plan = ({"advisories": [None, 5, "ready", ["ready"],
                            {"id": "adv-1", "status": "ready",
                             "champion": "Jinx", "mode": "aram",
                             "message": "Synthetic."}]},)
    pg = make_page(plan=plan)
    pg.revive()
    pg.step(21_000)
    assert not pg.errors, pg.errors[:3]
    b = pg.badge()
    assert b["count"] == "1", b
    assert b["title"] is None, b


def test_a_revived_badge_is_reachable_from_the_keyboard(make_page):
    pg = make_page()
    assert pg.badge()["tab"] == 0, pg.badge()
    pg.revive()
    pg.step(21_000)
    pg.page.focus("#advisory-badge")
    assert pg.page.evaluate(
        "document.activeElement && document.activeElement.id") == \
        "advisory-badge"
    pg.page.keyboard.press("Enter")
    pg.page.wait_for_timeout(200)
    assert not pg.errors, pg.errors[:3]
    toast = pg.page.evaluate(
        "(() => { const t = document.getElementById('advisory-toast');"
        " return t ? {cls: t.className, text: t.textContent} : null; })()")
    assert toast is not None and "show" in toast["cls"].split(), toast
    assert "Synthetic advisory two." in toast["text"], toast
    assert "pulse" not in pg.badge()["cls"].split()
