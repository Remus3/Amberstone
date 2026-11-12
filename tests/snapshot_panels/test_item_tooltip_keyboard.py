"""
S144-U-362 (s144 uiux) - the Daemon Slayer item tooltip shows for a
keyboard user, is the focused icon's description, and one Escape dismisses
it without moving focus (WCAG 1.4.13 content on hover or focus).

THE DEFECT. web/js/lib/overlay_tooltip.js installItemTooltip showed the
item card (name, stats, passive) on mouseenter only. Since S144-U-361 the
LIVE-row item icons are Tab stops, yet a keyboard user who reached one got
no card at all: the stats and passive the mouse user reads were simply
absent from the keyboard path, the card was not tied to the icon for a
screen reader, and while a mouse-shown card was up no key dismissed it
(measured headless under ?ui_mock=1&mode=sr#active-match: Tab onto an icon,
#rc-item-tip never left visibility:hidden; hovered, Escape left it up).

THE RULING (docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md, S144-U-362). Keyboard
focus (:focus-visible) on an icon shows its card after the same 350 ms
settle the pointer gets; a pointer click that focuses the icon does not
count as a keyboard focus, so a clicked icon never strands a card. While
shown, the card is role tooltip and the icon names it in aria-describedby
(dropped when the card hides or moves to another icon). Blur hides it at
once unless the pointer is still on the icon; the pointer leaving keeps it
while the icon holds keyboard focus. One Escape hides it (an escape_layers
layer, so the press is consumed and nothing under it acts), focus stays on
the icon. Opening the build-order ring from the keyboard hides it (focus
moves to the ring). The pointer path is unchanged.

WHAT IS MEASURED (headless Chromium, DOM + focus + computed style, never a
grep): visibility, text, role and aria-describedby after a Tab; the move to
the next icon; Escape (hidden, focus kept, press consumed, ring closed);
a pointer brushing another icon handing the card back to the focused one;
blur by Shift+Tab out of the strip; the ring opening; the pointer still
showing and hiding as before; a clicked icon not holding the card; the card
never covering its icon at 1920x920, 923x1280 and in the overlay shell.

S144-U-373 (S144-U-365 FUTURE 2): the pointer cases run on the dashboard and
the overlay shell (&overlay=1). Every hover goes through _hover, which proves
the pointer rests on the icon (:hover) after the move, and the page waits
for the strip to hold its place first: the overlay shell moves the strip
shortly after load, and without that wait three overlay pointer cases failed
on a stray mouseleave (measured 3/6, twice), not on the card's behaviour.
"""

import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

LIVE = "#view-active-match .bm-live .bm-strip"
ICON = LIVE + " [data-radial-item]"
TIP = "#rc-item-tip"

# SHOW_DELAY is 350 ms, HIDE_GRACE 500 ms (overlay_tooltip.js).
_SHOWN_WITHIN_MS = 2_000

_SHAPE_OK = {
    "ok": True,
    "baseline_pct": {"damage": 40, "survivability": 30, "utility": 30},
    "shaped_pct": {"damage": 50, "survivability": 25, "utility": 25},
}

_TIP_STATE = """() => {
    const t = document.querySelector('#rc-item-tip');
    const a = document.activeElement;
    const icons = Array.from(document.querySelectorAll('[data-radial-item]'));
    return {
        vis: t ? getComputedStyle(t).visibility : null,
        role: t ? t.getAttribute('role') : null,
        first: t && t.firstElementChild ? t.firstElementChild.textContent : null,
        active: icons.indexOf(a),
        described: icons.map((e) => e.getAttribute('aria-describedby')),
    };
}"""


def _wait_layout_settled(page):
    """Wait until the first icon holds its place for 300 ms.

    The overlay shell moves the strip shortly after load; a hover placed
    before that gets a stray mouseleave, which would hide or cancel a
    pointer show on its own and pass or fail a case for the wrong reason.
    """
    last = None
    for _ in range(30):
        box = page.locator(ICON).nth(0).bounding_box()
        if box is not None and box == last:
            return
        last = box
        page.wait_for_timeout(300)
    raise AssertionError(f"the icon strip never settled: {last}")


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
        page.wait_for_selector(ICON, timeout=10_000)
        _wait_layout_settled(page)
        page.mouse.move(0, 0)
    except Exception:
        page.close()
        ctx.close()
        raise
    return ctx, page, errors


