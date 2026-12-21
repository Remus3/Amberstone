"""RM-2238: a TFT match launched by the Riot Client drives the view.

tests/snapshot_panels/test_tft_view_follows_the_match_rm2238.py

The Riot Client starts TFT itself, so the League client idles in gameflow phase
"None" for the whole match, or is closed (lcu {}). The view router then picked
the review page during the match, Active Match said "no in-game session", and
the review never opened after it. web/js/lib/tft_view_phase.js corrects the
phase both read, from the served tft_context.

The router itself is unchanged: tests/test_tft_view_phase_rm2238.py holds the
no-change table. Synthetic ids (RM-906).
"""

from __future__ import annotations

import copy
import json

import pytest

from tests.snapshot_panels.test_live_feed_stall_holds_the_game_s144u1005 import (
    _FIX,
    _TICK_MS,
    _open,
)

_LCU = [
    pytest.param({"phase": "None"}, id="league-idle"),
    pytest.param({}, id="league-closed"),
]
_WAIT_VIEW = "(v) => document.body.dataset.view === v"
_LOG_VIEWS = """() => {
  window.__views = [document.body.dataset.view];
  new MutationObserver(() => {
    const v = document.body.dataset.view;
    if (window.__views[window.__views.length - 1] !== v) window.__views.push(v);
  }).observe(document.body, { attributes: true, attributeFilter: ['data-view'] });
}"""


def _match(lcu: dict) -> dict:
    data = json.loads((_FIX / "tft.json").read_text(encoding="utf-8"))
    data["lcu"] = copy.deepcopy(lcu)
    return data


def _over(lcu: dict) -> dict:
    """Build the row served once the TFT client has left the match."""
    data = _match(lcu)
    data["mode_key"] = "client"
    data["coach"] = {}
    data["liveclient"] = {}
    data["tft_context"] = dict(data["tft_context"], phase="post")
    return data


@pytest.mark.parametrize("lcu", _LCU)
def test_the_match_opens_the_tft_page_and_its_end_opens_the_review_once(mock_server, pw_browser, lcu):
    # The page is opened mid-match: it never saw a phase before this row.
    ctx, page, errors = _open(pw_browser, mock_server, _match(lcu), "/")
    try:
        page.wait_for_function(_WAIT_VIEW, arg="active-match", timeout=_TICK_MS)
        page.wait_for_function(
            "() => document.getElementById('am-call-body').innerText.includes('STAGE')",
            timeout=_TICK_MS,
        )
        sub = page.evaluate("() => document.getElementById('am-sub').innerText")
        board = page.evaluate("() => document.getElementById('am-build-body').innerText")
        page.evaluate(_LOG_VIEWS)
        page.wait_for_timeout(5_000)  # more match ticks: the page stays put
        assert page.evaluate("() => window.__views") == ["active-match"]

        mock_server._store["data"] = _over(lcu)
        page.wait_for_function(_WAIT_VIEW, arg="last-match", timeout=_TICK_MS)
        page.wait_for_timeout(5_000)  # more after-game ticks: still the review
        views = page.evaluate("() => window.__views")
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    assert "TFT" in sub, sub
    assert board.strip(), "the TFT board pane is painted"
    assert views == ["active-match", "last-match"], views


@pytest.mark.parametrize("lcu", _LCU)
def test_a_page_opened_after_the_match_is_not_pulled_to_the_review(mock_server, pw_browser, lcu):
    ctx, page, errors = _open(pw_browser, mock_server, _over(lcu), "/")
    try:
        page.wait_for_function(_WAIT_VIEW, arg="home", timeout=_TICK_MS)
        page.evaluate(_LOG_VIEWS)
        page.wait_for_timeout(5_000)
        views = page.evaluate("() => window.__views")
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    assert views == ["home"], views
