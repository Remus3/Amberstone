"""
tests/snapshot_panels/test_replay_grid_scroll_stop_named_s144u880.py
S144-U-880 (s144 uiux): when the Replay scoreboard scrolls sideways, its
box is a Tab stop with a name and the system focus ring.

MEASURED (headless Chromium, /?ui_mock=1#replay, the 10-player Normal Draft
match loaded) before the fix: wherever the table is wider than its wrap -
923x1280 (528 px of table in 427), 760, 640, 480 and 320 wide -
`.replay-grid-wrap` scrolls sideways (RM-1777) and Chromium makes it a
keyboard-focusable scroller (a scroll box with no focusable child). The
stop carried no role and no name (a bare div: a screen reader heard
nothing), and its ring was the UA `auto 1px` outline in rgb(16, 16, 16),
near-black on the dark pane. At 1920x920 and 1280x800 the table fits, the
wrap is no scroller and no stop (S144-U-879 pins that).

The stop is kept on purpose: a box whose content runs past its edge has to
be keyboard-scrollable (axe scrollable-region-focusable), so the fix names
it rather than removing it (the S144-U-818 rule). Fix, web/index.html: the
wrap is role="group" labelled by its table ("Scoreboard at the selected
time"), one name source; a group, not a second landmark inside the
"Selected match" region. web/css/panels/primitives.css: on :focus-visible
the wrap draws the system ring (--focus-ring) as an OUTER box-shadow. Not
inset: an inset shadow paints under the content, and the opaque sticky
header cells (--surface-head) and the won / lost row tints cover it. An
outer shadow is not clipped by the wrap's own overflow, and it sits in the
main pane's padding.

Contract at each narrow size, keyboard only:
  1. the wrap scrolls sideways (non-vacuity) and the Tab walk lands on it;
  2. Playwright's role locator finds it as group "Scoreboard at the
     selected time" (the accessible-name computation) and that element is
     the focused one;
  3. focused, it matches :focus-visible, paints no UA outline and draws a
     box-shadow ring whose colour reaches 3:1 against the surface it sits
     on (the pane's background, composited up the ancestors until opaque);
  4. the 2 px ring lies inside the main pane's clip box on both sides.
Plus the ring in all six themes at 923x1280.
Measured after the fix (s144 cycle 822): 4 of 4 sizes named and ringed.
"""

import pytest

from tests.snapshot_panels.test_focus_ring_token_sites import _new_page
from tests.snapshot_panels.test_replay_timeline_rows_and_grid_reach import _load_first_match

NARROW = [(923, 1280), (640, 900), (480, 800), (320, 640)]
THEMES = ["arcane", "hextech", "terminal", "ember", "bloodmoon", "moonlit"]
NAME = "Scoreboard at the selected time"
MIN_RATIO = 3.0
_TAB_CAP = 600

_IS_WRAP = "() => document.activeElement === document.querySelector('.replay-grid-wrap')"

_RING = """
() => {
  const w = document.querySelector('.replay-grid-wrap');
  const pane = document.querySelector('.replay-main-pane');
  const cv = document.createElement('canvas'); cv.width = cv.height = 1;
  const cx = cv.getContext('2d', {willReadFrequently: true});
  const rgba = (c) => { cx.clearRect(0, 0, 1, 1); cx.fillStyle = '#000';
    cx.fillStyle = c; cx.fillRect(0, 0, 1, 1);
    const d = cx.getImageData(0, 0, 1, 1).data;
    return [d[0], d[1], d[2], d[3] / 255]; };
  const over = (t, b) => [0, 1, 2].map((i) => t[i] * t[3] + b[i] * (1 - t[3]))
    .concat([1]);
  const surface = (start) => { const layers = [];
    for (let n = start; n; n = n.parentElement) {
      const c = rgba(getComputedStyle(n).backgroundColor);
      if (c[3] > 0) { layers.push(c); if (c[3] >= 1) break; } }
    let base = [0, 0, 0, 1];
    for (let i = layers.length - 1; i >= 0; i -= 1) base = over(layers[i], base);
    return base; };
  const lum = (c) => { const f = (v) => { v /= 255;
      return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
    return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2]); };
  const ratio = (a, b) => { const x = lum(a), y = lum(b);
    return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
  const cs = getComputedStyle(w);
  const bs = cs.boxShadow;
  const m = bs.match(/(rgba?\\([^)]*\\)|oklch\\([^)]*\\)|oklab\\([^)]*\\)|color\\([^)]*\\))/);
  const ringColor = m ? rgba(m[1]) : null;
  const under = surface(w.parentElement);
  const r = w.getBoundingClientRect();
  const pr = pane.getBoundingClientRect();
  const clipL = pr.left + pane.clientLeft;
  const clipR = clipL + pane.clientWidth;
  return {
    fv: w.matches(':focus-visible'),
    outlineStyle: cs.outlineStyle,
    boxShadow: bs,
    inset: /inset/.test(bs),
    ratio: ringColor ? ratio(ringColor, under) : 0,
    ringLeft: r.left - 2, ringRight: r.right + 2, clipL, clipR,
  };
}
"""


