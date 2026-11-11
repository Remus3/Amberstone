"""
tests/snapshot_panels/test_champ_select_rune_side_hover_fill.py
The champ select rune SIDE rail's controls lift to the rail's own surface
tier on hover, in each theme's own hue (s144 lane uiux, S144-U-328).

MEASURED headless before the fix (/?ui_mock=1&mode=sr#champ-select,
1920x920, three rune pages seeded through __csvSeedRunePages, all six
themes): a hovered unmarked .csv-rune-side-opt and the hovered
.csv-rune-save-default both painted a raw #1a2030 (rgb(26, 32, 48)) on
every theme. Both rest on var(--surface-2) inside a var(--surface-3) rail.
On ember, bloodmoon, moonlit and arcane the hover went DARKER than the rest
fill (relative luminance 0.0170 / 0.0150 / 0.0175 / 0.0182 -> 0.0147) and
turned a warm or violet chip cold blue-grey: a dip and a hue change, not a
lift. On hextech it barely moved (0.0140 -> 0.0147). The unmarked option's
2px border stayed transparent on hover.

Contract pinned here, on all six themes:
  - a hovered unmarked page option and the hovered "Save as default" paint
    the resolved var(--surface-3) (the rail's own tier, the next surface tier
    up from their var(--surface-2) rest); the hover differs from rest and is
    never darker than it;
  - a hovered unmarked option draws the rail's own var(--border) edge, so a
    chip lifted to the rail's fill keeps its outline; the selected /
    recommended page keeps its semantic border on hover;
  - "Save as default" keeps its accent hover border;
  - the option's name and tree line reach WCAG AA on the hover fill, and the
    tree line stays dimmer than the name.
"""

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_champ_select_bench_keyboard import _NO_MOTION
from tests.snapshot_panels.test_champ_select_rune_side_keyboard import _OPT, _SAVE, _seed
from tests.snapshot_panels.test_ds_cards_muted_text_contrast import _HELPERS
from tests.snapshot_panels.test_ds_matchup_text_contrast import _lum, _ratio

_THEMES = ["hextech", "terminal", "ember", "bloodmoon", "moonlit", "arcane"]

# p1 is unmarked; p2 is the recommended page and is selected on first render.
_PLAIN = f"{_OPT}[data-page-id='p1']"
_MARKED = f"{_OPT}[data-page-id='p2']"

# Resolve a token the way the browser paints it (a probe element), and read
# the element's computed fill, top border colour and text lines.
_READ = (
    """async (sel) => {
  await document.fonts.ready;
"""
    + _HELPERS
    + """
  const probe = document.createElement('div');
  probe.style.border = '2px solid var(--border)';
  document.body.appendChild(probe);
  const tok = (t) => {
    probe.style.backgroundColor = `var(${t})`;
    return rgba(getComputedStyle(probe).backgroundColor);
  };
  const want = {s2: tok('--surface-2'), s3: tok('--surface-3'),
                border: getComputedStyle(probe).borderTopColor};
  probe.remove();
  const el = document.querySelector(sel);
  const cs = getComputedStyle(el);
  return {theme: document.documentElement.dataset.theme || 'hextech',
          hovered: el.matches(':hover'),
          cls: el.className,
          fill: rgba(cs.backgroundColor),
          border: cs.borderTopColor,
          want,
          rows: read('row', el)};
}"""
)


def _open(mock_server, pw_browser, theme):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_NO_MOTION)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    url = mock_server.url + f"/?ui_mock=1&mode=sr&theme={theme}#champ-select"
    page.goto(url, wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "document.querySelectorAll('#view-champ-select .csv-pb168-pick').length > 0",
        timeout=10_000,
    )
    _seed(page)
    return ctx, page, errors


def _close(ctx, page, errors):
    try:
        assert not errors, f"JS errors: {errors[:3]}"
    finally:
        page.close()
        ctx.close()


def _read(page, sel, hover):
    if hover:
        page.hover(sel)
    else:
        page.mouse.move(1, 1)
    page.wait_for_timeout(50)
    return page.evaluate(_READ, sel)


def _assert_lift(theme, rest, hov):
    assert hov["theme"] == theme, f"booted on the wrong theme, not {theme}"
    assert rest["hovered"] is False and hov["hovered"] is True
    assert rest["fill"] == rest["want"]["s2"], (theme, rest["fill"], rest["want"])
    assert hov["fill"] == hov["want"]["s3"], (theme, hov["fill"], hov["want"])
    assert hov["fill"] != rest["fill"], (theme, hov["fill"])
    assert _lum(hov["fill"]) >= _lum(rest["fill"]), (theme, hov["fill"], rest["fill"])


@pytest.mark.parametrize("theme", _THEMES)
def test_hovered_page_option_lifts_to_the_rail_tier(theme, mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser, theme)
    try:
        rest = _read(page, _PLAIN, hover=False)
        hov = _read(page, _PLAIN, hover=True)
        m_rest = _read(page, _MARKED, hover=False)
        m_hov = _read(page, _MARKED, hover=True)
    finally:
        _close(ctx, page, errors)
    assert "is-selected" not in rest["cls"] and "is-recommended" not in rest["cls"], rest["cls"]
    _assert_lift(theme, rest, hov)
    # The lifted chip keeps an edge: the rail's own --border, not transparent.
    assert rest["border"] == "rgba(0, 0, 0, 0)", (theme, rest["border"])
    assert hov["border"] == hov["want"]["border"], (theme, hov["border"], hov["want"]["border"])
    # The marked page keeps its semantic border and fill on hover.
    assert "is-selected" in m_rest["cls"] and "is-recommended" in m_rest["cls"], m_rest["cls"]
    assert m_hov["hovered"] is True
    assert m_hov["border"] == m_rest["border"], (theme, m_hov["border"], m_rest["border"])
    assert m_hov["fill"] == m_rest["fill"], (theme, m_hov["fill"], m_rest["fill"])


@pytest.mark.parametrize("theme", _THEMES)
def test_hovered_save_default_lifts_to_the_rail_tier(theme, mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser, theme)
    try:
        rest = _read(page, _SAVE, hover=False)
        hov = _read(page, _SAVE, hover=True)
        accent = page.evaluate(
            "() => { const p = document.createElement('div');"
            " p.style.border = '1px solid var(--accent)'; document.body.appendChild(p);"
            " const c = getComputedStyle(p).borderTopColor; p.remove(); return c; }"
        )
    finally:
        _close(ctx, page, errors)
    _assert_lift(theme, rest, hov)
    assert hov["border"] == accent, (theme, hov["border"], accent)


@pytest.mark.parametrize("theme", _THEMES)
def test_hovered_page_option_text_reaches_aa(theme, mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser, theme)
    try:
        got = _read(page, _PLAIN, hover=True)
    finally:
        _close(ctx, page, errors)
    assert got["hovered"] is True
    by = {}
    for _state, cls, text, fg, bg in got["rows"]:
        assert fg is not None and bg is not None, (cls, text)
        by.setdefault(cls.split()[0], []).append((text, fg, bg))
    assert sorted(by) == ["csv-rune-side-name", "csv-rune-side-tree"], sorted(by)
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
    name_l = _lum(by["csv-rune-side-name"][0][1])
    tree_l = _lum(by["csv-rune-side-tree"][0][1])
    bg_l = _lum(by["csv-rune-side-tree"][0][2])
    assert abs(tree_l - bg_l) < abs(name_l - bg_l), (theme, name_l, tree_l, bg_l)
