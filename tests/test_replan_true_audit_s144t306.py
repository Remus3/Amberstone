"""s144 true-audit (cycle 306): core/build_planner/replan.py hardening.

Each class pins one finding, RED against the pre-audit module:

  * S144-T-802 - ItemOverrideStore.from_snapshot promised "a bad field is
    skipped, not raised", but a non-finite shift (JSON 1e999 parses to inf)
    or owned_count raised OverflowError, and the live route then dropped the
    WHOLE store (every valid shift / keep / silence lost). A JSON boolean
    shift was read as +-1 (the RM-1372 rule: a boolean is not a number), and
    a negative owned_count seeded a negative defer baseline, so a deferred
    item re-entered before any item was bought.
  * S144-T-803 - a huge integer shift (valid JSON, e.g. 10 ** 400) was stored
    as is, and apply_ordering raised OverflowError adding the float nudge, so
    ReplanLoop.tick - and the whole /api/build-plan reply - failed. The shift
    is now clamped to +-MAX_SHIFT.
  * S144-T-804 - purchase detection compared DISTINCT-id set sizes, so
    completing an item from its components (the inventory shrinks), buying a
    second copy of an owned item, or a sell-and-buy between ticks never
    armed the just-bought lock; a sell was suggested seconds after a buy.
    A purchase is now any non-trinket id whose count grew; a trinket swap is
    still not a purchase.
  * S144-T-805 - the recipe catalog loader dropped the WHOLE graph on one
    malformed entry, and a string ``from`` / ``tags`` was split per
    character.
  * S144-T-806 - component_ids_of("3036") iterated the characters of a bare
    id string.

ASCII only - use " - " for a clause break (repo hard rule).
"""
from __future__ import annotations

import json
import unittest

import core.build_planner.replan as replan
from core.build_planner.replan import (
    ItemOverrideStore,
    ReplanLoop,
    component_ids_of,
    is_boots,
)
from core.failed_load_gate import FailedLoadGate

_CHAMP = "Miss Fortune"


def _seed_fn(catalog):
    """Deterministic {ok, ranked[], order[]} seed (the planner's envelope)."""

    def seed_fn(champion, owned_ids=None, **kw):
        owned = {str(i) for i in (owned_ids or ())}
        ranked = [
            {"item_id": iid, "item_name": name, "delta_dps": float(delta),
             "gold": int(gold), "unique_passive_key": ""}
            for iid, (name, delta, gold) in catalog.items() if iid not in owned
        ]
        ranked.sort(key=lambda r: r["delta_dps"], reverse=True)
        return {"ok": True, "ranked": ranked, "order": []}

    return seed_fn


_SEED = _seed_fn({
    "6672": ("Kraken Slayer", 85.0, 3000),
    "3031": ("Infinity Edge", 95.0, 3450),
    "3036": ("Lord Dominik's Regards", 70.0, 3000),
})


