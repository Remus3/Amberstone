"""S144-R-177: Rift and ARAM item rows hold the live 16.24 numbers.

Every expected value is the CommunityDragon 16.24 formula evaluated by hand at
``_ctx``; the formula stands beside it.
"""

from __future__ import annotations

import unittest
from dataclasses import replace

from agents.daemon_slayer._effects_types import CallContext
from agents.daemon_slayer.dps import _per_attack_proc_damage, _periodic_proc_dps
from agents.daemon_slayer.effects import ITEM_EFFECTS


def _ctx(level: int = 11, *, melee: bool = True, mode: str = "SR") -> CallContext:
    return CallContext(
        base_ad=100.0, bonus_ad=50.0, level=level, ap=200.0, target_max_hp=2000.0,
        caster_max_hp=3000.0, caster_bonus_hp=1000.0, caster_lethality=20.0,
        is_melee=melee, mode=mode,
    )


class ProcNumberTests(unittest.TestCase):
    def test_damage_at_level_11(self) -> None:
        for iid, melee, ranged, formula in (
            ("3302", 55.0, 55.0, "30 + 10% bonus AD + 10% AP"),
            ("6672", 165.0, 132.0, "150 + 5 per level above 8, ranged 80%"),
            ("3100", 165.0, 165.0, "75% base AD + 45% AP"),
            ("3068", 35.0, 35.0, "20 + 1.5% bonus health"),
            # _ctx has one target: the bolts need other enemies (RM-2271).
            ("3085", 0.0, 0.0, "2 bolts of 60% AD at other enemies, none here"),
            ("6699", 160.0, 120.0, "8% / 6% of current health"),
            ("6692", 160.0, 100.0, "8% / 5% of maximum health"),
            ("6655", 170.0, 170.0, "2 x (75 + 5% AP)"),
            ("2520", 70.0, 35.0, "40 + 1.5 per lethality, ranged half"),
            ("667109", 40 + 1100 / 17 + 80 + 120, 40 + 1100 / 17 + 80 + 120,
             "40 to 150 + 40% AP + 4% maximum health"),
            ("663146", 175 + 780 / 17 + 60 + 15, 175 + 780 / 17 + 60 + 15,
             "175 to 253 + 30% AP + 30% bonus AD"),
        ):
            proc = ITEM_EFFECTS[iid].periodics[0]
            for is_melee, want in ((True, melee), (False, ranged)):
                with self.subTest(item=iid, melee=is_melee, formula=formula):
                    got = proc.resolve_damage(_ctx(melee=is_melee))
                    self.assertAlmostEqual(got, want, places=6)

    def test_runaans_two_bolts_with_two_other_enemies(self) -> None:
        proc = ITEM_EFFECTS["3085"].periodics[0]
        ctx = replace(_ctx(melee=False), targets_in_rotation=3.0)
        self.assertAlmostEqual(proc.resolve_damage(ctx), 180.0, places=6)

    def test_kraken_ramp(self) -> None:
        proc = ITEM_EFFECTS["6672"].periodics[0]
        for level, want in ((1, 150), (8, 150), (9, 155), (11, 165), (18, 200)):
            with self.subTest(level=level):
                self.assertAlmostEqual(proc.resolve_damage(_ctx(level)), want)

    def test_cooldowns(self) -> None:
        for iid, seconds in (
            ("6610", 10.0), ("2520", 20.0), ("3146", 60.0), ("663146", 20.0),
            ("3145", 40.0), ("6655", 12.0),
        ):
            with self.subTest(item=iid):
                self.assertEqual(ITEM_EFFECTS[iid].periodics[0].every_n_seconds, seconds)


class EclipseCadenceTests(unittest.TestCase):
    """Two hits deal it, at most once per 6 seconds; the first pair counts."""

    def test_sustained_once_per_six_seconds(self) -> None:
        dps = _periodic_proc_dps(
            [ITEM_EFFECTS["6692"]], 20.0, 12.0, 0.0, 0.0, 1.0, _ctx())
        self.assertAlmostEqual(dps, 160.0 / 6.0, places=6)

    def test_a_slow_attacker_waits_for_the_second_hit(self) -> None:
        dps = _periodic_proc_dps(
            [ITEM_EFFECTS["6692"]], 2.0, 8.0, 0.0, 0.0, 1.0, _ctx())
        self.assertAlmostEqual(dps, 160.0 / 8.0, places=6)

    def test_the_burst_path_still_counts_it(self) -> None:
        per_hit = _per_attack_proc_damage(
            [ITEM_EFFECTS["6692"]], 0.0, 0.0, 1.0, _ctx())
        self.assertAlmostEqual(per_hit, 80.0, places=6)


class PlainFieldTests(unittest.TestCase):
    def test_burst_and_stat_fields(self) -> None:
        for iid, field, want in (
            ("3053", "bonus_ad_pct_base_ad", 0.50),
            ("6655", "magic_burst_base", 150.0),
            ("6655", "magic_burst_ap_ratio", 0.10),
            ("3152", "magic_burst_base", 135.0),
            ("3152", "magic_burst_ap_ratio", 0.15),
        ):
            with self.subTest(item=iid, field=field):
                self.assertAlmostEqual(getattr(ITEM_EFFECTS[iid], field), want)

    def test_sundered_sky_heal(self) -> None:
        heal = ITEM_EFFECTS["6610"].heal
        got = heal.resolve_magnitude(base_ad=100.0, missing_hp=1000.0)
        self.assertAlmostEqual(got, 90.0 + 40.0)
        ranged = heal.resolve_magnitude(base_ad=100.0, missing_hp=1000.0, is_ranged=True)
        self.assertAlmostEqual(ranged, 65.0)

    def test_shields_by_level(self) -> None:
        for iid, points in (
            ("3155", ((1, 110.0), (11, 210.0), (18, 280.0))),
            ("6673", ((8, 400.0), (9, 430.0), (18, 700.0))),
            ("3173", ((8, 90.0), (9, 100.0), (18, 190.0))),
            ("6692", ((1, 150.0), (18, 150.0))),
        ):
            for level, want in points:
                with self.subTest(item=iid, level=level):
                    got = ITEM_EFFECTS[iid].shield.resolve_magnitude(level)
                    self.assertAlmostEqual(got, want, places=6)


if __name__ == "__main__":
    unittest.main()
