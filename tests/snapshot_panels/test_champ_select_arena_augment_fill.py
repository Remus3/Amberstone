"""
tests/snapshot_panels/test_champ_select_arena_augment_fill.py
The Arena champ select augment fills are a semantic tint over the
control's own --surface-2 rest tier, in each theme's own hue (s144 lane
uiux, S144-U-330; the Arena half of the S144-U-329 selected-fill family).

Rendered from the Arena ?ui_mock=1 fixture with a real offer routed in
(the REAL CommunityDragon augments of
tests/snapshot_panels/test_champ_select_arena_augment_options.py): the
silver slot holds a picked augment (Serve Beyond Death, id 120), the gold
round is the one being picked, the prismatic slot is empty, and one gold
offer (Vanish, id 89) is clicked.

MEASURED headless before the fix (/?ui_mock=1&mode=arena#champ-select,
1920x1080, all six themes): three Arena fills were raw hex on every theme
- a filled slot (.csv-augment-slot.filled) and the picked offer
  (.csv-augment-option.is-selected) painted #1a2a20 (rgb(26, 42, 32)),
  the same fixed dark green S144-U-329 removed from the SR chooser;
- the slot of the round being picked (.csv-augment-slot.is-active)
  painted #1a1f2a (rgb(26, 31, 42)), a cold blue-grey under its amber
  --warn ring.
Both are off-palette chips on ember / bloodmoon (warm red) and arcane
(violet); numbers per theme are in docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md
under S144-U-330.

Contract pinned here, on all six themes:
  - a filled slot and the picked offer paint color-mix(in oklab,
    var(--good) 16%, var(--surface-2)); the slot being picked paints
    color-mix(in oklab, var(--warn) 16%, var(--surface-2)), the hue of
    its own ring; an empty slot off the current round stays on
    var(--surface-2);
  - none of them paints a raw rgb(26, 42, 32) / rgb(26, 31, 42), and
    each tint differs from the rest tier and is never darker than it;
  - the picked offer keeps its var(--good) top edge, the active slot its
    var(--warn) ring;
  - a slot that is both filled and in the current round reads as filled
    (the pick made is the stronger state);
  - every text line in the slots and the picked offer reaches WCAG AA on
    the surface it is painted on.
"""

import pytest

from tests.snapshot_panels.test_champ_select_arena_augment_options import (
    _GOLD,
    _close,
    _fixture,
    _open,
    _sel,
)
from tests.snapshot_panels.test_ds_cards_muted_text_contrast import _HELPERS
from tests.snapshot_panels.test_ds_matchup_text_contrast import _lum, _ratio

_THEMES = ["hextech", "terminal", "ember", "bloodmoon", "moonlit", "arcane"]
_VIEW = "#view-champ-select"
_SLOT = f"{_VIEW} .csv-augments .csv-augment-slot"
_RAW_GREEN = [26, 42, 32, 1]
_RAW_BLUE = [26, 31, 42, 1]

# (selector, the token tinted over --surface-2, or None for the rest tier)
_STATES = [
    (f"{_SLOT}.silver", "--good"),
    (f"{_SLOT}.gold", "--warn"),
    (f"{_SLOT}.prismatic", None),
    (f"{_VIEW} .csv-augment-options .csv-augment-option.is-selected", "--good"),
]

_READ = (
    """async (states) => {
  await document.fonts.ready;
  for (let as; (as = document.getAnimations().filter(
      (a) => a.playState !== 'finished')).length;)
    await Promise.allSettled(as.map((a) => a.finished));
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
  const want = {rest: paint('var(--surface-2)'),
                good: paint('color-mix(in oklab, var(--good) 16%, var(--surface-2))'),
                warn: paint('color-mix(in oklab, var(--warn) 16%, var(--surface-2))'),
                good_edge: edge('--good')};
  probe.style.boxShadow = '0 0 0 2px var(--warn)';
  want.warn_ring = getComputedStyle(probe).boxShadow;
  probe.remove();
  const out = {theme: document.documentElement.dataset.theme || 'hextech',
               want, got: {}};
  for (const [sel] of states) {
    const el = document.querySelector(sel);
    if (!el) { out.got[sel] = null; continue; }
    const cs = getComputedStyle(el);
    out.got[sel] = {n: document.querySelectorAll(sel).length,
                    cls: el.className,
                    fill: rgba(cs.backgroundColor),
                    border: rgba(cs.borderTopColor),
                    shadow: cs.boxShadow,
                    rows: read('s', el)};
  }
  return out;
}"""
)


