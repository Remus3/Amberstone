"""data/item_exclusions.json "boots" names every SR boot (S144-P-1159).

``item_advisor.is_redundant`` drops a suggested item when the player owns
another member of the same exclusion group. The "boots" group (one pair of
boots per inventory) held Boots, the tier-2 boots and only four upgraded
boots; it lacked Gluttonous Greaves and five tier-3 boots (Gunmetal Greaves,
Armored Advance, Chainlaced Crushers, Swiftmarch, Immortal Path). So a player
who had upgraded Berserker's Greaves into Gunmetal Greaves was still told to
buy Berserker's Greaves: ``resolve_build("Jinx", [], ["Gunmetal Greaves"])``
kept it, and the same check gates the in-game next-items row
(``dashboard/_liveclient.py``, the ``is_redundant(it, owned_items)`` loop).
The group also held "Echoing Flames", an Urgot ability, not an item (the name
RM-525 removed from ``item_advisor._BOOT_UPGRADES``).

The truth is the current DS patch catalog
(``data/daemon_slayer/<current.txt>/items.json``): Boots (1001) and every SR
item reachable from it along ``from`` edges, the walk
tests/test_item_advisor_boot_upgrades_rm525.py uses. Every boots-group name
must also be a catalog item name, except the pre-rename "Boots of Speed"
label kept so an old label still matches.

Not here (a filing, lane/true-audit owns item_advisor.py): ``is_redundant``
reads an upgrade's recipe only from the hand-written ``ITEMS`` /
``COMPONENTS`` tables, which hold no boot but Boots and Berserker's Greaves,
so owning Boots makes Mercury's Treads read redundant, and a tier-2 boot
blocks its own tier-3 upgrade when one is suggested.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

import item_advisor as ia

ROOT = Path(__file__).resolve().parents[1]
_EXCLUSIONS = ROOT / "data" / "item_exclusions.json"
_LEGACY_LABELS = frozenset({"Boots of Speed"})


def _catalog() -> dict:
    patch = (ROOT / "data/daemon_slayer/current.txt").read_text(
        encoding="utf-8").strip()
    path = ROOT / f"data/daemon_slayer/{patch}/items.json"
    if not path.exists():
        pytest.skip(f"no items.json for {patch}")
    data = json.loads(path.read_text(encoding="utf-8"))
    return data.get("data", data)


def _sr_boot_names(items: dict) -> set[str]:
    tree = {"1001"}
    changed = True
    while changed:
        changed = False
        for iid, it in items.items():
            if iid in tree or not isinstance(it, dict):
                continue
            if any(f in tree for f in (it.get("from") or [])):
                tree.add(iid)
                changed = True
    return {items[i]["name"] for i in tree
            if (items[i].get("maps") or {}).get("11")}


def _boots_group() -> list[str]:
    raw = json.loads(_EXCLUSIONS.read_text(encoding="utf-8"))
    return raw["boots"]["items"]


@pytest.fixture
def fresh_exclusions(monkeypatch):
    monkeypatch.setattr(ia, "_EXCLUSIONS_CACHE", None)


def test_boot_tree_walk_sees_every_tier():
    names = _sr_boot_names(_catalog())
    # Anchors: the root, a tier-2, a tier-3 and the depth-3 Forever Forward;
    # an empty or root-only walk would pass the subset check vacuously.
    for name in ("Boots", "Berserker's Greaves", "Gunmetal Greaves",
                 "Forever Forward"):
        assert name in names, name
    assert len(names) >= 15


def test_boots_group_names_every_sr_boot():
    missing = sorted(_sr_boot_names(_catalog()) - set(_boots_group()))
    assert not missing, f"boots group lacks SR boots: {missing}"


def test_boots_group_names_are_catalog_items():
    names = {it.get("name") for it in _catalog().values()
             if isinstance(it, dict)}
    stray = sorted(set(_boots_group()) - names - _LEGACY_LABELS)
    assert not stray, f"boots group names no catalog item: {stray}"


def test_boots_group_has_no_duplicates():
    group = _boots_group()
    assert len(group) == len(set(group))


@pytest.mark.parametrize("owned", [
    "Gunmetal Greaves", "Armored Advance", "Chainlaced Crushers",
    "Swiftmarch", "Immortal Path", "Gluttonous Greaves",
])
def test_owning_any_boot_makes_a_second_tier2_boot_redundant(
        fresh_exclusions, owned):
    for cand in ("Berserker's Greaves", "Plated Steelcaps",
                 "Mercury's Treads"):
        if cand == owned:
            continue
        redundant, why = ia.is_redundant(cand, [owned])
        assert redundant, (cand, owned)
        assert why.startswith("boots:"), why


def test_upgraded_berserkers_is_not_suggested_again(fresh_exclusions):
    remaining = ia.resolve_build("Jinx", [], ["Gunmetal Greaves"])
    assert remaining, "Jinx is a curated build; the rest must remain"
    assert "Berserker's Greaves" not in remaining
