"""The Arena champ-select mock draws map-30 item ids, the rows the chooser serves.

tests/snapshot_panels/test_ui_mock_arena_champ_select_item_legality.py

The Arena champ-select audit page (?ui_mock=1&mode=arena#champ-select) draws
build rows whose item ids an Arena game can hold, and they are the rows the
live chooser serves for the same champion and mode (session 144, lane uiux,
S144-U-589, the champ-select half of S144-U-545).

THE DEFECT. web/data/ui_mock/champ_select_arena.json build_variants
["Jinx|arena"] carried two hand-authored paths ("Crit" 3094 3153 3031 3036
3072 3026, "On-Hit" 3094 3115 3091 3153 3036 3072): Summoner's Rift base ids,
none of them on map 30 in DDragon 16.10.1 or 16.22.1, where only the 22xxxx
mirrors and the 44xxxx Arena ids are sold. The live /api/loadout/list for
Jinx / arena (coaches/loadout_resolver.list_variants, map-legal per mode
since S144-U-585) serves a different row: three paths, Carry / Assassin
(flav) / Bruiser (sec), every id map-30 legal. So the audit page measured a
chooser no Arena game shows.

THE FIX. Values only: the fixture's Jinx|arena row is the row list_variants
("Jinx", "arena") serves over the committed data/champion_loadouts.json and
DDragon 16.22.1 (the curated row only; the operator's user builds the route
appends are not fixture data). Ids are the served strings. No JS, CSS or
token changed. The pins below hold the recorded values (a loadout-data
change does not silently move the fixture) and the map-30 legality of every
id in the fixture, plus the headless render of the path rows.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.test_champ_select_view import _open_champ_select

ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURE = ROOT / "web" / "data" / "ui_mock" / "champ_select_arena.json"
INDEX = ROOT / "web" / "data" / "items_index.json"
DD_CURRENT = ROOT / "data" / "meta" / "ddragon_items.json"
DD_MOCK_PATCH = ROOT / "data" / "daemon_slayer" / "16.10.1" / "items.json"
ARENA = "30"
KEY = "Jinx|arena"

RECORDED_PATHS = [
    ("arena-carry", "Carry", "", True,
     ["223069", "223087", "443069", "226672", "223508", "223031"]),
    ("auto-arena-flavor-assassin", "Assassin (flav)", "assassin", False,
     ["446632", "228002", "447121", "226610", "446671", "443069"]),
    ("auto-arena-secondary-bruiser", "Bruiser (sec)", "bruiser", False,
     ["223069", "446632", "223084", "443069", "443083", "223071"]),
]


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _row():
    rows = _load(FIXTURE)["build_variants"][KEY]
    assert len(rows) == 1, len(rows)
    return rows[0]


def _ids(o, where, out):
    if isinstance(o, dict):
        for k, v in o.items():
            if k == "item_ids":
                out.extend((f"{where}.{k}[{i}]", str(x)) for i, x in enumerate(v))
            else:
                _ids(v, f"{where}.{k}", out)
    elif isinstance(o, list):
        for i, v in enumerate(o):
            _ids(v, f"{where}[{i}]", out)


def _fixture_ids():
    out = []
    _ids(_load(FIXTURE), "champ_select_arena", out)
    return out


def test_premise_the_fixture_is_the_arena_page_with_jinx_selected():
    d = _load(FIXTURE)
    assert d["champ_select"]["queue_id"] == 1750
    assert d["champ_select"]["my_champion"] == 222  # Jinx
    assert list(d["build_variants"]) == [KEY]
    assert len(_fixture_ids()) >= 18
    assert _load(DD_CURRENT)["version"] == _load(INDEX)["version"]


@pytest.mark.parametrize("source", ["mock_patch", "current"])
def test_every_item_id_is_legal_on_map_30(source):
    data = _load(DD_MOCK_PATCH if source == "mock_patch" else DD_CURRENT)["data"]
    bad = [(w, i) for w, i in _fixture_ids()
           if not (data.get(i) or {}).get("maps", {}).get(ARENA)]
    assert bad == []


def test_every_item_id_is_named_by_the_items_index():
    names = _load(INDEX)["byId"]
    assert [(w, i) for w, i in _fixture_ids() if not names.get(i)] == []


def test_the_row_carries_the_recorded_served_values():
    row = _row()
    assert row["key"] == "arena-collapsed"
    assert row["is_default"] is True
    assert row["_collapsed"] is True
    assert (row["keystone"], row["primary"], row["secondary"]) == (
        "Lethal Tempo", "Precision", "Domination")
    assert row["summoners"] == [4, 7]
    got = [(p["key"], p["label"], p.get("_archetype"), p.get("_is_primary"),
            p["item_ids"]) for p in row["build_paths"]]
    assert got == RECORDED_PATHS
    # the collapsed row's own ids are its primary path's, as the resolver
    # serves them
    assert row["item_ids"] == RECORDED_PATHS[0][4]
    names = _load(INDEX)["byId"]
    for p in row["build_paths"]:
        assert p["items"] == [names[i] for i in p["item_ids"]], p["key"]
    assert row["item_names"] == row["build_paths"][0]["items"]


def test_the_arena_page_draws_map_30_path_rows(mock_server, pw_browser):
    ctx, page, errors = _open_champ_select(pw_browser, mock_server, "arena")
    try:
        page.wait_for_function(
            "document.querySelectorAll('#view-champ-select"
            " .csv-build-path-row[data-item-ids]').length >= 3",
            timeout=10_000,
        )
        rows = page.evaluate(
            "() => Array.from(document.querySelectorAll('#view-champ-select"
            " .csv-build-path-row[data-item-ids]')).map(r => ["
            "r.dataset.pathKey, r.dataset.itemIds,"
            " r.querySelectorAll('.csv-build-path-item').length])"
        )
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    want = {k: ",".join(ids) for k, _l, _a, _p, ids in RECORDED_PATHS}
    got = {k: ids for k, ids, _n in rows}
    assert got == want, rows
    assert all(n == 6 for _k, _ids, n in rows), rows
