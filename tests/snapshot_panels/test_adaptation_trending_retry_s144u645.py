"""
tests/snapshot_panels/test_adaptation_trending_retry_s144u645.py
S144-U-645 (s144 uiux): the dashboard ADAPTATION panel (web/js/main.js
fetchAdaptation, GET /api/adaptation) and its hot / cold streak rows
(fetchTrending, GET /api/trending) recover from a failed or hung answer,
and a busy page no longer re-asks a failed answer on every state tick.

Both routes are proxied by :8888 to the agents supervisor (:8890), so a
supervisor that is down answers 502 on every ask. Before, each fetch
marked ONE module-wide flag in flight and cleared it only when the request
answered, and the only asker is the state handler (one call per /api/state
tick), so
  (a) a request that never answered pinned the flag for the page life: the
      panel read "fetching..." and the streak rows "-" for good, and no
      later tick - not even a champion change - asked again;
  (b) a failed answer (a 502, a network error) cleared the flag but asked
      nobody again, so a quiet page (no further tick) never asked again;
  (c) on a busy page every 2 s tick re-asked a failed answer at once, with
      no back-off;
  (d) one flag for every key: a champion change while a request was in
      flight was dropped, and the old champion's answer painted when it
      landed.
Now both fetches run through web/js/lib/guarded_fetch.js (S144-U-633),
keyed per (champion, mode, enemies) and per mode: a request settles as
failed after 15 s (aborted), the key is held off for 15 s, then the fetch
asks again on its own, at most 3 times in a row; an answer for a key the
page no longer wants is dropped.

Drive path: the REAL HTTP fallback poll (no ui_mock): /api/state is
answered by page.route with the sr fixture (tests/snapshot_panels/
fixtures/sr.json: coach.champion and coach.enemy_comp), /api/state-stream
is refused (so the 2 s poll is the only state source) and time moves with
Playwright's clock. The /api/adaptation body is the documented
coaches/adaptation_hint_champion.for_champion shape (its docstring
example, the requested champion's name); the /api/trending body is the
coaches/adaptation_hint_aggregates.kda_trends shape. Champion names are
DDragon static names, not player data. Text-first: hit counts, the
panel's status / champion line and the hot streak row. No pixels; no game,
match or player id anywhere (RM-906).
S144-Q-524: every step waits for the answers it asked for, not a fixed time,
and each test also runs with every answer kept back 1500 ms ("held").
"""
import copy
import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from tests.snapshot_panels._answer_watch import (
    WATCH_ANSWERS,
    close_watched,
    settle_routes,
)
from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
_SR = json.loads((ROOT / "tests" / "snapshot_panels" / "fixtures" / "sr.json")
                 .read_text(encoding="utf-8"))
_ME = _SR["coach"]["champion"]          # "Jinx"
_OTHER = "Ahri"

_HOLD_MS = 1500

_READ = """() => {
  const t = (id) => {
    const e = document.getElementById(id);
    return e ? e.textContent : null;
  };
  return [t('adapt-status'), t('adapt-champ'), t('streaks-hot')];
}"""


def _adapt_body(champion):
    return json.dumps({
        "champion": champion, "mode": "sr_ranked", "present": True,
        "games_played": 61, "wins": 33, "losses": 28, "win_rate": 0.541,
        "recent_win_rate": 0.40, "recent_sample_size": 10,
        "avg_duration_sec": 1142.3,
        "counters": [{"opponent": "Xerath", "sample": 5, "observed_wr": 1.0,
                      "baseline_wr": 0.54, "delta": 0.459}],
    })


def _trend_body(mode):
    return json.dumps({
        "mode": mode,
        "hot": [{"champion": _ME, "baseline_ratio": 2.9,
                 "recent_ratio": 3.75, "delta": 0.85, "sample": 10}],
        "cold": [{"champion": "Ashe", "baseline_ratio": 3.1,
                  "recent_ratio": 2.48, "delta": -0.62, "sample": 8}],
    })


_HOT = f"{_ME} +0.85"
_GOOD = "61 games"


