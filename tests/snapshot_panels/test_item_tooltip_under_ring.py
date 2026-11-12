"""The item card stands down while the build-order ring is open (S144-U-366).

THE DEFECT (S144-U-365 FUTURE 1 and 3). web/js/lib/overlay_tooltip.js shows
the Daemon Slayer item card (#rc-item-tip) 350 ms after the pointer settles
on, or keyboard focus reaches, a LIVE-row icon; web/js/lib/overlay_item_radial.js
opens the five-wedge build-order ring (#rc-item-radial) on a right-click,
Enter, Space, ContextMenu or Shift+F10. Nothing tied the two together (measured headless under
?ui_mock=1&mode=sr#active-match, dashboard and &overlay=1):
- a card already up when a right-click opened the ring stayed up beside it,
  still named by the icon's aria-describedby: the ring moves no focus, and
  the icon only hid it from the mouseleave the ring raises by covering the
  pointer, after the 500 ms hover grace;
- a ring opened from the keyboard (Enter, Shift+F10) with the pointer
  resting on the same icon kept the card the same way (the icon's blur
  hides it only when the pointer is off the icon);
- with the ring open, the pointer settling on another icon showed a card
  while the ring still acted on the first item.
The FUTURE note's other case, a right-click inside the pointer settle, was
read from code and is NOT a live defect: the ring opens centred on the
cursor, the covered icon's mouseleave clears the pending show. It is kept
below as a regression guard.
The card describes the item; the ring is the menu acting on it. Two layers
up at once also meant two Escapes to clear the screen.

THE RULING (docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md, S144-U-366). A layer
that opens over others announces it through escape_layers.js
(layerOpened(name)); the item card listens (onLayerOpen) and stands down at
once: a shown card hides and its icon drops aria-describedby, a pending show
is cancelled. While an announcing layer is still open no card shows. The
ring is the one announcing layer today. The card comes back only from a new
trigger once the ring is closed: the keyboard close hands focus back to the
icon, which re-arms it (S144-U-361 / S144-U-365, unchanged); after a pointer
close the next hover does.

WHAT IS MEASURED (headless Chromium, DOM + focus + computed style): the
card's visibility and every icon's aria-describedby 700 ms after the ring
opens, for each way of opening it, on the dashboard and the overlay shell;
the pointer settling on another icon with the ring open; and, as regression
guards, the next hover after a pointer close and the keyboard close still
bringing the card back.

S144-U-373: _hover_center proves the pointer rests on its icon. It moved the
pointer to a point read off the icon's box with no scroll and no check, and
its two older callers assert the card is hidden or stays down, which a hover
that lands on nothing also satisfies: with the point planted 5000 px off the
icon the prior helper passed all 6 of those cases, and the 2 S144-U-372
cases too (they check the icon's true centre, not the point the helper
moves to). The point must now hit the icon (elementFromPoint) and the icon
must match :hover after the move.
"""

import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

LIVE = "#view-active-match .bm-live .bm-strip"
ICON = LIVE + " [data-radial-item]"

# SHOW_DELAY is 350 ms (overlay_tooltip.js): 700 ms is two settles past it.
_PAST_SETTLE_MS = 700
_SHOWN_WITHIN_MS = 2_000

_SHAPE_OK = {
    "ok": True,
    "baseline_pct": {"damage": 40, "survivability": 30, "utility": 30},
    "shaped_pct": {"damage": 50, "survivability": 25, "utility": 25},
}

_STATE = """() => {
    const t = document.querySelector('#rc-item-tip');
    const r = document.querySelector('#rc-item-radial');
    const a = document.activeElement;
    const icons = Array.from(document.querySelectorAll('[data-radial-item]'));
    return {
        vis: t ? getComputedStyle(t).visibility : 'absent',
        ring: r ? getComputedStyle(r).visibility : 'absent',
        first: t && t.firstElementChild ? t.firstElementChild.textContent : null,
        active: icons.indexOf(a),
        wedge: a ? a.getAttribute('data-action') : null,
        described: icons.map((e) => e.getAttribute('aria-describedby')),
    };
}"""


def _wait_layout_settled(page):
    """Wait until the first icon holds its place for 300 ms.

    The overlay shell moves the strip shortly after load; a hover placed
    before that gets a stray mouseleave, which would cancel a pointer show
    on its own and pass a case for the wrong reason.
    """
    last = None
    for _ in range(30):
        box = page.locator(ICON).nth(0).bounding_box()
        if box is not None and box == last:
            return
        last = box
        page.wait_for_timeout(300)
    raise AssertionError(f"the icon strip never settled: {last}")


