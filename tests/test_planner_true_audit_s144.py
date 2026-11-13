"""True-audit (s144, lane 8) of core/build_planner/planner.py - plan_build.

The planner turns the DS seed envelope ({ranked[], order[]}, read over HTTP
from :8860 through the /api/build-plan route) into an ordered build. The seed
is data RC did not author, so every row field is untrusted. Findings pinned
here, one class per provisional id:

- S144-T-1321: item ids were not normalized. A ranked row with an int id kept
  the int in the pool while the beam compared it against str ids, so the same
  item was planned twice and a forced id never matched its own row; a bool id
  read as "True"; a blank id was a plannable item.
- S144-T-1322: a junk seed shape raised out of plan_build (a list / str seed,
  a dict / str ranked[], a non-dict row) instead of the seedless result.
- S144-T-1323: a junk or non-finite number in a row raised (gold "abc" / inf,
  order delta "abc") or poisoned the search (one NaN delta_dps emptied the
  whole plan with no note; an inf delta put a bare Infinity into to_dict).
- S144-T-1324: a junk search knob was not rejected: prune_threshold 0 raised
  ZeroDivisionError on a negative best, a threshold above 1 or NaN silently
  culled every survivor (empty plan), a negative top_k dropped the LAST ranked
  row, a NaN / inf / bool width or depth raised a bare conversion error or
  passed.
- S144-T-1325: a bare str owned / forced id list was read char by char
  ("31" forced the items "3" and "1"), a scalar int raised TypeError, a
  None / non-str champion was sent to DS as "None", and a junk clock_s raised
  TypeError from stage_for.

ASCII only - use " - " for a clause break (repo hard rule).
"""
from __future__ import annotations

import json
import math

import pytest

import core.build_planner.planner as planner_mod
from core.build_planner.planner import plan_build


def _row(iid, dps=80.0, gold=3000, fam="", **extra):
    out = {"item_id": iid, "item_name": f"I{iid}", "delta_dps": dps,
           "gold": gold, "unique_passive_key": fam, "is_terminal": True}
    out.update(extra)
    return out


def _seed_of(envelope):
    calls = []

    def seed_fn(champion, owned, mode="SR"):
        calls.append((champion, list(owned), mode))
        return envelope

    seed_fn.calls = calls
    return seed_fn


def _ids(plan):
    return [pi.item_id for pi in plan.items]


def _json_clean(plan):
    # allow_nan=False is the strict JSON a browser JSON.parse accepts.
    json.dumps(plan.to_dict(), allow_nan=False)


_GOOD = [_row("1", 100.0), _row("2", 90.0), _row("3", 80.0),
         _row("4", 70.0), _row("5", 60.0), _row("6", 50.0)]


# --------------------------------------------------------------------------- #
# Characterization - valid input (pinned before the rewrite).
# --------------------------------------------------------------------------- #
def test_valid_seed_plans_distinct_str_ids_best_first():
    plan = plan_build("Jinx", seed_fn=_seed_of({"ranked": list(_GOOD)}))
    ids = _ids(plan)
    assert len(ids) == 6
    assert len(set(ids)) == 6
    assert all(isinstance(i, str) for i in ids)
    assert ids[0] == "1"
    _json_clean(plan)


def test_none_seed_fn_and_blank_champion_are_seedless():
    assert plan_build("Jinx").items == []
    fn = _seed_of({"ranked": list(_GOOD)})
    plan = plan_build("   ", seed_fn=fn)
    assert plan.items == [] and fn.calls == []


def test_beam_width_below_one_still_raises():
    with pytest.raises(ValueError):
        plan_build("Jinx", seed_fn=_seed_of({"ranked": _GOOD}), beam_width=0)


def test_negative_depth_still_clamps_to_zero():
    plan = plan_build("Jinx", seed_fn=_seed_of({"ranked": _GOOD}), depth=-3)
    assert plan.depth == 0 and plan.items == []


# --------------------------------------------------------------------------- #
# S144-T-1321 - item id normalization.
# --------------------------------------------------------------------------- #
def test_int_ranked_ids_never_plan_the_same_item_twice():
    seed = {"ranked": [_row(3031, 95.0), _row(3072, 80.0)],
            "order": [{"item_id": "3031", "delta": 95.0, "gold": 3000}]}
    plan = plan_build("Jinx", seed_fn=_seed_of(seed))
    ids = _ids(plan)
    assert ids == ["3031", "3072"]
    assert plan.candidate_pool_size == 2


def test_int_ranked_id_matches_a_str_forced_id():
    ranked = [_row(1, 100.0), _row(2, 90.0), _row(3, 80.0), _row(4, 1.0)]
    plan = plan_build("Jinx", seed_fn=_seed_of({"ranked": ranked}),
                      depth=2, forced_item_ids=["4"])
    assert "4" in _ids(plan)
    assert not any("not in candidate pool" in n for n in plan.notes)


def test_bool_blank_and_float_ids_are_not_candidates():
    ranked = [_row(True), _row(""), _row("   "), _row(3031.0), _row(None),
              _row(["x"]), _row("2")]
    plan = plan_build("Jinx", seed_fn=_seed_of({"ranked": ranked}))
    assert _ids(plan) == ["2"]
    assert plan.candidate_pool_size == 1


