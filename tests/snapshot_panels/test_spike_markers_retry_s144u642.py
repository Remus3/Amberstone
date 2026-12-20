"""
tests/snapshot_panels/test_spike_markers_retry_s144u642.py
S144-U-642 (s144 uiux): the Active Match power-spike strip
(web/js/panels/spike_markers.js fetchSpikeMarkers, GET /api/spike-markers,
driven by active_match.js _renderSpikeMarkersFromCtx) recovers from a failed
or hung answer, and a busy page no longer re-asks a failed key on every
render.

Before: the module marked its key in flight and cleared the mark only when
the request answered, and active_match.js asks only from a render (a state
envelope, an item-costs landing or an answer landing), so
  (a) a request that never answered pinned the key for the page life: the
      strip stayed hidden, and every later render for the same champion,
      level and items returned at the mark;
  (b) a failed answer (a 503 "DS engine unavailable", a network error)
      cleared the mark but asked nobody to render again, so a quiet page
      (one state envelope, then none) never asked again;
  (c) on a busy page every render re-asked a failed key at once, with no
      back-off: one request per state tick while the DS engine is down.
Now the fetch runs through web/js/lib/guarded_fetch.js (S144-U-633): a
request settles as failed after 15 s (aborted), the key is held off for
15 s, then the strip re-renders from its newest inputs on its own, at most
3 times in a row; after that the next render past the back-off asks again.

Drive path: /?ui_mock=1&mode=sr#active-match (the sr fixture: Jinx, level
11, two finished items). /api/spike-markers is answered by page.route in
the dashboard/routes_spike_markers.py shape, /api/state is refused (a quiet
stream) and time moves with Playwright's clock. Text-first: the hit count
and the strip's painted cells. No pixels; no game, match or player id
anywhere (RM-906).
S144-Q-524: every step waits for the answers it asked for, not a fixed time,
and the "held" cases keep each answer back 1500 ms.
"""
import json

import pytest

from tests.snapshot_panels._answer_watch import WATCH_ANSWERS, settle_answers
from tests.snapshot_panels.conftest import _WS_STUB

_QUERY = "/?ui_mock=1&mode=sr#active-match"
_ROUTE = "/api/spike-markers"
_HOLD_MS = 1500

# What the strip shows: "absent", "hidden" (no painted cells) or
# "strip" (painted marker cells).
_PAINT = """() => {
  const el = document.getElementById('am-spike-markers');
  if (!el) return 'absent';
  if (el.hidden || !el.querySelector('.spm-cell')) return 'hidden';
  return 'strip';
}"""

# Re-run the Active Match render from the fixture the page loaded (the call
# main.js makes on a state envelope): same champion, level and items, so
# the same cache key.
_RERENDER = """async () => {
  const am = await import('/js/panels/active_match.js');
  const r = await fetch('/data/ui_mock/active_match_sr.json');
  const d = await r.json();
  am.renderActiveMatch(d.coach, {
    mode: d.mode || 'sr', lcuPhase: d.phase || 'InProgress',
    liveclient: d.liveclient,
  });
  return true;
}"""


def _body():
    # The /api/spike-markers 200 shape (routes_spike_markers.py).
    marks = []
    for kind, thr, label, crossed in (
            ("level", 6, "R unlock", True),
            ("level", 11, "R rank 2", True),
            ("level", 16, "R rank 3", False),
            ("item", 1, "1st item", True),
            ("item", 2, "2nd item", True),
            ("item", 3, "3rd item", False)):
        marks.append({"kind": kind, "threshold": thr, "label": label,
                      "crossed": crossed, "next": False,
                      "dps_at": 400.0 + thr})
    marks[5]["next"] = True
    return json.dumps({
        "ok": True, "champion": "Jinx", "level": 11, "markers": marks,
        "next": {"kind": "item", "threshold": 3, "label": "3rd item"},
        "count": len(marks), "elapsed_ms": 4, "cached": False})


