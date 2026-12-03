"""S144-U-586: no ARAM build names an item the ARAM shop cannot sell.

17 ARAM build paths in data/champion_loadouts.json named Gargoyle Stoneplate,
which DDragon 16.22.1 carries on no map-12 id (3193 on no map, 663193 on map
11 only), so the champ-select build cards drew it and the LCU item-set push
sent it for ARAM. The LENGTH RULE (tools/champion_loadout_invariants.py: 6
items on ARAM) rules out dropping the slot, so each build's Gargoyle slot gets
a measured replacement.

Rule (measured read-only over data/rewind_history.db, queue 450 on map 12):
the item most often in the champion's recorded final inventories (item0-5)
among DDragon items that are finished (no "into", total gold >= 2200, not
boots or a consumable), defensive (tag Armor or SpellBlock), not AP (no
SpellDamage tag; all 17 paths are AD bruiser / assassin rows), sold on map 12,
not already in the path and not sharing a Daemon Slayer unique-passive family
with another item in it. When the champion's top count is under 5 games, the
same rule runs over the pooled games of every champion whose Gargoyle path
carries the same path key. Ties break by name. The slot keeps its position;
the other five items and their order are unchanged.
"""
from __future__ import annotations

import json
import sqlite3
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
LOADOUTS = ROOT / "data" / "champion_loadouts.json"
DDRAGON = ROOT / "data" / "meta" / "ddragon_items.json"
MIN_GAMES = 5

# champion -> (build_paths index, path key, slot, replacement, source)
RULED = {
    "Aatrox": (1, "aram-bruiser", 5, "Thornmail", "pool"),
    "Akali": (2, "aram-assassin", 5, "Unending Despair", "champion"),
    "Ekko": (2, "aram-assassin", 5, "Iceborn Gauntlet", "champion"),
    "Elise": (2, "aram-assassin", 5, "Unending Despair", "pool"),
    "Fiora": (1, "aram-bruiser", 5, "Iceborn Gauntlet", "champion"),
    "Fizz": (2, "aram-assassin", 5, "Unending Despair", "champion"),
    "Garen": (1, "aram-bruiser", 5, "Dead Man's Plate", "champion"),
    "Illaoi": (1, "aram-bruiser", 4, "Iceborn Gauntlet", "champion"),
    "Jayce": (1, "aram-bruiser", 5, "Spirit Visage", "pool"),
    "Katarina": (2, "aram-assassin", 5, "Wit's End", "champion"),
    "Lillia": (2, "aram-bruiser", 5, "Spirit Visage", "pool"),
    "Mordekaiser": (2, "aram-bruiser", 5, "Thornmail", "champion"),
    "Nasus": (2, "aram-bruiser", 5, "Frozen Heart", "champion"),
    "Sett": (1, "aram-bruiser", 5, "Thornmail", "champion"),
    "Shaco": (2, "aram-assassin", 5, "Unending Despair", "pool"),
    "Udyr": (1, "aram-bruiser", 5, "Unending Despair", "champion"),
    "Yorick": (1, "aram-bruiser", 5, "Iceborn Gauntlet", "champion"),
}