def test_padded_id_is_stripped_and_deduped():
    ranked = [_row(" 7 ", 90.0), _row("7", 80.0), _row("8", 70.0)]
    plan = plan_build("Jinx", seed_fn=_seed_of({"ranked": ranked}))
    assert sorted(_ids(plan)) == ["7", "8"]


# --------------------------------------------------------------------------- #
# S144-T-1322 - junk seed shapes give the seedless result, never a raise.
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("seed", [
    [1, 2], "abc", 5, {"ranked": {"a": 1}}, {"ranked": "abc"},
    {"ranked": 7}, {"order": {"item_id": "1"}}, {"order": "1"},
    {"ranked": [5, "x", None, [1]]},
])
def test_junk_seed_shape_is_seedless_not_a_raise(seed):
    plan = plan_build("Jinx", seed_fn=_seed_of(seed))
    assert plan.items == []
    assert any(n.startswith("seedless") for n in plan.notes)


def test_junk_rows_are_skipped_good_rows_still_plan():
    seed = {"ranked": [5, "x", _row("2", 90.0)],
            "order": ["bare", None, {"item_id": "3", "delta": 70.0}]}
    plan = plan_build("Jinx", seed_fn=_seed_of(seed))
    assert sorted(_ids(plan)) == ["2", "3"]


def test_tuple_ranked_is_accepted():
    plan = plan_build("Jinx", seed_fn=_seed_of({"ranked": tuple(_GOOD)}))
    assert len(_ids(plan)) == 6


# --------------------------------------------------------------------------- #
# S144-T-1323 - junk / non-finite numbers in a row.
# --------------------------------------------------------------------------- #
def test_one_nan_delta_does_not_empty_the_plan():
    ranked = [_row("1", float("nan")), _row("2", 90.0), _row("3", 80.0)]
    plan = plan_build("Jinx", seed_fn=_seed_of({"ranked": ranked}))
    assert sorted(_ids(plan)) == ["1", "2", "3"]
    assert _ids(plan)[0] == "2"
    _json_clean(plan)


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf"),
                                 "abc", None, True, [1]])
def test_junk_delta_reads_as_zero(bad):
    ranked = [_row("1", bad), _row("2", 10.0)]
    plan = plan_build("Jinx", seed_fn=_seed_of({"ranked": ranked}))
    assert sorted(_ids(plan)) == ["1", "2"]
    by_id = {pi.item_id: pi for pi in plan.items}
    assert by_id["1"].delta_dps == 0.0
    _json_clean(plan)


def test_numeric_str_delta_still_reads_as_its_value():
    ranked = [_row("1", "90"), _row("2", 10.0)]
    plan = plan_build("Jinx", seed_fn=_seed_of({"ranked": ranked}))
    assert {pi.item_id: pi.delta_dps for pi in plan.items}["1"] == 90.0


@pytest.mark.parametrize("bad", [float("inf"), float("nan"), "abc", -500,
                                 True, [3000]])
def test_junk_gold_reads_as_zero_never_raises(bad):
    ranked = [_row("1", 90.0, gold=bad), _row("2", 10.0)]
    order = [{"item_id": "3", "delta": 5.0, "gold": bad}]
    plan = plan_build("Jinx", seed_fn=_seed_of({"ranked": ranked,
                                                "order": order}))
    golds = {pi.item_id: pi.gold for pi in plan.items}
    assert golds["1"] == 0 and golds["3"] == 0
    _json_clean(plan)


def test_junk_order_delta_never_raises():
    order = [{"item_id": "1", "delta": "abc", "gold": 3000},
             {"item_id": "2", "delta": float("nan"), "gold": 3000}]
    plan = plan_build("Jinx", seed_fn=_seed_of({"order": order}))
    assert sorted(_ids(plan)) == ["1", "2"]
    _json_clean(plan)


def test_non_finite_dps_per_1k_gold_is_not_scored():
    ranked = [_row("1", 90.0, dps_per_1k_gold=float("nan")),
              _row("2", 80.0, dps_per_1k_gold=float("inf"))]
    plan = plan_build("Jinx", seed_fn=_seed_of({"ranked": ranked}))
    assert len(_ids(plan)) == 2
    for pi in plan.items:
        assert math.isfinite(pi.terms.total)
    _json_clean(plan)


def test_non_finite_score_total_is_dropped_not_fatal(monkeypatch):
    real = planner_mod.score_build

    def poisoned(ids, *a, **kw):
        terms = real(ids, *a, **kw)
        if "1" in [str(i) for i in ids]:
            return terms.__class__(**{**terms.__dict__,
                                      "total": float("nan")})
        return terms

    monkeypatch.setattr(planner_mod, "score_build", poisoned)
    plan = plan_build("Jinx", seed_fn=_seed_of({"ranked": list(_GOOD)}))
    ids = _ids(plan)
    assert ids and "1" not in ids
    _json_clean(plan)


# --------------------------------------------------------------------------- #
# S144-T-1324 - search knobs.
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("tau", [0, 0.0, -0.5, 1.5, float("nan"),
                                 float("inf"), True, "0.85", None])
