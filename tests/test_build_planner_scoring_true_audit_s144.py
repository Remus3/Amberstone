"""True-audit (lane 8, s144) of core/build_planner/scoring.py.

score_build is a trust boundary: plan_build pre-cleans its seed rows, but the
replan loop (core/build_planner/replan.py ``_seed_pool_rows``) hands it the
RAW /api/ds-preview ``ranked[]`` dicts, and stage_for is called directly by
replan with the raw game clock. Each class below pins one finding:

  S144-T-1326  a non-finite / bool / overflowing row number (delta_dps,
               gold, dps_per_1k_gold) made the total NaN, raised
               OverflowError, or (gold True == 1 gold) inflated the gold term
               a thousandfold.
  S144-T-1327  the row index raised on a non-mapping row or a non-iterable /
               mapping seed_rows, let a str twin of an int id OVERWRITE the
               first (ranked-order) row, and keyed bool / float / blank ids.
  S144-T-1328  a bare str build was read char by char, an int build raised,
               and a bool / float / blank id was scored as an item.
  S144-T-1329  stage_for raised on a None / str clock or owned count and read
               a NaN clock as "late"; an unknown stage label was reported
               while the "mid" weights were applied.
  S144-T-1330  a non-str unique_passive_key (True, a list) counted as an
               engine family and cost a phantom 5.0 collision penalty.
  S144-T-1331  a non-finite synergy_score or situational_fit poisoned the
               total; the cohesion docstring claimed a per-item mean over the
               seed row dict while the code passes the id and divides by 6.

Synthetic ids and magnitudes only. ASCII only.
"""
from __future__ import annotations

import json
import math

import pytest

from core.build_planner import scoring as sc

_ROWS = [
    {"item_id": "3031", "delta_dps": 80, "gold": 3400},
    {"item_id": "3087", "delta_dps": 60, "gold": 2600},
]


@pytest.fixture(autouse=True)
def _flat_synergy(monkeypatch):
    """Deterministic cohesion: every item fits 1.0 (no items.json read)."""
    monkeypatch.setattr(sc, "synergy_score", lambda iid, champ: 1.0)


def _finite_terms(terms: sc.ScoreTerms) -> None:
    for name in ("dps", "cohesion", "situational_fit", "spike", "gold",
                 "penalties", "total"):
        assert math.isfinite(getattr(terms, name)), name
    json.dumps(terms.to_dict(), allow_nan=False)


# ------------------------------------------------------------------------- #
# Characterization: valid input keeps its exact score (no ranking change).
# ------------------------------------------------------------------------- #
class TestCharacterization:
    def test_two_item_build_breakdown_is_unchanged(self):
        t = sc.score_build(["3031", "3087"], "Jinx", _ROWS)
        assert t.stage == "early"
        assert t.dps == pytest.approx(140 / 500.0)
        assert t.cohesion == pytest.approx(0.5 * 2 / 6.0)
        assert t.spike == pytest.approx(0.6 * 0.5)
        per1k = (80 / 3.4 + 60 / 2.6) / 2
        assert t.gold == pytest.approx(0.5 * per1k / 30.0)
        assert t.penalties == 0.0

    def test_numeric_str_delta_is_still_read(self):
        a = sc.score_build(["3031"], "Jinx", [{"item_id": "3031",
                                               "delta_dps": "80", "gold": 3400}])
        b = sc.score_build(["3031"], "Jinx", [{"item_id": 3031,
                                               "delta_dps": 80, "gold": 3400}])
        assert a.total == pytest.approx(b.total)

    def test_real_collision_still_penalized(self):
        rows = [dict(_ROWS[0], unique_passive_key="fam_a"),
                dict(_ROWS[1], unique_passive_key="fam_a")]
        assert sc.score_build(["3031", "3087"], "J", rows).penalties == 5.0

    def test_stage_for_boundaries(self):
        assert sc.stage_for(0.0, 0) == "early"
        assert sc.stage_for(600.0, 0) == "mid"
        assert sc.stage_for(1320.0, 0) == "late"
        assert sc.stage_for(0.0, 2) == "mid"
        assert sc.stage_for(0.0, 4) == "late"


