"""S144-U-868: a wrapped ARAM balance row puts its chips one chip-line gap
(--space-1, 4px) under the champion's name, not 8px.

tests/snapshot_panels/test_aram_balance_row_line_gap_s144u868.py

The ARAM balance grid (#aram-balance-panel, web/js/panels/aram_balance.js)
renders on the dashboard Active Match view and as the in-game overlay widget
w-arambalance. A row (.ab-row) is a wrapping flex row: the kind tag, the
champion name, then .ab-deltas (the modifier chips). When the chip run does
not fit beside the name it drops whole to a second flex line (S144-U-823
ruled that the compact layout). The row's `gap: var(--space-2)` set BOTH
axes, so that drop cost 8px between the name line and the chip line, while
the chips' own line-to-line gap inside .ab-deltas is --space-1 (4px):
the name sat farther from its own chips than the chips sit from each other,
and every wrapped row paid 4px it did not need (S144-U-823 alternative (b);
measured headless at lane/uiux 5b12935832, the S144-U-746 roster with real
16.23.1 modifiers: the overlay's Lee Sin, Nunu & Willump and Kha'Zix rows
and the dashboard's Nunu & Willump row each 8px name-to-chips).

The fix: web/css/panels/aram_balance.css .ab-row `gap: var(--space-1)
var(--space-2)` - the row gap is the .ab-deltas line gap, the column gap
(kind to name to chips on one line) stays --space-2. Both surfaces, one rule.

Contract, headless Chromium, the real page, the grid populated with the
S144-U-746 roster on both surfaces:
  1. .ab-row computes row-gap 4px (= the .ab-deltas row-gap) and column-gap
     8px;
  2. every row whose chips drop to their own line has them exactly 4px under
     the name line (red at HEAD: 8px), and at least one such row exists on
     each surface (an empty set would pass vacuously);
  3. every one-line row keeps its height (40px) and its 8px name-to-chips
     column gap: the change only touches wrapped rows.
S144-U-1025: the overlay case gives the grid room for its full rows
(FULL_ROWS); short of room it paints compact ones.
"""
from __future__ import annotations

import pytest

from tests.snapshot_panels.test_aram_balance_display_names_s144u746 import (
    _ROSTER,
    FULL_ROWS,
    _open,
)

ROW_GAP = 4.0  # --space-1, web/css/tokens.css
COL_GAP = 8.0  # --space-2
ONE_LINE_H = 40.0  # 4px row pad x 2 + one 32px chip line (S144-U-823)

_ROWS = """
() => Array.from(document.querySelectorAll('#aram-balance-panel .ab-row'))
  .map((r) => {
    const box = (el) => {
      if (!el) return null;
      const b = el.getBoundingClientRect();
      return {top: b.top, bottom: b.bottom, left: b.left, right: b.right};
    };
    const d = r.querySelector('.ab-deltas');
    const cs = getComputedStyle(r);
    return {
      name: (r.querySelector('.ab-name') || {}).textContent || null,
      rowGap: cs.rowGap, colGap: cs.columnGap,
      deltasRowGap: d ? getComputedStyle(d).rowGap : null,
      chips: r.querySelectorAll('.ab-chip').length,
      row: box(r), kind: box(r.querySelector('.ab-kind')),
      nm: box(r.querySelector('.ab-name')), deltas: box(d),
    };
  })
"""


def _rows(pw_browser, mock_server, overlay):
    ctx, page, errors, _ = _open(pw_browser, mock_server, overlay=overlay,
                                 layout=FULL_ROWS if overlay else None)
    try:
        page.wait_for_function(
            "document.querySelectorAll('#aram-balance-panel .ab-row').length"
            f" >= {len(_ROSTER)}"
            " && document.querySelectorAll('#aram-balance-panel .ab-chip')"
            ".length > 0", timeout=10_000)
        page.wait_for_timeout(300)
        rows = page.evaluate(_ROWS)
    finally:
        ctx.close()
    assert not errors, errors
    assert len(rows) == len(_ROSTER), rows
    return rows


def _split(rows):
    """(wrapped, one_line): a row is wrapped when its chips start below the
    bottom of its first flex line (the kind tag and the name)."""
    wrapped, one_line = [], []
    for r in rows:
        if r["deltas"] is None or r["chips"] == 0:
            continue
        line1 = max(r["kind"]["bottom"], r["nm"]["bottom"])
        if r["deltas"]["top"] >= line1 - 0.5:
            wrapped.append(r)
        else:
            one_line.append(r)
    return wrapped, one_line


SURFACES = [False, True]
IDS = ["dashboard", "overlay"]


@pytest.mark.parametrize("overlay", SURFACES, ids=IDS)
def test_the_row_gap_is_the_chip_line_gap_and_the_column_gap_stays(
        mock_server, pw_browser, overlay):
    rows = _rows(pw_browser, mock_server, overlay)
    for r in rows:
        assert r["rowGap"] == "4px", (r["name"], r["rowGap"])
        assert r["colGap"] == "8px", (r["name"], r["colGap"])
        if r["deltasRowGap"] is not None:
            assert r["rowGap"] == r["deltasRowGap"], r


@pytest.mark.parametrize("overlay", SURFACES, ids=IDS)
def test_a_wrapped_row_puts_its_chips_one_chip_line_gap_under_the_name(
        mock_server, pw_browser, overlay):
    rows = _rows(pw_browser, mock_server, overlay)
    wrapped, _ = _split(rows)
    assert wrapped, (
        "no row wrapped its chips under the name - the roster no longer "
        "exercises this contract: "
        + repr([(r["name"], r["chips"]) for r in rows]))
    for r in wrapped:
        line1 = max(r["kind"]["bottom"], r["nm"]["bottom"])
        gap = r["deltas"]["top"] - line1
        assert gap == pytest.approx(ROW_GAP, abs=0.5), (
            f"{r['name']}: chips sit {gap:.1f}px under the name line, "
            f"want {ROW_GAP}px (the .ab-deltas line gap)")


@pytest.mark.parametrize("overlay", SURFACES, ids=IDS)
def test_a_one_line_row_is_unchanged(mock_server, pw_browser, overlay):
    rows = _rows(pw_browser, mock_server, overlay)
    _, one_line = _split(rows)
    assert one_line, [(r["name"], r["chips"]) for r in rows]
    for r in one_line:
        h = r["row"]["bottom"] - r["row"]["top"]
        assert h == pytest.approx(ONE_LINE_H, abs=0.5), (r["name"], h)
        gap = r["deltas"]["left"] - r["nm"]["right"]
        assert gap == pytest.approx(COL_GAP, abs=0.5), (r["name"], gap)
