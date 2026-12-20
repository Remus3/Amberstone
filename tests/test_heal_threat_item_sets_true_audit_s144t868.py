"""The heal-threat item sets agree with the DDragon catalog the repo ships.

The callout says "no anti-heal, buy Grievous" as a fact, so an item missing
from the Grievous set makes it false, and an item that does not heal makes the
"N heal items" reason false. Both sets were typed by hand and had drifted.
"""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

from core import heal_threat as ht

_DS = Path(__file__).resolve().parent.parent / "data" / "daemon_slayer"
_TAG = re.compile(r"<[^>]+>")
_STATS = re.compile(r"<stats>(.*?)</stats>", re.DOTALL)

# Healing that is an effect, not a printed stat: Death's Dance, Sundered Sky,
# Riftmaker and Spirit Visage.
_EFFECT_HEALERS = {"6333", "6610", "4633", "3065"}


def _catalog() -> dict:
    patch = (_DS / "current.txt").read_text(encoding="utf-8").strip()
    raw = json.loads((_DS / patch / "items.json").read_text(encoding="utf-8"))
    return raw.get("data", raw)


def _text(item: dict) -> str:
    return _TAG.sub(" ", item.get("description", ""))


def _printed_sustain_ids(items: dict) -> set[str]:
    """Finished SR / ARAM shop items whose stat block prints lifesteal."""
    out = set()
    for iid, item in items.items():
        stats = _STATS.search(item.get("description", ""))
        if not stats or not re.search(r"Life Steal|Omnivamp", stats.group(1)):
            continue
        gold, maps = item["gold"], item["maps"]
        if (gold["purchasable"] and gold["total"] >= 2000
                and (maps.get("11") or maps.get("12"))):
            out.add(iid)
    return out


class CatalogAgreementTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.items = _catalog()

    def test_grievous_set_is_every_item_that_applies_wounds(self) -> None:
        wounds = {iid for iid, item in self.items.items()
                  if re.search(r"\bWounds\b", _text(item))}
        self.assertIn("3165", wounds)  # anchor: the scan is not empty
        self.assertEqual(set(ht._GRIEVOUS_ITEM_IDS), wounds)

    def test_heal_set_is_printed_sustain_plus_effect_healers(self) -> None:
        printed = _printed_sustain_ids(self.items)
        self.assertIn("3072", printed)  # anchor: the scan is not empty
        self.assertEqual(set(ht._HEAL_ITEM_IDS), printed | _EFFECT_HEALERS)

    def test_effect_healers_still_heal(self) -> None:
        wording = re.compile(r"restores?\s+Health|Omnivamp|Heals and Shields")
        for iid in sorted(_EFFECT_HEALERS):
            with self.subTest(iid=iid):
                text = " ".join(_text(self.items[iid]).split())
                self.assertRegex(text, wording)


class CalloutTests(unittest.TestCase):
    def test_second_sr_thornmail_id_suppresses_the_nudge(self) -> None:
        self.assertIsNone(
            ht.heal_threat_callout(["Soraka"], [], ["323075"], "sr"))
        self.assertTrue(ht.ally_has_antiheal([323075]))

    def test_arena_grievous_ids_count_as_antiheal(self) -> None:
        for iid in ("223011", "223033", "223075", "223165", "226609"):
            with self.subTest(iid=iid):
                self.assertTrue(ht.ally_has_antiheal([iid]))

    def test_items_that_do_not_heal_do_not_fire(self) -> None:
        # Immortal Shieldbow grants a shield, Overlord's Bloodmail grants AD.
        self.assertIsNone(
            ht.heal_threat_callout(["Jinx"], ["6673", "2501"], [], "sr"))
        self.assertEqual(
            ht.count_heal_sources([], ["6673", "2501", "447111"]), 0)

    def test_lifesteal_items_fire(self) -> None:
        for pair in (["3153", "3072"], ["3146", "2517"], ["3139", "3074"]):
            with self.subTest(pair=pair):
                out = ht.heal_threat_callout(["Jinx"], pair, [], "sr")
                self.assertIsNotNone(out)
                self.assertIn("2 heal items", out["line"])


if __name__ == "__main__":
    unittest.main()
