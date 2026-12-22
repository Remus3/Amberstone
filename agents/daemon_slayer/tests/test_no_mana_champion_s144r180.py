"""A champion without mana earns nothing from a mana item.

DDragon's ``mp`` is the size of ANY resource bar: 200 energy for Zed and a
placeholder of 10000 for Viego, who has no bar at all. The engine read it as mana,
so Manamune's Awe (attack damage from maximum mana) gave Viego 210 attack damage
and opened his Rift build.
"""
from __future__ import annotations

import pytest

from agents.daemon_slayer import dps
from agents.daemon_slayer.data_loader import DataSnapshot
from agents.daemon_slayer.effects import ITEM_EFFECTS
from agents.daemon_slayer.engine import build_champion

_SNAP = DataSnapshot.load()
_NO_MANA = sorted(k for k, v in _SNAP.champions.items() if v.get("partype") != "Mana")
_AD_FROM_MANA = sorted(
    i for i, e in ITEM_EFFECTS.items() if e.bonus_ad_pct_max_mp > 0 and i in _SNAP.items
)
_AP_FROM_MANA = sorted(
    i for i, e in ITEM_EFFECTS.items() if e.bonus_ap_pct_bonus_mp > 0 and i in _SNAP.items
)


def test_the_enumerations_are_not_empty():
    assert {"Viego", "Zed", "Belveth", "Katarina"} <= set(_NO_MANA)
    assert "Ezreal" not in _NO_MANA
    assert {"3004", "3042"} <= set(_AD_FROM_MANA)
    assert {"3003", "3040"} <= set(_AP_FROM_MANA)


@pytest.mark.parametrize("champion", _NO_MANA)
def test_a_mana_item_is_worth_its_printed_stats_only(champion):
    bare = build_champion(_SNAP, champion, 11).stats
    assert bare["mp"] == 0.0
    for items, stat, printed in (
        (_AD_FROM_MANA, "ad", "FlatPhysicalDamageMod"),
        (_AP_FROM_MANA, "ap", "FlatMagicDamageMod"),
    ):
        for item in items:
            stats = build_champion(_SNAP, champion, 11, item_ids=[item]).stats
            gained = stats[stat] - bare[stat]
            assert gained == pytest.approx(_SNAP.items[item]["stats"][printed]), item
            assert stats["mp"] == 0.0


def test_muramana_shock_needs_mana():
    kwargs = {"target_armor": 80.0, "target_mr": 50.0, "target_max_hp": 2000.0}
    shock = dps.compute_dps(_SNAP, "Viego", 11, ["3042"], **kwargs)
    assert shock.per_attack_on_hit_damage == 0.0


def test_a_mana_champion_keeps_the_awe():
    ezreal = build_champion(_SNAP, "Ezreal", 11, item_ids=["3004"])
    bare = build_champion(_SNAP, "Ezreal", 11)
    assert ezreal.stats["mp"] > bare.stats["mp"] > 0.0
    assert ezreal.stats["ad"] - bare.stats["ad"] > 35.0
