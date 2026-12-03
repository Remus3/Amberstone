"""True-audit (s144 lane 8, cycle 420) of core/build_planner_legality.py.

The module docstring promises a candidate contract: a single item
``{"item_id": "3031"}`` or a combination ``{"item_ids": [...]}``, and
"Anything else is illegal." Measured on HEAD before this cycle:

* S144-T-1456 - a candidate that is not a Mapping (None, a str, a list, a
  tuple, an int, bytes) RAISED (TypeError / AttributeError) out of the
  predicate instead of reading illegal; relax.recommend calls the predicate
  bare, so one bad candidate aborted the whole recommendation.
* S144-T-1457 - ``item_ids`` that is not a list / tuple / set / frozenset was
  iterated as-is: a str split per CHARACTER, so ``{"item_ids": "13"}`` read
  LEGAL whenever ids "1" and "3" were legal (a false legal), a dict was read
  through its keys, and a truthy non-iterable (an int, True) raised.
* S144-T-1458 - every member went through ``str(x)``, so a member with a
  raising ``__str__`` propagated out of the predicate.
* S144-T-1459 - a non-str ``mode`` raised AttributeError deep inside the DS
  pool filter (``mode.upper()``) instead of a TypeError at the boundary.

The characterization half pins the behaviour that must NOT change.
"""
from __future__ import annotations

import unittest
from collections import OrderedDict
from types import MappingProxyType, SimpleNamespace
from unittest import mock

from core.build_planner_legality import item_legality, legal_item_ids


def _item(gold, *, name, purchasable=True, maps=None, desc=""):
    return {
        "name": name,
        "gold": {"total": gold, "purchasable": purchasable},
        "maps": maps if maps is not None else {"11": True, "12": True},
        "description": desc,
        "into": [],
    }


def _snap():
    # "1" and "3" are legal single-character ids on purpose: they are what
    # made the per-character split of a str ``item_ids`` read LEGAL.
    return SimpleNamespace(items={
        "1001": _item(1001, name="sr_aram"),
        "1002": _item(1002, name="sr_only", maps={"11": True, "12": False}),
        "1003": _item(1003, name="unbuyable", purchasable=False),
        "1": _item(1, name="one"),
        "3": _item(3, name="three"),
    })


class _RaisingStr:
    def __str__(self):
        raise RuntimeError("member __str__ must never be called")

    __repr__ = __str__


class _HostileStr(str):
    __slots__ = ()

    def __str__(self):
        raise RuntimeError("hostile str subclass __str__")

    def __hash__(self):
        raise RuntimeError("hostile str subclass __hash__")

    def __eq__(self, other):
        raise RuntimeError("hostile str subclass __eq__")


class _HostileInt(int):
    def __str__(self):
        raise RuntimeError("hostile int subclass __str__")

    def __repr__(self):
        raise RuntimeError("hostile int subclass __repr__")

    def __hash__(self):
        raise RuntimeError("hostile int subclass __hash__")


class _HostileModeStr(str):
    __slots__ = ()

    def upper(self):
        raise RuntimeError("hostile mode upper")

    def __str__(self):
        raise RuntimeError("hostile mode __str__")


class _SpoofsInt:
    """isinstance(x, int) is True through a spoofed __class__."""

    @property
    def __class__(self):
        return int

    def __str__(self):
        return "1001"


class NonMappingCandidateTests(unittest.TestCase):
    """S144-T-1456: a non-Mapping candidate is illegal, never a raise."""

    def setUp(self):
        self.legal = item_legality(_snap(), "ARAM")

    def test_non_mapping_candidates_read_illegal(self):
        for cand in (None, "item_id", "item_ids", ["item_id"],
                     ("item_ids",), 5, 0, 1.5, b"item_id",
                     bytearray(b"item_ids"), {"item_id"}, object(),
                     [("item_id", "1001")]):
            with self.subTest(cand=repr(cand)):
                self.assertIs(self.legal(cand), False)

    def test_spoofed_mapping_class_is_not_a_mapping(self):
        cand = mock.Mock(spec=dict)
        self.assertIs(self.legal(cand), False)

    def test_mapping_types_other_than_dict_still_work(self):
        self.assertIs(self.legal(MappingProxyType({"item_id": "1001"})), True)
        self.assertIs(self.legal(OrderedDict(item_ids=["1001"])), True)

    def test_recommend_survives_a_bad_candidate(self):
        from core.build_planner.relax import Constraint, recommend
        cands = [None, "item_id", {"id": "1001", "item_id": "1001", "g": 1}]
        res = recommend(cands, [Constraint("cheap", "g", "le", 5)],
                        ["cheap"], terms={"g": lambda c: c["g"]},
                        legal=self.legal, top_n=5)
        self.assertEqual([s.key for s in res.results], ["1001"])


