"""data/item_exclusions.json names current items and never blocks a recipe upgrade (S144-P-1161).

``item_advisor.is_redundant`` drops a suggested item when the player owns
another member of one of its exclusion groups; a candidate is spared only
when the owned item is in the candidate's recipe per the hand-written
``ITEMS`` / ``COMPONENTS`` tables, or sits earlier in an ``upgrade_chain``
group. Measured on the 16.24.1 catalog before this slice:

- "stopwatch_active" (not a chain) held Seeker's Armguard and Zhonya's
  Hourglass, so owning Seeker's Armguard made Zhonya's Hourglass, the item it
  builds into, read redundant. Both stopwatch groups also named "Commencing
  Stopwatch" and "Stopwatch", items the catalog no longer has (id 2420 is now
  Seeker's Armguard). The chain group "stopwatch_upgrade" keeps the one live
  rule; "stopwatch_active" goes.
- "support_quest" named nine support items no map carries any more and
  Bandleglass Mirror, a plain component (Moonstone, Shurelya's, Helia,
  Imperial Mandate), so owning it made Bloodsong and Solstice Sleigh read
  redundant and the reverse. It lacked Celestial Opposition, Dream Maker and
  Zaz'Zak's Realmspike. It now holds the five items that build from Bounty of
  Worlds; a new chain group "support_quest_path" orders World Atlas, Runic
  Compass, Bounty of Worlds before them, so an earlier tier never blocks a
  later one and a later one makes an earlier one redundant.
- "tear_built" (not a chain) held Tear of the Goddess, so owning a Tear made
  Manamune, Archangel's Staff and Winter's Approach read redundant. Tear
  leaves it; the three tear chains still make a Tear redundant once a Tear
  item is owned.
- "trinket" lacked Scarecrow Effigy (3330), Fiddlesticks' trinket.

The ``_UPGRADE_BLOCK_BASELINE`` pairs are the rest of the "owned component
blocks its own upgrade" class, which the data cannot express: every boot
(one pair per inventory, so not a chain) needs ``is_redundant`` to read the
catalog recipe (S144-P-1160, item_advisor.py, lane/true-audit), and the
Executioner's / Oblivion Orb rows need a group split decided with the
anti-heal rules. The set only shrinks.

Truth is the current DS patch catalog
(``data/daemon_slayer/<current.txt>/items.json``), recipe trees walked along
``from`` edges over SR (map 11) items.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

import item_advisor as ia

ROOT = Path(__file__).resolve().parents[1]
_EXCLUSIONS = ROOT / "data" / "item_exclusions.json"

# Pre-rename labels a group keeps on purpose, per group; never a catalog name.
_LEGACY_LABELS = {
    "boots": {"Boots of Speed"},
    "trinket": {"Scrying Orb", "Yellow Trinket", "Warding Totem"},
}

_BOUNTY_OF_WORLDS = "3867"

# (owned, candidate): the owned item is in the candidate's catalog recipe tree
# and is_redundant still reads the candidate redundant. Only shrinks.
_UPGRADE_BLOCK_BASELINE = {
    # S144-P-1160: boots need the catalog recipe in is_redundant.
    ("Boots", "Plated Steelcaps"),
    ("Boots", "Mercury's Treads"),
    ("Boots", "Sorcerer's Shoes"),
    ("Boots", "Ionian Boots of Lucidity"),
    ("Boots", "Boots of Swiftness"),
    ("Boots", "Mobility Boots"),
    ("Boots", "Gluttonous Greaves"),
    ("Boots", "Symbiotic Soles"),
    ("Boots", "Synchronized Souls"),
    ("Boots", "Gunmetal Greaves"),
    ("Boots", "Armored Advance"),
    ("Boots", "Chainlaced Crushers"),
    ("Boots", "Swiftmarch"),
    ("Boots", "Immortal Path"),
    ("Boots", "Crimson Lucidity"),
    ("Boots", "Forever Forward"),
    ("Boots", "Spellslinger's Shoes"),
    ("Symbiotic Soles", "Synchronized Souls"),
    ("Symbiotic Soles", "Forever Forward"),
    ("Synchronized Souls", "Forever Forward"),
    ("Berserker's Greaves", "Gunmetal Greaves"),
    ("Plated Steelcaps", "Armored Advance"),
    ("Mercury's Treads", "Chainlaced Crushers"),
    ("Boots of Swiftness", "Swiftmarch"),
    ("Gluttonous Greaves", "Immortal Path"),
    ("Ionian Boots of Lucidity", "Crimson Lucidity"),
    ("Sorcerer's Shoes", "Spellslinger's Shoes"),
    # Anti-heal groups: a component and its upgrade in one non-chain group.
    ("Executioner's Calling", "Chempunk Chainsword"),
    ("Oblivion Orb", "Morellonomicon"),
}


def _catalog() -> dict:
    patch = (ROOT / "data/daemon_slayer/current.txt").read_text(
        encoding="utf-8").strip()
    path = ROOT / f"data/daemon_slayer/{patch}/items.json"
    if not path.exists():
        pytest.skip(f"no items.json for {patch}")
    data = json.loads(path.read_text(encoding="utf-8"))
    return {k: v for k, v in data.get("data", data).items()
            if isinstance(v, dict)}


def _groups() -> dict:
    raw = json.loads(_EXCLUSIONS.read_text(encoding="utf-8"))
    return {k: v for k, v in raw.items() if k != "_meta"}


def _on_some_map(item: dict) -> bool:
    return any((item.get("maps") or {}).values())


def _sr_ids_by_name(items: dict) -> dict:
    return {it["name"]: iid for iid, it in items.items()
            if (it.get("maps") or {}).get("11")}


def _recipe_tree(items: dict, iid: str) -> set:
    seen: set = set()
    todo = list(items[iid].get("from") or [])
    while todo:
        cur = todo.pop()
        if cur in seen or cur not in items:
            continue
        seen.add(cur)
        todo.extend(items[cur].get("from") or [])
    return seen


def _component_pairs(items: dict) -> set:
    """(owned, candidate) pairs in one group where owned builds into candidate."""
    sr = _sr_ids_by_name(items)
    pairs = set()
    for group in _groups().values():
        names = group["items"]
        for cand in names:
            if cand not in sr:
                continue
            parts = {items[i]["name"] for i in _recipe_tree(items, sr[cand])}
            pairs.update((owned, cand) for owned in names if owned in parts)
    return pairs


@pytest.fixture
def fresh_exclusions(monkeypatch):
    monkeypatch.setattr(ia, "_EXCLUSIONS_CACHE", None)


def test_every_group_name_is_a_current_item():
    items = _catalog()
    live = {it["name"] for it in items.values() if _on_some_map(it)}
    stray = sorted(
        (key, name) for key, group in _groups().items()
        for name in group["items"]
        if name not in live and name not in _LEGACY_LABELS.get(key, ()))
    assert not stray, f"exclusion names no item on any map: {stray}"


def test_legacy_labels_are_held_and_are_not_catalog_names():
    names = {it.get("name") for it in _catalog().values()}
    groups = _groups()
    for key, labels in _LEGACY_LABELS.items():
        assert labels <= set(groups[key]["items"]), key
        assert not labels & names, (key, labels & names)


def test_no_group_lists_a_name_twice():
    for key, group in _groups().items():
        assert len(group["items"]) == len(set(group["items"])), key


def test_support_quest_is_every_item_built_from_bounty_of_worlds():
    items = _catalog()
    finals = {it["name"] for it in items.values()
              if _BOUNTY_OF_WORLDS in (it.get("from") or [])
              and (it.get("maps") or {}).get("11")}
    # Anchor: an empty walk would make the equality vacuous.
    assert {"Bloodsong", "Solstice Sleigh"} <= finals
    assert set(_groups()["support_quest"]["items"]) == finals


def test_support_quest_path_orders_the_quest_tiers_first():
    group = _groups()["support_quest_path"]
    assert group.get("upgrade_chain") is True
    assert group["items"][:3] == ["World Atlas", "Runic Compass",
                                  "Bounty of Worlds"]
    assert set(group["items"][3:]) == set(_groups()["support_quest"]["items"])


def test_component_pair_walk_sees_known_upgrades():
    pairs = _component_pairs(_catalog())
    # Anchors: an empty walk would pass the ratchet vacuously.
    assert ("Bramble Vest", "Thornmail") in pairs
    assert ("Seeker's Armguard", "Zhonya's Hourglass") in pairs
    assert len(pairs) >= 30


def test_an_owned_component_blocks_no_new_upgrade(fresh_exclusions):
    blocked = {(o, c) for o, c in _component_pairs(_catalog())
               if ia.is_redundant(c, [o])[0]}
    new = sorted(blocked - _UPGRADE_BLOCK_BASELINE)
    assert not new, f"an owned component blocks its own upgrade: {new}"
    stale = sorted(_UPGRADE_BLOCK_BASELINE - blocked)
    assert not stale, f"baseline pair no longer blocks, drop it: {stale}"


@pytest.mark.parametrize(("owned", "cand"), [
    ("Seeker's Armguard", "Zhonya's Hourglass"),
    ("Bandleglass Mirror", "Bloodsong"),
    ("Bloodsong", "Bandleglass Mirror"),
    ("Bandleglass Mirror", "Solstice Sleigh"),
    ("World Atlas", "Runic Compass"),
    ("World Atlas", "Bloodsong"),
    ("Bounty of Worlds", "Celestial Opposition"),
    ("Tear of the Goddess", "Manamune"),
    ("Tear of the Goddess", "Archangel's Staff"),
    ("Tear of the Goddess", "Winter's Approach"),
])
def test_upgrade_or_unrelated_item_is_not_redundant(fresh_exclusions, owned,
                                                     cand):
    assert ia.is_redundant(cand, [owned]) == (False, "")


@pytest.mark.parametrize(("owned", "cand"), [
    ("Zhonya's Hourglass", "Seeker's Armguard"),
    ("Bloodsong", "Celestial Opposition"),
    ("Dream Maker", "Zaz'Zak's Realmspike"),
    ("Bloodsong", "World Atlas"),
    ("Bounty of Worlds", "Runic Compass"),
    ("Manamune", "Tear of the Goddess"),
    ("Seraph's Embrace", "Tear of the Goddess"),
    ("Fimbulwinter", "Tear of the Goddess"),
    ("Manamune", "Archangel's Staff"),
    ("Stealth Ward", "Scarecrow Effigy"),
])
def test_second_item_of_a_kind_stays_redundant(fresh_exclusions, owned, cand):
    redundant, why = ia.is_redundant(cand, [owned])
    assert redundant, (owned, cand)
    assert why.endswith(f"owned {owned.lower()}"), why
