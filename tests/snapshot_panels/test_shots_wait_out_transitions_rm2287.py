"""
tests/snapshot_panels/test_shots_wait_out_transitions_rm2287.py
RM-2287: a test that reads pixels sees the page after its transitions.

Under reduced motion web/css/panels/input_activity.css gives every element a
0.01 ms transition on every property, so a changed palette, a hidden node or a
moved focus is painted one or more frames late, and later on a busy box. A
shot taken in that gap shows the old page, or something between the two.

Here the browser plays transitions 100000 times slower, so one that nobody
waits out is still running at the read. Each test below was red that way
before its file ended the transitions first.
"""
import pytest

from tests.snapshot_panels import (
    test_chart_marks_in_high_contrast_s144u1062 as marks,
)
from tests.snapshot_panels import (
    test_focus_ring_in_high_contrast_s144u1045 as ring,
)
from tests.snapshot_panels import (
    test_objective_dial_no_timer_no_arc_s144u1064 as dial,
)
from tests.snapshot_panels import (
    test_selected_state_in_high_contrast_s144u1047 as picked,
)
from tests.snapshot_panels import (
    test_svg_text_in_high_contrast_s144u1061 as words,
)


class _Slowed:
    """A browser whose pages play transitions 100000 times slower."""

    def __init__(self, browser):
        self._browser = browser

    def new_context(self, **kw):
        ctx = self._browser.new_context(**kw)
        real = ctx.new_page

        def new_page():
            page = real()
            cdp = ctx.new_cdp_session(page)
            cdp.send("Animation.enable")
            cdp.send("Animation.setPlaybackRate", {"playbackRate": 0.00001})
            return page

        ctx.new_page = new_page
        return ctx


_CASES = {
    "dial": lambda s, b: dial.test_a_dial_without_a_timer_paints_no_arc(
        "active", "light", s, b),
    "swatch": lambda s, b: marks.test_a_legend_swatch_looks_like_its_line(
        "flow", ".pf-legend-item.pf-win", ".pf-legend-item.pf-loss", s, b),
    "picked": lambda s, b: picked.test_every_picked_control_draws_its_mark(
        "lobby", s, b),
    "words": lambda s, b: words.test_the_words_come_out_dark_on_a_light_page(
        "flow", s, b),
    "ring": lambda s, b: ring.test_every_tab_stop_draws_a_ring_in_high_contrast(
        "home", "sr", "", s, b),
}


@pytest.mark.parametrize("case", list(_CASES))
def test_a_slow_transition_does_not_reach_the_read(case, mock_server, pw_browser):
    _CASES[case](mock_server, _Slowed(pw_browser))


def test_the_transitions_really_are_held(mock_server, pw_browser):
    """Never vacuous: a hidden node is still painted 300 ms later."""
    ctx = _Slowed(pw_browser).new_context(reduced_motion="reduce")
    page = ctx.new_page()
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#home",
                  wait_until="load", timeout=15_000)
        page.evaluate("""() => {
          document.getElementById('home-overlay').style.visibility = 'hidden'; }""")
        page.wait_for_timeout(300)
        assert page.evaluate("""() => getComputedStyle(
          document.getElementById('home-overlay')).visibility""") == "visible"
    finally:
        ctx.close()
