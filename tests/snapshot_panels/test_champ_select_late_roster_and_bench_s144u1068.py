"""
tests/snapshot_panels/test_champ_select_late_roster_and_bench_s144u1068.py
A changed Arena roster or ARAM bench is painted (s144 lane uiux, S144-U-1068
and S144-U-1070).

renderChampSelectView (web/js/panels/champ_select.js) skips the whole render
while _csvComputeSig matches the last one. The signature held neither
cs.arena_teams nor cs.bench, so a session that changed only one of them left
the old enemy cards, duo cells or bench on screen. A stale bench cell is also
a live button: it asks the League client for a champion that is gone.

Contract: a change to either list alone repaints it, the bench order included,
and the same lists again keep the old nodes, so the gate still skips.
"""
import json
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

_MOCK = Path(__file__).resolve().parents[2] / "web" / "data" / "ui_mock"

# Every render runs in one task after the import, so no app tick or fetch
# answer can come between two steps. A step is the champ_select keys it sets.
_RENDER = """async (steps) => {
  const mod = await import('/js/panels/champ_select.js');
  const fx = await (await fetch(mod.csMockFixtureUrl(location.search),
                                {cache: 'no-store'})).json();
  const read = () => ({
    heads: [...document.querySelectorAll('#csv-enemies-list .csv-arena-team-head')]
      .map((e) => e.textContent),
    enemies: [...document.querySelectorAll('#csv-enemies-list .csv-arena-team')]
      .map((t) => [...t.querySelectorAll('.csv-arena-cell:not(.is-empty) .csv-arena-cell-name')]
        .map((e) => e.textContent)),
    duo: [...document.querySelectorAll('#view-champ-select .csv-duo-cell:not(.is-empty)')]
      .map((c) => c.querySelector('.csv-duo-cell-name').textContent),
    bench: [...document.querySelectorAll('#view-champ-select .csv-bench-cell')]
      .map((c) => Number(c.dataset.benchId)),
    focus: (document.activeElement && document.activeElement.dataset.benchId) || '',
  });
  const body = () => document.querySelector(
    '#view-champ-select .csv-card-mypick .csv-card-body').firstElementChild;
  const out = [];
  for (const step of steps) {
    if (step.focus) document.querySelector(
      `.csv-bench-cell[data-bench-id="${step.focus}"]`).focus();
    const cs = Object.assign(JSON.parse(JSON.stringify(fx.champ_select)), step.set);
    const before = body();
    mod.renderChampSelectView({phase: 'ChampSelect', config: fx.config || {},
                               champ_select: cs});
    out.push(Object.assign(read(), {kept: body() === before}));
  }
  return out;
}"""


def _champ_select(mode):
    path = _MOCK / f"champ_select_{mode}.json"
    return json.loads(path.read_text(encoding="utf-8"))["champ_select"]


def _run(mock_server, pw_browser, mode, steps):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    try:
        page = ctx.new_page()
        page.add_init_script(_WS_STUB)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.route("**/api/minimap-crop*", lambda r: r.fulfill(status=404, body=""))
        page.goto(f"{mock_server.url}/?ui_mock=1&mode={mode}#champ-select",
                  wait_until="domcontentloaded", timeout=15_000)
        ready = ".csv-duo-cell-summ" if mode == "arena" else ".csv-bench-cell"
        page.wait_for_selector(f"#view-champ-select {ready}", timeout=10_000)
        out = page.evaluate(_RENDER, steps)
        assert not errors, errors[:3]
        return out
    finally:
        ctx.close()


def test_an_arena_roster_that_lands_late_is_painted(mock_server, pw_browser):
    teams = _champ_select("arena")["arena_teams"]
    empty, full, again = _run(mock_server, pw_browser, "arena", [
        {"set": {"arena_teams": []}},
        {"set": {"arena_teams": teams}},
        {"set": {"arena_teams": teams}},
    ])
    assert empty["enemies"] == [[]] * 5, empty
    assert full["heads"] == ["TEAM 1", "TEAM 2", "TEAM 4", "TEAM 5", "TEAM 6"], full
    assert [len(t) for t in full["enemies"]] == [2] * 5, full
    assert again["kept"] and again["enemies"] == full["enemies"], again


def test_one_changed_arena_cell_or_name_is_painted(mock_server, pw_browser):
    teams = _champ_select("arena")["arena_teams"]

    def changed(edit):
        copy = json.loads(json.dumps(teams))
        edit(copy)
        return {"set": {"arena_teams": copy}}

    base, pick, name, mate, mine = _run(mock_server, pw_browser, "arena", [
        {"set": {"arena_teams": teams}},
        changed(lambda t: t[0]["cells"][1].update(championId=74)),
        changed(lambda t: t[0].update(name="Team Poro")),
        changed(lambda t: t[2]["cells"].append({"cellId": 12, "championId": 74})),
        changed(lambda t: (t[2].update(is_me=False), t[0].update(is_me=True))),
    ])
    assert base["enemies"][0] == ["Garen", "Lee Sin"], base
    assert pick["enemies"][0][0] == base["enemies"][0][0], pick
    assert pick["enemies"][0][1] == "Heimerdinger", pick
    assert name["heads"][0] == "Team Poro", name
    assert base["duo"] + ["Heimerdinger"] == mate["duo"], mate
    assert mine["heads"][1] == "MY TEAM" and mine["duo"] == base["enemies"][0], mine


def test_a_changed_aram_bench_is_painted(mock_server, pw_browser):
    bench = _champ_select("aram")["bench"]
    swapped = [bench[1], bench[0], *bench[2:]]
    out = _run(mock_server, pw_browser, "aram", [
        {"set": {"bench": bench}},
        {"set": {"bench": bench}},
        {"set": {"bench": bench[:3]}},
        {"set": {"bench": []}},
        {"set": {"bench": bench[3:5]}},
        {"set": {"bench": bench}},
        {"set": {"bench": swapped}},
    ])
    assert [s["bench"] for s in out] == [
        bench, bench, bench[:3], [], bench[3:5], bench, swapped], out
    assert [s["kept"] for s in out[1:]] == [True] + [False] * 5, out


def test_focus_stays_on_its_bench_cell_when_the_bench_changes(mock_server, pw_browser):
    bench = _champ_select("aram")["bench"]
    out = _run(mock_server, pw_browser, "aram", [
        {"set": {"bench": bench}},
        {"set": {"bench": bench[1:]}, "focus": bench[2]},
        {"set": {"bench": [bench[1], *bench[3:]]}},
    ])
    assert out[1]["focus"] == str(bench[2]), out[1]
    # The focused champion left: the cell now at its place has focus.
    assert out[2]["focus"] == str(bench[3]), out[2]
