"""Lane 8 true-audit of core/build_planner/relax.py (s144 cycle 478).

Each class pins one finding, red before the fix:

  * S144-T-1780 (closes S144-T-1461): ``Constraint.holds`` and ``recommend``
    raised TypeError on a candidate that is not a Mapping (None, an int), a
    str candidate ran a substring test, and a comparison raising ValueError
    escaped ``holds`` despite "never raises".
  * S144-T-1781: ``decode_state`` let RecursionError (deep nesting) and
    TypeError (an unhashable ladder rung) escape instead of ValueError, and
    read an unbounded string.
  * S144-T-1782: ``decode_state`` accepted non-canonical strings (a bool
    version, a str ladder split into characters, a dict ladder read as its
    keys, whitespace, junk characters the base64 decoder drops), so the
    documented identity ``encode_state(*decode_state(s)) == s`` was false and
    two different strings named one state.
  * S144-T-1783: a non-finite term or weight made the ranking depend on input
    order (NaN) or raised a cryptic fsum error (inf + -inf, overflow).
  * S144-T-1784: the key tie-break was not total - two candidates sharing a
    key ranked in input order, and a keyless candidate holding NaN or mixed
    key types raised.
  * S144-T-1785: ``top_n`` as a float raised TypeError from a slice and a bool
    counted as 1; a str ladder was split into characters; a non-str rung, a
    non-str op and a non-str key_field raised TypeError, not ValueError.

ASCII only - use " - " for a clause break (repo hard rule).
"""
from __future__ import annotations

import base64
import json
import unittest
from unittest import mock

import core.build_planner.relax as relax_mod
from core.build_planner.relax import (
    MAX_STATE_CHARS,
    Constraint,
    decode_state,
    encode_state,
    recommend,
)

_T = {"g": lambda c: c["g"]}
_CHEAP = Constraint("cheap", "g", "le", 1)


