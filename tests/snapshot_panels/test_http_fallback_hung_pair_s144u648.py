"""
tests/snapshot_panels/test_http_fallback_hung_pair_s144u648.py
S144-U-648 (s144 uiux): the HTTP state fallback in web/js/main.js
(setupHttpFallback -> pollIfStale) holds one bounded /api/state +
/api/health pair at a time.

pollIfStale runs every 2 s once the WebSocket frames are over 4 s old and
the SSE stream is quiet, and asked for the pair with two bare fetches under
one Promise.all, with no latch and no timeout. A pair that never answered
was left pending for good, and every following 2 s tick started ANOTHER
pair: against a wedged server (the case the fallback exists for) the page
piled up an unbounded number of pending requests, two per tick.

Now the pair shares one AbortController aborted after STATE_POLL_TIMEOUT_MS
(8 s, the bound S144-U-647 gave pollLcu / pollMinimap; it covers the body
reads too), the abort rejects into the poll's own silent catch, and an
`inflight` latch cleared in its finally keeps a second pair from starting
while one is pending. The next tick after the abort asks again, so a
recovered server repaints.

Drive path: the REAL fallback, no ui_mock. The WebSocket is a stub that
never opens (state.frames never moves, so the fallback is live from 4 s),
/api/state-stream is refused (no SSE stamp), time moves with Playwright's
clock. Each /api/state and /api/health ask is tagged with its caller by an
init script that reads the caller's name off the stack (prior art:
test_state_pollers_hung_request_s144u647.py) and sets a test-only request
header the route reads; pollLcu gets "{}" so pollIfStale is the only Lobby
feed. The Lobby envelope is synthetic (RM-906: no real Riot ID, puuid, game
or match id). Text-first: ask counts and #lv-queue-name text.
"""
import json

import pytest

# Never opens, never closes: state.frames stays 0, so pollIfStale's
# staleness gate opens 4 s after load and stays open.
_SILENT_WS_STUB = """
(function () {
  window.WebSocket = function SilentWS(url) {
    this.readyState = 0;
    this.onopen = null; this.onclose = null;
    this.onerror = null; this.onmessage = null;
  };
  window.WebSocket.prototype.send = function () {};
  window.WebSocket.prototype.close = function () {};
  window.WebSocket.CONNECTING = 0;
  window.WebSocket.OPEN = 1;
  window.WebSocket.CLOSING = 2;
  window.WebSocket.CLOSED = 3;
})();
"""

# Tags every /api/state and /api/health ask with its caller (read off the
# stack, which runs synchronously from the poll function up to the fetch).
_TAG_CALLER = """
(function () {
  const orig = window.fetch.bind(window);
  window.fetch = function (input, init) {
    const url = typeof input === 'string' ? input : ((input && input.url) || '');
    const path = url.split('?')[0];
    if (!path.endsWith('/api/state') && !path.endsWith('/api/health')) {
      return orig(input, init);
    }
    const stack = new Error().stack || '';
    const m = stack.match(/\\b(pollLcu|pollMinimap|pollIfStale)\\b/);
    const opts = Object.assign({}, init || {});
    const h = new Headers(opts.headers || {});
    h.set('x-rc-test-caller', m ? m[1] : 'other');
    opts.headers = h;
    return orig(input, opts);
  };
})();
"""

_MEMBER = {
    "puuid": "", "summoner_id": 1001, "summoner_name": "SamplePlayer",
    "game_name": "SamplePlayer", "tag_line": "Trist",
    "riot_id": "SamplePlayer#Trist", "is_leader": True, "is_self": True,
    "is_owner": True, "summoner_level": 372, "ready": True,
    "position_preferences": {"first_preference": "MIDDLE",
                             "second_preference": "BOTTOM"},
}
_LOBBY_STATE = json.dumps({
    "mode_key": "client",
    "lcu": {
        "phase": "Lobby",
        "config": {"auto_accept": False},
        "lobby": {
            "queue_id": 420, "queue_name": "Ranked Solo/Duo",
            "is_custom": False, "game_mode": "CLASSIC", "map_id": 11,
            "party_type": "open", "can_search": True, "is_leader": True,
            "search_state": "Idle", "party_size": 1,
            "members": [_MEMBER], "local_member": _MEMBER,
        },
    },
})
# The snapshot mock server's client-mode /api/health body (conftest.py).
_HEALTH = json.dumps({
    "alive": True, "pid": 9999, "mode": "client", "has_game": False,
    "aram_mode": False, "arena_mode": False, "brawl_mode": False,
    "tft_mode": False, "last_reload_ok": True,
})

_QUEUE = "RANKED SOLO/DUO"


