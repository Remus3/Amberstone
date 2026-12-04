"""
tests/snapshot_panels/test_state_pollers_hung_request_s144u647.py
S144-U-647 (s144 uiux): the two latched /api/state pollers in web/js/main.js
(setupLcuPoller -> pollLcu, setupMinimapPoller -> pollMinimap) recover from
a hung request.

Each poller holds a closure-local `inflight` latch and cleared it only in the
`finally` after `await fetch("/api/state")`, with no timeout. A request that
never answered therefore pinned its poller for the page life:
  - pollLcu is the lobby / champ-select feed whenever the WebSocket is live
    (the HTTP fallback poll is gated off while frames move) and the SSE
    stream is down: one hung ask froze the Lobby view on its last phase;
  - pollMinimap is the ONLY unconditional in-game overlay feed of
    minimap_rect / zoi / lead / callouts / coach choices (they are absent
    from the :8891 WS push): one hung ask darkened those widgets for good.
Now each poll's request (and its body read) is aborted after
STATE_POLL_TIMEOUT_MS (8 s), the latch clears through the existing catch /
finally, and the next 2 s tick asks again. The latch still holds while a
request is pending, so asks never pile up.

Drive path: the REAL pollers, no ui_mock. The WebSocket is a stub that opens
and sends a heartbeat every second (state.frames moves, so the HTTP fallback
poll stays gated off - the production case where these two pollers are the
only /api/state askers), /api/state-stream is refused, and time moves with
Playwright's clock. Each /api/state ask is tagged with its caller by an init
script that reads the caller's name off the stack (the prior art is
test_tft_active_match_view.py) and sets a test-only request header the route
reads. The Lobby envelope is synthetic (RM-906: no real Riot ID, puuid, game
or match id); the minimap_rect value is the web/data/ui_mock/active_match_sr
fixture's. Text-first: ask counts, #lv-queue-name text, #am-mmrect hidden.
"""
import json

import pytest

_HB_WS_STUB = """
(function () {
  window.WebSocket = function HeartbeatWS(url) {
    this.readyState = 0;
    this.onopen = null; this.onclose = null;
    this.onerror = null; this.onmessage = null;
    const self = this;
    setTimeout(function () {
      self.readyState = 1;
      if (self.onopen) self.onopen({});
    }, 20);
    setInterval(function () {
      if (self.onmessage) {
        self.onmessage({data: JSON.stringify(
          {type: 'heartbeat', t: Date.now() / 1000})});
      }
    }, 1000);
  };
  window.WebSocket.prototype.send = function () {};
  window.WebSocket.prototype.close = function () {};
  window.WebSocket.CONNECTING = 0;
  window.WebSocket.OPEN = 1;
  window.WebSocket.CLOSING = 2;
  window.WebSocket.CLOSED = 3;
})();
"""

