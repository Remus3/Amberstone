"""
S144-U-367 (s144 uiux) - the item icon whose build-order ring is open keeps
saying so (aria-expanded "true") when the BUILD pane repaints under it.

THE DEFECT. A LIVE-row item icon is a menu button (S144-U-361): it carries
aria-expanded, "true" while its ring (#rc-item-radial,
web/js/lib/overlay_item_radial.js) is open. The BUILD pane repaints wholesale
on a signature change (web/js/panels/active_match.js _renderAmBuildBody,
build.innerHTML = ""), for example when the next state tick carries a new
item buy, and installItemRadial builds every new icon with aria-expanded
"false". The ring itself stays open over the repaint (S144-U-363), so after
it no icon in the page said its menu was open: a screen reader on the ring's
item heard "collapsed" while the ring was up and still acting on that item.
Measured headless under ?ui_mock=1&mode=sr#active-match (dashboard) and
&overlay=1, before the fix: after the production stale-signature repaint
the open ring's item had aria-expanded "false" and no icon in the page had
"true" (S144-U-363 FUTURE (1), read from code there, measured here).

THE RULING (docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md, S144-U-367). After the
repaint, the pane hands the open ring its new icon: the icon of the SAME
item (data-radial-item), never the icon now at its old position (that is
another item, which the ring does not act on). That icon says "true" and
becomes the ring's anchor, so the close sets it back to "false" and a
keyboard close returns focus to it. When the ring's item is no longer in the
row, no icon says "true"; the close still hands focus back as before (the
icon now at the old position, S144-U-361).
"""

import pytest

from tests.snapshot_panels.test_item_radial_keyboard import _REBUILD, ICON, _focus_icon, _open

_STATE = """() => {
  const r = document.querySelector('#rc-item-radial');
  const exp = Array.from(document.querySelectorAll('[data-radial-item]'))
    .filter((el) => el.getAttribute('aria-expanded') === 'true');
  const a = document.activeElement;
  return {
    ring: r ? getComputedStyle(r).visibility : null,
    expanded: exp.map((el) => el.getAttribute('data-radial-item')),
    active: a && a.getAttribute ? a.getAttribute('data-radial-item') : null,
    activeInRing: !!(a && r && r.contains(a)),
  };
}"""

SURFACES = {"dashboard": "", "overlay": "&overlay=1"}


def _open_ring(page, opener, n=1):
    """Open the ring on LIVE icon n; return that icon's item id."""
    item = page.locator(ICON).nth(n).get_attribute("data-radial-item")
    if opener == "keyboard":
        _focus_icon(page, n)
        page.keyboard.press("Enter")
    else:
        # The contextmenu event alone (no pointer travel): the overlay strip
        # moves after load, and a pointer path is not what this pins.
        box = page.locator(ICON).nth(n).bounding_box()
        page.locator(ICON).nth(n).dispatch_event(
            "contextmenu",
            {"clientX": box["x"] + 10, "clientY": box["y"] + 10, "bubbles": True, "cancelable": True},
        )
    st = page.evaluate(_STATE)
    assert st["ring"] == "visible" and st["expanded"] == [item], f"the ring did not open as expected: {st}"
    return item


@pytest.fixture(params=list(SURFACES))
def am(request, mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, query=SURFACES[request.param])
    yield page, errors
    page.close()
    ctx.close()


@pytest.mark.parametrize("opener", ["keyboard", "right-click"])
def test_repaint_under_an_open_ring_keeps_its_item_expanded(am, opener):
    page, errors = am
    item = _open_ring(page, opener)
    for n in (1, 2):
        assert page.evaluate(_REBUILD) is True, "the rebuild did not run; the pin would be vacuous"
        st = page.evaluate(_STATE)
        assert st["ring"] == "visible", f"repaint {n} closed the ring: {st}"
        assert st["expanded"] == [item], f"after repaint {n} the open ring's item is not the expanded icon: {st}"
    page.keyboard.press("Escape")
    st = page.evaluate(_STATE)
    assert st["ring"] == "hidden", st
    assert st["expanded"] == [], f"an icon still says its ring is open after Escape: {st}"
    if opener == "keyboard":
        assert st["active"] == item, f"the keyboard close did not return focus to the item's icon: {st}"
    else:
        assert not st["activeInRing"], st
    assert not errors, errors


def test_wedge_action_after_a_repaint_leaves_no_icon_expanded(am):
    # Regression guard: EARLY rebuilds the row itself (the ring's re-render
    # hook) and then closes; the moved item's icon gets focus and no icon
    # keeps "true".
    page, errors = am
    item = _open_ring(page, "keyboard")
    assert page.evaluate(_REBUILD) is True
    assert page.evaluate(_STATE)["activeInRing"], "focus left the ring on the repaint"
    page.keyboard.press("Enter")  # focus is on EARLY
    st = page.evaluate(_STATE)
    assert st["ring"] == "hidden", st
    assert st["expanded"] == [], f"an icon still says its ring is open after the action: {st}"
    assert st["active"] == item, st
    assert not errors, errors


@pytest.mark.parametrize("opener", ["keyboard", "right-click"])
def test_ring_item_gone_after_repaint_marks_no_other_icon(am, opener):
    # The repaint drops the ring's item from the LIVE row (muted elsewhere):
    # the icon now at its old position is another item and must not claim
    # the ring.
    page, errors = am
    item = _open_ring(page, opener)
    page.evaluate("async (id) => { const m = await import('/js/lib/item_overrides.js'); m.silenceItem(id); }", item)
    assert page.evaluate(_REBUILD) is True
    ids = page.eval_on_selector_all(ICON, "els => els.map(e => e.getAttribute('data-radial-item'))")
    assert item not in ids and len(ids) >= 2, f"the mute did not drop the item; the case is vacuous: {ids}"
    st = page.evaluate(_STATE)
    assert st["ring"] == "visible", st
    assert st["expanded"] == [], f"another item's icon claims the open ring: {st}"
    page.keyboard.press("Escape")
    st = page.evaluate(_STATE)
    assert st["ring"] == "hidden" and st["expanded"] == [], st
    if opener == "keyboard":
        # S144-U-361 unchanged: the icon now at the old position takes focus.
        assert st["active"] == ids[1], st
    assert not errors, errors
