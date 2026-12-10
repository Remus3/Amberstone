"""s186: Daemon Slayer patch 16.23.1 -> 16.24.1, landed WITH the DDragon refresh.

The DDragon mirror pull to 16.24.1 sat uncommitted in the main checkout and
broke the live-rows guard (test_enemy_runes_live_text_s144d402: current.txt
must equal the newest vendored DDragon dir) with 172 setup errors, the same
shape as s170. This batch lands the mirror and the DS bump together.

Ground truth (measured s186, DDragon 16.24.1 + CDragon 16.24.8451217 +
lolmath.net chunks, diffed with tools/ds_patch_diff.py and direct JSON diffs
against the 16.23.1 snapshot):

* Champions (DDragon): Ekko hpregen 9 -> 8, mpperlevel 70 -> 60; Leona armor
  43 -> 38; Nocturne armorperlevel 4.2 -> 4.6, spellblockperlevel 1.55 ->
  2.05; Ziggs mp 480 -> 420, mpperlevel 23.5 -> 40.
* Items: 699 -> 699, no ``stats`` dict change; Iceborn Gauntlet 6662 and its
  Arena mirror 226662 ability haste 15 -> 20 in the description ``<stats>``
  block (the hand-pinned _item_ability_haste registry follows).
* lolmath: MonkeyKing R cooldown 130/110/90 -> 130/120/110; scenarios
  content-identical; the damage and skill-order chunks were renamed and
  re-discovered by content.
* CDragon 16.24 ratios moved for 10 champions (e.g. Vayne Q total AD
  75..125 -> 85..135 percent); spell stats: Milio Q gained the immobilizing
  CC tag.
* Mayhem (CDragon 16.24 kiwi.bin): 243 -> 244 rows (+2134 SurgeField).

Data reads are pinned to the 16.24.1 snapshot directory, so these stay true
after the next bump; the pointer test only asserts the live patch is at or
past 16.24.1, plus the pairing invariant that broke s170 and s185.
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from agents.daemon_slayer import ENGINE_VERSION
from agents.daemon_slayer._item_ability_haste import _ITEM_ABILITY_HASTE

_REPO_ROOT = Path(__file__).resolve().parents[3]
_DS_DATA = _REPO_ROOT / "data" / "daemon_slayer"
_DDRAGON = _REPO_ROOT / "data" / "meta_build" / "ddragon"
_PATCH = "16.24.1"


def _patch_key(patch: str) -> tuple[int, ...]:
    return tuple(int(x) for x in patch.split("."))


def _current_patch() -> str:
    return (_DS_DATA / "current.txt").read_text(encoding="utf-8").strip()


def _load_json(name: str) -> dict:
    return json.loads((_DS_DATA / _PATCH / name).read_text(encoding="utf-8"))


class PatchPointer(unittest.TestCase):
    def test_current_patch_at_or_past(self) -> None:
        self.assertGreaterEqual(_patch_key(_current_patch()), _patch_key(_PATCH))

    def test_current_patch_is_the_newest_vendored_ddragon(self) -> None:
        vendored = [p.name for p in _DDRAGON.iterdir()
                    if p.is_dir() and p.name[:1].isdigit()]
        self.assertIn(_PATCH, vendored)
        self.assertEqual(_current_patch(), max(vendored, key=_patch_key))

    def test_engine_version(self) -> None:
        self.assertEqual(ENGINE_VERSION, "1.293.0")

    def test_feed_watch_high_water_acked(self) -> None:
        doc = json.loads((_DS_DATA / "ds_feed_watch.json").read_text(encoding="utf-8"))
        self.assertGreaterEqual(doc["changelog_high_water"], "2026-12-09")


class SnapshotDeltas(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.champs = _load_json("champions.json")["data"]

    def _stats(self, champ: str) -> dict:
        return self.champs[champ]["stats"]

    def test_ekko(self) -> None:
        s = self._stats("Ekko")
        self.assertEqual((s["hpregen"], s["mpperlevel"]), (8, 60))

    def test_leona_armor(self) -> None:
        self.assertEqual(self._stats("Leona")["armor"], 38)

    def test_nocturne_resist_growth(self) -> None:
        s = self._stats("Nocturne")
        self.assertEqual((s["armorperlevel"], s["spellblockperlevel"]), (4.6, 2.05))

    def test_ziggs_mana(self) -> None:
        s = self._stats("Ziggs")
        self.assertEqual((s["mp"], s["mpperlevel"]), (420, 40))

    def test_monkeyking_r_cooldown(self) -> None:
        cd = self.champs["MonkeyKing"]["lolmath"]["cooldowns"]["R"]
        self.assertEqual(cd[:3], [130, 120, 110])

    def test_item_roster_unchanged(self) -> None:
        items = _load_json("items.json")
        self.assertEqual(len(items.get("data", items)), 699)

    def test_iceborn_ability_haste_20(self) -> None:
        items = _load_json("items.json")
        data = items.get("data", items)
        for item_id in ("6662", "226662"):
            stats_block = data[item_id]["description"].split("</stats>")[0]
            self.assertIn("<attention>20</attention> Ability Haste", stats_block)
            self.assertEqual(_ITEM_ABILITY_HASTE[item_id], 20.0)


class LolmathScenarios(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.doc = _load_json("scenarios.json")

    def test_full_roster(self) -> None:
        self.assertEqual(len(self.doc["byDDragonId"]), 173)
        self.assertEqual(len(self.doc["byLolmathKey"]), 173)

    def test_manifest_counts(self) -> None:
        manifest = _load_json("manifest.json")
        counts = manifest["lolmath_counts"]
        for block in ("cooldowns", "roles", "ratings", "scenarios",
                      "aram_modifiers", "damage_distribution", "skill_orders"):
            self.assertEqual(counts[block], 173, block)
        self.assertEqual(counts["lane_positions"], 5)
        self.assertEqual(manifest["meraki_items"]["content_patch"], "25.15")


class CDragonSidecars(unittest.TestCase):
    def test_ratio_header(self) -> None:
        doc = _load_json("cdragon_ability_ratios.json")
        self.assertEqual(doc["patch_segment"], "16.24")
        self.assertEqual(doc["_errors"], [])
        self.assertGreater(doc["_n_mechanical_blocks"], 0)

    def test_vayne_q_total_ad(self) -> None:
        q = _load_json("cdragon_ability_ratios.json")["champions"]["Vayne"]["Q"][0]
        self.assertEqual(q["total_ad_pct"][0], 85.0)

    def test_milio_q_cc_tag(self) -> None:
        q = _load_json("cdragon_spell_stats.json")["champions"]["Milio"]["spells"]["Q"]
        self.assertIn("Trait_ImmobilizingCCSpell", q["cc_tags"])


class MayhemAugments(unittest.TestCase):
    def test_header(self) -> None:
        doc = _load_json("mayhem_augments.json")
        self.assertEqual(doc["rc_patch"], _PATCH)
        self.assertEqual(doc["cdragon_patch"], "16.24")
        self.assertEqual(doc["count"], 244)
        self.assertEqual(doc["augments"]["2134"]["name_id"], "SurgeField")


if __name__ == "__main__":
    unittest.main()