# Tags every /api/state ask with its poller (read off the stack, which runs
# synchronously from pollLcu / pollMinimap / pollIfStale up to the fetch).
_TAG_CALLER = """
(function () {
  const orig = window.fetch.bind(window);
  window.fetch = function (input, init) {
    const url = typeof input === 'string' ? input : ((input && input.url) || '');
    if (!url.split('?')[0].endsWith('/api/state')) return orig(input, init);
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
# web/data/ui_mock/active_match_sr.json minimap_rect (a 2560x1440 game.cfg
# rect); no lcu block, so this body drives no lobby / champ-select render.
_SR_STATE = json.dumps({
    "mode_key": "sr",
    "minimap_rect": {"x": 1600, "y": 760, "w": 312, "h": 312, "flip": False,
                     "source": "settings", "native_w": 2560,
                     "native_h": 1440},
    "zoi": None,
})

_QUEUE = "RANKED SOLO/DUO"


class _Page:
    """One dashboard page whose /api/state asks are answered per caller.
    bodies maps caller -> the JSON body it gets; hang maps caller -> how
    many of its first asks are parked (never answered by the route)."""

    def __init__(self, mock_server, pw_browser, path, bodies, hang=None):
        self.bodies = dict(bodies)
        self.hang = dict(hang or {})
        self.asks: dict[str, int] = {}
        self.parked: list = []
        self.errors: list[str] = []
        mock_server._store["data"] = {}
        self.ctx = pw_browser.new_context(
            ignore_https_errors=True, viewport={"width": 1920, "height": 920})
        page = self.page = self.ctx.new_page()
        page.clock.install()
        page.add_init_script(_HB_WS_STUB)
        page.add_init_script(_TAG_CALLER)
        page.on("pageerror", lambda err: self.errors.append(str(err)))
        # String-glob matchers, one call each (RM-1506).
        page.route("**/api/state-stream*", lambda route, _r: route.abort())
        page.route("**/api/state", self._state)
        page.goto(mock_server.url + path, wait_until="domcontentloaded",
                  timeout=15_000)
        page.wait_for_function("document.body !== null", timeout=10_000)
        self.page.wait_for_timeout(500)

    def _state(self, route, request):
        who = request.headers.get("x-rc-test-caller", "other")
        n = self.asks.get(who, 0) + 1
        self.asks[who] = n
        if n <= self.hang.get(who, 0):
            self.parked.append(route)       # never fulfilled by itself
            return
        route.fulfill(status=200, content_type="application/json",
                      body=self.bodies.get(who, "{}"))

    def step(self, ms):
        # 1 s slices, so each timer's promise chain settles before the next
        # one is due.
        for _ in range(ms // 1000):
            self.page.clock.run_for(1000)
            self.page.wait_for_timeout(30)
        self.page.wait_for_timeout(500)

    def n(self, who):
        return self.asks.get(who, 0)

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

    def _make(path, bodies, hang=None):
        pg = _Page(mock_server, pw_browser, path, bodies, hang)
        made.append(pg)
        return pg

    yield _make
    for pg in made:
        pg.close()


def _queue_name(pg):
    return pg.page.evaluate(
        "(() => { const e = document.getElementById('lv-queue-name');"
        " return e ? e.textContent.trim() : null; })()")


def _rect_shown(pg):
    return pg.page.evaluate(
        "(() => { const e = document.getElementById('am-mmrect');"
        " return e ? !e.hidden : null; })()")


def test_the_lcu_poller_is_the_only_lobby_feed_while_the_ws_is_live(
        make_page):
    pg = make_page("/#lobby", {"pollLcu": _LOBBY_STATE})
    pg.step(10_000)
    assert not pg.errors, pg.errors[:3]
    assert pg.n("pollIfStale") == 0, pg.asks
    assert pg.n("pollLcu") >= 4, pg.asks
    assert _queue_name(pg) == _QUEUE


def test_a_hung_lcu_poll_is_given_up_and_asked_again(make_page):
    pg = make_page("/#lobby", {"pollLcu": _LOBBY_STATE},
                   hang={"pollLcu": 1})
    pg.step(5_000)
    # Still pending: the latch holds, so no second ask piles up behind it.
    assert pg.n("pollLcu") == 1, pg.asks
    assert _queue_name(pg) != _QUEUE
    pg.step(8_000)                   # past the 8 s timeout + one 2 s tick
    assert not pg.errors, pg.errors[:3]
    assert pg.n("pollLcu") >= 2, (
        f"a hung /api/state pinned pollLcu for good: {pg.asks}")
    assert _queue_name(pg) == _QUEUE, _queue_name(pg)


def test_the_minimap_poller_paints_the_rect_while_the_ws_is_live(make_page):
    pg = make_page("/?overlay=1", {"pollMinimap": _SR_STATE})
    pg.step(6_000)
    assert not pg.errors, pg.errors[:3]
    assert pg.n("pollIfStale") == 0, pg.asks
    assert pg.n("pollMinimap") >= 3, pg.asks
    assert _rect_shown(pg) is True


def test_a_hung_minimap_poll_is_given_up_and_asked_again(make_page):
    pg = make_page("/?overlay=1", {"pollMinimap": _SR_STATE},
                   hang={"pollMinimap": 1})
    pg.step(5_000)
    assert pg.n("pollMinimap") == 1, pg.asks
    assert _rect_shown(pg) is not True
    pg.step(8_000)
    assert not pg.errors, pg.errors[:3]
    assert pg.n("pollMinimap") >= 2, (
        f"a hung /api/state pinned pollMinimap for good: {pg.asks}")
    assert _rect_shown(pg) is True


def test_answered_polls_keep_their_two_second_cadence(make_page):
    # Over 20 s (past two timeout spans) every answered poll is followed by
    # the next tick's ask: the timeout never fires on an answered request,
    # and the rect stays painted.
    pg = make_page("/?overlay=1", {"pollMinimap": _SR_STATE})
    pg.step(20_000)
    assert not pg.errors, pg.errors[:3]
    assert pg.n("pollMinimap") >= 9, pg.asks
    assert _rect_shown(pg) is True
