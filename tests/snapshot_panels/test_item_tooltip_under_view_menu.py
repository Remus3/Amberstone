"""The item card stands down while the header view menu is open (S144-U-379).

THE DEFECT (S144-U-366 FUTURE 1). web/js/lib/overlay_tooltip.js shows the
Daemon Slayer item card (#rc-item-tip, z-index 2147483600) 350 ms after the
pointer settles on a LIVE-row icon. The header view menu (#view-menu,
z-index 9100) opens from the keyboard (Tab to #view-trigger, Enter) while
the pointer rests where it was. S144-U-366 made the card stand down for a
layer that announces its open (escape_layers.js layerOpened), but only the
build-order ring announced. Measured headless under
?ui_mock=1&mode=sr#active-match at 1920x920 (the overlay shell draws no
view menu):
- the pointer on an icon the menu does not cover: the card stayed up over
  the open menu for as long as the pointer rested, still named by the
  icon's aria-describedby, and the first Escape went to the card (painted
  on top), not to the menu the keyboard user was in: two Escapes to close
  the menu;
- the pointer on an icon the menu covers: the card painted over the menu's
  rows until the covered icon's mouseleave grace (500 ms) ran out.

THE RULING (docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md, S144-U-379, under the
S144-U-366 ruling): the view menu is an announcing layer. Opening it calls
layerOpened("view-menu"), so the card hides at once (its icon drops
aria-describedby), a pending show is cancelled, and no card shows while the
menu stays open. After the menu closes only a new trigger shows a card.

WHAT IS MEASURED (headless Chromium, DOM + focus + computed style): the
card and the menu right after the keyboard open and 700 ms later, which
layer the first Escape closes, the pointer settling on an icon with the
menu open, and, as a regression guard, the next hover after the menu
closes bringing the card back.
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
    const m = document.getElementById('view-menu');
    const a = document.activeElement;
    const icons = Array.from(document.querySelectorAll('[data-radial-item]'));
    return {
        vis: t ? getComputedStyle(t).visibility : 'absent',
        first: t && t.firstElementChild ? t.firstElementChild.textContent : null,
        menu: m ? getComputedStyle(m).display !== 'none' : null,
        inMenu: !!m && m.contains(a),
        onTrigger: !!a && a.id === 'view-trigger',
        described: icons.map((e) => e.getAttribute('aria-describedby')),
    };
}"""

_HITS_ICON_AT = """([n, x, y]) => {
    const el = document.querySelectorAll('[data-radial-item]')[n];
    const hit = document.elementFromPoint(x, y);
    return !!el && !!hit && el.contains(hit);
}"""

_IN_MENU_AT = """([x, y]) => {
    const m = document.getElementById('view-menu');
    const hit = document.elementFromPoint(x, y);
    return !!m && !!hit && m.contains(hit);
}"""


def _wait_layout_settled(page):
    """Wait until the first icon holds its place for 300 ms."""
    last = None
    for _ in range(30):
        box = page.locator(ICON).nth(0).bounding_box()
        if box is not None and box == last:
            return
        last = box
        page.wait_for_timeout(300)
    raise AssertionError(f"the icon strip never settled: {last}")


@pytest.fixture
def am(mock_server, pw_browser):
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
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#active-match", wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_selector(ICON, timeout=10_000)
        _wait_layout_settled(page)
        page.mouse.move(0, 0)
        yield page, errors
    finally:
        page.close()
        ctx.close()


def _names(page):
    return page.eval_on_selector_all(ICON, "els => els.map(e => (e.querySelector('img') || {}).alt || '')")


def _center(page, n):
    box = page.locator(ICON).nth(n).bounding_box()
    assert box is not None
    return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2


# S144-U-1110 put the build list first in its pane, so at 1920x920 the strip
# sits at y 605-670, under the open menu (which ends near y 710), and there is
# nothing above it to scroll past. For "end" the pane body takes a test-only
# top pad, so the strip starts below the pane's fold and scrolling it in puts
# it at the pane's bottom (y 810-875), below the menu, where it sat before.
_END_PAD = "#view-active-match .am-pane-build > .am-pane-body { padding-top: 400px !important; }"


def _place_strip(page, block):
    """Scroll the strip in with no pointer move: "end" puts it below the open
    menu (which ends near y 710 at 1920x920), "center" puts it under it."""
    if block == "end":
        page.add_style_tag(content=_END_PAD)
    page.locator(ICON).nth(0).evaluate(f"el => el.scrollIntoView({{block: '{block}'}})")
    page.wait_for_timeout(100)


