"""The Settings mock-data checkbox shows the SESSION's mock state.

S144-U-941 (s144 uiux cycle 879). main.js's boot IIFE turns mock rendering
on (body[data-ui-mock]="1") from either the stored rc-ui-mock flag or a
?ui_mock=1 URL param, the param being session-only and never stored.
web/js/panels/dev.js wired #set-ui-mock from the stored flag alone, so
measured before this slice in headless Chromium on ?ui_mock=1#settings with
nothing stored: every panel rendered its mock fixture while the box beside
"Dev UI mock data (panels render fixtures when no live game)" read
UNCHECKED, and a check was a visible no-op. The theme picker beside it
already shows the session theme for a ?theme= override (dev.js, the
DISPLAY theme block) - this box now follows the same precedent: it shows
the session state, a change applies live and persists.

Pinned here: URL-forced mock reads checked (with nothing stored and with a
stored "0"), the reflection writes nothing, an uncheck turns the session's
mock rendering off and stores "0", the two no-URL cases are unchanged, and
the tooltip names the session-only override.
"""

from tests.snapshot_panels.conftest import _WS_STUB

_STATE = (
    "(() => ({"
    " checked: document.getElementById('set-ui-mock').checked,"
    " body: document.body.dataset.uiMock || '',"
    " stored: localStorage.getItem('rc-ui-mock') }))()"
)


def _seed(value):
    """Init script storing rc-ui-mock ONCE per tab (None = leave unset)."""
    if value is None:
        return None
    return (
        "(function () { try {"
        " if (!window.sessionStorage.getItem('s144u941-seeded')) {"
        f" window.localStorage.setItem('rc-ui-mock', '{value}');"
        " window.sessionStorage.setItem('s144u941-seeded', '1'); }"
        " } catch (e) {} })();"
    )


def _open(pw_browser, mock_server, query: str, stored):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920}
    )
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    seed = _seed(stored)
    if seed:
        page.add_init_script(seed)
    errors: list = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(
        mock_server.url + "/" + query + "#settings",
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
    return ctx, page, errors


def test_url_mock_with_nothing_stored_reads_checked(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, "?ui_mock=1", None)
    try:
        st = page.evaluate(_STATE)
        assert st["body"] == "1", "premise: ?ui_mock=1 turned mock rendering on"
        assert st["checked"] is True, st
        assert st["stored"] is None, "reflecting the session must not store it"
        assert errors == [], errors
    finally:
        ctx.close()


def test_url_mock_beats_a_stored_off_for_the_session(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, "?ui_mock=1", "0")
    try:
        st = page.evaluate(_STATE)
        assert st == {"checked": True, "body": "1", "stored": "0"}, st
        assert errors == [], errors
    finally:
        ctx.close()


def test_unchecking_url_mock_turns_it_off_live_and_stores_off(
    mock_server, pw_browser
):
    ctx, page, errors = _open(pw_browser, mock_server, "?ui_mock=1", None)
    try:
        page.locator("#set-ui-mock").uncheck()
        assert page.evaluate(_STATE) == {
            "checked": False, "body": "", "stored": "0"}
        page.locator("#set-ui-mock").check()
        assert page.evaluate(_STATE) == {
            "checked": True, "body": "1", "stored": "1"}
        assert errors == [], errors
    finally:
        ctx.close()


def test_no_url_flag_stored_on_reads_checked(mock_server, pw_browser):
    """Positive control: the stored-flag path is unchanged."""
    ctx, page, errors = _open(pw_browser, mock_server, "", "1")
    try:
        assert page.evaluate(_STATE) == {
            "checked": True, "body": "1", "stored": "1"}
        assert errors == [], errors
    finally:
        ctx.close()


def test_no_url_flag_nothing_stored_reads_unchecked(mock_server, pw_browser):
    """Negative control: no flag anywhere stays off and unchecked."""
    ctx, page, errors = _open(pw_browser, mock_server, "", None)
    try:
        assert page.evaluate(_STATE) == {
            "checked": False, "body": "", "stored": None}
        assert errors == [], errors
    finally:
        ctx.close()


def test_the_tooltip_names_the_session_only_url_override(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, "", None)
    try:
        tt = page.evaluate(
            "document.getElementById('set-ui-mock')"
            ".closest('.settings-row').getAttribute('data-tt')"
        )
        assert "?ui_mock=1" in tt, tt
        assert "session only" in tt, tt
        assert errors == [], errors
    finally:
        ctx.close()
