"""Shared-key selects follow the stored value (S144-U-937).

Two Settings selects share a localStorage key with another control:
- #set-pgr-rank-tier shares rc-pgr-rank-tier with the Post Game Review
  inline #lm-rank-select and the overlay DS Settings #ovset-rank-tier
  (web/js/lib/overlay_settings.js writeBenchmarkRankTier), which runs in a
  SECOND window of the same origin inside rc-shell;
- #set-lobby-party-default shares rc-lobby-party-default with the lobby
  Party toggle (web/js/main.js).

Measured in headless Chromium under /?ui_mock=1 before the fix:
web/js/panels/dev.js _settingsRefresh runs on every Settings show but
returns at once after the first, so both selects kept the value read on the
first visit. A tier picked on the PGR page, or in the overlay, left
Settings showing the old tier while the page benchmarked against the new
one; a party default flipped from the lobby left Settings showing the old
one. A stored tier the select has no option for painted a blank select.
The PGR inline select re-synced only on its own data render, so an overlay
pick in another window left it and its tier-average cells stale.

The fix re-reflects both selects on every Settings show and on a native
storage event (other windows), and the PGR page follows the storage event
for its select and its tier-average cells.
"""
import pytest  # noqa: F401  (fixtures come from conftest)

from tests.snapshot_panels.conftest import _WS_STUB

VP = {"width": 1920, "height": 920}


def _ctx(pw_browser):
    return pw_browser.new_context(ignore_https_errors=True, viewport=VP)


def _page(ctx, url, errors):
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(url, wait_until="domcontentloaded", timeout=15_000)
    return page


def _go(page, view):
    page.evaluate("(v) => { location.hash = '#' + v; }", view)
    page.wait_for_function(
        "(v) => document.body.dataset.view === v", arg=view, timeout=10_000,
    )


def _settings(page):
    page.wait_for_function(
        "document.body.dataset.view === 'settings' && "
        "document.querySelector('#panel-visibility-card .pv-cell') !== null",
        timeout=10_000,
    )


def _sel(page, sel):
    return page.evaluate(
        "(s) => { const e = document.querySelector(s);"
        " return e ? {value: e.value, index: e.selectedIndex} : null; }",
        sel,
    )


def _wait_value(page, sel, want, what):
    try:
        page.wait_for_function(
            "([s, w]) => { const e = document.querySelector(s);"
            " return !!e && e.value === w; }",
            arg=[sel, want], timeout=4_000,
        )
    except Exception as exc:
        raise AssertionError(
            f"{what}: {sel} reads {_sel(page, sel)}, want {want!r}"
        ) from exc


def test_settings_rank_tier_follows_a_pgr_pick(mock_server, pw_browser):
    mock_server._store["data"] = {}
    errors: list[str] = []
    ctx = _ctx(pw_browser)
    try:
        page = _page(ctx, mock_server.url + "/?ui_mock=1&mode=sr#settings", errors)
        _settings(page)
        page.select_option("#set-pgr-rank-tier", "gold")
        assert page.evaluate("localStorage.getItem('rc-pgr-rank-tier')") == "gold"
        _go(page, "last-match")
        page.wait_for_selector("#lm-rank-select", state="visible", timeout=10_000)
        # The PGR inline select already follows the Settings pick (its render).
        _wait_value(page, "#lm-rank-select", "gold", "PGR after a Settings pick")
        page.select_option("#lm-rank-select", "diamond")
        _go(page, "settings")
        _wait_value(page, "#set-pgr-rank-tier", "diamond", "Settings after a PGR pick")
    finally:
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


