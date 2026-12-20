"""
tests/snapshot_panels/test_page_poll_rerender_rm2193.py
RM-2193: the ?ui_mock=1 page renders over a test's own paint once its state
poll starts, and the two ways a test is kept safe from it.

ci 48697043634 failed test_spike_markers_strip_renders (strip hidden) and
test_ds_relscore_card_paints_only_the_honest_values (the card read "Jinx",
the fixture's champion, where the test had painted Caitlyn). The mock
server's stream goes quiet after one event, so from 4 s on main.js
pollIfStale renders the fixture again every 2 s: a fast run is over by then,
a slow one is not.

The page clock stands in for the slow run: run_for() fires the page's timers
without waiting for them.
"""
import pytest

from tests.snapshot_panels._page_rerender import rerender_every_frame
from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_item_radial_action_after_repaint import (
    _REPAINT,
    _ROW,
    _owned,
)
from tests.snapshot_panels.test_item_radial_keyboard import _open
from tests.snapshot_panels.test_spike_markers_view import _SPM_PAYLOAD

# Paints the strip by hand, as a panel test does, and says whether it stands.
# The page's own answer is the mock server's {}, which hides the strip.
_PAINT = """async (payload) => {
  const m = await import('/js/panels/spike_markers.js');
  const el = document.getElementById('am-spike-markers');
  m.renderSpikeMarkers(el, payload);
  return el.querySelectorAll('.spm-cell').length;
}"""
_GONE = "() => !document.querySelector('#am-spike-markers .spm-cell')"


class _Clocked:
    """A browser whose contexts run on Playwright's page clock."""

    def __init__(self, browser):
        self._browser = browser

    def new_context(self, **kw):
        ctx = self._browser.new_context(**kw)
        ctx.clock.install()
        return ctx


def _pass_time(page, polls, want=2):
    """Run the page's timers until it has sent `want` more state polls."""
    start = len(polls)
    for _ in range(20):
        page.clock.run_for(2_000)
        # A real round trip, so a poll sent above has been answered.
        page.evaluate("() => fetch('/api/health').then((r) => r.text())")
        if len(polls) - start >= want:
            break
    assert len(polls) - start >= want, "the page never polled: vacuous"


def _count_polls(page):
    polls: list[str] = []
    page.on("request", lambda r: polls.append(r.url)
            if r.url.endswith("/api/state") else None)
    return polls


def _open_spike(mock_server, pw_browser):
    mock_server._store["data"] = {}
    ctx = _Clocked(pw_browser).new_context(
        viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.goto(mock_server.url + "/?ui_mock=1&mode=sr#active-match",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "document.querySelector('#am-sub')?.dataset.amState === 'live'",
        timeout=10_000)
    return ctx, page


def test_the_state_poll_renders_over_a_hand_painted_strip(
        mock_server, pw_browser):
    # The cause. If this goes red the page stopped doing it, and the guards
    # in the sibling tests cost more than they buy.
    ctx, page = _open_spike(mock_server, pw_browser)
    try:
        polls = _count_polls(page)
        _pass_time(page, polls)  # the first landings are behind us
        assert page.evaluate(_PAINT, _SPM_PAYLOAD) == 6
        _pass_time(page, polls)
        page.wait_for_function(_GONE, timeout=10_000)
    finally:
        page.close()
        ctx.close()


def test_rerender_every_frame_is_the_same_hazard(mock_server, pw_browser):
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        rerender_every_frame(page)
        assert page.evaluate(_PAINT, _SPM_PAYLOAD) == 6
        page.wait_for_function(_GONE, timeout=10_000)
        n = page.evaluate("window.__rcRerenders")
        page.wait_for_function(
            "(n) => window.__rcRerenders > n + 2", arg=n, timeout=10_000)
    finally:
        page.close()
        ctx.close()


@pytest.mark.parametrize("query", ["", "&overlay=1"], ids=["dashboard",
                                                          "overlay"])
def test_the_radial_tests_page_keeps_the_tick_they_rendered(
        mock_server, pw_browser, query):
    # The item radial files render their own ticks over several steps, so
    # their page must not render the fixture's in between.
    ctx, page, errors = _open(_Clocked(pw_browser), mock_server, query=query)
    try:
        polls = _count_polls(page)
        bought = page.evaluate(_ROW)[2]["id"]
        assert bought not in _owned(page.evaluate(_ROW)), "vacuous"
        assert page.evaluate(_REPAINT, bought) is True
        assert bought in _owned(page.evaluate(_ROW)), "vacuous"
        _pass_time(page, polls)
        assert bought in _owned(page.evaluate(_ROW)), (
            "the page's own poll rendered over the buy")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors
