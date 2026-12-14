"""
tests/snapshot_panels/test_panel_snapshots.py
Phase 3.3: Playwright panel snapshot tests.

6 fixture states x 4 game panels = 24 screenshots per run.
Screenshots written to tests/snapshot_panels/screenshots/ (gitignored).
Tests pass when:
  - All 4 panels are visible in the DOM.
  - Game-mode fixtures produce non-placeholder #rn-action text.
  - No unhandled JS errors.

Adversarial fixtures (`adv_*`) probe degraded-input handling:
the panels must still mount and the page must not throw, even when
`coach` is missing entirely, all fields are null, or values are
out of range.

Run locally:
    pytest tests/snapshot_panels/ -v
Regenerate screenshots:
    pytest tests/snapshot_panels/ -v  (screenshots overwrite automatically)
"""
import pytest
from pathlib import Path

SCREENSHOTS = Path(__file__).parent / "screenshots"
FIXTURES = ["lobby", "sr", "aram", "arena", "brawl", "tft"]
ADV_FIXTURES = [
    "adv_no_coach",
    "adv_null_fields",
    "adv_empty_strings",
    "adv_out_of_range",
]
# S144-U-264: the never-rendered Map State shell (#minimap) is retired
# (test_minimap_panel_shell_retired.py), so it has no node to capture.
# S144-U-265: so is the never-rendered NEXT panel
# (test_next_panel_retired.py).
GAME_PANELS = ["right-now", "item-build"]
# S144-U-660: fixtures that are a live game with no :2999 feed (the real
# standalone TFT row), where B4 forbids a coach imperative on the page.
_B4_LIVE = {"tft"}


@pytest.mark.parametrize("fixture_name", FIXTURES)
def test_panels(fixture_name, mock_server, pw_browser):
    """Load dashboard with a fixture state; screenshot every game panel."""
    mock_server.set_fixture(fixture_name)

    from tests.snapshot_panels.conftest import _WS_STUB
    ctx = pw_browser.new_context(ignore_https_errors=True)
    page = ctx.new_page()
    # Prevent the dashboard WS from connecting to the real supervisor on :8891.
    # Live WS messages override the fixture and cause non-deterministic failures.
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))

    try:
        # /#last-match forces the view router to show the game panels at boot
        # (without it, the router starts in "home" view -> main hidden).
        # domcontentloaded fires after all ES modules execute, so the view
        # router has already applied by the time Playwright resumes.
        #
        # s219 NOTE: `last-match` is now the Post Game Review view, which
        # hides `main` via CSS. To keep this test's legacy "show main
        # panels" contract working, we inject a stylesheet override below
        # that nullifies the s219 hide rule for this URL only. This test
        # is specifically scoped to the legacy in-game panels (#right-now,
        # #item-build) which live in main - the new
        # Post Game Review section has its own panel-snapshot coverage in
        # a separate test if needed.
        url = mock_server.url + "/#last-match"
        page.goto(url, wait_until="domcontentloaded", timeout=15_000)
        # S144-U-660: a live-game fixture (the real TFT row) moves the router
        # to active-match, so the same override covers that view too.
        page.add_style_tag(content="""
          body[data-view="last-match"] .coaching-grid { display: block !important; }
          body[data-view="last-match"] #view-last-match { display: none !important; }
          body[data-view="active-match"] .coaching-grid { display: block !important; }
          body[data-view="active-match"] #view-active-match { display: none !important; }
        """)

        # For game fixtures, wait until #rn-action shows coaching text (not "-").
        # SSE delivers health+state immediately; typical latency < 200 ms.
        # For lobby the action stays "-"; just let the event loop settle.
        # S144-U-660: tft.json is the served standalone-client row (LCU
        # InProgress, no :2999 feed), a LIVE game, so B4 keeps #rn-action at
        # "-" (its action is null as served, and the client gate blanks it
        # anyway). Wait for the envelope to land instead: body[data-mode]
        # and the Item Build strip's first render.
        if fixture_name in _B4_LIVE:
            page.wait_for_function(
                f"document.body.dataset.mode === '{fixture_name}'"
                " && document.getElementById('ib-owned')?.dataset.tilesSig"
                " !== undefined",
                timeout=8_000,
            )
        elif fixture_name != "lobby":
            page.wait_for_function(
                "(document.querySelector('#rn-action')?.textContent?.trim() || '') !== '-'",
                timeout=8_000,
            )
        else:
            page.wait_for_timeout(800)

        SCREENSHOTS.mkdir(exist_ok=True)
        for panel_id in GAME_PANELS:
            el = page.locator(f"#{panel_id}")
            assert el.is_visible(), (
                f"#{panel_id} not visible (fixture={fixture_name})"
            )
            el.screenshot(path=str(SCREENSHOTS / f"{panel_id}_{fixture_name}.png"))

        # Game fixtures: verify meaningful coaching content rendered; a
        # live no-feed fixture shows no coach imperative (B4).
        if fixture_name in _B4_LIVE:
            action = page.locator("#rn-action").inner_text()
            assert action.strip() == "-", (
                f"live-game imperative painted (fixture={fixture_name}): "
                f"{action!r}"
            )
        elif fixture_name != "lobby":
            action = page.locator("#rn-action").inner_text()
            assert action.strip() and action.strip() != "-", (
                f"#rn-action placeholder not replaced (fixture={fixture_name})"
            )

    finally:
        page.close()
        ctx.close()

    # Surface unhandled JS errors (first 3 for brevity).
    assert not errors, f"JS errors [{fixture_name}]: {errors[:3]}"


