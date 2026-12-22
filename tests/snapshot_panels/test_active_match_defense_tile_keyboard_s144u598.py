"""
tests/snapshot_panels/test_active_match_defense_tile_keyboard_s144u598.py
S144-U-598 (s144 uiux): an Active Match DEFENSE tile is reachable from the
keyboard, and its item card says why the pick is there.

THE DEFECT. web/js/panels/active_match.js _defIcon (s171.6) draws one tile
per /api/ds-preview `defensive` pick (core/defensive_picks.py
recommend_defensive_items: item_id / name / category / reason / score). The
pick's reason ("30 MR + lifeline shield vs magic damage") is shown nowhere on
screen: it lived only in the icon's native title, which a keyboard, touch or
screen-reader user never gets. The tile had no tabindex and no accessible
name of its own, and no installItemTooltip, so even a mouse user got the
bare native title where every other build icon (LIVE and META rows) shows
the WP-D1 item card. Measured headless on HEAD (sr, 1920x920, the S144-U-283
payload): tabIndex -1, no role, no aria-label; Tab never lands on a tile;
hover leaves #rc-item-tip hidden.

THE RULING (docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md, S144-U-598). A DEFENSE
tile is a Tab stop (tabindex 0, role img, data-def-item = item id) named
"<name>, <category>, <reason>[, owned]". It is not a button: it has no
action, unlike the S144-U-361 LIVE icons. It carries installItemTooltip with
the pick's reason as a note line under the card's name, so the card shows on
hover and on keyboard focus (S144-U-362) and says why. Keyboard focus draws
the house --focus-ring. A focused tile keeps focus across a BUILD pane
repaint (same item, else the same position), next to the S144-U-359 /
S144-U-361 carries.

The /api/ds-preview payload is the S144-U-283 one, injected with page.route
(the mock server answers every POST with {} otherwise).
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels._repaint_clock import RepaintClock
from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_overlay_build_grown_fit import (
    _BUILD_PLAN,
    _DS_PREVIEW,
)

_REPO = Path(__file__).resolve().parents[2]
TILE = "#am-build-body [data-def-item]"
_PICKS = _DS_PREVIEW["defensive"]

# The production rebuild path: a stale stamp is what a changed input
# signature looks like to _renderAmBuildBody; the same mock envelope main.js
# feeds every tick is then rendered again (S144-U-359's harness).
_REBUILD = """async () => {
    const m = await import('/js/panels/active_match.js');
    const fx = await (await fetch('/data/ui_mock/active_match_sr.json')).json();
    const body = document.querySelector('#am-build-body');
    body.dataset.amBuildSig = 'stale-s144u598';
    m.renderActiveMatch(fx.coach || {}, {
        mode: fx.mode || 'sr',
        lcuPhase: fx.phase || 'InProgress',
        liveclient: fx.liveclient || null,
    });
    return body.dataset.amBuildSig !== 'stale-s144u598';
}"""

_TIP = """() => {
    const t = document.querySelector('#rc-item-tip');
    if (!t || getComputedStyle(t).visibility !== 'visible') return null;
    const note = t.querySelector('[data-tip-note]');
    return {text: t.textContent, note: note ? note.textContent : null,
            noteFs: note ? parseFloat(getComputedStyle(note).fontSize) : 0};
}"""


def _fulfil_with(body):
    def handler(route, _request):
        route.fulfill(status=200, content_type="application/json", body=body)
    return handler


def _open(pw_browser, mock_server, size=(1920, 920), query=""):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": size[0], "height": size[1]})
    page = ctx.new_page()
    # A missing tile fails in seconds, not on the 30 s locator default.
    page.set_default_timeout(5_000)
    page.add_init_script(_WS_STUB)
    clock = RepaintClock(page)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/ds-preview", _fulfil_with(json.dumps(_DS_PREVIEW)))
    page.route("**/api/build-plan", _fulfil_with(json.dumps(_BUILD_PLAN)))
    try:
        page.goto(mock_server.url + f"/?ui_mock=1&mode=sr{query}#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        clock.wait(
            """() => [...document.querySelectorAll('#am-build-body > *')]
                 .some((k) => (k.textContent || '').trim()
                   .startsWith('DEFENSE'))""", timeout=20_000)
        # The overlay layout observer re-places the field after a render.
        page.wait_for_timeout(600)
        page.mouse.move(0, 0)
    except Exception:
        page.close()
        ctx.close()
        raise
    return ctx, page, errors


# The overlay case runs at 1920x1080, where the overlay fit keeps DEFENSE
# (S144-U-283 / S144-U-597); at 1920x920 it drops the row (see below).
@pytest.fixture(params=[((1920, 920), ""), ((1920, 1080), "&overlay=1")],
                ids=["dashboard", "overlay"])
def am(request, mock_server, pw_browser):
    size, query = request.param
    ctx, page, errors = _open(pw_browser, mock_server, size=size, query=query)
    yield page, errors
    page.close()
    ctx.close()


def _defense_strip_tiles(page):
    """Every tile of the DEFENSE strip (the row after the DEFENSE eyebrow)."""
    return page.evaluate("""() => {
      const kids = [...document.querySelector('#am-build-body').children];
      const i = kids.findIndex(
        (k) => (k.textContent || '').trim().startsWith('DEFENSE'));
      if (i < 0 || !kids[i + 1]) return null;
      return [...kids[i + 1].children].map((t) => ({
        tab: t.tabIndex, role: t.getAttribute('role'),
        key: t.getAttribute('data-def-item'),
        label: t.getAttribute('aria-label')}));
    }""")


def _key_focus(page, n):
    """Put KEYBOARD focus (:focus-visible) on tile n with a real Tab press."""
    if n == 0:
        page.locator(TILE).nth(0).focus()
        page.keyboard.press("Shift+Tab")
    else:
        page.locator(TILE).nth(n - 1).focus()
    page.keyboard.press("Tab")


def _active_key(page):
    return page.evaluate(
        "() => document.activeElement"
        " && document.activeElement.getAttribute('data-def-item')")


def _wait_tip(page, note):
    page.wait_for_function(
        "(nt) => { const t = document.querySelector('#rc-item-tip');"
        " if (!t || getComputedStyle(t).visibility !== 'visible') return false;"
        " const n = t.querySelector('[data-tip-note]');"
        " return !!n && n.textContent === nt; }",
        arg=note, timeout=3_000)


def test_every_tile_is_a_named_tab_stop(am):
    page, errors = am
    tiles = _defense_strip_tiles(page)
    assert tiles and len(tiles) == len(_PICKS), tiles
    for t, p in zip(tiles, _PICKS):
        assert t["tab"] == 0, t
        assert t["role"] == "img", t
        assert t["key"] == p["item_id"], t
        assert t["label"] == f'{p["name"]}, {p["category"]}, {p["reason"]}', t
    assert not errors, errors[:3]


def test_tab_walks_the_tiles_in_order(am):
    page, _ = am
    _key_focus(page, 0)
    assert _active_key(page) == _PICKS[0]["item_id"]
    page.keyboard.press("Tab")
    assert _active_key(page) == _PICKS[1]["item_id"]
    page.keyboard.press("Tab")
    assert _active_key(page) == _PICKS[2]["item_id"]


def test_keyboard_focus_shows_the_card_with_the_reason_and_a_ring(am):
    page, _ = am
    _key_focus(page, 1)
    assert page.evaluate("() => document.activeElement.matches(':focus-visible')")
    _wait_tip(page, _PICKS[1]["reason"])
    tip = page.evaluate(_TIP)
    assert tip and tip["note"] == _PICKS[1]["reason"], tip
    # The note is card body text: the card's own chip size, never smaller.
    assert tip["noteFs"] >= 13, tip
    assert page.evaluate(
        "() => document.activeElement.getAttribute('aria-describedby')") == "rc-item-tip"
    ring = page.evaluate("() => getComputedStyle(document.activeElement).boxShadow")
    assert ring and ring != "none", ring


def test_hover_shows_the_card_with_the_reason(am):
    page, _ = am
    tile = page.locator(TILE).nth(2)
    tile.hover()
    assert tile.evaluate("el => el.matches(':hover')")
    _wait_tip(page, _PICKS[2]["reason"])


def test_escape_hides_the_card_and_keeps_focus(am):
    page, _ = am
    _key_focus(page, 0)
    _wait_tip(page, _PICKS[0]["reason"])
    page.keyboard.press("Escape")
    page.wait_for_function(
        "() => getComputedStyle(document.querySelector('#rc-item-tip'))"
        ".visibility === 'hidden'", timeout=2_000)
    assert _active_key(page) == _PICKS[0]["item_id"]


def test_a_focused_tile_keeps_focus_across_a_repaint(am):
    page, errors = am
    _key_focus(page, 1)
    page.evaluate("() => { document.activeElement.__u598 = 1; }")
    assert page.evaluate(_REBUILD) is True
    # A new node (the old one was detached), the same item, focus-visible.
    assert page.evaluate("() => document.activeElement.__u598 === undefined")
    assert page.evaluate(
        "() => document.activeElement.isConnected"
        " && document.activeElement.matches(':focus-visible')")
    assert _active_key(page) == _PICKS[1]["item_id"]
    assert not errors, errors[:3]


def test_a_repaint_never_pulls_focus_onto_a_tile(am):
    page, _ = am
    page.evaluate("() => { if (document.activeElement) document.activeElement.blur(); }")
    assert page.evaluate(_REBUILD) is True
    assert page.evaluate("() => document.activeElement === document.body")


def test_a_dropped_overlay_row_takes_no_focus(mock_server, pw_browser):
    """The overlay fit drops DEFENSE whole (display:none) when the widget
    cannot hold it: its tiles must leave the tab order with it."""
    ctx, page, errors = _open(pw_browser, mock_server, size=(1920, 920),
                              query="&overlay=1")
    try:
        got = page.evaluate("""() => {
          const tiles = [...document.querySelectorAll('#am-build-body [data-def-item]')];
          const dropped = tiles.length > 0 && tiles.every(
            (t) => t.parentElement.hasAttribute('data-ovx-dropped'));
          tiles.forEach((t) => t.focus());
          return {n: tiles.length, dropped: dropped,
                  onTile: !!(document.activeElement
                    && document.activeElement.hasAttribute('data-def-item'))};
        }""")
    finally:
        page.close()
        ctx.close()
    # Premise: the row is there and the fit dropped it at this size.
    assert got["n"] == len(_PICKS) and got["dropped"], got
    assert got["onTile"] is False, got
    assert not errors, errors[:3]


def test_the_owned_tile_says_owned(mock_server, pw_browser):
    """The OWNED badge is visible text; the tile's name carries it too."""
    picks = [dict(p) for p in _PICKS]
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        # Render the strip straight from the module with the first pick owned.
        got = page.evaluate("""async (picks) => {
          const m = await import('/js/panels/active_match.js');
          const t = m.__test._defIcon(picks[0], new Set([String(picks[0].item_id)]));
          const u = m.__test._defIcon(picks[1], new Set());
          return [t.getAttribute('aria-label'), u.getAttribute('aria-label')];
        }""", picks)
    finally:
        page.close()
        ctx.close()
    p0, p1 = picks[0], picks[1]
    assert got[0] == f'{p0["name"]}, {p0["category"]}, {p0["reason"]}, owned', got
    assert got[1] == f'{p1["name"]}, {p1["category"]}, {p1["reason"]}', got
    assert not errors, errors[:3]


def test_a_pick_with_no_reason_or_category_still_has_a_name(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        got = page.evaluate("""async () => {
          const m = await import('/js/panels/active_match.js');
          const t = m.__test._defIcon({item_id: '3143', name: 'Randuin\\'s Omen'}, new Set());
          return [t.getAttribute('aria-label'), t.tabIndex];
        }""")
    finally:
        page.close()
        ctx.close()
    assert got == ["Randuin's Omen", 0], got
    assert not errors, errors[:3]


@pytest.mark.parametrize("rel", [
    "web/js/panels/active_match.js",
    "web/js/lib/overlay_tooltip.js",
    "web/css/panels/build_module.css",
    "tests/snapshot_panels/test_active_match_defense_tile_keyboard_s144u598.py",
])
def test_touched_files_are_ascii_lf(rel):
    data = (_REPO / rel).read_bytes()
    assert all(b < 0x80 for b in data), rel
    assert b"\r" not in data, rel
