"""S144-R-179: Arena item rows hold the live 16.24 Arena numbers.

Source: the CommunityDragon 16.24 item file, the ``cherry`` block first (that is
Arena; Void Immolation has 3.5% in the base block and 10% there). DDragon prose
settles two rows: Void Immolation deals magic damage, and Plated Steelcaps 14%.
"""
from __future__ import annotations

import unittest

from agents.daemon_slayer._effects_data import ITEM_EFFECTS
from agents.daemon_slayer._effects_types import MAGICAL, CallContext
from agents.daemon_slayer._item_variants import LOCKET_CHARGED_SHARE, item_variant


def _ctx(level: int = 11, *, melee: bool = True, target_max_hp: float = 2000.0) -> CallContext:
    return CallContext(
        base_ad=100.0, bonus_ad=100.0, ap=100.0, level=level, target_max_hp=target_max_hp,
        target_current_hp_pct=0.5, caster_max_hp=3000.0, caster_bonus_hp=1000.0,
        caster_bonus_armor=100.0, caster_lethality=20.0, targets_in_rotation=2.0,
        is_melee=melee, mode="ARENA",
    )


_DARK_L11 = 10.0 + 100.0 / 17.0
_BOLT_L11 = 175.0 + 780.0 / 17.0


class LiveArenaNumberTests(unittest.TestCase):
    def test_first_proc_per_item(self) -> None:
        for iid, formula, melee, ranged in (
            ("223153", "8% / 5% current HP", 80.0, 50.0),
            ("446632", "180% base AD + 6% / 4% max HP", 300.0, 260.0),
            # One bolt: the second of the 2 targets is the only other enemy (RM-2271).
            ("223085", "1 bolt x (70% AD + 42% AP)", 182.0, 182.0),
            ("223302", "30 + 10% bonus AD + 10% AP", 50.0, 50.0),
            ("223115", "15 + 20% AP", 35.0, 35.0),
            ("226672", "150 to L8, +5 a level, ranged 80%", 165.0, 132.0),
            ("223181", "120% base AD + 5% max HP, ranged 70%", 270.0, 189.0),
            ("223742", "80 + 120% base AD", 200.0, 200.0),
            ("443054", "20-40 + 25% / 10-20 + 20% armor", 2 * _DARK_L11 + 25, _DARK_L11 + 20),
            ("443090", "0.7% / 0.5% max HP", 14.0, 10.0),
            ("223100", "75% base AD + 70% AP", 145.0, 145.0),
            ("222510", "100% base AD + 10% AP", 110.0, 110.0),
            ("226662", "150% base AD + 25% bonus armor", 175.0, 175.0),
            ("223068", "(20 + 5% bonus HP) x 2 targets", 140.0, 140.0),
            ("226664", "(15 + 5% bonus HP) x 2 targets", 130.0, 130.0),
            ("223069", "(20 + 10% bonus HP) x 2 targets", 240.0, 240.0),
            ("222503", "10 + 2% AP a half second", 12.0, 12.0),
            ("222502", "15-25 + 3% bonus HP", 45.0 + 100.0 / 17.0, 45.0 + 100.0 / 17.0),
            ("224646", "180 + 30% AP", 210.0, 210.0),
            ("226655", "2.75 x (80 + 5% AP)", 233.75, 233.75),
            ("444636", "160 + 40% AP + 25% bonus AD", 225.0, 225.0),
            ("226699", "10% / 8% current HP", 100.0, 80.0),
            ("226692", "8% / 5% max HP", 160.0, 100.0),
            ("223146", "175-253 + 30% AP", _BOLT_L11 + 30.0, _BOLT_L11 + 30.0),
            ("226631", "cleave 40% / 20% AD", 80.0, 40.0),
            ("223074", "cleave 40% AD + 28% AP, ranged half", 108.0, 54.0),
            ("226698", "cleave 60% / 30% AD", 120.0, 60.0),
        ):
            proc = ITEM_EFFECTS[iid].periodics[0]
            for is_melee, want in ((True, melee), (False, ranged)):
                with self.subTest(item=iid, melee=is_melee, formula=formula):
                    self.assertAlmostEqual(
                        proc.resolve_damage(_ctx(melee=is_melee)), want, places=6)

    def test_cooldowns(self) -> None:
        for iid, seconds in (("226655", 6.0), ("444636", 8.0), ("223146", 30.0), ("4017", 8.0)):
            with self.subTest(item=iid):
                self.assertEqual(ITEM_EFFECTS[iid].periodics[0].every_n_seconds, seconds)

    def test_void_immolation_is_magic_damage(self) -> None:
        self.assertEqual(ITEM_EFFECTS["223069"].periodics[0].damage_type, MAGICAL)

    def test_hellfire_burn_grows_with_the_targets_extra_health(self) -> None:
        proc = ITEM_EFFECTS["4017"].periodics[0]
        # 7% + 0.05% x 20 lethality = 8% of current health (half of the maximum)
        for target_hp, factor in ((2000.0, 1.0), (3000.0, 1.0), (5000.0, 2.0), (6000.0, 3.0),
                                  (9000.0, 3.0)):
            with self.subTest(target_hp=target_hp):
                got = proc.resolve_damage(_ctx(target_max_hp=target_hp))
                self.assertAlmostEqual(got, 0.08 * factor * 0.5 * target_hp, places=6)

    def test_plain_fields(self) -> None:
        for iid, field, want in (
            ("226664", "takedown_eruption_bonus_hp_ratio", 0.20),
            ("223118", "magic_burst_base", 345.0),
            ("223050", "magic_burst_base", 375.0),
            ("223050", "magic_burst_ap_ratio", 0.50),
            ("224646", "magic_burst_base", 180.0),
            ("224646", "magic_burst_ap_ratio", 0.30),
            ("226655", "magic_burst_base", 220.0),
            ("226655", "magic_burst_ap_ratio", 0.1375),
            ("223152", "magic_burst_base", 135.0),
            ("223152", "magic_burst_ap_ratio", 0.15),
            ("226631", "physical_burst_total_ad_ratio", 1.75),
            ("223074", "physical_burst_total_ad_ratio", 1.30),
            ("223053", "bonus_ad_pct_base_ad", 0.50),
            ("223003", "bonus_ap_pct_bonus_mp", 0.02),
            ("223040", "bonus_ap_pct_bonus_mp", 0.04),
            ("223042", "bonus_ad_pct_max_mp", 0.03),
            ("223047", "basic_attack_damage_reduction", 0.14),
            ("223110", "enemy_attack_speed_slow", 0.30),
            ("223065", "heal_amp_pct", 0.30),
            ("4015", "giant_slayer_pct_per_100hp", 0.005),
        ):
            with self.subTest(item=iid, field=field):
                self.assertAlmostEqual(getattr(ITEM_EFFECTS[iid], field), want)

    def test_shields_and_heals(self) -> None:
        shields = (
            ("223053", 11, {"bonus_hp": 1000.0}, 700.0),
            ("226673", 1, {}, 400.0),
            ("226673", 18, {}, 1000.0),
            ("226692", 11, {"bonus_ad": 100.0}, 350.0),
        )
        for iid, level, stats, want in shields:
            with self.subTest(item=iid, level=level):
                got = ITEM_EFFECTS[iid].shield.resolve_magnitude(level, **stats)
                self.assertAlmostEqual(got, want, places=6)
        self.assertAlmostEqual(
            ITEM_EFFECTS["226610"].heal.resolve_magnitude(base_ad=100.0), 150.0)
        self.assertAlmostEqual(
            ITEM_EFFECTS["226333"].heal.resolve_magnitude(bonus_ad=100.0), 50.0)

    def test_innervating_locket_grows_with_level(self) -> None:
        row = ITEM_EFFECTS["447104"]
        # 49% of a round: the charges start at zero and 30 of them are needed.
        for level, want in ((1, 49.0), (18, 122.5), (0, 85.75)):
            with self.subTest(level=level):
                got = item_variant(row, "ARENA", is_melee=True, level=level).bonus_ap_stacked
                self.assertAlmostEqual(got, want)

    def test_innervating_locket_never_earns_the_full_power(self) -> None:
        # The share is what is left of a round after 30 charges, at the casts per
        # round of the recorded games (15.4 per champion, four champions).
        self.assertAlmostEqual(LOCKET_CHARGED_SHARE, 1.0 - 30.0 / (4 * 15.4), delta=0.03)


if __name__ == "__main__":
    unittest.main()
