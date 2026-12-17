"""S144-U-699: the overlay DS controls pane's two coexistence buttons stand
as one even pair.

The pane (w-ovds, #am-pane-ovds, web/js/panels/overlay_ds_controls.js) sets
"Re-arrange" and "Show dashboard" side by side in one .ovset-actpair row.
At the pane's 260 px width (S144-U-697) each button has about 86 px of
content box, so the bold 16 px "Show dashboard" breaks onto two lines and
"Re-arrange" does not. The row inherited `.ovset-row { align-items:
center }`, so each button kept its own height. Measured headless under
?ui_mock=1&mode=<m>&overlay=1 before this slice, at 1920x1080 (sr, aram,
arena_live):

- Re-arrange 42 px tall (the --hit-min floor), top y 689.38;
- Show dashboard 48.38 px tall (two 19.2 px lines plus padding and
  border), top y 686.19;

and at 2560x1440 with ovscale 1.333: 55.98 against 63.84 px, tops 918.08
against 914.16. The pair read as two unrelated buttons a few pixels out
of line with each other, beside the segmented Coach / Build / Threat row
whose three buttons share one height and one top.

The scans in S144-U-696 / S144-U-697 read element boxes and scrollWidth;
a label that WRAPS inside its button passes both, so these pins read the
pair's own geometry: equal heights, equal tops, each at least the hit
floor, and each label's text inside its own button.

The fix gives .ovset-actpair `align-items: stretch`, so the shorter button
takes the row's height. No label, font, width or padding changes; the
pane's height is unchanged (the row was already as tall as its taller
button).
"""
from __future__ import annotations

import pytest

from tests.snapshot_panels.test_overlay_ds_controls_labels_fit_s144u697 import _open

_READ = r"""
() => {
  const w = document.querySelector('.ovx-widget[data-ovx-id="w-ovds"]');
  const z = (() => { const r = w.getBoundingClientRect();
                     return r.width / (w.offsetWidth || r.width); })();
  const pair = w.querySelector('.ovset-actpair');
  const seg = w.querySelector('#ovset-panelset');
  const box = (el) => { const r = el.getBoundingClientRect();
                        return {top: r.top / z, bottom: r.bottom / z,
                                left: r.left / z, right: r.right / z,
                                h: r.height / z}; };
  const text = (el) => { const rg = document.createRange();
                         rg.selectNodeContents(el);
                         return [...rg.getClientRects()].map((q) => ({
                           top: q.top / z, bottom: q.bottom / z,
                           left: q.left / z, right: q.right / z})); };
  const btns = (row) => [...row.querySelectorAll(':scope > button')].map(
    (b) => ({id: b.id, label: b.textContent.trim(), box: box(b),
             lines: text(b)}));
  return {pair: btns(pair), seg: btns(seg),
          rowAlign: getComputedStyle(pair).alignItems};
}
"""

_CASES = [
    ("sr", 1920, 1080, None),
    ("aram", 1920, 1080, None),
    ("arena_live", 1920, 1080, None),
    ("sr", 2560, 1440, "1.333"),
]


def _read(pw_browser, mock_server, mode, vw, vh, scale):
    ctx, page, errors = _open(pw_browser, mock_server, mode, vw, vh, scale)
    try:
        page.evaluate("() => document.fonts.ready.then(() => true)")
        got = page.evaluate(_READ)
    finally:
        ctx.close()
    assert not errors, errors[:3]
    return got


@pytest.mark.parametrize(("mode", "vw", "vh", "scale"), _CASES)
def test_the_coexistence_pair_is_one_height_and_one_top(
        mock_server, pw_browser, mode, vw, vh, scale):
    got = _read(pw_browser, mock_server, mode, vw, vh, scale)
    pair = got["pair"]
    # Premise: the two named buttons are the pair, in order, so a scan
    # that found an empty row cannot pass.
    assert [(b["id"], b["label"]) for b in pair] == [
        ("ovset-rearrange", "Re-arrange"),
        ("ovset-raise", "Show dashboard"),
    ], pair
    a, b = (x["box"] for x in pair)
    assert abs(a["h"] - b["h"]) < 0.5, (
        f"pair heights differ ({mode} {vw}): Re-arrange {a['h']:.2f} px, "
        f"Show dashboard {b['h']:.2f} px")
    assert abs(a["top"] - b["top"]) < 0.5, (
        f"pair tops differ ({mode} {vw}): {a['top']:.2f} vs {b['top']:.2f}")
    assert abs(a["bottom"] - b["bottom"]) < 0.5, (a, b)
    # Both keep the game-distance hit floor (design px; the body zoom is
    # divided out above).
    assert min(a["h"], b["h"]) >= 42 - 0.5, (a, b)


@pytest.mark.parametrize(("mode", "vw", "vh", "scale"), _CASES)
def test_each_pair_label_sits_inside_its_own_button(
        mock_server, pw_browser, mode, vw, vh, scale):
    got = _read(pw_browser, mock_server, mode, vw, vh, scale)
    for btn in got["pair"]:
        bx = btn["box"]
        assert btn["lines"], btn
        for ln in btn["lines"]:
            assert ln["left"] >= bx["left"] - 0.5 and ln["right"] <= bx["right"] + 0.5, (
                f"{btn['label']!r} text runs past its button ({mode} {vw}): "
                f"{ln} in {bx}")
            assert ln["top"] >= bx["top"] - 0.5 and ln["bottom"] <= bx["bottom"] + 0.5, (
                f"{btn['label']!r} text runs past its button ({mode} {vw}): "
                f"{ln} in {bx}")


def test_the_pair_matches_the_segmented_row_rule(mock_server, pw_browser):
    """The Coach / Build / Threat row above already shares one height and
    one top; the coexistence pair follows the same rule, by stretching."""
    got = _read(pw_browser, mock_server, "sr", 1920, 1080, None)
    seg = [b["box"] for b in got["seg"]]
    assert [b["label"] for b in got["seg"]] == ["Coach", "Build", "Threat"]
    assert max(s["h"] for s in seg) - min(s["h"] for s in seg) < 0.5, seg
    assert max(s["top"] for s in seg) - min(s["top"] for s in seg) < 0.5, seg
    assert got["rowAlign"] in ("stretch", "normal"), got["rowAlign"]
