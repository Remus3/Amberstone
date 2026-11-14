"""True-audit regressions for ops/audit/ds_perm_swarm/consolidate.py (S144-T-1517..1524).

The DSP10 consolidated mismatch report feeds dsp10_pass2_verify.py, rf4_verify.py and
the RF1 / RF2 / RF3 credit-table builders, so a NaN token, a phantom buried winner or an
input-order-dependent worst-N cut lands in every downstream verdict. Each test is
hermetic: hand-built CrossEval + ChampModeWin, no db, no engine.
"""
import json
import math

import pytest

from ops.audit.ds_perm_swarm import (
    ChampModeWin,
    PermConfig,
    champ_mismatch,
    consolidate,
)
from ops.audit.ds_perm_swarm.cross_eval_loader import (
    CrossEval,
    EmpiricalBlock,
    EmpiricalItem,
    cross_eval_from_dict,
)
from ops.audit.ds_perm_swarm.win_anchor import ItemWinRate


def _ce(name, top_ids, emp_items, anchor="ARAM"):
    grid = [
        {"rank": i + 1, "id": iid, "name": f"Item{iid}", "score": 1.0,
         "d_ehp": 0.0, "d_dps": 0.0, "gold": 3000}
        for i, iid in enumerate(top_ids)
    ]
    return cross_eval_from_dict({
        "champion": name,
        "archetype": {"primary": "assassin", "source": "default"},
        "scorer": "burst",
        "anchor_mode": anchor,
        "comp_grid": {"ad_squishy": grid},
        "empirical": {anchor: {"all": {"n": 50, "wr": 50.0, "items": emp_items}}},
    })


def _with_empirical(ce, items):
    """Replace the anchor block's items with hand-built EmpiricalItem rows.

    cross_eval_from_dict goes through float(), which already accepts 'nan' / 'inf',
    so a non-finite wr is reachable from a cross-eval JSON; building the dataclass
    directly keeps the test independent of the loader.
    """
    block = EmpiricalBlock(n=50, wr=50.0, items=tuple(items))
    return CrossEval(
        champion=ce.champion, archetype_primary=ce.archetype_primary, scorer=ce.scorer,
        anchor_mode=ce.anchor_mode, comp_grid=ce.comp_grid,
        empirical={ce.anchor_mode: block},
    )


def _cmw(name, n, wins, items, baseline="auto", mode="ARAM"):
    if baseline == "auto":
        baseline = round(100.0 * wins / n, 4) if n else None
    return ChampModeWin(
        champion=name, mode=mode, n=n, wins=wins, baseline_wr=baseline,
        items={i.item_id: i for i in items},
    )


def _strict(obj):
    return json.dumps(obj, allow_nan=False)


# S144-T-1517: no baseline -> nothing can be "above baseline".
def test_no_baseline_buries_nothing():
    ce = _ce("C", ["3003"], [
        {"id": "3003", "name": "Fav", "n": 20, "wr": 30.0},
        {"id": "4444", "name": "Other", "n": 15, "wr": 40.0},
    ])
    cmw = _cmw("C", 50, 25, [ItemWinRate("3003", 20, 6)], baseline=None)
    m = champ_mismatch(ce, cmw, PermConfig(min_item_n=5))
    # was: base defaulted to 0.0, so 4444 (40% < a real 50% baseline) was listed as a
    # winner with lift_over_baseline == its raw win rate
    assert m.buried_winners == ()
    assert m.baseline_wr is None


# S144-T-1518: a non-finite empirical win rate is never a buried winner.
@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_non_finite_empirical_wr_is_skipped(bad):
    base = _ce("C", ["3003"], [])
    ce = _with_empirical(base, [
        EmpiricalItem("4444", "Bad", 15, bad),
        EmpiricalItem("5555", "Good", 15, 65.0),
    ])
    cmw = _cmw("C", 50, 25, [ItemWinRate("3003", 20, 6)])
    m = champ_mismatch(ce, cmw, PermConfig(min_item_n=5))
    assert [b.id for b in m.buried_winners] == ["5555"]


def test_loader_nan_string_reaches_strict_json_clean():
    # float("nan") is what the loader does to a "nan" wr string: end to end the
    # consolidated report must still be strict JSON.
    ce = _ce("C", ["3003"], [
        {"id": "4444", "name": "Bad", "n": 15, "wr": "nan"},
        {"id": "5555", "name": "Good", "n": 15, "wr": 65.0},
    ])
    win = {("C", "ARAM"): _cmw("C", 50, 25, [ItemWinRate("3003", 20, 6)])}
    rep = consolidate({"C": ce}, win, PermConfig(min_item_n=5))
    _strict(rep)
    assert [b["id"] for b in rep["worst"][0]["buried_winners"]] == ["5555"]


