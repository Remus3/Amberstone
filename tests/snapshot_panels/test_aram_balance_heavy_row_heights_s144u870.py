"""S144-U-870: the heavy-roster ARAM balance rows keep their measured heights,
and every row's height is the sum of its parts.

tests/snapshot_panels/test_aram_balance_heavy_row_heights_s144u870.py

The ARAM balance grid (#aram-balance-panel, web/js/panels/aram_balance.js)
renders on the dashboard Active Match view and as the in-game overlay widget
w-arambalance. S144-U-868 set the wrapped row's name-to-chips gap to
--space-1 and recorded the heavy roster's row heights in
docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md (overlay Lee Sin 69 -> 65, Nunu &
Willump 105 -> 101, Kha'Zix 69 -> 65; dashboard Nunu & Willump 69 -> 65;
content 580 -> 568 overlay, 501 -> 497 dashboard), but its pins assert only
the gap and the one-line height, so a change that moved a wrapped row's
height by any other part (the chip line gap, the chip's own height, the
row pad, the name line) went unseen (cycle 813 verifier SHOULD-FIX).

Measured headless at lane/uiux 05611aa853 (1920x1080, ?ui_mock=1&mode=aram,
overlay=1 and #active-match, the S144-U-746 roster with real 16.23.1
modifiers): a one-line row 39.6 px, the chip-less Wukong row ("no ARAM
changes") 29.6 px, a row whose chips drop to one line under the name 65.2 px,
and the overlay's Nunu & Willump row (two chip lines under the name)
100.8 px. Panel content (scrollHeight) 568 px overlay, 497 px dashboard. No
defect: this cycle pins what S144-U-868 recorded. Since S144-U-1025 the
overlay paints these full rows only where they fit, so the overlay case hides
the two cues under the grid (FULL_ROWS); the compact rows are pinned in
tests/snapshot_panels/test_overlay_aram_grid_tight_rows_s144u1025.py.

Contract, headless Chromium, the real page, the heavy roster on both
surfaces:
  1. every row's height is its parts: pad top + pad bottom + the first flex
     line (kind tag and name), plus, when the chips drop under the name, the
     .ab-row row gap and the .ab-deltas box; the .ab-deltas box is its chip
     lines plus its own line gaps between them. Each wrapped row exists on
     each surface, and the overlay has a two-chip-line row (an empty set
     would pass vacuously);
  2. the per-row heights recorded in the QA doc hold, by name, on each
     surface, and the panel content height is 568 px overlay / 497 px
     dashboard.
"""
from __future__ import annotations

import pytest

from tests.snapshot_panels.test_aram_balance_display_names_s144u746 import (
    _ROSTER,
    FULL_ROWS,
    _open,
)

_ROWS = """
() => {
  const p = document.getElementById('aram-balance-panel');
  const px = (v) => parseFloat(v) || 0;
  const rows = Array.from(p.querySelectorAll('.ab-row')).map((r) => {
    const box = (el) => el ? el.getBoundingClientRect() : null;
    const rb = box(r), kb = box(r.querySelector('.ab-kind'));
    const nb = box(r.querySelector('.ab-name'));
    const d = r.querySelector('.ab-deltas');
    const db = box(d);
    const chips = Array.from(r.querySelectorAll('.ab-chip')).map(box);
    const tops = Array.from(new Set(chips.map((c) => Math.round(c.top))));
    const cs = getComputedStyle(r);
    return {
      name: nb ? r.querySelector('.ab-name').textContent : null,
      h: rb.height, top: rb.top,
      padT: px(cs.paddingTop), padB: px(cs.paddingBottom),
      rowGap: px(cs.rowGap),
      line1Top: Math.min(kb.top, nb.top),
      line1Bottom: Math.max(kb.bottom, nb.bottom),
      dTop: db ? db.top : null, dH: db ? db.height : null,
      dRowGap: d ? px(getComputedStyle(d).rowGap) : null,
      chipLines: tops.length,
      chipH: chips.length ? Math.max(...chips.map((c) => c.height)) : null,
    };
  });
  return {rows, sh: p.scrollHeight};
}
"""