@pytest.mark.parametrize("fixture_name", ADV_FIXTURES)
def test_adversarial(fixture_name, mock_server, pw_browser):
    """Degraded-input fixtures: renderer must mount panels and not throw.

    These fixtures intentionally violate the happy-path contract:
      - `adv_no_coach`: coach field absent (state.coach is undefined)
      - `adv_null_fields`: coach exists but every field is null
      - `adv_empty_strings`: every string is ""
      - `adv_out_of_range`: negative gold/cs/game_time_s, hp_pct=250,
        level=99, malformed kda

    We do NOT wait for #rn-action to leave the placeholder - by design
    these fixtures may never produce coaching text. We only assert
    that the four panel DOM nodes exist and no unhandled JS errors fire.
    """
    mock_server.set_fixture(fixture_name)

    from tests.snapshot_panels.conftest import _WS_STUB
    ctx = pw_browser.new_context(ignore_https_errors=True)
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))

    try:
        url = mock_server.url + "/#last-match"
        page.goto(url, wait_until="domcontentloaded", timeout=15_000)
        # s219: same override as test_panels - `last-match` is now Post
        # Game Review; the legacy "show main panels" contract this test
        # relies on requires nullifying the s219 hide rules.
        page.add_style_tag(content="""
          body[data-view="last-match"] .coaching-grid { display: block !important; }
          body[data-view="last-match"] #view-last-match { display: none !important; }
        """)
        # Give SSE + initial render a moment to settle. No content guarantee.
        page.wait_for_timeout(1500)

        for panel_id in GAME_PANELS:
            el = page.locator(f"#{panel_id}")
            assert el.count() > 0, (
                f"#{panel_id} missing from DOM (fixture={fixture_name})"
            )
    finally:
        page.close()
        ctx.close()

    assert not errors, f"JS errors [{fixture_name}]: {errors[:3]}"


