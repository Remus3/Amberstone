"""S144-U-932: a reloaded plain-browser overlay paints at the opacity its
slider shows.

The #ovset-opacity slider (panels/overlay_ds_controls.js) reads the stored
overlayOpacity from the rc_overlay_settings mirror, and overlay.css dims
body[data-shell="overlay"] by var(--rc-overlay-opacity, 1). Before this fix
only writeOverlaySettings set that var, so after a reload the slider read 50
percent while the page painted at full opacity until the operator touched the
slider again. Inside the rc-shell the Electron window opacity is the authority
(rc-shell main.js applyOverlayOpacity), so with the bridge present the page
must stay at 1 (no double dim).

Drive path: /?ui_mock=1&mode=sr&overlay=1&panelset=build (the build set
reveals the w-ovds settings strip that holds the slider), with the mirror
seeded by an init script before any page script runs.
"""
import json

import pytest

_QUERY = "/?ui_mock=1&mode=sr&overlay=1&panelset=build"


def _open(pw_browser, mock_server, *, stored=None, bridge=False):
    from tests.snapshot_panels.conftest import _WS_STUB

    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 1080}
    )
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    if stored is not None:
        page.add_init_script(
            "try { localStorage.setItem('rc_overlay_settings', "
            + json.dumps(json.dumps(stored))
            + "); } catch (e) {}"
        )
    if bridge:
        # A minimal rc-shell bridge: the shell answers with the same opacity.
        page.add_init_script(
            "window.rcShell = { getOverlaySettings: () => Promise.resolve("
            + json.dumps({"overlayOpacity": (stored or {}).get("overlayOpacity", 1)})
            + ") };"
        )
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + _QUERY, wait_until="domcontentloaded",
              timeout=15_000)
    page.wait_for_function(
        "document.querySelector('#am-sub') && "
        "document.querySelector('#am-sub').dataset.amState === 'live'",
        timeout=10_000,
    )
    return ctx, page, errors


def _body_opacity(page):
    return page.evaluate("() => getComputedStyle(document.body).opacity")


def test_stored_opacity_paints_at_boot_and_matches_the_slider(mock_server, pw_browser):
    ctx, page, errors = _open(
        pw_browser, mock_server, stored={"overlayOpacity": 0.5, "activeRevertSec": 20}
    )
    try:
        page.wait_for_selector("#ovset-opacity", state="attached", timeout=10_000)
        slider = page.eval_on_selector("#ovset-opacity", "el => el.value")
        assert slider == "50", f"slider reads {slider!r}, want '50'"
        assert _body_opacity(page) == "0.5", (
            "the page must paint at the stored opacity the slider shows, "
            f"got body opacity {_body_opacity(page)!r}"
        )
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


def test_no_stored_setting_paints_opaque(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        assert _body_opacity(page) == "1"
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


@pytest.mark.parametrize(
    ("raw", "want"),
    [("abc", "1"), (0.1, "0.3"), (2, "1"), (None, "1")],
)
def test_stored_value_is_clamped_like_the_slider(mock_server, pw_browser, raw, want):
    ctx, page, errors = _open(
        pw_browser, mock_server, stored={"overlayOpacity": raw}
    )
    try:
        assert _body_opacity(page) == want, (
            f"stored {raw!r} -> body opacity {_body_opacity(page)!r}, want {want!r}"
        )
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


def test_shell_bridge_keeps_the_page_opaque(mock_server, pw_browser):
    """Inside the rc-shell the window opacity already dims: no page-side dim."""
    ctx, page, errors = _open(
        pw_browser, mock_server, stored={"overlayOpacity": 0.5}, bridge=True
    )
    try:
        assert _body_opacity(page) == "1"
        var = page.evaluate(
            "() => document.body.style.getPropertyValue('--rc-overlay-opacity')"
        )
        assert var == "", f"--rc-overlay-opacity set under the shell bridge: {var!r}"
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
