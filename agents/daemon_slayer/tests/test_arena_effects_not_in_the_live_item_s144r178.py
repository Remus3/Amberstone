"""S144-R-178: three Arena items were paid for an effect the live item lacks.

Source: the CommunityDragon 16.24 item file. Lord Dominik's Regards has a maximum
bonus of 0, Demonic Embrace counts MISSING health, Heartsteel states a 30 second
cooldown per target on the Arena item itself.
"""
from __future__ import annotations

import dataclasses
from functools import lru_cache

import pytest

from agents.daemon_slayer._effects_data import ITEM_EFFECTS
from agents.daemon_slayer._effects_types import CallContext
from agents.daemon_slayer.burst import compute_burst_damage
from agents.daemon_slayer.data_loader import DataSnapshot
from agents.daemon_slayer.dps import compute_dps
from agents.daemon_slayer.effects import total_caster_hp_scaled_ap_amp


@lru_cache(maxsize=1)
def _snap() -> DataSnapshot:
    return DataSnapshot.load()


def _jinx(item: str, bonus_hp: float, mode: str) -> float:
    return compute_dps(
        _snap(), "Jinx", 11, item_ids=[item], mode=mode, target_armor=100.0,
        target_mr=60.0, target_max_hp=3000.0, target_bonus_hp=bonus_hp,
    ).weighted_dps


def test_arena_lord_dominik_ignores_bonus_health() -> None:
    assert _jinx("223036", 1500.0, "ARENA") == pytest.approx(_jinx("223036", 0.0, "ARENA"))
    assert ITEM_EFFECTS["223036"].armor_pen_pct == 0.40


def test_rift_lord_dominik_keeps_giant_slayer() -> None:
    assert _jinx("3036", 1500.0, "SR") == pytest.approx(1.15 * _jinx("3036", 0.0, "SR"))


def test_demonic_embrace_pays_only_for_missing_health() -> None:
    row = [ITEM_EFFECTS["444637"]]
    assert total_caster_hp_scaled_ap_amp(row, 3000.0) == 1.0
    # 35% of 2000 health is 700 missing, 1.5% per 100
    assert total_caster_hp_scaled_ap_amp(row, 2000.0, assume_caster_lowhp=True) == pytest.approx(1.105)
    assert total_caster_hp_scaled_ap_amp(row, 20000.0, assume_caster_lowhp=True) == pytest.approx(1.45)


def test_burst_scorer_reads_the_low_health_state_too() -> None:
    def total(**kw: bool) -> float:
        return compute_burst_damage(
            _snap(), "Lux", 11, item_ids=["444637"], mode="ARENA", target_mr=60.0,
            target_max_hp=3000.0, **kw,
        ).total_burst_damage

    assert total(assume_caster_lowhp=True) > total()


def test_demonic_embrace_default_burst_equals_its_stat_line(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def total() -> float:
        return compute_burst_damage(
            _snap(), "Lux", 11, item_ids=["444637"], mode="ARENA", target_mr=60.0,
            target_max_hp=3000.0,
        ).total_burst_damage

    shipped = total()
    bare = dataclasses.replace(
        ITEM_EFFECTS["444637"], ap_amp_pct_per_100_missing_hp=0.0,
    )
    monkeypatch.setitem(ITEM_EFFECTS, "444637", bare)
    assert total() == pytest.approx(shipped)


def test_arena_heartsteel_is_125_plus_12_percent_bonus_health_per_30_seconds() -> None:
    (proc,) = ITEM_EFFECTS["223084"].periodics
    ctx = CallContext(
        base_ad=100.0, bonus_ad=0.0, level=11, caster_max_hp=3000.0, caster_bonus_hp=1500.0,
    )
    assert proc.bonus_damage(ctx) == pytest.approx(305.0)
    assert proc.every_n_seconds == 30.0
