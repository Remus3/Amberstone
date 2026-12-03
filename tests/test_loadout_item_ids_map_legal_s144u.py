"""S144-U-585: the loadout resolver serves item ids the mode's map can hold.

coaches/loadout_resolver.py stores builds as item NAMES and resolved each
name to whichever DDragon id carrying that name came last in the file, mode
blind. A base item and its mode mirrors share one display name (Trinity Force
is 3078 on maps 11 / 12 and 223078 on map 30; Warmog's Armor is 3083 on 11 /
12 and 443083 on 30), and only the id carries legality (LEDGER item-951), so
/api/loadout/list and the LCU item-set push served Arena mirrors in Summoner's
Rift builds and base ids in Arena builds. Measured on HEAD over the committed
data/champion_loadouts.json and DDragon 16.22.1: 93 of 3752 served SR ids,
316 of 4104 ARAM ids and 2411 of 4086 Arena ids were illegal on the mode's
map, every SR and Arena one with a legal same-name id.

Ruling: with a mode (sr -> map 11, aram -> map 12, arena -> map 30, the DS
rank.MODE_MAP_ID values) the resolver picks, among the ids carrying the
resolved name, one whose DDragon maps[<map>] is true, shortest id first (the
DS keep-shortest-id canonical); when no same-name id is legal on that map it
keeps the mode-blind id (no build loses a slot); without a mode it is
unchanged.
"""
from __future__ import annotations

import json

import pytest

import coaches.loadout_resolver as lr

_MAP = {"sr": "11", "aram": "12", "arena": "30"}


@pytest.fixture
def synthetic_items(tmp_path, monkeypatch):
    # Ids in the order that made the mode-blind index pick the mirror (last
    # wins); maps copied from DDragon 16.22.1 for these exact ids.
    data = {
        "3078": {"name": "Trinity Force", "maps": {"11": True, "12": True, "30": False}},
        "223078": {"name": "Trinity Force", "maps": {"11": False, "12": False, "30": True}},
        "3075": {"name": "Thornmail", "maps": {"11": True, "12": True, "30": False}},
        "323075": {"name": "Thornmail", "maps": {"11": True, "12": False, "30": False}},
        "3083": {"name": "Warmog's Armor", "maps": {"11": True, "12": True, "30": False}},
        "443083": {"name": "Warmog's Armor", "maps": {"11": False, "12": False, "30": True}},
        "3193": {"name": "Gargoyle Stoneplate", "maps": {"11": False, "12": False, "30": False}},
        "663193": {"name": "Gargoyle Stoneplate", "maps": {"11": True, "12": False, "30": False}},
    }
    path = tmp_path / "ddragon_items.json"
    path.write_text(json.dumps({"data": data}), encoding="utf-8")
    monkeypatch.setattr(lr, "_DDRAGON_ITEMS", path)
    monkeypatch.setattr(lr, "_items_by_name_cache", None)
    monkeypatch.setattr(lr, "_item_ids_by_name_cache", None, raising=False)
    return data


def test_mode_picks_the_id_legal_on_its_map(synthetic_items):
    names = ["Trinity Force", "Thornmail", "Warmog's Armor"]
    assert lr._resolve_item_ids(names, "sr") == ["3078", "3075", "3083"]
    assert lr._resolve_item_ids(names, "aram") == ["3078", "3075", "3083"]
    # Thornmail has no map-30 id here, so Arena keeps the mode-blind one.
    assert lr._resolve_item_ids(names, "arena") == ["223078", "323075", "443083"]


def test_substring_fallback_is_mode_aware_too(synthetic_items):
    assert lr._resolve_item_ids(["Warmog"], "arena") == ["443083"]
    assert lr._resolve_item_ids(["Warmog"], "sr") == ["3083"]


def test_no_legal_id_keeps_the_mode_blind_id(synthetic_items):
    blind = lr._resolve_item_ids(["Gargoyle Stoneplate"])
    assert lr._resolve_item_ids(["Gargoyle Stoneplate"], "aram") == blind
    assert lr._resolve_item_ids(["Gargoyle Stoneplate"], "sr") == ["663193"]


def test_without_a_mode_resolution_is_unchanged(synthetic_items):
    assert lr._resolve_item_ids(["Trinity Force", "Warmog's Armor"]) == ["223078", "443083"]
    assert lr._resolve_item_ids(["Trinity Force"], "tft") == ["223078"]


def _ddragon():
    return json.loads(lr._DDRAGON_ITEMS.read_text(encoding="utf-8"))["data"]


def _legal_alternative_exists(data, iid, map_id):
    name = data.get(iid, {}).get("name")
    return any(
        v.get("name") == name and (v.get("maps") or {}).get(map_id)
        for v in data.values()
    )


@pytest.mark.parametrize("mode", ["sr", "aram", "arena"])
def test_served_builds_hold_only_map_legal_ids(mode):
    """Pin every served id (row and build paths) legal on the mode's map.

    No exception: S144-U-586 replaced the last name no legal id carried (17
    ARAM build paths naming Gargoyle Stoneplate, on no map-12 id), so a
    served id illegal on its map is a defect whether or not a twin exists.
    """
    # Both files are tracked in git, so an absent one is a defect, not a skip.
    assert lr._DDRAGON_ITEMS.exists() and lr._LOADOUTS_PATH.exists(), (
        "committed DDragon items or loadouts absent")
    lr._items_by_name_cache = None
    if hasattr(lr, "_item_ids_by_name_cache"):
        lr._item_ids_by_name_cache = None
    data = _ddragon()
    map_id = _MAP[mode]
    champs = lr._load_loadouts().get("champions", {}) or {}
    served = 0
    bad: list[str] = []
    for champ in champs:
        for row in lr.list_variants(champ, mode):
            id_lists = [row["item_ids"]] + [p["item_ids"] for p in row["build_paths"]]
            for ids in id_lists:
                for iid in ids:
                    served += 1
                    legal = (data.get(iid, {}).get("maps") or {}).get(map_id)
                    if not legal:
                        bad.append(f"{champ}:{row['key']}:{iid}")
    assert served > 1000, f"{mode}: only {served} ids served - enumeration not anchored"
    assert bad == [], f"{mode}: {len(bad)} served ids are illegal on map {map_id}: {bad[:10]}"


@pytest.mark.parametrize("champ,mode", [("Jinx", "arena"), ("Jinx", "aram"), ("Jinx", "sr")])
def test_lcu_item_set_push_holds_map_legal_ids(champ, mode):
    # Both files are tracked in git, so an absent one is a defect, not a skip.
    assert lr._DDRAGON_ITEMS.exists() and lr._LOADOUTS_PATH.exists(), (
        "committed DDragon items or loadouts absent")
    data = _ddragon()
    map_id = _MAP[mode]
    rows = lr.list_variants(champ, mode)
    if not rows:
        pytest.skip(f"{champ} has no {mode} variant")
    out = lr.resolve(champ, rows[0]["key"], mode)
    assert out.get("ok"), out
    ids = [str(i["id"]) for b in out["item_cmd"]["blocks"] for i in b["items"]]
    assert ids
    for iid in ids:
        legal = (data.get(iid, {}).get("maps") or {}).get(map_id)
        assert legal or not _legal_alternative_exists(data, iid, map_id), (champ, mode, iid)
