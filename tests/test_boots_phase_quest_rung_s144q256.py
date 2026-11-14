"""S144-Q-256: boots_phase gives gold advice only for a rung bought with gold.

Operator ruling 2026-07-08 (recorded at core/build_order.py near
``_BOOTS_SR_UPGRADE``): a tier-3 boot is a lane-quest reward, never a shop
buy. After RM-525 put the real recipe-tree edges into
``item_advisor._BOOT_UPGRADES``, ``boots_phase`` read every tier-2 boot with a
next rung as "upgrade" at level 11 and 750g:

- (a) a tier-2 -> tier-3 rung costs 0 gold in the catalog (``gold.base`` 0),
  so a gold threshold cannot trigger it;
- (b) Symbiotic Soles -> Synchronized Souls -> Forever Forward is not bought
  either (each rung is ``gold.base`` 0 and ``purchasable`` false);
- (c) ``quest_boots_owned=True`` with only the upgraded quest boot held
  returned "sell_for_quest", telling the player to sell the quest boots
  themselves.

Ruling taken here (adjudicated, not operator-asked; alternatives in the cycle
report): "upgrade" is advised only where the next rung costs gold, which on
the current catalog is tier-1 Boots alone; "sell_for_quest" needs a
not-upgraded boot held beside the quest flag. The catalog facts the ruling
rests on are pinned below, so a patch that makes a quest rung a gold buy turns
this file red instead of leaving the advice silently wrong.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

import item_advisor as ia

ROOT = Path(__file__).resolve().parents[1]


def _catalog():
    patch = (ROOT / "data/daemon_slayer/current.txt").read_text(
        encoding="utf-8").strip()
    path = ROOT / f"data/daemon_slayer/{patch}/items.json"
    if not path.exists():
        pytest.skip(f"no items.json for {patch}")
    data = json.loads(path.read_text(encoding="utf-8"))
    return data.get("data", data)


def _on_sr(it):
    return bool((it.get("maps") or {}).get("11"))


def _costs_gold(it):
    gold = it.get("gold") or {}
    return bool(gold.get("purchasable")) and (gold.get("base") or 0) > 0


@pytest.fixture(scope="module")
def boots():
    items = _catalog()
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

    def name(iid):
        return items[iid]["name"]

    def gold_children(iid):
        return [c for c in (items[iid].get("into") or [])
                if c in depth and _on_sr(items[c]) and _costs_gold(items[c])]

    tier2 = sorted(name(i) for i, d in depth.items()
                   if d == 1 and _on_sr(items[i]))
    upgraded = sorted(name(i) for i, d in depth.items()
                      if d >= 2 and _on_sr(items[i]))
    gold_rung = {name(i) for i in depth if gold_children(i)}
    assert len(tier2) >= 8, "anchor: the walk must find the tier-2 boots"
    assert len(upgraded) >= 8, "anchor: the walk must find the upgraded boots"
    return {"tier2": tier2, "upgraded": upgraded, "gold_rung": gold_rung}


def test_catalog_only_tier1_boots_has_a_gold_bought_next_rung(boots):
    """The data the ruling rests on: no rung above tier-2 costs gold."""
    assert boots["gold_rung"] == {"Boots"}


@pytest.mark.parametrize("gold", [750, 5000])
def test_tier2_boots_never_told_to_upgrade(boots, gold):
    wrong = {n: ia.boots_phase(11, gold, 3, [n]) for n in boots["tier2"]}
    wrong = {n: got for n, got in wrong.items() if got != "ok"}
    assert wrong == {}


def test_symbiotic_soles_chain_is_not_a_gold_upgrade():
    assert ia.boots_phase(11, 750, 3, ["Symbiotic Soles"]) == "ok"
    assert ia.boots_phase(11, 750, 3, ["Synchronized Souls"]) == "ok"


def test_tier1_boots_still_upgrade_on_gold():
    assert ia.boots_phase(11, 750, 3, ["Boots"]) == "upgrade"
    assert ia.boots_phase(11, 749, 3, ["Boots"]) == "ok"
    assert ia.boots_phase(10, 750, 3, ["Boots"]) == "ok"


def test_quest_flag_with_only_the_quest_boot_held_never_sells_it(boots):
    wrong = {}
    for n in boots["upgraded"]:
        for lvl, cnt in ((11, 3), (16, 6)):
            flagged = ia.boots_phase(lvl, 0, cnt, [n], quest_boots_owned=True)
            plain = ia.boots_phase(lvl, 0, cnt, [n])
            if flagged != plain:
                wrong[(n, lvl)] = (flagged, plain)
    assert wrong == {}


def test_quest_flag_beside_a_bought_boot_still_says_sell():
    owned = ["Gunmetal Greaves", "Berserker's Greaves"]
    assert ia.boots_phase(11, 0, 4, owned, quest_boots_owned=True) == (
        "sell_for_quest")
    assert ia.boots_phase(11, 0, 4, ["Boots"], quest_boots_owned=True) == (
        "sell_for_quest")


def test_quest_flag_without_boots_held_still_buys():
    assert ia.boots_phase(5, 0, 1, ["Long Sword"], quest_boots_owned=True) == (
        "buy_basic")
