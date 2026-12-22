"""S144-R-176: items that split by owner range or by mode use the live numbers.

Numbers: CommunityDragon 16.24 item file (``mDataValues`` and its ``ARAM``
override block). DDragon prose for these items names no number, for example
Blade of The Ruined King: "Attacks deal a percentage of enemy's current Health
as bonus physical damage On-Hit."
"""

from __future__ import annotations

import unittest
from dataclasses import replace

from agents.daemon_slayer.data_loader import DataSnapshot
from agents.daemon_slayer.dps import compute_dps
from agents.daemon_slayer.effects import ITEM_EFFECTS, collect_effects, dedupe_context
from agents.daemon_slayer._effects_types import CallContext
from agents.daemon_slayer.ehp import compute_ehp

# item, proc index -> (melee, ranged, ARAM melee, ARAM ranged) at _ctx.
_PROC_ROWS = {
    ("3153", 0): (270.0, 180.0, 360.0, 300.0),
    ("6672", 0): (200.0, 160.0, 200.0, 200.0),
    ("3181", 0): (270.0, 189.0, 270.0, 189.0),
    ("3748", 0): (30.0, 15.0, 30.0, 15.0),
    ("3748", 1): (90.0, 45.0, 90.0, 45.0),
    ("223748", 0): (30.0, 15.0, 30.0, 15.0),
    ("3074", 0): (60.0, 30.0, 60.0, 30.0),
    ("3077", 0): (60.0, 30.0, 60.0, 30.0),
    ("6631", 0): (60.0, 30.0, 60.0, 30.0),
    ("6698", 0): (60.0, 30.0, 60.0, 30.0),
    ("6653", 0): (60.0, 60.0, 54.0, 54.0),
    ("3087", 0): (60.0, 60.0, 70.0, 70.0),
    ("3118", 0): (195.0, 195.0, 128.4, 128.4),
}


def _ctx(**kw) -> CallContext:
    return CallContext(
        base_ad=100.0, bonus_ad=50.0, level=18, ap=100.0, target_max_hp=3000.0,
        caster_max_hp=3000.0, targets_in_rotation=2.0, ult_casts_per_sec=1.0, **kw,
    )


class ProcSplitTests(unittest.TestCase):
    def test_every_split_proc_has_the_live_value(self) -> None:
        cases = ((True, "SR"), (False, "SR"), (True, "ARAM"), (False, "ARAM"))
        for (iid, idx), want in _PROC_ROWS.items():
            proc = ITEM_EFFECTS[iid].periodics[idx]
            for (melee, mode), value in zip(cases, want, strict=True):
                with self.subTest(item=iid, proc=idx, melee=melee, mode=mode):
                    got = proc.resolve_damage(_ctx(is_melee=melee, mode=mode))
                    self.assertAlmostEqual(got, value, places=6)


class CollectedFieldTests(unittest.TestCase):
    def _collected(self, iid: str, attackrange: float, mode: str):
        ctx = replace(dedupe_context({}, {"attackrange": attackrange}, 11), mode=mode)
        return collect_effects([iid], ctx)[0]

    def test_ranged_owner(self) -> None:
        for iid, field, melee, ranged in (
            ("3161", "ability_damage_amp_per_stack", 0.03, 0.015),
            ("223161", "ability_damage_amp_per_stack", 0.03, 0.015),
            ("3877", "damage_amp_pct", 0.08, 0.05),
        ):
            with self.subTest(item=iid):
                self.assertEqual(getattr(self._collected(iid, 175, "SR"), field), melee)
                self.assertEqual(getattr(self._collected(iid, 550, "SR"), field), ranged)

    def test_aram_owner(self) -> None:
        for iid, field, rift, aram in (
            ("3074", "physical_burst_total_ad_ratio", 0.8, 1.0),
            ("6631", "physical_burst_total_ad_ratio", 0.8, 1.0),
            ("3118", "magic_burst_base", 180.0, 120.0),
            ("3118", "magic_burst_ap_ratio", 0.15, 0.084),
        ):
            with self.subTest(item=iid, field=field):
                self.assertEqual(getattr(self._collected(iid, 175, "SR"), field), rift)
                self.assertEqual(getattr(self._collected(iid, 175, "ARAM"), field), aram)

    def test_a_context_without_a_mode_keeps_the_table_row(self) -> None:
        ctx = dedupe_context({}, {"attackrange": 550}, 11)
        self.assertIs(collect_effects(["3161"], ctx)[0], ITEM_EFFECTS["3161"])


class ScorerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.snap = DataSnapshot.load()

    def _dps(self, champ: str, mode: str) -> float:
        return compute_dps(
            self.snap, champ, 18, ["3153"], mode=mode, target_armor=100.0,
            target_mr=60.0, target_max_hp=3000.0,
        ).weighted_dps

    def test_attack_dps_of_the_backlog_row(self) -> None:
        for champ, mode, want in (
            ("Vayne", "SR", 136.3), ("Vayne", "ARAM", 187.4),
            ("Jinx", "SR", 60.2), ("Irelia", "ARAM", 261.3),
        ):
            with self.subTest(champ=champ, mode=mode):
                self.assertAlmostEqual(self._dps(champ, mode), want, delta=0.1)

    def test_the_per_attack_figure_the_burst_scorer_reads(self) -> None:
        for champ, want in (("Irelia", 90.0), ("Vayne", 60.0)):
            with self.subTest(champ=champ):
                got = compute_dps(
                    self.snap, champ, 11, ["3153"], target_max_hp=1000.0,
                ).per_attack_on_hit_damage
                self.assertAlmostEqual(got, want, places=6)

    def test_aram_shield_and_heal(self) -> None:
        def ehp(iid: str, mode: str):
            return compute_ehp(self.snap, "Garen", 11, [iid], mode=mode)

        rift, aram = ehp("3053", "SR"), ehp("3053", "ARAM")
        self.assertAlmostEqual(aram.shield_any / rift.shield_any, 0.7 / 0.6, places=6)
        rift, aram = ehp("6333", "SR"), ehp("6333", "ARAM")
        self.assertAlmostEqual(
            dict(aram.heal_sources)["6333"] / dict(rift.heal_sources)["6333"],
            1.0 / 0.75, places=6,
        )


if __name__ == "__main__":
    unittest.main()
