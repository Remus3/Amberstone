"""True-audit regressions for tft/tft_roll_odds.py (s144 lane 8 cycle 408).

The shop-hit math behind tft/engine/recommend.shop_picks (p_shop and rolls_50
on every pick and every wanted core unit). Each block names the S144-T id it
pins. Every finding test was red on the module before this cycle; the
characterization tests (valid edges, shipped tables, unchanged int input)
were green before and after.

- S144-T-1406: a NaN / inf / percent-scaled (33) tier-odds entry fabricated a
  CERTAIN shop (the final clamp turned NaN and 33 into 1.0); a negative or
  non-numeric entry was silently 0 or crashed in float().
- S144-T-1407: 1 - (1 - p) ** slots lost every bit of a small but positive
  slot probability, so a reachable unit read p_shop 0.0 and rolls None
  ("unreachable").
- S144-T-1408: a table gap escaped as a raw KeyError / AttributeError, which
  recommend._odds (it catches ValueError only) let out of shop_picks; a
  negative / float / bool pool size or unit count produced nonsense or a float
  "copies left" count.
- S144-T-1409: a NaN copies-taken count read as an empty pool (0.0), a NaN
  slot count fabricated certainty (1.0), float counts leaked into the int
  tuple, bools passed as numbers, None died in a bare comparison.
- S144-T-1410: SetConstants handed out the data module's own dicts, so one
  caller's mutation rewrote tft_data.TIER_ODDS for the whole process.
- S144-T-1411: constants_health called two EMPTY tables "IDENTICAL - copied",
  and a non-int lane_set ("18") reported set 18 as stale against set 18.
"""
from __future__ import annotations

import math

import pytest

from tft import tft_data, tft_roll_odds as ro


def _mk(**kw):
    base = dict(source="synthetic", set_number=1, verified_in_client=True,
                tier_odds={1: {1: 0.5, 2: 0.0}}, pool_sizes={1: 10, 2: 8},
                units_per_cost={1: 5, 2: 4})
    base.update(kw)
    return ro.SetConstants(**base)


# ------------------------------------------------------------ S144-T-1406

@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -float("inf"), 33, 1.5,
                                 -0.25, "0.5", None, True, [0.5]])
def test_t1406_bad_tier_odds_entry_is_a_value_error_not_a_fabricated_probability(bad):
    consts = _mk(tier_odds={1: {1: bad}})
    with pytest.raises(ValueError, match=r"TIER_ODDS\[1\]\[1\]"):
        ro.slot_probability(1, 1, consts=consts)
    with pytest.raises(ValueError):
        ro.shop_hit_probability(1, 1, consts=consts)


def test_t1406_valid_edge_entries_still_answer():
    assert ro.slot_probability(1, 1, consts=_mk(tier_odds={1: {1: 0}})) == 0.0
    assert ro.slot_probability(1, 1, consts=_mk(tier_odds={1: {1: 1}})) == pytest.approx(10 / 50)
    # A cost absent from a level's row is 0 odds, as before.
    assert ro.slot_probability(1, 2, consts=_mk(tier_odds={1: {1: 0.5}})) == 0.0


def test_t1406_shipped_tables_are_all_valid_probabilities():
    """Backfill check: the bundled tables never relied on the old clamp."""
    from tft import tft_pbe_data

    for mod in (tft_data, tft_pbe_data):
        for level, row in mod.TIER_ODDS.items():
            for cost, v in row.items():
                assert isinstance(v, (int, float)) and not isinstance(v, bool), (mod, level, cost)
                assert math.isfinite(v) and 0.0 <= v <= 1.0, (mod.__name__, level, cost, v)


# ------------------------------------------------------------ S144-T-1407

def test_t1407_small_positive_slot_probability_is_not_reported_unreachable():
    consts = _mk(tier_odds={1: {1: 1e-18}})
    p_slot = ro.slot_probability(1, 1, consts=consts)
    assert p_slot > 0.0
    p = ro.shop_hit_probability(1, 1, consts=consts)
    assert p > 0.0
    assert p == pytest.approx(ro.SHOP_SLOTS * p_slot, rel=1e-9)
    rolls = ro.rolls_for_confidence(1, 1, confidence=0.5, consts=consts)
    assert isinstance(rolls, int) and rolls > 10 ** 15


