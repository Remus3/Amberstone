"""
tests/snapshot_panels/test_snowball_elasticity_retry_s144u641.py
S144-U-641 (s144 uiux): the Build Insights Snowball tab
(web/js/panels/snowball_elasticity.js renderSnowballElasticity, GET
/api/snowball-elasticity) recovers from a failed or hung answer and keeps a
painted chart through a failed refresh.

Before: the module marked its one key ("sr") in flight and cleared the mark
only when the request answered, and build_insights.js renders the tab only
when it is activated, so
  (a) a request that never answered pinned the key for the page life: the
      tab stayed blank, and every later activation returned at the mark;
  (b) a failed answer (503, network error) painted "Snowball stats
      unavailable." and asked nobody to render again, so the tab stayed
      degraded until the operator left it and came back;
  (d) a failed refresh of a painted chart (its 5 min TTL ran out) swapped
      the chart for the degraded line.
(The tab is SR-only: there is no mode or champion key, so the "left mode"
case (c) of S144-U-637 does not arise.)
Now the fetch runs through web/js/lib/guarded_fetch.js (S144-U-633): a
request settles as failed after 15 s (aborted), the key is held off for
15 s, then the tab asks again on its own, at most 3 times in a row; a
failure keeps the last answer when there is one.

Drive path: /?ui_mock=1#build-insights, the Snowball tab opened through its
real tab button; the mock fixture route is answered by page.route,
/api/state is refused and time moves with Playwright's clock. Text-first:
the hit count and the mount's paint. No pixels. The good answer is the
tracked mock payload web/data/ui_mock/snowball_elasticity.json; no game,
match or player id anywhere (RM-906).
S144-Q-524: every step waits for the answers it asked for, not a fixed time,
and the "held" cases keep each answer back 1500 ms.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels._answer_watch import WATCH_ANSWERS, settle_answers
from tests.snapshot_panels.conftest import _WS_STUB

_ROOT = Path(__file__).resolve().parents[2]
_BODY = (_ROOT / "web" / "data" / "ui_mock"
         / "snowball_elasticity.json").read_text(encoding="utf-8")
_ROUTE = "/data/ui_mock/snowball_elasticity"
_HOLD_MS = 1500

# What the mount shows: "blank", "degraded" (its "unavailable" line),
# "chart" (painted checkpoints), "empty" (the "Not enough ..." state) or
# "other".
_PAINT = """() => {
  const h = document.getElementById('bi-snowball-mount');
  if (!h) return 'absent';
  if (!h.firstChild) return 'blank';
  if (/unavailable/.test(h.textContent)) return 'degraded';
  if (h.querySelector('.se-cp')) return 'chart';
  if (h.querySelector('.se-empty')) return 'empty';
  return 'other';
}"""


class _Tab:
    """One page on the Snowball tab. verdicts lists the answers in ask
    order ("ok" | "fail" | "neterr" | "hang"); past the list every ask is
    answered ok. Every answer but a hung one is kept back hold_ms."""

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
        page.route("**/data/ui_mock/snowball_elasticity*", self._answer)
        page.route("**/api/state", lambda route, _request: route.abort())
        page.goto(mock_server.url + "/?ui_mock=1#build-insights",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_selector("#bi-tabs .bi-tab[data-bi-tab='snowball']",
                               timeout=10_000)
        page.click("#bi-tabs .bi-tab[data-bi-tab='snowball']")
        page.wait_for_function(
            "(part) => window.__rcAsked(part) >= 1", arg=_ROUTE,
            timeout=15_000)
        self.settle()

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
            route.fulfill(status=503, content_type="application/json",
                          body=json.dumps({"ok": False,
                                           "error": "unavailable"}))
            return
        route.fulfill(status=200, content_type="application/json",
                      body=_BODY)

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

    def jump(self, ms):
        # Move Date.now past the TTL without running every 1 s slice.
        self.page.clock.fast_forward(ms)
        self.settle()

    def reactivate(self):
        self.page.click("#bi-tabs .bi-tab[data-bi-tab='items']")
        self.settle()
        self.page.click("#bi-tabs .bi-tab[data-bi-tab='snowball']")
        self.settle()

    def read(self):
        return self.hits, self.page.evaluate(_PAINT)

    def close(self):
        try:
            self.page.unroute_all(behavior="ignoreErrors")
            self.page.close()
        finally:
            self.ctx.close()


# ---- (a) / (b): a failed or hung first answer ----------------------------

_FIRST = ("fail", "neterr", "hang", "fail-held")
_HOLDS = pytest.mark.parametrize("hold_ms", [0, _HOLD_MS],
                                 ids=["at_once", "held"])


@pytest.fixture(scope="module")
def measured():
    return {}


def _first(measured, mock_server, pw_browser, kind):
    # One page load per case, kept even when it raised, so a red case costs
    # one load, not one per test.
    if kind not in measured:
        tab = None
        try:
            verdict, _, held = kind.partition("-")
            tab = _Tab(mock_server, pw_browser, (verdict,),
                       hold_ms=_HOLD_MS if held else 0)
            reads = [tab.read()]
            for ms in (5_000, 30_000):
                tab.step(ms)
                reads.append(tab.read())
            # Raised below; an assert here reads as swallowed by the except.
            measured[kind] = AssertionError(tab.errors[:3]) if tab.errors else reads
        except Exception as exc:  # noqa: BLE001 - re-raised per test below
            measured[kind] = exc
        finally:
            if tab is not None:
                tab.close()
    if isinstance(measured[kind], Exception):
        raise measured[kind]
    return measured[kind]


@pytest.mark.parametrize("kind", _FIRST)
def test_a_failed_or_hung_first_answer_is_held_off(
        measured, mock_server, pw_browser, kind):
    reads = _first(measured, mock_server, pw_browser, kind)
    assert reads[0][0] == 1, reads
    assert reads[1][0] == 1, (
        f"{kind}: asked again inside the 15 s window: {reads}")
    # A failed answer says so at once; a hung one is not yet failed.
    want = "blank" if kind == "hang" else "degraded"
    assert reads[1][1] == want, (kind, reads)


@pytest.mark.parametrize("kind", _FIRST)
def test_the_tab_asks_again_and_paints_without_a_revisit(
        measured, mock_server, pw_browser, kind):
    reads = _first(measured, mock_server, pw_browser, kind)
    assert reads[2] == (2, "chart"), (
        f"{kind}: expected exactly one re-ask and a painted chart by 35 s: "
        f"{reads}")


@_HOLDS
def test_a_healthy_route_is_asked_once_and_paints(
        mock_server, pw_browser, hold_ms):
    tab = _Tab(mock_server, pw_browser, (), hold_ms)
    try:
        reads = [tab.read()]
        tab.step(25_000)
        reads.append(tab.read())
        assert not tab.errors, tab.errors[:3]
    finally:
        tab.close()
    assert reads == [(1, "chart"), (1, "chart")], reads


def test_retries_stop_after_three_failures_in_a_row(mock_server, pw_browser):
    # Every ask fails: the first ask plus 3 self-retries, then the tab waits
    # for a revisit instead of asking every 15 s for the page life.
    tab = _Tab(mock_server, pw_browser, ("fail",) * 10)
    try:
        tab.step(100_000)
        reads = [tab.read()]
        tab.reactivate()             # a revisit past the back-off asks again
        reads.append(tab.read())
        assert not tab.errors, tab.errors[:3]
    finally:
        tab.close()
    assert reads == [(4, "degraded"), (5, "degraded")], reads


# ---- (d): a failed refresh of a painted chart ----------------------------

@_HOLDS
def test_a_failed_refresh_keeps_the_chart_and_a_later_answer_shows(
        mock_server, pw_browser, hold_ms):
    tab = _Tab(mock_server, pw_browser, ("ok", "fail"), hold_ms)
    try:
        reads = [tab.read()]
        tab.jump(301_000)            # the 5 min TTL runs out
        tab.reactivate()             # the refresh fails
        reads.append(tab.read())
        tab.step(20_000)             # the back-off's own re-ask answers ok
        reads.append(tab.read())
        assert not tab.errors, tab.errors[:3]
    finally:
        tab.close()
    assert reads[0] == (1, "chart"), reads
    assert reads[1] == (2, "chart"), (
        f"a failed refresh swapped the chart for the degraded line: {reads}")
    assert reads[2] == (3, "chart"), reads