# S144-T-1519: a non-finite baseline reads as no baseline, and the row is unscored.
@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_non_finite_baseline_is_no_baseline(bad):
    ce = _ce("C", ["3003"], [{"id": "4444", "name": "W", "n": 15, "wr": 65.0}])
    cmw = _cmw("C", 50, 25, [ItemWinRate("3003", 20, 6)], baseline=bad)
    m = champ_mismatch(ce, cmw, PermConfig(min_item_n=5))
    assert m.baseline_wr is None
    assert m.mean_lift is None
    assert m.buried_winners == ()


def test_non_finite_baseline_row_is_dropped_and_report_is_strict():
    good = _ce("Good", ["1001"], [{"id": "1001", "name": "W", "n": 20, "wr": 70.0}])
    weird = _ce("Weird", ["3003"], [{"id": "4444", "name": "W", "n": 15, "wr": 65.0}])
    win = {
        ("Good", "ARAM"): _cmw("Good", 50, 25, [ItemWinRate("1001", 20, 14)]),
        ("Weird", "ARAM"): _cmw("Weird", 50, 25, [ItemWinRate("3003", 20, 6)],
                                baseline=math.nan),
    }
    rep = consolidate({"Good": good, "Weird": weird}, win, PermConfig(min_item_n=5))
    _strict(rep)
    # was: a NaN mean_lift row was kept (n_consolidated 2) and poisoned the sort
    assert rep["n_consolidated"] == 1
    assert [r["champion"] for r in rep["worst"]] == ["Good"]


# S144-T-1520: a repeated empirical item id is one buried winner (largest sample).
def test_duplicate_empirical_id_buried_once_largest_sample():
    ce = _ce("C", ["3003"], [
        {"id": "4444", "name": "Dup", "n": 6, "wr": 90.0},
        {"id": "4444", "name": "Dup", "n": 40, "wr": 60.0},
        {"id": "5555", "name": "Other", "n": 15, "wr": 55.0},
    ])
    cmw = _cmw("C", 50, 25, [ItemWinRate("3003", 20, 6)])
    m = champ_mismatch(ce, cmw, PermConfig(min_item_n=5), max_buried=2)
    ids = [b.id for b in m.buried_winners]
    assert ids == ["4444", "5555"]
    dup = m.buried_winners[0]
    assert dup.n == 40 and dup.wr == 60.0


def test_duplicate_thin_copy_cannot_resurrect_a_below_baseline_item():
    # the real sample (n=40) sits below the 50% baseline; a thin n=6 copy at 90%
    # must not list it as a buried winner
    ce = _ce("C", ["3003"], [
        {"id": "4444", "name": "Dup", "n": 40, "wr": 40.0},
        {"id": "4444", "name": "Dup", "n": 6, "wr": 90.0},
    ])
    cmw = _cmw("C", 50, 25, [ItemWinRate("3003", 20, 6)])
    m = champ_mismatch(ce, cmw, PermConfig(min_item_n=5))
    assert m.buried_winners == ()


# S144-T-1521: a champion-mode reached through two cross-eval keys is one row.
def test_duplicate_champion_mode_counted_once():
    a = _ce("C", ["3003"], [{"id": "4444", "name": "W", "n": 15, "wr": 65.0}])
    b = _ce("C", ["3003"], [{"id": "4444", "name": "W", "n": 15, "wr": 65.0}])
    win = {("C", "ARAM"): _cmw("C", 50, 25, [ItemWinRate("3003", 20, 6)])}
    rep = consolidate({"C": a, "C_alias": b}, win, PermConfig(min_item_n=5))
    assert rep["n_consolidated"] == 1
    assert [r["champion"] for r in rep["worst"]] == ["C"]


# S144-T-1522: tie order never depends on input order.
def test_worst_cut_at_a_tie_is_input_order_independent():
    def build(order):
        ces = {}
        win = {}
        for name in order:
            ces[name] = _ce(name, ["3003"], [])
            win[(name, "ARAM")] = _cmw(name, 50, 25, [ItemWinRate("3003", 20, 6)])
        return consolidate(ces, win, PermConfig(min_item_n=5), worst_n=1)

    fwd = build(["Zed", "Ahri"])
    rev = build(["Ahri", "Zed"])
    assert fwd["worst"][0]["mean_lift"] == rev["worst"][0]["mean_lift"]
    assert fwd["worst"][0]["champion"] == rev["worst"][0]["champion"] == "Ahri"


def test_buried_ties_prefer_larger_sample_then_id_regardless_of_block_order():
    rows = [
        {"id": "6666", "name": "B", "n": 10, "wr": 60.0},
        {"id": "5555", "name": "A", "n": 10, "wr": 60.0},
        {"id": "4444", "name": "Big", "n": 30, "wr": 60.0},
    ]
    cmw = _cmw("C", 50, 25, [ItemWinRate("3003", 20, 6)])
    fwd = champ_mismatch(_ce("C", ["3003"], rows), cmw, PermConfig(min_item_n=5))
    rev = champ_mismatch(_ce("C", ["3003"], rows[::-1]), cmw, PermConfig(min_item_n=5))
    assert [b.id for b in fwd.buried_winners] == ["4444", "5555", "6666"]
    assert [b.id for b in rev.buried_winners] == ["4444", "5555", "6666"]


