"""RM-2253: a League game that ends while the state stream is down keeps its review.

tests/snapshot_panels/test_league_review_survives_stream_down_rm2253.py

With /api/state-stream silent for 4 s, the LCU poller in web/js/main.js
(setupLcuPoller, pollLcu) is the reader that sees the game end. It handed the
EndOfGame phase to the view router before it stamped the new row's liveclient,
so the router still saw the ended game's live block: the game-end edge pinned
the review, the same pass resolved to last-match, the stale-manual clear wiped
the pin, and the next poll (liveclient now empty) went Home. RM-2238 fixed the
order for TFT rows only.

The test blocks the stream, and also /api/health once the mode is stamped, so
the HTTP fallback poller (which stamps in the right order) cannot reach the end
row first: pollLcu alone sees it, as it does when the WS feed is still alive.
The router (_viewAutoDerive) is unchanged by the fix.

Synthetic values only (RM-906).
"""

from __future__ import annotations

import copy
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_live_feed_stall_holds_the_game_s144u1005 import (
    _FIX,
    _LIVE,
    _TICK_MS,
)

_POLL_MS = 2_000
_LOG_VIEWS = """() => {
  window.__views = [document.body.dataset.view];
  new MutationObserver(() => {
    const v = document.body.dataset.view;
    if (window.__views[window.__views.length - 1] !== v) window.__views.push(v);
  }).observe(document.body, { attributes: true, attributeFilter: ['data-view'] });
}"""
_MODES = [
    pytest.param("sr.json", "sr", id="sr"),
    pytest.param("aram.json", "aram", id="aram"),
    pytest.param("arena.json", "arena", id="arena"),
    pytest.param("brawl.json", "brawl", id="brawl"),
]


def _in_game(name: str, mode: str) -> dict:
    data = copy.deepcopy(json.loads((_FIX / name).read_text(encoding="utf-8")))
    data["mode_key"] = mode
    data["lcu"] = dict(data.get("lcu") or {}, phase="InProgress")
    data["liveclient"] = dict(_LIVE)
    return data


def _ended(name: str, mode: str) -> dict:
    """Build the row served once the League client reports the game over."""
    data = _in_game(name, mode)
    data["mode_key"] = "client"
    data["coach"] = {}
    data["liveclient"] = {}
    data["lcu"] = dict(data["lcu"], phase="EndOfGame")
    return data


@pytest.mark.parametrize(("name", "mode"), _MODES)
def test_a_game_that_ends_with_the_stream_down_stays_on_the_review(mock_server, pw_browser, name, mode):
    mock_server._store["data"] = _in_game(name, mode)
    health_down = {"on": False}

    def _health(route):
        if health_down["on"]:
            route.abort()
        else:
            route.continue_()

    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.route("**/api/state-stream", lambda route: route.abort())
    page.route("**/api/health", _health)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    reviews: list[str] = []
    page.on("request", lambda req: reviews.append(req.url) if "/api/last-match" in req.url else None)
    try:
        page.goto(mock_server.url + "/", wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function("() => document.body.dataset.view === 'active-match'", timeout=_TICK_MS)
        page.wait_for_function("(m) => document.body.dataset.mode === m", arg=mode, timeout=_TICK_MS)
        health_down["on"] = True
        page.wait_for_timeout(_POLL_MS + 500)  # let a fallback pair in flight land
        page.evaluate(_LOG_VIEWS)
        before = len(reviews)

        mock_server._store["data"] = _ended(name, mode)
        page.wait_for_function("() => document.body.dataset.view === 'last-match'", timeout=_TICK_MS)
        landed = len(reviews)
        page.wait_for_timeout(3 * _POLL_MS + 500)  # three more polls of the ended game
        views = page.evaluate("() => window.__views")
        after = len(reviews)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    assert views == ["active-match", "last-match"], views
    assert landed == before + 1, f"the game end fetches the review once: {reviews[before:]}"
    assert after == landed, f"the review was fetched again on later polls: {reviews[before:]}"
