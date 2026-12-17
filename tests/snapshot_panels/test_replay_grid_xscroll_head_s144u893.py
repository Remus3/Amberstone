"""
tests/snapshot_panels/test_replay_grid_xscroll_head_s144u893.py
S144-U-893 (s144 uiux): where the Replay scoreboard scrolls sideways, its
head still stays in view down a 16-player Arena scoreboard.

S144-U-890 pinned the head (`.replay-grid th`, position: sticky) to the
scrolling pane where the table fits its wrap, by making the wrap
`overflow: clip` there. Where the table is WIDER than the wrap (923 wide,
640 and under) the wrap keeps `overflow: auto` for the sideways scroll
(RM-1777), so it stays the head's scroll container, and it never scrolls on
y (S144-U-879): a sticky box cannot follow a y scroller past an x scroller,
and the head scrolled away with the page (the FUTURE row S144-U-890 filed).

The fix: dev.js `_replayGridSyncHead` sets `--replay-head-shift` on the
wrap, how far the table's top has gone above the visible top edge (the
highest clipping ancestor's padding edge), held inside the table, and
primitives.css moves the head cells down by it while `data-xscroll` is
"true". The 16 rows are the real-game rows of the S144-U-890 file (its
fixture and probe are reused, not copied).
"""

import pytest

from tests.snapshot_panels.test_replay_grid_sticky_head_s144u890 import _AT, _open_arena
from tests.snapshot_panels.test_replay_timeline_rows_and_grid_reach import _settle_layout

# Scroll the page's scroller so the table's row `k` (0-based, -1 = last) sits
# `gap` px under the scroller's top edge, wait two frames for the rAF-driven
# head, then report through the S144-U-890 probe at that scrollTop.
_TO_ROW = """
async ([k, gap]) => {
  const w = document.querySelector('.replay-grid-wrap');
  const pane = document.querySelector('.replay-main-pane');
  const p = /(auto|scroll)/.test(getComputedStyle(pane).overflowY)
    ? pane : pane.closest('.view-section');
  const rows = [...w.querySelectorAll('tbody tr')];
  const r = rows[k < 0 ? rows.length + k : k];
  const top = p.getBoundingClientRect().top + p.clientTop;
  p.scrollTop += r.getBoundingClientRect().top - top - gap;
  await new Promise(res => requestAnimationFrame(() => requestAnimationFrame(res)));
  return p.scrollTop;
}
"""

# Extra facts the S144-U-890 probe does not report: the head against the
# table and the wrap, and each head cell against its column's cells.
_EXTRA = """
() => {
  const w = document.querySelector('.replay-grid-wrap');
  const table = w.querySelector('table');
  const tb = table.getBoundingClientRect();
  const ths = [...w.querySelectorAll('thead th')];
  const first = w.querySelector('tbody tr').children;
  const drift = ths.map((th, i) => Math.abs(th.getBoundingClientRect().left - first[i].getBoundingClientRect().left));
  return {
    tableTop: tb.top, tableBottom: tb.bottom,
    headBottom: ths[0].getBoundingClientRect().bottom,
    wsh: w.scrollHeight, wch: w.clientHeight, wsl: w.scrollLeft,
    wsw: w.scrollWidth, wcw: w.clientWidth,
    maxDrift: Math.max(...drift), cols: ths.length, firstCols: first.length,
    shift: w.style.getPropertyValue('--replay-head-shift'),
    xscroll: w.dataset.xscroll || null,
  };
}
"""

# Viewports where the 7-column table is wider than its wrap, so the wrap
# scrolls sideways (S144-U-880 measured 923x1280, 640 and 480); the heights
# are cut so the 16-player page scrolls on y.
_WIDE = [(923, 700), (640, 900), (480, 800)]


def _check_pinned(m, x, vp):
    # Premise: 16 rows, the table really scrolls sideways, the page scrolls,
    # and the table's own top has gone above the scroller's top edge.
    assert m["rows"] == 16, m
    assert x["xscroll"] == "true", (m, x)
    assert m["tableW"] > m["wrapCw"] + 1, f"case vacuous, the table fits: {m}"
    assert m["overflowX"] == "auto", m
    assert m["psh"] > m["pch"], m
    assert m["wrapTop"] < m["top"] - 40, f"head never left its place, case vacuous: {m}"
    assert m["scroller"] == ("view" if vp[0] <= 720 else "pane"), m
    # The head is in view at the scroller's top edge, over the rows.
    assert m["top"] - 1 <= m["headTop"] <= m["top"] + 2, (
        f"the sideways-scrolling scoreboard head left the view: head top {m['headTop']}, scroller top {m['top']}: {m}"
    )
    assert m["headHit"], f"a row paints over the pinned head: {m}"
    assert not m["aboveIsRow"], f"a row shows above the pinned head: {m}"
    # Moving the head never grows the wrap's own scroll area (no y scroll).
    assert x["wsh"] <= x["wch"] + 1, x


