"""
tests/snapshot_panels/test_champ_select_path_label_chip.py
The label chip of the ACTIVE build path row is a --good tint over the row
tier, in each theme's own hue, and it is the brightest chip in the list
(s144 lane uiux, S144-U-331).

MEASURED headless before the fix (/?ui_mock=1&mode=sr#champ-select,
1920x920, all six themes; one active path row "Crit", two unselected rows):
the active row's .csv-build-path-label painted a raw #2a4a35
(rgb(42, 74, 53), relative luminance 0.0565) with a raw #c8f2d4 text on
every theme. The unselected rows' chips paint the translucent var(--border)
over the row's var(--surface-3), composited at luminance 0.0558 / 0.0690 /
0.0819 / 0.0790 / 0.0950 / 0.0876 (hextech / terminal / ember / bloodmoon /
moonlit / arcane), so the chip that marks the picked path was DARKER than
the unpicked chips beside it on five of six themes, and on moonlit and
arcane darker than its own active row fill (0.0576 / 0.0591): the marker
receded instead of leading. It also sat on ember / bloodmoon (warm red) and
arcane (violet) as one cold off-palette green, the raw-hex trap S144-U-329
fixed for the row itself.

Contract pinned here, on all six themes:
  - the active chip paints color-mix(in oklab, var(--good) 40%,
    var(--surface-3)) (the row's own 16% --good tint over --surface-3, made
    stronger), opaque; never the raw rgb(42, 74, 53);
  - it is brighter than its active row's fill and brighter than every
    unselected chip as composited over its row;
  - its text is var(--text), the same as an unselected chip's label, and
    reaches WCAG AA on the chip; never the raw rgb(200, 242, 212);
  - an unselected chip keeps its var(--border) rest fill.
"""

import pytest

from tests.snapshot_panels.test_champ_select_rune_side_hover_fill import _THEMES, _close, _open
from tests.snapshot_panels.test_ds_cards_muted_text_contrast import _HELPERS
from tests.snapshot_panels.test_ds_matchup_text_contrast import _lum, _ratio

_ROW = "#view-champ-select .csv-build-path-row"
_RAW_FILL = [42, 74, 53, 1]
_RAW_TEXT = [200, 242, 212, 1]

_READ = (
    """async (rowSel) => {
  await document.fonts.ready;
"""
    + _HELPERS
    + """
  const probe = document.createElement('div');
  document.body.appendChild(probe);
  const paint = (v) => {
    probe.style.backgroundColor = v;
    return rgba(getComputedStyle(probe).backgroundColor);
  };
  const ink = (v) => {
    probe.style.color = v;
    return rgba(getComputedStyle(probe).color);
  };
  const want = {chip: paint('color-mix(in oklab, var(--good) 40%, var(--surface-3))'),
                border: paint('var(--border)'),
                text: ink('var(--text)')};
  probe.remove();
  const chip = (row) => {
    const el = row.querySelector('.csv-build-path-label');
    const cs = getComputedStyle(el);
    return {text: el.textContent, fill: rgba(cs.backgroundColor),
            on: surface(el), ink: rgba(cs.color),
            row: rgba(getComputedStyle(row).backgroundColor)};
  };
  const rows = [...document.querySelectorAll(rowSel)];
  return {theme: document.documentElement.dataset.theme || 'hextech',
          want,
          active: rows.filter((r) => r.classList.contains('is-active')).map(chip),
          rest: rows.filter((r) => !r.classList.contains('is-active')).map(chip)};
}"""
)


def _read_all(mock_server, pw_browser, theme):
    ctx, page, errors = _open(mock_server, pw_browser, theme)
    try:
        page.mouse.move(1, 1)
        page.wait_for_timeout(50)
        return page.evaluate(_READ, _ROW)
    finally:
        _close(ctx, page, errors)


@pytest.mark.parametrize("theme", _THEMES)
def test_active_chip_is_a_good_tint_over_the_row_tier(theme, mock_server, pw_browser):
    got = _read_all(mock_server, pw_browser, theme)
    assert got["theme"] == theme, f"booted on the wrong theme, not {theme}"
    assert len(got["active"]) == 1 and got["rest"], (theme, len(got["active"]), len(got["rest"]))
    a = got["active"][0]
    assert a["fill"] != _RAW_FILL, f"{theme}: active chip still paints the raw #2a4a35"
    assert a["fill"] == got["want"]["chip"], (theme, a["fill"], got["want"]["chip"])
    assert a["fill"][3] == 1, (theme, a["fill"])
    for r in got["rest"]:
        assert r["fill"] == got["want"]["border"], (theme, r["text"], r["fill"])


@pytest.mark.parametrize("theme", _THEMES)
def test_active_chip_is_the_brightest_chip(theme, mock_server, pw_browser):
    got = _read_all(mock_server, pw_browser, theme)
    a = got["active"][0]
    assert a["on"] is not None and a["row"][3] == 1, (theme, a)
    assert _lum(a["on"]) > _lum(a["row"]), (
        f"{theme}: the active chip is darker than its own row",
        a["on"],
        a["row"],
    )
    for r in got["rest"]:
        assert r["on"] is not None, (theme, r["text"])
        assert _lum(a["on"]) > _lum(r["on"]), (
            f"{theme}: the active chip is darker than the unselected {r['text']} chip",
            a["on"],
            r["on"],
        )


@pytest.mark.parametrize("theme", _THEMES)
def test_active_chip_text_is_the_theme_text_and_aa(theme, mock_server, pw_browser):
    got = _read_all(mock_server, pw_browser, theme)
    a = got["active"][0]
    assert a["text"].strip(), (theme, a)
    assert a["ink"] != _RAW_TEXT, f"{theme}: active chip text still the raw #c8f2d4"
    assert a["ink"] == got["want"]["text"], (theme, a["ink"], got["want"]["text"])
    for r in got["rest"]:
        assert r["ink"] == got["want"]["text"], (theme, r["text"], r["ink"])
    ratio = _ratio(a["ink"], a["on"])
    assert ratio >= 4.5, f"{theme}: active chip label {a['text']!r} at {ratio:.2f}:1"
