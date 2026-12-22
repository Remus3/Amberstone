"""RM-2271: Runaan's Hurricane bolts hit OTHER enemies, so they follow the cleave rule.

Wind's Fury fires its bolts "at up to 2 enemies near the target" (CommunityDragon
16.24, both the Rift 3085 and the Arena 223085 tooltip). A bolt never hits the
attack's own target. Every other cleave-to-others proc in the item file (the Hydra
cleaves) is paid ``max(0, targets_in_rotation - 1)``; Runaan's alone was paid two
bolts on every attack, in a single-target rotation too. With S144-R-179's live
Arena numbers (Blade of The Ruined King 5 percent for ranged, the bolts 70 percent
AD + 42 percent AP) that made Runaan's the first item of every Arena marksman.

The bolt count is now ``min(2, targets_in_rotation - 1)``: none in a one-target
rotation, one with a second enemy, two with three or more.
"""

from __future__ import annotations

import unittest

from agents.daemon_slayer._effects_types import CallContext
from agents.daemon_slayer.data_loader import DataSnapshot
from agents.daemon_slayer.effects import ITEM_EFFECTS
from agents.daemon_slayer.rank import rank_items

_RUNAANS = {
    # item id -> one bolt at ``_ctx``: 60% total AD (Rift) / 70% total AD + 42% AP
    # (Arena), CommunityDragon 16.24 BoltDamage.
    "3085": 0.60 * 150.0,
    "223085": 0.70 * 150.0 + 0.42 * 200.0,
}


def _ctx(targets: float) -> CallContext:
    return CallContext(
        base_ad=100.0, bonus_ad=50.0, level=11, ap=200.0, target_max_hp=2000.0,
        caster_max_hp=2000.0, caster_bonus_hp=500.0, is_melee=False,
        targets_in_rotation=targets,
    )


class BoltCountTests(unittest.TestCase):
    def test_bolts_follow_the_other_enemies(self) -> None:
        for iid, one_bolt in _RUNAANS.items():
            proc = ITEM_EFFECTS[iid].periodics[0]
            for targets, bolts in ((1.0, 0.0), (1.5, 0.5), (2.0, 1.0), (3.0, 2.0), (5.0, 2.0)):
                with self.subTest(item=iid, targets=targets):
                    self.assertAlmostEqual(
                        proc.resolve_damage(_ctx(targets)), bolts * one_bolt, places=6,
                    )

    def test_unrelated_procs_do_not_read_the_target_count(self) -> None:
        # The rule is Runaan's own: single-target on-hit and attack procs keep
        # their value whatever the rotation's target count.
        for iid in ("3153", "223153", "6672", "3087", "223087", "3091", "3124"):
            effect = ITEM_EFFECTS.get(iid)
            if effect is None or not effect.periodics:
                continue
            proc = effect.periodics[0]
            with self.subTest(item=iid):
                self.assertAlmostEqual(
                    proc.resolve_damage(_ctx(1.0)), proc.resolve_damage(_ctx(3.0)), places=6,
                )


class ArenaMarksmanFirstItemTests(unittest.TestCase):
    """The s203 hold: Arena marksmen opened Runaan's over Blade of The Ruined King."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.snap = DataSnapshot.load()

    def test_blade_outranks_runaans_for_a_single_target_marksman(self) -> None:
        # The mixed Arena enemy at level 11 (core.measured_enemy_stats).
        target = {"target_armor": 102.0, "target_mr": 78.0,
                  "target_max_hp": 2722.0, "target_bonus_hp": 1198.0}
        for champ in ("Ashe", "Varus", "Kindred", "Lucian", "Graves"):
            res = rank_items(self.snap, champ, 11, mode="ARENA", top_n=60, **target)
            order = [r.item_id for r in res.ranked]
            with self.subTest(champion=champ):
                self.assertIn("223153", order)
                if "223085" in order:
                    self.assertLess(order.index("223153"), order.index("223085"))


if __name__ == "__main__":
    unittest.main()
