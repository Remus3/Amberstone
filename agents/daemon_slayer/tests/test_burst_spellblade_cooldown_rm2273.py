"""RM-2273 - a burst combo keeps the 1.5 second Spellblade cooldown.

Every Spellblade item carries ``SpellbladeCooldown`` 1.5 in the CommunityDragon
16.24 item file, and the cooldown starts at the empowered attack. The burst
scorer fired a second Spellblade hit on every ability-then-attack step, so a six
token combo of about 1.6 seconds was paid two hits. The rotation data of the
engine says one: lolmath gives Ekko's and Diana's 3 second bursts ``sheen`` 1.
"""

import unittest

from agents.daemon_slayer.burst import compute_burst_damage
from agents.daemon_slayer.data_loader import DataSnapshot
from agents.daemon_slayer.dps import _phase_rotations
from agents.daemon_slayer.effects import ITEM_EFFECTS

SPELLBLADE_IDS = sorted(
    iid for iid, eff in ITEM_EFFECTS.items() if eff.unique_passive_key == "spellblade"
)
TRINITY = "3078"
SUNDERER = "446632"
ARENA_ENEMY = {
    "target_armor": 102.0, "target_mr": 78.0,
    "target_max_hp": 2722.0, "target_bonus_hp": 1198.0,
}


class BurstSpellbladeCooldownTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.snap = DataSnapshot.load()

    def _burst(self, champ, items, combo=None, mode="SR"):
        return compute_burst_damage(
            self.snap, champ, 11, items, mode=mode, combo_sequence=combo, **ARENA_ENEMY,
        )

    def test_two_quick_attacks_pay_one_hit(self) -> None:
        r = self._burst("Akali", [TRINITY], ("Q", "AA", "W", "AA"))
        self.assertEqual(r.spellblade_procs, 1)

    def test_every_spellblade_item_keeps_the_cooldown(self) -> None:
        self.assertGreaterEqual(len(SPELLBLADE_IDS), 16)
        for iid in SPELLBLADE_IDS:
            with self.subTest(item=iid):
                r = self._burst("Ekko", [iid], ("Q", "AA", "W", "AA"), mode="ARENA")
                self.assertEqual(r.spellblade_procs, 1)

    def test_a_long_combo_pays_the_second_hit(self) -> None:
        # The first hit lands at 0.25 s, so the cooldown ends at 1.75 s. W is cast after
        # the third attack, at about 2.2 s; in the short combo it is cast before 1.75 s.
        short = self._burst("Akali", [TRINITY], ("Q", "AA", "W", "AA"))
        r = self._burst("Akali", [TRINITY], ("Q", "AA", "AA", "AA", "W", "AA"))
        self.assertEqual((short.spellblade_procs, r.spellblade_procs), (1, 2))

    def test_mage_assassins_match_their_own_burst_rotation(self) -> None:
        for champ in ("Ekko", "Diana"):
            burst = next(
                r for r in _phase_rotations(self.snap, champ)["mid"] if r["duration"] == 3
            )
            r = self._burst(champ, [SUNDERER], mode="ARENA")
            with self.subTest(champion=champ):
                self.assertEqual(r.spellblade_procs, burst["sheen"])

    def test_other_procs_do_not_move(self) -> None:
        # Two attacks still pay two on-hits (Wit's End, Nashor's Tooth, Blade of The
        # Ruined King), one Lightshield Strike and no Spellblade.
        for iid in ("3091", "3115", "3153"):
            with self.subTest(item=iid):
                one = self._burst("Akali", [iid], ("Q", "AA"))
                two = self._burst("Akali", [iid], ("Q", "AA", "W", "AA"))
                self.assertEqual(two.spellblade_procs, 0)
                bare_one = self._burst("Akali", [], ("Q", "AA"))
                bare_two = self._burst("Akali", [], ("Q", "AA", "W", "AA"))
                self.assertGreater(
                    two.auto_attack_damage - bare_two.auto_attack_damage,
                    1.5 * (one.auto_attack_damage - bare_one.auto_attack_damage),
                )
        r = self._burst("Akali", ["6610"], ("Q", "AA", "W", "AA"))
        self.assertEqual((r.lightshield_strike_procs, r.spellblade_procs), (1, 0))


if __name__ == "__main__":
    unittest.main()
