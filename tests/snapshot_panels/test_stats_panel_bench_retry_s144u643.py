"""
tests/snapshot_panels/test_stats_panel_bench_retry_s144u643.py
S144-U-643 (s144 uiux): the overlay "You vs rank average" mini-panel
(web/js/panels/stats_panel.js _fetchBench, GET /api/rank-tier-bench) fills
its Avg column after a failed or hung benchmark answer, and a busy overlay
no longer re-asks a failed key on every live tick.

Before: the module marked its (tier, mode, bracket) key in flight and
cleared the mark only when the request answered, and the panel asks only
from a render (a live tick, a rank-tier or role setting change), so
  (a) a request that never answered pinned the key for the page life: the
      Avg column stayed "-", and every later tick returned at the mark;
  (b) a failed answer (the route's 500 "internal error", a network error,
      an ok:false body) cleared the mark but asked nobody to render again,
      so a quiet overlay (no further tick) never asked again;
  (c) on a busy overlay every tick re-asked a failed key at once, with no
      back-off: one request per live tick while the route is failing.
Now the fetch runs through web/js/lib/guarded_fetch.js (S144-U-633): a
request settles as failed after 15 s (aborted), the key is held off for
15 s, then the panel re-renders from its last live block on its own, at
most 3 times in a row; after that the next tick past the back-off asks
again.

Drive path: /?ui_mock=1&mode=sr&overlay=1 (the overlay shell), the gold
rank tier set in localStorage, and renderStatsPanel called with a derived
live block (the ui_mock fixture carries the raw Live Client envelope, which
the panel's hp_max gate rejects, so the page never asks on its own).
/api/rank-tier-bench is answered by page.route with the gold SR seed cell
in the route's documented shape, /api/state is refused (no live tick) and
time moves with Playwright's clock. Text-first: the hit count and the Avg
column's text. No pixels; no game, match or player id anywhere (RM-906).
S144-Q-524: every step waits for the answers it asked for, not a fixed time,
and each test also runs with every answer kept back 1500 ms ("held").
"""
import json

import pytest

from tests.snapshot_panels._answer_watch import (
    WATCH_ANSWERS,
    close_watched,
    settle_answers,
)
from tests.snapshot_panels.conftest import _WS_STUB

_QUERY = "/?ui_mock=1&mode=sr&overlay=1"
_ROUTE = "/api/rank-tier-bench"
_HOLD_MS = 1500

# A derived live block (dashboard/_liveclient.liveclient_summary shape):
# 10:00 game clock, so the "mid" bracket.
_LC = {"hp_max": 1000, "level": 9, "cs": 61, "kda": "4/2/6",
       "game_time_s": 600, "kill_participation_pct": "55%"}

# One live tick: the call main.js makes on a state envelope.
_TICK = """async (lc) => {
  localStorage.setItem('rc-pgr-rank-tier', 'gold');
  const m = await import('/js/panels/stats_panel.js');
  m.renderStatsPanel(lc, { mode: 'sr' });
  return true;
}"""

# The Avg column, LVL / CS / KDA / KP.
_BENCH = """() => {
  const mount = document.getElementById('am-statspanel');
  if (!mount || mount.hidden) return null;
  return Array.from(mount.querySelectorAll('.sp-row .sp-bench-cell'))
    .map(e => e.textContent).join(' ');
}"""

_EMPTY = "- - - -"
_FILLED = "- 205 2.5 58"


def _body():
    # The gold SR seed cell (data/rank_tiers/rank_tier_averages.seed.json)
    # in the route's 200 shape (dashboard/routes_bench_rank_tier.py).
    return json.dumps({
        "ok": True, "tier": "gold", "mode": "SR", "bracket": "mid",
        "role": "all", "source": "static", "n": 3,
        "stats": {"cs": {"avg": 205}, "kda": {"avg": 2.5},
                  "kp": {"avg": 58}},
        "cached": False, "elapsed_ms": 0})


