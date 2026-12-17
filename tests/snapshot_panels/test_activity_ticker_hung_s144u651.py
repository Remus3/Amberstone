"""
tests/snapshot_panels/test_activity_ticker_hung_s144u651.py
S144-U-651 (s144 uiux): the footer activity ticker (web/js/main.js
refreshActivity, /api/activity?limit=6 every 10 s and after each /api/input
answer) recovers from a failed, hung or malformed answer.

Measured on the parent with this file:
- the poller fired a bare fetch with no timeout and no latch, so a hung
  /api/activity ask stayed pending for good while every 10 s tick started
  ANOTHER one behind it;
- a failed (non-200) or hung ask was swallowed, so the line kept the last
  good events and the done/total count as if they were current ("-" and
  "0/0" before the first answer);
- an `events` value that is not a list (a string) was sliced and iterated
  character by character into junk "?" rows.

Now the ask and its body read are aborted after ACTIVITY_POLL_TIMEOUT_MS
(8 s, the bound S144-U-647..650 gave the other background polls), one ask
is out at a time (an inflight latch cleared in finally), and a failed,
hung or malformed answer paints "(activity unavailable - retrying)" and a
"?" count until the next answer repaints the ticker.

Drive path: ?ui_mock=1#home, the conftest WebSocket stub, time on
Playwright's clock (prior art: test_health_dot_hot_reload_hung_s144u650.py).
/api/activity is only asked by this poller. Values are synthetic.
Text-first: ask counts, the ticker's text, its row count and its count text.
"""
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

# Counts the /api/activity asks the page holds pending at once (incremented
# on the call, decremented when the fetch promise settles, an abort
# included) and keeps the peak.
_COUNT_PENDING = """
(function () {
  const orig = window.fetch.bind(window);
  const st = { now: 0, peak: 0 };
  window.__rcPending = st;
  window.fetch = function (input, init) {
    const url = typeof input === 'string' ? input : ((input && input.url) || '');
    const path = new URL(url, location.href).pathname;
    if (path !== '/api/activity') return orig(input, init);
    st.now += 1;
    st.peak = Math.max(st.peak, st.now);
    const done = () => { st.now -= 1; };
    const p = orig(input, init);
    p.then(done, done);
    return p;
  };
})();
"""

_UNAVAILABLE = "(activity unavailable - retrying)"


def _events(tag):
    return {
        "events": [
            {"ts": f"2026-12-04T10:15:3{i}", "op": f"{tag}_op_{i}",
             "event": "completed", "task_id": f"t-{tag}-{i}",
             "owner_agent": 1}
            for i in range(4)
        ],
        "snapshot": {"total": 9, "by_status": {"completed": 7}},
    }


_OK_A = _events("alpha")
_OK_B = _events("beta")


