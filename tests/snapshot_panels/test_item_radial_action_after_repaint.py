"""
S144-U-368 (s144 uiux) - a build-order ring action taken after the BUILD pane
repainted under the open ring renders from the latest inputs, not from the
inputs the ring opened with.

THE DEFECT. Each wedge of the Daemon Slayer row's build-order ring
(#rc-item-radial, web/js/lib/overlay_item_radial.js) writes the per-item
override and then calls the re-render hook the ring was OPENED with
(_onAction). That hook is the pane's _bmReRender closure
(web/js/panels/active_match.js _renderAmBuildBody), closed over that
render's inputs (p, ctx, lc, ownedIds). The ring stays open over a BUILD
repaint (S144-U-363, S144-U-367), and the next state tick repaints the pane
with new inputs, for example an item bought. A wedge action after that ran
the OLD closure: it cleared the signature and rendered the pane from the
inputs of the render the ring opened over, so the bought item went back to
unowned (no .bm-owned, no check, back in the plan order) until the next tick
repainted it again. Measured headless under ?ui_mock=1&mode=sr#active-match
(dashboard) and &overlay=1, before the fix: open the ring on Phantom Dancer,
repaint with Lord Dominik's Regards bought, press EARLY: Lord Dominik's
Regards lost .bm-owned (S144-U-367 FUTURE (1), read from code there,
measured here).

THE RULING (docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md, S144-U-368). The pane
keeps the newest inputs it was handed (every call, a signature
short-circuit included) and _bmReRender renders from those, so a hook from
any older render repaints the pane as the newest tick left it plus the
override. It holds whichever icon the ring opened from, whether or not the
ring's item is still in the row, and needs no hand-over between the ring
and the pane.
"""

import pytest

from tests.snapshot_panels.test_item_radial_keyboard import ICON, _focus_icon, _open

# The production repaint path (as _REBUILD in test_item_radial_keyboard): a
# stale stamp is what a changed input signature looks like to
# _renderAmBuildBody. ``buy`` adds one item id to the liveclient owned list,
# the way the next state tick carries a purchase.
_REPAINT = """async (buy) => {
    const m = await import('/js/panels/active_match.js');
    const fx = await (await fetch('/data/ui_mock/active_match_sr.json')).json();
    const lc = fx.liveclient ? JSON.parse(JSON.stringify(fx.liveclient)) : null;
    if (buy && lc) lc.owned_item_ids = m._amLiveclientOwnedIds(fx.liveclient).concat([String(buy)]);
    const body = document.querySelector('#view-active-match .bm-live').closest('[data-am-build-sig]');
    body.dataset.amBuildSig = 'stale-s144u368';
    m.renderActiveMatch(fx.coach || {}, {
        mode: fx.mode || 'sr',
        lcuPhase: fx.phase || 'InProgress',
        liveclient: lc,
    });
    return body.dataset.amBuildSig !== 'stale-s144u368';
}"""

_ROW = """() => Array.from(document.querySelectorAll('#view-active-match .bm-live .bm-strip [data-radial-item]'))
    .map((el) => ({ id: el.getAttribute('data-radial-item'), owned: el.classList.contains('bm-owned') }))"""

_RING = (
    "() => { const r = document.querySelector('#rc-item-radial'); return r ? getComputedStyle(r).visibility : null; }"
)

SURFACES = {"dashboard": "", "overlay": "&overlay=1"}


@pytest.fixture(params=list(SURFACES))
def am(request, mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, query=SURFACES[request.param])
    yield page, errors
    page.close()
    ctx.close()


def _owned(row):
    return [r["id"] for r in row if r["owned"]]


def _open_ring(page, opener, n):
    if opener == "keyboard":
        _focus_icon(page, n)
        page.keyboard.press("Enter")
    else:
        box = page.locator(ICON).nth(n).bounding_box()
        page.locator(ICON).nth(n).dispatch_event(
            "contextmenu",
            {"clientX": box["x"] + 10, "clientY": box["y"] + 10, "bubbles": True, "cancelable": True},
        )
    assert page.evaluate(_RING) == "visible", "the ring did not open"


def _act(page, opener, action):
    if opener == "keyboard":
        key = {"earlier": "ArrowUp", "later": "ArrowRight", "defer": "ArrowDown", "keep": "ArrowLeft"}[action]
        page.keyboard.press(key)
        page.keyboard.press("Enter")
    else:
        page.locator(f'#rc-item-radial .rc-radial-wedge[data-action="{action}"]').click()
    assert page.evaluate(_RING) == "hidden", "the wedge action did not close the ring"


@pytest.mark.parametrize("opener", ["keyboard", "right-click"])
@pytest.mark.parametrize("action", ["earlier", "later"])
def test_wedge_action_after_a_buy_repaint_keeps_the_buy(am, opener, action):
    page, errors = am
    row = page.evaluate(_ROW)
    ring_item, bought = row[1]["id"], row[2]["id"]
    assert bought not in _owned(row), f"the fixture already owns the item to buy; the case is vacuous: {row}"
    _open_ring(page, opener, 1)
    assert page.evaluate(_REPAINT, bought) is True, "the repaint did not run; the pin would be vacuous"
    after_buy = page.evaluate(_ROW)
    assert bought in _owned(after_buy), f"the repaint did not mark the buy owned; the case is vacuous: {after_buy}"
    assert page.evaluate(_RING) == "visible", "the repaint closed the ring"
    _act(page, opener, action)
    row = page.evaluate(_ROW)
    assert bought in _owned(row), f"the {action} action rendered from the inputs the ring opened with: {row}"
    assert ring_item in [r["id"] for r in row], row
    assert not errors, errors


def test_action_after_the_ring_item_left_the_row_keeps_the_buy(am):
    # The repaint both drops the ring's item (muted elsewhere) and carries a
    # buy: no icon of the ring's item is left to hand anything over, and the
    # action still renders the newest tick.
    page, errors = am
    row = page.evaluate(_ROW)
    ring_item, bought = row[1]["id"], row[2]["id"]
    _open_ring(page, "keyboard", 1)
    page.evaluate(
        "async (id) => { const m = await import('/js/lib/item_overrides.js'); m.silenceItem(id); }", ring_item
    )
    assert page.evaluate(_REPAINT, bought) is True
    after = page.evaluate(_ROW)
    assert ring_item not in [r["id"] for r in after] and bought in _owned(after), f"vacuous: {after}"
    _act(page, "keyboard", "earlier")
    row = page.evaluate(_ROW)
    assert bought in _owned(row), f"the action rendered from the inputs the ring opened with: {row}"
    assert ring_item not in [r["id"] for r in row], row
    assert not errors, errors


def test_action_with_no_repaint_still_reorders(am):
    # Regression guard: with no repaint under the ring, LATE moves the item
    # one slot back at once (the hook still repaints the pane).
    page, errors = am
    before = [r["id"] for r in page.evaluate(_ROW)]
    _open_ring(page, "keyboard", 1)
    _act(page, "keyboard", "later")
    after = [r["id"] for r in page.evaluate(_ROW)]
    assert after.index(before[1]) == 2 and after != before, f"LATE did not move the item: {before} -> {after}"
    assert not errors, errors
