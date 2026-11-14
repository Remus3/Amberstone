"""RM-525 (RM-236 residual): item_advisor's boots lifecycle reads the recipe tree.

``item_advisor._BOOT_UPGRADES`` mapped tier-2 boots to upgrades that are not
their recipe-tree children (Berserker's Greaves -> Symbiotic Soles, Plated
Steelcaps -> Crimson Lucidity, Mercury's Treads -> Forever Forward,
Sorcerer's Shoes -> "Echoing Flames", which is an Urgot ability, not an item).
``boots_phase`` builds its boots membership from that map, so:

- a holder of Gluttonous Greaves, Ghostcrawlers or any real tier-3 boot except
  Crimson Lucidity / Forever Forward (six of the eight) read as having NO
  boots ("buy_basic");
- a Symbiotic Soles holder (tier-2) read as already upgraded;
- a Mobility Boots holder (a boot with no upgrade) was told to "upgrade".

The truth is read from the current DS patch catalog
(``data/daemon_slayer/<current.txt>/items.json``): depth from Boots (1001) along
``from`` edges, depth 1 = tier-2, depth >= 2 = upgraded. Cross-checked against
the tier-3 table ``game_reader/snapshot_normalizer._TIER3_BOOTS`` pins (RM-236,
tests/test_rm236_snapshot_normalizer_defects.py) and the boots display names
``core/build_order._BOOTS_NAMES`` holds (S144-Q-228).
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

import item_advisor as ia
from core.build_order import _BOOTS_NAMES
from game_reader import snapshot_normalizer as sn

ROOT = Path(__file__).resolve().parents[1]


def _catalog():
    patch = (ROOT / "data/daemon_slayer/current.txt").read_text(
        encoding="utf-8").strip()
    path = ROOT / f"data/daemon_slayer/{patch}/items.json"
    if not path.exists():
        pytest.skip(f"no items.json for {patch}")
    data = json.loads(path.read_text(encoding="utf-8"))
    return data.get("data", data)


def _boot_depths(items):
    depth = {"1001": 0}
    changed = True
    while changed:
        changed = False
        for iid, it in items.items():
            if iid in depth or not isinstance(it, dict):
                continue
            src = [f for f in (it.get("from") or []) if f in depth]
            if src:
                depth[iid] = 1 + min(depth[f] for f in src)
                changed = True
    return depth


def _on_sr(it):
    return bool((it.get("maps") or {}).get("11"))


@pytest.fixture(scope="module")
def tree():
    items = _catalog()
    depth = _boot_depths(items)
    tier2 = {iid for iid, d in depth.items() if d == 1}
    upgraded = {iid for iid, d in depth.items() if d >= 2 and _on_sr(items[iid])}
    edges = set()
    for iid in depth:
        if depth[iid] < 1:
            continue
        for child in items[iid].get("into") or []:
            if child in depth and _on_sr(items[child]):
                edges.add((items[iid]["name"], items[child]["name"]))
    names = {iid: items[iid]["name"] for iid in depth}
    assert len(tier2) >= 8, "anchor: the walk must find the tier-2 boots"
    assert len(upgraded) >= 8, "anchor: the walk must find the upgraded boots"
    assert ("Berserker's Greaves", "Gunmetal Greaves") in edges, "anchor"
    return {"tier2": tier2, "upgraded": upgraded, "edges": edges, "names": names}


def test_every_upgrade_edge_is_a_recipe_tree_edge(tree):
    assert set(ia._BOOT_UPGRADES.items()) == tree["edges"]


def test_upgraded_names_cover_the_normalizer_tier3_table(tree):
    upgraded_lc = {tree["names"][i].lower() for i in tree["upgraded"]}
    assert set(sn._TIER3_BOOTS) <= upgraded_lc
    assert {u.lower() for u in ia._BOOT_UPGRADES.values()} == upgraded_lc


@pytest.mark.parametrize("which", ["tier2", "upgraded"])
def test_every_catalog_boot_counts_as_boots(tree, which):
    missed = sorted(
        tree["names"][iid] for iid in tree[which]
        if ia.boots_phase(5, 0, 1, [tree["names"][iid]]) == "buy_basic"
    )
    assert missed == []


def test_every_build_order_boot_name_counts_as_boots():
    missed = sorted(
        n for n in set(_BOOTS_NAMES.values())
        if ia.boots_phase(5, 0, 1, [n]) == "buy_basic"
    )
    assert missed == []


def test_upgraded_boots_read_as_upgraded(tree):
    wrong = sorted(
        tree["names"][iid] for iid in tree["upgraded"]
        if ia.boots_phase(16, 0, 6, [tree["names"][iid]]) != "consider_sell"
    )
    assert wrong == []


def test_tier2_boots_are_not_upgraded(tree):
    wrong = sorted(
        tree["names"][iid] for iid in tree["tier2"]
        if ia.boots_phase(16, 0, 6, [tree["names"][iid]]) == "consider_sell"
    )
    assert wrong == []


def test_tier2_boots_get_no_gold_upgrade_advice(tree):
    """A tier-2 boot reads 'ok' whether or not the tree has a next rung.

    S144-Q-256 narrowed this: a next rung above tier-2 costs 0 gold, never a
    buy (a tier-3 boot, Forever Forward included, is a lane-quest reward;
    Symbiotic Soles transforms into Synchronized Souls on its own), so
    'upgrade' is tier-1 boots only.
    The catalog pin for that is tests/test_boots_phase_quest_rung_s144q256.py.
    """
    assert any(a == tree["names"][i] for a, _b in tree["edges"]
               for i in tree["tier2"]), "anchor: some tier-2 has a next rung"
    for iid in tree["tier2"]:
        name = tree["names"][iid]
        assert ia.boots_phase(11, 750, 3, [name]) == "ok", name


def test_tier1_boots_still_upgrade_and_no_boots_still_buys():
    assert ia.boots_phase(11, 750, 3, ["Boots"]) == "upgrade"
    assert ia.boots_phase(5, 0, 1, ["Long Sword"]) == "buy_basic"
    assert ia.boots_phase(1, 0, 0, []) == "skip"


def test_boot_sets_partition(tree):
    """The helper's own contract: base and upgraded are disjoint, upgradable
    is a subset of base, and base is exactly the tier-1 plus tier-2 names.
    boots_phase checks upgraded first, so an overlap is invisible through it.
    Tier-1 includes the rune-granted Slightly Magical Footwear (S144-Q-257;
    catalog pin tests/test_boots_tier1_rune_footwear_s144q257.py).
    """
    base, upgradable, upgraded = ia._boot_sets()
    assert not base & upgraded
    assert upgradable <= base
    tier2_lc = {tree["names"][i].lower() for i in tree["tier2"]}
    assert base == tier2_lc | {"boots", "slightly magical footwear"}


def test_non_item_echoing_flames_is_gone():
    assert "Echoing Flames" not in set(ia._BOOT_UPGRADES.values())