def _tab_to_wrap(page):
    page.evaluate("document.activeElement && document.activeElement.blur()")
    for _ in range(_TAB_CAP):
        page.keyboard.press("Tab")
        if page.evaluate(_IS_WRAP):
            return True
    return False


def _check_ring(ring):
    assert ring["fv"], f"the focused box does not match :focus-visible: {ring}"
    assert ring["outlineStyle"] == "none", f"the UA outline still paints: {ring}"
    assert ring["boxShadow"] not in ("", "none"), f"no focus ring: {ring}"
    assert not ring["inset"], f"an inset ring is painted over by the header cells: {ring}"
    assert ring["ratio"] >= MIN_RATIO, (
        f"focus ring {ring['ratio']:.2f}:1 on the pane surface, under {MIN_RATIO}:1: {ring}"
    )
    assert ring["ringLeft"] >= ring["clipL"] - 0.5, f"ring cut on the left by the pane: {ring}"
    assert ring["ringRight"] <= ring["clipR"] + 0.5, f"ring cut on the right by the pane: {ring}"


@pytest.mark.parametrize("vp", NARROW, ids=lambda v: f"{v[0]}x{v[1]}")
def test_scrolling_scoreboard_stop_is_named_and_ringed(mock_server, pw_browser, vp):
    ctx, page, errors = _new_page(pw_browser, mock_server, vp)
    try:
        _load_first_match(page, mock_server)
        dims = page.evaluate(
            "() => { const w = document.querySelector('.replay-grid-wrap');"
            " return {sw: w.scrollWidth, cw: w.clientWidth}; }"
        )
        # Non-vacuity: the case is the one that matters - the table is wider
        # than the wrap, so the wrap scrolls sideways and is a scroller stop.
        assert dims["sw"] > dims["cw"] + 1, f"the scoreboard fits, case vacuous: {dims}"
        assert _tab_to_wrap(page), f"the Tab walk never reached the scoreboard box in {_TAB_CAP} presses"

        group = page.get_by_role("group", name=NAME, exact=True)
        assert group.count() == 1, f'no single group named "{NAME}" (found {group.count()})'
        assert group.evaluate("(el) => el === document.activeElement"), (
            "the named group is not the focused scoreboard box"
        )

        ring = page.evaluate(_RING)
        _check_ring(ring)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


def test_scoreboard_named_at_design_without_a_stop(mock_server, pw_browser):
    """At 1920x920 the table fits: the box keeps its name (a group, read in
    browse mode) and stays out of the Tab order (no tabindex added)."""
    ctx, page, errors = _new_page(pw_browser, mock_server, (1920, 920))
    try:
        _load_first_match(page, mock_server)
        group = page.get_by_role("group", name=NAME, exact=True)
        assert group.count() == 1, f'no single group named "{NAME}"'
        assert group.evaluate("(el) => !el.hasAttribute('tabindex')"), "a tabindex was added to the box"
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


@pytest.mark.parametrize("theme", THEMES)
def test_every_theme_rings_the_scoreboard_stop(mock_server, pw_browser, theme):
    """The ring holds 3:1 on the pane in all six themes (923x1280). The
    theme is applied as the root data-theme themes.css keys off; hextech is
    the base :root (no theme block)."""
    ctx, page, errors = _new_page(pw_browser, mock_server, (923, 1280))
    try:
        _load_first_match(page, mock_server)
        page.evaluate(f"document.documentElement.dataset.theme = '{theme}'")
        page.add_style_tag(content="*,*::before,*::after{transition:none!important;animation:none!important}")
        assert page.evaluate("document.documentElement.dataset.theme") == theme
        assert _tab_to_wrap(page), "the Tab walk never reached the scoreboard box"
        ring = page.evaluate(_RING)
        _check_ring(ring)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
