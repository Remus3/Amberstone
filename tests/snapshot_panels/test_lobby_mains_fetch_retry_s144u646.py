"""
tests/snapshot_panels/test_lobby_mains_fetch_retry_s144u646.py
S144-U-646 (s144 uiux): the Pre-Game Lobby YOUR MAINS card (web/js/main.js
_mainsFetch, GET /api/mains, drawn by _renderMains / _renderMainChamps)
recovers from a failed or hung answer, and never keeps a failed answer as
an empty list.

Before, _mainsFetch marked the key in flight and cleared the mark only when
the request answered, and it read every answer through
`r.ok ? r.json() : null`:
  (a) a request that never answered pinned the key for the page life: the
      card kept its placeholder for good and no later render asked again;
  (b) a failed answer (a 500, or a 2xx body with no main_champs list) was
      CACHED as an empty list for the 60 s TTL - the card read as "no
      mains" and nobody asked again for a minute;
  (c) a network error cleared the mark but asked nobody to render again,
      so a quiet page never asked again, and a busy page (one lobby render
      per 2 s state tick) re-asked it on every tick with no back-off.
Now the fetch runs through web/js/lib/guarded_fetch.js (S144-U-633), keyed
per puuid: a request settles as failed after 15 s (aborted), only a body
carrying a main_champs list is an answer, a failed key is held off for
15 s and then the card asks again on its own (at most 3 in a row), and a
failure with no list to show paints "Main champions unavailable." (CLAUDE.md
error handling) while a failed refresh keeps the last list.

Drive path: the REAL HTTP fallback poll (no ui_mock): /api/state is
answered by page.route with a solo Pre-Game Lobby envelope (phase Lobby,
one synthetic member, no lcu.main_champs, so the card is the /api/mains
hydrate's), /api/state-stream is refused (so the 2 s poll is the only state
source) and time moves with Playwright's clock. The /api/mains body is the
dashboard/routes_lobby_aux.py _serve_mains_get shape. Champion names are
DDragon static names; the member is synthetic (RM-906: no real Riot ID,
puuid, game or match id). Text-first: hit counts and the card's row text.
S144-Q-524: every step waits for the answers it asked for, not a fixed time,
and each test also runs with every mains answer kept back 1500 ms ("held").
"""
import json

import pytest

from tests.snapshot_panels._answer_watch import (
    WATCH_ANSWERS,
    close_watched,
    settle_routes,
)
from tests.snapshot_panels.conftest import _WS_STUB

_HOLD_MS = 1500

_MEMBER = {
    "puuid": "", "summoner_id": 1001, "summoner_name": "SamplePlayer",
    "game_name": "SamplePlayer", "tag_line": "Trist",
    "riot_id": "SamplePlayer#Trist", "is_leader": True, "is_self": True,
    "is_owner": True, "summoner_level": 372, "ready": True,
    "position_preferences": {"first_preference": "MIDDLE",
                             "second_preference": "BOTTOM"},
}
_STATE = {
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
}


def _champ(name, result, kda, games, wins, total_kda):
    return {"name": name,
            "last_match": {"result": result, "kda": kda},
            "overall": {"games": games, "wins": wins,
                        "losses": games - wins, "total_kda": total_kda},
            "averaged": {"kp": 58.2, "dmg": 18500, "cs_per_min": 7.8}}


_ROWS = [
    _champ("Jinx", "WIN", "12/4/8", 24, 14, "8.3/4.1/6.7"),
    _champ("Vayne", "LOSS", "4/9/3", 18, 8, "5.1/6.2/4.0"),
]
_GOOD = json.dumps({"ok": True, "puuid": "", "main_champs": _ROWS})

_READ = """() => {
  const list = document.getElementById('lv-mainchamps-list');
  if (!list) return [null, null];
  const rows = list.querySelectorAll('.lv-mc-row:not(.is-placeholder)');
  const empty = list.querySelector('.home-empty');
  return [rows.length, empty ? empty.textContent.trim() : null];
}"""

_UNAVAILABLE = "Main champions unavailable."