class _Page:
    """One dashboard page whose /api/state and /api/health asks are answered
    per (path, caller). hang maps (path, caller) -> how many of its first
    asks are parked (never answered by the route)."""

    def __init__(self, mock_server, pw_browser, hang=None):
        self.hang = dict(hang or {})
        self.asks: dict[tuple[str, str], int] = {}
        self.parked: list = []
        self.errors: list[str] = []
        mock_server._store["data"] = {}
        self.ctx = pw_browser.new_context(
            ignore_https_errors=True, viewport={"width": 1920, "height": 920})
        page = self.page = self.ctx.new_page()
        page.clock.install()
        page.add_init_script(_SILENT_WS_STUB)
        page.add_init_script(_TAG_CALLER)
        page.on("pageerror", lambda err: self.errors.append(str(err)))
        # String-glob matchers, one call each (RM-1506).
        page.route("**/api/state-stream*", lambda route, _r: route.abort())
        page.route("**/api/state",
                   lambda route, req: self._answer("state", route, req))
        page.route("**/api/health",
                   lambda route, req: self._answer("health", route, req))
        page.goto(mock_server.url + "/#lobby",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function("document.body !== null", timeout=10_000)
        self.page.wait_for_timeout(500)

    def _answer(self, path, route, request):
        who = request.headers.get("x-rc-test-caller", "other")
        key = (path, who)
        n = self.asks.get(key, 0) + 1
        self.asks[key] = n
        if n <= self.hang.get(key, 0):
            self.parked.append(route)       # never fulfilled by itself
            return
        if path == "health":
            body = _HEALTH
        else:
            body = _LOBBY_STATE if who == "pollIfStale" else "{}"
        route.fulfill(status=200, content_type="application/json", body=body)

    def step(self, ms):
        # 1 s slices, so each timer's promise chain settles before the next
        # one is due.
        for _ in range(ms // 1000):
            self.page.clock.run_for(1000)
            self.page.wait_for_timeout(30)
        self.page.wait_for_timeout(500)

    def n(self, path, who="pollIfStale"):
        return self.asks.get((path, who), 0)

    def queue_name(self):
        return self.page.evaluate(
            "(() => { const e = document.getElementById('lv-queue-name');"
            " return e ? e.textContent.trim() : null; })()")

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

    def _make(hang=None):
        pg = _Page(mock_server, pw_browser, hang)
        made.append(pg)
        return pg

    yield _make
    for pg in made:
        pg.close()


def test_the_fallback_is_the_lobby_feed_while_ws_and_sse_are_down(
        make_page):
    # Control: with every ask answered the fallback asks a pair per 2 s
    # tick from 4 s on and paints the Lobby queue name.
    pg = make_page()
    pg.step(12_000)
    assert not pg.errors, pg.errors[:3]
    assert pg.n("state") >= 4, pg.asks
    assert pg.n("health") == pg.n("state"), pg.asks
    assert pg.queue_name() == _QUEUE, pg.queue_name()


def test_a_hung_state_ask_holds_one_pair_then_is_given_up(make_page):
    pg = make_page(hang={("state", "pollIfStale"): 1})
    pg.step(9_000)
    # First pair asked at 4 s and still pending 5 s later: the latch holds,
    # so the 6 s and 8 s ticks start no second pair behind it.
    assert pg.n("state") == 1, (
        f"pollIfStale piled up pairs behind a hung ask: {pg.asks}")
    assert pg.n("health") == 1, pg.asks
    assert pg.queue_name() != _QUEUE
    pg.step(8_000)                  # past the 8 s timeout + one 2 s tick
    assert not pg.errors, pg.errors[:3]
    assert pg.n("state") >= 2, (
        f"a hung /api/state pinned the fallback: {pg.asks}")
    assert pg.queue_name() == _QUEUE, pg.queue_name()


def test_a_hung_health_ask_holds_one_pair_then_is_given_up(make_page):
    # The /api/state half answers at once; the pair is still one request
    # set, so a hung /api/health holds it (no paint, no new pair) until the
    # shared timeout, then the next pair paints.
    pg = make_page(hang={("health", "pollIfStale"): 1})
    pg.step(9_000)
    assert pg.n("health") == 1, (
        f"pollIfStale piled up pairs behind a hung ask: {pg.asks}")
    assert pg.n("state") == 1, pg.asks
    pg.step(8_000)
    assert not pg.errors, pg.errors[:3]
    assert pg.n("health") >= 2, (
        f"a hung /api/health pinned the fallback: {pg.asks}")
    assert pg.queue_name() == _QUEUE, pg.queue_name()


def test_answered_pairs_keep_their_two_second_cadence(make_page):
    # Over 24 s (past two timeout spans) every answered pair is followed by
    # the next tick's pair: the timeout never fires on an answered pair.
    pg = make_page()
    pg.step(24_000)
    assert not pg.errors, pg.errors[:3]
    assert pg.n("state") >= 9, pg.asks
    assert pg.queue_name() == _QUEUE, pg.queue_name()
