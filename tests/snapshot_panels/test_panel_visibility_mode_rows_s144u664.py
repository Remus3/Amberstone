"""
tests/snapshot_panels/test_panel_visibility_mode_rows_s144u664.py
S144-U-664 (session 144, lane uiux): the Settings PANEL VISIBILITY card
lists a panel's row only on the tabs where that panel can be drawn.

THE DEFECT. buildPanelVisibilitySettings (web/js/panels/panel_visibility.js)
listed all eight registry rows on every context tab. Four of the eight
panels are hidden by their own renderer in some modes, whatever the pref:
- Ward Heatmap (#am-ward-heat): _renderWardHeatTick hides it in ARAM and
  Arena (R30, S144-U-663) and the TFT fallback path hides it in TFT;
- Spike Curve / Spike Markers (#am-spike-curve, #am-spike-markers): hidden
  in TFT (no _SPK_MODE_MAP entry for tft); since S144-U-665 the curve is
  hidden in Arena too (its route takes a 5 v 5 roster only);
- ARAM Balance Grid (#aram-balance-panel): aram_balance.js draws it only
  in ARAM and hides it in every other mode, out of game included.
So the ARAM / ARENA tabs offered a Ward Heatmap checkbox, the TFT tab
offered three dead checkboxes, and four tabs offered ARAM Balance Grid.
Unticking one stamped data-pv-hidden on a node that was already hidden;
the operator saw nothing change. S144-U-263 retired rows dead in EVERY
context; this is the same defect per context.

THE FIX. A registry entry may carry `contexts`, the tabs where its
renderer can draw it. The card lists a row only on those tabs, and
applyPanelVisibility never hides a panel in a context its row is not
offered in, so a pref stored before this change (or a premise that later
turns false) can never strand a panel hidden with no box to undo it.
Out of game the Active Match view still lays out the ward strip and the
spike curve (measured below), so OUT-OF-GAME keeps those rows.

Reverses if: a renderer starts drawing one of these panels in a mode it
is listed as absent from (the premise test fails first).
"""
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

VIEWPORT = {"width": 1920, "height": 920}

CONTEXTS = ["in-game-sr", "in-game-aram", "in-game-arena", "in-game-tft",
            "out-game"]
REGISTRY = [
    "coach-decisions", "session-trend", "lm-tc-table", "hpgr-tc-table",
    "am-spike-curve", "am-spike-markers", "am-ward-heat",
    "aram-balance-panel",
]
# Panel -> the contexts its row is NOT offered in.
ABSENT = {
    "am-ward-heat": {"in-game-aram", "in-game-arena", "in-game-tft"},
    "am-spike-curve": {"in-game-arena", "in-game-tft"},
    "am-spike-markers": {"in-game-tft"},
    "aram-balance-panel": {"in-game-sr", "in-game-arena", "in-game-tft",
                           "out-game"},
}
_MODE_OF = {"in-game-sr": "sr", "in-game-aram": "aram",
            "in-game-arena": "arena", "in-game-tft": "tft"}


def _expected_rows(context):
    return [p for p in REGISTRY if context not in ABSENT.get(p, set())]


def _boxes(pw_browser, mock_server, query):
    """Render the Active Match view and report which gated panels have a
    layout box once the renderers have run."""
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True, viewport=VIEWPORT)
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(mock_server.url + "/" + query + "#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        # TFT and out-of-game draw no map shell, so wait for the view, then
        # for a few state ticks so every renderer has run its mode gate.
        page.wait_for_function(
            "document.body.dataset.view === 'active-match'"
            " && document.getElementById('am-ward-heat')",
            timeout=10_000)
        page.wait_for_timeout(3000)
        got = page.evaluate("""(ids) => {
          const out = {};
          for (const id of ids) {
            const n = document.getElementById(id);
            out[id] = !!n && n.getClientRects().length > 0;
          }
          return out;
        }""", list(ABSENT))
    finally:
        page.close()
        ctx.close()
        mock_server._store["data"] = {}
    assert not errors, errors[:3]
    return got


@pytest.mark.parametrize("context", list(_MODE_OF))
def test_premise_each_gated_panel_draws_only_where_its_row_is(
        context, mock_server, pw_browser):
    got = _boxes(pw_browser, mock_server, f"?ui_mock=1&mode={_MODE_OF[context]}")
    for pid, absent in ABSENT.items():
        if context in absent:
            assert got[pid] is False, (context, pid, got)
    # Positive controls: the mode each panel is FOR draws it.
    if context == "in-game-sr":
        assert got["am-ward-heat"] and got["am-spike-curve"], got
    if context == "in-game-aram":
        assert got["aram-balance-panel"] and got["am-spike-curve"], got


def test_premise_out_of_game_lays_out_the_ward_strip_and_curve(
        mock_server, pw_browser):
    got = _boxes(pw_browser, mock_server, "")
    assert got["am-ward-heat"] is True, got
    assert got["am-spike-curve"] is True, got
    assert got["aram-balance-panel"] is False, got


@pytest.fixture
def settings_page(mock_server, pw_browser):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True, viewport=VIEWPORT)
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + "/?ui_mock=1#settings",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "document.body.dataset.view === 'settings' && "
        "document.querySelector('#panel-visibility-card .pv-cell') !== null",
        timeout=10_000)
    try:
        yield page, errors
    finally:
        page.close()
        ctx.close()
        mock_server._store["data"] = {}


