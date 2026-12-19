"""
tests/snapshot_panels/test_ui_mock_active_match_map_hung_feed.py
The Active Match MAP pane when /api/vision-state stops ANSWERING (session
144, lane uiux, S144-U-224).

S144-U-220 / U-221 / U-222 taught the pane to say so when the feed fails
(an error status, a network error) or stalls (a 200 with the same t_now). A
request that never answers is neither: the poll fired a new fetch every
500 ms with no timeout and no limit on how many were open, so
- every tick added one more open request: measured 34 and 35 open (35
  and 36 sent) after 15 s of a hung server in two runs, each held until the server or the browser gave up;
- a hang before the first answer left "loading vision..." up for good,
  never "vision feed did not load" (the failure line is painted only when
  a request settles, and none did).
With an answer cached the stall line itself still came, through the
re-render every /api/state update makes (_renderAmMap repaints the cache);
the hung-feed test pins that it still does.

The poll now keeps at most one request open: a tick that finds one still
open repaints the cached answer against the feed's age and sends nothing,
and a request still unanswered after _AM_MAP_FETCH_TIMEOUT_MS (5 s) is
aborted and settles as a failure, so the next tick asks again.

The open-request count is measured in the page: an init script wraps
window.fetch and counts the /api/vision-state requests active_match.js
sends (by the caller's stack; main.js's Home minimap polls the same route)
until each settles or its signal aborts. Time moves with Playwright's clock.
Drive path: /?ui_mock=1&mode=mayhem#active-match with an empty /api/state.
S144-Q-524: the clock is stopped once the pane is up, and every poll tick
waits for the answers it asked for, except a hung one. The two hang tests
also run with every live answer kept back 1000 ms ("held").
"""
import json

import pytest

from tests.snapshot_panels._answer_watch import (
    WATCH_ANSWERS,
    close_watched,
    freeze_clock,
    settle_answers,
)
from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_ui_mock_active_match_map_stall import (
    _COUNT_JS,
    _FRESH,
    _MAP_PNG,
    _ROSTER_FRESH,
    _ROSTER_JS,
    _ROSTER_STALE,
    _STALLED,
    _STATUS_JS,
    _TICK_MS,
    _advance_answered,
    _vs,
)


_VISION = "/api/vision-state"
_HELD = pytest.mark.parametrize("hold_ms", [0, 1000], ids=["at_once", "held"])


class _Feed:
    """The /api/vision-state stand-in. kind: 'live' writes a new t_now on
    every answer, 'hung' never answers (the route is parked under the
    request's ordinal, not fulfilled). hold_ms keeps back a live answer."""

    def __init__(self, kind, hold_ms=0):
        self.kind = kind
        self.hold_ms = hold_ms
        self.hits = 0
        self.parked = {}

    def __call__(self, route):
        self.hits += 1
        hit = self.hits
        if self.kind == "hung":
            self.parked[hit - 1] = route
            return
        if self.hold_ms:
            route.request.frame.page.wait_for_timeout(self.hold_ms)
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(_vs(1_700_000_000.0 + hit)))


def _open(pw_browser, mock_server, feed, fresh=_FRESH):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.clock.install()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_COUNT_JS)
    page.add_init_script(WATCH_ANSWERS)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/vision-state*", feed)
    page.route("**/img/map/*", lambda r: r.fulfill(
        status=200, content_type="image/png", body=_MAP_PNG))
    page.goto(
        mock_server.url + "/?ui_mock=1&mode=mayhem#active-match",
        wait_until="domcontentloaded",
        timeout=15_000,
    )
    page.wait_for_function(
        "(document.getElementById('am-sub')?.dataset.amState || '')"
        " === 'live'",
        timeout=10_000,
    )
    if fresh is not None:
        page.wait_for_function(
            f"({_STATUS_JS})() === {json.dumps(fresh)}", timeout=10_000,
        )
        freeze_clock(page)
    return ctx, page, errors


def _advance(page, feed, ms):
    """Run the page clock ms and one more poll tick forward, tick by tick,
    each once the answers before it have landed (a hung one never does)."""
    for _ in range(ms // _TICK_MS + 1):
        page.clock.run_for(_TICK_MS)
        settle_answers(page, _VISION, feed.parked, quiet_ms=20)
    settle_answers(page, _VISION, feed.parked)
    return page.evaluate(_STATUS_JS)


def _counts(page):
    return page.evaluate("() => Object.assign({}, window.__amVs)")


def test_a_live_feed_keeps_one_request_open_at_a_time(
    mock_server, pw_browser
):
    """Positive control: a feed that answers keeps its counts and the poll
    keeps asking, one request at a time."""
    feed = _Feed("live")
    ctx, page, errors = _open(pw_browser, mock_server, feed)
    try:
        got = _advance_answered(page, 6_000)
        assert got == _FRESH, got
        c = _counts(page)
        assert c["started"] >= 8, c
        assert c["max"] == 1, c
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]


@_HELD
def test_a_hung_feed_reads_stalled_and_keeps_one_request_open(
    hold_ms, mock_server, pw_browser
):
    """The server stops answering after a live start: the counts stand
    under the 10 s cut, then the line reads stalled and the roster "no
    feed"; no more than one request is ever open, a hung one is given up
    and asked again, and the feed's return brings the counts back."""
    feed = _Feed("live", hold_ms)
    ctx, page, errors = _open(pw_browser, mock_server, feed)
    try:
        before = _counts(page)
        feed.kind = "hung"
        got = _advance(page, feed, 5_000)
        assert got == _FRESH, got
        got = _advance(page, feed, 10_000)
        m = _STALLED.match(got)
        assert m, got
        assert 11 <= int(m.group(1)) <= 20, got
        assert page.evaluate(_ROSTER_JS) == _ROSTER_STALE
        c = _counts(page)
        assert c["max"] == 1, c
        assert c["open"] <= 1, c
        # A hung request is given up on and asked again, not waited on for
        # good: about one new request per 5 s over 16 s.
        assert 2 <= c["started"] - before["started"] <= 6, (before, c)
        # The stall line keeps counting while the request is still open.
        later = _STALLED.match(_advance(page, feed, 2_000))
        assert later and int(later.group(1)) > int(m.group(1)), (got, later)
        feed.kind = "live"
        got = _advance(page, feed, 5_000)
        assert got == _FRESH, got
        assert page.evaluate(_ROSTER_JS) == _ROSTER_FRESH
    finally:
        close_watched(ctx, page, list(feed.parked.values()))
    assert not errors, errors[:3]


@_HELD
def test_a_feed_that_hangs_before_its_first_answer_says_it_did_not_load(
    hold_ms, mock_server, pw_browser
):
    """Nothing cached and nothing coming: "loading vision..." gives way to
    "vision feed did not load" once the first request is given up on."""
    feed = _Feed("hung", hold_ms)
    ctx, page, errors = _open(pw_browser, mock_server, feed, fresh=None)
    try:
        page.wait_for_function(
            f"({_STATUS_JS})() === 'loading vision...'", timeout=10_000)
        freeze_clock(page)
        got = _advance(page, feed, 6_000)
        assert got == "vision feed did not load", got
        c = _counts(page)
        assert c["max"] == 1, c
        feed.kind = "live"
        got = _advance(page, feed, 5_000)
        assert got == _FRESH, got
    finally:
        close_watched(ctx, page, list(feed.parked.values()))
    assert not errors, errors[:3]
