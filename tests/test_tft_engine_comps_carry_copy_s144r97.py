"""S144-R-97: a comp's carry items come from the copy board_carry chose.

A board can hold the carry twice (a reroll comp does). normalize_board sorts a
higher star, and at equal star an itemless copy, first, so reading the first
copy of the carry hid that game's items. Boards use the synthetic set of
tests/test_tft_engine_synthetic.py.
"""
from __future__ import annotations

import pytest

from tests.test_tft_engine_synthetic import SYNTH_DOC, SYNTH_SET_ID, u
from tft.engine import comps, recommend

FULL = ["I_Edge", "I_Rage", "I_Staff"]


@pytest.fixture(scope="module")
def sd():
    return comps.SetData.from_cdragon(SYNTH_DOC)


def _comp(sd, *boards):
    """The one comp the given boards cluster into, every game placed 1st."""
    rows = [{"match_id": f"m-{i}", "set_id": SYNTH_SET_ID, "queue_kind": "ranked",
             "placement": 1, "final_board": board} for i, board in enumerate(boards)]
    found = comps.build_catalogue(rows, sd)["comps"]
    assert len(found) == 1 and found[0]["games"] == len(boards)
    return found[0]


def _board(*gales, extra=()):
    return [*gales, u("U_Cora", 2), u("U_Kite", 2), u("U_Bolt", 2), *extra]


def _sets(carry):
    return [(s["items"], s["games"]) for s in carry["item_sets"]]


@pytest.mark.parametrize("spare_star", [1, 2, 3])
def test_an_itemless_copy_never_hides_the_carry_items(sd, spare_star):
    board = _board(u("U_Gale", 2, FULL), u("U_Gale", spare_star))
    carry = _comp(sd, board, board, board)["carry"]
    assert carry["api"] == "U_Gale" and carry["share"] == 1.0
    assert carry["item_sets"] == [{"items": FULL, "names": ["Edge", "Rage", "Staff"], "games": 3}]
    assert carry["item_freq"] == {"I_Edge": 3, "I_Rage": 3, "I_Staff": 3}


@pytest.mark.parametrize("light_star", [2, 3])
def test_the_lighter_of_two_itemised_copies_is_not_read(sd, light_star):
    # I_Cleave sorts before I_Edge, so the light copy is first at either star.
    board = _board(u("U_Gale", 2, FULL), u("U_Gale", light_star, ["I_Cleave"]))
    carry = _comp(sd, board, board, board)["carry"]
    assert _sets(carry) == [(FULL, 3)]
    assert carry["item_freq"] == {"I_Edge": 3, "I_Rage": 3, "I_Staff": 3}


def test_a_copy_holding_only_components_or_an_emblem_is_not_read(sd):
    board = _board(u("U_Gale", 2, FULL), u("U_Gale", 3, ["C_Bow", "C_Rod", "I_BladeEmblem"]))
    assert _sets(_comp(sd, board, board, board)["carry"]) == [(FULL, 3)]


def test_only_the_carry_items_of_the_chosen_copy_count(sd):
    board = _board(u("U_Gale", 2, ["C_Bow", "I_BladeEmblem", "I_Edge"]), u("U_Gale", 3))
    carry = _comp(sd, board, board, board)["carry"]
    assert _sets(carry) == [(["I_Edge"], 3)] and carry["item_freq"] == {"I_Edge": 3}


def test_a_game_carried_by_another_unit_reads_the_best_copy_of_the_comp_carry(sd):
    # In the third game Hex out-itemises Gale, so _Board.carry is Hex there and
    # the comp carry's copy must still be the itemised Gale.
    usual = _board(u("U_Gale", 2, FULL), u("U_Gale", 2))
    other = _board(u("U_Gale", 2, ["I_Edge", "I_Rage"]), u("U_Gale", 3),
                   extra=[u("U_Hex", 2, ["I_Cleave", "I_Plate", "I_Relic"])])
    carry = _comp(sd, usual, usual, other)["carry"]
    assert carry["api"] == "U_Gale" and carry["share"] == 0.667
    assert _sets(carry) == [(FULL, 2), (["I_Edge", "I_Rage"], 1)]
    assert carry["item_freq"] == {"I_Edge": 3, "I_Rage": 3, "I_Staff": 2}


def test_a_game_without_carry_items_or_without_the_carry_adds_no_set(sd):
    usual = _board(u("U_Gale", 2, FULL))
    bare = _board(u("U_Gale", 2), u("U_Gale", 1, ["C_Bow"]))
    absent = _board()
    carry = _comp(sd, usual, bare, absent)["carry"]
    assert _sets(carry) == [(FULL, 1)]
    assert carry["item_freq"] == {"I_Edge": 1, "I_Rage": 1, "I_Staff": 1}


def test_one_copy_reads_as_before(sd):
    board = _board(u("U_Gale", 2, FULL))
    assert _sets(_comp(sd, board, board, board)["carry"]) == [(FULL, 3)]


def test_the_planner_carry_line_names_the_items(sd):
    # The consumer: recommend reads item_sets[0] into its "Carry:" line.
    board = _board(u("U_Gale", 2, FULL), u("U_Gale", 3))
    row = recommend._carry_row(_comp(sd, board, board, board), sd)
    assert [i["name"] for i in row["items"]] == ["Edge", "Rage", "Staff"]
    assert "Carry: Gale - Edge, Rage, Staff" in recommend._digest([], [], row, None, None, sd)