# The five items each path kept, in order (the replacement goes at its slot).
KEPT = {
    "Aatrox": ["Black Cleaver", "Plated Steelcaps", "Sterak's Gage", "Death's Dance", "Spirit Visage"],
    "Akali": ["Eclipse", "Plated Steelcaps", "Black Cleaver", "Sterak's Gage", "Death's Dance"],
    "Ekko": ["Eclipse", "Plated Steelcaps", "Black Cleaver", "Sterak's Gage", "Death's Dance"],
    "Elise": ["Eclipse", "Plated Steelcaps", "Black Cleaver", "Sterak's Gage", "Death's Dance"],
    "Fiora": ["Black Cleaver", "Plated Steelcaps", "Death's Dance", "Sundered Sky", "Maw of Malmortius"],
    "Fizz": ["Eclipse", "Plated Steelcaps", "Black Cleaver", "Sterak's Gage", "Death's Dance"],
    "Garen": ["Black Cleaver", "Plated Steelcaps", "Overlord's Bloodmail", "Death's Dance", "Spirit Visage"],
    "Illaoi": ["Black Cleaver", "Plated Steelcaps", "Death's Dance", "Sundered Sky", "Overlord's Bloodmail"],
    "Jayce": ["Black Cleaver", "Mercury's Treads", "Death's Dance", "Sundered Sky", "Maw of Malmortius"],
    "Katarina": ["Eclipse", "Plated Steelcaps", "Black Cleaver", "Sterak's Gage", "Death's Dance"],
    "Lillia": ["Black Cleaver", "Plated Steelcaps", "Sterak's Gage", "Death's Dance", "Sundered Sky"],
    "Mordekaiser": ["Black Cleaver", "Plated Steelcaps", "Sterak's Gage", "Death's Dance", "Spirit Visage"],
    "Nasus": ["Black Cleaver", "Plated Steelcaps", "Death's Dance", "Overlord's Bloodmail", "Spirit Visage"],
    "Sett": ["Black Cleaver", "Plated Steelcaps", "Death's Dance", "Overlord's Bloodmail", "Spirit Visage"],
    "Shaco": ["Eclipse", "Plated Steelcaps", "Serylda's Grudge", "Sterak's Gage", "Death's Dance"],
    "Udyr": ["Black Cleaver", "Mercury's Treads", "Death's Dance", "Sundered Sky", "Maw of Malmortius"],
    "Yorick": ["Black Cleaver", "Plated Steelcaps", "Death's Dance", "Overlord's Bloodmail", "Spirit Visage"],
}


def _loadouts():
    return json.loads(LOADOUTS.read_text(encoding="utf-8"))


def _ddragon():
    return json.loads(DDRAGON.read_text(encoding="utf-8"))["data"]


def _path(champ):
    idx, key, _slot, _rep, _src = RULED[champ]
    v = _loadouts()["champions"][champ]["variants"]["aram-collapsed"]
    bp = v["build_paths"][idx]
    assert bp["key"] == key, (champ, bp["key"])
    return v, bp


def _families():
    from agents.daemon_slayer._effects_data import ITEM_EFFECTS
    return {e.name: e.unique_passive_key for e in ITEM_EFFECTS.values()
            if e.unique_passive_key}


def test_no_aram_list_names_gargoyle_stoneplate():
    seen = 0
    hits = []
    for champ, entry in _loadouts()["champions"].items():
        for vkey, v in (entry.get("variants") or {}).items():
            if "aram" not in (v.get("modes") or []):
                continue
            lists = [("items", v.get("items") or [])]
            lists += [(p.get("key"), p.get("items") or [])
                      for p in v.get("build_paths") or []]
            for key, items in lists:
                seen += 1
                if "Gargoyle Stoneplate" in items:
                    hits.append(f"{champ}:{vkey}:{key}")
    assert seen > 500, f"only {seen} ARAM lists - enumeration not anchored"
    assert hits == []


@pytest.mark.parametrize("champ", sorted(RULED))
def test_ruled_replacement_holds_the_gargoyle_slot(champ):
    _idx, _key, slot, rep, _src = RULED[champ]
    v, bp = _path(champ)
    want = list(KEPT[champ])
    want.insert(slot, rep)
    assert bp["items"] == want
    assert len(bp["items"]) == 6
    assert not bp.get("_is_primary"), "a primary path would move the row mirror"
    assert v["items"] != bp["items"]