def _open(pw_browser, mock_server, query=""):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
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
        page.wait_for_selector(ICON, timeout=10_000)
        _wait_layout_settled(page)
        page.mouse.move(0, 0)
    except Exception:
        page.close()
        ctx.close()
        raise
    return ctx, page, errors


@pytest.fixture(params=["", "&overlay=1"], ids=["dashboard", "overlay"])
def am(request, mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, query=request.param)
    yield page, errors
    page.close()
    ctx.close()


def _names(page):
    return page.eval_on_selector_all(ICON, "els => els.map(e => (e.querySelector('img') || {}).alt || '')")


def _tab_to(page, n):
    """Reach icon n from the keyboard: focus the icon before it (or Shift+Tab off icon 0) and Tab."""
    if n == 0:
        page.locator(ICON).nth(0).focus()
        page.keyboard.press("Shift+Tab")
    else:
        page.locator(ICON).nth(n - 1).focus()
    page.keyboard.press("Tab")


def _wait_shown(page, name):
    page.wait_for_function(
        "(nm) => { const t = document.querySelector('#rc-item-tip');"
        " return !!t && getComputedStyle(t).visibility === 'visible'"
        " && !!t.firstElementChild && t.firstElementChild.textContent === nm; }",
        arg=name,
        timeout=_SHOWN_WITHIN_MS,
    )


def _assert_card_down_ring_up(page):
    page.wait_for_timeout(_PAST_SETTLE_MS)
    st = page.evaluate(_STATE)
    assert st["ring"] == "visible", st
    assert st["vis"] in ("hidden", "absent"), st
    assert st["described"] == [None] * len(st["described"]), st
    return st


_HITS_ICON_AT = """([n, x, y]) => {
    const el = document.querySelectorAll('[data-radial-item]')[n];
    const hit = document.elementFromPoint(x, y);
    return !!el && !!hit && el.contains(hit);
}"""


def _hover_center(page, n):
    """Move the pointer to icon n's centre and prove it rests there (S144-U-373).

    A raw mouse.move does not scroll: on the dashboard the strip sits below
    the fold at 1920x920, so a point read off a box outside the viewport
    lands on nothing, and a case asserting the card stays DOWN then passes
    on a hover that never happened. The point must hit the icon (and not a
    layer over it) before the move, and the icon must match :hover after.
    """
    icon = page.locator(ICON).nth(n)
    box = icon.bounding_box()
    assert box is not None
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    assert page.evaluate(_HITS_ICON_AT, [n, x, y]), f"the hover point misses icon {n}: {box}"
    page.mouse.move(x, y)
    assert icon.evaluate("el => el.matches(':hover')"), f"the pointer is not on icon {n}"


def test_a_right_click_inside_the_pointer_settle_cancels_the_card(am):
    page, errors = am
    names = _names(page)
    assert len(names) >= 4 and all(names), names
    page.locator(ICON).nth(1).hover()
    page.locator(ICON).nth(1).click(button="right")
    st = _assert_card_down_ring_up(page)
    # The right-click's mousedown focuses the icon (a pointer focus, which
    # never shows a card); the ring itself moves no focus.
    assert st["active"] == 1 and st["wedge"] is None, st
    assert not errors, errors


def test_a_shown_card_hides_when_a_right_click_opens_the_ring(am):
    page, errors = am
    names = _names(page)
    page.locator(ICON).nth(1).hover()
    _wait_shown(page, names[1])
    page.locator(ICON).nth(1).click(button="right")
    # Hidden at once, not after a grace: read in the same task as the open.
    st = page.evaluate(_STATE)
    assert st["ring"] == "visible", st
    assert st["vis"] == "hidden", st
    assert st["described"] == [None] * len(st["described"]), st
    _assert_card_down_ring_up(page)
    assert not errors, errors