def test_t1407_rolls_is_the_fewest_shops_at_tiny_odds():
    consts = _mk(tier_odds={1: {1: 1e-9}})
    p = ro.shop_hit_probability(1, 1, consts=consts)
    n = ro.rolls_for_confidence(1, 1, confidence=0.5, consts=consts)

    def hit(k):
        return -math.expm1(k * math.log1p(-p))

    assert hit(n) >= 0.5 > hit(n - 1)


def test_t1407_subnormal_odds_never_raise():
    # units_per_cost 1 makes the share 1, so the slot probability stays the
    # subnormal 5e-324 (nonzero) and the shop count overflows a float.
    consts = _mk(tier_odds={1: {1: 5e-324}}, units_per_cost={1: 1, 2: 4})
    assert ro.slot_probability(1, 1, consts=consts) > 0.0
    # No finite answer: reported as unreachable, never an OverflowError.
    assert ro.rolls_for_confidence(1, 1, confidence=0.99, consts=consts) is None


@pytest.mark.parametrize("odds", [0.5, 0.25, 0.1, 0.3, 0.75, 0.05])
def test_t1407_rolls_is_the_fewest_shops_on_exact_boundaries(odds):
    """confidence = P(hit within k shops) exactly: the float log ratio lands a
    hair above k there (0.25, k=3 gives 3.0000000000000004), so a bare ceil
    answered k + 1."""
    consts = _mk(tier_odds={1: {1: odds}}, units_per_cost={1: 1, 2: 4})
    p = ro.shop_hit_probability(1, 1, slots=1, consts=consts)

    def hit(k):
        return -math.expm1(k * math.log1p(-p))

    for k in range(1, 40):
        conf = hit(k)
        if not 0.0 < conf < 1.0:
            continue
        n = ro.rolls_for_confidence(1, 1, confidence=conf, slots=1, consts=consts)
        assert hit(n) >= conf, (odds, k, n)
        assert n == 1 or hit(n - 1) < conf, (odds, k, n)


def test_t1407_shipped_tables_answer_exactly_as_the_closed_form():
    consts = ro.load_constants(tft_data)
    for level in consts.tier_odds:
        for cost in consts.pool_sizes:
            for taken in ((0, 0), (3, 20), (8, 60)):
                p_slot = ro.slot_probability(level, cost, target_copies_taken=taken[0],
                                             cost_copies_taken=taken[1], consts=consts)
                p = ro.shop_hit_probability(level, cost, target_copies_taken=taken[0],
                                            cost_copies_taken=taken[1], consts=consts)
                assert p == pytest.approx(1 - (1 - p_slot) ** ro.SHOP_SLOTS, abs=1e-12)


# ------------------------------------------------------------ S144-T-1408

def test_t1408_units_per_cost_gap_is_a_value_error():
    consts = _mk(units_per_cost={2: 4})
    with pytest.raises(ValueError, match=r"UNITS_PER_COST"):
        ro.remaining_pool(1, consts=consts)
    with pytest.raises(ValueError, match=r"UNITS_PER_COST"):
        ro.shop_hit_probability(1, 1, consts=consts)


def test_t1408_non_mapping_tier_row_is_a_value_error():
    with pytest.raises(ValueError, match=r"TIER_ODDS\[1\]"):
        ro.slot_probability(1, 1, consts=_mk(tier_odds={1: [0.5]}))


@pytest.mark.parametrize("field,bad", [
    ("pool_sizes", {1: -10, 2: 8}), ("pool_sizes", {1: 10.5, 2: 8}), ("pool_sizes", {1: True, 2: 8}),
    ("pool_sizes", {1: "10", 2: 8}), ("units_per_cost", {1: -5, 2: 4}), ("units_per_cost", {1: 5.0, 2: 4}),
    ("units_per_cost", {1: None, 2: 4}),
])
def test_t1408_bad_pool_entry_is_a_value_error(field, bad):
    with pytest.raises(ValueError, match=r"POOL_SIZES|UNITS_PER_COST"):
        ro.remaining_pool(1, consts=_mk(**{field: bad}))


