"""
tests/snapshot_panels/test_threat_donut_retry_s144u644.py
S144-U-644 (s144 uiux): the THREATS strip's damage-mix donut
(web/js/panels/threat_donut.js renderThreatDonut, GET /api/damage-mix)
fills after a failed or hung answer, and a repaint inside a failure's
back-off neither re-asks at once nor draws a "computing" tile that never
ends.

Before: the module kept one promise per (champion, items) key in flight
and dropped it only when the request answered, and a donut is drawn only
when the build pane repaints (its signature changes), so
  (a) a request that never answered pinned the key for the page life: the
      tile stayed "." ("Damage mix: computing"), and every later repaint
      for that key chained onto the same dead promise;
  (b) a failed answer (a 500 "damage-mix failed - see logs", a network
      error, an ok:false body) painted the "?" tile ("Damage mix:
      unavailable") and asked nobody again, so a quiet pane never filled;
  (c) a repaint right after a failure re-asked at once, with no back-off.
Now the fetch runs through web/js/lib/guarded_fetch.js (S144-U-633): a
request settles as failed after 15 s (aborted), the key is held off for
15 s, then the module re-asks on its own for the tiles still on the page,
at most 3 times in a row; a repaint inside the back-off draws the
"unavailable" tile and waits for that re-ask; after the third the next
repaint past the back-off asks again.

Drive path: /?ui_mock=1&mode=sr (the dashboard), /api/state refused (no
live tick), and renderThreatDonut called on a host div of its own with a
champion and an item list no fixture carries, so the page's own THREATS
strip (if it draws one) never shares the counted key.
/api/damage-mix is answered by page.route in the route's documented 200
shape (dashboard/routes_damage_mix.py) and time moves with Playwright's
clock. Text-first: the hit count and the tile's accessible name. No pixels;
no game, match or player id anywhere (RM-906).
S144-Q-524: every step waits for the answers it asked for, not a fixed time,
and the "held" cases keep each answer back 1500 ms.
"""
import json
from urllib.parse import parse_qs, urlparse

import pytest

from tests.snapshot_panels._answer_watch import WATCH_ANSWERS, settle_answers
from tests.snapshot_panels.conftest import _WS_STUB

_QUERY = "/?ui_mock=1&mode=sr"
_CHAMP = "Talon"
_ITEMS = ["3134", "1036"]        # Serrated Dirk, Long Sword (unsorted)
_KEY_ITEMS = "1036,3134"         # the module asks for the sorted list
# The counted key only: the page may ask this route for its own strip.
_ROUTE = f"/api/damage-mix?champ_id={_CHAMP}&items=1036%2C3134&"
_HOLD_MS = 1500

# One repaint of the strip's donut: the host is cleared first, the way the
# build pane wipes its body before it redraws.
_PAINT = """async (a) => {
  let host = document.getElementById('td-host');
  if (!host) {
    host = document.createElement('div');
    host.id = 'td-host';
    document.body.appendChild(host);
  }
  host.innerHTML = '';
  const m = await import('/js/panels/threat_donut.js');
  m.renderThreatDonut(host, a.champ, a.items, { level: 11, mode: 'SR' });
  return true;
}"""

_NAME = """() => {
  const w = document.querySelector('#td-host .threat-donut');
  return w ? w.getAttribute('aria-label') : null;
}"""

_LOADING = "Damage mix: computing"
_FAILED = "Damage mix: unavailable"
_FILLED = "Damage mix: AD 91% / AP 3% / true 6% / on-hit 0%"


def _body():
    return json.dumps({
        "ok": True, "champ_id": _CHAMP, "champ_key": 91,
        "items": ["1036", "3134"], "level": 11, "mode": "SR",
        "physical_dps": 41.2, "magical_dps": 1.4, "true_dps": 2.6,
        "on_hit_dps": 0.0, "total_dps": 45.2,
        "mix": {"physical": 0.911, "magical": 0.031, "true": 0.058,
                "on_hit": 0.0},
        "cache_key": f"{_CHAMP}:1036,3134", "cached": False})


class _Page:
    """One dashboard page. verdicts lists the answers to the counted key in
    ask order ("ok" | "fail" | "neterr" | "okfalse" | "hang"); past the
    list every ask is answered ok. Every answer but a hung one is kept back
    hold_ms."""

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
        page.route("**/api/damage-mix*", self._answer)
        page.route("**/api/state", lambda route, _request: route.abort())
        page.goto(mock_server.url + _QUERY, wait_until="domcontentloaded",
                  timeout=15_000)
        self.paint()

    def _answer(self, route, request):
        q = parse_qs(urlparse(request.url).query)
        if (q.get("champ_id") != [_CHAMP]
                or q.get("items") != [_KEY_ITEMS]):
            route.fulfill(status=400, content_type="application/json",
                          body=json.dumps({"error": "invalid_request"}))
            return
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
                          body=json.dumps({"ok": False, "error":
                                           "damage-mix failed - see logs"}))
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

    def paint(self):
        self.page.evaluate(_PAINT, {"champ": _CHAMP, "items": _ITEMS})
        self.settle()

    def read(self):
        return self.hits, self.page.evaluate(_NAME)

    def close(self):
        try:
            self.page.unroute_all(behavior="ignoreErrors")
            self.page.close()
        finally:
            self.ctx.close()


