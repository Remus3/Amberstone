"""S144-R-182: items that apply on-hit effects a second time.

Guinsoo's Rageblade: "While fully stacked, every third Attack applies On-Hit effects
twice." The engine paid 50% bonus AD for that hit, a number no item record holds.
"""
from __future__ import annotations

import pytest

from agents.daemon_slayer._effects_data import ITEM_EFFECTS
from agents.daemon_slayer._effects_types import CallContext
from agents.daemon_slayer.dps import _per_attack_proc_damage, _rotation_attack_dps

_CTX = CallContext(base_ad=100.0, bonus_ad=0.0, level=11, target_max_hp=2000.0, is_melee=True)


def _proc_dps(*items: str, as_: float = 2.0, sheen: float = 0.0, ctx: CallContext = _CTX) -> float:
    """Proc DPS over 10 seconds without attack damage, resistances or walking."""
    return _rotation_attack_dps(
        {"ad": 0.0, "as": as_}, {"duration": 10.0, "basicTime": 10.0, "sheen": sheen},
        0.0, 0.0, 1.0, 0.75, [ITEM_EFFECTS[i] for i in items], ctx,
    )


def test_rageblade_repeats_the_other_on_hit_item() -> None:
    # 20 attacks: 4 fill the stacks, every third of the other 16 repeats
    hits = (20 + 16 / 3) / 10
    assert _proc_dps("3124") == pytest.approx(30.0 * hits)
    assert _proc_dps("3124", "3153") == pytest.approx((30.0 + 180.0) * hits)
    assert _proc_dps("223124", "223153") == pytest.approx((30.0 + 160.0) * hits)


def test_a_fight_too_short_to_fill_the_stacks_repeats_nothing() -> None:
    assert _proc_dps("3124", as_=0.4) == pytest.approx(30.0 * 0.4)


def test_bonus_ad_alone_adds_nothing() -> None:
    rich = CallContext(base_ad=100.0, bonus_ad=300.0, level=11, is_melee=True)
    assert _proc_dps("3124", ctx=rich) == pytest.approx(_proc_dps("3124"))


@pytest.mark.parametrize("item", ["6672", "3085", "3181", "3078"])
def test_effects_that_are_not_marked_are_not_repeated(item: str) -> None:
    both = _proc_dps("3124", item, sheen=2.0)
    assert both == pytest.approx(_proc_dps("3124") + _proc_dps(item, sheen=2.0))


def test_without_the_item_nothing_is_repeated() -> None:
    assert _proc_dps("3153") == pytest.approx(180.0 * 2.0)


def test_a_burst_combo_ends_before_the_stacks_are_full() -> None:
    rows = [ITEM_EFFECTS["3124"], ITEM_EFFECTS["3153"]]
    assert _per_attack_proc_damage(rows, 0.0, 0.0, 1.0, _CTX) == pytest.approx(210.0)


def test_marked_procs() -> None:
    marked = {p.name for e in ITEM_EFFECTS.values() for p in e.periodics if p.on_hit}
    assert marked == {
        "Wrath", "Mist's Edge", "Fray", "Shadow", "Icathian Bite", "Shock", "Sting",
        "Cleave (primary)", "Gash", "Reap", "Resonate",
    }