def _enc_raw(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _enc(doc) -> str:
    return _enc_raw(json.dumps(doc).encode("ascii"))


class _RaisingValue:
    """A field value whose ordering comparisons raise ValueError."""

    def __lt__(self, other):
        raise ValueError("ambiguous")

    __le__ = __gt__ = __ge__ = __lt__


class NonMappingCandidateTests(unittest.TestCase):
    """S144-T-1780 (closes S144-T-1461)."""

    def test_holds_false_for_none_and_int(self):
        self.assertFalse(_CHEAP.holds(None))
        self.assertFalse(_CHEAP.holds(5))

    def test_holds_false_for_str_and_list_even_when_field_is_member(self):
        self.assertFalse(Constraint("x", "g", "contains", "g").holds("g"))
        self.assertFalse(Constraint("x", "g", "contains", "g").holds(["g"]))

    def test_holds_false_when_comparison_raises_value_error(self):
        self.assertFalse(_CHEAP.holds({"g": _RaisingValue()}))

    def test_recommend_drops_non_mapping_candidates(self):
        res = recommend([None, {"id": "a", "g": 1}, 7, "g"], [_CHEAP],
                        terms=_T, top_n=10)
        self.assertEqual([s.key for s in res.results], ["a"])

    def test_recommend_without_constraints_never_scores_a_non_mapping(self):
        res = recommend(["abc", {"id": "a", "g": 1}], [], terms=_T, top_n=10)
        self.assertEqual([s.key for s in res.results], ["a"])

    def test_only_non_mapping_candidates_is_an_empty_result(self):
        res = recommend([None, 3], [], terms=_T)
        self.assertEqual(res.results, ())
        self.assertEqual(res.relaxed, [])
        self.assertIn("no usable", res.reason)


class DecodeEscapeTests(unittest.TestCase):
    """S144-T-1781: every bad state string is a ValueError."""

    def test_deep_nesting_is_value_error(self):
        raw = ('{"c":[],"l":[],"v":1,"x":' + "[" * 20000 + "]" * 20000
               + "}").encode("ascii")
        state = _enc_raw(raw)
        # Under the length cap, so the JSON decoder itself is what recurses.
        self.assertLessEqual(len(state), MAX_STATE_CHARS)
        try:
            json.loads(raw)
        except RecursionError:
            pass
        else:  # pragma: no cover - interpreter with a deeper C stack
            self.skipTest("json.loads does not recurse out at depth 20000")
        with self.assertRaises(ValueError):
            decode_state(state)

    def test_decoder_recursion_error_is_value_error(self):
        state = encode_state([], [])
        with mock.patch.object(relax_mod.json, "loads",
                               side_effect=RecursionError("deep")):
            with self.assertRaises(ValueError):
                decode_state(state)

    def test_deep_constraint_value_is_value_error(self):
        value = "[" * 5000 + "]" * 5000
        raw = ('{"c":[{"field":"f","hard":false,"name":"a","op":"eq",'
               '"value":' + value + '}],"l":[],"v":1}').encode("ascii")
        with self.assertRaises(ValueError):
            decode_state(_enc_raw(raw))

    def test_unhashable_ladder_rung_is_value_error(self):
        with self.assertRaises(ValueError):
            decode_state(_enc({"v": 1, "c": [], "l": [[1]]}))

    def test_oversized_state_refused_before_decoding(self):
        with self.assertRaises(ValueError) as ctx:
            decode_state("A" * (MAX_STATE_CHARS + 1))
        self.assertIn("long", str(ctx.exception))

    def test_non_str_state_is_value_error(self):
        for bad in (None, b"abc", 12):
            with self.assertRaises(ValueError):
                decode_state(bad)


class CanonicalStateTests(unittest.TestCase):
    """S144-T-1782: only encode_state's own output decodes."""

    _A = {"name": "a", "field": "f", "op": "eq", "value": 1, "hard": False}
    _B = {"name": "b", "field": "f", "op": "eq", "value": 1, "hard": False}

    def test_bool_version_refused(self):
        with self.assertRaises(ValueError) as ctx:
            decode_state(_enc({"v": True, "c": [], "l": []}))
        self.assertIn("version", str(ctx.exception))

    def test_null_or_number_ladder_or_constraints_refused(self):
        for c, lad in (([], None), ([], 5), (None, []), (7, [])):
            with self.assertRaises(ValueError):
                decode_state(_enc({"v": 1, "c": c, "l": lad}))

    def test_str_ladder_refused_not_split_into_characters(self):
        with self.assertRaises(ValueError):
            decode_state(_enc({"v": 1, "c": [self._A, self._B], "l": "ab"}))

    def test_dict_ladder_refused_not_read_as_keys(self):
        with self.assertRaises(ValueError):
            decode_state(_enc({"v": 1, "c": [self._A], "l": {"a": 1}}))

    def test_whitespace_document_refused(self):
        with self.assertRaises(ValueError):
            decode_state(_enc_raw(b'{ "c":[], "l":[], "v":1 }'))

    def test_junk_characters_refused(self):
        good = encode_state([Constraint("a", "f", "eq", 1)], ["a"])
        with self.assertRaises(ValueError):
            decode_state(good[:4] + "!!" + good[4:])

    def test_padding_refused(self):
        good = encode_state([], [])
        padded = good + "=" * (-len(good) % 4 or 4)
        with self.assertRaises(ValueError):
            decode_state(padded)

    def test_canonical_strings_still_round_trip(self):
        cons = [Constraint("a", "f", "in", ["x", 1, 2.5]),
                Constraint("b", "g", "ge", -0.5, hard=True)]
        s = encode_state(cons, ["a"])
        self.assertEqual(encode_state(*decode_state(s)), s)
        self.assertEqual(decode_state(s), (tuple(cons), ("a",)))


class NonFiniteScoreTests(unittest.TestCase):
    """S144-T-1783."""

    _C = [{"id": "a", "g": 1.0}, {"id": "b", "g": float("nan")},
          {"id": "c", "g": 2.0}]

    def test_nan_term_refused_naming_term_and_candidate(self):
        with self.assertRaises(ValueError) as ctx:
            recommend(self._C, [], terms=_T, top_n=10)
        self.assertIn("'g'", str(ctx.exception))
        self.assertIn("'b'", str(ctx.exception))

    def test_inf_terms_refused_as_value_error_naming_the_term(self):
        terms = {"p": lambda c: float("inf"), "n": lambda c: float("-inf")}
        with self.assertRaises(ValueError) as ctx:
            recommend([{"id": "a"}], [], terms=terms)
        self.assertIn("non-finite", str(ctx.exception))

    def test_overflowing_total_refused(self):
        terms = {"p": lambda c: 1e308, "q": lambda c: 1e308}
        with self.assertRaises(ValueError):
            recommend([{"id": "a"}], [], terms=terms)

    def test_non_finite_or_non_numeric_weight_refused(self):
        for w in (float("nan"), float("inf"), "x", None, True):
            with self.assertRaises(ValueError) as ctx:
                recommend([{"id": "a", "g": 1}], [], terms=_T,
                          weights={"g": w})
            self.assertIn("weight for 'g'", str(ctx.exception))

    def test_int_weight_past_float_range_is_value_error(self):
        with self.assertRaises(ValueError) as ctx:
            recommend([{"id": "a", "g": 1}], [], terms=_T,
                      weights={"g": 10 ** 400})
        self.assertIn("weight for 'g'", str(ctx.exception))

    def test_int_term_past_float_range_is_value_error(self):
        with self.assertRaises(ValueError) as ctx:
            recommend([{"id": "a"}], [], terms={"big": lambda c: 10 ** 400})
        self.assertIn("'big'", str(ctx.exception))
        self.assertIn("'a'", str(ctx.exception))

    def test_finite_scores_unchanged(self):
        res = recommend([{"id": "a", "g": 1.0}, {"id": "c", "g": 2.0}], [],
                        terms=_T, weights={"g": 2}, top_n=10)
        self.assertEqual([(s.key, s.score) for s in res.results],
                         [("c", 4.0), ("a", 2.0)])


class TotalTieBreakTests(unittest.TestCase):
    """S144-T-1784."""

    def test_duplicate_keys_rank_independent_of_input_order(self):
        cands = [{"id": "a", "g": 1, "x": 1}, {"id": "a", "g": 1, "x": 2}]
        r1 = recommend(cands, [], terms=_T, top_n=10)
        r2 = recommend(list(reversed(cands)), [], terms=_T, top_n=10)
        self.assertEqual([s.candidate["x"] for s in r1.results],
                         [s.candidate["x"] for s in r2.results])

    def test_keyless_candidate_with_nan_field_is_ranked(self):
        res = recommend([{"g": 1, "z": float("nan")}], [], terms=_T)
        self.assertEqual([s.key for s in res.results], ['{"g":1,"z":NaN}'])

    def test_keyless_candidate_with_mixed_key_types_is_ranked(self):
        res = recommend([{"g": 1, 1: 2}], [], terms=_T)
        self.assertEqual(len(res.results), 1)

    def test_keyless_key_is_still_canonical_json(self):
        res = recommend([{"g": 1, "a": "b"}], [], terms=_T)
        self.assertEqual(res.results[0].key, '{"a":"b","g":1}')


class ArgumentValidationTests(unittest.TestCase):
    """S144-T-1785."""

    def test_float_top_n_refused(self):
        with self.assertRaises(ValueError):
            recommend([{"id": "a", "g": 1}], [], terms=_T, top_n=2.5)

    def test_bool_top_n_refused(self):
        with self.assertRaises(ValueError):
            recommend([{"id": "a", "g": 1}], [], terms=_T, top_n=True)

    def test_str_ladder_refused_with_a_clear_reason(self):
        with self.assertRaises(ValueError) as ctx:
            recommend([{"id": "a", "g": 1}], [_CHEAP], "cheap", terms=_T)
        self.assertIn("not a str", str(ctx.exception))
        with self.assertRaises(ValueError):
            encode_state([_CHEAP], "cheap")

    def test_unhashable_rung_is_value_error(self):
        with self.assertRaises(ValueError):
            recommend([{"id": "a", "g": 1}], [_CHEAP], [[1]], terms=_T)

    def test_unhashable_op_is_value_error(self):
        with self.assertRaises(ValueError):
            Constraint("a", "f", ["eq"], 1)

    def test_non_str_key_field_refused(self):
        with self.assertRaises(ValueError):
            recommend([{"id": "a", "g": 1}], [], terms=_T, key_field=["id"])

    def test_non_numeric_term_value_is_value_error_naming_term(self):
        for bad in (None, 1j, "x", [1]):
            with self.assertRaises(ValueError) as ctx:
                recommend([{"id": "a"}], [], terms={"t": lambda c, b=bad: b})
            self.assertIn("'t'", str(ctx.exception))
            self.assertIn("'a'", str(ctx.exception))

    def test_self_referencing_constraint_value_is_value_error(self):
        loop = []
        loop.append(loop)
        with self.assertRaises(ValueError):
            Constraint("a", "f", "in", loop)

    def test_non_iterable_arguments_are_value_error(self):
        cand = [{"id": "a", "g": 1}]
        calls = (
            lambda: recommend(None, [], terms=_T),
            lambda: recommend(cand, None, terms=_T),
            lambda: recommend(cand, 5, terms=_T),
            lambda: recommend(cand, [], None, terms=_T),
            lambda: recommend(cand, [], 5, terms=_T),
            lambda: recommend(cand, [], terms=_T, weights=[1]),
            lambda: recommend(cand, [], terms=[("g", len)]),
            lambda: encode_state(5),
            lambda: encode_state([], None),
        )
        for i, call in enumerate(calls):
            with self.subTest(i=i), self.assertRaises(ValueError):
                call()

    def test_non_callable_term_refused(self):
        with self.assertRaises(ValueError):
            recommend([{"id": "a", "g": 1}], [], terms={"g": 3})


if __name__ == "__main__":
    unittest.main()
