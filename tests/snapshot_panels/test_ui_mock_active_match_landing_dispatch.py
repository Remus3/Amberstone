"""
tests/snapshot_panels/test_ui_mock_active_match_landing_dispatch.py
The Active Match ui_mock fixture paints every widget of the mock dispatch
the moment it lands, not at the next state envelope (session 144, lane
uiux, S144-U-484; filed as S144-U-482).

THE DEFECT. web/js/main.js renders the ?ui_mock=1 Active Match fixture
from three places, each with its own list of renderers:
  - the state-envelope branch of onState: renderActiveMatch,
    renderOverlayDsControls, renderStatsPanel, renderMinimapRect,
    renderMinimapZoi, renderObjectiveChips, renderObjectiveGauges,
    renderNextBuy, renderAramBalance (nine);
  - the _amMockLoad landing re-fire: the first two plus the minimap pair
    (four), so the stats panel, objective chips, objective gauges, next-buy
    and the ARAM balance grid waited for the next envelope (the HTTP
    fallback poll, about 5.4 s after load on the overlay audit page);
  - the #active-match view-change kick: the first two only.
A capture taken at load (the pseudo-screen, an audit sweep) missed those
five widgets, and a page with no envelope at all never showed them.

THE FIX. One helper, _amMockDispatch, holds the nine-renderer list; the
envelope branch, the landing re-fire and the view-change kick all call it.

Pinned here with EVERY state envelope blocked (/api/state and
/api/state-stream aborted at the network layer), so only the landing
re-fire or the view-change kick can paint:
  - ?ui_mock=1&mode=mayhem&overlay=1: the stats panel and next-buy are up
    (both read the derived liveclient the Mayhem fixture carries);
  - ?ui_mock=1&mode=aram#active-match: the ARAM balance grid is live;
  - an anchor that no envelope was delivered (every envelope request was
    aborted, none fulfilled), so a pass cannot come from the poll.
"""
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_ENVELOPE_PATHS = ("/api/state", "/api/state-stream")

_STATE_JS = """() => {
  const vis = (id) => {
    const m = document.getElementById(id);
    if (!m) return null;
    return !m.hidden && m.checkVisibility();
  };
  const ab = document.getElementById('aram-balance-panel');
  return {
    sub: (document.getElementById('am-sub') || {}).textContent || '',
    stats: vis('am-statspanel'),
    nextbuy: vis('am-next-buy'),
    ab: ab ? (ab.dataset.abState || '') : null,
  };
}"""

# The /api/aram-balance map the snapshot server does not serve; any non-empty
# answer resolves the grid (test_aram_balance_view.py carries the real one).
_AB_MAP = {"patch": "16.12.1", "champions": {
    "Ziggs": {"dmg_dealt": 0.95}, "Braum": {"dmg_taken": 1.05}}}


def _open(pw_browser, url, height=1080):
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    seen = {"aborted": 0, "fulfilled": 0}

    def _block(route):
        seen["aborted"] += 1
        route.abort()

    for p in _ENVELOPE_PATHS:
        page.route("**" + p, _block)
        page.route("**" + p + "?*", _block)
    page.route("**/api/aram-balance*", lambda r: r.fulfill(
        status=200, content_type="application/json", body=json.dumps(_AB_MAP)))

    def _resp(resp):
        path = resp.url.split("://", 1)[-1]
        path = "/" + path.split("/", 1)[-1].split("?", 1)[0]
        if path in _ENVELOPE_PATHS:
            seen["fulfilled"] += 1

    page.on("response", _resp)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(url, wait_until="domcontentloaded", timeout=15_000)
    return ctx, page, seen, errors


@pytest.mark.parametrize("height", [1080, 920])
def test_mayhem_overlay_widgets_paint_at_landing_with_no_envelope(
    height, mock_server, pw_browser
):
    ctx, page, seen, errors = _open(
        pw_browser, mock_server.url + "/?ui_mock=1&mode=mayhem&overlay=1",
        height)
    try:
        page.wait_for_function(
            "document.body.dataset.shell === 'overlay'"
            " && (document.getElementById('am-sub')?.textContent || '')"
            ".indexOf('InProgress') >= 0", timeout=10_000)
        # Past the 2 s fallback-poll tick and well inside the 5.4 s the
        # envelope used to take, so the paint is the landing's.
        page.wait_for_timeout(2_500)
        got = page.evaluate(_STATE_JS)
        assert got["stats"] is True, got
        assert got["nextbuy"] is True, got
    finally:
        page.close()
        ctx.close()
    assert seen["fulfilled"] == 0, seen
    assert seen["aborted"] >= 1, seen  # the poll really tried, and was cut
    assert not errors, errors[:3]


def test_aram_balance_grid_is_live_at_landing_with_no_envelope(
    mock_server, pw_browser
):
    ctx, page, seen, errors = _open(
        pw_browser, mock_server.url + "/?ui_mock=1&mode=aram#active-match")
    try:
        page.wait_for_function(
            "(document.getElementById('am-sub')?.textContent || '')"
            ".indexOf('InProgress') >= 0", timeout=10_000)
        page.wait_for_timeout(2_500)
        got = page.evaluate(_STATE_JS)
        assert got["ab"] == "live", got
    finally:
        page.close()
        ctx.close()
    assert seen["fulfilled"] == 0, seen
    assert seen["aborted"] >= 1, seen
    assert not errors, errors[:3]