class _Page:
    """One dashboard page whose /api/activity asks are answered by the
    test. plan: one entry per ask, "hang" (parked, never answered by the
    route), "fail" (500), or a dict answered as JSON 200; the last entry
    repeats."""

    def __init__(self, mock_server, pw_browser, plan=(_OK_A,)):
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
        page.route("**/api/activity*", self._activity)
        page.goto(mock_server.url + "/?ui_mock=1#home",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function("document.body.dataset.view === 'home'",
                               timeout=10_000)
        page.wait_for_timeout(300)

    def _activity(self, route, request):
        self.asks += 1
        step = self.plan[min(self.asks - 1, len(self.plan) - 1)]
        if step == "hang":
            self.parked.append(route)
            return
        if step == "fail":
            route.fulfill(status=500, content_type="application/json",
                          body='{"error": "synthetic"}')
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

    def ticker(self):
        return self.page.evaluate(
            "(() => { const l = document.getElementById('activity-line');"
            " const c = document.getElementById('activity-count');"
            " return {text: l ? l.textContent : null,"
            "         rows: l ? l.querySelectorAll('.activity-event').length : -1,"
            "         ops: l ? Array.from(l.querySelectorAll('.ev-op'))"
            "                    .map(n => n.textContent) : [],"
            "         count: c ? c.textContent : null}; })()")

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


def test_answered_asks_paint_three_rows_and_keep_their_cadence(make_page):
    # Control: three rows, the done/total count, an ask every 10 s.
    pg = make_page(plan=(_OK_A,))
    pg.step(1_000)
    t = pg.ticker()
    assert t["rows"] == 3, t
    assert t["ops"] == ["alpha_op_0", "alpha_op_1", "alpha_op_2"], t
    assert t["count"] == "7/9", t
    pg.step(30_000)                 # ticks at 10, 20 and 30 s
    assert not pg.errors, pg.errors[:3]
    assert pg.asks == 4, pg.asks
    assert pg.ticker()["rows"] == 3, pg.ticker()


def test_a_hung_ask_holds_one_then_paints_unavailable(make_page):
    # Two hung asks, then an answer. The page clock also runs in real time
    # between slices, so the checks sit in windows, not on one instant:
    # ask 1 at 0 s is given up at 8 s, ask 2 at 10 s hangs until 18 s, and
    # ask 3 at 20 s answers.
    pg = make_page(plan=("hang", "hang", _OK_B))
    pg.step(5_000)
    assert pg.asks == 1, (
        f"the ticker piled up asks behind a hung one: {pg.asks}")
    pg.step(7_000)                  # past the first timeout, ask 2 hangs
    t = pg.ticker()
    assert t["text"] == _UNAVAILABLE, (
        f"a hung /api/activity left the ticker as it was: {t}")
    assert t["rows"] == 0 and t["count"] == "?", t
    assert pg.asks == 2, pg.asks
    assert pg.pending()["peak"] == 1, pg.pending()
    pg.step(8_000)                  # ask 3 answers
    assert not pg.errors, pg.errors[:3]
    assert pg.asks >= 3, pg.asks
    t = pg.ticker()
    assert t["ops"] == ["beta_op_0", "beta_op_1", "beta_op_2"], t
    assert t["count"] == "7/9", t


def test_a_still_hung_ask_is_not_stacked_behind(make_page):
    # Every ask hangs: one pending at a time, never one per tick on top.
    pg = make_page(plan=("hang",))
    pg.step(41_000)                 # ticks at 0, 10, 20, 30 and 40 s
    assert not pg.errors, pg.errors[:3]
    assert pg.asks >= 4, pg.asks
    assert pg.pending()["peak"] == 1, (
        f"hung /api/activity asks stacked up: {pg.pending()}")
    assert pg.ticker()["text"] == _UNAVAILABLE, pg.ticker()


def test_a_failed_ask_does_not_keep_stale_rows(make_page):
    pg = make_page(plan=(_OK_A, "fail", _OK_B))
    pg.step(1_000)
    assert pg.ticker()["rows"] == 3, pg.ticker()
    pg.step(10_000)                 # the second ask fails
    t = pg.ticker()
    assert t["rows"] == 0 and t["text"] == _UNAVAILABLE, (
        f"a failed /api/activity kept the last rows: {t}")
    assert t["count"] == "?", t
    pg.step(10_000)                 # the third answers
    assert not pg.errors, pg.errors[:3]
    assert pg.ticker()["ops"][0] == "beta_op_0", pg.ticker()


def test_a_non_list_events_answer_paints_no_junk_rows(make_page):
    pg = make_page(plan=(_OK_A, {"events": "abc", "snapshot": {}}, _OK_B))
    pg.step(1_000)
    assert pg.ticker()["rows"] == 3, pg.ticker()
    pg.step(10_000)                 # the second answer is malformed
    t = pg.ticker()
    assert t["rows"] == 0 and t["text"] == _UNAVAILABLE, (
        f"a malformed /api/activity answer painted junk rows: {t}")
    pg.step(10_000)
    assert not pg.errors, pg.errors[:3]
    assert pg.ticker()["rows"] == 3, pg.ticker()


def test_an_empty_list_still_says_no_events_yet(make_page):
    # Control: an answered empty list is not a failure.
    pg = make_page(plan=({"events": [], "snapshot": {"total": 0}},))
    pg.step(1_000)
    t = pg.ticker()
    assert t["text"] == "(no events yet)", t
    assert t["count"] == "0/0", t
