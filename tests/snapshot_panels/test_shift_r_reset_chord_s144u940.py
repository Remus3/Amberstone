"""Shift+R is the footer chip's reset, on the bare Shift+R chord only.

S144-U-940 (s144 uiux cycle 878). The keybind toast lists "Shift+R reset saved
prefs" and the footer prefs chip says "click to reset saved prefs". Measured
before this slice in headless Chromium on ?ui_mock=1#home, with rc-zen "1",
rc-header-lock "probe" and rc-ui-mock "1" stored:

- Ctrl+Shift+R (the browser's hard reload, the capture recipes' "hard-reload
  to bypass the service worker"), Alt+Shift+R (the overlay's reset-layout
  binding, web/js/lib/overlay_hotkeys.js) and Meta+Shift+R each ran the
  main.js Shift+R branch: rc-zen and rc-header-lock were wiped and the page
  reloaded. Every other letter shortcut there (A, F, Z, H, ?) skips a press
  that carries Ctrl, Meta or Alt; Shift+R did not.
- A bare Shift+R cleared rc-zen and rc-header-lock but left rc-ui-mock at
  "1", so the reload painted the "ui-mock:on" chip straight back - the chip
  click under the same label clears all three (S144-U-938).

Pinned here: a modified chord leaves every preference and the page alone; the
bare chord clears the chip's whole set and the chip is gone after the reload.
"""
import pytest

from tests.snapshot_panels.test_focus_ring_token_sites import VIEWPORTS, _new_page

VP = VIEWPORTS[0]

# rc-zen-default-v2 is the one-time zen migration marker: without it the boot
# IIFE wipes rc-zen itself and the zen read below would be vacuous.
_SEED = """
() => {
  localStorage.setItem('rc-zen-default-v2', '1');
  localStorage.setItem('rc-zen', '1');
  localStorage.setItem('rc-header-lock', 'probe');
  localStorage.setItem('rc-ui-mock', '1');
  window.__s144u940 = 'same-document';
  return true;
}
"""

# Dispatched on the focused element (the body here) so it bubbles to the
# document handler exactly as a real press does. The preference read is in
# the same task as the dispatch, so it cannot race the reload the handler
# starts.
_PRESS = """
(mods) => {
  const t = document.activeElement || document.body;
  t.dispatchEvent(new KeyboardEvent('keydown', {
    key: 'R', code: 'KeyR', shiftKey: true, bubbles: true, cancelable: true,
    ctrlKey: mods.includes('Control'), altKey: mods.includes('Alt'),
    metaKey: mods.includes('Meta'),
  }));
  return {
    zen: localStorage.getItem('rc-zen'),
    lock: localStorage.getItem('rc-header-lock'),
    mock: localStorage.getItem('rc-ui-mock'),
  };
}
"""

_KEPT = {"zen": "1", "lock": "probe", "mock": "1"}
_CLEARED = {"zen": None, "lock": None, "mock": None}


def _open(pw_browser, mock_server):
    ctx, page, errors = _new_page(pw_browser, mock_server, VP)
    page.goto(mock_server.url + "/?ui_mock=1#home",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function("() => document.body.dataset.view === 'home'",
                           timeout=10_000)
    assert page.evaluate(_SEED) is True
    return ctx, page, errors


@pytest.mark.parametrize("mod", ["Control", "Alt", "Meta"])
def test_a_modified_shift_r_chord_keeps_every_pref_and_the_page(
    mock_server, pw_browser, mod
):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        navs: list[str] = []
        page.on("framenavigated",
                lambda f: navs.append(f.url) if f == page.main_frame else None)
        after = page.evaluate(_PRESS, [mod])
        assert after == _KEPT, f"{mod}+Shift+R wiped saved prefs: {after}"
        page.wait_for_timeout(800)
        assert navs == [], f"{mod}+Shift+R reloaded the page: {navs}"
        assert page.evaluate("() => window.__s144u940") == "same-document"
        assert errors == [], errors
    finally:
        ctx.close()


def test_the_bare_dispatched_chord_still_resets_positive_control(
    mock_server, pw_browser
):
    """The same synthetic dispatch with no modifier reaches the handler, so a
    kept preference above is the guard's doing, not a missed event."""
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        with page.expect_navigation(timeout=15_000):
            after = page.evaluate(_PRESS, [])
        assert after == _CLEARED, f"bare Shift+R left prefs: {after}"
    finally:
        ctx.close()


def test_bare_shift_r_clears_the_chip_reset_set_and_the_chip(
    mock_server, pw_browser
):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        # The chip is up before the press: the flag it shows is stored, and
        # rc:prefs-changed (S144-U-938) repaints it from storage.
        page.evaluate("() => document.dispatchEvent("
                      "new CustomEvent('rc:prefs-changed'))")
        assert page.evaluate(
            "() => (document.querySelector('footer .prefs-chip') || {})"
            ".textContent || null") == "ui-mock:on"
        page.locator("body").focus()
        with page.expect_navigation(timeout=15_000):
            page.keyboard.press("Shift+R")
        page.wait_for_function("() => document.body.dataset.view === 'home'",
                               timeout=10_000)
        got = page.evaluate(
            "() => ({zen: localStorage.getItem('rc-zen'),"
            " lock: localStorage.getItem('rc-header-lock'),"
            " mock: localStorage.getItem('rc-ui-mock'),"
            " chip: !!document.querySelector('footer .prefs-chip'),"
            " bodyZen: document.body.dataset.zen || ''})")
        assert got == {**_CLEARED, "chip": False, "bodyZen": ""}, got
        assert errors == [], errors
    finally:
        ctx.close()