class ItemIdsShapeTests(unittest.TestCase):
    """S144-T-1457: item_ids must be a list / tuple / set / frozenset."""

    def setUp(self):
        self.legal = item_legality(_snap(), "ARAM")

    def test_str_item_ids_is_not_split_per_character(self):
        # "13" is not a legal id; "1" and "3" are.
        self.assertIs(self.legal({"item_ids": "13"}), False)
        self.assertIs(self.legal({"item_ids": "1001"}), False)
        self.assertIs(self.legal({"item_ids": "1"}), False)

    def test_bytes_and_mapping_item_ids_are_illegal(self):
        for raw in (b"13", bytearray(b"1"), memoryview(b"1"),
                    {"1001": True}, MappingProxyType({"1001": 1})):
            with self.subTest(raw=repr(raw)):
                self.assertIs(self.legal({"item_ids": raw}), False)

    def test_non_iterable_item_ids_are_illegal_not_raised(self):
        for raw in (5, 1001, True, 1.5, object(), _RaisingStr()):
            with self.subTest(raw=repr(type(raw))):
                self.assertIs(self.legal({"item_ids": raw}), False)

    def test_generator_item_ids_are_illegal(self):
        def gen():
            yield "1001"
            raise RuntimeError("a generator must never be iterated")
        self.assertIs(self.legal({"item_ids": gen()}), False)
        self.assertIs(self.legal({"item_ids": iter(["1001"])}), False)

    def test_spoofed_container_class_is_illegal(self):
        for raw in (mock.Mock(spec=list), mock.MagicMock(spec=tuple),
                    mock.NonCallableMagicMock(spec_set=frozenset)):
            with self.subTest(raw=repr(type(raw))):
                self.assertIs(self.legal({"item_ids": raw}), False)

    def test_accepted_container_types(self):
        for raw in (["1001"], ("1001",), {"1001"}, frozenset({"1001"}),
                    ["1001", "1", "3"]):
            with self.subTest(raw=repr(raw)):
                self.assertIs(self.legal({"item_ids": raw}), True)

    def test_container_subclasses_are_accepted(self):
        class L(list):
            pass
        self.assertIs(self.legal({"item_ids": L(["1001"])}), True)

    def test_container_subclass_iter_is_never_called(self):
        class HostileList(list):
            def __iter__(self):
                raise RuntimeError("hostile list __iter__")

            def __len__(self):
                raise RuntimeError("hostile list __len__")

            def __bool__(self):
                raise RuntimeError("hostile list __bool__")

        class HostileTuple(tuple):
            __slots__ = ()

            def __iter__(self):
                raise RuntimeError("hostile tuple __iter__")

        class HostileSet(frozenset):
            def __iter__(self):
                raise RuntimeError("hostile frozenset __iter__")

        self.assertIs(self.legal({"item_ids": HostileList(["1001"])}), True)
        self.assertIs(self.legal({"item_ids": HostileList(["1002"])}),
                      False)
        self.assertIs(self.legal({"item_ids": HostileList()}), False)
        self.assertIs(self.legal({"item_ids": HostileTuple(("1001",))}),
                      True)
        self.assertIs(self.legal({"item_ids": HostileSet({"1001"})}), True)


class MemberNormalisationTests(unittest.TestCase):
    """S144-T-1458: members are read by value, never through __str__."""

    def setUp(self):
        self.legal = item_legality(_snap(), "ARAM")

    def test_raising_str_member_is_illegal(self):
        self.assertIs(self.legal({"item_id": _RaisingStr()}), False)
        self.assertIs(self.legal({"item_ids": [_RaisingStr()]}), False)
        self.assertIs(self.legal({"item_ids": ["1001", _RaisingStr()]}),
                      False)

    def test_hostile_str_subclass_read_by_value(self):
        self.assertIs(self.legal({"item_id": _HostileStr("1001")}), True)
        self.assertIs(self.legal({"item_id": _HostileStr("1002")}), False)
        self.assertIs(self.legal({"item_ids": [_HostileStr("1001")]}), True)

    def test_hostile_int_subclass_read_by_value(self):
        self.assertIs(self.legal({"item_id": _HostileInt(1001)}), True)
        self.assertIs(self.legal({"item_id": _HostileInt(1002)}), False)

    def test_spoofed_class_member_is_illegal(self):
        self.assertIs(self.legal({"item_id": _SpoofsInt()}), False)
        self.assertIs(self.legal({"item_id": mock.Mock(spec=str)}), False)
        self.assertIs(self.legal({"item_id": mock.MagicMock(spec=int)}),
                      False)

    def test_non_str_non_int_members_are_illegal(self):
        for member in (None, True, False, 1001.0, b"1001", ["1001"],
                       ("1001",), {"1001": 1}, object()):
            with self.subTest(member=repr(member)):
                self.assertIs(self.legal({"item_id": member}), False)
                self.assertIs(self.legal({"item_ids": [member]}), False)

    def test_huge_int_member_is_illegal_not_raised(self):
        # int -> str conversion past sys.get_int_max_str_digits raises
        # ValueError; such an id cannot be a legal one.
        big = 10 ** 5000
        self.assertIs(self.legal({"item_id": big}), False)
        self.assertIs(self.legal({"item_ids": ["1001", big]}), False)


