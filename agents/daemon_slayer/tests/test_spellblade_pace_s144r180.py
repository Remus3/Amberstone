"""S144-R-180: the champion's rotation sets the pace of a Spellblade item.

Every rotation in the scenario data has a ``sheen`` count, the number of
Spellblade hits in it. The engine fired Trinity Force every 3 seconds and Dusk and
Dawn every 1.5 for every champion.
"""
from __future__ import annotations

import pytest

from agents.daemon_slayer._effects_data import ITEM_EFFECTS
from agents.daemon_slayer._effects_types import CallContext
from agents.daemon_slayer.data_loader import DataSnapshot
from agents.daemon_slayer.dps import (
    SPELLBLADE_UNIQUE_KEY,
    _phase_rotations,
    _rotation_attack_dps,
    compute_dps,
)

_CTX = CallContext(base_ad=100.0, bonus_ad=0.0, level=11)


def _dps(item: str | None, **rotation: float) -> float:
    """Attack DPS of one rotation at 100 AD, 1.0 attack speed, no resistances."""
    return _rotation_attack_dps(
        {"ad": 100.0, "as": 1.0}, {"duration": 8.0, "basicTime": 8.0, **rotation},
        0.0, 0.0, 1.0, 0.75, [ITEM_EFFECTS[item]] if item else [], _CTX,
    )


def test_count_in_the_rotation_sets_the_hits() -> None:
    bare = _dps(None)
    assert _dps("3078", sheen=3) - bare == pytest.approx(3 / 8 * 200.0)
    assert _dps("3078", sheen=0) == pytest.approx(bare)


def test_rotation_without_the_count_keeps_three_seconds() -> None:
    assert _dps("3078") - _dps(None) == pytest.approx(200.0 / 3.0)


def test_every_spellblade_item_has_the_same_pace() -> None:
    rows = [e for e in ITEM_EFFECTS.values() if e.unique_passive_key == SPELLBLADE_UNIQUE_KEY]
    assert len(rows) >= 16
    assert {p.every_n_seconds for e in rows for p in e.periodics} == {3.0}


def test_other_timed_procs_do_not_follow_the_count() -> None:
    assert _dps("3068", sheen=3) == pytest.approx(_dps("3068", sheen=0))


def test_rotation_without_attacks_counts_only_the_spellblade_hits() -> None:
    no_attacks = {"basicTime": 0.0, "basic": 0.0}
    assert _dps("3078", sheen=2, **no_attacks) == pytest.approx(2 / 8 * 200.0)
    assert _dps("3078", sheen=0, **no_attacks) == 0.0
    assert _dps("3068", sheen=2, **no_attacks) == 0.0


def test_every_champion_rotation_has_the_count() -> None:
    snap = DataSnapshot.load()
    seen = 0
    for champion in snap.champions:
        for rotations in _phase_rotations(snap, champion).values():
            for rotation in rotations:
                assert rotation["sheen"] >= 0
                seen += 1
    assert seen > 1000


@pytest.mark.parametrize(
    ("champion", "low", "high"), [("Gangplank", 80.0, 110.0), ("Jinx", 45.0, 52.0)],
)
def test_measured_champions(champion: str, low: float, high: float) -> None:
    got = compute_dps(
        DataSnapshot.load(), champion, 11, item_ids=["3078"], target_armor=80.0,
        target_mr=60.0, target_max_hp=2000.0,
    ).weighted_dps
    assert low < got < high
