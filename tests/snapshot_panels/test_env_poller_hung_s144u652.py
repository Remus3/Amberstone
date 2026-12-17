"""
tests/snapshot_panels/test_env_poller_hung_s144u652.py
S144-U-652 (s144 uiux): the /api/env poller (web/js/main.js refreshEnv,
every 15 s and after an analyze or an /api/input answer) recovers from a
failed, hung or malformed answer.

It paints five things: the RC_COACH_ADAPTATION flag (#adapt-flag-val), the
warm-session dot (#warm-indicator), the latency footer
(#input-latency-footer), the analyze footer (#analyze-footer) and the
adaptation notice (#adapt-notice).

Measured on the parent with this file:
- the poller fired a bare fetch with no timeout and no latch, so a hung
  /api/env ask stayed pending for good while every 15 s tick started
  ANOTHER one behind it;
- a non-200 answer was read as an empty env, so it painted "0 (hints NOT
  wired)", a cold dot, "latency -" and "analyze idle" as if they were the
  current state;
- a hung or unparseable answer only repainted the flag "?", so the latency
  and analyze footers and the "refreshing" notice kept the last good values
  as if current;
- a JSON null answer threw inside the paint (caught, flag "?" only).

Now the ask and its body read are aborted after ENV_POLL_TIMEOUT_MS (8 s,
the bound S144-U-647..651 gave the other background polls), one ask is out
at a time (an inflight latch cleared in finally), and a failed, hung or
non-object answer paints paintEnvUnavailable (flag "?", "latency ?",
"analyze ?", the dot neither warm nor pending with a "status unavailable"
title, the notice hidden) until the next answer repaints them.

Drive path: ?ui_mock=1#home, the conftest WebSocket stub, time on
Playwright's clock (prior art: test_activity_ticker_hung_s144u651.py).
/api/env is only asked by this poller. Values are synthetic.
Text-first: ask counts and the five elements' text, class and title.
The footer and notice separators are ASCII " - " (were U+00B7).
"""
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

# Counts the /api/env asks the page holds pending at once (incremented on
# the call, decremented when the fetch promise settles, an abort included)
# and keeps the peak.
_COUNT_PENDING = """
(function () {
  const orig = window.fetch.bind(window);
  const st = { now: 0, peak: 0 };
  window.__rcPending = st;
  window.fetch = function (input, init) {
    const url = typeof input === 'string' ? input : ((input && input.url) || '');
    const path = new URL(url, location.href).pathname;
    if (path !== '/api/env') return orig(input, init);
    st.now += 1;
    st.peak = Math.max(st.peak, st.now);
    const done = () => { st.now -= 1; };
    const p = orig(input, init);
    p.then(done, done);
    return p;
  };
})();
"""

_UNAVAILABLE_TITLE = "status unavailable - retrying"


def _env(avg_ms, state="pending", fires_in=95):
    return {
        "RC_COACH_ADAPTATION": "1",
        "warm_agent7": {"warm": True, "turns": 3, "idle_sec": 12},
        "input_latency": {"n": 7, "avg_ms": avg_ms, "p95_ms": avg_ms + 400},
        "auto_analyze": {"state": state, "fires_in_sec": fires_in,
                         "running_sec": 4},
    }


_OK_A = _env(1600)                      # slow latency, analyze pending
_OK_B = _env(900, state="running")      # fast latency, analyze running