class _Page:
    """One overlay page. verdicts lists the answers in ask order
    ("ok" | "fail" | "neterr" | "okfalse" | "hang"); past the list every
    ask is answered ok. hold_ms keeps back every answer but a hung one."""

    def __init__(self, mock_server, pw_browser, verdicts, hold_ms=0):
        self.verdicts = tuple(verdicts)
        self.hold_ms = hold_ms
        self.hits = 0
        self.parked = {}  # ordinal of the request -> its route
        self.errors: list[str] = []
        mock_server._store["data"] = {}
        self.ctx = pw_browser.new_context(
            ignore_https_errors=True, viewport={"width": 1920, "height": 920})
        page = self.page = self.ctx.new_page()
        page.clock.install()
        page.add_init_script(_WS_STUB)
        page.add_init_script(WATCH_ANSWERS)
        page.on("pageerror", lambda err: self.errors.append(str(err)))
        # String-glob matchers, one call each (RM-1506).
        page.route("**/api/rank-tier-bench*", self._answer)
        page.route("**/api/state", lambda route, _request: route.abort())
        page.goto(mock_server.url + _QUERY, wait_until="domcontentloaded",
                  timeout=15_000)
        page.wait_for_function(
            "document.querySelector('#am-sub') && "
            "document.querySelector('#am-sub').dataset.amState"
            " === 'live'",
            timeout=10_000,
        )
        self.tick()

    def _answer(self, route, request):
        self.hits += 1
        n = self.hits
        verdict = self.verdicts[n - 1] if n <= len(self.verdicts) else "ok"
        if verdict == "hang":
            self.parked[n - 1] = route   # never fulfilled
            return
        if self.hold_ms:
            self.page.wait_for_timeout(self.hold_ms)
        if verdict == "neterr":
            route.abort("failed")
            return
        if verdict == "fail":
            route.fulfill(status=500, content_type="application/json",
                          body=json.dumps({"ok": False,
                                           "error": "internal error - see logs"}))
            return
        if verdict == "okfalse":
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps({"ok": False}))
            return
        route.fulfill(status=200, content_type="application/json",
                      body=_body())

    def settle(self, quiet_ms=100):
        # Every answer but a hung one is in, and the page has taken it.
        settle_answers(self.page, _ROUTE, self.parked, quiet_ms)

    def step(self, ms):
        # 1 s slices, so each timer's promise chain settles before the next
        # one is due.
        for _ in range(ms // 1000):
            self.page.clock.run_for(1000)
            self.settle(quiet_ms=20)
        self.settle()

    def tick(self):
        self.page.evaluate(_TICK, _LC)
        self.settle()

    def read(self):
        return self.hits, self.page.evaluate(_BENCH)

    def close(self):
        close_watched(self.ctx, self.page, list(self.parked.values()))


# ---- (a) / (b): a failed or hung first answer on a quiet overlay ---------

_FIRST = ("fail", "neterr", "okfalse", "hang")


@pytest.fixture(scope="module", params=[0, _HOLD_MS], ids=["at_once", "held"])
def hold_ms(request):
    return request.param


@pytest.fixture(scope="module")
def measured():
    return {}


def _first(measured, mock_server, pw_browser, kind, hold_ms):
    # One page load per case, kept even when it raised, so a red case costs
    # one load, not one per test.
    case = (kind, hold_ms)
    if case not in measured:
        pg = None
        try:
            pg = _Page(mock_server, pw_browser, (kind,), hold_ms)
            reads = [pg.read()]
            for ms in (5_000, 30_000):
                pg.step(ms)
                reads.append(pg.read())
            # Raised below; an assert here reads as swallowed by the except.
            measured[case] = AssertionError(pg.errors[:3]) if pg.errors else reads
        except Exception as exc:  # noqa: BLE001 - re-raised per test below
            measured[case] = exc
        finally:
            if pg is not None:
                pg.close()
    if isinstance(measured[case], Exception):
        raise measured[case]
    return measured[case]


@pytest.mark.parametrize("kind", _FIRST)
def test_a_failed_or_hung_first_answer_leaves_the_avg_column_empty(
        measured, hold_ms, mock_server, pw_browser, kind):
    reads = _first(measured, mock_server, pw_browser, kind, hold_ms)
    assert reads[0] == (1, _EMPTY), reads
    assert reads[1] == (1, _EMPTY), (
        f"{kind}: asked again inside the 15 s window: {reads}")


@pytest.mark.parametrize("kind", _FIRST)
def test_the_panel_asks_again_and_fills_on_a_quiet_overlay(
        measured, hold_ms, mock_server, pw_browser, kind):
    reads = _first(measured, mock_server, pw_browser, kind, hold_ms)
    assert reads[2] == (2, _FILLED), (
        f"{kind}: expected exactly one re-ask and a filled Avg column by "
        f"35 s with no live tick: {reads}")


def test_a_healthy_route_is_asked_once_and_fills(
        hold_ms, mock_server, pw_browser):
    pg = _Page(mock_server, pw_browser, (), hold_ms)
    try:
        reads = [pg.read()]
        pg.step(25_000)
        pg.tick()                    # a fresh answer is read from the cache
        reads.append(pg.read())
        assert not pg.errors, pg.errors[:3]
    finally:
        pg.close()
    assert reads == [(1, _FILLED), (1, _FILLED)], reads


# ---- (c): a busy overlay re-asking a failed key ---------------------------

def test_ticks_inside_the_back_off_do_not_re_ask_a_failed_key(
        hold_ms, mock_server, pw_browser):
    pg = _Page(mock_server, pw_browser, ("fail", "fail"), hold_ms)
    try:
        # Five live ticks inside 15 s. The page clock also runs in real time,
        # so the steps are short.
        for _ in range(5):
            pg.tick()
            pg.step(1_000)
        reads = [pg.read()]
        assert not pg.errors, pg.errors[:3]
    finally:
        pg.close()
    assert reads == [(1, _EMPTY)], (
        f"each tick re-asked the failed key with no back-off: {reads}")


def test_retries_stop_after_three_failures_in_a_row(
        hold_ms, mock_server, pw_browser):
    # Every ask fails: the first ask plus 3 self-retries, then the panel
    # waits for a tick instead of asking every 15 s for the page life.
    pg = _Page(mock_server, pw_browser, ("fail",) * 10, hold_ms)
    try:
        pg.step(100_000)
        reads = [pg.read()]
        pg.tick()                    # a tick past the back-off asks again
        reads.append(pg.read())
        assert not pg.errors, pg.errors[:3]
    finally:
        pg.close()
    assert reads == [(4, _EMPTY), (5, _EMPTY)], reads
