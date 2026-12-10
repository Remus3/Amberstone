"""RM-2103: the overlay layout menu "Done" must not leave focus on a hidden button.

tests/snapshot_panels/test_overlay_menu_done_blur_rm2103.py

web/js/lib/overlay_layout.js `_setMenu(false)` only toggled `ovx-menu-open`, which
hides the menu (display:none, web/css/overlay.css). A pointer click on "Done (back
to play)" focuses that button, so after the close document.activeElement stayed on
a display:none element until the browser's focus fixup at a later frame; a Space
landing in that window went to the hidden button. This is the same defect class
the header view menu fixed in main.js `_viewMenuClose` (RM-1555 / RM-1321).

The launcher is a plain div (not focusable), so there is no opener to hand focus
to: the close drops focus that sat inside the menu and leaves focus elsewhere
alone (it must never steal it).

Reading document.activeElement in the SAME task as the click is the point: the
browser fixup that would hide the defect has not run yet.
"""
from tests.snapshot_panels.test_overlay_launcher_menu import (
    _MENU_READY,
    _TAP_LAUNCHER,
    _open_menu,
)

_DONE_THEN_READ = """
() => {
  const done = document.querySelector('#ovx-launcher-menu .ovx-menu-done');
  if (!done) return null;
  done.focus();
  const before = document.activeElement === done;
  done.click();
  const ae = document.activeElement;
  const menu = document.querySelector('#ovx-launcher-menu');
  return {
    focused_before: before,
    open_after: menu.classList.contains('ovx-menu-open'),
    in_menu: !!(ae && menu.contains(ae)),
    tag: ae ? ae.tagName : '',
  };
}
"""

_CLOSE_OUTSIDE_FOCUS = """
() => {
  const probe = document.createElement('button');
  probe.id = 'rm2103-probe';
  probe.textContent = 'x';
  document.body.appendChild(probe);
  probe.focus();
  // close the menu with focus OUTSIDE it: a plain launcher tap.
  const el = document.querySelector('#w-launcher');
  const o = { clientX: 30, clientY: 30, pointerId: 1, bubbles: true, cancelable: true };
  el.dispatchEvent(new PointerEvent('pointerdown', o));
  el.dispatchEvent(new PointerEvent('pointerup', o));
  return {
    open_after: document.querySelector('#ovx-launcher-menu').classList.contains('ovx-menu-open'),
    kept: document.activeElement === probe,
  };
}
"""


def test_done_click_drops_focus_from_the_hidden_menu(mock_server, pw_browser):
    ctx, page, errors = _open_menu(pw_browser, mock_server)
    try:
        got = page.evaluate(_DONE_THEN_READ)
        assert got is not None, "Done button must render in the open menu"
        assert got["focused_before"], f"non-vacuous: Done held focus first: {got}"
        assert not got["open_after"], f"Done must close the menu: {got}"
        assert not got["in_menu"], (
            "focus stayed inside the now display:none menu after Done "
            f"(RM-2103): {got}"
        )
        assert not errors, f"overlay page errors: {errors}"
    finally:
        ctx.close()


def test_closing_with_focus_outside_the_menu_does_not_move_it(mock_server, pw_browser):
    ctx, page, errors = _open_menu(pw_browser, mock_server)
    try:
        got = page.evaluate(_CLOSE_OUTSIDE_FOCUS)
        assert not got["open_after"], f"the launcher tap must close the menu: {got}"
        assert got["kept"], f"closing the menu stole focus from outside it: {got}"
        assert not errors, f"overlay page errors: {errors}"
    finally:
        ctx.close()


def test_menu_still_reopens_after_done(mock_server, pw_browser):
    ctx, page, errors = _open_menu(pw_browser, mock_server)
    try:
        assert page.evaluate(_DONE_THEN_READ)["open_after"] is False
        assert page.evaluate(_TAP_LAUNCHER) is True
        page.wait_for_function(_MENU_READY, timeout=5_000)
        assert not errors, f"overlay page errors: {errors}"
    finally:
        ctx.close()