def _render(mock_server, pw_browser, theme, current_round="gold"):
    fx = _fixture(_GOLD, current_round=current_round)
    fx["champ_select"]["augments"]["my_slots"][0].update({"id": 120, "name": "Serve Beyond Death"})
    ctx, page, errors = _open(mock_server, pw_browser, fx, theme)
    try:
        page.wait_for_function(f"!!document.querySelector('{_SLOT}.silver.filled')", timeout=10_000)
        page.click(_sel(89))
        page.mouse.move(0, 0)
        got = page.evaluate(_READ, _STATES)
    finally:
        _close(ctx, page)
    assert not errors, errors[:3]
    assert got["theme"] == theme, f"booted on the wrong theme, not {theme}"
    return got


@pytest.fixture(scope="module")
def measured():
    return {}


def _get(measured, mock_server, pw_browser, theme):
    if theme not in measured:
        measured[theme] = _render(mock_server, pw_browser, theme)
    return measured[theme]


@pytest.mark.parametrize("theme", _THEMES)
def test_augment_fills_are_a_tint_over_the_rest_tier(theme, measured, mock_server, pw_browser):
    m = _get(measured, mock_server, pw_browser, theme)
    want = m["want"]
    for sel, token in _STATES:
        g = m["got"][sel]
        assert g is not None, f"{theme}: {sel} did not render"
        assert g["n"] == 1, (theme, sel, g["n"])
        assert g["fill"] not in (_RAW_GREEN, _RAW_BLUE), (f"{theme}: {sel} still paints a raw hex fill", g["fill"])
        if token is None:
            assert g["fill"] == want["rest"], (theme, sel, g["fill"], want)
            continue
        key = token.strip("-")
        assert g["fill"] == want[key], (theme, sel, g["fill"], want[key])
        assert g["fill"] != want["rest"], (theme, sel, g["fill"])
        assert _lum(g["fill"]) >= _lum(want["rest"]), (
            f"{theme}: {sel} fill darker than its --surface-2 rest",
            g["fill"],
            want["rest"],
        )


@pytest.mark.parametrize("theme", _THEMES)
def test_states_keep_their_edges(theme, measured, mock_server, pw_browser):
    m = _get(measured, mock_server, pw_browser, theme)
    want = m["want"]
    opt = m["got"][_STATES[3][0]]
    assert "is-selected" in opt["cls"].split(), opt["cls"]
    assert opt["border"] == want["good_edge"], (theme, opt["border"])
    gold = m["got"][_STATES[1][0]]
    assert "is-active" in gold["cls"].split(), gold["cls"]
    assert gold["shadow"] == want["warn_ring"], (theme, gold["shadow"], want["warn_ring"])
    silver = m["got"][_STATES[0][0]]
    assert "filled" in silver["cls"].split(), silver["cls"]
    assert "is-active" not in silver["cls"].split(), silver["cls"]


@pytest.mark.parametrize("theme", _THEMES)
def test_slot_and_offer_text_reaches_aa(theme, measured, mock_server, pw_browser):
    m = _get(measured, mock_server, pw_browser, theme)
    low = []
    for sel, _token in _STATES:
        g = m["got"][sel]
        assert g["rows"], (theme, sel)
        for _s, cls, text, fg, bg in g["rows"]:
            assert fg is not None and bg is not None, (theme, sel, cls, text)
            # Each line sits directly on the control's own fill.
            assert bg == g["fill"], (theme, sel, cls, bg, g["fill"])
            r = _ratio(fg, bg)
            if r < 4.5:
                low.append((sel.rsplit(" ", 1)[-1], cls, text.strip(), round(r, 2)))
    assert not low, f"{theme}: under AA on the augment fills: {low}"


@pytest.mark.parametrize("theme", ["hextech", "ember"])
def test_a_filled_slot_in_the_current_round_reads_filled(theme, mock_server, pw_browser):
    m = _render(mock_server, pw_browser, theme, current_round="silver")
    g = m["got"][_STATES[0][0]]
    assert {"filled", "is-active"} <= set(g["cls"].split()), g["cls"]
    assert g["fill"] == m["want"]["good"], (theme, g["fill"], m["want"])
    names = [row for row in g["rows"] if "csv-augment-slot-name" in row[1]]
    assert names and names[0][2].strip() == "Serve Beyond Death", names
