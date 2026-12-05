"""S144-U-755: the ARAM balance grid paints buff vs nerf by shape, not by colour alone.

tests/snapshot_panels/test_aram_balance_painted_cue_s144u755.py

The ARAM balance grid (#aram-balance-panel, web/js/panels/aram_balance.js)
renders on the dashboard Active Match view and as the in-game overlay widget
w-arambalance. Each modifier chip ("DMG taken -5%") is a buff or a nerf, and
the sign cannot say which: a lower DMG taken is a buff. S144-U-748 made a
screen reader say it (a visually hidden ", buff" / ", nerf"), but a sighted
reader still had only the value's colour (--good vs --bad on the dashboard,
--ovx-good vs --ovx-warn on the overlay) - WCAG 1.4.1, filed S144-U-749.

The contract pinned here, on the real page (headless Chromium, the ui_mock
ARAM fixture with the S144-U-746 roster and real 16.23.1 modifiers, plus a
junk value), on both surfaces:
- every buff chip (.ab-good) leads with a painted up triangle and every nerf
  chip (.ab-bad) with a painted down triangle: a CSS-border ::before box, one
  border solid and the two sides transparent, so the two cues differ by SHAPE
  and would read apart in greyscale;
- the triangle takes the value's own ink (the colour the chip already paints,
  so it adds no colour outside the overlay palette and keeps the value's
  contrast);
- a chip that is neither (a zero change, or a junk "?") paints no triangle;
- the triangle sits before the label, inside the chip;
- it paints nothing a screen reader reads: its content is the empty string,
  and the row's spoken texts stay the S144-U-748 sequence (label, value,
  ", buff" / ", nerf"), read here from Chromium's own accessibility tree;
- on the overlay every chip stays inside the widget frame's width.
"""
from __future__ import annotations

import pytest

from tests.snapshot_panels.test_aram_balance_display_names_s144u746 import (
    _BALANCE_MAP,
    _ROSTER,
)
from tests.snapshot_panels.test_aram_balance_spoken_s144u748 import (
    _junk_map,
    _open,
    _spoken,
)
from tests.snapshot_panels.test_overlay_launcher_menu_names_s144u738 import _ax

_PANEL = "#aram-balance-panel"
_WID = "w-arambalance"

# Per chip: its class, the ::before box, the value's ink, and the label's
# offset from the chip's left edge (the triangle sits before the label).
_CHIPS = """
(wid) => {
  const frame = document.querySelector('.ovx-widget[data-ovx-id="' + wid + '"]');
  const fb = frame ? frame.getBoundingClientRect() : null;
  return Array.from(document.querySelectorAll('#aram-balance-panel .ab-chip'))
    .map((c) => {
      const b = getComputedStyle(c, '::before');
      const cb = c.getBoundingClientRect();
      const lbl = c.querySelector('.ab-chip-label').getBoundingClientRect();
      const val = c.querySelector('.ab-chip-val');
      return {
        cls: c.className,
        text: c.querySelector('.ab-chip-label').textContent + ' '
          + val.textContent,
        content: b.content,
        display: b.display,
        top: [parseFloat(b.borderTopWidth), b.borderTopStyle,
              b.borderTopColor],
        bottom: [parseFloat(b.borderBottomWidth), b.borderBottomStyle,
                 b.borderBottomColor],
        left: [parseFloat(b.borderLeftWidth), b.borderLeftColor],
        right: [parseFloat(b.borderRightWidth), b.borderRightColor],
        ink: getComputedStyle(val).color,
        labelOffset: lbl.left - cb.left,
        bareOffset: parseFloat(getComputedStyle(c).borderLeftWidth)
          + parseFloat(getComputedStyle(c).paddingLeft),
        inFrame: fb ? (cb.left >= fb.left - 0.5 && cb.right <= fb.right + 0.5)
          : true,
      };
    });
}
"""

_TRANSPARENT = "rgba(0, 0, 0, 0)"


def _is_up(c):
    """An up triangle: a solid bottom border, no top, clear sides."""
    return (c["bottom"][0] >= 6 and c["bottom"][1] == "solid"
            and c["top"][0] == 0)


def _is_down(c):
    """A down triangle: a solid top border, no bottom, clear sides."""
    return (c["top"][0] >= 6 and c["top"][1] == "solid"
            and c["bottom"][0] == 0)


_CASES = {"real": _BALANCE_MAP, "junk": _junk_map()}


@pytest.mark.parametrize("case", list(_CASES))
@pytest.mark.parametrize("overlay", [False, True], ids=["dashboard", "overlay"])
def test_each_buff_and_nerf_chip_paints_its_own_shape(
        mock_server, pw_browser, overlay, case):
    balance = _CASES[case]
    ctx, page, errors = _open(pw_browser, mock_server, overlay=overlay,
                              balance=balance)
    try:
        page.wait_for_function(
            "document.querySelectorAll('#aram-balance-panel .ab-row').length"
            f" >= {len(_ROSTER)}", timeout=10_000)
        page.wait_for_timeout(300)
        chips = page.evaluate(_CHIPS, _WID if overlay else "")
        cdp = ctx.new_cdp_session(page)
        rows = []
        for i in range(len(_ROSTER)):
            sel = f"{_PANEL} .ab-grid > .ab-row:nth-child({i + 1})"
            rows.append([t["name"] for t in
                         _ax(page, cdp, sel, role="StaticText")])
    finally:
        ctx.close()

    assert not errors, errors[:3]
    good = [c for c in chips if "ab-good" in c["cls"].split()]
    bad = [c for c in chips if "ab-bad" in c["cls"].split()]
    plain = [c for c in chips if c not in good and c not in bad]
    assert good and bad, "the fixture must carry a buff and a nerf chip"
    if case == "junk":
        assert any(c["text"].endswith(" ?") for c in plain), plain

    for c in good + bad:
        assert c["content"] == '""', (
            f"{c['text']}: a buff / nerf chip paints a triangle with no text"
            f" a screen reader could read; got content {c['content']!r}")
        assert c["left"][1] == _TRANSPARENT == c["right"][1], c
        assert c["left"][0] >= 3 and c["left"][0] == c["right"][0], c
        assert c["labelOffset"] >= c["bareOffset"] + c["left"][0] * 2, (
            f"{c['text']}: the triangle sits before the label inside the"
            f" chip; label at {c['labelOffset']}px, chip edge + padding"
            f" {c['bareOffset']}px")
    for c in good:
        assert _is_up(c), f"{c['text']}: a buff chip paints an up triangle: {c}"
        assert c["bottom"][2] == c["ink"], (
            f"{c['text']}: the triangle takes the value's ink {c['ink']},"
            f" got {c['bottom'][2]}")
    for c in bad:
        assert _is_down(c), (
            f"{c['text']}: a nerf chip paints a down triangle: {c}")
        assert c["top"][2] == c["ink"], (
            f"{c['text']}: the triangle takes the value's ink {c['ink']},"
            f" got {c['top'][2]}")
    for c in plain:
        assert c["content"] == "none", (
            f"{c['text']}: a chip that is neither buff nor nerf paints no"
            f" triangle; got content {c['content']!r}")

    # The cue is painted only: the spoken rows are the S144-U-748 sequence.
    assert rows == _spoken(balance), rows
    assert all(c["inFrame"] for c in chips), [
        c["text"] for c in chips if not c["inFrame"]]
