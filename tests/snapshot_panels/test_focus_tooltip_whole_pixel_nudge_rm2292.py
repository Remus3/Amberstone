"""
tests/snapshot_panels/test_focus_tooltip_whole_pixel_nudge_rm2292.py
A keyboard focus tip is shown wherever its control and the tip fit in the
window together (RM-2292).

RM-2279 scrolls the page the least that gives one side room, once per focus.
The room missing is a fraction of a pixel wide of a whole one (36.39 px at
Settings 320x256) and Chromium scrolls whole pixels, so it moved 36, the tip
was 0.39 px short, and it stayed hidden: `#set-lobby-party-default` on the
hosted Linux face, and other Settings tips on Windows. How a page falls on the
pixel grid depends on the face, so each case is read at several widths of it;
0.8 px a letter puts the party default in the same place here as there.
"""
import pytest

from tests.snapshot_panels.test_focus_tooltip_clear_of_its_control_s144u1046 import (
    _READ,
    _open,
)

_FACE = ("body, .app-tooltip, .app-tooltip.compact, select, button, input"
         " { letter-spacing: %spx !important; }")
# The heights place() works with: the node that holds the tip words (the
# control, or the label around it) with its label's words, and the tip, plus the 6 px kept at each window edge and between the two.
_NEED = """() => {
  const e = document.activeElement.closest('[title], [data-tt], [data-tt-html]');
  const label = e.closest('label');
  const all = [e, ...(label && label !== e ? label.children : [])]
    .map((n) => n.getBoundingClientRect()).filter((r) => r.height);
  return Math.max(...all.map((r) => r.bottom)) - Math.min(...all.map((r) => r.top))
    + document.querySelector('.app-tooltip').getBoundingClientRect().height + 18;
}"""


@pytest.mark.parametrize("wider", [0, 0.4, 0.8, 1.2])
def test_a_tip_that_fits_beside_its_control_is_on_screen(wider, mock_server, pw_browser):
    ctx, page = _open(pw_browser, mock_server, "settings", 320, 256)
    left_out, bad, shown = [], [], []
    try:
        page.add_style_tag(content=_FACE % wider)
        for _ in range(90):
            page.keyboard.press("Tab")
            r = page.evaluate(_READ)
            if r is None or not r.get("open", True):
                continue
            if r.get("again"):
                break
            if not r["seen"]:
                need = page.evaluate(_NEED)
                if need <= 256:
                    left_out.append((r["id"], round(need, 2)))
                continue
            shown.append(r["id"])
            if r["covers"] or not r["inside"] or not r["whole"]:
                bad.append(r)
    finally:
        ctx.close()
    assert left_out == [] and bad == []
    assert "set-lobby-party-default" in shown and len(shown) >= 4, shown