# Recorded in the S144-U-868 ruling (QA doc) and re-measured this cycle.
ONE_LINE_H = 40.0  # 4px pad x 2 + one 32px chip line
NO_CHIPS_H = 30.0  # 4px pad x 2 + the name line; "no ARAM changes"
WRAPPED_H = 65.0  # pad + name line + 4px row gap + one chip line
TWO_LINE_H = 101.0  # pad + name line + 4px + two chip lines and their gap
_HEIGHTS = {
    "dashboard": {"Wukong": NO_CHIPS_H, "Nunu & Willump": WRAPPED_H},
    "overlay": {"Wukong": NO_CHIPS_H, "Lee Sin": WRAPPED_H,
                "Nunu & Willump": TWO_LINE_H, "Kha'Zix": WRAPPED_H},
}
_CONTENT_H = {"dashboard": 497, "overlay": 568}

SURFACES = [False, True]
IDS = ["dashboard", "overlay"]


def _measure(pw_browser, mock_server, overlay):
    ctx, page, errors, _ = _open(pw_browser, mock_server, overlay=overlay,
                                 layout=FULL_ROWS if overlay else None)
    try:
        page.wait_for_function(
            "document.querySelectorAll('#aram-balance-panel .ab-row').length"
            f" >= {len(_ROSTER)}"
            " && document.querySelectorAll('#aram-balance-panel .ab-chip')"
            ".length > 0", timeout=10_000)
        page.wait_for_timeout(300)
        res = page.evaluate(_ROWS)
    finally:
        ctx.close()
    assert not errors, errors
    assert [r["name"] for r in res["rows"]] == [n for n, _ in _ROSTER], res
    return res


def _wrapped(r):
    return r["chipLines"] > 0 and r["dTop"] >= r["line1Bottom"] - 0.5


@pytest.mark.parametrize("overlay", SURFACES, ids=IDS)
def test_every_row_height_is_the_sum_of_its_parts(
        mock_server, pw_browser, overlay):
    rows = _measure(pw_browser, mock_server, overlay)["rows"]
    line1s = {round(r["line1Bottom"] - r["line1Top"], 2) for r in rows}
    assert len(line1s) == 1, f"the name line height varies: {line1s}"
    wrapped = [r for r in rows if _wrapped(r)]
    assert wrapped, "no row drops its chips under the name on this surface"
    if overlay:
        assert any(r["chipLines"] >= 2 for r in wrapped), (
            "no overlay row has two chip lines under the name: "
            + repr([(r["name"], r["chipLines"]) for r in rows]))
    for r in rows:
        line1 = r["line1Bottom"] - r["line1Top"]
        if r["chipLines"]:
            n = r["chipLines"]
            want_d = n * r["chipH"] + (n - 1) * r["dRowGap"]
            assert r["dH"] == pytest.approx(want_d, abs=0.5), (
                f"{r['name']}: chips box {r['dH']:.2f}px, want {n} chip "
                f"line(s) + their gaps = {want_d:.2f}px")
        if _wrapped(r):
            want = r["padT"] + r["padB"] + line1 + r["rowGap"] + r["dH"]
        else:
            # One line: the kind, the name and the chips (or the "no ARAM
            # changes" text) side by side; the tallest sets the line.
            want = r["padT"] + r["padB"] + max(line1, r["dH"] or 0)
        assert r["h"] == pytest.approx(want, abs=0.5), (
            f"{r['name']}: row {r['h']:.2f}px, parts sum to {want:.2f}px")


@pytest.mark.parametrize("overlay", SURFACES, ids=IDS)
def test_the_heavy_roster_keeps_its_recorded_row_heights(
        mock_server, pw_browser, overlay):
    surface = IDS[SURFACES.index(overlay)]
    res = _measure(pw_browser, mock_server, overlay)
    want = _HEIGHTS[surface]
    got = {r["name"]: r["h"] for r in res["rows"]}
    for name, h in got.items():
        expect = want.get(name, ONE_LINE_H)
        assert h == pytest.approx(expect, abs=0.5), (
            f"{surface} {name}: row {h:.2f}px, recorded {expect}px "
            "(S144-U-868 ruling)")
    assert res["sh"] == pytest.approx(_CONTENT_H[surface], abs=1), (
        f"{surface}: panel content {res['sh']}px, recorded "
        f"{_CONTENT_H[surface]}px")
