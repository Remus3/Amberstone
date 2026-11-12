"""
tests/snapshot_panels/test_pgr_hero_champ_focus_ring.py
S144-U-345 (s144 uiux): the live Post Game Review champion name, a
keyboard control that opens History filtered to that champion (armed by
web/js/panels/last_match.js `_setChampLink`, S144-U-344), draws the house
focus ring.

THE DEFECT. web/css/panels/last_match.css gave `.lm-hero-champ:focus-visible`
`outline: 1px solid var(--accent)`. Every other swept control carries the
RM-1210 ring (`outline: 2px solid var(--accent)`; header.css `.view-tab`,
home.css `.home-recent-card`, `.hpgr-back`). MEASURED in headless Chromium
under /?ui_mock=1&mode=sr#last-match, every theme, 1920x920 and 923x1280:
the keyboard-focused name computed a 1px outline - the one hero control
whose focus cue was half the house width.

THE FIX. `.lm-hero-champ[role="button"]:focus-visible` draws the house ring:
2px solid --accent, offset 2px (4px reach, inside the hero identity grid's
14px column gap and the name column's 4px row gap to the hidden mode tag).
Scoped to the armed name, like the S144-U-344 cursor and hover rules.

WHAT IS MEASURED (computed values, never a grep), every theme, at the
1920x920 baseline and the 923x1280 companion window:
  - the name is armed (role=button, a Tab stop) - an unarmed name would
    make every ring assertion below vacuous;
  - keyboard-focused, it matches :focus-visible and computes a solid
    outline >= 2px in the resolved --accent, >= 3:1 (WCAG 1.4.11) against
    the opaque surface it is painted on, not clipped by an overflow box;
  - its reach does not cover the hero's portrait, KDA line, result badge
    or grade badge;
  - mouse-hovered and unfocused, it draws no outline (focus and hover are
    told apart).
"""

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_home_history_nav_focus_ring import _RING_JS

_THEMES = ["hextech", "terminal", "ember", "bloodmoon", "moonlit", "arcane"]
_VIEWPORTS = [(1920, 920), (923, 1280)]
_IDS = [f"{w}x{h}" for w, h in _VIEWPORTS]
NAME = "#lm-champion-name"

# The ring box (border box grown by offset + width) against the hero's
# other identity parts: a ring painted over them hides text or art.
_OVERLAP = """() => {
  const e = document.querySelector('#lm-champion-name');
  const cs = getComputedStyle(e);
  const reach = parseFloat(cs.outlineOffset) + parseFloat(cs.outlineWidth);
  const r = e.getBoundingClientRect();
  const out = [], seen = [];
  for (const sel of ['#lm-portrait', '.lm-hero .lm-hero-kda',
                     '#lm-result-badge', '#lm-grade-badge']) {
    const n = document.querySelector(sel);
    if (!n) continue;
    const q = n.getBoundingClientRect();
    if (!q.width || !q.height) continue;
    seen.push(sel);
    const hit = r.left - reach < q.right && r.right + reach > q.left
      && r.top - reach < q.bottom && r.bottom + reach > q.top;
    if (hit) out.push(sel);
  }
  return {out, seen};
}"""

_HOVER = """() => {
  const e = document.querySelector('#lm-champion-name');
  const cs = getComputedStyle(e);
  return {hov: e.matches(':hover'), focused: document.activeElement === e,
          style: cs.outlineStyle, shadow: cs.boxShadow};
}"""


@pytest.mark.parametrize("vp", _VIEWPORTS, ids=_IDS)
@pytest.mark.parametrize("theme", _THEMES)
def test_armed_name_draws_the_house_ring_and_hover_does_not(theme, vp, mock_server, pw_browser):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True, viewport={"width": vp[0], "height": vp[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(
            mock_server.url + f"/?ui_mock=1&mode=sr&theme={theme}#last-match",
            wait_until="domcontentloaded",
            timeout=15_000,
        )
        page.wait_for_function(
            "(s) => { const e = document.querySelector(s); return !!e && e.getAttribute('role') === 'button'; }",
            arg=NAME,
            timeout=12_000,
        )
        assert page.evaluate("document.documentElement.dataset.theme || 'hextech'") == theme, (
            f"booted on the wrong theme, not {theme}"
        )
        page.add_style_tag(content="*, *::before, *::after { transition: none !important; }")
        page.evaluate("document.fonts.ready.then(() => true)")
        page.evaluate("document.body.classList.remove('cursor-hidden')")
        armed = page.evaluate("(s) => document.querySelector(s).tabIndex", NAME)
        # Hover first, with nothing focused: the pointer path.
        page.evaluate("document.activeElement && document.activeElement.blur()")
        page.hover(NAME)
        hover = page.evaluate(_HOVER)
        # Then keyboard modality, pointer parked off the name.
        page.mouse.move(2, vp[1] - 2)
        page.keyboard.press("Shift")
        rings = page.evaluate(_RING_JS, NAME)
        overlap = page.evaluate(_OVERLAP)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]

    assert armed == 0, f"the live name is not a Tab stop: {armed}"
    assert [r["key"] for r in rings] == ["lm-champion-name"], rings
    ring = rings[0]
    assert ring["focused"] and ring["fv"], ring
    assert ring["style"] == "solid" and ring["width"] >= 2, f"{theme} {vp}: not the 2px house ring: {ring}"
    assert ring["ring"] == ring["accent"], f"ring is not --accent: {ring}"
    assert ring["contrast"] >= 3.0, f"{theme} {vp}: ring {ring['contrast']}:1 on {ring['surfaceOf']}"
    assert not ring["clippedBy"], ring
    # Anchor: the portrait and the KDA line are always laid out.
    assert "#lm-portrait" in overlap["seen"] and ".lm-hero .lm-hero-kda" in overlap["seen"], overlap
    assert not overlap["out"], f"{theme} {vp}: ring covers {overlap['out']}"

    assert hover["hov"] and not hover["focused"], hover
    assert hover["style"] == "none" and hover["shadow"] == "none", (
        f"{theme} {vp}: hover draws a ring, so focus and hover look alike: {hover['style']} / {hover['shadow']}"
    )