# S144-T-1523: a negative / bool / non-int size is refused instead of slicing from
# the end (worst_n=-1 used to return every row but the BEST one).
@pytest.mark.parametrize("bad", [-1, True, 2.0, "3", None])
def test_consolidate_rejects_bad_worst_n(bad):
    ce = _ce("C", ["3003"], [])
    win = {("C", "ARAM"): _cmw("C", 50, 25, [ItemWinRate("3003", 20, 6)])}
    with pytest.raises(ValueError):
        consolidate({"C": ce}, win, PermConfig(min_item_n=5), worst_n=bad)


@pytest.mark.parametrize("bad", [-1, False, 1.5])
def test_champ_mismatch_rejects_bad_max_buried(bad):
    ce = _ce("C", ["3003"], [])
    cmw = _cmw("C", 50, 25, [ItemWinRate("3003", 20, 6)])
    with pytest.raises(ValueError):
        champ_mismatch(ce, cmw, PermConfig(min_item_n=5), max_buried=bad)


@pytest.mark.parametrize("bad", [-1, True])
def test_champ_mismatch_rejects_bad_top_k(bad):
    ce = _ce("C", ["3003"], [])
    cmw = _cmw("C", 50, 25, [ItemWinRate("3003", 20, 6)])
    with pytest.raises(ValueError):
        champ_mismatch(ce, cmw, PermConfig(top_k=bad, min_item_n=5))


def test_zero_sizes_are_legal():
    ce = _ce("C", ["3003"], [{"id": "4444", "name": "W", "n": 15, "wr": 65.0}])
    win = {("C", "ARAM"): _cmw("C", 50, 25, [ItemWinRate("3003", 20, 6)])}
    rep = consolidate({"C": ce}, win, PermConfig(min_item_n=5), worst_n=0)
    assert rep["worst"] == [] and rep["n_consolidated"] == 1
    m = champ_mismatch(ce, win[("C", "ARAM")], PermConfig(min_item_n=5), max_buried=0)
    assert m.buried_winners == ()


# S144-T-1524: a favored item whose rewind record has zero games has NO win rate.
def test_zero_sample_rewind_record_reads_as_no_data():
    ce = _ce("C", ["3003", "7777"], [])
    cmw = _cmw("C", 50, 25, [ItemWinRate("3003", 20, 6), ItemWinRate("7777", 0, 0)])
    m = champ_mismatch(ce, cmw, PermConfig(min_item_n=5))
    top = {v.id: v for v in m.ds_top}
    # was: rewind_wr 0.0 (reads as "loses every game") for a record with no games
    assert top["7777"].rewind_n == 0 and top["7777"].rewind_wr is None
    assert top["3003"].rewind_wr == 30.0


def test_non_finite_rewind_win_rate_is_unscored_and_no_data():
    # a hand-built rewind record whose win count is inf: the bucket lift is inf, so
    # the row must read unscored and the favored item must read no win rate
    ce = _ce("C", ["3003"], [])
    cmw = _cmw("C", 50, 25, [ItemWinRate("3003", 20, math.inf)])
    m = champ_mismatch(ce, cmw, PermConfig(min_item_n=5))
    assert m.mean_lift is None
    assert m.ds_top[0].rewind_wr is None
    win = {("C", "ARAM"): cmw}
    rep = consolidate({"C": ce}, win, PermConfig(min_item_n=5))
    _strict(rep)
    assert rep["n_consolidated"] == 0


def test_row_tie_breaks_on_champion_not_on_cross_eval_key():
    # keys sort Zed first, champions sort Ahri first: the tie-break is the champion
    ces = {"a_key": _ce("Zed", ["3003"], []), "b_key": _ce("Ahri", ["3003"], [])}
    win = {
        ("Zed", "ARAM"): _cmw("Zed", 50, 25, [ItemWinRate("3003", 20, 6)]),
        ("Ahri", "ARAM"): _cmw("Ahri", 50, 25, [ItemWinRate("3003", 20, 6)]),
    }
    rep = consolidate(ces, win, PermConfig(min_item_n=5), worst_n=1)
    assert rep["worst"][0]["champion"] == "Ahri"


def test_duplicate_champion_keeps_first_key_in_sorted_order():
    # same champion-mode under two keys with different DS top-K: the sorted-first
    # key ("C") wins whatever the dict insertion order
    win = {("C", "ARAM"): _cmw("C", 50, 25, [
        ItemWinRate("3003", 20, 6), ItemWinRate("1001", 20, 14),
    ])}
    canonical = _ce("C", ["1001"], [])
    alias = _ce("C", ["3003"], [])
    for ces in ({"C": canonical, "C_alias": alias}, {"C_alias": alias, "C": canonical}):
        rep = consolidate(ces, win, PermConfig(min_item_n=5))
        assert rep["n_consolidated"] == 1
        assert [v["id"] for v in rep["worst"][0]["ds_top"]] == ["1001"]