def test_junk_prune_threshold_is_a_value_error(tau):
    with pytest.raises(ValueError):
        plan_build("Jinx", seed_fn=_seed_of({"ranked": _GOOD}),
                   prune_threshold=tau)


def test_prune_threshold_one_keeps_the_best():
    plan = plan_build("Jinx", seed_fn=_seed_of({"ranked": list(_GOOD)}),
                      prune_threshold=1.0)
    assert _ids(plan)[0] == "1"


def test_negative_best_with_valid_threshold_still_plans():
    ranked = [_row("1", -900.0), _row("2", -800.0)]
    plan = plan_build("Jinx", seed_fn=_seed_of({"ranked": ranked}))
    assert sorted(_ids(plan)) == ["1", "2"]


@pytest.mark.parametrize("kw", [
    {"beam_width": float("nan")}, {"beam_width": float("inf")},
    {"beam_width": True}, {"beam_width": "6"}, {"beam_width": 6.5},
    {"depth": float("inf")}, {"depth": float("nan")}, {"depth": "6"},
    {"depth": False}, {"top_k": -1}, {"top_k": True}, {"top_k": 2.5},
    {"top_k": float("nan")},
])
def test_junk_int_knob_is_a_value_error(kw):
    with pytest.raises(ValueError):
        plan_build("Jinx", seed_fn=_seed_of({"ranked": _GOOD}), **kw)


def test_integral_float_knobs_still_accepted():
    plan = plan_build("Jinx", seed_fn=_seed_of({"ranked": list(_GOOD)}),
                      beam_width=6.0, depth=3.0, top_k=15.0)
    assert len(_ids(plan)) == 3


def test_top_k_zero_keeps_only_the_order_warm_start():
    seed = {"ranked": list(_GOOD), "order": [{"item_id": "9", "delta": 5.0}]}
    plan = plan_build("Jinx", seed_fn=_seed_of(seed), top_k=0)
    assert _ids(plan) == ["9"]


# --------------------------------------------------------------------------- #
# S144-T-1325 - owned / forced / champion / clock inputs.
# --------------------------------------------------------------------------- #
def test_bare_str_owned_is_one_id_not_chars():
    fn = _seed_of({"ranked": [_row("3031", 90.0), _row("2", 10.0)]})
    plan = plan_build("Jinx", seed_fn=fn, owned_item_ids="3031")
    assert _ids(plan) == ["2"]
    assert fn.calls[0][1] == ["3031"]


def test_scalar_int_owned_is_one_id():
    fn = _seed_of({"ranked": [_row("3031", 90.0), _row("2", 10.0)]})
    plan = plan_build("Jinx", seed_fn=fn, owned_item_ids=3031)
    assert _ids(plan) == ["2"]


def test_owned_junk_entries_are_dropped():
    fn = _seed_of({"ranked": [_row("1", 90.0), _row("2", 10.0)]})
    plan_build("Jinx", seed_fn=fn, owned_item_ids=[None, True, "", 3.5, "1"])
    assert fn.calls[0][1] == ["1"]


def test_owned_raising_generator_is_read_as_empty():
    def gen():
        yield "1"
        raise RuntimeError("boom")

    fn = _seed_of({"ranked": [_row("1", 90.0), _row("2", 10.0)]})
    plan = plan_build("Jinx", seed_fn=fn, owned_item_ids=gen())
    assert sorted(_ids(plan)) == ["1", "2"]
    assert fn.calls[0][1] == []


def test_non_iterable_owned_object_is_read_as_empty():
    fn = _seed_of({"ranked": [_row("1", 90.0)]})
    plan = plan_build("Jinx", seed_fn=fn, owned_item_ids=object())
    assert _ids(plan) == ["1"]


def test_bare_str_forced_is_one_id_not_chars():
    ranked = [_row("31", 1.0), _row("3", 90.0), _row("1", 80.0),
              _row("2", 70.0)]
    plan = plan_build("Jinx", seed_fn=_seed_of({"ranked": ranked}),
                      depth=1, forced_item_ids="31")
    assert _ids(plan) == ["31"]


@pytest.mark.parametrize("champ", [None, 5, True, ["Jinx"], b"Jinx"])
def test_non_str_champion_is_seedless_and_never_seeds_ds(champ):
    fn = _seed_of({"ranked": list(_GOOD)})
    plan = plan_build(champ, seed_fn=fn)
    assert plan.items == [] and fn.calls == []
    assert plan.champion == ""


def test_padded_champion_is_stripped_for_the_seed():
    fn = _seed_of({"ranked": list(_GOOD)})
    plan_build("  Jinx ", seed_fn=fn)
    assert fn.calls[0][0] == "Jinx"


@pytest.mark.parametrize("clock", ["abc", float("nan"), float("inf"),
                                   None, True, [1]])
def test_junk_clock_reads_as_zero_never_raises(clock):
    plan = plan_build("Jinx", seed_fn=_seed_of({"ranked": list(_GOOD)}),
                      clock_s=clock)
    assert plan.stage == "early"
    assert len(_ids(plan)) == 6
