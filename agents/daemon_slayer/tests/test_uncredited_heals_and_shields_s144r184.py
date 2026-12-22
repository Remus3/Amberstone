"""S144-R-184: items that heal their owner and got nothing for it.

Source: the CommunityDragon 16.24 item file. The survival scores already credit
Sterak's Gage and Immortal Shieldbow for the same kind of effect.
"""
from __future__ import annotations

from functools import lru_cache

import pytest

from agents.daemon_slayer._effects_data import ITEM_EFFECTS
from agents.daemon_slayer._item_variants import item_variant
from agents.daemon_slayer.data_loader import DataSnapshot
from agents.daemon_slayer.ehp import compute_ehp, rank_items_by_ehp


@lru_cache(maxsize=1)
def _snap() -> DataSnapshot:
    return DataSnapshot.load()


def _heal(item: str, level: int, bonus_armor: float = 0.0, bonus_mr: float = 0.0) -> float:
    return ITEM_EFFECTS[item].heal.for_owner(level, bonus_armor, bonus_mr).resolve_magnitude()


def test_protoplasm_harness_heal() -> None:
    assert _heal("2525", 11) == pytest.approx(100 + 300 * 10 / 17)
    assert _heal("2525", 18, bonus_armor=100.0, bonus_mr=40.0) == pytest.approx(400 + 245)
    assert _heal("222525", 11, bonus_armor=100.0, bonus_mr=40.0) == pytest.approx(420)


def test_harness_reaches_the_survival_score() -> None:
    result = compute_ehp(_snap(), "Malphite", 11, item_ids=["2525"], mode="SR")
    assert dict(result.heal_sources)["2525"] == pytest.approx(100 + 300 * 10 / 17)


def test_harness_still_gives_no_shield() -> None:
    assert ITEM_EFFECTS["2525"].shield is None
    assert ITEM_EFFECTS["222525"].shield is None


def test_one_lifeline_per_build() -> None:
    ranked = rank_items_by_ehp(
        _snap(), champion_id="Malphite", level=11, current_item_ids=["3053"], mode="SR",
        enemy_ad_share=0.5, enemy_ap_share=0.5, top_n=200,
    ).ranked
    ids = {r.item_id for r in ranked}
    assert "3143" in ids
    assert "2525" not in ids


def test_gargoyle_stoneplate_shield_is_not_credited() -> None:
    """The shield decays over 5 s and the engine has no decay: credited in full it was
    the top pick in 185 of 865 Arena states, for 64 of 72 tanks and bruisers at 4 items."""
    assert ITEM_EFFECTS["443193"].shield is None
    assert ITEM_EFFECTS["663193"].shield is None


def test_divine_sunderer_heal_is_70_percent_of_one_hit() -> None:
    row = ITEM_EFFECTS["446632"]
    for is_melee, share in ((True, 0.06), (False, 0.04)):
        heal = item_variant(row, "ARENA", is_melee=is_melee).heal
        assert heal.resolve_magnitude(base_ad=100.0, is_ranged=not is_melee) == pytest.approx(
            0.7 * (180.0 + share * 2000.0)
        )
