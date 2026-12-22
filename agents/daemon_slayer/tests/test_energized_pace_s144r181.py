"""S144-R-181: attacks and walking set the pace of Energized items.

100 stacks make an Energized attack. An attack gives 6 (15 with Statikk Shiv in the
build), 24 units of walking give 1. The engine used fixed clocks of 2 to 4 seconds,
and read Fulmination's 100 stacks as 100 attacks.
"""
from __future__ import annotations

import pytest

from agents.daemon_slayer import dps as dps_module
from agents.daemon_slayer._effects_data import ITEM_EFFECTS
from agents.daemon_slayer._effects_types import CallContext
from agents.daemon_slayer.dps import _rotation_attack_dps

_DURATION = 10.0


def _hits_per_second(item: str, *others: str, as_: float = 1.0, ms: float = 385.0) -> float:
    ctx = CallContext(
        base_ad=0.0, bonus_ad=0.0, level=1, target_max_hp=2000.0, is_melee=True,
        mode="ARENA" if len(item) == 6 else "SR",
    )

    def total(ids: tuple[str, ...]) -> float:
        return _rotation_attack_dps(
            {"ad": 0.0, "as": as_, "ms": ms},
            {"duration": _DURATION, "basicTime": _DURATION, "sheen": 0},
            0.0, 0.0, 1.0, 0.75, [ITEM_EFFECTS[i] for i in ids], ctx,
        )

    (proc,) = ITEM_EFFECTS[item].periodics
    if not others:
        return total((item,)) / proc.resolve_damage(ctx)
    extra = [ITEM_EFFECTS[i].periodics[0].resolve_damage(ctx) for i in others]
    return total((item, *others)) / (proc.resolve_damage(ctx) + sum(extra))


@pytest.mark.parametrize("item", ["3095", "3094", "6699", "223094", "226699", "443055"])
def test_half_walking_is_one_per_seven_seconds(item: str) -> None:
    assert 1 / _hits_per_second(item) == pytest.approx(7.13, abs=0.01)


def test_standing_still_is_one_per_seventeen_attacks(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dps_module, "_ENERGIZED_WALKING_SHARE", 0.0)
    assert 1 / _hits_per_second("3095") == pytest.approx(100 / 6)
    assert 1 / _hits_per_second("3087") == pytest.approx(100 / 15)


def test_statikk_shiv_speeds_up_the_other_energized_item() -> None:
    assert _hits_per_second("3095", "3087") > 1.5 * _hits_per_second("3095")


def test_only_arena_stormrazor_charges_twice_as_fast() -> None:
    assert _hits_per_second("223095") == pytest.approx(2 * _hits_per_second("3095"))
    fast = {i for i, e in ITEM_EFFECTS.items() for p in e.periodics if p.energized_rate == 2.0}
    assert fast == {"223095"}


def test_never_more_than_one_per_attack() -> None:
    assert _hits_per_second("223095", as_=0.05, ms=2000.0) == pytest.approx(0.05)


def test_energized_procs_stay_out_of_the_per_attack_damage() -> None:
    rows = [e for e in ITEM_EFFECTS.values() if any(p.energized_rate for p in e.periodics)]
    assert len(rows) >= 9
    assert all(p.every_n_attacks == 0 for e in rows for p in e.periodics)


def test_live_damage_per_energized_attack() -> None:
    def hit(item: str, level: int, mode: str = "SR") -> float:
        ctx = CallContext(base_ad=0.0, bonus_ad=0.0, level=level, mode=mode)
        return ITEM_EFFECTS[item].periodics[0].resolve_damage(ctx)

    assert hit("3087", 11) == 60.0
    assert hit("3087", 11, "ARAM") == 70.0
    assert (hit("223087", 1), hit("223087", 18)) == pytest.approx((80.0, 160.0))
    assert (hit("223095", 1), hit("223095", 18)) == pytest.approx((100.0, 250.0))