@pytest.fixture(scope="module")
def measured():
    return {}


def _run(measured, mock_server, pw_browser, name, verdicts, script,
         hold_ms=0):
    # One page load per case, kept even when it raised, so a red case costs
    # one load, not one per test.
    if hold_ms:
        name += "-held"
    if name not in measured:
        pg = None
        try:
            pg = _Page(mock_server, pw_browser, verdicts, hold_ms)
            reads = [pg.read()]
            for act in script:
                if act == "paint":
                    pg.paint()
                else:
                    pg.step(act)
                reads.append(pg.read())
            # Raised below; an assert here reads as swallowed by the except.
            measured[name] = AssertionError(pg.errors[:3]) if pg.errors else reads
        except Exception as exc:  # noqa: BLE001 - re-raised per test below
            measured[name] = exc
        finally:
            if pg is not None:
                pg.close()
    if isinstance(measured[name], Exception):
        raise measured[name]
    return measured[name]


# ---- (a) / (b): a failed or hung first answer on a quiet pane -------------

_FIRST = ("fail", "neterr", "okfalse", "hang", "fail-held")
_HOLDS = pytest.mark.parametrize("hold_ms", [0, _HOLD_MS],
                                 ids=["at_once", "held"])


def _first(measured, mock_server, pw_browser, kind):
    verdict, _, held = kind.partition("-")
    return _run(measured, mock_server, pw_browser, verdict, (verdict,),
                (5_000, 30_000), _HOLD_MS if held else 0)


@pytest.mark.parametrize("kind", _FIRST)
def test_a_failed_or_hung_first_answer_does_not_fill_the_tile(
        measured, mock_server, pw_browser, kind):
    reads = _first(measured, mock_server, pw_browser, kind)
    want = _LOADING if kind == "hang" else _FAILED
    assert reads[0] == (1, want), reads
    assert reads[1][0] == 1, (
        f"{kind}: asked again inside the 15 s window: {reads}")


@pytest.mark.parametrize("kind", _FIRST)
def test_the_donut_asks_again_and_fills_on_a_quiet_pane(
        measured, mock_server, pw_browser, kind):
    reads = _first(measured, mock_server, pw_browser, kind)
    assert reads[2] == (2, _FILLED), (
        f"{kind}: expected exactly one re-ask and a filled donut by 35 s "
        f"with no repaint: {reads}")


def test_a_hung_request_settles_as_unavailable_after_its_timeout(
        measured, mock_server, pw_browser):
    reads = _run(measured, mock_server, pw_browser, "hang-16",
                 ("hang",), (16_000,))
    assert reads == [(1, _LOADING), (1, _FAILED)], reads


# ---- (c): a repaint inside the back-off ------------------------------------

@_HOLDS
def test_a_repaint_inside_the_back_off_waits_and_still_fills(
        measured, mock_server, pw_browser, hold_ms):
    # fail at 0 s; repaint at 2 s and 8 s (a signature change each);
    # the module's own re-ask fills the newest tile.
    reads = _run(measured, mock_server, pw_browser, "repaint",
                 ("fail",), (2_000, "paint", 6_000, "paint", 25_000),
                 hold_ms)
    assert reads[2] == (1, _FAILED), (
        f"a repaint 2 s after a failure re-asked or drew a tile that "
        f"claims a request is running: {reads}")
    assert reads[4] == (1, _FAILED), reads
    assert reads[5] == (2, _FILLED), reads


def test_a_repaint_while_a_request_hangs_fills_once_it_is_re_asked(
        measured, mock_server, pw_browser):
    # hang at 0 s; repaint at 20 s (the hung key used to swallow it).
    reads = _run(measured, mock_server, pw_browser, "hang-repaint",
                 ("hang",), (20_000, "paint", 15_000))
    assert reads[2][1] != _LOADING, (
        f"a repaint after a hung request drew a tile still computing: "
        f"{reads}")
    assert reads[3] == (2, _FILLED), reads


# ---- the re-ask cap, and a repaint past it ---------------------------------

def test_three_re_asks_in_a_row_then_a_repaint_asks_again(
        measured, mock_server, pw_browser):
    reads = _run(measured, mock_server, pw_browser, "cap",
                 ("fail", "fail", "fail", "fail"), (120_000, "paint"))
    assert reads[1] == (4, _FAILED), (
        f"expected the first ask plus 3 re-asks, then quiet: {reads}")
    assert reads[2] == (5, _FILLED), reads


# ---- the good path is unchanged --------------------------------------------

@_HOLDS
def test_a_good_answer_fills_and_a_repaint_reads_the_cache(
        measured, mock_server, pw_browser, hold_ms):
    reads = _run(measured, mock_server, pw_browser, "ok",
                 ("ok",), ("paint", 30_000), hold_ms)
    assert reads == [(1, _FILLED), (1, _FILLED), (1, _FILLED)], reads
