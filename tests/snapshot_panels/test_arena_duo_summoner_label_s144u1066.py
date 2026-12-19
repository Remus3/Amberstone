"""
tests/snapshot_panels/test_arena_duo_summoner_label_s144u1066.py
The Arena duo row says who each teammate is (s144 lane uiux, S144-U-1066).

lcu/champ_select_shape.py arena_teams sends each sub-team cell as
{cellId, championId} only; the label ("You", "Ally 2") is on the my_team row
of the same cell. The duo cell read summonerName off the sub-team cell, so its
last line was "-" for every player. S144-U-475 fixed the lock the same way.

Contract: each duo cell shows the label of the my_team row with its cellId,
whole at every width. A cell with no such row keeps "-", and a their_team row
never names a teammate, because it counts its "Ally <n>" separately. A label
that lands late is painted.
"""
import copy
import json

import pytest

from lcu.champ_select_shape import _team_picks, arena_teams
from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_champ_select_arena_names_whole_text import _FIXTURE

_WIDTHS = (1920, 1366, 923, 721, 720, 480, 360, 320)

_READ = """() => [...document.querySelectorAll(
    '#view-champ-select .csv-duo-cell:not(.is-empty)')].map((c) => {
  const s = c.querySelector('.csv-duo-cell-summ');
  return {tag: c.querySelector('.csv-duo-cell-tag').textContent, text: s.textContent,
          cut: s.scrollWidth > s.clientWidth, shown: s.getClientRects().length > 0};
})"""


def _doc():
    return json.loads(_FIXTURE.read_text(encoding="utf-8"))


def _third_teammate(doc):
    """A full sub-team of three, the label two digits long."""
    cs = doc["champ_select"]
    row = copy.deepcopy(cs["my_team"][1])
    row.update(cellId=12, championId=74, champion_locked=74, summonerName="Ally 18")
    cs["my_team"].append(row)
    next(t for t in cs["arena_teams"] if t["is_me"])["cells"].append(
        {"cellId": 12, "championId": 74})
    return doc


def _open(pw_browser, mock_server, doc):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    body = json.dumps(doc)
    page.route("**/data/ui_mock/champ_select_arena.json*", lambda r: r.fulfill(
        status=200, content_type="application/json", body=body))
    page.goto(f"{mock_server.url}/?ui_mock=1&mode=arena#champ-select",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_selector(".csv-duo-cell-summ", timeout=10_000)
    return ctx, page, errors


def test_the_producer_puts_the_label_on_the_team_row_only():
    members = [{"cellId": 4, "championId": 222}, {"cellId": 5, "championId": 117}]
    rows = _team_picks(members, 4)
    assert [p["summonerName"] for p in rows] == ["You", "Ally 2"]
    teams = arena_teams({"localPlayerCellId": 4, "additionalSubteamData": [
        {"subteamId": 3, "members": members}]})
    assert [set(c) for c in teams[0]["cells"]] == [{"cellId", "championId"}] * 2


def test_every_teammate_is_labelled_and_whole(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, _third_teammate(_doc()))
    try:
        for width in _WIDTHS:
            page.set_viewport_size({"width": width, "height": 920})
            got = page.evaluate(_READ)
            assert [(c["tag"], c["text"]) for c in got] == [
                ("ME", "You"), ("ALLY", "Ally 2"), ("ALLY", "Ally 18")], (width, got)
            assert all(c["shown"] and not c["cut"] for c in got), (width, got)
        assert not errors, errors[:3]
    finally:
        ctx.close()


@pytest.mark.parametrize("case", ["no_row", "enemy_row_only"])
def test_a_teammate_without_a_team_row_stays_a_dash(case, mock_server, pw_browser):
    doc = _doc()
    cs = doc["champ_select"]
    row = cs["my_team"].pop(1)
    if case == "enemy_row_only":
        cs["their_team"].append(row)
    ctx, page, errors = _open(pw_browser, mock_server, doc)
    try:
        assert [c["text"] for c in page.evaluate(_READ)] == ["You", "-"]
        assert not errors, errors[:3]
    finally:
        ctx.close()


# Two renders in one task, so no app tick can come between them.
_RELABEL = """async () => {
  const mod = await import('/js/panels/champ_select.js');
  const fx = await (await fetch(mod.csMockFixtureUrl(location.search),
                                {cache: 'no-store'})).json();
  const out = [];
  for (const label of ['Ally 1', 'Ally 1', 'You']) {
    const cs = JSON.parse(JSON.stringify(fx.champ_select));
    cs.my_team[0].summonerName = label;
    const before = document.querySelector('.csv-duo-cell');
    mod.renderChampSelectView({phase: 'ChampSelect', config: fx.config || {},
                               champ_select: cs});
    const now = document.querySelector('.csv-duo-cell');
    out.push([now.querySelector('.csv-duo-cell-summ').textContent, now === before]);
  }
  return out;
}"""


def test_a_label_that_changes_is_painted(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, _doc())
    try:
        # The same label again keeps the node: the render gate still skips.
        assert page.evaluate(_RELABEL) == [["Ally 1", False], ["Ally 1", True], ["You", False]]
        assert not errors, errors[:3]
    finally:
        ctx.close()