@pytest.mark.parametrize("field", ["tier_odds", "pool_sizes", "units_per_cost"])
def test_t1408_non_mapping_table_is_a_value_error(field):
    with pytest.raises(ValueError, match=field.upper()):
        ro.shop_hit_probability(1, 1, consts=_mk(**{field: [1, 2, 3]}))


def test_t1408_non_setconstants_consts_is_a_type_error():
    with pytest.raises(TypeError, match="SetConstants"):
        ro.shop_hit_probability(1, 1, consts={"tier_odds": {}})


def test_t1408_live_caller_degrades_instead_of_raising_on_a_table_gap():
    """recommend._odds catches ValueError only: a KeyError used to escape it."""
    from tft.engine import recommend

    consts = _mk(tier_odds={5: {1: 0.5, 2: 0.5}}, units_per_cost={2: 4})
    assert recommend._odds(5, 1, 0, 0, consts) == (None, None)
    p, rolls = recommend._odds(5, 2, 0, 0, consts)
    assert p is not None and rolls is not None


# ------------------------------------------------------------ S144-T-1409

@pytest.mark.parametrize("kw", ["target_copies_taken", "cost_copies_taken"])
@pytest.mark.parametrize("bad", [float("nan"), 1.5, 2.0, True, "2", None])
def test_t1409_copies_taken_must_be_a_plain_int(kw, bad):
    with pytest.raises(TypeError, match=kw):
        ro.remaining_pool(3, consts=ro.load_constants(tft_data), **{kw: bad})
    with pytest.raises(TypeError, match=kw):
        ro.shop_hit_probability(5, 3, consts=ro.load_constants(tft_data), **{kw: bad})


@pytest.mark.parametrize("bad", [float("nan"), 1.5, None])
def test_t1409_bad_count_fails_the_same_on_a_zero_odds_cost(bad):
    """Level 1 has 0 odds for a 3-cost: the early return used to skip the count."""
    consts = ro.load_constants(tft_data)
    assert consts.tier_odds[1][3] == 0.0
    with pytest.raises(TypeError, match="target_copies_taken"):
        ro.slot_probability(1, 3, target_copies_taken=bad, consts=consts)


def test_t1409_bool_cost_in_remaining_pool_is_a_type_error():
    with pytest.raises(TypeError, match="cost"):
        ro.remaining_pool(True, consts=ro.load_constants(tft_data))


def test_t1409_negative_copies_taken_is_still_a_value_error():
    with pytest.raises(ValueError, match="negative"):
        ro.remaining_pool(3, target_copies_taken=-1, consts=ro.load_constants(tft_data))


@pytest.mark.parametrize("fn", [ro.shop_hit_probability, ro.expected_copies_per_shop,
                                ro.rolls_for_confidence])
@pytest.mark.parametrize("bad", [float("nan"), 2.5, True, None, "5"])
def test_t1409_slots_must_be_a_plain_int(fn, bad):
    with pytest.raises(TypeError, match="slots"):
        fn(5, 3, slots=bad, consts=ro.load_constants(tft_data))


@pytest.mark.parametrize("bad", [None, True, False, "0.5"])
def test_t1409_confidence_must_be_a_real_number(bad):
    with pytest.raises(TypeError, match="confidence"):
        ro.rolls_for_confidence(5, 3, confidence=bad, consts=ro.load_constants(tft_data))


@pytest.mark.parametrize("bad", [float("nan"), 1.0, -0.1, float("inf")])
def test_t1409_confidence_out_of_range_is_still_a_value_error(bad):
    with pytest.raises(ValueError, match="confidence"):
        ro.rolls_for_confidence(5, 3, confidence=bad, consts=ro.load_constants(tft_data))