@pytest.fixture()
def am(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    yield page, errors
    page.close()
    ctx.close()


@pytest.fixture(params=["", "&overlay=1"], ids=["dashboard", "overlay"])
def am_pointer(request, mock_server, pw_browser):
    """The pointer cases run on the dashboard and the overlay shell (S144-U-373)."""
    ctx, page, errors = _open(pw_browser, mock_server, query=request.param)
    yield page, errors
    page.close()
    ctx.close()


def _names(page):
    return page.eval_on_selector_all(ICON, "els => els.map(e => (e.querySelector('img') || {}).alt || '')")


def _tab_to(page, n):
    """Reach icon n from the keyboard: start on the icon before it (or Shift+Tab off icon 0) and Tab."""
    if n == 0:
        page.locator(ICON).nth(0).focus()
        page.keyboard.press("Shift+Tab")
    else:
        page.locator(ICON).nth(n - 1).focus()
    page.keyboard.press("Tab")


def _hover(page, n):
    """Rest the pointer on icon n and prove it is there (S144-U-373).

    locator.hover() scrolls the strip in (the dashboard draws it below the
    fold at 1920x920) and checks the hit target at the moment it moves; the
    :hover read afterwards proves the pointer still rests on the icon, so a
    pointer case cannot pass on a hover that never reached it.
    """
    icon = page.locator(ICON).nth(n)
    icon.hover()
    assert icon.evaluate("el => el.matches(':hover')"), f"the pointer is not on icon {n}"


def _wait_shown(page, name):
    page.wait_for_function(
        "(nm) => { const t = document.querySelector('#rc-item-tip');"
        " return !!t && getComputedStyle(t).visibility === 'visible'"
        " && !!t.firstElementChild && t.firstElementChild.textContent === nm; }",
        arg=name,
        timeout=_SHOWN_WITHIN_MS,
    )


def _wait_hidden(page, timeout):
    page.wait_for_function(
        "() => { const t = document.querySelector('#rc-item-tip');"
        " return !t || getComputedStyle(t).visibility === 'hidden'; }",
        timeout=timeout,
    )


def test_keyboard_focus_shows_the_card_as_the_icon_description(am):
    page, errors = am
    names = _names(page)
    assert len(names) >= 2 and all(names), names
    _tab_to(page, 1)
    _wait_shown(page, names[1])
    st = page.evaluate(_TIP_STATE)
    assert st["active"] == 1, st
    assert st["role"] == "tooltip", st
    assert st["described"][1] == "rc-item-tip", st
    assert [d for i, d in enumerate(st["described"]) if i != 1] == [None] * (len(names) - 1), st
    assert not errors, errors


def test_tab_to_the_next_icon_moves_the_card_and_the_description(am):
    page, _ = am
    names = _names(page)
    _tab_to(page, 0)
    _wait_shown(page, names[0])
    page.keyboard.press("Tab")
    _wait_shown(page, names[1])
    st = page.evaluate(_TIP_STATE)
    assert st["active"] == 1, st
    assert st["described"][0] is None and st["described"][1] == "rc-item-tip", st


def test_escape_hides_the_card_keeps_focus_and_is_consumed(am):
    page, _ = am
    names = _names(page)
    _tab_to(page, 2)
    _wait_shown(page, names[2])
    page.evaluate(
        "() => { window.__u362 = []; document.addEventListener('keydown',"
        " (e) => { if (e.key === 'Escape') window.__u362.push(e.defaultPrevented); }); }"
    )
    page.keyboard.press("Escape")
    st = page.evaluate(_TIP_STATE)
    assert st["vis"] == "hidden", st
    assert st["active"] == 2, st
    assert st["described"][2] is None, st
    assert page.evaluate("() => window.__u362") == [True]
    # The ring did not open, and the card stays down (no re-show on its own).
    page.wait_for_timeout(700)
    st = page.evaluate(_TIP_STATE)
    assert st["vis"] == "hidden" and st["active"] == 2, st
    assert page.evaluate(
        "() => { const r = document.querySelector('#rc-item-radial');"
        " return !r || getComputedStyle(r).visibility !== 'visible'; }"
    )


def test_escape_dismisses_a_pointer_shown_card(am_pointer):
    page, _ = am_pointer
    names = _names(page)
    _hover(page, 1)
    _wait_shown(page, names[1])
    page.keyboard.press("Escape")
    assert page.evaluate(_TIP_STATE)["vis"] == "hidden"


def test_blur_hides_the_card_at_once(am):
    page, _ = am
    names = _names(page)
    _tab_to(page, 0)
    _wait_shown(page, names[0])
    page.keyboard.press("Shift+Tab")
    st = page.evaluate(_TIP_STATE)
    assert st["active"] == -1, st
    # No 500 ms pointer grace on the keyboard path: hidden on the blur itself.
    assert st["vis"] == "hidden", st
    assert st["described"][0] is None, st


def test_opening_the_ring_from_the_keyboard_hides_the_card(am):
    page, _ = am
    names = _names(page)
    _tab_to(page, 1)
    _wait_shown(page, names[1])
    page.keyboard.press("Enter")
    page.wait_for_function(
        "() => document.activeElement && document.activeElement.getAttribute('data-action') === 'earlier'",
        timeout=2_000,
    )
    assert page.evaluate(_TIP_STATE)["vis"] == "hidden"
    # Escape closes the ring, focus returns to the icon, the card comes back.
    page.keyboard.press("Escape")
    _wait_shown(page, names[1])
    assert page.evaluate(_TIP_STATE)["active"] == 1


def test_pointer_leaving_keeps_the_card_while_the_icon_holds_keyboard_focus(am_pointer):
    page, _ = am_pointer
    names = _names(page)
    _tab_to(page, 1)
    _wait_shown(page, names[1])
    _hover(page, 1)
    page.mouse.move(0, 0)
    page.wait_for_timeout(900)
    st = page.evaluate(_TIP_STATE)
    assert st["vis"] == "visible" and st["first"] == names[1], st
    assert st["active"] == 1, st


@pytest.mark.parametrize("settled", [True, False], ids=["shown", "pending"])
def test_pointer_brushing_another_icon_hands_the_card_back_to_the_focused_one(am_pointer, settled):
    # Verifier round 1: hovering icon 3 while icon 1 held keyboard focus took
    # the card, and leaving 3 hid it for good - icon 1 kept focus with no card
    # and no description. Also while icon 1's own show was still pending.
    page, _ = am_pointer
    names = _names(page)
    _tab_to(page, 1)
    if settled:
        _wait_shown(page, names[1])
        _hover(page, 3)
        _wait_shown(page, names[3])
    else:
        _hover(page, 3)
        page.wait_for_timeout(100)
    page.mouse.move(0, 0)
    _wait_shown(page, names[1])
    page.wait_for_timeout(900)
    st = page.evaluate(_TIP_STATE)
    assert st["vis"] == "visible" and st["first"] == names[1], st
    assert st["active"] == 1, st
    assert st["described"][1] == "rc-item-tip", st
    assert [d for i, d in enumerate(st["described"]) if i != 1] == [None] * (len(names) - 1), st


def test_pointer_path_still_shows_and_hides(am_pointer):
    page, _ = am_pointer
    names = _names(page)
    _hover(page, 3)
    _wait_shown(page, names[3])
    page.mouse.move(0, 0)
    _wait_hidden(page, 2_000)


def test_a_clicked_icon_does_not_hold_the_card(am_pointer):
    page, _ = am_pointer
    names = _names(page)
    page.locator(ICON).nth(2).click()
    _wait_shown(page, names[2])
    assert page.evaluate(_TIP_STATE)["active"] == 2
    page.mouse.move(0, 0)
    _wait_hidden(page, 2_000)
    assert page.evaluate(_TIP_STATE)["active"] == 2


@pytest.mark.parametrize(
    "size,query",
    [((1920, 920), ""), ((923, 1280), ""), ((1920, 920), "&overlay=1")],
    ids=["dash-1920", "dash-923", "overlay-1920"],
)
def test_the_card_never_covers_its_icon(mock_server, pw_browser, size, query):
    ctx, page, errors = _open(pw_browser, mock_server, size=size, query=query)
    try:
        names = _names(page)
        for n in range(len(names)):
            _tab_to(page, n)
            _wait_shown(page, names[n])
            box = page.evaluate(
                "(n) => { const a = document.querySelectorAll('[data-radial-item]')[n].getBoundingClientRect();"
                " const t = document.querySelector('#rc-item-tip').getBoundingClientRect();"
                " return { a: [a.left, a.top, a.right, a.bottom], t: [t.left, t.top, t.right, t.bottom],"
                " vw: innerWidth, vh: innerHeight }; }",
                n,
            )
            a, t = box["a"], box["t"]
            overlap = min(a[2], t[2]) - max(a[0], t[0]) > 0.5 and min(a[3], t[3]) - max(a[1], t[1]) > 0.5
            assert not overlap, (n, box)
            assert t[0] >= 0 and t[1] >= 0 and t[2] <= box["vw"] and t[3] <= box["vh"], (n, box)
        assert not errors, errors
    finally:
        page.close()
        ctx.close()