# --------------------------------------------------------------------------- #
# S144-T-802: from_snapshot never raises on a bad field and skips it
# --------------------------------------------------------------------------- #
class SnapshotBadFieldSkippedTests(unittest.TestCase):
    def test_infinite_shift_is_skipped_and_other_fields_kept(self):
        snap = {"A": {"shift": float("inf"), "keep": True},
                "B": {"shift": -1}}
        store = ItemOverrideStore.from_snapshot(snap, owned_count=0)
        self.assertEqual(store.shift_of("A"), 0)
        self.assertTrue(store.is_kept("A"))
        self.assertEqual(store.shift_of("B"), -1)

    def test_negative_infinite_shift_is_skipped(self):
        store = ItemOverrideStore.from_snapshot(
            {"A": {"shift": float("-inf")}}, owned_count=0)
        self.assertEqual(store.shift_of("A"), 0)

    def test_nan_shift_is_skipped(self):
        store = ItemOverrideStore.from_snapshot(
            {"A": {"shift": float("nan"), "silenced": True}}, owned_count=0)
        self.assertEqual(store.shift_of("A"), 0)
        self.assertTrue(store.is_silenced("A"))

    def test_json_parsed_1e999_shift_does_not_raise(self):
        snap = json.loads('{"A": {"shift": 1e999, "keep": true}}')
        store = ItemOverrideStore.from_snapshot(snap, owned_count=2)
        self.assertEqual(store.kept_ids(), ["A"])

    def test_boolean_shift_is_not_a_number(self):
        store = ItemOverrideStore.from_snapshot(
            {"A": {"shift": True}, "B": {"shift": False}}, owned_count=0)
        self.assertEqual(store.shift_of("A"), 0)
        self.assertEqual(store.shift_of("B"), 0)
        self.assertEqual(store.apply_ordering(["A", "B", "C"]),
                         ["A", "B", "C"])

    def test_integer_and_numeric_string_shift_still_honoured(self):
        store = ItemOverrideStore.from_snapshot(
            {"A": {"shift": 2}, "B": {"shift": "-3"}, "C": {"shift": 1.0}},
            owned_count=0)
        self.assertEqual(store.shift_of("A"), 2)
        self.assertEqual(store.shift_of("B"), -3)
        self.assertEqual(store.shift_of("C"), 1)

    def test_infinite_owned_count_does_not_raise(self):
        store = ItemOverrideStore.from_snapshot(
            {"A": {"deferred": True}}, owned_count=float("inf"))
        self.assertTrue(store.is_deferred("A"))
        # The bad count read as 0: one bought item re-enters A.
        store.reconcile(1)
        self.assertFalse(store.is_deferred("A"))

    def test_negative_owned_count_reads_as_zero(self):
        store = ItemOverrideStore.from_snapshot(
            {"A": {"deferred": True}}, owned_count=-5)
        # No item bought since the snapshot: A stays deferred.
        store.reconcile(0)
        self.assertTrue(store.is_deferred("A"))
        store.reconcile(1)
        self.assertFalse(store.is_deferred("A"))

    def test_boolean_owned_count_reads_as_zero(self):
        store = ItemOverrideStore.from_snapshot(
            {"A": {"deferred": True}}, owned_count=True)
        # True is not a count of 1: the baseline is 0, so one bought item
        # re-enters A (a baseline of 1 would need two).
        store.reconcile(0)
        self.assertTrue(store.is_deferred("A"))
        store.reconcile(1)
        self.assertFalse(store.is_deferred("A"))


# --------------------------------------------------------------------------- #
# S144-T-803: a huge integer shift is clamped, ordering and tick never raise
# --------------------------------------------------------------------------- #
class HugeShiftClampedTests(unittest.TestCase):
    def test_huge_positive_shift_clamped_and_sorts_last(self):
        store = ItemOverrideStore.from_snapshot(
            {"A": {"shift": 10 ** 400}}, owned_count=0)
        self.assertEqual(store.shift_of("A"), replan.MAX_SHIFT)
        self.assertEqual(store.apply_ordering(["A", "B", "C"]),
                         ["B", "C", "A"])

    def test_huge_negative_shift_clamped_and_sorts_first(self):
        store = ItemOverrideStore.from_snapshot(
            {"C": {"shift": -(10 ** 400)}}, owned_count=0)
        self.assertEqual(store.shift_of("C"), -replan.MAX_SHIFT)
        self.assertEqual(store.apply_ordering(["A", "B", "C"]),
                         ["C", "A", "B"])

    def test_json_parsed_huge_int_shift_does_not_break_the_tick(self):
        snap = json.loads('{"6672": {"shift": 1' + "0" * 400 + '}}')
        store = ItemOverrideStore.from_snapshot(snap, owned_count=0)
        result = ReplanLoop().tick(
            champion=_CHAMP, owned_item_ids=[], seed_fn=_SEED,
            clock_s=1400, stage="late", overrides=store)
        self.assertIn("6672", result.plan_tail)
        self.assertEqual(result.plan_tail[-1], "6672")

    def test_shift_inside_the_bound_is_not_clamped(self):
        store = ItemOverrideStore.from_snapshot(
            {"A": {"shift": replan.MAX_SHIFT}, "B": {"shift": -7}},
            owned_count=0)
        self.assertEqual(store.shift_of("A"), replan.MAX_SHIFT)
        self.assertEqual(store.shift_of("B"), -7)

    def test_bound_keeps_the_ordering_sum_exact(self):
        # eff = i + shift + nudge + defer_bias is a float: the bound keeps it
        # far inside the 2 ** 52 exact-integer range, so a clamped shift still
        # orders by index and half-step nudge without rounding ties.
        self.assertGreater(replan.MAX_SHIFT, 1000)
        self.assertLess(replan.MAX_SHIFT, 2 ** 40)


