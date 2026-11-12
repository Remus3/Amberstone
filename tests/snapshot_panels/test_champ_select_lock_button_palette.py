"""
tests/snapshot_panels/test_champ_select_lock_button_palette.py
The Champ Select LOCK IN button (#csv-lock-btn, web/css/panels/
champ_select_view.css .csv-lock-btn) paints in each theme's own --good hue
and its edge reads as a control boundary on its card (s144 lane uiux,
S144-U-338).

MEASURED headless before the fix (/?ui_mock=1&mode=sr#champ-select,
1920x1080, the champ_select_sr fixture): the button painted one raw palette
on all six themes - text #d4f8de, fill #0a2014, a 2 px border #2c6a3c, and
on hover #44ff88 text and border over a #0d2c1a fill. The rest fill sat at
1.03 (arcane) - 1.13 (terminal) : 1 on the card's var(--surface), so the
border was the button's only visible edge, and that border read 2.71
(arcane) - 2.98 (terminal) : 1 on the card, under the WCAG 1.4.11 3:1
floor for a control boundary - on the page's primary action. The raw greens
ignored each theme's --good (ember / bloodmoon rgb(89, 190, 108), the rest
rgb(55, 208, 138) / rgb(70, 185, 137)).

Fix (.csv-lock-btn and its :hover): text var(--text); rest fill
color-mix(in oklab, var(--good) 16%, var(--surface-2)) (the selected-fill
tint of S144-U-329), border color-mix(in oklab, var(--good) 60%,
var(--surface)) - 3.21 (terminal) - 3.73 (hextech / arcane) : 1 on the
card, 60% the lowest 5-point step clearing 3:1 on every theme; the hover
lifts the fill to color-mix(in oklab, var(--good) 24%, var(--surface-3))
and the border to the full var(--good).

Contract pinned here, on all six themes (SR) and on ARAM's button:
  - rest text, fill and border are the resolved tokens above, never the old
    raw colours;
  - the rest border reaches 3:1 on the card's surface, the fill sits above
    the card, and the label reads AA (4.5:1) on the fill;
  - the hover border is the resolved var(--good), the hover fill the
    resolved var(--surface-3) tint, both brighter than at rest, and the
    label still reads AA on the hover fill.
The [disabled] / aria-disabled 0.5 opacity hold stays pinned by
test_champ_select_lock_button_focus.py.
"""

import pytest

from tests.snapshot_panels.test_champ_select_lock_button_focus import (
    _BTN,
    _THEMES,
    _open,
)
from tests.snapshot_panels.test_ds_cards_muted_text_contrast import _HELPERS
from tests.snapshot_panels.test_ds_matchup_text_contrast import _lum, _ratio

_OLD = {
    "text": [212, 248, 222],
    "fill": [10, 32, 20],
    "border": [44, 106, 60],
    "hover_text": [68, 255, 136],
    "hover_fill": [13, 44, 26],
}
_WANT = {
    "text": "var(--text)",
    "fill": "color-mix(in oklab, var(--good) 16%, var(--surface-2))",
    "border": "color-mix(in oklab, var(--good) 60%, var(--surface))",
    "hover_fill": "color-mix(in oklab, var(--good) 24%, var(--surface-3))",
    "good": "var(--good)",
}

