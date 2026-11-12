"""
S144-U-359 (s144 uiux) - a focused SHAPER stepper keeps keyboard focus when
the Active Match BUILD pane repaints.

THE DEFECT. web/js/panels/active_match.js _renderAmBuildBody dedups on a
signature of everything the pane paints from; when that signature changes
(an item buy, an enemy itemization shift, a counter-hint landing, a rerank)
it runs build.innerHTML = "" and rebuilds the whole pane, the SHAPER strip
included. A keyboard user with focus on "Increase damage" lost it: the
focused button was detached, document.activeElement fell back to <body>,
and the next Tab restarted at the top of the page, mid-game (the FUTURE row
filed by cycle 354, QA ledger S144-U-358 item 1; lane doc section 6 trap 2).

THE RULING (docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md, S144-U-359). Before
the wipe, a focused stepper is keyed by its accessible name (stable across
renders: "Increase damage"); after the rebuild the same-named stepper in the
new strip takes focus, without scrolling. Focus that is NOT on a stepper is
never moved (the rebuild runs on state ticks; it must not steal focus from
the header or another pane). The knob value itself already survives the
rebuild (same champion, module state), so the restored button acts on the
same level.

WHAT IS MEASURED (headless Chromium, DOM + focus, never a grep):
  - focus a stepper, step it from the keyboard, force a signature change
    (stale stamp, the production rebuild path) and re-render: the active
    element is a NEW node (the pane really rebuilt), named the same, inside
    the strip, and :focus-visible still matches (keyboard modality);
  - the next Enter acts on the restored button (the value moves on);
  - a rebuild with focus on the view menu trigger leaves focus there;
  - a rebuild with nothing focused moves focus nowhere;
  - the page does not scroll for the restore.
"""

import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

STRIP = "#view-active-match .bm-shaper .bm-shaper-strip"
BTN = STRIP + " .bm-shaper-btn"

_SHAPE_OK = {
    "ok": True,
    "baseline_pct": {"damage": 40, "survivability": 30, "utility": 30},
    "shaped_pct": {"damage": 50, "survivability": 25, "utility": 25},
}

# Force the production rebuild path: a stale stamp is exactly what a changed
# input signature looks like to _renderAmBuildBody, then the same mock
# envelope main.js feeds on every tick is rendered again.
_REBUILD = """async () => {
    const m = await import('/js/panels/active_match.js');
    const fx = await (await fetch('/data/ui_mock/active_match_sr.json')).json();
    const body = document.querySelector('#view-active-match .bm-shaper').closest('[data-am-build-sig]');
    body.dataset.amBuildSig = 'stale-s144u359';
    m.renderActiveMatch(fx.coach || {}, {
        mode: fx.mode || 'sr',
        lcuPhase: fx.phase || 'InProgress',
        liveclient: fx.liveclient || null,
    });
    return body.dataset.amBuildSig !== 'stale-s144u359';
}"""


def _open(pw_browser, mock_server, size=(1920, 920), query=""):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": size[0], "height": size[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route(
        "**/api/ds-shape*", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(_SHAPE_OK))
    )
    try:
        page.goto(
            mock_server.url + f"/?ui_mock=1&mode=sr{query}#active-match", wait_until="domcontentloaded", timeout=15_000
        )
        page.wait_for_selector(BTN, timeout=10_000)
        page.mouse.move(0, 0)
    except Exception:
        page.close()
        ctx.close()
        raise
    return ctx, page, errors


def _value(page, field):
    return page.locator(f'{STRIP} .bm-shaper-axis[data-axis="{field}"] .bm-shaper-val').inner_text().strip()


def _focus_and_tag(page, name):
    """Focus the named stepper from the keyboard path and tag the node."""
    btn = page.get_by_role("button", name=name, exact=True)
    btn.focus()
    page.keyboard.press("Enter")
    btn.evaluate("el => { el.__u359 = 1; }")


def _active(page):
    return page.evaluate(
        "() => { const a = document.activeElement;"
        " return { tag: a ? a.tagName : null,"
        " name: a ? a.getAttribute('aria-label') : null,"
        " inStrip: !!(a && a.closest('.bm-shaper-strip')),"
        " id: a ? a.id : null,"
        " old: !!(a && a.__u359),"
        " fv: !!(a && a.matches(':focus-visible')) }; }"
    )


@pytest.fixture()
def shaper(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    yield page, errors
    page.close()
    ctx.close()


@pytest.mark.parametrize("name", ["Increase damage", "Decrease survivability", "Increase utility"])
def test_focused_stepper_keeps_focus_across_rebuild(shaper, name):
    page, errors = shaper
    _focus_and_tag(page, name)
    assert page.evaluate(_REBUILD) is True
    page.wait_for_timeout(50)
    a = _active(page)
    # A new node: the pane really rebuilt, it was not a dedup no-op.
    assert a["old"] is False, a
    assert a == {"tag": "BUTTON", "name": name, "inStrip": True, "id": "", "old": False, "fv": True}, a
    assert not errors, errors


@pytest.mark.parametrize(
    ("size", "query"),
    [((923, 1280), ""), ((1920, 920), "&overlay=1")],
    ids=["companion-923", "overlay-1920"],
)
def test_restore_in_companion_window_and_overlay_draws_the_ring(mock_server, pw_browser, size, query):
    ctx, page, errors = _open(pw_browser, mock_server, size=size, query=query)
    try:
        _focus_and_tag(page, "Increase damage")
        assert page.evaluate(_REBUILD) is True
        page.wait_for_timeout(50)
        a = _active(page)
        assert (a["name"], a["inStrip"], a["old"], a["fv"]) == ("Increase damage", True, False, True), a
        # The strip's own focus ring (ds_shaper.css .bm-shaper-btn:focus, a
        # --focus-ring box-shadow) is drawn on the restored button.
        ring = page.evaluate("() => getComputedStyle(document.activeElement).boxShadow")
        assert ring and ring != "none", ring
        assert not errors, errors
    finally:
        page.close()
        ctx.close()


def test_restored_stepper_acts_on_the_same_level(shaper):
    page, _ = shaper
    _focus_and_tag(page, "Increase damage")
    assert _value(page, "damage") == "1"
    page.evaluate(_REBUILD)
    page.wait_for_timeout(50)
    # Knob state survived the rebuild, and Enter now reaches the new button.
    assert _value(page, "damage") == "1"
    page.keyboard.press("Enter")
    assert _value(page, "damage") == "2"
    assert page.locator(STRIP + " .bm-shaper-status").evaluate("el => el.textContent") == "Damage 2, maximum"


def test_restore_does_not_scroll(shaper):
    page, _ = shaper
    _focus_and_tag(page, "Increase utility")
    before = page.evaluate("() => [window.scrollX, window.scrollY]")
    page.evaluate(_REBUILD)
    page.wait_for_timeout(50)
    assert page.evaluate("() => [window.scrollX, window.scrollY]") == before


def test_focus_outside_the_pane_is_not_moved(shaper):
    page, _ = shaper
    trigger = page.locator("#view-trigger")
    assert trigger.is_visible()
    trigger.focus()
    page.evaluate(_REBUILD)
    page.wait_for_timeout(50)
    assert page.evaluate("() => document.activeElement && document.activeElement.id") == "view-trigger"


def test_nothing_focused_stays_unfocused(shaper):
    page, _ = shaper
    page.evaluate("() => { if (document.activeElement) document.activeElement.blur(); }")
    page.evaluate(_REBUILD)
    page.wait_for_timeout(50)
    assert page.evaluate("() => document.activeElement === document.body") is True
