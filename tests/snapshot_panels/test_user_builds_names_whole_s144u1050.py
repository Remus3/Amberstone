"""
tests/snapshot_panels/test_user_builds_names_whole_s144u1050.py
The User Builds rune and spell choosers show every name whole (s144 lane uiux,
S144-U-1050).

The spell grid kept eleven columns down to a 1101 px window, so at 1366 a cell
was 56 px wide and "Teleport" ended in an ellipsis. In a narrow window the rune
names did the same.

Contract: at every width, and with the reader's own wider text spacing (WCAG
1.4.12), no rune or spell name is cut, no word is split over two lines, and no
name touches the name next to it.
"""
import pytest

from tests.snapshot_panels.test_bars_and_marks_in_high_contrast_s144u1048 import _case
from tests.snapshot_panels.test_focus_ring_in_high_contrast_s144u1045 import _SETTLED

_WIDTHS = (1920, 1366, 1101, 923, 721, 480, 320)
_TREES = ("Precision", "Domination", "Sorcery", "Resolve", "Inspiration")

# The values WCAG 1.4.12 names.
_SPACING = """*, ::before, ::after { line-height: 1.5 !important;
  letter-spacing: 0.12em !important; word-spacing: 0.16em !important; }
p { margin-bottom: 2em !important; }"""

_NAMES = """() => {
  const bad = [], seen = [];
  const spans = [...document.querySelectorAll('.ub-sp-cell > span, .ub-rp-rune > span')]
    .filter((e) => e.checkVisibility());
  for (const e of spans) {
    const name = e.textContent, node = e.firstChild, c = getComputedStyle(e);
    const trail = parseFloat(c.letterSpacing) || 0;
    const cell = e.parentElement.getBoundingClientRect(), box = e.getBoundingClientRect();
    const clips = c.overflowX !== 'visible' || c.overflowY !== 'visible';
    const ink = {l: Infinity, r: -Infinity, t: Infinity, b: -Infinity};
    for (const m of name.matchAll(/\\S+/g)) {
      const r = document.createRange();
      r.setStart(node, m.index);
      r.setEnd(node, m.index + m[0].length);
      const rects = [...r.getClientRects()];
      if (rects.length !== 1) bad.push(name + ': a word is split');
      for (const q of rects) {
        ink.l = Math.min(ink.l, q.left); ink.r = Math.max(ink.r, q.right - trail);
        ink.t = Math.min(ink.t, q.top); ink.b = Math.max(ink.b, q.bottom);
      }
    }
    if (clips && (ink.l < box.left - 0.5 || ink.r > box.right + 0.5
                  || ink.t < box.top - 0.5 || ink.b > box.bottom + 0.5)) {
      bad.push(name + ': cut');
    }
    if (ink.t < cell.top || ink.b > cell.bottom) bad.push(name + ': leaves its cell');
    if (ink.l < 0 || ink.r > document.documentElement.clientWidth) bad.push(name + ': off the page');
    for (const o of seen) {
      if (ink.l < o.r + 2 && o.l < ink.r + 2 && ink.t < o.b && o.t < ink.b) {
        bad.push(name + ': touches ' + o.name);
      }
    }
    seen.push({...ink, name});
  }
  return {bad, names: spans.map((e) => e.textContent)};
}"""


@pytest.mark.parametrize("spacing", ["normal", "wide"])
@pytest.mark.parametrize("width", _WIDTHS)
def test_every_rune_and_spell_name_is_whole(width, spacing, mock_server, pw_browser):
    ctx, page = _case(pw_browser, mock_server, "user-builds", "none")
    try:
        page.set_viewport_size({"width": width, "height": 920})
        page.add_style_tag(content="* { transition: none !important; }")
        if spacing == "wide":
            page.add_style_tag(content=_SPACING)
        assert page.evaluate(_SETTLED)
        bad, names = set(), set()
        for tree in _TREES:
            page.click(f"#ub-rp-tabs > button[data-tree='{tree}']")
            got = page.evaluate(_NAMES)
            bad |= set(got["bad"])
            names |= set(got["names"])
        assert {"Teleport", "Press the Attack", "Transcendence"} <= names
        assert len(names) >= 60, len(names)
        assert not bad, sorted(bad)
    finally:
        ctx.close()
