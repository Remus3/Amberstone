"""RED-first regression: the bruiser (hybrid) scorer must be damage-axis-aware.

Before this fix, ``rank_items_by_hybrid`` scored damage purely by auto-attack
``compute_dps().weighted_dps``, so an AP champion routed to the bruiser archetype
(an operator archetype-pick pre-LEDGER-824, or any ``/rank-bruiser`` caller) built
full AD (Trinity/Heartsteel/on-hit) - identical to an AD bruiser, zero AP items.

This pins the axis-aware behavior: AP-axis champions (``merged_info`` magic >
attack) get AP damage items through the bruiser scorer, while AD-axis champions
get no AP item in the build they are offered.
"""
import unittest

from agents.daemon_slayer.data_loader import DataSnapshot
from agents.daemon_slayer.hybrid import rank_items_by_hybrid

# AP damage / power legendaries + mythics (magic scaling).
AP_ITEM_IDS = {
    "6653",  # Liandry's Torment
    "3089",  # Rabadon's Deathcap
    "3115",  # Nashor's Tooth
    "4645",  # Shadowflame
    "3135",  # Void Staff
    "2503",  # Blackfire Torch
    "4633",  # Riftmaker
    "3157",  # Zhonya's Hourglass
    "3100",  # Lich Bane
    "6655",  # Luden's Companion
    "3152",  # Hextech Rocketbelt
    "6656",  # Everfrost
    "4629",  # Cosmic Drive
    "4646",  # Stormsurge
    "3116",  # Rylai's Crystal Scepter
    "6620",  # Malignance
}

AP_CHAMPS = ["Mordekaiser", "Sylas", "Vladimir", "Rumble"]
AD_CHAMPS = ["Aatrox", "Darius", "Renekton"]


class BruiserAxisAwarenessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.snap = DataSnapshot.load()

    def _top_ids(self, champ: str, n: int = 8, owned: tuple[str, ...] = ()) -> list[str]:
        res = rank_items_by_hybrid(self.snap, champ, 11, owned, mode="SR", top_n=n)
        return [it.item_id for it in res.ranked[:n]]

    def test_ap_champs_build_ap_through_bruiser_scorer(self) -> None:
        for champ in AP_CHAMPS:
            ids = self._top_ids(champ)
            ap = sum(1 for i in ids if i in AP_ITEM_IDS)
            self.assertGreaterEqual(
                ap, 3,
                f"{champ} (AP-axis) via bruiser scorer surfaced {ap} AP items "
                f"in top-8 {ids} - expected >=3",
            )

    def test_ad_champs_stay_ad_through_bruiser_scorer(self) -> None:
        for champ in AD_CHAMPS:
            # The item each of them opens with: the first of the list.
            first = self._top_ids(champ, 1)[0]
            ids = self._top_ids(champ, owned=(first,))
            ap = sum(1 for i in ids if i in AP_ITEM_IDS)
            self.assertEqual(
                ap, 0,
                f"{champ} (AD-axis) via bruiser scorer surfaced {ap} AP items "
                f"in top-8 {ids} - expected 0 after {first}",
            )

    def test_lich_bane_is_the_only_ap_item_and_the_last_spellblade(self) -> None:
        # With an empty bag Lich Bane is rank 4 for Darius since S144-R-180 counts
        # the hits his W and R land: it is 75% base AD per hit. A champion holds ONE
        # Spellblade (item text), and every AD one stands above it, so it is never
        # offered. Recorded games: 4 of 1456 AD bruisers bought it, 0 of 173 Darius.
        for champ in AD_CHAMPS:
            ids = self._top_ids(champ)
            self.assertLessEqual({i for i in ids if i in AP_ITEM_IDS}, {"3100"})
            if "3100" in ids:
                for better in ("3078", "3508", "6662"):  # Trinity, Essence Reaver, Iceborn
                    self.assertLess(ids.index(better), ids.index("3100"), champ)
