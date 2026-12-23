"""RM-2294 - a rotation never hits more enemies than the mode has.

lolmath's scenarios are written for the Rift: Karthus' Requiem and Soraka's Wish
name five targets. An Arena round is team against team, and all 8436 teams of the
1406 cached queue 1750 games (patches 16.10 to 16.21) have three players, so three
is the most an area proc can hit there. The filed premise, two players and so one
Runaan's bolt at most, holds for the older queue 1700 only.
"""

import unittest

from agents.daemon_slayer._effects_types import CallContext
from agents.daemon_slayer.data_loader import DataSnapshot
from agents.daemon_slayer.dps import (
    ENEMY_TEAM_SIZE,
    PHASES,
    _phase_rotations,
    compute_dps,
)
from agents.daemon_slayer.effects import ITEM_EFFECTS

RUNAANS = ("3085", "223085")
ENEMY = {
    "target_armor": 102.0, "target_mr": 78.0,
    "target_max_hp": 2722.0, "target_bonus_hp": 1198.0,
}


def _targets(snap, champ, mode):
    return [
        float(r.get("numberOfTargets", 1.0) or 1.0)
        for p in PHASES for r in _phase_rotations(snap, champ, mode)[p]
    ]


class RotationTargetsByModeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.snap = DataSnapshot.load()

    def test_arena_rotations_stop_at_three_enemies(self) -> None:
        self.assertEqual(ENEMY_TEAM_SIZE["ARENA"], 3.0)
        cut = set()
        for champ in self.snap.champions:
            self.assertLessEqual(max(_targets(self.snap, champ, "ARENA"), default=1.0), 3.0)
            if _targets(self.snap, champ, "ARENA") != _targets(self.snap, champ, "SR"):
                cut.add(champ)
        self.assertEqual(cut, {"Karthus", "Soraka", "Mordekaiser"})

    def test_rift_and_aram_keep_five(self) -> None:
        for mode in ("SR", "ARAM"):
            with self.subTest(mode=mode):
                self.assertEqual(max(_targets(self.snap, "Karthus", mode)), 5.0)

    def test_the_scenario_data_is_not_changed(self) -> None:
        _phase_rotations(self.snap, "Karthus", "ARENA")
        self.assertEqual(max(_targets(self.snap, "Karthus", "SR")), 5.0)

    def _gain(self, champ, item, mode):
        def dps(items):
            return compute_dps(self.snap, champ, 16, items, mode=mode, **ENEMY).weighted_dps
        return dps([item]) - dps([])

    def test_area_procs_shrink_and_single_target_procs_do_not(self) -> None:
        saved = ENEMY_TEAM_SIZE["ARENA"]
        try:
            capped = {i: self._gain("Mordekaiser", i, "ARENA") for i in ("223068", "223153")}
            ENEMY_TEAM_SIZE["ARENA"] = 5.0
            wide = {i: self._gain("Mordekaiser", i, "ARENA") for i in capped}
        finally:
            ENEMY_TEAM_SIZE["ARENA"] = saved
        self.assertLess(capped["223068"], wide["223068"])  # Sunfire Aegis, an aura
        self.assertEqual(capped["223153"], wide["223153"])  # Blade of The Ruined King

    def test_runaans_bolts_hit_other_enemies_only(self) -> None:
        for iid in RUNAANS:
            proc = ITEM_EFFECTS[iid].periodics[0]
            paid = [
                proc.resolve_damage(CallContext(
                    base_ad=100.0, bonus_ad=0.0, level=11, targets_in_rotation=t,
                ))
                for t in (1.0, 2.0, 3.0, 5.0)
            ]
            with self.subTest(item=iid):
                self.assertEqual(paid[0], 0.0)
                self.assertAlmostEqual(paid[2], 2 * paid[1])
                self.assertEqual(paid[3], paid[2])


if __name__ == "__main__":
    unittest.main()