def test_each_tab_lists_only_the_panels_that_can_draw_there(settings_page):
    page, errors = settings_page
    rows = page.evaluate("""(ctxs) => {
      const card = document.getElementById('panel-visibility-card');
      const out = {};
      for (const c of ctxs) {
        card.querySelector('.pv-tab[data-pv-tab="' + c + '"]').click();
        out[c] = {
          boxes: Array.from(card.querySelectorAll(
            '.pv-table input[type=checkbox]'))
            .map((cb) => [cb.dataset.pvContext, cb.dataset.pvPanel]),
          names: Array.from(card.querySelectorAll(
            '.pv-table .pv-row:not(.pv-row-head) .pv-panel-name'))
            .map((n) => n.textContent),
        };
      }
      return out;
    }""", CONTEXTS)
    assert not errors, errors[:3]
    for c in CONTEXTS:
        got = rows[c]
        assert [p for _x, p in got["boxes"]] == _expected_rows(c), (c, got)
        assert {x for x, _p in got["boxes"]} == {c}, (c, got)
        assert len(got["names"]) == len(got["boxes"]), (c, got)
    # The rows the operator reads for the gated cases.
    assert "Ward Heatmap" in rows["in-game-sr"]["names"]
    assert "Ward Heatmap" not in rows["in-game-arena"]["names"]
    assert "Ward Heatmap" not in rows["in-game-aram"]["names"]
    assert "Spike Curve" not in rows["in-game-arena"]["names"]
    assert "Spike Markers" in rows["in-game-arena"]["names"]
    assert rows["in-game-aram"]["names"][-1] == "ARAM Balance Grid"
    assert "ARAM Balance Grid" not in rows["in-game-sr"]["names"]


def test_a_stranded_pref_never_hides_a_panel_its_tab_does_not_offer(
        settings_page):
    """A blob written before this change may hold am-ward-heat: false for
    ARAM. With no row there to undo it, the gate must ignore it; the SR
    pref (whose row exists) still hides the strip."""
    page, errors = settings_page
    got = page.evaluate("""async () => {
      const m = await import('/js/panels/panel_visibility.js');
      const b = document.body;
      const keep = b.dataset.mode;
      localStorage.setItem(m.STORAGE_KEY, JSON.stringify({
        'in-game-aram': { 'am-ward-heat': false, 'aram-balance-panel': false },
        'in-game-sr': { 'am-ward-heat': false, 'aram-balance-panel': false },
      }));
      const read = () => ({
        ward: document.getElementById('am-ward-heat').dataset.pvHidden || null,
        bal: document.getElementById('aram-balance-panel').dataset.pvHidden
          || null,
      });
      b.dataset.mode = 'aram';
      m.applyPanelVisibility();
      const aram = read();
      b.dataset.mode = 'sr';
      m.applyPanelVisibility();
      const sr = read();
      if (keep === undefined) delete b.dataset.mode; else b.dataset.mode = keep;
      localStorage.removeItem(m.STORAGE_KEY);
      m.applyPanelVisibility();
      return { aram, sr,
        pure: [m.isPanelVisible(JSON.stringify({'in-game-aram':
                 {'am-ward-heat': false}}), 'in-game-aram', 'am-ward-heat'),
               m.isPanelVisible(JSON.stringify({'in-game-sr':
                 {'am-ward-heat': false}}), 'in-game-sr', 'am-ward-heat')] };
    }""")
    assert not errors, errors[:3]
    assert got["aram"] == {"ward": None, "bal": "1"}, got
    assert got["sr"] == {"ward": "1", "bal": None}, got
    assert got["pure"] == [True, False], got


def test_a_kept_row_still_toggles_its_panel(settings_page):
    """Positive control: an offered row still hides, persists and re-shows."""
    page, errors = settings_page
    page.click('#panel-visibility-card .pv-tab[data-pv-tab="out-game"]')
    sel = ('#panel-visibility-card input[data-pv-context="out-game"]'
           '[data-pv-panel="am-ward-heat"]')
    read = """() => ({
      hidden: document.getElementById('am-ward-heat').dataset.pvHidden || null,
      stored: (JSON.parse(localStorage.getItem('rc-panel-visibility')
        || '{}')['out-game'] || {})['am-ward-heat'],
    })"""
    page.click(sel)
    off = page.evaluate(read)
    page.click(sel)
    on = page.evaluate(read)
    assert not errors, errors[:3]
    assert off == {"hidden": "1", "stored": False}, off
    assert on == {"hidden": None, "stored": True}, on
