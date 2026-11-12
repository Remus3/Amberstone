"""Escape pressed inside the item card's settle cancels the pending show (S144-U-365).

THE DEFECT (S144-U-362 FUTURE 3, the verifier's round-2 advisory there).
web/js/lib/overlay_tooltip.js shows the Daemon Slayer item card
(#rc-item-tip) 350 ms after the pointer settles on, or keyboard focus
reaches, a LIVE-row icon. Its escape_layers.js layer is open only while
the card is visible, so an Escape pressed inside that settle reached no
layer and changed nothing: the card appeared anyway, after the user had
already said no (measured headless under ?ui_mock=1&mode=sr#active-match:
Tab onto an icon or hover it, press Escape at once, the card is visible
700 ms later and the icon names it in aria-describedby).

THE RULING (docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md, S144-U-365). An Escape
that no layer took cancels a pending card show: the card never appears for
that trigger, focus stays on the icon, and the press is NOT consumed (a
pending card is not on screen, so it does not outrank what is; the press
goes on to the page's own Escape chain exactly as before). The card comes
back only from a new trigger (the next focus, or the pointer leaving and
re-entering), as after an Escape on a shown card. An Escape a layer took
(the build-order ring's close, which hands focus back to the icon and
re-arms its card) leaves the re-armed show alone.

WHAT IS MEASURED (headless Chromium, DOM + focus + computed style): the
card's visibility and the icon's aria-describedby 700 ms after an Escape in
the settle, for keyboard focus and for the pointer; whether the press
reached a bubble-phase window listener unconsumed; the next trigger still
showing a card; the overlay shell (&overlay=1) behaving the same; and, as
regression guards, a card already up for one icon while the pointer settles
on another, and the ring's Escape close bringing the card back.

S144-U-380 (S144-U-373 FUTURE 2): every hover goes through _hover, which
proves the pointer rests on the icon (:hover) after the move. Three pointer
cases lean on a hover whose card must stay down, which a hover that never
reached the icon also satisfies: with those hovers parked at (1, 1) instead
of on the icon, the pointer-settle case, the cancelled half of the
next-trigger case and the pending-icon half of the shown-card case all
still passed, on the dashboard and in the overlay shell (6/6).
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

_TIP_STATE = """() => {
    const t = document.querySelector('#rc-item-tip');
    const a = document.activeElement;
    const icons = Array.from(document.querySelectorAll('[data-radial-item]'));
    return {
        vis: t ? getComputedStyle(t).visibility : 'absent',
        first: t && t.firstElementChild ? t.firstElementChild.textContent : null,
        active: icons.indexOf(a),
        described: icons.map((e) => e.getAttribute('aria-describedby')),
    };
}"""

# A bubble-phase window listener sees what the page's own Escape chain sees.
_RECORD_ESCAPES = (
    "() => { window.__u365 = []; window.addEventListener('keydown',"
    " (e) => { if (e.key === 'Escape') window.__u365.push(e.defaultPrevented); }); }"
)


def _wait_layout_settled(page):
    """Wait until the first icon holds its place for 300 ms.

    The overlay shell moves the strip shortly after load (measured: a hover
    placed at once got its mouseleave about 100 ms later with the pointer
    still), which would cancel a pointer show on its own and pass a pointer
    case for the wrong reason.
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
        page.evaluate(_RECORD_ESCAPES)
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


def _hover(page, n):
    """Rest the pointer on icon n and prove it is there (S144-U-380).

    locator.hover() checks the hit target at the moment it moves; the :hover
    read afterwards proves the pointer still rests on the icon, so a case
    that asserts the card stays down cannot pass on a hover that missed.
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


def _assert_stays_down(page, active):
    page.wait_for_timeout(_PAST_SETTLE_MS)
    st = page.evaluate(_TIP_STATE)
    assert st["vis"] in ("hidden", "absent"), st
    assert st["active"] == active, st
    assert st["described"] == [None] * len(st["described"]), st


def test_escape_in_the_keyboard_settle_cancels_the_card_and_passes_through(am):
    page, errors = am
    names = _names(page)
    assert len(names) >= 3 and all(names), names
    _tab_to(page, 1)
    page.keyboard.press("Escape")
    _assert_stays_down(page, 1)
    # Nothing on screen took the press: the page's own chain still gets it.
    assert page.evaluate("() => window.__u365") == [False]
    assert not errors, errors


def test_escape_in_the_pointer_settle_cancels_the_card_and_passes_through(am):
    page, errors = am
    names = _names(page)
    assert all(names), names
    _hover(page, 2)
    page.keyboard.press("Escape")
    _assert_stays_down(page, -1)
    assert page.evaluate("() => window.__u365") == [False]
    assert not errors, errors


def test_the_next_trigger_still_shows_a_card(am):
    page, _ = am
    names = _names(page)
    # Keyboard: cancelled on icon 1, the Tab to icon 2 shows icon 2's card.
    _tab_to(page, 1)
    page.keyboard.press("Escape")
    page.keyboard.press("Tab")
    _wait_shown(page, names[2])
    st = page.evaluate(_TIP_STATE)
    assert st["active"] == 2 and st["described"][2] == "rc-item-tip", st
    # Pointer: cancelled on icon 0, leaving and re-entering shows it again.
    page.keyboard.press("Shift+Tab")
    _hover(page, 0)
    page.keyboard.press("Escape")
    page.mouse.move(0, 0)
    page.wait_for_timeout(_PAST_SETTLE_MS)
    _hover(page, 0)
    _wait_shown(page, names[0])


def test_a_shown_card_with_another_pending_takes_the_escape(am):
    # Regression guard: the card is up for icon 0 while the pointer settles
    # on icon 3. The visible card is the layer: the press is consumed, the
    # card goes down, and icon 3's pending show never lands either.
    page, _ = am
    names = _names(page)
    _hover(page, 0)
    _wait_shown(page, names[0])
    _hover(page, 3)
    page.keyboard.press("Escape")
    _assert_stays_down(page, -1)
    assert page.evaluate("() => window.__u365") == [True]


def test_the_ring_escape_close_still_brings_the_card_back(am):
    # Regression guard: the ring's own Escape close hands focus back to the
    # icon, which re-arms its card; that press was taken by the ring's layer
    # and must not also cancel the re-armed show.
    page, _ = am
    names = _names(page)
    _tab_to(page, 1)
    page.keyboard.press("Enter")
    page.wait_for_function(
        "() => document.activeElement && document.activeElement.getAttribute('data-action') === 'earlier'",
        timeout=2_000,
    )
    page.keyboard.press("Escape")
    _wait_shown(page, names[1])
    st = page.evaluate(_TIP_STATE)
    assert st["active"] == 1 and st["described"][1] == "rc-item-tip", st
    assert page.evaluate("() => window.__u365") == [True]
