"""
tests/snapshot_panels/test_champ_select_cell_shape.py
S144-U-473 (s144 uiux cycle 471) - a champ-select cell's lock state and
the operator's summoner-spell pair are read from the keys the LCU shaper
really sends, and the champ-select ui_mock cells carry exactly those keys.

THE DEFECT. lcu/champ_select_shape.py `_team_picks` is the only producer
of cs.my_team[] / cs.their_team[]. Per cell it sends championId (locked,
else the hover), champion_locked (the raw championId: 0 until the pick
locks), champion_pick_intent (the hover), summoners [spell1, spell2] and
`completed`, which is ALWAYS false: the raw myTeam / theirTeam rows carry
no such field (the shaper's own s171.3 note; the true lock lives in
champion_locked). The top level also sends my_summoners.

web/js/panels/champ_select.js read the lock as `p.completed` and the
operator's pair as myCell.spell1Id / spell2Id, so on a real champ select:
  - every ally and enemy cell painted "hovering", locked or not;
  - the pick / ban request's `enemies=` (locked enemies only) was always
    empty and `my_summoners=` never sent, so the Cleanse advisory could
    never fire, and would have told a player holding Cleanse to take it;
  - the render signature read championPickIntent, so a teammate's lock
    (hover X -> lock X, same championId) never re-rendered the view.

The ui_mock fixtures web/data/ui_mock/champ_select_{sr,aram,arena}.json
hid it: their cells carried `completed: true`, camelCase
championPickIntent and spell1Id / spell2Id, none of which the shaper sends.

THE FIX. One reader per fact in champ_select.js: _csvCellLocked
(champion_locked > 0, else the legacy completed === true), _csvCellIntent
(champion_pick_intent, else championPickIntent) and _csvMySummoners
(cs.my_summoners, else the cell's summoners, else spell1Id / spell2Id);
the cells, the request and the signature all go through them. The
fixtures' cells are now what `_team_picks` emits for synthetic raw rows
(synthetic summoner ids, empty puuid), with the same lock / hover states.

WHAT IS MEASURED:
  - every fixture cell has exactly the keys `_team_picks` emits,
    `completed` false, no legacy key, and my_summoners is the operator's
    own cell pair;
  - under /?ui_mock=1 the SR and ARAM enemy cells (the view's only team
    list; the allies panel was removed) paint "locked" exactly where
    champion_locked > 0, and an SR enemy row the shaper sends as a hover
    (champion_locked 0) paints "hovering";
  - the SR pick / ban request names the five locked enemies and the
    operator's pair (4,7).
"""
import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from lcu.champ_select_shape import _team_picks
from tests.snapshot_panels.conftest import _WS_STUB

_ROOT = Path(__file__).resolve().parents[2]
_MOCK = _ROOT / "web" / "data" / "ui_mock"
_MODES = ("sr", "aram", "arena")
_LEGACY = {"championPickIntent", "spell1Id", "spell2Id"}


def _doc(mode):
    return json.loads((_MOCK / f"champ_select_{mode}.json")
                      .read_text(encoding="utf-8"))


_CELLS_JS = r"""
(id) => Array.from(document.querySelectorAll('#' + id + ' li.csv-team-cell'))
  .map((li) => ({
    cid: li.dataset.cid,
    locked: li.classList.contains('locked'),
    hovering: li.classList.contains('hovering'),
    empty: li.classList.contains('empty'),
  }))
"""


# RM-2280: hands the draft fixture to the page `ms` late.
_LATE_DRAFT_JS = """
(() => {
  const f = window.fetch.bind(window);
  window.fetch = async (u, o) => {
    const r = await f(u, o);
    if (String((u && u.url) || u).includes('/data/ui_mock/champ_select_')) {
      await new Promise((done) => setTimeout(done, %d));
    }
    return r;
  };
})();
"""


