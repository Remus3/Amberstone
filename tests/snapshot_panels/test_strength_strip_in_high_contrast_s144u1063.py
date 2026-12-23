"""
tests/snapshot_panels/test_strength_strip_in_high_contrast_s144u1063.py
The early / mid / late strength strip keeps its meaning in Windows High
Contrast (s144 lane uiux, S144-U-1063).

The E, M and L cells under the Active Match power curve say strong, even or
weak by a green, yellow or red fill. High Contrast removes the fill, so all six
cells looked the same and the word was in the hover title only.

Contract: with forced colors on, every cell shows its word, whole, on one line
and inside the cell, in a dark and in a light palette, and the strip keeps its
height. With forced colors off nothing changes.

Synthetic values only: no game, match or player id.
"""
import io

import pytest

from tests.snapshot_panels.test_curve_draft_elo_land_s144u610 import _CURVE
from tests.snapshot_panels.test_sparkline_true_at_every_width_s144u1057 import (
    _SETTLE,
    _open,
)

Image = pytest.importorskip("PIL.Image")

# Every strength once per team, in two orders.
_PHASES = {"ally": {"early": "red", "mid": "yellow", "late": "green"},
           "enemy": {"early": "green", "mid": "red", "late": "yellow"}}
_WORDS = ["weak", "even", "strong", "strong", "weak", "even"]
_FILLS = {"strong": "--signal-good", "even": "--signal-warn", "weak": "--signal-bad"}

_READ = r"""(tokens) => {
  const strip = document.querySelector('#am-spike-curve .spk-phases');
  const token = (name) => {
    const p = document.createElement('i');
    p.style.color = `var(${name})`;
    strip.append(p);
    const got = getComputedStyle(p).color;
    p.remove();
    return got;
  };
  const tokenRgb = Object.fromEntries(
    Object.entries(tokens).map(([word, name]) => [word, token(name)]));
  return {
    tokens: tokenRgb,
    strip: strip.getBoundingClientRect().height,
    pane: document.getElementById('am-spike-curve').getBoundingClientRect().height,
    cells: [...strip.querySelectorAll('.spk-phase')].map((e) => {
      const after = getComputedStyle(e, '::after'), c = getComputedStyle(e);
      const b = e.getBoundingClientRect();
      const r = document.createRange();
      r.selectNodeContents(e);
      const letter = r.getBoundingClientRect();
      return {
        letter: e.textContent, title: e.title.split(': ')[1],
        word: after.content === 'none' ? ''
          : after.content.replace(/^"|"$/g, '').replace(/\u00a0/g, ' ').trim(),
        shown: after.display !== 'none' && after.visibility === 'visible',
        wordWidth: after.content === 'none' ? 0 : parseFloat(after.width),
        wordHeight: after.content === 'none' ? 0 : parseFloat(after.height),
        lineHeight: parseFloat(c.lineHeight),
        ink: c.color, fill: c.backgroundColor, width: b.width, height: b.height,
        over: e.scrollWidth - e.clientWidth,
        startGap: letter.left - b.left,
      };
    }),
  };
}"""


def _strip(pw_browser, mock_server, width):
    ctx, page = _open(pw_browser, mock_server, width, {**_CURVE, "phases": _PHASES})
    page.wait_for_selector("#am-spike-curve .spk-phases", state="attached",
                           timeout=10_000)
    return ctx, page


def _force(page, palette):
    page.emulate_media(forced_colors="active", color_scheme=palette)
    page.wait_for_function("matchMedia('(forced-colors: active)').matches")
    page.evaluate(_SETTLE)


@pytest.mark.parametrize("width", [1920, 923, 480, 320])
def test_every_cell_shows_its_word_whole(width, mock_server, pw_browser):
    ctx, page = _strip(pw_browser, mock_server, width)
    try:
        before = page.evaluate(_READ, _FILLS)
        for palette in ("dark", "light"):
            _force(page, palette)
            got = page.evaluate(_READ, _FILLS)
            assert [c["word"] for c in got["cells"]] == _WORDS, got["cells"]
            assert [c["title"] for c in got["cells"]] == _WORDS
            assert [c["letter"] for c in got["cells"]] == list("EMLEML")
            for c in got["cells"]:
                assert c["shown"] and c["wordWidth"] > 12, c
                assert c["wordHeight"] <= c["lineHeight"] + 0.5, ("two lines", c)
                assert c["over"] <= 0 and c["startGap"] >= 0, ("cut", c)
                assert c["height"] == 12, c
            assert (got["strip"], got["pane"]) == (before["strip"], before["pane"])
    finally:
        ctx.close()


@pytest.mark.parametrize("palette", ["dark", "light"])
def test_the_words_are_painted_in_the_page_ink(palette, mock_server, pw_browser):
    """Read from the picture: black on white or white on black, and wider than
    the letter alone. This browser draws every letter as a box, so what the
    word says is read in the test above."""
    ctx, page = _strip(pw_browser, mock_server, 1920)
    try:
        _force(page, palette)
        cells = page.locator("#am-spike-curve .spk-phase")
        ink = []
        for i in range(6):
            im = Image.open(io.BytesIO(cells.nth(i).screenshot(
                animations="disabled"))).convert("L")
            px = list(im.getdata())
            assert max(px) - min(px) > 200, (i, "no contrast")
            paper = 0 if palette == "dark" else 255
            cols = [x for x in range(im.width)
                    if any(abs(im.getpixel((x, y)) - paper) > 100 for y in range(im.height))]
            ink.append(cols[-1] - cols[0])
        by_word = dict(zip(_WORDS, ink, strict=False))
        assert by_word["strong"] > by_word["weak"] > 15, by_word
        assert by_word["strong"] > by_word["even"] > 15, by_word
    finally:
        ctx.close()


def test_nothing_changes_outside_high_contrast(mock_server, pw_browser):
    ctx, page = _strip(pw_browser, mock_server, 1920)
    try:
        got = page.evaluate(_READ, _FILLS)
        for c, word in zip(got["cells"], _WORDS, strict=True):
            assert c["word"] == "" and c["title"] == word, c
            assert c["fill"] == got["tokens"][word], c
            assert c["ink"] == "rgba(0, 0, 0, 0.72)", c
    finally:
        ctx.close()
