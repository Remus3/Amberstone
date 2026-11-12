"""
S144-U-363 (s144 uiux) - leaving Active Match closes the Daemon Slayer
row's build-order ring and its item card.

THE DEFECT. The ring (#rc-item-radial, web/js/lib/overlay_item_radial.js)
and the item card (#rc-item-tip, web/js/lib/overlay_tooltip.js) are
singletons mounted on <html>, outside every view. applyView (web/js/main.js)
closes the layers a view change leaves with no box (RM-1368,
escape_layers.js dismissStrandedLayers), but it asks the LAYER's own
element, and both of these keep their box whatever view is showing. So a
ring left open by a view change (Back, a hash change, or the state tick
routing the page off Active Match when a game ends) stayed painted over the
new view at z 2147483601, still acting on an item from a view nobody could
see, for good (still visible 1.5 s after the change, and open again on
return); a keyboard-opened ring kept focus on a wedge that has a box, so the
RM-1367 stranded-focus blur passed it by and Enter still worked it; and a
card shown by the pointer stayed up over the new view, still named by its
hidden icon's aria-describedby, until Chromium's boundary mouseleave plus
the 500 ms hide grace took it down (visible at +100 ms, gone at +600 ms).
Measured headless under ?ui_mock=1&mode=sr#active-match before the fix:
the 4 ring cases and the 2 pointer-card cases below red; the keyboard card
(its blur already hides it), the pending card and the controls passed.

THE RULING (docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md, S144-U-363). A layer may
name the control it hangs off (`anchor()`, escape_layers.js). A view change
also dismisses an open layer whose anchor is unrendered. The ring's anchor
is its icon - after a repaint the same item's icon, else the icon now at
its position - and the card's is the icon it is shown for. The dismissal
moves no focus anywhere visible; a ring that held focus drops it (as the
RM-1367 blur does) and opens closed on return. A BUILD-pane repaint under
an open ring is not a view change and leaves it open.

The state is read inside a hashchange listener added after main.js wired
its own, so it runs in the same dispatch right after the view applied.

S144-U-380 (S144-U-373 FUTURE 2): both pointer hovers go through _hover,
which proves the pointer rests on the icon (:hover) after the move. The
pending-card case asserts the card never shows, which a hover that never
reached the icon also satisfies: with that hover parked at (1, 1) instead
of on the icon it still passed.
"""

import pytest

from tests.snapshot_panels.test_item_radial_keyboard import _REBUILD, ICON, RADIAL, _focus_icon, _open

_LEAVE_AND_READ = """
(route) => new Promise((done) => {
  const read = () => {
    window.removeEventListener('hashchange', read);
    const r = document.querySelector('#rc-item-radial');
    const t = document.querySelector('#rc-item-tip');
    const a = document.activeElement;
    done({
      view: document.body.dataset.view,
      ring: r ? getComputedStyle(r).visibility : null,
      tip: t ? getComputedStyle(t).visibility : null,
      expanded: Array.from(document.querySelectorAll('[data-radial-item]'))
        .filter((el) => el.getAttribute('aria-expanded') === 'true').length,
      described: document.querySelectorAll('[aria-describedby="rc-item-tip"]').length,
      focusInRing: !!(a && r && r.contains(a)),
      focusBoxless: !!a && a !== document.body && a.getClientRects().length === 0,
    });
  };
  window.addEventListener('hashchange', read);
  if (route === 'back') history.back(); else location.hash = '#replay';
})
"""


def _page(pw_browser, mock_server, route):
    ctx, page, errors = _open(pw_browser, mock_server)
    if route == "back":
        # A history entry to go Back to: Replay, then Active Match again.
        page.evaluate("() => { location.hash = '#replay'; }")
        page.wait_for_function("() => document.body.dataset.view === 'replay'", timeout=10_000)
        page.evaluate("() => { location.hash = '#active-match'; }")
        page.wait_for_function("() => document.body.dataset.view === 'active-match'", timeout=10_000)
        page.wait_for_selector(ICON, state="visible", timeout=10_000)
    return ctx, page, errors


def _ring_open(page):
    return page.evaluate("() => getComputedStyle(document.querySelector('#rc-item-radial')).visibility") == "visible"


def _tip_visible(page):
    return page.evaluate(
        "() => { const t = document.querySelector('#rc-item-tip');"
        " return !!t && getComputedStyle(t).visibility === 'visible'; }"
    )


def _hover(page, n):
    """Rest the pointer on icon n and prove it is there (S144-U-380).

    locator.hover() scrolls the strip in (the dashboard draws it below the
    fold at 1920x920) and checks the hit target at the moment it moves; the
    :hover read afterwards proves the pointer still rests on the icon.
    """
    icon = page.locator(ICON).nth(n)
    icon.hover()
    assert icon.evaluate("el => el.matches(':hover')"), f"the pointer is not on icon {n}"