@pytest.mark.parametrize("key", ["Enter", "Shift+F10"])
def test_a_keyboard_ring_under_a_resting_pointer_drops_the_card(am, key):
    page, errors = am
    names = _names(page)
    _tab_to(page, 1)
    _hover_center(page, 1)
    _wait_shown(page, names[1])
    page.keyboard.press(key)
    # Hidden at once, not after the hover grace the covered pointer starts.
    st = page.evaluate(_STATE)
    assert st["ring"] == "visible" and st["wedge"] == "earlier", st
    assert st["vis"] == "hidden", st
    assert st["described"] == [None] * len(st["described"]), st
    _assert_card_down_ring_up(page)
    assert not errors, errors


def test_no_card_for_another_icon_while_the_ring_is_open(am):
    page, errors = am
    names = _names(page)
    page.locator(ICON).nth(0).click(button="right")
    # The last icon sits clear of the 210 px ring centred on icon 0.
    last = len(names) - 1
    ring = page.locator("#rc-item-radial").bounding_box()
    box = page.locator(ICON).nth(last).bounding_box()
    assert ring is not None and box is not None
    assert box["x"] >= ring["x"] + ring["width"], (ring, box)
    _hover_center(page, last)
    _assert_card_down_ring_up(page)
    assert not errors, errors


def test_after_a_pointer_close_the_next_hover_shows_a_card(am):
    # Regression guard: the stand-down lasts only while the ring is open.
    page, _ = am
    names = _names(page)
    page.locator(ICON).nth(1).hover()
    page.locator(ICON).nth(1).click(button="right")
    page.wait_for_timeout(_PAST_SETTLE_MS)
    page.mouse.click(5, 5)
    assert page.evaluate(_STATE)["ring"] == "hidden"
    page.mouse.move(0, 0)
    page.locator(ICON).nth(2).hover()
    _wait_shown(page, names[2])
    st = page.evaluate(_STATE)
    assert st["described"][2] == "rc-item-tip", st


def test_the_keyboard_close_still_brings_the_card_back(am):
    # Regression guard: Escape on the keyboard ring hands focus back to the
    # icon, which re-arms its card once the ring is down.
    page, _ = am
    names = _names(page)
    _tab_to(page, 2)
    page.keyboard.press("Enter")
    _assert_card_down_ring_up(page)
    page.keyboard.press("Escape")
    _wait_shown(page, names[2])
    st = page.evaluate(_STATE)
    assert st["ring"] == "hidden" and st["active"] == 2, st
    assert st["described"][2] == "rc-item-tip", st


_SYNTHETIC_CONTEXTMENU = """(i) => {
    const el = document.querySelectorAll('[data-radial-item]')[i];
    const r = el.getBoundingClientRect();
    el.dispatchEvent(new MouseEvent('contextmenu', {
        bubbles: true, cancelable: true, button: 2,
        clientX: r.left + r.width / 2, clientY: r.top + r.height / 2,
    }));
}"""

_HIT_LAST_ICON = """() => {
    const el = Array.from(document.querySelectorAll('[data-radial-item]')).pop();
    const r = el.getBoundingClientRect();
    const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    return !!hit && el.contains(hit);
}"""


def test_a_ring_opened_before_any_card_was_armed_still_holds_the_card_down(am):
    # S144-U-372 (S144-U-366 FUTURE 2): the card's stand-down must not depend
    # on a card having been armed on the page first. The ring here opens from
    # a contextmenu event dispatched on icon 0 with no pointer move and no
    # focus, so no icon has armed the card yet (#rc-item-tip is absent). That
    # order was read from code; no user path to it has been measured.
    page, errors = am
    names = _names(page)
    # The dashboard draws the strip below the fold at 1920x920: scroll it in
    # (no pointer move, no focus) so the hover below really lands on an icon.
    page.locator(ICON).nth(0).scroll_into_view_if_needed()
    assert page.evaluate(_STATE)["vis"] == "absent"
    page.evaluate(_SYNTHETIC_CONTEXTMENU, 0)
    st = page.evaluate(_STATE)
    assert st["ring"] == "visible" and st["vis"] == "absent", st
    last = len(names) - 1
    ring = page.locator("#rc-item-radial").bounding_box()
    box = page.locator(ICON).nth(last).bounding_box()
    assert ring is not None and box is not None
    assert box["x"] >= ring["x"] + ring["width"], (ring, box)
    # The hover point is on the last icon itself, so its mouseenter arms it.
    assert page.evaluate(_HIT_LAST_ICON), "the hover point misses the last icon"
    _hover_center(page, last)
    _assert_card_down_ring_up(page)
    assert not errors, errors