# ------------------------------------------------------------------------- #
# S144-T-1326 - junk row numbers.
# ------------------------------------------------------------------------- #
class TestJunkRowNumbers:
    @pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf"),
                                     "nan", "inf", "1e400", True, [80], None,
                                     10 ** 400])
    def test_junk_delta_reads_as_zero(self, bad):
        t = sc.score_build(["3031"], "J", [{"item_id": "3031",
                                            "delta_dps": bad, "gold": 3400}])
        _finite_terms(t)
        assert t.dps == 0.0

    @pytest.mark.parametrize("bad", [float("inf"), float("nan"), "1e400",
                                     True, -3400, [3400]])
    def test_junk_gold_reads_as_no_gold(self, bad):
        t = sc.score_build(["3031"], "J", [{"item_id": "3031",
                                            "delta_dps": 80, "gold": bad}])
        _finite_terms(t)
        assert t.gold == 0.0

    @pytest.mark.parametrize("raw,want", [(-3400, 0), (-0.5, 0), (3400.9, 3400),
                                          ("2600", 2600), (None, 0)])
    def test_seed_gold_is_a_non_negative_int(self, raw, want):
        got = sc._seed_gold({"gold": raw})
        assert got == want and type(got) is int

    @pytest.mark.parametrize("bad", [float("nan"), float("inf"), True, "nan",
                                     "abc", [1]])
    def test_junk_per1k_is_derived_from_delta_and_gold(self, bad):
        good = sc.score_build(["3031"], "J", [_ROWS[0]])
        t = sc.score_build(["3031"], "J", [dict(_ROWS[0],
                                                dps_per_1k_gold=bad)])
        _finite_terms(t)
        assert t.gold == pytest.approx(good.gold)

    def test_one_nan_row_does_not_zero_the_spike_of_the_others(self):
        rows = [dict(_ROWS[0]), dict(_ROWS[1], delta_dps=float("nan"))]
        t = sc.score_build(["3031", "3087"], "J", rows)
        _finite_terms(t)
        assert t.spike > 0.0


# ------------------------------------------------------------------------- #
# S144-T-1327 - row index shape.
# ------------------------------------------------------------------------- #
class TestRowIndex:
    @pytest.mark.parametrize("junk", [None, "x", 7, ["a"], 1.5])
    def test_non_mapping_row_is_skipped(self, junk):
        t = sc.score_build(["3031"], "J", [junk, _ROWS[0]])
        assert t.dps == pytest.approx(80 / 500.0)

    @pytest.mark.parametrize("junk", [5, 1.5, "3031", b"3031",
                                      {"ranked": _ROWS}])
    def test_non_row_list_seed_reads_as_seedless(self, junk):
        t = sc.score_build(["3031"], "J", junk)
        _finite_terms(t)
        assert t.dps == 0.0 and t.gold == 0.0

    def test_raising_iterable_seed_reads_as_seedless(self):
        def gen():
            yield _ROWS[0]
            raise RuntimeError("boom")
        t = sc.score_build(["3031"], "J", gen())
        assert t.dps == 0.0

    def test_generator_seed_still_read(self):
        t = sc.score_build(["3031"], "J", (r for r in _ROWS))
        assert t.dps == pytest.approx(80 / 500.0)

    def test_first_row_wins_over_its_str_twin(self):
        rows = [{"item_id": 3031, "delta_dps": 80, "gold": 3400},
                {"item_id": "3031", "delta_dps": 1, "gold": 3400}]
        assert sc.score_build(["3031"], "J", rows).dps == pytest.approx(0.16)

    @pytest.mark.parametrize("bad", [True, 3031.0, "", "   ", ["3031"]])
    def test_junk_row_id_is_not_an_item(self, bad):
        idx = sc._row_index([{"item_id": bad, "delta_dps": 9}])
        assert idx == {}

    def test_padded_row_id_is_stripped(self):
        t = sc.score_build(["3031"], "J", [dict(_ROWS[0], item_id=" 3031 ")])
        assert t.dps == pytest.approx(0.16)


