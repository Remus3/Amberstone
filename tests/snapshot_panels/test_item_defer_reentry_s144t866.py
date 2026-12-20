"""
RM-1515 (s144 true-audit, cycle 866) - an item sunk by the build ring's DEFER
wedge comes back to its place once one more item is finished.

The wedge is named "Defer - move this item to the back once", but nothing on
the page ever cleared the flag, so the item stayed last for the whole match.
The store half is pinned by tests/test_item_overrides_defer_reentry_s144t866.py;
this drives the real ring and the real BUILD render, and checks what counts as
a finished item: a 2000 gold item does, a potion or a component does not, and
an owned list read before the item costs have landed says nothing.
"""

import pytest

from tests.snapshot_panels.test_item_radial_action_after_repaint import (
    _REPAINT,
    _ROW,
    SURFACES,
    _act,
    _open_ring,
)
from tests.snapshot_panels.test_item_radial_keyboard import _open

POTION = "2003"
COMPONENT = "1038"  # B. F. Sword, 1300 g
FINISHED = "3089"  # Rabadon's Deathcap, 3500 g; not in the fixture's row

_COSTS = """async (ids) => {
    const { ITEM_COSTS } = await import('/js/lib/items_index.js');
    return ITEM_COSTS.ready ? ids.map((i) => ITEM_COSTS.byId[i]) : null;
}"""

# Swap the cost table out, as before its fetch lands, or back in.
_SET_COSTS = """async (on) => {
    const { ITEM_COSTS } = await import('/js/lib/items_index.js');
    if (!on) { window.__costs866 = ITEM_COSTS.byId; ITEM_COSTS.byId = {}; ITEM_COSTS.ready = false; }
    else { ITEM_COSTS.byId = window.__costs866; ITEM_COSTS.ready = true; }
}"""


@pytest.fixture(params=list(SURFACES))
def am(request, mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, query=SURFACES[request.param])
    # s201 landing merge: import once, then poll a SYNC predicate (s172 guard).
    page.evaluate("""async () => {
        const m = await import('/js/lib/items_index.js');
        window.__itemCosts866 = m.ITEM_COSTS;
    }""")
    page.wait_for_function("() => window.__itemCosts866.ready")
    yield page, errors
    page.close()
    ctx.close()


def _ids(page):
    return [r["id"] for r in page.evaluate(_ROW)]


def _defer_second_icon(page):
    before = _ids(page)
    _open_ring(page, "right-click", 1)
    _act(page, "right-click", "defer")
    assert _ids(page)[-1] == before[1] != before[-1], "DEFER did not sink the item"
    return before


def test_the_deferred_item_comes_back_after_one_finished_item(am):
    page, errors = am
    costs = page.evaluate(_COSTS, [POTION, COMPONENT, FINISHED])
    assert costs[0] < 2000 and costs[1] < 2000 <= costs[2], f"vacuous: {costs}"
    before = _defer_second_icon(page)
    assert FINISHED not in before, "vacuous: the bought item is in the row"
    for bought in (None, POTION, COMPONENT):
        assert page.evaluate(_REPAINT, bought) is True
        assert _ids(page)[-1] == before[1], f"{bought} ended the defer"
    assert page.evaluate(_REPAINT, FINISHED) is True
    assert _ids(page) == before, "the deferred item did not come back"
    assert not errors, errors


def test_items_owned_before_the_costs_land_are_not_a_completion(am):
    page, errors = am
    page.evaluate(_SET_COSTS, False)
    # Drop the count already read: a page loaded before its cost table.
    page.evaluate("async () => (await import('/js/lib/item_overrides.js')).clearItemOverrides()")
    assert page.evaluate(_REPAINT, FINISHED) is True
    before = _defer_second_icon(page)
    page.evaluate(_SET_COSTS, True)
    assert page.evaluate(_REPAINT, FINISHED) is True
    assert _ids(page)[-1] == before[1], "an item owned all along ended the defer"
    assert not errors, errors


# One tick with the inventory missing from both feeds.
_NO_INVENTORY = """async () => {
    const m = await import('/js/panels/active_match.js');
    const fx = await (await fetch('/data/ui_mock/active_match_sr.json')).json();
    const lc = { ...fx.liveclient, owned_item_ids: [], owned_items: [], allPlayers: [] };
    const coach = { ...fx.coach, items: [], items_display: '' };
    const body = document.querySelector('#view-active-match .bm-live').closest('[data-am-build-sig]');
    m.renderActiveMatch(coach, { mode: 'sr', lcuPhase: 'InProgress', liveclient: lc });
    return JSON.parse(body.dataset.amBuildSig).oi;
}"""


def test_a_tick_without_an_inventory_is_not_a_sale(am):
    page, errors = am
    assert page.evaluate(_REPAINT, FINISHED) is True
    before = _defer_second_icon(page)
    assert page.evaluate(_NO_INVENTORY) == [], "vacuous: the pane still read an inventory"
    assert page.evaluate(_REPAINT, FINISHED) is True
    assert _ids(page)[-1] == before[1], "the item owned all along ended the defer"
    assert not errors, errors