class ModeValidationTests(unittest.TestCase):
    """S144-T-1459: a non-str mode is a TypeError at the boundary."""

    def test_non_str_mode_raises_type_error(self):
        for mode in (None, 5, b"ARAM", ["ARAM"], mock.Mock(spec=str)):
            with self.subTest(mode=repr(mode)):
                with self.assertRaisesRegex(TypeError, "mode must be a str"):
                    legal_item_ids(_snap(), mode)
                with self.assertRaisesRegex(TypeError, "mode must be a str"):
                    item_legality(_snap(), mode)

    def test_str_subclass_mode_read_by_value(self):
        ids = legal_item_ids(_snap(), _HostileModeStr("aram"))
        self.assertEqual(ids, legal_item_ids(_snap(), "ARAM"))
        self.assertNotIn("1002", ids)


class CharacterizationTests(unittest.TestCase):
    """Behaviour that must NOT change."""

    def setUp(self):
        self.snap = _snap()
        self.legal = item_legality(self.snap, "ARAM")

    def test_legal_item_ids_shape(self):
        ids = legal_item_ids(self.snap, "aram")
        self.assertIsInstance(ids, frozenset)
        self.assertEqual(ids, frozenset({"1001", "1", "3"}))
        self.assertEqual(legal_item_ids(self.snap, "SR"),
                         frozenset({"1001", "1002", "1", "3"}))

    def test_single_item_forms(self):
        self.assertIs(self.legal({"item_id": "1001"}), True)
        self.assertIs(self.legal({"item_id": 1001}), True)
        self.assertIs(self.legal({"item_id": "1002"}), False)
        self.assertIs(self.legal({"item_id": "1003"}), False)
        self.assertIs(self.legal({"item_id": " 1001"}), False)
        self.assertIs(self.legal({"item_id": "9999"}), False)

    def test_combination_forms(self):
        self.assertIs(self.legal({"item_ids": ["1001", 1]}), True)
        self.assertIs(self.legal({"item_ids": ["1001", "1001"]}), True)
        self.assertIs(self.legal({"item_ids": ["1001", "1002"]}), False)
        self.assertIs(self.legal({"item_ids": []}), False)
        self.assertIs(self.legal({"item_ids": ()}), False)

    def test_item_ids_key_takes_precedence(self):
        # A present-but-empty / None combination is illegal even when a
        # legal single item_id rides along (unchanged HEAD behaviour).
        self.assertIs(self.legal({"item_ids": None, "item_id": "1001"}),
                      False)
        self.assertIs(self.legal({"item_ids": [], "item_id": "1001"}), False)
        self.assertIs(self.legal({"item_ids": ["1002"], "item_id": "1001"}),
                      False)

    def test_none_or_falsy_item_ids_is_illegal(self):
        for raw in (None, 0, "", b""):
            with self.subTest(raw=repr(raw)):
                self.assertIs(self.legal({"item_ids": raw}), False)

    def test_no_key_is_illegal(self):
        self.assertIs(self.legal({}), False)
        self.assertIs(self.legal({"id": "1001"}), False)

    def test_returns_a_real_bool(self):
        for cand in ({"item_id": "1001"}, {"item_id": "9"}, {}, None):
            with self.subTest(cand=repr(cand)):
                self.assertIs(type(self.legal(cand)), bool)

    def test_unknown_mode_keeps_the_ds_allow_all_rule(self):
        # DS _is_legal_in_mode allows every item for an unrecognised mode;
        # the adapter must not re-implement legality (filed S144-T-1460).
        self.assertEqual(legal_item_ids(self.snap, "garbage"),
                         frozenset({"1001", "1002", "1", "3"}))


if __name__ == "__main__":
    unittest.main()