class _Page:
    """One dashboard page on the HTTP poll. adapt / trend list the answers
    in ask order ("ok" | "fail" | "neterr" | "hang" | "park"); past the
    list every ask is answered ok. hold_ms keeps back every answer but a
    parked one. quiet=True refuses /api/state once the
    first adaptation ask is seen (no further tick; the page also reads
    /api/state outside the poll, so a count of state answers would not
    do)."""

    def __init__(self, mock_server, pw_browser, adapt=(), trend=(),
                 quiet=False, hold_ms=0):
        self.adapt = tuple(adapt)
        self.trend = tuple(trend)
        self.quiet = quiet
        self.hold_ms = hold_ms
        self.state = copy.deepcopy(_SR)
        self.state_hits = 0
        self.adapt_champs: list[str] = []
        self.trend_hits = 0
        # Route part -> {ordinal of the page's request: (route, body)}.
        self.parked = {"/api/adaptation": {}, "/api/trending": {}}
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
        page.route("**/api/adaptation*", self._adaptation)
        page.route("**/api/trending*", self._trending)
        page.goto(mock_server.url + "/#home", wait_until="domcontentloaded",
                  timeout=15_000)
        page.wait_for_function(
            "document.getElementById('adapt-status') !== null",
            timeout=10_000)
        self.step(5_000)              # the first poll is due at 4 s

    def _state(self, route, _request):
        self.state_hits += 1
        if self.quiet and self.adapt_champs:
            route.abort("failed")
            return
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(self.state))

    def _verdict(self, part, route, verdicts, n, body):
        verdict = verdicts[n - 1] if n <= len(verdicts) else "ok"
        if verdict in ("hang", "park"):
            self.parked[part][n - 1] = (route, body)  # not answered here
            return
        if self.hold_ms:
            self.page.wait_for_timeout(self.hold_ms)
        if verdict == "neterr":
            route.abort("failed")
            return
        if verdict == "fail":
            # :8888's proxy answer when the agents supervisor is down.
            route.fulfill(status=502, content_type="text/plain",
                          body="bad gateway")
            return
        route.fulfill(status=200, content_type="application/json", body=body)

    def _adaptation(self, route, request):
        champ = parse_qs(urlsplit(request.url).query).get("champion", [""])[0]
        self.adapt_champs.append(champ)
        self._verdict("/api/adaptation", route, self.adapt,
                      len(self.adapt_champs), _adapt_body(champ))

    def _trending(self, route, request):
        self.trend_hits += 1
        mode = parse_qs(urlsplit(request.url).query).get("mode", [""])[0]
        self._verdict("/api/trending", route, self.trend, self.trend_hits,
                      _trend_body(mode))

    def settle(self, quiet_ms=100):
        # The state poll is what asks the two routes, so its own answer is
        # waited for too.
        settle_routes(self.page, {"/api/state": (), **self.parked}, quiet_ms)

    def release_parked(self):
        for left in self.parked.values():
            for route, body in left.values():
                route.fulfill(status=200, content_type="application/json",
                              body=body)
            left.clear()
        self.settle()

    def step(self, ms):
        # 1 s slices, so each timer's promise chain settles before the next
        # one is due.
        for _ in range(ms // 1000):
            self.page.clock.run_for(1000)
            self.settle(quiet_ms=20)
        self.settle()

    def read(self):
        status, champ, hot = self.page.evaluate(_READ)
        return len(self.adapt_champs), self.trend_hits, status, champ, hot

    def close(self):
        close_watched(self.ctx, self.page,
                      [route for left in self.parked.values()
                       for route, _body in left.values()])


def _champ_line(champion):
    return f"{champion}  (sr_ranked)"


@pytest.fixture(scope="module", params=[0, _HOLD_MS], ids=["at_once", "held"])
def hold_ms(request):
    return request.param


# ---- a healthy supervisor -------------------------------------------------

def test_a_healthy_route_paints_both_and_asks_once(
        hold_ms, mock_server, pw_browser):
    pg = _Page(mock_server, pw_browser, hold_ms=hold_ms)
    try:
        reads = [pg.read()]
        pg.step(4_000)               # two more ticks inside the 8 s refresh
        reads.append(pg.read())
        assert not pg.errors, pg.errors[:3]
        assert set(pg.adapt_champs) == {_ME}, pg.adapt_champs
    finally:
        pg.close()
    good = (_GOOD, _champ_line(_ME), _HOT)
    assert reads == [(1, 1) + good, (1, 1) + good], reads


# ---- (a) / (b): a failed or hung first answer on a quiet page -------------

_FIRST = ("fail", "neterr", "hang")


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
            pg = _Page(mock_server, pw_browser, adapt=(kind,),
                       trend=(kind,), quiet=True, hold_ms=hold_ms)
            reads = [pg.read()]
            for ms in (8_000, 27_000):     # t = 13 s, then t = 40 s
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
def test_a_failed_or_hung_first_answer_is_not_re_asked_inside_the_back_off(
        measured, hold_ms, mock_server, pw_browser, kind):
    reads = _first(measured, mock_server, pw_browser, kind, hold_ms)
    assert reads[0][:2] == (1, 1), reads
    assert reads[1][:2] == (1, 1), (
        f"{kind}: asked again inside the 15 s window: {reads}")
    assert reads[1][4] == "-", reads


@pytest.mark.parametrize("kind", ["fail", "neterr"])
def test_a_failed_answer_paints_a_friendly_status_not_a_raw_error(
        measured, hold_ms, mock_server, pw_browser, kind):
    reads = _first(measured, mock_server, pw_browser, kind, hold_ms)
    assert reads[1][2] == "unavailable", (
        f"{kind}: the panel status must read 'unavailable', never an http "
        f"code or a fetch error: {reads}")


@pytest.mark.parametrize("kind", _FIRST)
def test_both_ask_again_and_paint_on_a_quiet_page(
        measured, hold_ms, mock_server, pw_browser, kind):
    reads = _first(measured, mock_server, pw_browser, kind, hold_ms)
    assert reads[2] == (2, 2, _GOOD, _champ_line(_ME), _HOT), (
        f"{kind}: expected exactly one re-ask each and a painted panel by "
        f"40 s with no state tick: {reads}")


# ---- (c): a busy page re-asking a failed answer ---------------------------

def test_ticks_inside_the_back_off_do_not_re_ask_a_failed_answer(
        hold_ms, mock_server, pw_browser):
    pg = _Page(mock_server, pw_browser, adapt=("fail", "fail"),
               trend=("fail", "fail"), hold_ms=hold_ms)
    try:
        pg.step(12_000)              # six 2 s state ticks after the fail
        reads = [pg.read()]
        assert pg.state_hits >= 6, pg.state_hits
        assert not pg.errors, pg.errors[:3]
    finally:
        pg.close()
    assert reads[0][:3] == (1, 1, "unavailable"), (
        f"each tick re-asked the failed answer with no back-off: {reads}")


def test_a_hung_answer_on_a_busy_page_is_asked_again(
        hold_ms, mock_server, pw_browser):
    pg = _Page(mock_server, pw_browser, adapt=("hang",), trend=("hang",),
               hold_ms=hold_ms)
    try:
        pg.step(35_000)              # t = 40 s
        reads = [pg.read()]
        assert not pg.errors, pg.errors[:3]
    finally:
        pg.close()
    assert reads == [(2, 2, _GOOD, _champ_line(_ME), _HOT)], reads


def test_retries_stop_after_three_failures_in_a_row(
        hold_ms, mock_server, pw_browser):
    # Every ask fails on a quiet page: the first ask plus 3 self-retries,
    # then the panel waits for a tick instead of asking every 15 s.
    pg = _Page(mock_server, pw_browser, adapt=("fail",) * 10,
               trend=("fail",) * 10, quiet=True, hold_ms=hold_ms)
    try:
        pg.step(100_000)
        reads = [pg.read()]
        assert not pg.errors, pg.errors[:3]
    finally:
        pg.close()
    assert reads[0][:3] == (4, 4, "unavailable"), reads


# ---- (d): a champion change while a request is in flight ------------------

def test_a_champion_change_is_asked_while_the_old_request_hangs(
        hold_ms, mock_server, pw_browser):
    pg = _Page(mock_server, pw_browser, adapt=("hang",), hold_ms=hold_ms)
    try:
        pg.state["coach"]["champion"] = _OTHER
        pg.step(4_000)
        reads = [pg.read()]
        champs = list(pg.adapt_champs)
        assert not pg.errors, pg.errors[:3]
    finally:
        pg.close()
    assert champs[:2] == [_ME, _OTHER], champs
    assert reads[0][2:4] == (_GOOD, _champ_line(_OTHER)), reads


def test_the_old_champions_late_answer_does_not_paint(
        hold_ms, mock_server, pw_browser):
    pg = _Page(mock_server, pw_browser, adapt=("park",), hold_ms=hold_ms)
    try:
        pg.state["coach"]["champion"] = _OTHER
        pg.step(4_000)
        before = pg.read()
        pg.release_parked()          # the old champion's answer lands now
        after = pg.read()
        champs = list(pg.adapt_champs)
        assert not pg.errors, pg.errors[:3]
    finally:
        pg.close()
    assert champs[:2] == [_ME, _OTHER], champs
    assert before[3] == _champ_line(_OTHER), before
    assert after[3] == _champ_line(_OTHER), (
        f"the old champion's late answer painted over the new one: {after}")
