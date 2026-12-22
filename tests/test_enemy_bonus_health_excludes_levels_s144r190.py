"""S144-R-190: health a champion gains from levels is base health, never bonus health.

Three modules hand Daemon Slayer an enemy's ``target_bonus_hp`` and all three
counted level growth in it, so Lord Dominik's Regards (Giant Slayer: up to 15%
at 1500 bonus health) got its full 15% on the Rift from level 10 on. The engine
itself says "champion per-level HP is BASE HP, not bonus HP"
(``agents/daemon_slayer/engine.py``) and measures its own caster that way.

The expected base health is derived here from the tracked DDragon champion file
with the engine's own ``scaled``, never typed in.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from agents.daemon_slayer._effects_data import ITEM_EFFECTS
from agents.daemon_slayer.effects import total_target_bonus_hp_amp_multiplier
from agents.daemon_slayer.stats import scaled
from coach_integration.enemy_stats import _MODE_ANCHORS, compute_enemy_stats
from core import enemy_aware_stats as eas
from core.ds_burst_target import squishy_carry_target

_META = Path(__file__).resolve().parent.parent / "data" / "meta"
_CHAMPS = json.loads((_META / "ddragon_champions.json").read_text(encoding="utf-8"))["data"]
_ITEMS = json.loads((_META / "ddragon_items.json").read_text(encoding="utf-8"))["data"]
_KNIGHTS_VOW = "223109"  # one item, exactly 400 health


def _base_hp(champ, level):
    stats = _CHAMPS[champ]["stats"]
    return scaled(stats["hp"], stats["hpperlevel"], level)


def _roster_base_hp(level):
    return sum(_base_hp(c, level) for c in _CHAMPS) / len(_CHAMPS)


# --- the mode / level curve ------------------------------------------------


@pytest.mark.parametrize("mode", sorted(_MODE_ANCHORS))
def test_curve_bonus_health_is_maximum_minus_base_at_the_level(mode):
    armor, armor_step, mr, mr_step, hp, hp_step = _MODE_ANCHORS[mode]
    for level in range(1, 19):
        got = compute_enemy_stats(mode, level=level)
        assert got.max_hp == round(hp + hp_step * level, 1)
        assert got.armor == round(armor + armor_step * level, 1)
        assert got.mr == round(mr + mr_step * level, 1)
        want = max(0.0, got.max_hp - _roster_base_hp(level))
        assert got.bonus_hp == pytest.approx(want, abs=0.1), level


def test_curve_uses_the_fractional_average_enemy_level():
    low = compute_enemy_stats("aram", level=11)
    mid = compute_enemy_stats("aram", enemy_levels=[11, 12])
    high = compute_enemy_stats("aram", level=12)
    base = [s.max_hp - s.bonus_hp for s in (low, mid, high)]
    assert base[0] < base[1] < base[2]
    assert base[1] == pytest.approx((base[0] + base[2]) / 2, abs=1.0)


def test_curve_gives_no_bonus_health_without_champion_data(monkeypatch):
    # No base to subtract: "no signal" (0), never the whole pool as bonus.
    monkeypatch.setattr(eas, "_load_champ_index", dict)
    got = compute_enemy_stats("aram", level=11)
    assert (got.max_hp, got.bonus_hp) == (2420.0, 0.0)


def test_item_health_override_still_wins():
    assert compute_enemy_stats("aram", level=11, bonus_hp_override=900.0).bonus_hp == 900.0


def test_giant_slayer_is_no_longer_full_on_the_rift_at_level_11():
    ldr = ITEM_EFFECTS["3036"]
    amp = total_target_bonus_hp_amp_multiplier([ldr], compute_enemy_stats("sr", level=11).bonus_hp)
    assert amp == pytest.approx(1.0 + 0.15 * 479.0 / 1500.0)


# --- the burst-carry target ------------------------------------------------


def test_burst_target_bonus_health_is_what_exceeds_the_base():
    # A marksman's base health is within 2% of the roster's, so maximum minus
    # bonus must land there at every level.
    for level in range(1, 19):
        got = squishy_carry_target("SR", level)
        base = got["target_max_hp"] - got["target_bonus_hp"]
        assert base == pytest.approx(_roster_base_hp(level), rel=0.02), level


# --- live enemy items ------------------------------------------------------


def _live(champ, level, items):
    return eas.compute_target_stats_from_items([items], enemy_champions=[champ], level=level)


def test_malphite_with_one_400_health_item_has_400_bonus_health():
    assert _ITEMS[_KNIGHTS_VOW]["stats"]["FlatHPPoolMod"] == 400
    got = _live("Malphite", 11, [_KNIGHTS_VOW])
    assert got["target_bonus_hp"] == 400.0
    assert got["target_max_hp"] == pytest.approx(_base_hp("Malphite", 11) + 400.0, abs=0.1)
    malphite = _CHAMPS["Malphite"]["stats"]
    assert got["target_armor"] == pytest.approx(
        scaled(malphite["armor"], malphite["armorperlevel"], 11)
        + _ITEMS[_KNIGHTS_VOW]["stats"]["FlatArmorMod"], abs=0.1)
    assert got["target_mr"] == pytest.approx(
        scaled(malphite["spellblock"], malphite["spellblockperlevel"], 11), abs=0.1)


@pytest.mark.parametrize("champ", ["Chogath", "Sion", "Gnar", "Malphite", "NotAChampion"])
def test_live_bonus_health_is_item_health_at_every_level(champ):
    # Stacked and form health (Feast, Soul Furnace, Mega Gnar) is not in the Live
    # Client, so it is in neither number; an unknown champion keeps its items.
    for level in (1, 11, 18):
        assert _live(champ, level, [_KNIGHTS_VOW])["target_bonus_hp"] == 400.0, level
        assert _live(champ, level, [])["target_bonus_hp"] == 0.0, level


@pytest.mark.parametrize("level", [None, "junk", float("nan")])
def test_live_bonus_health_does_not_need_a_level(level):
    assert _live("Malphite", level, [_KNIGHTS_VOW])["target_bonus_hp"] == 400.0


# --- the shared base-health helper -----------------------------------------


def test_roster_base_hp_matches_the_engine_growth_for_every_champion():
    for level in range(1, 19):
        assert eas.roster_base_hp(level) == pytest.approx(_roster_base_hp(level)), level


def test_roster_base_hp_counts_a_champion_once_and_skips_a_row_without_health(monkeypatch):
    def row(hp, step):
        return {"hp": hp, "hpperlevel": step}

    lee = row(600.0, 100.0)
    index = {"LeeSin": lee, "Lee Sin": lee, "leesin": lee, "Lux": row(500.0, 80.0), "Bad": row(0.0, 0.0)}
    monkeypatch.setattr(eas, "_load_champ_index", lambda: index)
    assert eas.roster_base_hp(1) == 550.0
    monkeypatch.setattr(eas, "_load_champ_index", dict)
    assert eas.roster_base_hp(11) is None