def test_settings_rank_tier_follows_an_overlay_window_pick(mock_server, pw_browser):
    mock_server._store["data"] = {}
    errors: list[str] = []
    ctx = _ctx(pw_browser)
    try:
        page = _page(ctx, mock_server.url + "/?ui_mock=1&mode=sr#settings", errors)
        _settings(page)
        page.select_option("#set-pgr-rank-tier", "gold")
        # A second window of the same origin: the overlay's writer.
        other = _page(ctx, mock_server.url + "/?ui_mock=1#home", errors)
        other.evaluate(
            "async () => { const m = await import('/js/lib/overlay_settings.js');"
            " m.writeBenchmarkRankTier('master'); }"
        )
        _wait_value(page, "#set-pgr-rank-tier", "master",
                    "Settings left open while another window picks a tier")
        # "- off -" from the other window reads off here too.
        other.evaluate(
            "async () => { const m = await import('/js/lib/overlay_settings.js');"
            " m.writeBenchmarkRankTier(''); }"
        )
        _wait_value(page, "#set-pgr-rank-tier", "", "an off pick in another window")
        assert _sel(page, "#set-pgr-rank-tier")["index"] == 0
        other.close()
    finally:
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


def test_pgr_rank_select_and_cells_follow_an_overlay_window_pick(mock_server, pw_browser):
    mock_server._store["data"] = {}
    errors: list[str] = []
    ctx = _ctx(pw_browser)
    try:
        page = _page(ctx, mock_server.url + "/?ui_mock=1&mode=sr#last-match", errors)
        page.wait_for_selector("#lm-rank-select", state="visible", timeout=10_000)
        page.select_option("#lm-rank-select", "iron")
        iron_kda = page.text_content("#lm-rank-kda")
        other = _page(ctx, mock_server.url + "/?ui_mock=1#home", errors)
        other.evaluate(
            "async () => { const m = await import('/js/lib/overlay_settings.js');"
            " m.writeBenchmarkRankTier('challenger'); }"
        )
        _wait_value(page, "#lm-rank-select", "challenger",
                    "PGR left open while another window picks a tier")
        # The tier-average cells repaint for the new tier (SR challenger
        # KDA 4.3 in web/js/panels/last_match.js _RANK_TIER_AVERAGES).
        page.wait_for_function(
            "() => (document.getElementById('lm-rank-kda') || {}).textContent === '4.3'",
            timeout=4_000,
        )
        assert iron_kda != "4.3", iron_kda
        other.close()
    finally:
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


def test_settings_party_default_follows_the_shared_key(mock_server, pw_browser):
    mock_server._store["data"] = {}
    errors: list[str] = []
    ctx = _ctx(pw_browser)
    try:
        page = _page(ctx, mock_server.url + "/?ui_mock=1#settings", errors)
        _settings(page)
        page.select_option("#set-lobby-party-default", "open")
        # Same window: the lobby Party toggle writes the key (main.js), then
        # the operator comes back to Settings.
        _go(page, "home")
        page.evaluate("localStorage.setItem('rc-lobby-party-default', 'closed')")
        _go(page, "settings")
        _wait_value(page, "#set-lobby-party-default", "closed",
                    "Settings after the lobby toggle wrote the key")
        # Another window writes it while Settings stays open.
        other = _page(ctx, mock_server.url + "/?ui_mock=1#home", errors)
        other.evaluate("localStorage.setItem('rc-lobby-party-default', 'open')")
        _wait_value(page, "#set-lobby-party-default", "open",
                    "Settings left open while another window writes the key")
        other.close()
    finally:
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


def test_unknown_stored_tier_reads_off_not_a_blank_select(mock_server, pw_browser):
    mock_server._store["data"] = {}
    errors: list[str] = []
    ctx = _ctx(pw_browser)
    try:
        page = _page(ctx, mock_server.url + "/?ui_mock=1#home", errors)
        page.wait_for_function("document.body.dataset.view === 'home'", timeout=10_000)
        page.evaluate("localStorage.setItem('rc-pgr-rank-tier', 'Gold ')")
        _go(page, "settings")
        _settings(page)
        got = _sel(page, "#set-pgr-rank-tier")
        assert got == {"value": "", "index": 0}, f"blank select: {got}"
    finally:
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
