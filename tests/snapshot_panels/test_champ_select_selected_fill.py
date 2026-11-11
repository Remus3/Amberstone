"""
tests/snapshot_panels/test_champ_select_selected_fill.py
The champ select build chooser's and rune side's SELECTED fills are a
--good tint over each control's own rest tier, in each theme's own hue
(s144 lane uiux, S144-U-329).

MEASURED headless before the fix (/?ui_mock=1&mode=sr#champ-select,
1920x920, three rune pages seeded through __csvSeedRunePages, all six
themes): the selected build variant (.csv-build-row.selected), its active
path row (.csv-build-path-row.is-active) and the rune page in effect
(.csv-rune-side-opt.is-selected) all painted a raw #1a2a20
(rgb(26, 42, 32)) on every theme. That one fixed dark green
- was DARKER than the --surface-3 rest of the unselected path rows beside
  the active one on five of six themes (relative luminance 0.0198 under
  0.0224 / 0.0286 / 0.0262 / 0.0301 / 0.0308 on hextech / ember /
  bloodmoon / moonlit / arcane; only terminal's 0.0134 sat below it), so
  the picked path read as a hole in the list rather than the marked row;
- sat on ember / bloodmoon (warm red) and arcane (violet) as a cold
  off-palette chip, the same raw-hex trap S144-U-326 / S144-U-328 fixed
  for the hover fills of the same view.

Contract pinned here, on all six themes:
  - each selected control paints color-mix(in oklab, var(--good) 16%,
    var(<rest>)), where <rest> is the tier the control rests on
    (--surface-2 for the variant row and the rune page option, --surface-3
    for the path row); never the raw rgb(26, 42, 32);
  - the selected fill is never darker than that rest tier, and differs
    from it;
  - the selected control keeps its var(--good) border (the recommended
    rune page keeps its amber --warn edge, drawn over the green on purpose;
    in this fixture the page in effect IS the recommended page, so the green
    edge of a selected-only page is not exercised here);
  - every text line inside the selected controls reaches WCAG AA on the
    surface it is painted on, and the rune tree line stays dimmer than the
    page name.
"""

import pytest

from tests.snapshot_panels.test_champ_select_rune_side_hover_fill import _THEMES, _close, _open
from tests.snapshot_panels.test_ds_cards_muted_text_contrast import _HELPERS
from tests.snapshot_panels.test_ds_matchup_text_contrast import _lum, _ratio

_VIEW = "#view-champ-select"
# (selector, the rest tier the control sits on when not selected)
_SELECTED = [
    (f"{_VIEW} .csv-build-row.selected", "--surface-2"),
    (f"{_VIEW} .csv-build-path-row.is-active", "--surface-3"),
    (f"{_VIEW} .csv-rune-side-opt.is-selected", "--surface-2"),
]
_RAW = [26, 42, 32, 1]

_READ = (
    """async ([sel, rest]) => {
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
  const edge = (t) => {
    probe.style.border = `1px solid var(${t})`;
    return rgba(getComputedStyle(probe).borderTopColor);
  };
  const want = {rest: paint(`var(${rest})`),
                tint: paint(`color-mix(in oklab, var(--good) 16%, var(${rest}))`),
                good: edge('--good'), warn: edge('--warn')};
  probe.remove();
  const el = document.querySelector(sel);
  if (!el) return null;
  const cs = getComputedStyle(el);
  return {theme: document.documentElement.dataset.theme || 'hextech',
          n: document.querySelectorAll(sel).length,
          cls: el.className,
          fill: rgba(cs.backgroundColor),
          border: rgba(cs.borderTopColor),
          want,
          rows: read('sel', el)};
}"""
)


def _read_all(mock_server, pw_browser, theme):
    ctx, page, errors = _open(mock_server, pw_browser, theme)
    try:
        page.mouse.move(1, 1)
        page.wait_for_timeout(50)
        return {sel: page.evaluate(_READ, [sel, rest]) for sel, rest in _SELECTED}
    finally:
        _close(ctx, page, errors)


@pytest.mark.parametrize("theme", _THEMES)
def test_selected_fill_is_a_good_tint_over_the_rest_tier(theme, mock_server, pw_browser):
    got = _read_all(mock_server, pw_browser, theme)
    for sel, rest in _SELECTED:
        g = got[sel]
        assert g is not None, f"{theme}: {sel} did not render"
        assert g["theme"] == theme, f"booted on the wrong theme, not {theme}"
        assert g["n"] == 1, (theme, sel, g["n"])
        assert g["fill"] != _RAW, f"{theme}: {sel} still paints the raw #1a2a20"
        assert g["fill"] == g["want"]["tint"], (theme, sel, g["fill"], g["want"])
        assert g["fill"] != g["want"]["rest"], (theme, sel, g["fill"])
        assert _lum(g["fill"]) >= _lum(g["want"]["rest"]), (
            f"{theme}: {sel} selected fill darker than its {rest} rest",
            g["fill"],
            g["want"]["rest"],
        )
        # The rune page in effect here is also the recommended page, whose
        # amber edge is drawn on purpose over the green (B3: the
        # recommendation stays marked); every other selected control keeps
        # its --good edge.
        edge = "warn" if "is-recommended" in g["cls"] else "good"
        assert g["border"] == g["want"][edge], (theme, sel, g["border"], g["want"][edge])


@pytest.mark.parametrize("theme", _THEMES)
def test_selected_text_reaches_aa(theme, mock_server, pw_browser):
    got = _read_all(mock_server, pw_browser, theme)
    low = []
    for sel, _rest in _SELECTED:
        g = got[sel]
        assert g is not None and g["rows"], (theme, sel)
        for _state, cls, text, fg, bg in g["rows"]:
            assert fg is not None and bg is not None, (theme, sel, cls, text)
            r = _ratio(fg, bg)
            if r < 4.5:
                low.append((sel, cls, text, round(r, 2)))
    assert not low, f"{theme}: under AA on the selected fill: {low}"


@pytest.mark.parametrize("theme", _THEMES)
def test_selected_rune_page_lines_sit_on_the_tint(theme, mock_server, pw_browser):
    got = _read_all(mock_server, pw_browser, theme)
    g = got[f"{_VIEW} .csv-rune-side-opt.is-selected"]
    by = {}
    for _state, cls, text, fg, bg in g["rows"]:
        by.setdefault(cls.split()[0], []).append((text, fg, bg))
    assert "csv-rune-side-name" in by and "csv-rune-side-tree" in by, sorted(by)
    for key in ("csv-rune-side-name", "csv-rune-side-tree"):
        for _text, _fg, bg in by[key]:
            assert bg == g["fill"], (theme, key, bg, g["fill"])
    name_l = _lum(by["csv-rune-side-name"][0][1])
    tree_l = _lum(by["csv-rune-side-tree"][0][1])
    bg_l = _lum(g["fill"])
    assert abs(tree_l - bg_l) < abs(name_l - bg_l), (theme, name_l, tree_l, bg_l)
