"""
tests/snapshot_panels/test_player_snapshot_bar_tracks_s144u731.py
S144-U-731 (s144 uiux) - every player-snapshot composite bar (INCOME /
COMBAT / OBJECTIVES / VISION) keeps a visible bar, its whole label and its
whole value inside the card at every window width, on the Post Game Review
and on Home, graded or empty.

THE DEFECT. MEASURED in headless Chromium under /?ui_mock=1&mode=sr
#last-match before the fix. Each .ps-bar is a grid of "6.5em 1fr 2.5em",
and .ps-bar sets no font-size of its own, so the two fixed tracks resolved
against the 27 px body font, not the 16 px (--fs-xs) label and value they
hold: 175.5 px for a label whose longest word is about 100 px, 67.5 px for
a two-digit score. 243 px of fixed track plus two gaps left the bar track
itself:
  - 23 px at 400 px of window, 0 px at 360 (the bar is not drawn at all,
    graded or empty);
  - at 320 the card's content box is 202 px, so the value column ran to
    x 319 and #view-last-match scrolled sideways (300 > 282). The empty
    card's invisible reserve (S144-U-689) has the same bars, so this is
    what test_last_match_hero_narrow.py::test_view_does_not_scroll_sideways
    [*-320-*] caught on the lane branch.

THE FIX (web/css/panels/player_snapshot.css). .ps-bar takes font-size
var(--fs-xs), the size its label and value already render at, so the em
tracks are sized in the label's own em: 104 px for the label (OBJECTIVES
is drawn whole at 700 weight with its letter-spacing) and 40 px for the
value, which leaves a 42 px bar at 320.

Contract, PGR graded and empty plus Home graded, at 320 to 1920 px:
  - every bar track is at least 32 px wide;
  - every label is drawn whole (no ellipsis: scrollWidth <= clientWidth);
  - every value lies inside the card's content box;
  - #view-last-match does not scroll sideways (PGR).
"""
import pytest

from tests.snapshot_panels.test_home_snapshot_wide_layout_s144u690 import (
    _graded as _home_graded,
)
from tests.snapshot_panels.test_pgr_snapshot_wide_layout_s144u691 import (
    _open_pgr,
)

_WIDTHS = (320, 360, 400, 480, 923, 1920)
_MIN_TRACK = 32

_READ = """(id) => {
  const card = document.getElementById(id);
  const cs = getComputedStyle(card), cb = card.getBoundingClientRect();
  const left = cb.left + parseFloat(cs.borderLeftWidth)
    + parseFloat(cs.paddingLeft);
  const right = cb.right - parseFloat(cs.borderRightWidth)
    - parseFloat(cs.paddingRight);
  const bars = [...card.querySelectorAll(".ps-bar")].map((b) => {
    const lab = b.querySelector(".ps-bar-label");
    const tr = b.querySelector(".ps-bar-track").getBoundingClientRect();
    const val = b.querySelector(".ps-bar-value").getBoundingClientRect();
    return {k: lab.textContent, labScroll: lab.scrollWidth,
            labClient: lab.clientWidth, track: tr.width,
            valL: val.left, valR: val.right};
  });
  const v = document.getElementById("view-last-match");
  return {left, right, bars,
          view: v && v.getClientRects().length
            ? [v.scrollWidth, v.clientWidth] : null};
}"""


def _check(tag, d):
    assert len(d["bars"]) == 4, f"{tag}: {len(d['bars'])} bars"
    bad = []
    for b in d["bars"]:
        if b["track"] < _MIN_TRACK:
            bad.append(f"{b['k']} track {b['track']:.1f}px")
        if b["labScroll"] > b["labClient"]:
            bad.append(f"{b['k']} label cut {b['labScroll']}>{b['labClient']}")
        if b["valL"] < d["left"] - 0.5 or b["valR"] > d["right"] + 0.5:
            bad.append(f"{b['k']} value {b['valL']:.0f}-{b['valR']:.0f} outside"
                       f" {d['left']:.0f}-{d['right']:.0f}")
    assert not bad, f"{tag}: {bad}"


@pytest.mark.parametrize("graded", [True, False], ids=["graded", "empty"])
@pytest.mark.parametrize("w", _WIDTHS)
def test_pgr_bars_keep_bar_label_and_value(mock_server, pw_browser, w, graded):
    ctx, page, errors = _open_pgr(mock_server, pw_browser, w, 800,
                                  graded=graded)
    try:
        d = page.evaluate(_READ, "pgr-snapshot-card")
    finally:
        page.close()
        ctx.close()
    tag = f"pgr {w} {'graded' if graded else 'empty'}"
    assert not errors, f"{tag}: {errors[:3]}"
    _check(tag, d)
    sw, cw = d["view"]
    assert sw <= cw + 1, f"{tag}: view scrolls sideways {sw} > {cw}"


@pytest.mark.parametrize("w", _WIDTHS)
def test_home_bars_keep_bar_label_and_value(mock_server, pw_browser, w):
    ctx, page, errors = _home_graded(pw_browser, mock_server, w, 900)
    try:
        d = page.evaluate(_READ, "home-snapshot-card")
    finally:
        page.close()
        ctx.close()
    assert not errors, f"home {w}: {errors[:3]}"
    _check(f"home {w}", d)