def _hover_center(page, n):
    """Move the pointer to icon n's centre and prove it rests there (S144-U-373)."""
    x, y = _center(page, n)
    assert page.evaluate(_HITS_ICON_AT, [n, x, y]), f"the hover point misses icon {n}"
    page.mouse.move(x, y)
    assert page.locator(ICON).nth(n).evaluate("el => el.matches(':hover')"), f"the pointer is not on icon {n}"
    return x, y


def _wait_shown(page, name):
    page.wait_for_function(
        "(nm) => { const t = document.querySelector('#rc-item-tip');"
        " return !!t && getComputedStyle(t).visibility === 'visible'"
        " && !!t.firstElementChild && t.firstElementChild.textContent === nm; }",
        arg=name,
        timeout=_SHOWN_WITHIN_MS,
    )


def _open_menu_from_keyboard(page):
    page.locator("#view-trigger").focus()
    page.keyboard.press("Enter")


def _assert_card_down_menu_up(st):
    assert st["menu"] is True and st["inMenu"] is True, st
    assert st["vis"] in ("hidden", "absent"), st
    assert st["described"] == [None] * len(st["described"]), st


def test_a_card_beside_the_menu_hides_when_the_menu_opens(am):
    page, errors = am
    names = _names(page)
    assert len(names) >= 4 and all(names), names
    _place_strip(page, "end")
    x, y = _hover_center(page, 1)
    _wait_shown(page, names[1])
    _open_menu_from_keyboard(page)
    # The pointer is clear of the menu: nothing covers the icon it rests on.
    assert not page.evaluate(_IN_MENU_AT, [x, y]), "the menu covers the pointer"
    _assert_card_down_menu_up(page.evaluate(_STATE))
    page.wait_for_timeout(_PAST_SETTLE_MS)
    _assert_card_down_menu_up(page.evaluate(_STATE))
    assert not errors, errors


def test_one_escape_closes_the_menu_not_a_card(am):
    page, errors = am
    names = _names(page)
    _place_strip(page, "end")
    _hover_center(page, 1)
    _wait_shown(page, names[1])
    _open_menu_from_keyboard(page)
    page.wait_for_timeout(100)
    page.keyboard.press("Escape")
    st = page.evaluate(_STATE)
    # The menu closed and handed focus back to its trigger (RM-1321).
    assert st["menu"] is False and st["onTrigger"] is True, st
    assert st["vis"] in ("hidden", "absent"), st
    assert not errors, errors


def test_a_card_under_the_menu_hides_at_once_not_after_the_grace(am):
    page, errors = am
    names = _names(page)
    _place_strip(page, "center")
    x, y = _hover_center(page, 0)
    _wait_shown(page, names[0])
    _open_menu_from_keyboard(page)
    assert page.evaluate(_IN_MENU_AT, [x, y]), "the menu does not cover the pointer"
    # Read in the same task as the open, well inside the 500 ms grace.
    _assert_card_down_menu_up(page.evaluate(_STATE))
    assert not errors, errors


def test_no_card_for_an_icon_while_the_menu_is_open(am):
    page, errors = am
    names = _names(page)
    _place_strip(page, "end")
    _open_menu_from_keyboard(page)
    x, y = _hover_center(page, 2)
    assert not page.evaluate(_IN_MENU_AT, [x, y]), "the menu covers the pointer"
    page.wait_for_timeout(_PAST_SETTLE_MS)
    _assert_card_down_menu_up(page.evaluate(_STATE))
    assert names[2]
    assert not errors, errors


def test_after_the_menu_closes_the_next_hover_shows_a_card(am):
    # Regression guard: the stand-down lasts only while the menu is open.
    page, errors = am
    names = _names(page)
    _place_strip(page, "end")
    _hover_center(page, 1)
    _wait_shown(page, names[1])
    _open_menu_from_keyboard(page)
    page.wait_for_timeout(100)
    # Up to two presses, so this guard reads the same on the prior tree,
    # where the first Escape went to the card (pinned above).
    for _ in range(2):
        if page.evaluate(_STATE)["menu"]:
            page.keyboard.press("Escape")
    assert page.evaluate(_STATE)["menu"] is False
    page.mouse.move(0, 0)
    _hover_center(page, 2)
    _wait_shown(page, names[2])
    st = page.evaluate(_STATE)
    assert st["described"][2] == "rc-item-tip", st
    assert not errors, errors