@pytest.mark.parametrize("fixture_name", ["arena", "aram"])
def test_augment_reco_panel(fixture_name, mock_server, pw_browser):
    """CLAUDE #88 foregrounding: the in-game augment-recommendation block
    must render prominently (not just the #augments-pill tooltip) when the
    coach payload carries aug_reco.

    The arena + aram fixtures now ship a populated aug_reco list with
    augment_select=true, so #ib-aug-reco-block must be visible, surface
    the top pick name, and render at least one ranked row. Other game
    fixtures (sr/tft/brawl) have no aug_reco - covered implicitly by
    test_panels which would catch a JS error if the renderer mishandled
    their absent field.
    """
    mock_server.set_fixture(fixture_name)

    from tests.snapshot_panels.conftest import _WS_STUB
    ctx = pw_browser.new_context(ignore_https_errors=True)
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))

    try:
        # s189-S4: the block lives in the Active Match MAP pane; it used to
        # sit in the top-level <main>, which every view hides, and this test
        # forced <main> visible to see it.
        url = mock_server.url + "/#active-match"
        page.goto(url, wait_until="domcontentloaded", timeout=15_000)
        # Wait for the recommender block to un-hide (renderAugmentReco
        # flips [hidden] off once it sees a non-empty aug_reco).
        page.wait_for_function(
            "!document.querySelector('#ib-aug-reco-block')?.hidden",
            timeout=8_000,
        )

        block = page.locator("#ib-aug-reco-block")
        assert block.is_visible(), (
            f"#ib-aug-reco-block not visible (fixture={fixture_name})"
        )

        # Top pick headline must carry the recommended augment name.
        top = page.locator("#ib-aug-reco-top").inner_text()
        fixture = mock_server._store["data"]["coach"]
        expected_top = fixture["aug_reco_top"]
        assert expected_top in top, (
            f"top pick {expected_top!r} not in #ib-aug-reco-top "
            f"{top!r} (fixture={fixture_name})"
        )

        # At least one ranked row, and the #1 row flagged is-top.
        rows = page.locator("#ib-aug-reco-list .ar-row")
        assert rows.count() >= 1, (
            f"no .ar-row rendered (fixture={fixture_name})"
        )
        assert page.locator("#ib-aug-reco-list .ar-row.is-top").count() == 1, (
            f"exactly one .is-top row expected (fixture={fixture_name})"
        )

        # Active-state emphasis (augment_select=true in both fixtures).
        assert "is-active" in (block.get_attribute("class") or ""), (
            f"is-active class missing with augment_select=true "
            f"(fixture={fixture_name})"
        )

        SCREENSHOTS.mkdir(exist_ok=True)
        block.screenshot(
            path=str(SCREENSHOTS / f"aug-reco_{fixture_name}.png")
        )
    finally:
        page.close()
        ctx.close()

    assert not errors, f"JS errors [{fixture_name}]: {errors[:3]}"


def test_mode_transition(mock_server, pw_browser):
    """Hot-swap the SSE fixture across modes; renderer must not leak DOM state.

    Sequence: lobby -> sr -> aram -> tft -> lobby.
    Each step reloads the page so the fresh fixture is fetched. We assert
    `body[data-mode]` matches the new mode_key on each step, and no JS
    errors fire during any transition.
    """
    from tests.snapshot_panels.conftest import _WS_STUB
    ctx = pw_browser.new_context(ignore_https_errors=True)
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))

    sequence = ["lobby", "sr", "aram", "tft", "lobby"]
    # web/js/lib/state.js seeds `export const state` with mode "client".
    # main.js setMode stamps body[data-mode] on its FIRST call even when the
    # tag agrees with that seed (the `_modeStamped` flag). But only onHealth
    # ever calls setMode("client"): onState calls it for game modes only.
    # With the WebSocket stubbed, health arrives here only through the HTTP
    # fallback poll, which waits until frames have been stale for 4 s. So a
    # lobby fixture (mode_key "client") normally still reads None at the
    # 1 s read below; "client" is accepted too.
    # Game modes always stamp a definite attribute value.
    game_modes = {"sr", "aram", "tft"}

    try:
        for step, fixture_name in enumerate(sequence):
            mock_server.set_fixture(fixture_name)
            url = mock_server.url + "/#last-match"
            if step == 0:
                page.goto(url, wait_until="domcontentloaded", timeout=15_000)
            else:
                page.reload(wait_until="domcontentloaded", timeout=15_000)
            page.wait_for_timeout(1000)

            actual = page.evaluate(
                "() => document.body.getAttribute('data-mode')"
            )
            if fixture_name in game_modes:
                assert actual == fixture_name, (
                    f"step {step} fixture={fixture_name}: "
                    f"body[data-mode]={actual!r} expected {fixture_name!r}"
                )
            else:
                # Lobby - no setMode("client") has run yet at the 1 s
                # read (it comes only from onHealth via the slow fallback
                # poll), so None is the usual value; "client" is OK too.
                assert actual in (None, "client"), (
                    f"step {step} fixture={fixture_name}: "
                    f"body[data-mode]={actual!r} expected None or 'client'"
                )
    finally:
        page.close()
        ctx.close()

    assert not errors, f"JS errors during transition: {errors[:3]}"
