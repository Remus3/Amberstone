"""
tests/snapshot_panels/test_champion_fallback_poller_s144u653.py
S144-U-653 (s144 uiux): the header champion pill's fallback poller
(web/js/main.js refreshChampionFallback, /api/locked-champion every 15 s
while the Live Client names no champion) recovers from a failed, hung or
malformed answer.

Measured on the parent with this file:
- the poller fired a bare fetch with no timeout and no latch, so a hung
  /api/locked-champion ask stayed pending for good while every 15 s tick
  started ANOTHER one behind it;
- a failed, hung or unparseable answer left the pill's "via <source>" title
  as if the fallback had just confirmed it;
- a non-string champion was painted as text ("42", "[object Object]") and a
  non-string source went into the title;
- an answered "no champion" (champion null, source "none") left the LAST
  fallback champion on the pill;
- an answer that landed after a live read had named a champion replaced the
  live pill with the fallback's (older) champion.

Now the ask and its body read are aborted after
CHAMPION_FALLBACK_TIMEOUT_MS (8 s, the bound S144-U-647..652 gave the other
background polls; its own constant because STATE_POLL_TIMEOUT_MS is declared
below the first call), one ask is out at a time (an inflight latch cleared
in finally), a failed, hung or malformed answer keeps the last known name
(already marked as a fallback) but says so in the title, a non-string
champion is malformed, a non-string source reads "fallback", an answered
"no champion" clears a fallback pill to "-", and a live pill is never
touched by a fallback answer. The title separator is ASCII " - " (was
U+00B7).

Drive path: ?ui_mock=1#home, the conftest WebSocket stub, time on
Playwright's clock (prior art: test_env_poller_hung_s144u652.py).
/api/locked-champion is only asked by this poller. Champion names are
public champion names; nothing else is player data.
Text-first: ask counts and the pill's text, class and title.
"""
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