@pytest.mark.parametrize("arg", ["level", "cost"])
def test_t1409_bool_level_or_cost_is_a_type_error(arg):
    kw = {"level": 5, "cost": 1}
    kw[arg] = True
    with pytest.raises(TypeError, match=arg):
        ro.slot_probability(kw["level"], kw["cost"], consts=ro.load_constants(tft_data))


def test_t1409_valid_int_input_is_unchanged():
    consts = ro.load_constants(tft_data)
    assert ro.remaining_pool(3, target_copies_taken=2, cost_copies_taken=9, consts=consts) == (16, 243)
    assert ro.rolls_for_confidence(5, 3, confidence=0, consts=consts) == 0
    assert ro.shop_hit_probability(5, 3, slots=0, consts=consts) == 0.0


# ------------------------------------------------------------ S144-T-1410

def test_t1410_a_caller_cannot_rewrite_the_module_tables_through_set_constants():
    consts = ro.default_constants()
    before = tft_data.TIER_ODDS[5][3]
    with pytest.raises(TypeError):
        consts.tier_odds[5][3] = 0.99  # type: ignore[index]
    with pytest.raises(TypeError):
        consts.tier_odds[5] = {}  # type: ignore[index]
    with pytest.raises(TypeError):
        consts.pool_sizes[3] = 1  # type: ignore[index]
    with pytest.raises(TypeError):
        consts.units_per_cost[3] = 1  # type: ignore[index]
    assert tft_data.TIER_ODDS[5][3] == before
    assert ro.default_constants().tier_odds[5][3] == before


def test_t1410_constants_are_a_snapshot_and_still_compare_equal():
    src = {1: {1: 0.5}}
    consts = _mk(tier_odds=src)
    src[1][1] = 0.9
    assert consts.tier_odds[1][1] == 0.5
    assert dict(ro.load_constants(tft_data).tier_odds) == tft_data.TIER_ODDS
    assert ro.load_constants(tft_data) == ro.load_constants(tft_data)
    from tft import tft_pbe_data

    assert ro.load_constants(tft_pbe_data).units_per_cost is None


def test_t1410_frozen_constants_still_copy_and_pickle():
    """mappingproxy alone cannot be pickled or deep-copied; a dict-backed bundle could."""
    import copy
    import pickle

    consts = ro.default_constants()
    assert copy.deepcopy(consts) == consts
    assert copy.copy(consts) == consts
    assert isinstance(pickle.dumps(consts), bytes)  # the pickle path goes through __reduce__; deepcopy reads it back
    back = copy.deepcopy(consts)
    assert back == consts
    with pytest.raises(TypeError):
        back.tier_odds[5][3] = 0.99  # type: ignore[index]
    assert ro.shop_hit_probability(8, 4, consts=back) == ro.shop_hit_probability(8, 4, consts=consts)
    from tft import tft_pbe_data

    pbe = ro.load_constants(tft_pbe_data)
    assert isinstance(pickle.dumps(pbe), bytes)
    assert copy.deepcopy(pbe).units_per_cost is None


# ------------------------------------------------------------ S144-T-1411

def test_t1411_two_empty_tables_are_not_called_identical_copies(monkeypatch):
    from tft import tft_pbe_data

    monkeypatch.setattr(tft_data, "TIER_ODDS", {})
    monkeypatch.setattr(tft_pbe_data, "TIER_ODDS", {})
    monkeypatch.setattr(tft_data, "POOL_SIZES", {})
    monkeypatch.setattr(tft_pbe_data, "POOL_SIZES", {})
    problems = ro.constants_health(18)["problems"]
    assert not any("IDENTICAL" in p for p in problems), problems
    assert any("missing: TIER_ODDS" in p for p in problems)


@pytest.mark.parametrize("bad", ["18", 18.0, True])
def test_t1411_lane_set_must_be_an_int(bad):
    with pytest.raises(TypeError, match="lane_set"):
        ro.constants_health(bad)


def test_t1411_int_lane_set_report_is_unchanged():
    report = ro.constants_health(tft_data.CONSTANTS_SET)
    assert report["lane_set"] == tft_data.CONSTANTS_SET
    assert not any(p.startswith("tft.tft_data declares") for p in report["problems"])