class _Page:
    """One dashboard page whose /api/env asks are answered by the test.
    plan: one entry per ask, "hang" (parked, never answered by the route),
    "fail" (500), "garbage" (200, not JSON), or a JSON value answered as
    200; the last entry repeats."""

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
        page.route("**/api/env", self._env)
        page.goto(mock_server.url + "/?ui_mock=1#home",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function("document.body.dataset.view === 'home'",
                               timeout=10_000)
        page.wait_for_timeout(300)

    def _env(self, route, request):
        self.asks += 1
        step = self.plan[min(self.asks - 1, len(self.plan) - 1)]
        if step == "hang":
            self.parked.append(route)
            return
        if step == "fail":
            route.fulfill(status=500, content_type="application/json",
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

    def env(self):
        return self.page.evaluate(
            "(() => { const g = (id) => document.getElementById(id);"
            " const f = g('adapt-flag-val'), w = g('warm-indicator'),"
            "       l = g('input-latency-footer'), a = g('analyze-footer'),"
            "       n = g('adapt-notice');"
            " return {flag: f ? f.textContent : null,"
            "         flagOn: f ? f.classList.contains('on') : null,"
            "         warm: w ? Array.from(w.classList).filter("
            "                 c => c === 'warm' || c === 'pending') : null,"
            "         warmTitle: w ? w.title : null,"
            "         latency: l ? l.textContent : null,"
            "         latencyCls: l ? Array.from(l.classList).filter("
            "                 c => c === 'slow' || c === 'severe') : null,"
            "         analyze: a ? a.textContent : null,"
            "         analyzeCls: a ? Array.from(a.classList).filter("
            "                 c => c === 'pending' || c === 'running') : null,"
            "         notice: n ? n.textContent : null,"
            "         noticeHidden: n ? n.classList.contains('hidden') : null};"
            " })()")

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


def _assert_unavailable(e, why):
    assert e["flag"] == "?" and not e["flagOn"], (why, e)
    assert e["latency"] == "latency ?" and e["latencyCls"] == [], (why, e)
    assert e["analyze"] == "analyze ?" and e["analyzeCls"] == [], (why, e)
    assert e["warm"] == [] and e["warmTitle"] == _UNAVAILABLE_TITLE, (why, e)
    assert e["noticeHidden"] is True, (why, e)


def _assert_ok_a(e):
    assert e["flag"] == "1 (coaches using hints)" and e["flagOn"], e
    assert e["latency"] == "latency avg 1600ms - p95 2000ms - n=7", e
    assert e["latencyCls"] == ["slow"], e
    assert e["analyze"] == "analyze in 1:35", e
    assert e["analyzeCls"] == ["pending"], e
    assert e["warm"] == ["warm"], e
    assert e["warmTitle"].startswith("warm - 3 turn(s)"), e
    assert e["noticeHidden"] is False, e
    assert e["notice"] == "stats 1 match stale - refreshing in 1:35", e


def test_answered_asks_paint_every_field_and_keep_their_cadence(make_page):
    # Control: every field painted, an ask every 15 s.
    pg = make_page(plan=(_OK_A,))
    pg.step(1_000)
    _assert_ok_a(pg.env())
    pg.step(30_000)                 # ticks at 15 and 30 s
    assert not pg.errors, pg.errors[:3]
    assert pg.asks == 3, pg.asks
    assert pg.env()["flag"] == "1 (coaches using hints)", pg.env()


def test_a_hung_ask_holds_one_then_paints_unavailable(make_page):
    # Ask 1 at 0 s hangs and is given up at 8 s; ask 2 at 15 s answers.
    # The page clock also runs in real time between slices, so the checks
    # sit in windows, not on one instant.
    pg = make_page(plan=(_OK_A, "hang", _OK_B))
    pg.step(1_000)
    _assert_ok_a(pg.env())
    pg.step(18_000)                 # ask 2 at 15 s hangs
    assert pg.asks == 2, pg.asks
    pg.step(8_000)                  # ask 2 given up at ~23 s
    _assert_unavailable(pg.env(), "a hung /api/env kept the last values")
    assert pg.asks == 2, (
        f"the env poller piled up asks behind a hung one: {pg.asks}")
    assert pg.pending()["peak"] == 1, pg.pending()
    pg.step(5_000)                  # ask 3 at 30 s answers
    assert not pg.errors, pg.errors[:3]
    e = pg.env()
    assert e["latency"].startswith("latency avg 900ms"), e
    assert e["latencyCls"] == [] and e["analyzeCls"] == ["running"], e
    assert e["flag"] == "1 (coaches using hints)", e


def test_a_still_hung_ask_is_not_stacked_behind(make_page):
    # Every ask hangs: one pending at a time, never one per tick on top.
    pg = make_page(plan=("hang",))
    pg.step(61_000)                 # ticks at 0, 15, 30, 45 and 60 s
    assert not pg.errors, pg.errors[:3]
    assert pg.asks >= 3, pg.asks
    assert pg.pending()["peak"] == 1, (
        f"hung /api/env asks stacked up: {pg.pending()}")
    _assert_unavailable(pg.env(), "every /api/env ask hung")


def test_a_failed_ask_does_not_paint_an_empty_env(make_page):
    pg = make_page(plan=(_OK_A, "fail", _OK_A))
    pg.step(1_000)
    _assert_ok_a(pg.env())
    pg.step(15_000)                 # the second ask fails
    e = pg.env()
    assert e["flag"] != "0 (hints NOT wired)", (
        f"a failed /api/env painted the flag as unwired: {e}")
    _assert_unavailable(e, "a failed /api/env")
    pg.step(15_000)                 # the third answers
    assert not pg.errors, pg.errors[:3]
    _assert_ok_a(pg.env())


@pytest.mark.parametrize("bad", ["garbage", None, [1, 2], "a string"])
def test_a_malformed_answer_paints_unavailable(make_page, bad):
    pg = make_page(plan=(_OK_A, bad, _OK_A))
    pg.step(1_000)
    _assert_ok_a(pg.env())
    pg.step(15_000)                 # the second answer is malformed
    _assert_unavailable(pg.env(), f"a malformed /api/env answer {bad!r}")
    pg.step(15_000)
    assert not pg.errors, pg.errors[:3]
    _assert_ok_a(pg.env())


def test_an_empty_env_object_is_not_a_failure(make_page):
    # Control: an answered {} is a real (if bare) env, painted as before.
    pg = make_page(plan=({},))
    pg.step(1_000)
    e = pg.env()
    assert e["flag"] == "0 (hints NOT wired)", e
    assert e["latency"] == "latency -", e
    assert e["analyze"] == "analyze idle", e
    assert e["warm"] == [] and e["warmTitle"] == "cold (first send will warm)", e
    assert e["noticeHidden"] is True, e
