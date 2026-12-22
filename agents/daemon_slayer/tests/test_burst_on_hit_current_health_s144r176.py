"""A burst combo lowers the target, so a current-health on-hit falls with it.

S144-R-176 gave Blade of The Ruined King its ARAM share (12% melee), and AP
assassins started to open it: the combo walker credited every auto attack in the
combo with a FULL-health hit, although the casts before it had already taken
part of the target's health away.
"""
from __future__ import annotations

import unittest

from agents.daemon_slayer import burst, dps
from agents.daemon_slayer.data_loader import DataSnapshot

_SNAP = DataSnapshot.load()
_BLADE = "3153"
_WITS_END = "3091"
# The mixed ARAM enemy the shipped tables are planned against.
_TARGET = {
    "target_armor": 110.0, "target_mr": 80.0,
    "target_max_hp": 3200.0, "target_bonus_hp": 1670.7,
}


def _burst(items, champion="Akali", mode="ARAM", **kwargs):
    return burst.compute_burst_damage(
        _SNAP, champion, 11, items, mode=mode, **(_TARGET | kwargs)
    )


def _attacks(result):
    return [c.final_damage for c in result.per_cast if not c.is_ability]


class CurrentHealthOnHitFallsInsideTheCombo(unittest.TestCase):
    def test_a_later_attack_reads_the_health_the_combo_left(self):
        first, second = _attacks(_burst([_BLADE]))
        self.assertLess(second, first)

    def test_each_attack_is_the_probe_at_its_own_health(self):
        result = _burst([_BLADE])
        dealt = 0.0
        for cast in result.per_cast:
            if not cast.is_ability:
                left = 1.0 - dealt / _TARGET["target_max_hp"]
                probe = dps.compute_dps(
                    _SNAP, "Akali", 11, [_BLADE], mode="ARAM",
                    target_current_hp_pct=left, **_TARGET,
                )
                self.assertAlmostEqual(
                    cast.final_damage,
                    probe.avg_attack_dmg + probe.per_attack_on_hit_damage,
                    places=6,
                )
            dealt += cast.final_damage

    def test_the_starting_health_of_the_request_reaches_the_attacks(self):
        self.assertLess(
            _attacks(_burst([_BLADE], target_current_hp_pct=0.5))[0],
            _attacks(_burst([_BLADE]))[0],
        )

    def test_a_dead_target_takes_no_current_health_damage(self):
        frail = _attacks(_burst([_BLADE], target_max_hp=300.0))
        bare = dps.compute_dps(
            _SNAP, "Akali", 11, [_BLADE], mode="ARAM",
            **(_TARGET | {"target_max_hp": 300.0}),
        )
        self.assertAlmostEqual(frail[-1], bare.avg_attack_dmg, places=6)

    def test_a_flat_on_hit_does_not_fall(self):
        first, second = _attacks(_burst([_WITS_END]))
        self.assertAlmostEqual(first, second, places=6)


if __name__ == "__main__":
    unittest.main()
