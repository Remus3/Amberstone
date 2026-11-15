"""
tests/snapshot_panels/test_champ_select_arena_cell_lock.py
S144-U-475 (s144 uiux cycle 472) - an Arena sub-team cell's lock state is
read from the shaper's team row with the same cellId, so the Arena enemy
cards and the me + teammates duo row paint "locked" where the pick is
really locked.

THE DEFECT. lcu/champ_select_shape.py `arena_teams` is the only producer
of cs.arena_teams[].cells; each cell is {cellId, championId} and nothing
else (its own docstring: the dashboard already has the rest in
my_team / their_team). web/js/panels/champ_select.js read the lock as
`c.completed` on those cells (_csvArenaPaneHtml lockCls,
_csvRenderEnemiesArena stateCls and the "[lock]" mark), a key the shaper
never sends there, so on a real Arena champ select every sub-team cell
painted "hovering" and no "[lock]" mark was ever drawn. The lock lives in
the my_team / their_team row of the same cell: `_team_picks` sends
champion_locked (0 until the pick locks; S144-U-473).

THE FIX. _csvArenaCellLocked: the cell's own lock keys first (through
_csvCellLocked, so a payload that one day sends champion_locked or the
legacy completed per cell still reads), else the my_team / their_team row
with the same integer cellId, locked through _csvCellLocked AND naming
the same champion (a row locked on another champion is not this cell's
lock). Both Arena renderers go through it. The render signature already
folds each row's lock bit, so a lock re-renders the panes.

WHAT IS MEASURED:
  - the Arena fixture's sub-team cells carry exactly the keys
    `arena_teams` emits, and every cell has a team row with its cellId
    naming the same champion (the join the renderer relies on);
  - under /?ui_mock=1&mode=arena every enemy cell and duo cell paints
    "locked" (with the "[lock]" mark on enemy cells) exactly where its
    row's champion_locked > 0, else "hovering" with no mark;
  - a row the shaper sends as a hover, and a row locked on another
    champion, both leave the cell "hovering".
"""
import json
from pathlib import Path

import pytest

from lcu.champ_select_shape import arena_teams
from tests.snapshot_panels.conftest import _WS_STUB

_ROOT = Path(__file__).resolve().parents[2]
_FIXTURE = _ROOT / "web" / "data" / "ui_mock" / "champ_select_arena.json"


def _doc():
    return json.loads(_FIXTURE.read_text(encoding="utf-8"))


def _rows(cs):
    return {p["cellId"]: p for p in cs["my_team"] + cs["their_team"]}


_READ = r"""
() => {
  const one = (el) => ({
    locked: el.classList.contains('locked'),
    hovering: el.classList.contains('hovering'),
    mark: (el.querySelector('.csv-arena-cell-lock') || {}).textContent || null,
  });
  return {
    enemies: Array.from(document.querySelectorAll(
      '#csv-enemies-list .csv-arena-cell:not(.is-empty)')).map(one),
    duo: Array.from(document.querySelectorAll(
      '.csv-duo-row .csv-duo-cell:not(.is-empty)')).map(one),
  };
}
"""


def _render(pw_browser, mock_server, doc):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/champ-select/pickban-recs*",
               lambda r: r.fulfill(status=200, body='{"ok": true}',
                                   content_type="application/json"))
    page.route("**/api/minimap-crop*", lambda r: r.fulfill(status=404, body=""))
    body = json.dumps(doc)
    page.route("**/data/ui_mock/champ_select_arena.json*",
               lambda r: r.fulfill(status=200, body=body,
                                   content_type="application/json"))
    want = sum(len(t["cells"]) for t in doc["champ_select"]["arena_teams"]
               if not t["is_me"])
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=arena#champ-select",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(n) => document.querySelectorAll('#csv-enemies-list"
            " .csv-arena-cell:not(.is-empty)').length === n"
            " && document.querySelector('.csv-duo-row .csv-duo-cell')",
            arg=want, timeout=12_000)
        page.wait_for_timeout(300)
        got = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return got


def _expected(cs):
    """Per rendered cell, in render order: is its row locked on its own
    champion. Enemy cards: the non-me sub-teams in order; duo row: the
    operator's cell first, then the teammates."""
    rows = _rows(cs)

    def locked(c):
        p = rows.get(c["cellId"])
        return bool(p and p["champion_locked"] > 0
                    and p["championId"] == c["championId"])

    enemies = [locked(c) for t in cs["arena_teams"] if not t["is_me"]
               for c in t["cells"]]
    mine = next(t for t in cs["arena_teams"] if t["is_me"])["cells"]
    me = [c for c in mine if c["championId"] == cs["my_champion"]]
    duo = [locked(c) for c in me + [c for c in mine if c not in me]]
    return enemies, duo


def test_fixture_arena_cells_carry_the_shaper_keys_and_join_by_cell():
    want = set(arena_teams({
        "localPlayerCellId": 0,
        "additionalSubteamData": [
            {"subteamId": 1, "members": [{"cellId": 0, "championId": 1}]}],
    })[0]["cells"][0])
    assert want == {"cellId", "championId"}, want
    cs = _doc()["champ_select"]
    rows = _rows(cs)
    cells = [c for t in cs["arena_teams"] for c in t["cells"]]
    assert len(cells) == 12, cells
    for c in cells:
        assert set(c) == want, c
        assert c["cellId"] in rows, c
        assert rows[c["cellId"]]["championId"] == c["championId"], c
    # Anchor: both states are present, so the render test can fail
    # either way.
    enemies, duo = _expected(cs)
    assert True in enemies and True in duo and False in duo, (enemies, duo)


def _hover_row(doc, cell_id):
    p = _rows(doc["champ_select"])[cell_id]
    p["champion_pick_intent"] = p["championId"]
    p["champion_locked"] = 0
    return doc


def _relock_row(doc, cell_id, other_cid):
    p = _rows(doc["champ_select"])[cell_id]
    p["championId"] = other_cid
    p["champion_locked"] = other_cid
    p["champion_pick_intent"] = 0
    return doc


@pytest.mark.parametrize("variant", ["served", "hover", "other_champion"])
def test_arena_cells_paint_lock_from_the_row_with_their_cell_id(
        variant, mock_server, pw_browser):
    doc = _doc()
    if variant == "hover":
        doc = _hover_row(doc, 2)
    elif variant == "other_champion":
        doc = _relock_row(doc, 9, 1)
    cs = doc["champ_select"]
    enemies, duo = _expected(cs)
    got = _render(pw_browser, mock_server, doc)
    assert [r["locked"] for r in got["enemies"]] == enemies, got["enemies"]
    assert [r["hovering"] for r in got["enemies"]] == [
        not x for x in enemies], got["enemies"]
    assert [r["mark"] for r in got["enemies"]] == [
        "[lock]" if x else None for x in enemies], got["enemies"]
    assert [r["locked"] for r in got["duo"]] == duo, got["duo"]
    assert [r["hovering"] for r in got["duo"]] == [
        not x for x in duo], got["duo"]
    hovering = enemies.count(False)
    assert hovering == {"served": 0, "hover": 1,
                        "other_champion": 1}[variant], enemies