# --------------------------------------------------------------------------- #
# S144-T-804: purchase detection arms the just-bought lock on every buy
# --------------------------------------------------------------------------- #
_BASE6 = ["1001", "3031", "6672", "3072", "3046"]


def _boots_sell_after(owned_before, owned_after):
    """Tick1 (no surplus, so no sell can consume the stage quota), tick2 at
    T=1000 with the new inventory, tick3 at T+10 with surplus. Return whether
    tick3 suggests a boots sell (False == the just-bought lock held)."""
    loop = ReplanLoop()
    loop.tick(champion=_CHAMP, owned_item_ids=owned_before, seed_fn=_SEED,
              clock_s=990, stage="late", surplus_gold=0)
    loop.tick(champion=_CHAMP, owned_item_ids=owned_after, seed_fn=_SEED,
              clock_s=1000, stage="late", surplus_gold=0)
    r3 = loop.tick(champion=_CHAMP, owned_item_ids=owned_after, seed_fn=_SEED,
                   clock_s=1010, stage="late", surplus_gold=1500)
    return any(a.kind == "sell_boots" for a in r3.actions)


class PurchaseDetectionTests(unittest.TestCase):
    def test_control_unchanged_inventory_allows_the_sell(self):
        owned = _BASE6 + ["3035"]
        self.assertTrue(_boots_sell_after(owned, owned))

    def test_completing_an_item_from_components_is_a_purchase(self):
        # 2x Long Sword (1036) -> Last Whisper (3035): the list SHRINKS 7 -> 6
        # and the distinct-id count is unchanged, but it is a buy.
        before = _BASE6 + ["1036", "1036"]
        after = _BASE6 + ["3035"]
        self.assertFalse(_boots_sell_after(before, after))

    def test_second_copy_of_an_owned_item_is_a_purchase(self):
        before = _BASE6 + ["1036"]
        after = _BASE6 + ["1036", "1036"]
        self.assertFalse(_boots_sell_after(before, after))

    def test_sell_and_buy_between_ticks_is_a_purchase(self):
        before = _BASE6 + ["3036"]
        after = _BASE6 + ["3035"]
        self.assertFalse(_boots_sell_after(before, after))

    def test_new_distinct_item_is_a_purchase(self):
        before = ["3031", "6672", "3072", "3046", "3035"]
        after = _BASE6 + ["3035"]
        self.assertFalse(_boots_sell_after(before, after))

    def test_trinket_swap_is_not_a_purchase(self):
        before = _BASE6 + ["3035", "3340"]
        after = _BASE6 + ["3035", "3363"]
        self.assertTrue(_boots_sell_after(before, after))

    def test_oracle_lens_swap_is_not_a_purchase(self):
        before = _BASE6 + ["3035", "3340"]
        after = _BASE6 + ["3035", "3364"]
        self.assertTrue(_boots_sell_after(before, after))

    def test_selling_an_item_is_not_a_purchase(self):
        before = _BASE6 + ["3035", "3036"]
        after = _BASE6 + ["3035"]
        self.assertTrue(_boots_sell_after(before, after))

    def test_purchase_note_on_component_completion(self):
        loop = ReplanLoop()
        loop.tick(champion=_CHAMP, owned_item_ids=["1036", "1036"],
                  seed_fn=_SEED, clock_s=300)
        r2 = loop.tick(champion=_CHAMP, owned_item_ids=["3035"],
                       seed_fn=_SEED, clock_s=310)
        self.assertIn("purchase detected", r2.notes)

    def test_first_tick_is_never_a_purchase(self):
        r1 = ReplanLoop().tick(champion=_CHAMP, owned_item_ids=["3035"],
                               seed_fn=_SEED, clock_s=310)
        self.assertNotIn("purchase detected", r1.notes)


