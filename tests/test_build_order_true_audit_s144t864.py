"""True-audit hardening of ``core/build_order.py`` (lane 8, s144 cycle 864).

The panels echo the order they show as ``incumbent``, boots included. The
planner lines that list up with its engine picks by position, so one id left
in it that is not an engine pick shifts every later slot and the hold on a
shown item is lost. The other tests cover inputs the planner's callers or the
engine can hand it: an empty slot in the owned list, a None damage share and a
malformed engine response.
"""
from __future__ import annotations

import json
import logging

import pytest

from core import build_order
from core.build_order import _BOOTS_IDS, plan_build_order

# Slot N's two candidates are within the 3 percent hold: the challenger leads.
_PAIRS = (
    ("3031", "6672"),
    ("3094", "3036"),
    ("3072", "3026"),
    ("3153", "3085"),
    ("3139", "3508"),
)
_SHOWN = [incumbent for _challenger, incumbent in _PAIRS]


def _row(item_id, delta, **extra):
    return {"item_id": item_id, "item_name": f"i{item_id}", "delta": delta,
            "gold": 3000, "shares_dead_unique": False, "dead_unique_key": "",
            "unique_passive_key": "", **extra}


def _paired_ranker(_champion, _archetype, **kw):
    """Rank the next unsettled pair, challenger first, inside the margin."""
    taken = {str(i) for i in kw["item_ids"]}
    for challenger, incumbent in _PAIRS:
        if challenger not in taken and incumbent not in taken:
            return {"scorer": "dps",
                    "ranked": [_row(challenger, 102.0), _row(incumbent, 100.0)]}
    return {"scorer": "dps", "ranked": []}


def _ranker(*rows, body=None):
    def rank(_champion, _archetype, **kw):
        if body is not None:
            return body
        taken = {str(i) for i in kw["item_ids"]}
        return {"scorer": "dps", "ranked": [
            r for r in rows
            if not isinstance(r, dict) or str(r.get("item_id")) not in taken]}
    return rank


def _plan(rank_fn, **kw):
    args = {"level": 11, "owned_item_ids": [], "mode": "SR", "rank_fn": rank_fn}
    args.update(kw)
    return plan_build_order("Jinx", args.pop("archetype", "carry"), **args)


def _ids(result, *, boots=False):
    return [s.item_id for s in result.order
            if boots or s.item_id not in _BOOTS_IDS]


def _shown_with(boots_id):
    return [_SHOWN[0], boots_id, *_SHOWN[1:]]


# -- incumbent alignment ----------------------------------------------------

def test_control_shown_order_with_the_same_boots_is_held():
    out = _plan(_paired_ranker, incumbent=_shown_with("3006"))
    assert _ids(out) == _SHOWN


def test_boots_pick_flip_keeps_the_rest_of_the_shown_order():
    # Shown with Steelcaps; the enemy now deals mostly magic damage, so the pick
    # is Mercury's.
    out = _plan(_paired_ranker, archetype="tank",
                rank_kwargs={"enemy_ad_share": 0.3, "enemy_ap_share": 0.7},
                incumbent=_shown_with("3047"))
    assert out.order[1].item_id == "3111"
    assert _ids(out) == _SHOWN


def test_buying_other_boots_than_shown_keeps_the_shown_order():
    out = _plan(_paired_ranker, owned_item_ids=["3111"],
                incumbent=_shown_with("3006"))
    assert _ids(out, boots=True) == _SHOWN


def test_bootsless_champion_ignores_boots_in_the_shown_order():
    out = plan_build_order("Cassiopeia", "carry", level=11, owned_item_ids=[],
                           slots=5, rank_fn=_paired_ranker,
                           incumbent=_shown_with("3020"))
    assert _ids(out, boots=True) == _SHOWN


def test_boots_stay_a_normal_incumbent_when_the_planner_leaves_them_open():
    rank = _ranker(_row("3031", 102.0), _row("3006", 100.0))
    out = _plan(rank, inject_boots=False, slots=1, incumbent=["3006"])
    assert _ids(out, boots=True) == ["3006"]


def test_owned_alias_id_is_dropped_from_the_shown_order():
    # 323004 and 3004 are both Manamune.
    out = _plan(_paired_ranker, owned_item_ids=["323004"], inject_boots=False,
                incumbent=["3004", *_SHOWN])
    assert _ids(out) == _SHOWN


