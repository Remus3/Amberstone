"""
tests/snapshot_panels/test_champ_select_sig_inputs_s144u618.py
S144-U-618 (s144 uiux): the champ-select render gate folds the operator's
lane and summoner-spell pair, and each cell's lane, into its sig.

renderChampSelectView (web/js/panels/champ_select.js) skips the whole
render while _csvComputeSig matches the section's last data-csv-sig. The
sig keyed each team cell by cellId, championId, the hover and the lock
only. MEASURED headless on the parent tree, with the sr ?ui_mock=1
fixture re-rendered through renderChampSelectView in one task:
  - a lane swap (the operator trades assignedPosition with an ally; the
    LCU and the app's trade popup both offer it) never re-asked
    /api/champ-select/pickban-recs, so the PICK / BAN recs stayed on the
    old role (_csvResolveRole reads the operator cell's assignedPosition);
  - an operator summoner-spell swap (cs.my_summoners plus the operator's
    cell summoners) never re-asked the recs either, so the cleanse
    advisory (item 168, keyed on my_summoners) stayed on the old pair;
  - an enemy cell whose assignedPosition changed kept its old role pip.
The gate now also keys each cell's assignedPosition and the operator's
spell pair (_csvMySummoners). An identical champ select still skips: the
control case pins that the gate was not simply removed. The allies list
is gone from web/index.html (round 2, 2026-05-23), so no ally cell is
read here.
"""
import json
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

_ROOT = Path(__file__).resolve().parents[2]
_FIXTURE = _ROOT / "web" / "data" / "ui_mock" / "champ_select_sr.json"

# Synthetic route shape (tests/snapshot_panels/
# test_champ_select_pickban_display_names.py carries the same keys).
_RECS = {
    "ok": True,
    "performance_picks": [
        {"champId": 51, "champName": "Caitlyn", "reason": "synthetic"}],
    "performance_bans": [
        {"champId": 96, "name": "KogMaw", "pct": 60, "encounters": 5,
         "losses": 3}],
    "last_in_queue": None,
    "struggle_ban": None,
    "cleanse_advisory": "",
}

_READY = ("() => document.querySelectorAll("
          "'#csv-enemies-list li.csv-team-cell').length === 5")

# Every render runs inside ONE task after the import, so no app tick can
# interleave. Each step starts from a fresh clone of the routed fixture.
_DIRECT = r"""async (steps) => {
  const mod = await import('/js/panels/champ_select.js');
  const fx = await (await fetch(
    mod.csMockFixtureUrl(location.search), {cache: 'no-store'})).json();
  const urls = [];
  const orig = window.fetch;
  window.fetch = (u, o) => {
    if (String(u).indexOf('/api/champ-select/pickban-recs') !== -1)
      urls.push(String(u));
    return orig(u, o);
  };
  const lcuFor = (step) => {
    const cs = JSON.parse(JSON.stringify(fx.champ_select));
    const mine = cs.my_team.find((p) => p.cellId === cs.my_cell_id);
    if (step === 'spells') {
      cs.my_summoners = [4, 21];
      mine.summoners = [4, 21];
    } else if (step === 'lanes') {
      const other = cs.my_team.find((p) => p.cellId === 3);
      const a = mine.assignedPosition;
      mine.assignedPosition = other.assignedPosition;
      other.assignedPosition = a;
    } else if (step === 'enemy-lanes') {
      const a = cs.their_team.find((p) => p.cellId === 7);
      const b = cs.their_team.find((p) => p.cellId === 8);
      const t = a.assignedPosition;
      a.assignedPosition = b.assignedPosition;
      b.assignedPosition = t;
    }
    return {phase: 'ChampSelect', config: fx.config || {}, champ_select: cs};
  };
  const LI = '#csv-enemies-list li.csv-team-cell';
  const out = [];
  try {
    // Settle: the load-time cache fetches (DS, archetype, counters ...)
    // land asynchronously and each moves the sig, so the page's own last
    // render may predate one. This render stamps the sig for the fixture
    // as the caches stand NOW; nothing async can land before the steps.
    mod.renderChampSelectView(lcuFor('same'));
    document.querySelector(LI).dataset.preStep = '1';
    mod.renderChampSelectView(lcuFor('same'));
    out.push({kept: document.querySelector(LI).dataset.preStep === '1'});
    for (const step of steps) {
      const before = urls.length;
      mod.renderChampSelectView(lcuFor(step));
      out.push({
        step,
        pips: [...document.querySelectorAll(LI + ' .csv-team-cell-pos')]
          .map((e) => e.textContent),
        urls: urls.slice(before),
      });
    }
  } finally {
    window.fetch = orig;
  }
  return out;
}"""


def _run(mock_server, pw_browser, steps):
    doc = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/data/ui_mock/champ_select_sr.json*",
               lambda r: r.fulfill(status=200, body=json.dumps(doc),
                                   content_type="application/json"))
    page.route("**/api/champ-select/pickban-recs*",
               lambda r: r.fulfill(status=200, body=json.dumps(_RECS),
                                   content_type="application/json"))
    page.route("**/api/minimap-crop*", lambda r: r.fulfill(status=404, body=""))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#champ-select",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(_READY, timeout=12_000)
        out = page.evaluate(_DIRECT, steps)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    return out


def test_an_identical_champ_select_still_skips_the_render(mock_server,
                                                          pw_browser):
    out = _run(mock_server, pw_browser, [])
    assert out == [{"kept": True}], out


def test_an_operator_spell_swap_re_asks_the_pickban_recs(mock_server,
                                                         pw_browser):
    out = _run(mock_server, pw_browser, ["spells"])
    swap = out[1]
    assert any("my_summoners=4%2C21" in u for u in swap["urls"]), swap


def test_an_operator_lane_swap_re_asks_the_pickban_recs_on_the_new_role(
        mock_server, pw_browser):
    out = _run(mock_server, pw_browser, ["lanes"])
    swap = out[1]
    # The operator (cell 2, BOTTOM) trades for cell 3's MIDDLE.
    assert any("role=MID" in u for u in swap["urls"]), swap


def test_an_enemy_lane_change_moves_its_role_pip(mock_server, pw_browser):
    out = _run(mock_server, pw_browser, ["enemy-lanes"])
    # Fixture enemy lanes TOP / JUNGLE / MIDDLE / BOTTOM / UTILITY; cells 7
    # and 8 trade MIDDLE and BOTTOM.
    assert out[1]["pips"] == ["TOP", "JG", "ADC", "MID", "SUP"], out[1]