# --------------------------------------------------------------------------- #
# S144-T-805: one malformed catalog entry never empties the recipe graph
# --------------------------------------------------------------------------- #
class RecipeLoaderTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path
        self._saved = (replan._ITEMS_PATH, replan._RECIPE, replan._RECIPE_GATE)
        self._tmp = tempfile.TemporaryDirectory()
        self._path = Path(self._tmp.name) / "ddragon_items.json"

    def tearDown(self):
        replan._ITEMS_PATH, replan._RECIPE, replan._RECIPE_GATE = self._saved
        self._tmp.cleanup()

    def _load(self, data):
        self._path.write_bytes(json.dumps({"data": data}).encode("ascii"))
        replan._ITEMS_PATH = self._path
        replan._RECIPE = None
        replan._RECIPE_GATE = FailedLoadGate()

    def test_one_non_dict_entry_keeps_the_rest_of_the_graph(self):
        self._load({
            "1001": {"tags": ["Boots"]},
            "9999": "junk",
            "8888": None,
            "3047": {"from": ["1001", "1029"], "tags": ["Boots"]},
            "3035": {"from": ["1036", "1036"], "tags": ["Damage"]},
        })
        self.assertTrue(is_boots("3047"))
        self.assertEqual(component_ids_of(["3035"]), frozenset({"1036"}))

    def test_string_from_is_not_split_per_character(self):
        self._load({"3006": {"from": "1001", "tags": ["Damage"]}})
        self.assertNotIn("1", component_ids_of(["3006"]))
        self.assertNotIn("0", component_ids_of(["3006"]))

    def test_string_tags_are_not_split_per_character(self):
        self._load({"7777": {"tags": "Boots"},
                    "6666": {"tags": "AB"}})
        # A string is not a tag list, so no per-letter tag "B" etc. leaks in;
        # 7777 is not boots by tag (and has no from-closure to 1001).
        self.assertFalse(is_boots("7777"))
        self.assertEqual(replan._load_recipe()["6666"]["tags"], frozenset())

    def test_non_scalar_component_ids_are_skipped(self):
        self._load({"4000": {"from": ["1036", None, ["x"], {"a": 1}, True]}})
        self.assertEqual(component_ids_of(["4000"]), frozenset({"1036"}))

    def test_non_dict_data_degrades_to_empty(self):
        self._path.write_bytes(b'{"data": ["a", "b"]}')
        replan._ITEMS_PATH = self._path
        replan._RECIPE = None
        replan._RECIPE_GATE = FailedLoadGate()
        self.assertEqual(component_ids_of(["3035"]), frozenset())


# --------------------------------------------------------------------------- #
# S144-T-806: a bare id string is one id, not its characters
# --------------------------------------------------------------------------- #
class ComponentIdsBareStringTests(unittest.TestCase):
    def test_bare_string_equals_one_element_list(self):
        self.assertEqual(component_ids_of("3036"), component_ids_of(["3036"]))
        self.assertIn("1036", component_ids_of("3036"))

    def test_int_id_is_one_id(self):
        self.assertEqual(component_ids_of(3036), component_ids_of(["3036"]))

    def test_none_and_empty_are_empty(self):
        self.assertEqual(component_ids_of(None), frozenset())
        self.assertEqual(component_ids_of(""), frozenset())
        self.assertEqual(component_ids_of([]), frozenset())


if __name__ == "__main__":
    unittest.main()
