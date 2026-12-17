"""S144-U-737: one Escape closes the overlay launcher menu, as its Done row does.

tests/snapshot_panels/test_overlay_launcher_menu_escape_s144u737.py

The overlay launcher menu (#ovx-launcher-menu, web/js/lib/overlay_layout.js
_renderMenu) is the overlay's one opened-on-purpose layer: per-panel toggles,
opacity / size sliders, "Reset all panels" and "Done (back to play)". Its
controls are keyboard reachable (S144-U-736 and test_overlay_launcher_menu.py
pin focus across its repaint), but before this pin it registered no Escape
layer, so with focus on a menu control Escape did nothing: the menu stayed
open over the game and the only keyboard way out was to Tab down to Done.
Every other transient overlay layer (the build-order ring, the item card)
closes on Escape through web/js/lib/escape_layers.js.

The contract pinned here, on the real ?overlay=1 page in headless Chromium:
- Escape with focus on a menu control closes the menu (no box), leaves focus
  on no hidden control, and goes back to play exactly as Done does (one
  rcShell overlayAction {"action": "set-passive"}).
- The press is consumed: the page's own Escape chain (main.js: modal, reply
  toast, zen) stands down on it, so one press does one thing.
- Escape with the menu open and focus elsewhere (the body) still closes it.
- With the menu shut the press passes through untouched: no shell action, and
  the page's chain acts on it (zen exits).
- A tap reopens the closed menu with its rows.
"""
from tests.snapshot_panels.test_overlay_launcher_menu import _MENU_READY, _TAP_LAUNCHER
from tests.snapshot_panels.test_overlay_view import _open_overlay

# A stand-in rc-shell bridge that records every overlay action. Installed after
# load, so initOverlayLayout's getWidgetLayout seed path is never taken.
_STUB_SHELL = """
() => {
  window.__ovxActions = [];
  window.rcShell = { overlayAction: (m) => { window.__ovxActions.push(m); } };
  return true;
}
"""

# Whether an Escape keydown was consumed by the time it bubbled to window
# (escape_layers.js listens in the capture phase and calls preventDefault).
_WATCH_ESCAPE = """
() => {
  window.__escPrevented = [];
  window.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') window.__escPrevented.push(e.defaultPrevented);
  });
  return true;
}
"""

_MENU_STATE = """
() => {
  const m = document.querySelector('#ovx-launcher-menu');
  const a = document.activeElement;
  return {
    open: !!m && m.classList.contains('ovx-menu-open'),
    rendered: !!m && m.getClientRects().length > 0,
    focus_in_menu: !!(m && a && m.contains(a)),
    focus_tag: a ? a.tagName : '',
    actions: window.__ovxActions || [],
    prevented: window.__escPrevented || [],
    zen: document.body.dataset.zen || '',
  };
}
"""


def _open_menu(pw_browser, mock_server):
    ctx, page, errors = _open_overlay(pw_browser, mock_server)
    assert page.evaluate(_STUB_SHELL) is True
    assert page.evaluate(_WATCH_ESCAPE) is True
    assert page.evaluate(_TAP_LAUNCHER) is True, "launcher tap dispatched"
    page.wait_for_function(_MENU_READY, timeout=5_000)
    return ctx, page, errors


def test_escape_on_a_menu_control_closes_the_menu_and_goes_back_to_play(
    mock_server, pw_browser,
):
    ctx, page, errors = _open_menu(pw_browser, mock_server)
    try:
        page.locator("#ovx-launcher-menu .ovx-menu-toggle").first.focus()
        # Zen on: if the press were NOT consumed, main.js's bubble-phase chain
        # would also act on it and exit zen (two actions for one press).
        page.evaluate("() => { document.body.dataset.zen = '1'; }")
        before = page.evaluate(_MENU_STATE)
        assert before["open"] and before["rendered"], before
        assert before["focus_in_menu"], f"a menu toggle must hold focus first: {before}"

        page.keyboard.press("Escape")
        page.wait_for_timeout(100)
        after = page.evaluate(_MENU_STATE)
        assert not after["open"], f"Escape left the launcher menu open: {after}"
        assert not after["rendered"], f"the closed menu still has a box: {after}"
        assert not after["focus_in_menu"], (
            f"focus was left on a control of the hidden menu: {after}"
        )
        assert after["actions"] == [{"action": "set-passive"}], (
            "Escape must go back to play exactly as the Done row does "
            f"(one set-passive), got {after['actions']}"
        )
        assert after["prevented"] == [True], (
            f"the Escape that closed the menu must be consumed: {after}"
        )
        assert after["zen"] == "1", (
            f"the same press also ran the page's Escape chain (zen exited): {after}"
        )

        # The closed menu reopens with its rows on the next tap.
        assert page.evaluate(_TAP_LAUNCHER) is True
        page.wait_for_function(_MENU_READY, timeout=5_000)
        assert errors == [], errors
    finally:
        ctx.close()


def test_escape_with_the_menu_open_and_focus_on_the_body_closes_it(
    mock_server, pw_browser,
):
    ctx, page, errors = _open_menu(pw_browser, mock_server)
    try:
        page.evaluate(
            "() => { if (document.activeElement) document.activeElement.blur(); }"
        )
        before = page.evaluate(_MENU_STATE)
        assert before["open"] and before["focus_tag"] == "BODY", before

        page.keyboard.press("Escape")
        page.wait_for_timeout(100)
        after = page.evaluate(_MENU_STATE)
        assert not after["open"] and not after["rendered"], (
            f"Escape left the launcher menu open: {after}"
        )
        assert after["actions"] == [{"action": "set-passive"}], after
        assert after["prevented"] == [True], after
        assert errors == [], errors
    finally:
        ctx.close()


def test_escape_with_the_menu_shut_passes_through(mock_server, pw_browser):
    ctx, page, errors = _open_menu(pw_browser, mock_server)
    try:
        # Close it the pointer way (a second tap), then measure a bare Escape.
        assert page.evaluate(_TAP_LAUNCHER) is True
        page.wait_for_function(
            "!document.querySelector('#ovx-launcher-menu')"
            ".classList.contains('ovx-menu-open')",
            timeout=5_000,
        )
        page.evaluate("() => { document.body.dataset.zen = '1'; }")

        page.keyboard.press("Escape")
        page.wait_for_timeout(100)
        after = page.evaluate(_MENU_STATE)
        assert not after["open"], after
        assert after["actions"] == [], (
            f"a shut menu sent a shell action on Escape: {after['actions']}"
        )
        assert after["zen"] == "", (
            "with the menu shut the page's Escape chain must still act "
            f"(zen should exit): {after}"
        )
        assert errors == [], errors
    finally:
        ctx.close()
