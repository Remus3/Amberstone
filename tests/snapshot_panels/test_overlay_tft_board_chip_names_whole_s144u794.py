"""S144-U-794: the overlay TFT board chip paints every Set 18 unit name whole.

web/js/lib/overlay_tft.js (#ovt-board) paints a unit chip in a fixed 24 px
grid row: the name on one line at the 13 px --fs-ov-chip floor, beside up to
three 5 px star pips. With the pips laid in a row (3 x 5 px + 2 x 2 px gaps,
plus the 4 px chip gap: 23 px) the name box was 98 px, and two real Set 18
names were ellipsised: "Lux (Blackthorn)" by 8 px and "Lux (Elderwood)" by
2 px (measured in S144-U-793, pinned there as _OVERLAY_CUT).

The pips now stack in a column (5 px wide, 19 px tall at three stars, inside
the 22 px between the chip borders), which gives the name 14 px back. The
row height, the widget box and the pip count per star level are unchanged.

Pinned here, at the 1920x1080 design size and at 2560x1440 (ovscale 1.33):
- every Set 18 unit name (data/meta/tft_set18_cdragon.json through the
  producer's clean_unit_name) paints whole: scrollWidth <= clientWidth;
- a chip paints exactly its star level in pips, and every painted pip sits
  inside the chip's border box, right of the name box, in one column;
- the chip keeps its 24 design-px row and the name stays vertically centred.
"""
import copy
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.test_overlay_tft_view import _fixture, _open, _wait_tft
from tft import tft_standalone as ts

_SET18 = (Path(__file__).resolve().parents[2] / "data" / "meta"
          / "tft_set18_cdragon.json")

_VIEWPORTS = [
    pytest.param((1920, 1080), "?overlay=1", 1.0, id="1920x1080"),
    pytest.param((2560, 1440), "?overlay=1&ovscale=1.33", 1.33, id="2560x1440"),
]

_MEASURE = r"""
() => [...document.querySelectorAll('#ovt-board .ovt-unit')].map(u => {
  const n = u.querySelector('.ovt-unit-name');
  const ub = u.getBoundingClientRect();
  const nb = n.getBoundingClientRect();
  const cs = getComputedStyle(u);
  const bl = parseFloat(cs.borderLeftWidth), br = parseFloat(cs.borderRightWidth);
  const bt = parseFloat(cs.borderTopWidth), bb = parseFloat(cs.borderBottomWidth);
  const pips = [...u.querySelectorAll('.ovt-stars > i')]
    .filter(p => p.getClientRects().length > 0)
    .map(p => { const r = p.getBoundingClientRect();
                return [r.left, r.top, r.right, r.bottom]; });
  return {name: n.textContent, star: u.dataset.star || '',
          cut: n.scrollWidth - n.clientWidth,
          chip: [ub.left + bl, ub.top + bt, ub.right - br, ub.bottom - bb],
          chipH: ub.height, nameBox: [nb.left, nb.top, nb.right, nb.bottom],
          pips};
}).filter(r => r.name)
"""


def _names():
    data = json.loads(_SET18.read_text(encoding="utf-8"))
    return sorted({ts.clean_unit_name(u["apiName"]) for u in data["units"]})


def _render_all(pw_browser, mock_server, viewport, query, star_of):
    names = _names()
    assert len(names) >= 70, len(names)
    rows = []
    for i in range(0, len(names), 11):
        batch = names[i:i + 11]
        feed = copy.deepcopy(_fixture("tft_overlay_feed"))
        feed["liveclient"]["board"] = [
            {"name": n, "star": star_of(i + k), "items": []}
            for k, n in enumerate(batch)]
        ctx, page, errors = _open(pw_browser, mock_server, feed,
                                  viewport=viewport, query=query)
        try:
            _wait_tft(page)
            page.wait_for_function(
                "() => document.querySelector('#ovt-board .ovt-unit-name')"
                f".textContent === {json.dumps(batch[0])}", timeout=10_000)
            got = page.evaluate(_MEASURE)
        finally:
            ctx.close()
        assert not errors, errors[:3]
        assert [r["name"] for r in got] == batch, got
        for k, r in enumerate(got):
            r["want_star"] = star_of(i + k)
        rows += got
    return names, rows


@pytest.mark.parametrize(("viewport", "query", "scale"), _VIEWPORTS)
def test_every_set18_unit_name_paints_whole_on_the_overlay_chip(
        mock_server, pw_browser, viewport, query, scale):
    """Every Set 18 name fits its chip's name box, at 3 stars (widest pips)."""
    assert scale > 0
    names, rows = _render_all(pw_browser, mock_server, viewport, query,
                              lambda _i: 3)
    assert len(rows) == len(names)
    cut = sorted((r["name"], r["cut"]) for r in rows if r["cut"] > 0)
    assert not cut, cut


@pytest.mark.parametrize(("viewport", "query", "scale"), _VIEWPORTS)
def test_star_pips_stack_inside_the_chip_beside_the_name(
        mock_server, pw_browser, viewport, query, scale):
    """Pips paint the star level, in one column, inside the chip, past the name."""
    _names, rows = _render_all(pw_browser, mock_server, viewport, query,
                                lambda i: 1 + i % 3)
    bad = []
    for r in rows:
        left, top, right, bottom = r["chip"]
        pips = r["pips"]
        if r["star"] != str(r["want_star"]) or len(pips) != r["want_star"]:
            bad.append((r["name"], "pip count", r["star"], len(pips)))
            continue
        # the row keeps its fixed 24 design-px height
        if abs(r["chipH"] - 24 * scale) > 1.0:
            bad.append((r["name"], "chip height", r["chipH"]))
        for p in pips:
            if (p[0] < left - 0.5 or p[2] > right + 0.5
                    or p[1] < top - 0.5 or p[3] > bottom + 0.5):
                bad.append((r["name"], "pip outside chip", p, r["chip"]))
            if p[0] < r["nameBox"][2] - 0.5:
                bad.append((r["name"], "pip over the name", p, r["nameBox"]))
        # one column: every painted pip shares its left edge
        if max(p[0] for p in pips) - min(p[0] for p in pips) > 0.5:
            bad.append((r["name"], "pips not one column", pips))
        # the name stays vertically centred in the chip
        mid_chip = (top + bottom) / 2
        mid_name = (r["nameBox"][1] + r["nameBox"][3]) / 2
        if abs(mid_chip - mid_name) > 1.0:
            bad.append((r["name"], "name off centre", mid_chip, mid_name))
    assert not bad, bad[:6]
