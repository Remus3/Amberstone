"""S144-U-934: a key press in the overlay wakes the idle recede.

THE SIGNAL. web/js/lib/overlay_idle.js stamps body[data-rc-idle="1"] after
about 8 s with no coach-content change and no HUD pointer activity, and
web/css/overlay.css section 6 eases every .ovx-widget to opacity 0.85. The
next content change, a pointer move over a widget or any pointerdown snaps
the HUD back to full.

THE DEFECT. A key press did not count. The launcher menu (overlay_layout.js:
the .ovx-launcher-icon keyboard button, Enter / Space to open, Tab through
its rows, Escape to close) is keyboard operable, and the overlay window only
takes keyboard focus on the operator's explicit ACTIVE intent (rc-shell
effectiveFocusable), so a keydown reaching the page is overlay activity by
definition - the same rule that already makes any pointerdown wake it. A
keyboard-driven session left the whole HUD, the open menu included, receded
to 0.85 mid-interaction.

THE FIX. initOverlayIdle also listens for keydown (document, capture phase,
so no target handler can swallow it) and treats it like a pointerdown;
stop() removes it.

WHAT IS MEASURED, on the real ?overlay=1 page in headless Chromium with the
page's own state stream shut (so no content tick can wake the HUD and make
the test pass by accident): the live handle main.js wired (a repeat
initOverlayIdle returns it) is forced idle, the premise is read (the
attribute is on, a programmatic focus alone does not wake it, a widget's
computed opacity is 0.85), then a REAL key press (page.keyboard) is sent.
  - Enter on the focused launcher icon opens the menu AND wakes the HUD
    (attribute off, widget opacity back to 1);
  - Tab inside the open menu wakes it again after a second forced recede,
    and the quiet window restarts at the press (lastActivityMs moved).
"""
from tests.snapshot_panels.test_overlay_view import _open_overlay

_HANDLE = """
async () => {
  const m = await import('/js/lib/overlay_idle.js');
  const h = m.initOverlayIdle();
  if (!h || typeof h !== 'object') return { ok: false };
  window.__idleH = h;
  return { ok: true, wired: h.wired, attr: m.IDLE_ATTR };
}
"""

# Force the live handle idle: back-date the last activity past the window and
# run one tick, exactly what the 1 s interval does after 8 quiet seconds.
_FORCE_IDLE = """
() => {
  const h = window.__idleH;
  h.state.lastActivityMs = performance.now() - 60000;
  h.tick();
  return document.body.getAttribute('data-rc-idle');
}
"""

_READ = """
() => {
  const w = document.querySelector('#w-launcher');
  const m = document.querySelector('#ovx-launcher-menu');
  const a = document.activeElement;
  return {
    idle: document.body.getAttribute('data-rc-idle'),
    opacity: w ? Number(getComputedStyle(w).opacity) : null,
    menu_open: !!m && m.classList.contains('ovx-menu-open'),
    focus_in_launcher: !!(w && a && w.contains(a)),
    last: window.__idleH.state.lastActivityMs,
    now: performance.now(),
  };
}
"""

# Settled = the 400 ms opacity transition has finished (no animation left on
# the widget) and the computed value is the target.
_SETTLED = (
    "document.querySelector('#w-launcher').getAnimations().length === 0 && "
    "Math.abs(Number(getComputedStyle(document.querySelector('#w-launcher'))"
    ".opacity) - {want}) < 0.0005"
)


def _settle(page, want):
    page.wait_for_function(_SETTLED.replace("{want}", repr(want)), timeout=3_000)


def _open(pw_browser, mock_server):
    ctx, page, errors = _open_overlay(pw_browser, mock_server, quiet_state=True)
    page.wait_for_selector("#w-launcher .ovx-launcher-icon", state="attached",
                           timeout=5_000)
    got = page.evaluate(_HANDLE)
    assert got["ok"], "initOverlayIdle must return the live handle on ?overlay=1"
    assert got["wired"] >= 1, f"the live handle watches no mount: {got!r}"
    assert got["attr"] == "data-rc-idle", got
    # The boot renders (the DS build pane paints about 0.4 s after load, a real
    # content change) bump the handle; wait until nothing has for 2 s, so the
    # forced recede below is not undone by a late boot render.
    page.wait_for_function(
        "performance.now() - window.__idleH.state.lastActivityMs > 2000",
        timeout=10_000)
    return ctx, page, errors


def test_enter_on_the_launcher_wakes_the_receded_hud(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        page.evaluate("document.querySelector('.ovx-launcher-icon').focus()")
        assert page.evaluate(_FORCE_IDLE) == "1"
        _settle(page, 0.85)
        # Premise: focus alone and a tick of the live interval keep it receded,
        # so only the key press below can be what wakes it.
        page.wait_for_timeout(1_300)
        before = page.evaluate(_READ)
        assert before["idle"] == "1", before
        assert before["focus_in_launcher"], before
        assert not before["menu_open"], before

        page.keyboard.press("Enter")
        page.wait_for_function(
            "!document.body.hasAttribute('data-rc-idle')", timeout=2_000)
        _settle(page, 1.0)
        after = page.evaluate(_READ)
        assert after["menu_open"], f"Enter must reach the launcher: {after!r}"
        assert after["idle"] is None, after
        assert after["opacity"] == 1, after
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


def test_tab_inside_the_open_menu_wakes_it_and_restarts_the_window(
        mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        page.evaluate("document.querySelector('.ovx-launcher-icon').focus()")
        page.keyboard.press("Enter")
        page.wait_for_function(
            "document.querySelector('#ovx-launcher-menu.ovx-menu-open "
            ".ovx-menu-row') !== null", timeout=5_000)
        assert page.evaluate(_FORCE_IDLE) == "1"
        _settle(page, 0.85)
        forced = page.evaluate(_READ)
        assert forced["idle"] == "1" and forced["menu_open"], forced
        assert forced["now"] - forced["last"] >= 60_000, forced

        page.keyboard.press("Tab")
        page.wait_for_function(
            "!document.body.hasAttribute('data-rc-idle')", timeout=2_000)
        _settle(page, 1.0)
        after = page.evaluate(_READ)
        assert after["menu_open"], after
        assert after["focus_in_launcher"], (
            f"Tab must move focus within the launcher menu: {after!r}")
        assert after["now"] - after["last"] < 5_000, (
            f"the quiet window must restart at the press: {after!r}")
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