class _Page:
    """One Active Match page. verdicts lists the answers in ask order
    ("ok" | "fail" | "neterr" | "hang"); past the list every ask is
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
        # String-glob matchers, one call each (RM-1506).
        page.route("**/api/spike-markers*", self._answer)
        page.route("**/api/state", lambda route, _request: route.abort())
        page.goto(mock_server.url + _QUERY, wait_until="domcontentloaded",
                  timeout=15_000)
        page.wait_for_function(
            "document.querySelector('#am-sub') && "
            "document.querySelector('#am-sub').dataset.amState"
            " === 'live'",
            timeout=10_000,
        )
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
                                           "error": "DS engine unavailable"}))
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

    def rerender(self):
        self.page.evaluate(_RERENDER)
        self.settle()

    def read(self):
        return self.hits, self.page.evaluate(_PAINT)

    def close(self):
        try:
            self.page.unroute_all(behavior="ignoreErrors")
            self.page.close()
        finally:
            self.ctx.close()


# ---- (a) / (b): a failed or hung first answer on a quiet page -------------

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
        pg = None
        try:
            verdict, _, held = kind.partition("-")
            pg = _Page(mock_server, pw_browser, (verdict,),
                       hold_ms=_HOLD_MS if held else 0)
            reads = [pg.read()]
            for ms in (5_000, 30_000):
                pg.step(ms)
                reads.append(pg.read())
            # Raised below; an assert here reads as swallowed by the except.
            measured[kind] = AssertionError(pg.errors[:3]) if pg.errors else reads
        except Exception as exc:  # noqa: BLE001 - re-raised per test below
            measured[kind] = exc
        finally:
            if pg is not None:
                pg.close()
    if isinstance(measured[kind], Exception):
        raise measured[kind]
    return measured[kind]


@pytest.mark.parametrize("kind", _FIRST)
def test_a_failed_or_hung_first_answer_leaves_the_strip_hidden(
        measured, mock_server, pw_browser, kind):
    reads = _first(measured, mock_server, pw_browser, kind)
    assert reads[0] == (1, "hidden"), reads
    assert reads[1] == (1, "hidden"), (
        f"{kind}: asked again inside the 15 s window: {reads}")


@pytest.mark.parametrize("kind", _FIRST)
def test_the_strip_asks_again_and_paints_on_a_quiet_page(
        measured, mock_server, pw_browser, kind):
    reads = _first(measured, mock_server, pw_browser, kind)
    assert reads[2] == (2, "strip"), (
        f"{kind}: expected exactly one re-ask and a painted strip by 35 s "
        f"with no state envelope: {reads}")


@_HOLDS
def test_a_healthy_route_is_asked_once_and_paints(
        mock_server, pw_browser, hold_ms):
    pg = _Page(mock_server, pw_browser, (), hold_ms)
    try:
        reads = [pg.read()]
        pg.step(25_000)
        pg.rerender()                # a fresh answer is read from the cache
        reads.append(pg.read())
        assert not pg.errors, pg.errors[:3]
    finally:
        pg.close()
    assert reads == [(1, "strip"), (1, "strip")], reads


# ---- (c): a busy page re-asking a failed key ------------------------------

@_HOLDS
def test_renders_inside_the_back_off_do_not_re_ask_a_failed_key(
        mock_server, pw_browser, hold_ms):
    pg = _Page(mock_server, pw_browser, ("fail", "fail"), hold_ms)
    try:
        for _ in range(5):           # five state envelopes inside 15 s
            pg.rerender()
            pg.step(2_000)
        reads = [pg.read()]
        assert not pg.errors, pg.errors[:3]
    finally:
        pg.close()
    assert reads == [(1, "hidden")], (
        f"each render re-asked the failed key with no back-off: {reads}")


def test_retries_stop_after_three_failures_in_a_row(mock_server, pw_browser):
    # Every ask fails: the first ask plus 3 self-retries, then the strip
    # waits for a render instead of asking every 15 s for the page life.
    pg = _Page(mock_server, pw_browser, ("fail",) * 10)
    try:
        pg.step(100_000)
        reads = [pg.read()]
        pg.rerender()                # a render past the back-off asks again
        reads.append(pg.read())
        assert not pg.errors, pg.errors[:3]
    finally:
        pg.close()
    assert reads == [(4, "hidden"), (5, "hidden")], reads
