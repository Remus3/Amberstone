"""S144-U-706: the overlay DS knob inputs in one row share one top line.

The fight-model knob strip in w-ovds (`.ovds-strip`, web/css/panels/
overlay_ds_controls.css) is a two-column grid of `.ovds-knob` columns, each
an uppercase 16 px caption over a 42 px number input. Each column stacked
from its top, so a caption that wraps pushed ONLY its own input down.
Measured headless before this slice (?ui_mock=1&mode=sr&overlay=1,
1920x1080, the snapshot harness's Lato stand-in): "FIGHT LEN (S)" wraps to
two lines (38.4 px) in its 103 px column while "GOLD CAP" holds one line,
so the Fight len input top was 903.1 against the Gold cap input's 883.9 -
19.2 px out of line, one line height (2560x1440 ovscale 1.333: 25.6 px).
That is the S144-U-697 FUTURE (c) row, filed as a stub-font measure.

The fix is font-independent: each knob column packs to its END, so both
inputs of a row sit on the row's bottom line and each caption stays 2 px
above its own input, however many lines any caption takes. The pins read
the rendered geometry: one case on the shipped captions (the second row
wraps on its own under the harness font), and one case that lengthens a
first-row caption in the page so it wraps there too, which keeps the pin
honest under a real Lato whose advances differ from the stand-in.
"""
from __future__ import annotations

import pytest

from tests.snapshot_panels.test_overlay_ds_controls_labels_fit_s144u697 import (
    _open,
)

_READ = r"""
() => {
  const out = [];
  for (const k of document.querySelectorAll('#ovds-knobwrap .ovds-knob')) {
    const s = k.querySelector(':scope > span');
    const i = k.querySelector(':scope > input');
    const kr = k.getBoundingClientRect();
    const sr = s.getBoundingClientRect();
    const ir = i.getBoundingClientRect();
    out.push({id: i.id, cap: s.textContent, kTop: kr.top,
              kBottom: kr.bottom, capH: sr.height, capBottom: sr.bottom,
              lh: parseFloat(getComputedStyle(s).lineHeight),
              inTop: ir.top, inBottom: ir.bottom});
  }
  // The ovscale zoom, read off a rendered box against its layout size
  // (rects are zoomed px; computed line-height is not).
  const i0 = document.querySelector('#ovds-armor');
  const z = i0.getBoundingClientRect().height / i0.offsetHeight;
  return {knobs: out, zoom: z};
}
"""

_CASES = [
    ("sr", 1920, 1080, None),
    ("aram", 1920, 1080, None),
    ("arena_live", 1920, 1080, None),
    ("sr", 2560, 1440, "1.333"),
]


def _rows(knobs):
    """Group the knob columns into grid rows by their shared top."""
    rows: dict[float, list] = {}
    for k in knobs:
        rows.setdefault(round(k["kTop"], 1), []).append(k)
    return [rows[t] for t in sorted(rows)]


def _check(got, label):
    knobs = got["knobs"]
    ids = [k["id"] for k in knobs]
    # Premise: the four knobs render as two rows of two, so a scan that
    # found nothing (or one column) cannot pass.
    assert ids == ["ovds-armor", "ovds-mr", "ovds-budget", "ovds-flen"], ids
    rows = _rows(knobs)
    assert [len(r) for r in rows] == [2, 2], [[k["id"] for k in r]
                                              for r in rows]
    bad = []
    for r in rows:
        a, b = r
        if abs(a["inTop"] - b["inTop"]) > 0.5:
            bad.append(f"{a['id']} input top {a['inTop']:.1f} vs "
                       f"{b['id']} {b['inTop']:.1f}")
        for k in r:
            # The caption stays on its own input: 2 px flex gap (zoomed
            # under ovscale), never stranded at the row's top.
            gap = k["inTop"] - k["capBottom"]
            if not (0 <= gap <= 2 * got["zoom"] + 0.5):
                bad.append(f"{k['id']} caption {gap:.1f} px above input")
            if k["inBottom"] > k["kBottom"] + 0.5:
                bad.append(f"{k['id']} input past its column")
    assert not bad, f"knob inputs out of line ({label}): {bad}"
    return rows


@pytest.mark.parametrize(("mode", "vw", "vh", "scale"), _CASES)
def test_knob_inputs_in_a_row_share_one_top(
        mock_server, pw_browser, mode, vw, vh, scale):
    ctx, page, errors = _open(pw_browser, mock_server, mode, vw, vh, scale)
    try:
        got = page.evaluate(_READ)
    finally:
        ctx.close()
    assert not errors, errors[:3]
    rows = _check(got, f"{mode} {vw}")
    # Premise: under the harness font the second row's captions differ in
    # line count ("Fight len (s)" wraps, "Gold cap" does not), which is the
    # shape that broke the line before the fix.
    second = rows[1]
    lines = sorted(round(k["capH"] / k["lh"] / got["zoom"]) for k in second)
    assert lines == [1, 2], [(k["cap"], k["capH"]) for k in second]


@pytest.mark.parametrize(("mode", "vw", "vh", "scale"), [_CASES[0],
                                                         _CASES[3]])
def test_a_first_row_caption_that_wraps_keeps_the_row_in_line(
        mock_server, pw_browser, mode, vw, vh, scale):
    """Lengthen the "Enemy MR" caption in the page so it wraps whatever
    the font; the pair must still share one input line."""
    ctx, page, errors = _open(pw_browser, mock_server, mode, vw, vh, scale)
    try:
        page.evaluate(
            "() => { document.querySelector('#ovds-mr').parentElement"
            ".querySelector(':scope > span').textContent ="
            " 'Enemy magic resist (flat)'; }")
        got = page.evaluate(_READ)
    finally:
        ctx.close()
    assert not errors, errors[:3]
    rows = _check(got, f"{mode} {vw} forced wrap")
    first = {k["id"]: k for k in rows[0]}
    z = got["zoom"]
    assert round(first["ovds-mr"]["capH"] / first["ovds-mr"]["lh"] / z) >= 2
    assert round(first["ovds-armor"]["capH"]
                 / first["ovds-armor"]["lh"] / z) == 1
