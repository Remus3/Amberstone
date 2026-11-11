"""
tests/snapshot_panels/test_champ_select_counter_hover_fill.py
A hovered PICK INTO THIS COMP counter row paints the theme's own raised
surface, the same fill the BEST PICK hero takes on hover (s144 lane uiux,
S144-U-326).

MEASURED headless before the fix (/?ui_mock=1&mode=sr#champ-select,
1920x920, the champ_select_sr fixture plus the counter-picks payload the
real /api/champ-select/counter-picks route computes for it, reused from
test_champ_select_counter_keyboard.py): .csv-counter-pick.is-clickable:hover
painted a raw #1d2630 (rgb(29, 38, 48)) on every theme, while the hero's
hover (.csv-counter-hero.is-clickable:hover) takes var(--surface-3). On
ember, bloodmoon and arcane the hovered row went from the theme's warm or
violet --surface-2 (rgb(48, 31, 29) / rgb(46, 28, 28) / rgb(44, 30, 63)) to
a cold blue-grey: the hover read as a hue change, not a lift. On moonlit and
arcane it barely lifted at all (relative luminance 0.0175 -> 0.0186 and
0.0182 -> 0.0186). After the fix the hovered row reads 0.0134 - 0.0308 over
a 0.0078 - 0.0182 rest on the six themes, in each theme's own hue (terminal
is the low end: its --surface-3 0.0134 lifts over its 0.0078 rest but is
darker than the old raw 0.0186), and the row text stays AA on it (note
5.54 - 7.46:1, name 10.83 - 15.31:1).

Contract pinned here, on all six themes:
  - a hovered secondary row's fill is the resolved var(--surface-3), the
    same as the hovered hero's, and differs from its rest fill
    (var(--surface-2)), so the hover still shows;
  - the hover fill is never darker than the rest fill (a lift, not a dip);
  - every line in the hovered row (name and note) reaches WCAG AA on that
    fill, and the note stays dimmer than the name it explains.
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

_ROW = f"{_BOX} .csv-counter-pick:nth-child(2)"
_HERO = f"{_BOX} .csv-counter-hero"

# Resolve a token the way the browser paints it: a probe element takes the
# token as its background, read back as computed + canvas-normalised rgba.
_READ = (
    """async (args) => {
  await document.fonts.ready;
"""
    + _HELPERS
    + """
  const [sel, token] = args;
  const probe = document.createElement('div');
  probe.style.backgroundColor = `var(${token})`;
  document.body.appendChild(probe);
  const want = rgba(getComputedStyle(probe).backgroundColor);
  probe.remove();
  const el = document.querySelector(sel);
  return {theme: document.documentElement.dataset.theme || 'hextech',
          hovered: el.matches(':hover'),
          fill: rgba(getComputedStyle(el).backgroundColor),
          want,
          rows: read('row', el)};
}"""
)


def _read(page, sel, token, hover):
    if hover:
        page.hover(sel)
    else:
        page.mouse.move(1, 1)
    page.wait_for_timeout(50)
    return page.evaluate(_READ, [sel, token])


@pytest.mark.parametrize("theme", _THEMES)
def test_hovered_row_takes_the_raised_surface(theme, mock_server, pw_browser):
    ctx, page, errors, _ = _open(mock_server, pw_browser, theme=theme)
    try:
        rest = _read(page, _ROW, "--surface-2", hover=False)
        row = _read(page, _ROW, "--surface-3", hover=True)
        hero = _read(page, _HERO, "--surface-3", hover=True)
    finally:
        _close(ctx, page, errors)
    assert row["theme"] == theme, f"booted on the wrong theme, not {theme}"
    assert rest["hovered"] is False and row["hovered"] is True and hero["hovered"] is True
    # The rest fill is the token the row declares.
    assert rest["fill"] == rest["want"], (theme, rest["fill"], rest["want"])
    # Hovered row = the theme's --surface-3 = the hovered hero's fill.
    assert row["fill"] == row["want"], (theme, row["fill"], row["want"])
    assert row["fill"] == hero["fill"], (theme, row["fill"], hero["fill"])
    # The hover still shows, and it lifts.
    assert row["fill"] != rest["fill"], (theme, row["fill"])
    assert _lum(row["fill"]) >= _lum(rest["fill"]), (theme, row["fill"], rest["fill"])


@pytest.mark.parametrize("theme", _THEMES)
def test_hovered_row_text_reaches_aa(theme, mock_server, pw_browser):
    ctx, page, errors, _ = _open(mock_server, pw_browser, theme=theme)
    try:
        got = _read(page, _ROW, "--surface-3", hover=True)
    finally:
        _close(ctx, page, errors)
    assert got["hovered"] is True
    by = {}
    for _state, cls, text, fg, bg in got["rows"]:
        assert fg is not None and bg is not None, (cls, text)
        by.setdefault(cls.split()[0], []).append((text, fg, bg))
    assert sorted(by) == ["csv-counter-name", "csv-counter-note"], sorted(by)
    for items in by.values():
        for _text, _fg, bg in items:
            assert bg == got["fill"], (theme, bg, got["fill"])
    low = [
        (cls, text, round(_ratio(fg, bg), 2))
        for cls, items in by.items()
        for text, fg, bg in items
        if _ratio(fg, bg) < 4.5
    ]
    assert not low, f"{theme}: under AA on the hover fill: {low}"
    name_l = _lum(by["csv-counter-name"][0][1])
    note_l = _lum(by["csv-counter-note"][0][1])
    bg_l = _lum(by["csv-counter-note"][0][2])
    assert abs(note_l - bg_l) < abs(name_l - bg_l), (theme, name_l, note_l, bg_l)