# Counts the /api/locked-champion asks the page holds pending at once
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
    if (path !== '/api/locked-champion') return orig(input, init);
    st.now += 1;
    st.peak = Math.max(st.peak, st.now);
    const done = () => { st.now -= 1; };
    const p = orig(input, init);
    p.then(done, done);
    return p;
  };
})();
"""

_OK_A = {"champion": "Jinx", "source": "lcu", "fetched_at_epoch": 1}
_OK_B = {"champion": "Ahri", "source": "match_db", "fetched_at_epoch": 2}
_NONE = {"champion": None, "source": "none", "fetched_at_epoch": 3}

_TITLE_A = "champion - via lcu"
_TITLE_A_STALE = ("champion - via lcu - last known, fallback unavailable"
                  " - retrying")


class _Page:
    """One dashboard page whose /api/locked-champion asks are answered by
    the test. plan: one entry per ask, "hang" (parked, never answered by the
    route), "fail" (502), "garbage" (200, not JSON), or a JSON value
    answered as 200; the last entry repeats."""

    def __init__(self, mock_server, pw_browser, plan=(_OK_A,), data=None,
                 view="home"):
        self.plan = list(plan)
        self.asks = 0
        self.parked: list = []
        self.errors: list[str] = []
        mock_server._store["data"] = data if data is not None else {}
        self.ctx = pw_browser.new_context(
            ignore_https_errors=True, viewport={"width": 1920, "height": 920})
        page = self.page = self.ctx.new_page()
        page.clock.install()
        page.add_init_script(_WS_STUB)
        page.add_init_script(_COUNT_PENDING)
        page.on("pageerror", lambda err: self.errors.append(str(err)))
        # String-glob matcher, one call (RM-1506).
        page.route("**/api/locked-champion", self._answer)
        page.goto(mock_server.url + "/?ui_mock=1#" + view,
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(f"document.body.dataset.view === '{view}'",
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

    def pill(self):
        return self.page.evaluate(
            "(() => { const p = document.getElementById('champion-pill');"
            " if (!p) return null;"
            " const n = p.querySelector('.champ-name');"
            " return {text: (n ? n.textContent : p.textContent).trim(),"
            "         cls: p.className, title: p.title}; })()")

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


def _assert_a(p):
    assert p["text"] == "Jinx", p
    assert p["cls"] == "champion-pill fallback", p
    assert p["title"] == _TITLE_A, p


def _assert_a_stale(p, why):
    assert p["text"] == "Jinx", (why, p)
    assert p["cls"] == "champion-pill fallback", (why, p)
    assert p["title"] == _TITLE_A_STALE, (why, p)


def test_answered_asks_paint_the_pill_and_keep_their_cadence(make_page):
    # Control: the fallback champion painted, an ask every 15 s.
    pg = make_page(plan=(_OK_A,))
    pg.step(1_000)
    _assert_a(pg.pill())
    pg.step(30_000)                 # ticks at 15 and 30 s
    assert not pg.errors, pg.errors[:3]
    assert pg.asks == 3, pg.asks
    _assert_a(pg.pill())


def test_a_hung_ask_holds_one_then_says_unavailable(make_page):
    # Ask 2 at 15 s hangs and is given up at ~23 s; ask 3 at 30 s answers.
    pg = make_page(plan=(_OK_A, "hang", _OK_B))
    pg.step(1_000)
    _assert_a(pg.pill())
    pg.step(18_000)                 # ask 2 at 15 s hangs
    assert pg.asks == 2, pg.asks
    pg.step(8_000)                  # ask 2 given up at ~23 s
    _assert_a_stale(pg.pill(), "a hung ask kept the 'via lcu' title")
    assert pg.asks == 2, (
        f"the champion fallback poller piled up asks: {pg.asks}")
    assert pg.pending()["peak"] == 1, pg.pending()
    pg.step(5_000)                  # ask 3 at 30 s answers
    assert not pg.errors, pg.errors[:3]
    p = pg.pill()
    assert p["text"] == "Ahri" and p["title"] == "champion - via match_db", p


def test_a_still_hung_ask_is_not_stacked_behind(make_page):
    pg = make_page(plan=("hang",))
    pg.step(61_000)                 # ticks at 0, 15, 30, 45 and 60 s
    assert not pg.errors, pg.errors[:3]
    assert pg.asks >= 3, pg.asks
    assert pg.pending()["peak"] == 1, (
        f"hung /api/locked-champion asks stacked up: {pg.pending()}")
    p = pg.pill()
    assert p["text"] == "-", p
    assert p["title"] == "champion fallback unavailable - retrying", p


def test_a_failed_ask_keeps_the_name_and_says_so(make_page):
    pg = make_page(plan=(_OK_A, "fail", _OK_A))
    pg.step(1_000)
    _assert_a(pg.pill())
    pg.step(15_000)                 # the second ask fails
    _assert_a_stale(pg.pill(), "a failed ask")
    pg.step(15_000)                 # the third answers
    assert not pg.errors, pg.errors[:3]
    _assert_a(pg.pill())


@pytest.mark.parametrize("bad", [
    "garbage", None, [1, 2], "a string",
    {"champion": 42, "source": "lcu"},
    {"champion": {"name": "Jinx"}, "source": "lcu"},
    {"champion": ["Ahri"], "source": "lcu"},
    {"champion": "   ", "source": "lcu"},
])
def test_a_malformed_answer_keeps_the_name_and_says_so(make_page, bad):
    pg = make_page(plan=(_OK_A, bad, _OK_A))
    pg.step(1_000)
    _assert_a(pg.pill())
    pg.step(15_000)                 # the second answer is malformed
    _assert_a_stale(pg.pill(), f"a malformed answer {bad!r}")
    pg.step(15_000)
    assert not pg.errors, pg.errors[:3]
    _assert_a(pg.pill())


@pytest.mark.parametrize("src", [7, None, "", ["lcu"]])
def test_a_non_string_source_reads_fallback(make_page, src):
    pg = make_page(plan=({"champion": "Ahri", "source": src},))
    pg.step(1_000)
    assert not pg.errors, pg.errors[:3]
    p = pg.pill()
    assert p["text"] == "Ahri", p
    assert p["cls"] == "champion-pill fallback", p
    assert p["title"] == "champion - via fallback", p


def test_an_answered_no_champion_clears_a_fallback_pill(make_page):
    pg = make_page(plan=(_OK_A, _NONE))
    pg.step(1_000)
    _assert_a(pg.pill())
    pg.step(15_000)                 # the second ask says no champion
    assert not pg.errors, pg.errors[:3]
    p = pg.pill()
    assert p["text"] == "-", (
        f"an answered no-champion kept the last fallback champion: {p}")
    assert p["cls"] == "champion-pill stale", p
    assert p["title"] == "champion - none identified", p


def test_a_live_read_is_not_replaced_by_a_late_fallback_answer(make_page):
    # The first fallback ask goes out at script load and parks; the state
    # stream then delivers a live in-game read naming Ahri (the header pill
    # takes a live champion only on the active-match view); the late
    # fallback answer (Jinx) must not replace the live pill.
    pg = make_page(plan=("hang",), view="active-match",
                   data={"mode_key": "sr", "coach": {"champion": "Ahri"}})
    pg.step(1_000)
    assert pg.asks == 1, pg.asks
    p = pg.pill()
    assert p["text"] == "Ahri" and p["cls"] == "champion-pill", (
        f"the live read did not reach the pill (drive path): {p}")
    route = pg.parked.pop()
    route.fulfill(status=200, content_type="application/json",
                  body=json.dumps(_OK_A))
    pg.step(1_000)
    assert not pg.errors, pg.errors[:3]
    p = pg.pill()
    assert p["text"] == "Ahri" and p["cls"] == "champion-pill", (
        f"a late fallback answer replaced the live pill: {p}")
    assert p["title"] == "champion - via live", p