def _open(pw_browser, mock_server, mode, urls=None, doc=None, late_ms=0):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    if late_ms:
        page.add_init_script(_LATE_DRAFT_JS % late_ms)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))

    def _recs(route):
        if urls is not None:
            urls.append(route.request.url)
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps({"ok": True}))

    page.route("**/api/champ-select/pickban-recs*", _recs)
    page.route("**/api/minimap-crop*", lambda r: r.fulfill(status=404, body=""))
    if doc is not None:
        body = json.dumps(doc)
        page.route(f"**/data/ui_mock/champ_select_{mode}.json*",
                   lambda r: r.fulfill(status=200, body=body,
                                       content_type="application/json"))
    page.goto(mock_server.url + f"/?ui_mock=1&mode={mode}#champ-select",
              wait_until="domcontentloaded", timeout=15_000)
    # RM-2280: until the draft fixture lands the list holds five empty cells,
    # so the wait is for cells with a champion in them.
    page.wait_for_function(
        "document.querySelectorAll('#csv-enemies-list li.csv-team-cell:not(.empty)')"
        ".length > 0", timeout=12_000)
    page.wait_for_timeout(500)
    return ctx, page, errors


@pytest.mark.parametrize("mode", _MODES)
def test_fixture_cells_carry_exactly_the_shaper_keys(mode):
    want = set(_team_picks([{"cellId": 0}], 0)[0])
    cs = _doc(mode)["champ_select"]
    cells = cs["my_team"] + cs["their_team"]
    assert len(cells) >= 5, cells
    for p in cells:
        assert set(p) == want, sorted(set(p) ^ want)
        assert not (_LEGACY & set(p)), p
        assert p["completed"] is False, p
        assert p["puuid"] == "", p
        # championId is the shaper's effective id: locked, else the hover.
        assert p["championId"] == (p["champion_locked"]
                                   or p["champion_pick_intent"]), p
    # Anchor: each fixture holds both states, so the render test is not
    # vacuous in either direction.
    assert any(p["champion_locked"] > 0 for p in cells), mode
    me = [p for p in cs["my_team"] if p["cellId"] == cs["local_cell"]]
    assert len(me) == 1, cs["my_team"]
    assert me[0]["champion_locked"] == 0 < me[0]["champion_pick_intent"]
    assert cs["my_summoners"] == me[0]["summoners"], cs["my_summoners"]
    assert cs["my_champion_locked"] == me[0]["champion_locked"]
    assert cs["my_champion_intent"] == me[0]["champion_pick_intent"]


def _hover_last_enemy(doc):
    """The shaper's row for a cell still hovering: championId is the
    intent and champion_locked is 0 (what `_team_picks` emits for a raw
    row with championId 0)."""
    p = doc["champ_select"]["their_team"][-1]
    p["champion_pick_intent"] = p["championId"]
    p["champion_locked"] = 0
    return doc


@pytest.mark.parametrize("mode,hover,late_ms", [
    pytest.param("sr", False, 0, id="sr-False"),
    pytest.param("sr", True, 0, id="sr-True"),
    pytest.param("aram", False, 0, id="aram-False"),
    pytest.param("sr", True, 900, id="sr-True-late-draft"),
])
def test_mock_enemy_cells_paint_lock_from_champion_locked(
        mode, hover, late_ms, mock_server, pw_browser):
    doc = _doc(mode)
    if hover:
        doc = _hover_last_enemy(doc)
    team = doc["champ_select"]["their_team"]
    ctx, page, errors = _open(pw_browser, mock_server, mode,
                              doc=doc if hover else None, late_ms=late_ms)
    try:
        rows = page.evaluate(_CELLS_JS, "csv-enemies-list")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert len(rows) == len(team), (rows, team)
    for p, r in zip(team, rows):
        assert r["cid"] == str(p["championId"]), (p, r)
        assert not r["empty"], r
        assert r["locked"] == (p["champion_locked"] > 0), (p, r)
        assert r["hovering"] == (p["champion_locked"] == 0), (p, r)
    assert [r["hovering"] for r in rows].count(True) == (1 if hover else 0)


def test_pickban_request_names_locked_enemies_and_my_spells(mock_server,
                                                            pw_browser):
    cs = _doc("sr")["champ_select"]
    want_enemies = sorted(p["championId"] for p in cs["their_team"]
                          if p["champion_locked"] > 0)
    assert len(want_enemies) == 5, want_enemies
    urls: list[str] = []
    ctx, page, errors = _open(pw_browser, mock_server, "sr", urls=urls)
    try:
        for _ in range(20):
            if urls:
                break
            page.wait_for_timeout(250)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert urls, "no pick / ban request was made"
    qs = parse_qs(urlparse(urls[-1]).query)
    assert qs.get("enemies") == [",".join(map(str, want_enemies))], urls[-1]
    assert qs.get("my_summoners") == ["4,7"], urls[-1]
