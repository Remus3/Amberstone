"""RM-2272: the engine knows ARAM Mayhem (``KIWI``) apart from ARAM.

Mayhem is played on the ARAM map with the ARAM champion modifiers. The
CommunityDragon 16.24 item file has override blocks for it (``Kiwi``). For the items
the engine splits by mode they repeat the ARAM numbers, except Blade of The Ruined
King, whose block sets 9 / 6 percent, the Rift values. Liandry's Torment has an ARAM
block (1.8 percent) and no ``Kiwi`` block, so Mayhem falls back to the Rift 2 percent.
"""
from __future__ import annotations

import unittest

from agents.daemon_slayer._effects_types import CallContext
from agents.daemon_slayer.burst import compute_burst_damage
from agents.daemon_slayer.data_loader import DataSnapshot
from agents.daemon_slayer.dps import compute_dps
from agents.daemon_slayer.effects import ITEM_EFFECTS
from agents.daemon_slayer.ehp import compute_ehp
from agents.daemon_slayer.rank import mode_filter_note, rank_items

_BOTRK = "3153"
_LIANDRY = "6653"
_TARGET = {"target_armor": 80.0, "target_mr": 50.0, "target_max_hp": 2500.0}


def _proc(item_id: str, mode: str, *, is_melee: bool = True) -> float:
    ctx = CallContext(
        level=11, base_ad=100.0, bonus_ad=50.0, target_max_hp=2000.0,
        is_melee=is_melee, mode=mode,
    )
    damage = ITEM_EFFECTS[item_id].periodics[0].bonus_damage
    return float(damage(ctx)) if callable(damage) else float(damage)


class MayhemItemValueTests(unittest.TestCase):
    def test_blade_of_the_ruined_king_keeps_the_rift_share(self) -> None:
        for is_melee, rift, aram in ((True, 180.0, 240.0), (False, 120.0, 200.0)):
            with self.subTest(is_melee=is_melee):
                self.assertAlmostEqual(_proc(_BOTRK, "SR", is_melee=is_melee), rift)
                self.assertAlmostEqual(_proc(_BOTRK, "ARAM", is_melee=is_melee), aram)
                self.assertAlmostEqual(_proc(_BOTRK, "KIWI", is_melee=is_melee), rift)

    def test_liandry_keeps_the_rift_burn(self) -> None:
        self.assertAlmostEqual(_proc(_LIANDRY, "KIWI"), _proc(_LIANDRY, "SR"))
        self.assertLess(_proc(_LIANDRY, "ARAM"), _proc(_LIANDRY, "SR"))

    def test_other_items_read_the_aram_value(self) -> None:
        for item_id in ("6672", "3087", "3118", "3074", "6692"):
            with self.subTest(item=item_id):
                snap = DataSnapshot.load()
                got = {
                    m: compute_burst_damage(
                        snap, "Yasuo", 11, [item_id], mode=m, **_TARGET,
                    ).total_burst_damage
                    for m in ("ARAM", "KIWI")
                }
                self.assertAlmostEqual(got["KIWI"], got["ARAM"], places=6)


class MayhemModeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.snap = DataSnapshot.load()

    def test_champion_modifiers_are_those_of_aram(self) -> None:
        for champ in ("Akshan", "Alistar", "Annie"):
            with self.subTest(champion=champ):
                dps = {
                    m: compute_dps(self.snap, champ, 11, [], mode=m, **_TARGET).weighted_dps
                    for m in ("SR", "ARAM", "KIWI")
                }
                self.assertAlmostEqual(dps["KIWI"], dps["ARAM"], places=6)
                self.assertNotAlmostEqual(dps["KIWI"], dps["SR"], places=3)
                ehp = {
                    m: compute_ehp(self.snap, champ, 11, [], mode=m).blended_ehp
                    for m in ("ARAM", "KIWI")
                }
                self.assertAlmostEqual(ehp["KIWI"], ehp["ARAM"], places=6)

    def test_the_item_pool_is_that_of_the_aram_map(self) -> None:
        pools = {
            m: {r.item_id for r in rank_items(
                self.snap, "Ezreal", 11, [], mode=m, top_n=500, **_TARGET,
            ).ranked}
            for m in ("ARAM", "KIWI")
        }
        self.assertTrue(pools["ARAM"])
        self.assertEqual(pools["KIWI"], pools["ARAM"])
        self.assertEqual(mode_filter_note("KIWI"), "mode=KIWI -> maps id 12")

    def test_lower_case_is_the_same_mode(self) -> None:
        got = [
            compute_dps(self.snap, "Fiora", 11, [_BOTRK], mode=m, **_TARGET).weighted_dps
            for m in ("kiwi", "KIWI", "ARAM")
        ]
        self.assertAlmostEqual(got[0], got[1], places=6)
        self.assertLess(got[1], got[2])


if __name__ == "__main__":
    unittest.main()