@pytest.mark.parametrize("vp", _WIDE, ids=lambda v: f"{v[0]}x{v[1]}")
def test_head_stays_in_view_at_the_last_player(mock_server, pw_browser, vp):
    ctx, page, errors = _open_arena(pw_browser, mock_server, vp)
    try:
        # The last player's row just under the head's height below the edge.
        st = page.evaluate(_TO_ROW, [-1, 60])
        m = page.evaluate(_AT, st)
        x = page.evaluate(_EXTRA)
        assert m["lastTop"] >= m["top"], m
        _check_pinned(m, x, vp)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


@pytest.mark.parametrize("vp", _WIDE, ids=lambda v: f"{v[0]}x{v[1]}")
def test_head_rests_in_place(mock_server, pw_browser, vp):
    ctx, page, errors = _open_arena(pw_browser, mock_server, vp)
    try:
        m = page.evaluate(_AT, 0)
        x = page.evaluate(_EXTRA)
        assert x["xscroll"] == "true", x
        # At rest the head sits on its own row, not pulled anywhere.
        assert abs(m["headTop"] - x["tableTop"]) <= 1, (m, x)
        assert x["shift"] in ("", "0px"), x
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


def test_head_never_runs_past_the_last_row(mock_server, pw_browser):
    # Scrolled until the table is all but gone above the edge, the head is
    # held on the table: its bottom at the table's bottom, never below it.
    # The mock page ends too soon under the table to scroll it that far, so
    # a tall spacer is put after the wrap (the scroller's content only).
    ctx, page, errors = _open_arena(pw_browser, mock_server, (640, 900))
    try:
        page.evaluate(
            "() => { const d = document.createElement('div'); d.style.height = '2000px';"
            " document.querySelector('.replay-grid-wrap').after(d); }"
        )
        st = page.evaluate(_TO_ROW, [-1, -20])
        page.evaluate(_AT, st)
        x = page.evaluate(_EXTRA)
        assert x["tableBottom"] > 0, f"case vacuous, the table left the window: {x}"
        assert x["headBottom"] <= x["tableBottom"] + 1, x
        assert x["headBottom"] >= x["tableBottom"] - 1, f"head not held on the table at its end: {x}"
        assert x["wsh"] <= x["wch"] + 1, x
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


def test_pinned_head_keeps_its_columns_when_scrolled_sideways(mock_server, pw_browser):
    # The head moves down only: scrolled sideways too, every head cell stays
    # over its own column.
    ctx, page, errors = _open_arena(pw_browser, mock_server, (640, 900))
    try:
        st = page.evaluate(_TO_ROW, [-1, 60])
        page.evaluate("() => { const w = document.querySelector('.replay-grid-wrap'); w.scrollLeft = w.scrollWidth; }")
        page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
        m = page.evaluate(_AT, st)
        x = page.evaluate(_EXTRA)
        assert x["wsl"] > 0, f"case vacuous, no sideways scroll: {x}"
        assert x["cols"] == x["firstCols"], x
        assert x["maxDrift"] <= 1, f"a head cell left its column: {x}"
        assert m["top"] - 1 <= m["headTop"] <= m["top"] + 2, (m, x)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


def test_widen_drops_the_shift_and_the_css_sticky_head_holds(mock_server, pw_browser):
    # Scrolled narrow, then widened past the fit width: the mark flips, the
    # property goes, and the S144-U-890 sticky head pins the head alone.
    ctx, page, errors = _open_arena(pw_browser, mock_server, (923, 700))
    try:
        st = page.evaluate(_TO_ROW, [-1, 60])
        page.evaluate(_AT, st)
        assert page.evaluate(_EXTRA)["shift"] not in ("", "0px")
        page.set_viewport_size({"width": 1920, "height": 920})
        _settle_layout(page)
        m = page.evaluate(_AT, 10**6)
        x = page.evaluate(_EXTRA)
        assert x["xscroll"] == "false", x
        assert x["shift"] == "", x
        assert m["top"] - 1 <= m["headTop"] <= m["top"] + 2, (m, x)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
