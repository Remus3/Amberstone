"""The footer prefs chip follows the Settings dev mock-data toggle.

S144-U-938 (s144 uiux cycle 876). The footer prefs chip (main.js
`_refreshPrefsChip`) shows "ui-mock:on" while the stored rc-ui-mock flag is
"1"; its own comment says it is "recomputed from live state on each call so
a toggle updates the chip immediately". Measured before this slice in
headless Chromium on ?ui_mock=1#settings:

- checking #set-ui-mock (web/js/panels/dev.js) stored "1" but painted no
  chip until a reload or a Z press, because nothing called the refresh;
- unchecking it stored "0" and the chip kept reading "ui-mock:on";
- a click on the chip ("click to reset saved prefs") cleared rc-zen and
  rc-header-lock and reloaded, but left rc-ui-mock at "1", so the chip came
  straight back reading the one flag it promised to reset;
- a toggle made in a second window of the origin (rc-shell keeps the
  companion and the overlay open together) left this window's chip stale.

Pinned here: the chip follows a toggle in the same window and in another
window, and a chip click clears the flag it shows.
"""

from tests.snapshot_panels.conftest import _WS_STUB

# Seed rc-ui-mock="1" ONCE per tab: an init script re-runs on every
# navigation, so an unguarded seed would re-store the flag after the
# chip-click reload and hide the defect this file pins.
_SEED_ONCE = (
    "(function () { try {"
    " if (!window.sessionStorage.getItem('s144u938-seeded')) {"
    " window.localStorage.setItem('rc-ui-mock', '1');"
    " window.sessionStorage.setItem('s144u938-seeded', '1'); }"
    " } catch (e) {} })();"
)

_CHIP_TEXT = (
    "(() => { const c = document.querySelector('footer .prefs-chip');"
    " return c ? c.textContent : null; })()"
)


def _open(ctx, mock_server, seed: bool):
    """Open one page of `ctx` on the Settings view and wait for its cards."""
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    if seed:
        page.add_init_script(_SEED_ONCE)
    errors: list = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    # S144-U-941: no ?ui_mock=1 here. The box now shows the SESSION's mock
    # state, so under the URL flag it reads checked whatever is stored and a
    # check is a no-op; these cases pin the STORED flag the chip shows.
    page.goto(
        mock_server.url + "/#settings",
        wait_until="domcontentloaded",
        timeout=15_000,
    )
    page.wait_for_function(
        "document.body.dataset.view === 'settings' && "
        "document.querySelector('#view-settings #set-ui-mock') !== null",
        timeout=10_000,
    )
    # dev.js wires the Settings controls on the first Settings show.
    page.wait_for_timeout(300)
    return page, errors


def _context(pw_browser, mock_server):
    mock_server._store["data"] = {}
    return pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920}
    )


def test_checking_the_mock_toggle_paints_the_chip(mock_server, pw_browser):
    """A check stores "1" and the chip appears at once, no reload."""
    ctx = _context(pw_browser, mock_server)
    try:
        page, errors = _open(ctx, mock_server, seed=False)
        assert page.evaluate(_CHIP_TEXT) is None, "premise: no chip unseeded"
        assert page.evaluate("document.getElementById('set-ui-mock').checked") is False
        page.locator("#set-ui-mock").check()
        assert page.evaluate("localStorage.getItem('rc-ui-mock')") == "1"
        page.wait_for_function(
            "document.querySelector('footer .prefs-chip') !== null", timeout=3_000
        )
        assert page.evaluate(_CHIP_TEXT) == "ui-mock:on"
        assert errors == [], errors
    finally:
        ctx.close()


def test_unchecking_the_mock_toggle_removes_the_chip(mock_server, pw_browser):
    """An uncheck stores "0" and the chip leaves at once, no reload."""
    ctx = _context(pw_browser, mock_server)
    try:
        page, errors = _open(ctx, mock_server, seed=True)
        page.wait_for_selector("footer .prefs-chip", timeout=10_000)
        assert page.evaluate(_CHIP_TEXT) == "ui-mock:on", "premise: seeded chip"
        assert page.evaluate("document.getElementById('set-ui-mock').checked") is True
        page.locator("#set-ui-mock").uncheck()
        assert page.evaluate("localStorage.getItem('rc-ui-mock')") == "0"
        page.wait_for_function(
            "document.querySelector('footer .prefs-chip') === null", timeout=3_000
        )
        assert errors == [], errors
    finally:
        ctx.close()


def test_a_chip_click_resets_the_flag_it_shows(mock_server, pw_browser):
    """The chip's "reset saved prefs" click clears rc-ui-mock too."""
    ctx = _context(pw_browser, mock_server)
    try:
        page, errors = _open(ctx, mock_server, seed=True)
        page.wait_for_selector("footer .prefs-chip", timeout=10_000)
        with page.expect_navigation(timeout=15_000):
            page.locator("footer .prefs-chip").click()
        page.wait_for_function(
            "document.querySelector('#view-settings #set-ui-mock') !== null",
            timeout=10_000,
        )
        page.wait_for_timeout(300)
        assert page.evaluate(
            "sessionStorage.getItem('s144u938-seeded')"
        ) == "1", "premise: the seed did not re-run on the reload"
        assert page.evaluate("localStorage.getItem('rc-ui-mock')") is None
        assert page.evaluate(_CHIP_TEXT) is None
        assert errors == [], errors
    finally:
        ctx.close()


def test_a_toggle_in_another_window_updates_this_chip(mock_server, pw_browser):
    """A second window of the origin flips the flag; this chip follows."""
    ctx = _context(pw_browser, mock_server)
    try:
        watcher, errors_a = _open(ctx, mock_server, seed=False)
        assert watcher.evaluate(_CHIP_TEXT) is None, "premise: no chip"
        other, errors_b = _open(ctx, mock_server, seed=False)
        other.locator("#set-ui-mock").check()
        watcher.wait_for_function(
            "document.querySelector('footer .prefs-chip') !== null", timeout=3_000
        )
        assert watcher.evaluate(_CHIP_TEXT) == "ui-mock:on"
        other.locator("#set-ui-mock").uncheck()
        watcher.wait_for_function(
            "document.querySelector('footer .prefs-chip') === null", timeout=3_000
        )
        assert errors_a == [] and errors_b == [], (errors_a, errors_b)
    finally:
        ctx.close()