def _return(page):
    page.evaluate("() => { location.hash = '#active-match'; }")
    page.wait_for_function("() => document.body.dataset.view === 'active-match'", timeout=10_000)
    page.wait_for_selector(ICON, state="visible", timeout=10_000)


@pytest.mark.parametrize("route", ["hash", "back"])
@pytest.mark.parametrize("opener", ["keyboard", "right-click"])
def test_leaving_active_match_closes_the_ring(mock_server, pw_browser, opener, route):
    ctx, page, errors = _page(pw_browser, mock_server, route)
    try:
        if opener == "keyboard":
            _focus_icon(page, 1)
            page.keyboard.press("Enter")
        else:
            page.locator(ICON).nth(1).click(button="right")
        assert _ring_open(page), "the ring did not open; the pin below would be vacuous"
        st = page.evaluate(_LEAVE_AND_READ, route)
        assert st["view"] == "replay", st
        assert st["ring"] == "hidden", f"the ring stayed over Replay: {st}"
        assert st["expanded"] == 0, f"an icon still says its ring is open: {st}"
        # A keyboard ring held focus on a wedge: it must not keep it (the
        # wedge has a box, so the RM-1367 blur would pass it by).
        assert not st["focusInRing"], f"focus stayed on a closed ring's wedge: {st}"
        assert not st["focusBoxless"], f"focus left on an element with no box: {st}"
        _return(page)
        assert not _ring_open(page), "the ring was still open on return to Active Match"
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


@pytest.mark.parametrize("route", ["hash", "back"])
@pytest.mark.parametrize("shown_by", ["pointer", "keyboard"])
def test_leaving_active_match_hides_the_item_card(mock_server, pw_browser, shown_by, route):
    ctx, page, errors = _page(pw_browser, mock_server, route)
    try:
        if shown_by == "pointer":
            _hover(page, 2)
        else:
            _focus_icon(page, 2)
        page.wait_for_function(
            "() => { const t = document.querySelector('#rc-item-tip');"
            " return !!t && getComputedStyle(t).visibility === 'visible'; }",
            timeout=5_000,
        )
        st = page.evaluate(_LEAVE_AND_READ, route)
        assert st["view"] == "replay", st
        assert st["tip"] == "hidden", f"the item card stayed over Replay: {st}"
        assert st["described"] == 0, f"an icon still names the hidden card: {st}"
        assert not st["focusBoxless"], st
        _return(page)
        # Nothing re-arms on return: the card stays down until a new hover
        # or focus (the pointer is parked off the row).
        page.mouse.move(0, 0)
        page.wait_for_timeout(500)
        assert not _tip_visible(page), "the item card came back on return to Active Match"
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


def test_a_card_pending_when_the_view_changes_never_shows(mock_server, pw_browser):
    # Regression guard (passed on the prior tree): the hover arms the card
    # 350 ms ahead, and a view change inside that wait must not paint it
    # over Replay. Today Chromium's boundary mouseleave on the hidden icon
    # cancels the pending show; this pins that outcome, not the mechanism.
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        _hover(page, 2)
        assert not _tip_visible(page), "the card showed before the settle; the pin is vacuous"
        page.evaluate("() => { location.hash = '#replay'; }")
        page.wait_for_function("() => document.body.dataset.view === 'replay'", timeout=10_000)
        page.wait_for_timeout(600)
        assert not _tip_visible(page), "a card armed on Active Match showed over Replay"
        assert page.evaluate("() => document.querySelectorAll('[aria-describedby=\"rc-item-tip\"]').length") == 0
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


@pytest.mark.parametrize("opener", ["keyboard", "right-click"])
def test_a_build_repaint_under_an_open_ring_is_not_a_view_change(mock_server, pw_browser, opener):
    # Control: the repaint replaces the icon node, so the ring's anchor is
    # re-found (same item); an applyView on the SAME view must not close it.
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        if opener == "keyboard":
            _focus_icon(page, 1)
            page.keyboard.press("Enter")
        else:
            page.locator(ICON).nth(1).click(button="right")
        assert _ring_open(page)
        assert page.evaluate(_REBUILD), "the rebuild did not run; the control is vacuous"
        page.evaluate(
            "async () => { const m = await import('/js/lib/escape_layers.js');"
            " window.__u363 = m.dismissStrandedLayers(); }"
        )
        assert page.evaluate("() => window.__u363") == [], page.evaluate("() => window.__u363")
        assert _ring_open(page), "a repaint closed the ring"
        page.keyboard.press("Escape")
        assert not _ring_open(page)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


def test_an_open_ring_on_active_match_is_left_alone(mock_server, pw_browser):
    # Control: with nothing stranded, the dismissal pass names no layer.
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        page.locator(ICON).nth(0).click(button="right")
        assert _ring_open(page)
        got = page.evaluate("async () => (await import('/js/lib/escape_layers.js')).dismissStrandedLayers()")
        assert got == [], got
        assert _ring_open(page)
        assert page.locator(RADIAL).count() == 1
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
