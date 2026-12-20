"""s144 true-audit cycle 817: tft/engine/recommend.py, second pass.

F1 With no unit read on any other board, a wanted unit said contested=False
and the planner digest said "Contested: 0 of N": a claim with no evidence.
Both are now None, and the digest line is dropped.
F2 An offer cost of 0 or below was kept, so the pick lost its hit odds even
though the set data knows the unit's cost.
F3 An offer whose champion_api does not resolve hid a name that does, so a
core unit in the shop was not picked and was listed as still wanted.
"""
from __future__ import annotations

import pytest

from tests.test_tft_engine_recommend import _consts, _history
from tests.test_tft_engine_synthetic import SYNTH_DOC, u
from tft.engine import comps, milestones, recommend

NO_UNITS = [None, {}, [], {"P2": []}, [[], []], {"P2": "junk"}, "junk"]


@pytest.fixture(scope="module")
def sd():
    return comps.SetData.from_cdragon(SYNTH_DOC)


@pytest.fixture(scope="module")
def built(sd):
    recs = _history()
    cat = comps.build_catalogue(recs, sd)
    return cat, milestones.milestones_by_comp(recs, cat, sd), cat["comps"][0]


def _picks(sd, comp, offer, **state):
    live = {"level": 8, "board": [u("U_Gale")], "offers": [offer], **state}
    return recommend.shop_picks(live, comp, sd, consts=_consts())


# ------------------------------------------------------------------ F1

@pytest.mark.parametrize("lobby", NO_UNITS)
def test_f1_no_other_board_read_is_no_contest_verdict(sd, built, lobby):
    live = {"level": 8, "board": [u("U_Gale")]}
    out = recommend.shop_picks(live, built[2], sd, lobby_boards=lobby, consts=_consts())
    assert out["wanted"]
    assert [w["contested"] for w in out["wanted"]] == [None] * len(out["wanted"])


def test_f1_one_read_board_is_a_verdict(sd, built):
    live = {"level": 8, "board": [u("U_Gale")]}
    out = recommend.shop_picks(live, built[2], sd, lobby_boards=[[u("U_Jinx")]], consts=_consts())
    by_api = {w["api"]: w["contested"] for w in out["wanted"]}
    assert by_api.pop("U_Jinx") is True
    assert by_api and set(by_api.values()) == {False}


@pytest.mark.parametrize("lobby", NO_UNITS)
def test_f1_planner_prints_no_contest_line_without_a_board(sd, built, lobby):
    out = recommend.planner_choices(built[0], built[1], sd, lobby_boards=lobby)
    assert out["choices"]
    for choice in out["choices"]:
        assert choice["contest"] is None
        assert not any(line.startswith("Contested") for line in choice["digest"])


def test_f1_planner_still_says_zero_when_a_board_was_read(sd, built):
    comp = built[2]
    core = set(comps.comp_units(comp, "core"))
    outsider = next(api for api in sorted(sd.units) if api not in core)
    out = recommend.planner_choices({"comps": [comp]}, built[1], sd, lobby_boards=[[u(outsider)]])
    (choice,) = out["choices"]
    assert choice["contest"] == 0
    assert f"Contested: 0 of {len(core)} core on other boards" in choice["digest"]


# ------------------------------------------------------------------ F2

@pytest.mark.parametrize("cost", [0, -1, "0", None, "x", float("nan")])
def test_f2_a_junk_offer_cost_reads_the_set_cost(sd, built, cost):
    (pick,) = _picks(sd, built[2], {"slot": 0, "champion_api": "U_Jinx", "cost": cost})["picks"]
    assert pick["cost"] == sd.unit_cost("U_Jinx")
    assert pick["p_shop"] is not None and pick["rolls_50"] is not None


def test_f2_a_real_offer_cost_is_kept(sd, built):
    (pick,) = _picks(sd, built[2], {"slot": 0, "champion_api": "U_Jinx", "cost": 1})["picks"]
    assert pick["cost"] == 1


# ------------------------------------------------------------------ F3

@pytest.mark.parametrize("key", ["name_text", "name"])
@pytest.mark.parametrize("bad", ["TFT_Unknown", "  ", 7, ["U_Jinx"]])
def test_f3_a_readable_name_wins_over_an_unknown_id(sd, built, key, bad):
    out = _picks(sd, built[2], {"slot": 0, "champion_api": bad, key: "Jinx"})
    assert [(p["api"], p["reason"]) for p in out["picks"]] == [("U_Jinx", "core")]
    assert "U_Jinx" not in {w["api"] for w in out["wanted"]}


def test_f3_the_id_wins_when_both_resolve(sd, built):
    out = _picks(sd, built[2], {"slot": 0, "champion_api": "U_Bolt", "name": "Jinx"})
    assert [p["api"] for p in out["picks"]] == ["U_Bolt"]


def test_f3_a_unit_the_set_data_lacks_keeps_its_own_id(sd, built):
    comp = dict(built[2], core=[{"api": "U_New"}])
    out = _picks(sd, comp, {"slot": 0, "champion_api": " U_New ", "name": "New"})
    assert [p["api"] for p in out["picks"]] == ["U_New"]
