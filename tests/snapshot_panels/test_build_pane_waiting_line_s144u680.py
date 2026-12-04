"""
tests/snapshot_panels/test_build_pane_waiting_line_s144u680.py
S144-U-680 (lane uiux, s144): the Active Match BUILD pane's "waiting for live
data..." line no longer depends on when the item NAME index lands.

THE DEFECT. The BUILD pane's picks and orders are keyed on the coach row's
champion. On an unmarked row whose coach has not named a champion yet, the
pane draws no build module. The empty line's old condition was "no picks and
no owned items", and the owned item NAMES resolve only once the items index
(web/js/lib/items_index.js ITEMS) lands. So the same row painted two ways:
- first paint before the index landed: "BUILD waiting for live data...",
  which the retain-last-good guard then kept after the names resolved, so the
  line was off its own rule (S144-U-680 as filed by cycle 630);
- any paint after the index landed (an emptied pane, the R27 reshow, leaving
  the TFT fallback): a status-less pane, no line at all, for as long as the
  coach named no champion. Measured headless before the fix on the served
  Arena row below: the pane's status lines were [].

THE RULING (docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md, S144-U-680). "Waiting"
is still true once the owned names resolve: owned items alone draw nothing in
this pane, and the picks and orders it waits for arrive with the coach's
champion. So the line shows whenever the module is not drawn, the same
condition the policy-off line already uses (S144-U-679), and with a drawn
module it keeps its old condition. The anti-flicker contract is unchanged:
a real paint is still retained on an empty tick.

The row is S144-U-678's served Arena row with the coaching_disabled mark
removed: the recorded served row, its own game's derived liveclient
(owned_item_ids present) and a coach with no champion.
"""
from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_policy_disabled_build_pane_s144u679 import (
    _LINES,
    _TICK,
    _unmarked,
)
from tests.snapshot_panels.test_policy_disabled_call_pane_s144u678 import (
    _served_disabled,
)

_WAITING = "BUILD waiting for live data..."

# Wait for the items NAME index, then report whether the row's own owned ids
# resolve to names through it (the precondition of the defect).
_NAMES_READY = """async (lc) => {
    const ix = await import('/js/lib/items_index.js');
    const t0 = Date.now();
    while (!ix.ITEMS.ready && Date.now() - t0 < 8000) {
        await new Promise((r) => setTimeout(r, 50));
    }
    const ids = (lc && lc.owned_item_ids) || [];
    return ids.map((id) => ix.ITEMS.byId[String(id)] || '').filter(Boolean);
}"""

# Empty the pane the way an outer hide path does (innerHTML cleared, sig and
# empty stamp dropped), so the next tick is a first paint again.
_EMPTY_PANE = """() => {
    const b = document.getElementById('am-build-body');
    b.innerHTML = '';
    delete b.dataset.amBuildSig;
    delete b.dataset.amBuildEmpty;
}"""

_STAMP = ("() => document.getElementById('am-build-body')"
          ".dataset.amBuildEmpty || null")

_MODULE = ("() => document.querySelectorAll("
           "'#am-build-body .bm-module').length")


def _open(pw_browser, mock_server, data):
    mock_server._store["data"] = data
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + "/#active-match",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "(document.getElementById('am-sub')?.textContent || '')"
        ".indexOf('phase InProgress') >= 0"
        " && document.getElementById('am-build-body')"
        ".dataset.amBuildSig !== undefined",
        timeout=10_000)
    return ctx, page, errors


def _row(monkeypatch) -> dict:
    d = _unmarked(_served_disabled(monkeypatch))
    assert not d["coach"].get("champion"), d["coach"].get("champion")
    assert d["liveclient"].get("owned_item_ids"), "row carries no owned ids"
    return d


def test_a_paint_after_the_names_resolve_still_says_waiting(
        mock_server, pw_browser, monkeypatch):
    """The defect: once the index has landed, a fresh paint of the same row
    had no status line at all."""
    d = _row(monkeypatch)
    ctx, page, errors = _open(pw_browser, mock_server, d)
    try:
        names = page.evaluate(_NAMES_READY, d["liveclient"])
        assert names, "precondition: the owned ids resolve to names"
        page.evaluate(_EMPTY_PANE)
        page.evaluate(_TICK, [d["coach"], d["liveclient"]])
        assert page.evaluate(_MODULE) == 0
        assert page.evaluate(_LINES) == [["build", _WAITING]]
        assert page.evaluate(_STAMP) == "waiting"
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]


def test_the_kept_line_is_the_one_the_rule_draws(mock_server, pw_browser,
                                                 monkeypatch):
    """The retain guard keeps the first paint's line through the names
    landing; a forced repaint (sig cleared, the rc:items-ready path) and a
    repaint from an emptied pane both draw the same line, so what is kept is
    what the rule says."""
    d = _row(monkeypatch)
    ctx, page, errors = _open(pw_browser, mock_server, d)
    try:
        assert page.evaluate(_NAMES_READY, d["liveclient"])
        page.evaluate(_TICK, [d["coach"], d["liveclient"]])
        kept = page.evaluate(_LINES)
        page.evaluate(
            "() => { document.getElementById('am-build-body')"
            ".dataset.amBuildSig = '';"
            " document.dispatchEvent(new CustomEvent('rc:items-ready')); }")
        forced = page.evaluate(_LINES)
        page.evaluate(_EMPTY_PANE)
        page.evaluate(_TICK, [d["coach"], d["liveclient"]])
        fresh = page.evaluate(_LINES)
        assert kept == forced == fresh == [["build", _WAITING]], (
            kept, forced, fresh)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]


def test_a_real_paint_is_still_retained_on_an_empty_tick(mock_server,
                                                         pw_browser,
                                                         monkeypatch):
    """Anti-flicker control (2026-06-29): a pane holding the build module
    keeps it when a tick arrives with no champion, and no waiting line is
    added under it."""
    d = _row(monkeypatch)
    ctx, page, errors = _open(pw_browser, mock_server, d)
    try:
        assert page.evaluate(_NAMES_READY, d["liveclient"])
        coach = dict(d["coach"])
        coach["champion"] = "Garen"
        coach["daemon_slayer_picks"] = [
            {"id": 3071, "name": "Black Cleaver", "delta": 12.5}]
        page.evaluate(_EMPTY_PANE)
        page.evaluate(_TICK, [coach, d["liveclient"]])
        assert page.evaluate(_MODULE) == 1
        page.evaluate(_TICK, [d["coach"], d["liveclient"]])
        assert page.evaluate(_MODULE) == 1
        assert _WAITING not in str(page.evaluate(_LINES))
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
