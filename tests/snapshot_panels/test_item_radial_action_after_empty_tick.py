"""
S144-U-369 (s144 uiux) - a build-order ring action taken right after a
transient empty tick still shows its override at once.

THE DEFECT. The BUILD pane keeps its painted rows through a transient empty
tick (web/js/panels/active_match.js _renderAmBuildBody, the retain-last-good
guard _shouldRetainBuild: a coach payload with no champion and nothing to
paint leaves the pane as it was, so it never blanks for a tick). S144-U-368
made the pane's re-render hook (_bmReRender, the one a wedge of the Daemon
Slayer row's build-order ring calls) render from the NEWEST inputs the pane
was handed (_AM_BUILD_LATEST), and those were written on every call, the
retained empty tick included. A wedge action right after such a tick
re-rendered from the empty inputs, the guard kept the pane as it was, and
the override the user had just chosen did not show: the ring closed and
nothing moved until the next good tick (S144-U-368 FUTURE (1), read from
code there). Measured headless under ?ui_mock=1&mode=sr#active-match
(dashboard) and &overlay=1, before the fix: open the ring on the second
icon, render an empty coach tick through renderActiveMatch (the pane is
kept), press LATE: the row order was unchanged.

THE RULING (docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md, S144-U-369). The pane
keeps only inputs that paint: a call the retain-last-good guard keeps the
pane through is not recorded as the newest inputs, so the hook renders from
the last tick the pane really shows. A signature short-circuit is still
recorded (it paints the same thing).
"""

import pytest

from tests.snapshot_panels.test_item_radial_action_after_repaint import _REPAINT, _ROW, _RING, _act, _open_ring, _owned
from tests.snapshot_panels.test_item_radial_keyboard import _open

# The production empty tick: renderActiveMatch with a coach payload that has
# no champion (the transient tick the retain-last-good guard exists for),
# the liveclient block kept or dropped. Returns whether the pane was kept
# as it was (same stamp, same markup), so a case can prove the guard ran.
_EMPTY_TICK = """async (keepLc) => {
    const m = await import('/js/panels/active_match.js');
    const fx = await (await fetch('/data/ui_mock/active_match_sr.json')).json();
    const body = document.querySelector('#view-active-match .bm-live').closest('[data-am-build-sig]');
    const sig = body.dataset.amBuildSig;
    const html = body.innerHTML;
    m.renderActiveMatch({}, {
        mode: fx.mode || 'sr',
        lcuPhase: fx.phase || 'InProgress',
        liveclient: keepLc ? (fx.liveclient || null) : null,
    });
    return body.dataset.amBuildSig === sig && body.innerHTML === html;
}"""

SURFACES = {"dashboard": "", "overlay": "&overlay=1"}


@pytest.fixture(params=list(SURFACES))
def am(request, mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, query=SURFACES[request.param])
    yield page, errors
    page.close()
    ctx.close()


def _ids(page):
    return [r["id"] for r in page.evaluate(_ROW)]


def _empty_tick(page, keep_lc=True, ring=True):
    before = _ids(page)
    assert page.evaluate(_EMPTY_TICK, keep_lc) is True, "the empty tick did not keep the pane; the case is vacuous"
    assert _ids(page) == before, "the empty tick changed the row"
    if ring:
        assert page.evaluate(_RING) == "visible", "the empty tick closed the ring"


def _moved(before, after, action):
    item = before[1]
    want = 0 if action == "earlier" else 2
    return after.index(item) == want if item in after else False


@pytest.mark.parametrize("opener", ["keyboard", "right-click"])
@pytest.mark.parametrize("action", ["earlier", "later"])
def test_wedge_action_after_an_empty_tick_shows_at_once(am, opener, action):
    page, errors = am
    before = _ids(page)
    _open_ring(page, opener, 1)
    _empty_tick(page)
    _act(page, opener, action)
    after = _ids(page)
    assert _moved(before, after, action), f"the {action} action after an empty tick did not show: {before} -> {after}"
    assert not errors, errors


def test_empty_tick_with_no_liveclient_then_action(am):
    # The empty tick drops the liveclient block too (a mode blip).
    page, errors = am
    before = _ids(page)
    _open_ring(page, "keyboard", 1)
    _empty_tick(page, keep_lc=False)
    _act(page, "keyboard", "later")
    after = _ids(page)
    assert _moved(before, after, "later"), f"LATE after an empty tick did not show: {before} -> {after}"
    assert not errors, errors


def test_buy_then_empty_tick_then_action_keeps_the_buy(am):
    # S144-U-368 with an empty tick in between: the action renders from the
    # last tick the pane shows (the one carrying the buy), not the empty one
    # and not the one the ring opened with.
    # EARLY, not LATE: after the buy the ring's item would swap with the
    # bought one, which the owned partition already shows first, so a LATE
    # here moves nothing visible.
    page, errors = am
    row = page.evaluate(_ROW)
    first, ring_item, bought = row[0]["id"], row[1]["id"], row[2]["id"]
    assert bought not in _owned(row), f"the fixture already owns the item to buy; the case is vacuous: {row}"
    _open_ring(page, "keyboard", 1)
    assert page.evaluate(_REPAINT, bought) is True, "the repaint did not run; the pin would be vacuous"
    shown = _ids(page)
    assert bought in _owned(page.evaluate(_ROW)), "the repaint did not mark the buy owned; the case is vacuous"
    assert shown.index(first) < shown.index(ring_item), f"vacuous: {shown}"
    _empty_tick(page)
    _act(page, "keyboard", "earlier")
    row = page.evaluate(_ROW)
    ids = [r["id"] for r in row]
    assert bought in _owned(row), f"the action dropped the buy: {row}"
    assert ids.index(ring_item) < ids.index(first), f"EARLY after the empty tick did not show: {shown} -> {ids}"
    assert not errors, errors


def test_good_tick_after_an_empty_tick_still_paints(am):
    # Regression guard: the empty tick is not remembered, and the next good
    # tick (here one carrying a buy) still repaints the pane.
    page, errors = am
    row = page.evaluate(_ROW)
    bought = row[2]["id"]
    _empty_tick(page, ring=False)
    assert page.evaluate(_REPAINT, bought) is True
    assert bought in _owned(page.evaluate(_ROW)), "the good tick after an empty tick did not paint"
    assert not errors, errors
