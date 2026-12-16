"""
tests/snapshot_panels/test_replay_grid_one_scroll_s144u879.py
S144-U-879 (s144 uiux): the Replay scoreboard is never a scroll box of its
own inside the scrolling main pane.

MEASURED (headless Chromium, /?ui_mock=1#replay, the 10-player Normal Draft
match loaded) before the fix: at the 1920x920 baseline `.replay-grid-wrap`
(web/css/panels/primitives.css) was 360 px tall with 586 px of rows, inside
`.replay-main-pane`, which itself scrolls (1101 px in 727). The wrap is
`flex: 1` (basis 0) with the item-185 `min-height: 360px` floor, so once the
pane's children overflow it shrinks to the floor and scrolls the last four
players inside it. Two scrollers stacked on one axis: the wheel over the
grid moves the inner box first, scrolling the pane all the way down still
shows only six players, and Chromium made the wrap an unnamed Tab stop (a
keyboard-focusable scroller with no focusable child). The same 360-in-586
held at 923x1280.

The fix: `flex: 1 0 auto`. The wrap still grows into free room (at rest it
fills the pane, 562 px at 1920x920) and keeps the 360 px floor, but never
shrinks under its rows, so the pane's one scrollbar reaches every player.
It keeps `overflow: auto` for the sideways scroll at narrow widths
(RM-1777); this pin is about the y axis only.
"""

import pytest

from tests.snapshot_panels.test_focus_ring_token_sites import VIEWPORTS, _new_page
from tests.snapshot_panels.test_replay_timeline_rows_and_grid_reach import (
    _load_first_match,
    _settle_layout,
)

_GRID = """
() => {
  const w = document.querySelector('.replay-grid-wrap');
  const p = document.querySelector('.replay-main-pane');
  const rows = [...w.querySelectorAll('tbody tr')];
  return {
    rows: rows.length,
    wsh: w.scrollHeight, wch: w.clientHeight,
    wh: w.getBoundingClientRect().height,
    wsw: w.scrollWidth, wcw: w.clientWidth,
    psh: p.scrollHeight, pch: p.clientHeight,
    pOverflowY: getComputedStyle(p).overflowY,
  };
}
"""

# Scroll the PANE only (never the wrap) to its end and report where the last
# participant row and the pane's clip edge sit.
_PANE_REACH = """
() => {
  const w = document.querySelector('.replay-grid-wrap');
  const p = document.querySelector('.replay-main-pane');
  p.scrollTop = p.scrollHeight;
  const rows = [...w.querySelectorAll('tbody tr')];
  const last = rows[rows.length - 1].getBoundingClientRect();
  const head = w.querySelector('thead').getBoundingClientRect();
  const pb = p.getBoundingClientRect();
  const edge = Math.min(window.innerHeight, pb.top + p.clientTop + p.clientHeight);
  const top = pb.top + p.clientTop;
  return {lastBottom: last.bottom, headTop: head.top, edge, top,
          wrapScrollTop: w.scrollTop};
}
"""


_TAB_CAP = 600

# One Tab step: "wrap" when focus is on the scoreboard box, "repeat" once
# focus returns to a control already visited (the order has closed) and
# a visited control follows the box; "early" when it closed short of it.
_TAB_STEP = """
() => {
  const a = document.activeElement;
  if (a === document.querySelector('.replay-grid-wrap')) return 'wrap';
  if (!a || a === document.body) return 'none';
  window.__s144u879Seen = window.__s144u879Seen || new Set();
  if (window.__s144u879Seen.has(a)) {
    // Anchor: the walk passed the scoreboard's place in the order (a
    // visited control after the box in the DOM), so a keyboard trap or a
    // short loop cannot close the order early and pass.
    const w = document.querySelector('.replay-grid-wrap');
    const after = [...window.__s144u879Seen].some(
      el => w.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING);
    return after ? 'repeat' : 'early';
  }
  window.__s144u879Seen.add(a);
  return 'new';
}
"""


def _open_rest(page, mock_server):
    page.goto(mock_server.url + "/?ui_mock=1#replay", wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_selector("#replay-match-list .replay-match-row", timeout=10_000)
    _settle_layout(page)


@pytest.mark.parametrize("vp", VIEWPORTS, ids=lambda v: f"{v[0]}x{v[1]}")
def test_scoreboard_never_scrolls_inside_the_pane(mock_server, pw_browser, vp):
    ctx, page, errors = _new_page(pw_browser, mock_server, vp)
    try:
        _load_first_match(page, mock_server)
        m = page.evaluate(_GRID)
        # Anchors: the fixture's first match carries all 10 participants, and
        # the case is the one that matters - the pane itself scrolls.
        assert m["rows"] == 10, m
        assert m["pOverflowY"] in ("auto", "scroll") or vp[0] <= 720, m
        assert m["psh"] > m["pch"], f"pane does not overflow, case vacuous: {m}"
        assert m["wsh"] <= m["wch"] + 1, (
            f"the scoreboard scrolls on y inside the scrolling pane: {m['wsh']} px of rows in a {m['wch']} px box: {m}"
        )
        # The item-185 floor is kept.
        assert m["wh"] >= 359.5, m
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


@pytest.mark.parametrize("vp", VIEWPORTS, ids=lambda v: f"{v[0]}x{v[1]}")
def test_pane_scroll_alone_shows_the_last_player(mock_server, pw_browser, vp):
    ctx, page, errors = _new_page(pw_browser, mock_server, vp)
    try:
        _load_first_match(page, mock_server)
        m = page.evaluate(_PANE_REACH)
        assert m["wrapScrollTop"] == 0, m
        assert m["lastBottom"] <= m["edge"] + 0.5, (
            f"last player row ends at {m['lastBottom']} under the pane clip "
            f"edge {m['edge']} with the pane scrolled to its end: {m}"
        )
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


def test_scoreboard_is_no_tab_stop_at_design(mock_server, pw_browser):
    """At the 1920x920 baseline the table fits the wrap's width, so with no
    y scroll the wrap is no scroller and Chromium gives it no Tab stop."""
    ctx, page, errors = _new_page(pw_browser, mock_server, (1920, 920))
    try:
        _load_first_match(page, mock_server)
        m = page.evaluate(_GRID)
        assert m["wsw"] <= m["wcw"] + 1, f"table wider than the wrap: {m}"
        page.evaluate("document.activeElement && document.activeElement.blur()")
        # Walk the whole Tab order until it comes back round to a stop it has
        # already visited, so a longer page can never pass by running out of
        # presses before the scoreboard's place in the order.
        verdict = None
        for _ in range(_TAB_CAP):
            page.keyboard.press("Tab")
            verdict = page.evaluate(_TAB_STEP)
            if verdict in ("wrap", "repeat", "early"):
                break
        assert verdict != "wrap", "the scoreboard box is an unnamed Tab stop"
        assert verdict != "early", "Tab order closed before passing the scoreboard"
        assert verdict == "repeat", f"Tab order never closed in {_TAB_CAP} presses"
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


@pytest.mark.parametrize("vp", VIEWPORTS, ids=lambda v: f"{v[0]}x{v[1]}")
def test_rest_wrap_still_grows_into_free_room(mock_server, pw_browser, vp):
    """Control (green before and after): with no match loaded the pane does
    not overflow and the wrap keeps filling the room under the scrubber."""
    ctx, page, errors = _new_page(pw_browser, mock_server, vp)
    try:
        _open_rest(page, mock_server)
        m = page.evaluate(_GRID)
        assert m["psh"] <= m["pch"] + 1, m
        assert m["wh"] > 400, f"the wrap no longer grows into free room: {m}"
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
