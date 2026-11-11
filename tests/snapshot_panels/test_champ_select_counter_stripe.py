"""
tests/snapshot_panels/test_champ_select_counter_stripe.py
The PICK INTO THIS COMP counter rows' green left stripe is a --good tint in
each theme's own hue and reads as a graphic on its row (s144 lane uiux,
S144-U-337).

MEASURED headless before the fix (/?ui_mock=1&mode=sr#champ-select,
1920x920, the champ_select_sr fixture plus the counter-picks payload the
real /api/champ-select/counter-picks route computes for it, reused from
test_champ_select_counter_keyboard.py): every secondary row
(.csv-counter-pick) drew its 3 px left stripe in one raw #2c6a3c
(rgb(44, 106, 60)) on all six themes. Its own CSS comment says the stripe
"reads as 'use this' (matches the Pick & Ban pick stripe)", the stripe the
Pick & Ban rows draw in var(--good), yet the raw green ignored the theme's
--good (ember / bloodmoon rgb(89, 190, 108), the rest rgb(55, 208, 138) /
rgb(70, 185, 137)) and sat at 2.37 (arcane) - 2.80 (terminal) : 1 on the
row's var(--surface-2) fill, under the WCAG 1.4.11 3:1 floor for a
graphic that carries meaning.

Fix (web/css/panels/champ_select_view.css .csv-counter-pick): the stripe
paints color-mix(in oklab, var(--good) 60%, var(--surface-2)) - 3.16
(ember) - 3.60 (hextech) : 1 on the rest fill - and the hover keeps the
full var(--good) stripe, so the hover still brightens it.

Contract pinned here, on all six themes:
  - every secondary row's left stripe is the resolved
    color-mix(in oklab, var(--good) 60%, var(--surface-2)), never the old
    raw rgb(44, 106, 60);
  - the stripe reaches 3:1 on the row's rest fill;
  - the stripe stays dimmer than the hover stripe, which is the resolved
    var(--good) (the hover still lifts the stripe).
"""

import pytest

from tests.snapshot_panels.test_champ_select_counter_keyboard import (
    _BOX,
    _THEMES,
    _close,
    _open,
)
from tests.snapshot_panels.test_ds_cards_muted_text_contrast import _HELPERS
from tests.snapshot_panels.test_ds_matchup_text_contrast import _lum, _ratio

_ROWS = f"{_BOX} .csv-counter-pick:not(.csv-counter-hero)"
_ROW2 = f"{_BOX} .csv-counter-pick:nth-child(2)"
_OLD = [44, 106, 60]
_MIX = "color-mix(in oklab, var(--good) 60%, var(--surface-2))"

# Resolve the wanted colours the way the browser paints them (a probe takes
# each as its colour, read back canvas-normalised), then every row's stripe
# and fill.
_READ = (
    """async (args) => {
  await document.fonts.ready;
"""
    + _HELPERS
    + """
  const [sel, mix] = args;
  const tok = (v) => {
    const p = document.createElement('div');
    p.style.color = v;
    document.body.appendChild(p);
    const c = rgba(getComputedStyle(p).color);
    p.remove();
    return c;
  };
  return {theme: document.documentElement.dataset.theme || 'hextech',
          want: tok(mix), good: tok('var(--good)'),
          rows: [...document.querySelectorAll(sel)].map((r) => {
            const cs = getComputedStyle(r);
            return {hovered: r.matches(':hover'), width: cs.borderLeftWidth,
                    stripe: rgba(cs.borderLeftColor),
                    fill: rgba(cs.backgroundColor)};
          })};
}"""
)


def _read(page, sel):
    return page.evaluate(_READ, [sel, _MIX])


@pytest.mark.parametrize("theme", _THEMES)
def test_rest_stripe_is_the_theme_good_tint(theme, mock_server, pw_browser):
    ctx, page, errors, _ = _open(mock_server, pw_browser, theme=theme)
    try:
        page.mouse.move(1, 1)
        got = _read(page, _ROWS)
    finally:
        _close(ctx, page, errors)
    assert got["theme"] == theme, f"booted on the wrong theme, not {theme}"
    rows = got["rows"]
    assert len(rows) >= 3, rows
    for row in rows:
        assert row["hovered"] is False
        assert row["width"] == "3px", (theme, row)
        assert row["stripe"] == got["want"], (theme, row["stripe"], got["want"])
        assert row["stripe"][:3] != _OLD, (theme, row["stripe"])
        ratio = _ratio(row["stripe"], row["fill"])
        assert ratio >= 3.0, f"{theme}: stripe {ratio:.2f}:1 on the row fill"


@pytest.mark.parametrize("theme", _THEMES)
def test_hover_stripe_is_good_and_brighter(theme, mock_server, pw_browser):
    ctx, page, errors, _ = _open(mock_server, pw_browser, theme=theme)
    try:
        page.mouse.move(1, 1)
        rest = _read(page, _ROW2)
        page.hover(_ROW2)
        page.wait_for_timeout(50)
        hover = _read(page, _ROW2)
    finally:
        _close(ctx, page, errors)
    r, h = rest["rows"][0], hover["rows"][0]
    assert r["hovered"] is False and h["hovered"] is True
    assert h["stripe"] == hover["good"], (theme, h["stripe"], hover["good"])
    assert _lum(h["stripe"]) > _lum(r["stripe"]), (theme, h["stripe"], r["stripe"])