# .csv-lock-btn carries "transition: 0.15s" (all properties), so every read
# waits out its running transitions and re-resolves the button each pass (the
# central pane rebuilds through innerHTML on async lands, and a detached
# node reads every computed property as ""). The wanted colours resolve the
# way the browser paints them: a probe takes each as its colour, read back
# canvas-normalised.
_READ = (
    """async (args) => {
  await document.fonts.ready;
"""
    + _HELPERS
    + """
  const [sel, want] = args;
  let el;
  for (;;) {
    el = document.querySelector(sel);
    const as = el.getAnimations().filter((a) => a.playState !== 'finished');
    if (!as.length) break;
    await Promise.allSettled(as.map((a) => a.finished));
  }
  const tok = (v) => {
    const p = document.createElement('div');
    p.style.color = v;
    document.body.appendChild(p);
    const c = rgba(getComputedStyle(p).color);
    p.remove();
    return c;
  };
  const cs = getComputedStyle(el);
  const res = {};
  for (const k of Object.keys(want)) res[k] = tok(want[k]);
  return {theme: document.documentElement.dataset.theme || 'hextech',
          hovered: el.matches(':hover'), want: res,
          text: rgba(cs.color), fill: rgba(cs.backgroundColor),
          border: [cs.borderTopColor, cs.borderRightColor,
                   cs.borderBottomColor, cs.borderLeftColor].map(rgba),
          widths: [cs.borderTopWidth, cs.borderRightWidth,
                   cs.borderBottomWidth, cs.borderLeftWidth],
          card: surface(el.parentElement)};
}"""
)


def _read(page):
    return page.evaluate(_READ, [_BTN, _WANT])


def _check_rest(tag, got):
    want = got["want"]
    assert got["hovered"] is False, tag
    assert got["widths"] == ["2px"] * 4, (tag, got["widths"])
    assert got["text"] == want["text"], (tag, got["text"], want["text"])
    assert got["fill"] == want["fill"], (tag, got["fill"], want["fill"])
    for side in got["border"]:
        assert side == want["border"], (tag, side, want["border"])
    assert got["text"][:3] != _OLD["text"], (tag, got["text"])
    assert got["fill"][:3] != _OLD["fill"], (tag, got["fill"])
    assert got["border"][0][:3] != _OLD["border"], (tag, got["border"])
    card = got["card"]
    edge = _ratio(got["border"][0], card)
    assert edge >= 3.0, f"{tag}: border {edge:.2f}:1 on the card surface"
    assert _lum(got["fill"]) > _lum(card), (tag, got["fill"], card)
    label = _ratio(got["text"], got["fill"])
    assert label >= 4.5, f"{tag}: label {label:.2f}:1 on the rest fill"


@pytest.mark.parametrize("theme", _THEMES)
def test_rest_palette_is_the_theme_good_tint(theme, mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser, "sr", theme)
    try:
        page.mouse.move(1, 1)
        got = _read(page)
    finally:
        page.close()
        ctx.close()
    assert got["theme"] == theme, f"booted on the wrong theme, not {theme}"
    _check_rest(theme, got)
    assert not errors, errors[:3]


def test_aram_lock_button_takes_the_same_palette(mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser, "aram")
    try:
        page.mouse.move(1, 1)
        got = _read(page)
    finally:
        page.close()
        ctx.close()
    _check_rest("aram", got)
    assert not errors, errors[:3]


@pytest.mark.parametrize("theme", _THEMES)
def test_hover_lifts_fill_and_border(theme, mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser, "sr", theme)
    try:
        page.mouse.move(1, 1)
        rest = _read(page)
        page.hover(_BTN)
        hover = _read(page)
    finally:
        page.close()
        ctx.close()
    want = hover["want"]
    assert hover["hovered"] is True, theme
    for side in hover["border"]:
        assert side == want["good"], (theme, side, want["good"])
    assert hover["fill"] == want["hover_fill"], (theme, hover["fill"])
    assert hover["text"] == want["text"], (theme, hover["text"])
    assert hover["text"][:3] != _OLD["hover_text"], (theme, hover["text"])
    assert hover["fill"][:3] != _OLD["hover_fill"], (theme, hover["fill"])
    assert _lum(hover["fill"]) > _lum(rest["fill"]), (theme, hover["fill"])
    assert _lum(hover["border"][0]) > _lum(rest["border"][0]), theme
    label = _ratio(hover["text"], hover["fill"])
    assert label >= 4.5, f"{theme}: label {label:.2f}:1 on the hover fill"
    assert not errors, errors[:3]