@pytest.mark.parametrize("junk", [None, "", "0", 0])
def test_empty_shown_entry_does_not_shift_the_rest(junk):
    out = _plan(_paired_ranker, inject_boots=False, slots=5,
                incumbent=[junk, *_SHOWN])
    assert _ids(out) == _SHOWN


def test_no_owned_list_with_an_incumbent_plans():
    out = _plan(_paired_ranker, owned_item_ids=None, incumbent=_shown_with("3006"))
    assert _ids(out) == _SHOWN


def test_owned_iterator_is_still_dropped_from_the_shown_order():
    out = _plan(_paired_ranker, owned_item_ids=iter([_SHOWN[0]]),
                inject_boots=False, incumbent=_SHOWN)
    assert _ids(out) == _SHOWN[1:]


# -- one pair of boots ------------------------------------------------------

@pytest.mark.parametrize("kw", [{}, {"owned_item_ids": ["223006"]}])
def test_engine_ranked_boots_never_make_a_second_pair(kw):
    rank = _ranker(_row("223047", 200.0), _row("3031", 100.0), _row("3094", 90.0))
    out = _plan(rank, mode="ARENA", slots=4, **kw)
    held = [*out.owned, *_ids(out, boots=True)]
    assert len([i for i in held if i in _BOOTS_IDS]) == 1


# -- owned slots and damage shares ------------------------------------------

@pytest.mark.parametrize("empty", [None, "", "0", 0])
def test_empty_owned_slot_does_not_use_a_build_slot(empty):
    out = _plan(_paired_ranker, owned_item_ids=[empty], slots=5, inject_boots=False)
    assert out.owned == []
    assert len(out.order) == 5


@pytest.mark.parametrize(("share", "want"), [
    (None, 0.5), ("x", 0.5), (float("nan"), 0.5), (float("inf"), 0.5),
    (0.2, 0.2), (0, 0.0)])
def test_unusable_damage_share_reads_as_the_even_split(monkeypatch, share, want):
    seen = {}

    def select(*_args, **kw):
        seen.update(kw)
        return "3006", "Berserker's Greaves"

    monkeypatch.setattr(build_order, "_select_boots", select)
    _plan(_paired_ranker, rank_kwargs={
        "enemy_ad_share": share, "enemy_ap_share": share})
    assert (seen["enemy_ad_share"], seen["enemy_ap_share"]) == (want, want)


# -- engine response --------------------------------------------------------

@pytest.mark.parametrize("body", ["down", 5, ["x"], True])
def test_non_object_engine_body_reads_as_engine_unavailable(body):
    assert _plan(_ranker(body=body)) is None


@pytest.mark.parametrize("ranked", ["3031", {"3031": 1}, 7])
def test_non_list_ranking_is_an_empty_order(ranked):
    out = _plan(_ranker(body={"scorer": "dps", "ranked": ranked}))
    assert out.order == []


def test_non_object_rows_are_skipped():
    rank = _ranker(None, "3031", 5, _row("3094", 90.0))
    assert _ids(_plan(rank, slots=1)) == ["3094"]


@pytest.mark.parametrize(
    "delta", [float("nan"), float("inf"), float("-inf"), "x", [1], "nan"])
def test_row_with_an_unusable_delta_is_skipped(delta):
    rank = _ranker(_row("3031", delta), _row("3094", 90.0))
    out = _plan(rank, slots=1)
    assert _ids(out) == ["3094"]
    json.dumps(out.to_dict(), allow_nan=False)


def test_row_without_a_delta_still_reads_zero():
    row = _row("3031", None)
    out = _plan(_ranker(row), slots=1)
    assert [(s.item_id, s.delta) for s in out.order] == [("3031", 0.0)]


def test_delta_dps_still_backs_a_missing_delta():
    row = _row("3031", 0.0)
    del row["delta"]
    out = _plan(_ranker({**row, "delta_dps": 12.5}), slots=1)
    assert out.order[0].delta == 12.5


@pytest.mark.parametrize("gold", ["x", float("nan"), float("inf"), [1], None])
def test_unusable_gold_keeps_the_pick_at_unknown_cost(gold):
    out = _plan(_ranker(_row("3031", 100.0, gold=gold)), slots=1)
    assert [(s.item_id, s.gold) for s in out.order] == [("3031", 0)]


def test_a_raising_ranker_is_logged_as_a_warning(caplog):
    def boom(*_args, **_kw):
        raise TypeError("unexpected keyword")

    with caplog.at_level(logging.WARNING, logger="rc.core.build_order"):
        assert _plan(boom) is None
    assert any("rank_fn raised" in r.getMessage() for r in caplog.records)