class _Page:
    """One dashboard page on the HTTP poll, parked on the Lobby view.
    mains lists the /api/mains answers in ask order ("ok" | "fail" |
    "nolist" | "neterr" | "hang"); past the list every ask is answered ok.
    hold_ms keeps back every mains answer but a hung one. quiet=True refuses
    /api/state once the first mains ask is seen (no further lobby render
    from a state tick)."""

    def __init__(self, mock_server, pw_browser, mains=(), quiet=False,
                 hold_ms=0):
        self.mains = tuple(mains)
        self.quiet = quiet
        self.hold_ms = hold_ms
        self.hits = 0
        self.parked: dict = {}        # ordinal of the request -> its route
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
        page.route("**/api/state-stream*", lambda route, _r: route.abort())
        page.route("**/api/state", self._state)
        page.route("**/api/mains*", self._mains)
        page.goto(mock_server.url + "/#lobby", wait_until="domcontentloaded",
                  timeout=15_000)
        page.wait_for_function(
            "document.getElementById('lv-mainchamps-list') !== null",
            timeout=10_000)
        self.step(5_000)              # the first poll is due at 4 s

    def _state(self, route, _request):
        if self.quiet and self.hits:
            route.abort("failed")
            return
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(_STATE))

    def _mains(self, route, _request):
        self.hits += 1
        n = self.hits
        verdict = self.mains[n - 1] if n <= len(self.mains) else "ok"
        if verdict == "hang":
            self.parked[n - 1] = route     # never fulfilled by itself
            return
        if self.hold_ms:
            self.page.wait_for_timeout(self.hold_ms)
        if verdict == "neterr":
            route.abort("failed")
            return
        if verdict == "fail":
            route.fulfill(status=500, content_type="application/json",
                          body=json.dumps({"ok": False,
                                           "error": "internal error"}))
            return
        if verdict == "nolist":
            # A 2xx body that is not a mains answer (the shape an unrouted
            # /api/* gives in the snapshot mock server).
            route.fulfill(status=200, content_type="application/json",
                          body="{}")
            return
        route.fulfill(status=200, content_type="application/json",
                      body=_GOOD)

    def settle(self, quiet_ms=100):
        # The state poll renders the lobby, so its answer is waited for too.
        settle_routes(self.page, {"/api/state": (),
                                  "/api/mains": self.parked}, quiet_ms)

    def step(self, ms):
        # 1 s slices, so each timer's promise chain settles before the next
        # one is due.
        for _ in range(ms // 1000):
            self.page.clock.run_for(1000)
            self.settle(quiet_ms=20)
        self.settle()

    def read(self):
        rows, empty = self.page.evaluate(_READ)
        return self.hits, rows, empty

    def close(self):
        close_watched(self.ctx, self.page, list(self.parked.values()))


@pytest.fixture(params=[0, _HOLD_MS], ids=["at_once", "held"])
def make_page(request, mock_server, pw_browser):
    made: list[_Page] = []

    def _make(**kw):
        pg = _Page(mock_server, pw_browser, hold_ms=request.param, **kw)
        made.append(pg)
        return pg

    yield _make
    for pg in made:
        pg.close()


def test_a_healthy_route_paints_the_rows_and_asks_once(make_page):
    pg = make_page()
    first = pg.read()
    pg.step(20_000)                  # ten more lobby renders inside the TTL
    later = pg.read()
    assert not pg.errors, pg.errors[:3]
    assert first[1:] == (2, None), first
    assert later == (1, 2, None), later


def test_a_hung_request_is_given_up_and_asked_again(make_page):
    pg = make_page(mains=("hang",))
    hung = pg.read()
    assert hung[0] == 1 and hung[1] == 0, hung
    pg.step(34_000)                  # 15 s timeout + 15 s back-off + slack
    after = pg.read()
    assert not pg.errors, pg.errors[:3]
    assert after[0] == 2, f"a hung /api/mains was never asked again: {after}"
    assert after[1:] == (2, None), after


@pytest.mark.parametrize("verdict", ["fail", "nolist"])
def test_a_failed_answer_is_not_kept_as_an_empty_list(make_page, verdict):
    pg = make_page(mains=(verdict,))
    failed = pg.read()
    assert failed == (1, 0, _UNAVAILABLE), (
        f"{verdict}: a failed answer must paint the degraded line, "
        f"read {failed}")
    pg.step(18_000)                  # past the 15 s back-off, inside the TTL
    after = pg.read()
    assert not pg.errors, pg.errors[:3]
    assert after == (2, 2, None), (
        f"{verdict}: a failed answer was held as an answer: {after}")


def test_a_busy_page_backs_off_a_failed_answer(make_page):
    # The first ask can go out before the first state tick (the champion
    # index landing renders the parked Lobby view), so the window is 17 s
    # from load: six lobby renders, at most one self re-ask after the 15 s
    # back-off. The parent asked 5 times in it (one per render).
    pg = make_page(mains=("neterr", "neterr", "neterr", "neterr"))
    pg.step(12_000)
    hits, rows, empty = pg.read()
    assert not pg.errors, pg.errors[:3]
    assert hits <= 2, f"re-asked a failed answer {hits - 1} times in 17 s"
    assert (rows, empty) == (0, _UNAVAILABLE), (rows, empty)


def test_a_quiet_page_asks_again_on_its_own(make_page):
    pg = make_page(mains=("neterr",), quiet=True)
    pg.step(18_000)                  # no state tick renders the lobby again
    hits, rows, empty = pg.read()
    assert not pg.errors, pg.errors[:3]
    assert hits == 2, f"a quiet page never asked again: {hits} asks"
    assert (rows, empty) == (2, None), (rows, empty)


def test_a_failed_refresh_keeps_the_last_list(make_page):
    pg = make_page(mains=("ok", "fail"))
    assert pg.read() == (1, 2, None)
    pg.step(62_000)                  # past the 60 s TTL: one refresh ask
    hits, rows, empty = pg.read()
    assert not pg.errors, pg.errors[:3]
    assert hits == 2, hits
    assert (rows, empty) == (2, None), (
        f"a failed refresh blanked the last list: {rows}, {empty}")