@pytest.mark.parametrize("champ", sorted(RULED))
def test_replacement_meets_the_rule_facts(champ):
    """CI-runnable half of the rule: DDragon 16.22.1 and engine facts."""
    _idx, _key, _slot, rep, _src = RULED[champ]
    data = _ddragon()
    rows = [v for v in data.values() if v.get("name") == rep]
    assert rows, rep
    legal = [v for v in rows if (v.get("maps") or {}).get("12")
             and (v.get("gold") or {}).get("purchasable", True)]
    assert legal, f"{rep} has no map-12 id the shop sells"
    v = legal[0]
    tags = set(v.get("tags") or [])
    assert not v.get("into"), f"{rep} builds into something - not finished"
    assert (v.get("gold") or {}).get("total", 0) >= 2200
    assert not tags & {"Boots", "Consumable"}
    assert tags & {"Armor", "SpellBlock"}, f"{rep} is not defensive"
    assert "SpellDamage" not in tags, f"{rep} is an AP item on an AD path"
    assert rep not in KEPT[champ]
    fam = _families()
    if fam.get(rep):
        assert fam[rep] not in {fam.get(n) for n in KEPT[champ]}, (
            f"{rep} shares unique passive {fam[rep]} with the path")


@pytest.mark.parametrize("champ", sorted(RULED))
def test_served_replacement_id_is_map_legal_and_index_named(champ):
    """The id /api/loadout/list serves at the slot is sold on map 12 and is
    named by web/data/items_index.json, so the champ-select card draws it."""
    import coaches.loadout_resolver as lr
    _idx, key, slot, rep, _src = RULED[champ]
    by_id = json.loads((ROOT / "web" / "data" / "items_index.json")
                       .read_text(encoding="utf-8"))["byId"]
    data = _ddragon()
    paths = [p for row in lr.list_variants(champ, "aram")
             for p in row["build_paths"] if p["key"] == key]
    assert paths, f"{champ} serves no {key} path"
    iid = paths[0]["item_ids"][slot]
    assert (data[iid].get("maps") or {}).get("12"), (champ, iid)
    entry = by_id.get(iid)
    name = entry.get("name") if isinstance(entry, dict) else entry
    assert name == rep, (champ, iid, name)


def _store_path():
    """data/rewind_history.db of this checkout or, from a linked worktree,
    of the main checkout (the store is gitignored). None when absent."""
    cands = [ROOT / "data" / "rewind_history.db"]
    try:
        common = subprocess.run(
            ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
            cwd=ROOT, capture_output=True, text=True, timeout=30,
            check=False).stdout.strip()
        if common:
            cands.append(Path(common).parent / "data" / "rewind_history.db")
    except (OSError, subprocess.SubprocessError):
        pass
    for p in cands:
        if p.is_file():
            return p
    return None


def test_replacement_is_recorded_in_aram_games():
    """Store-backed half: each replacement sits in at least MIN_GAMES
    recorded ARAM final inventories of its source (the champion, or the
    pooled champions of its path key). Skipped when the store is absent."""
    path = _store_path()
    if path is None:
        pytest.skip("data/rewind_history.db absent (CI): nothing to measure")
    data = _ddragon()
    ids_by_name: dict[str, set[int]] = {}
    for iid, v in data.items():
        if iid.isdigit():
            ids_by_name.setdefault(v.get("name"), set()).add(int(iid))
    con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        def games_with(champs, name):
            ids = ids_by_name[name]
            n = 0
            q = ("SELECT p.item0, p.item1, p.item2, p.item3, p.item4, p.item5"
                 " FROM participants p JOIN matches m ON m.match_id = p.match_id"
                 " WHERE m.map_id = 12 AND m.queue_id = 450"
                 " AND p.champion_name = ?")
            for ch in champs:
                for row in con.execute(q, (ch,)):
                    if ids & {int(x) for x in row if x}:
                        n += 1
            return n
        short = []
        for champ, (_i, key, _s, rep, src) in sorted(RULED.items()):
            champs = [champ] if src == "champion" else sorted(
                c for c, r in RULED.items() if r[1] == key)
            n = games_with(champs, rep)
            if n < MIN_GAMES:
                short.append(f"{champ}:{rep}:{n}")
    finally:
        con.close()
    assert short == []


def test_touched_files_ascii_lf():
    for p in (LOADOUTS, Path(__file__)):
        raw = p.read_bytes()
        assert b"\r\n" not in raw, p.name
        assert all(b < 128 for b in raw), p.name
