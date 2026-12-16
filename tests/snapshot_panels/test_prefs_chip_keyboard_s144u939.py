"""The footer prefs chip is a keyboard-reachable control with a full band.

S144-U-939 (s144 uiux cycle 877). The footer prefs chip (main.js
`_refreshPrefsChip`) reads "ui-mock:on" while the stored rc-ui-mock flag is
"1", and a click resets the saved prefs and reloads (S144-U-938). Measured
before this slice in headless Chromium on ?ui_mock=1#home at 1920x920:

- the chip was a bare <span> with an inline cursor:pointer and a click
  listener: no tabindex, no role, no key handler. Tab from #voice-toggle
  skipped it, focus() was a no-op, so its reset was mouse-only;
- its visible box is 24px tall (pinned by test_footer_chip_parity.py) and
  it carried no click band, so it was a 24px target in the 42px footer,
  while every footer button gets the RM-1009 --hit-min `::after` band.

Pinned here: Tab reaches the chip, it shows the footer's 2px --accent
focus ring with all four sides on screen, Enter and Space each run the
reset, and a click at the footer's top and bottom edge over the chip hits
the chip.
"""

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

# Seed rc-ui-mock="1" ONCE per tab: an init script re-runs on every
# navigation, so an unguarded seed would re-store the flag after the
# reset reload and hide whether the key press ran the reset.
_SEED_ONCE = (
    "(function () { try {"
    " if (!window.sessionStorage.getItem('s144u939-seeded')) {"
    " window.localStorage.setItem('rc-ui-mock', '1');"
    " window.sessionStorage.setItem('s144u939-seeded', '1'); }"
    " } catch (e) {} })();"
)

_TOKENS = """
() => {
  const probe = document.createElement('div');
  probe.style.cssText = 'position:absolute;visibility:hidden;'
    + 'height:var(--hit-min);color:var(--accent)';
  document.body.appendChild(probe);
  const cs = getComputedStyle(probe);
  const t = {hit: parseFloat(cs.height), accent: cs.color};
  probe.remove();
  return t;
}
"""


def _open(pw_browser, mock_server):
    """Open ?ui_mock=1#home at the 1920x920 baseline with the chip seeded."""
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920}
    )
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_SEED_ONCE)
    errors: list = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(
        mock_server.url + "/?ui_mock=1#home",
        wait_until="domcontentloaded",
        timeout=15_000,
    )
    page.wait_for_function("document.body.dataset.view === 'home'", timeout=10_000)
    page.wait_for_selector("footer .prefs-chip", timeout=10_000)
    page.evaluate("document.fonts.ready.then(() => true)")
    page.wait_for_timeout(300)
    return ctx, page, errors


def _tab_to_chip(page):
    """Focus #voice-toggle, press Tab once, report where focus landed."""
    page.evaluate("document.getElementById('voice-toggle').focus()")
    page.keyboard.press("Tab")
    return page.evaluate(
        """() => {
          const a = document.activeElement;
          const c = document.querySelector('footer .prefs-chip');
          return {onChip: !!c && a === c,
                  active: a ? (a.id || a.className || a.tagName) : null};
        }"""
    )


def test_tab_reaches_the_chip_and_shows_the_accent_ring(mock_server, pw_browser):
    """Tab from VOICE lands on the chip; the ring is 2px --accent, on screen."""
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        tok = page.evaluate(_TOKENS)
        # premise: the picker between VOICE and the chip is hidden while
        # voice is off, so the next tab stop after VOICE is the chip.
        assert page.evaluate(
            "getComputedStyle(document.getElementById('voice-picker')).display"
        ) == "none", "premise: voice picker hidden"
        where = _tab_to_chip(page)
        assert where["onChip"], f"Tab from VOICE landed on {where['active']!r}"
        ring = page.evaluate(
            """() => {
              const c = document.querySelector('footer .prefs-chip');
              const cs = getComputedStyle(c);
              const r = c.getBoundingClientRect();
              const w = parseFloat(cs.outlineWidth);
              const off = parseFloat(cs.outlineOffset);
              return {visible: c.matches(':focus-visible'),
                      style: cs.outlineStyle, width: w, color: cs.outlineColor,
                      outerTop: r.top - off - w, outerBottom: r.bottom + off + w,
                      vh: window.innerHeight};
            }"""
        )
    finally:
        ctx.close()
    assert ring["visible"], ring
    assert ring["style"] == "solid", f"focus outline style {ring['style']!r}"
    assert ring["width"] >= 2, f"focus outline {ring['width']}px"
    assert ring["color"] == tok["accent"], (
        f"focus ring {ring['color']} is not --accent {tok['accent']}"
    )
    assert ring["outerTop"] >= 0 and ring["outerBottom"] <= ring["vh"], ring
    assert errors == [], errors


@pytest.mark.parametrize("key", ["Enter", " "], ids=["enter", "space"])
def test_a_key_press_on_the_chip_runs_the_reset(mock_server, pw_browser, key):
    """Enter or Space on the focused chip clears rc-ui-mock and reloads."""
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        where = _tab_to_chip(page)
        assert where["onChip"], f"Tab from VOICE landed on {where['active']!r}"
        with page.expect_navigation(timeout=15_000):
            page.keyboard.press(key)
        page.wait_for_function(
            "document.body.dataset.view === 'home'", timeout=10_000
        )
        page.wait_for_timeout(300)
        assert page.evaluate(
            "sessionStorage.getItem('s144u939-seeded')"
        ) == "1", "premise: the seed did not re-run on the reload"
        assert page.evaluate("localStorage.getItem('rc-ui-mock')") is None
        assert page.evaluate("document.querySelector('footer .prefs-chip')") is None
        assert errors == [], errors
    finally:
        ctx.close()


def test_the_chip_click_band_spans_the_footer(mock_server, pw_browser):
    """A click at the footer's top and bottom edge over the chip hits it."""
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        tok = page.evaluate(_TOKENS)
        m = page.evaluate(
            """() => {
              const c = document.querySelector('footer .prefs-chip');
              const f = document.querySelector('footer');
              const r = c.getBoundingClientRect();
              const fr = f.getBoundingClientRect();
              const cx = r.left + r.width / 2;
              const hitAt = y => {
                const h = document.elementFromPoint(cx, y);
                return !!(h && (h === c || c.contains(h)));
              };
              return {h: r.height, w: r.width, footerH: fr.height,
                      hitTop: hitAt(fr.top + 1), hitBottom: hitAt(fr.bottom - 1),
                      cursor: getComputedStyle(c).cursor};
            }"""
        )
    finally:
        ctx.close()
    # the visible chip stays compact (test_footer_chip_parity.py pins it).
    assert m["h"] < tok["hit"], f"premise: chip box {m['h']}px is compact"
    assert m["footerH"] >= tok["hit"] - 0.5, m
    assert m["w"] >= tok["hit"] - 0.5, f"chip {m['w']}px wide < --hit-min"
    assert m["hitTop"] and m["hitBottom"], (
        f"chip band misses the footer edges: top={m['hitTop']} "
        f"bottom={m['hitBottom']}"
    )
    assert m["cursor"] == "pointer", m["cursor"]
    assert errors == [], errors