# ------------------------------------------------------------------------- #
# S144-T-1328 - build_ids shape.
# ------------------------------------------------------------------------- #
class TestBuildIds:
    def test_bare_str_is_one_id(self):
        a = sc.score_build("3031", "J", _ROWS)
        b = sc.score_build(["3031"], "J", _ROWS)
        assert a.to_dict() == b.to_dict()

    def test_bare_int_is_one_id(self):
        a = sc.score_build(3031, "J", _ROWS)
        assert a.dps == pytest.approx(0.16)

    @pytest.mark.parametrize("bad", [True, 3031.0, "", " ", None, ["3031"]])
    def test_junk_entry_is_dropped(self, bad):
        a = sc.score_build(["3031", bad], "J", _ROWS)
        b = sc.score_build(["3031"], "J", _ROWS)
        assert a.to_dict() == b.to_dict()

    @pytest.mark.parametrize("bad", [1.5, object(), {"3031": 1}, b"3031",
                                     bytearray(b"3031"), True])
    def test_non_iterable_or_non_sequence_build_is_empty(self, bad):
        t = sc.score_build(bad, "J", _ROWS)
        assert t.total == 0.0

    def test_raising_iterable_build_is_empty(self):
        def gen():
            yield "3031"
            raise RuntimeError("boom")
        assert sc.score_build(gen(), "J", _ROWS).total == 0.0


# ------------------------------------------------------------------------- #
# S144-T-1329 - clock / owned / stage.
# ------------------------------------------------------------------------- #
class TestStage:
    @pytest.mark.parametrize("bad", [None, "900", float("nan"), float("inf"),
                                     True, [900]])
    def test_junk_clock_reads_as_the_opening(self, bad):
        assert sc.stage_for(bad, 0) == "early"

    @pytest.mark.parametrize("bad", [None, "4", True, 4.5, float("nan")])
    def test_junk_owned_reads_as_none_owned(self, bad):
        assert sc.stage_for(0.0, bad) == "early"

    def test_score_build_junk_clock_never_raises(self):
        t = sc.score_build(["3031"], "J", _ROWS, clock_s=None, owned_count="x")
        assert t.stage == "early"

    @pytest.mark.parametrize("bad", ["bogus", "", "EARLY", 1, None, [], {}])
    def test_unknown_stage_label_is_derived(self, bad):
        t = sc.score_build(["3031"], "J", _ROWS, clock_s=1500.0, stage=bad)
        ref = sc.score_build(["3031"], "J", _ROWS, clock_s=1500.0,
                             stage="late")
        assert t.stage == "late"
        assert t.to_dict() == ref.to_dict()

    def test_known_stage_label_still_wins(self):
        t = sc.score_build(["3031"], "J", _ROWS, clock_s=1500.0, stage="early")
        assert t.stage == "early"


# ------------------------------------------------------------------------- #
# S144-T-1330 - unique_passive_key must be an engine str.
# ------------------------------------------------------------------------- #
class TestFamily:
    @pytest.mark.parametrize("bad", [True, ["a"], 1, "  "])
    def test_non_str_or_blank_key_is_no_family(self, bad):
        rows = [dict(_ROWS[0], unique_passive_key=bad),
                dict(_ROWS[1], unique_passive_key=bad)]
        assert sc.score_build(["3031", "3087"], "J", rows).penalties == 0.0


# ------------------------------------------------------------------------- #
# S144-T-1331 - non-finite derived terms + the cohesion docstring.
# ------------------------------------------------------------------------- #
class TestDerivedTerms:
    @pytest.mark.parametrize("bad", [float("nan"), float("inf"), "x", None])
    def test_non_finite_synergy_contributes_nothing(self, monkeypatch, bad):
        monkeypatch.setattr(sc, "synergy_score",
                            lambda iid, champ: bad if iid == "3087" else 1.0)
        t = sc.score_build(["3031", "3087"], "J", _ROWS)
        _finite_terms(t)
        assert t.cohesion == pytest.approx(0.5 * 1 / 6.0)

    @pytest.mark.parametrize("bad", [float("nan"), float("inf"), None, "1"])
    def test_non_finite_situational_contributes_nothing(self, monkeypatch,
                                                        bad):
        import core.build_planner.situational as situ
        monkeypatch.setattr(situ, "situational_fit",
                            lambda *a, **k: bad)
        t = sc.score_build(["3031"], "J", _ROWS, enemy_profile={"x": 1})
        _finite_terms(t)
        assert t.situational_fit == 0.0

    def test_cohesion_docstring_matches_the_code(self):
        doc = sc._cohesion_term.__doc__ or ""
        assert "SEED ROW DICT" not in doc
        assert "build length does not inflate" not in doc
        assert "_COHESION_NORM" in doc
