"""True-audit s144 cycle 629 - lcu/champ_select_shape.py, third pass.

Earlier passes: lane 8 cycle 46 (LEDGER 1312), RM-313 / RM-417 / RM-456 /
RM-461 and cycle 463 (S144-T-1706..1711). Every finding below was measured
on HEAD by calling the real ``shape_champ_select`` with a stub request.

  S144-T-2578 ``_as_int`` coerced too much. A non-integral float was
     TRUNCATED (a cellId 0.5 beside a local cell 0 named a SECOND roster slot
     "You" - Riot compliance allows the local player's slot only - and a
     championId 67.9 read 67); ``int()`` also read "1_0" as 10, "+5" as 5,
     non-ASCII digits and NBSP / VT padding as ids, bytes as ids, and any
     magnitude through. A str is an id only when it is ASCII digits (one
     optional leading "-") after a JSON-whitespace trim; a float only when
     finite and integral; ids are int32.
  S144-T-2579 published scalar fields were copied raw: the timer phase,
     trade / swap id and state, summonerId, puuid, assignedPosition and the
     Arena sub-team id / name, plus cs_debug.queue_obj. A non-finite float
     there made the payload non-strict JSON (``/api/state`` is serialised
     with the default ``allow_nan=True``, so the browser's JSON.parse fails
     the whole poll) and a non-string assignedPosition reached
     champ_select.js ``pos.toUpperCase()`` (TypeError). Strings are typed
     and bounded, ids typed, the debug breadcrumb keeps JSON-safe scalars.
  S144-T-2580 LCU booleans were read by truthiness: a string "false"
     ``isInProgress`` put a cell on the clock, a string "false" action
     ``completed`` read the pick as LOCKED, and the row ``completed`` was
     published raw. The JS consumers already test ``=== true``
     (champ_select.js ``_csvCellLocked``); the producer now agrees.
"""
from __future__ import annotations

import json
import math

import pytest

from lcu.champ_select_shape import (
    _as_int,
    active_round,
    arena_teams,
    shape_champ_select,
    swap_entries,
)


def _shape(sess, gameflow=None):
    def request(method, path, body=None):
        if path == "/lol-champ-select/v1/session":
            return sess, None
        return gameflow, None

    return shape_champ_select(request, "ChampSelect")


def _cs(sess, gameflow=None):
    return _shape(sess, gameflow)["champ_select"]


def _strict(obj):
    """Round-trip through strict JSON (what a browser's JSON.parse accepts)."""
    def _refuse(token):
        raise ValueError(token)
    return json.loads(json.dumps(obj), parse_constant=_refuse)


# -- characterization (green at HEAD) -----------------------------------------

_REAL = {
    "localPlayerCellId": 2,
    "gameData": {"queue": {"id": 420, "mapId": 11, "gameMode": "CLASSIC",
                           "type": "RANKED_SOLO_5x5", "category": "PvP"}},
    "timer": {"phase": "BAN_PICK"},
    "myTeam": [
        {"cellId": 0, "championId": 0, "championPickIntent": 51,
         "summonerId": 123456789012, "puuid": "p-0", "assignedPosition": "top",
         "spell1Id": 4, "spell2Id": 12},
        {"cellId": 2, "championId": 67, "championPickIntent": 0,
         "summonerId": 0, "puuid": "", "assignedPosition": "bottom",
         "spell1Id": 7, "spell2Id": 4, "completed": True},
    ],
    "theirTeam": [{"cellId": 5, "championId": 0, "puuid": ""}],
    "benchChampions": [{"championId": 22}],
    "actions": [[{"actorCellId": 2, "type": "pick", "championId": 67,
                  "completed": True, "isInProgress": False},
                 {"actorCellId": 0, "type": "pick", "championId": 51,
                  "completed": False, "isInProgress": True}]],
    "trades": [{"id": 3, "cellId": 0, "state": "AVAILABLE"}],
    "positionSwaps": [{"id": 7, "cellId": 0, "state": "AVAILABLE"}],
    "pickOrderSwaps": [],
}


def test_char_real_payload_shapes_as_before():
    cs = _cs(_REAL)
    assert cs["queue_id"] == 420
    assert cs["local_cell"] == 2
    assert cs["my_champion"] == 67
    assert cs["my_completed"] is True
    assert cs["phase"] == "BAN_PICK"
    assert cs["bench"] == [22]
    assert cs["active_round"] == {"type": "pick", "cell_ids": [0]}
    assert cs["trades"] == [{"id": 3, "cellId": 0, "state": "AVAILABLE"}]
    assert cs["position_swaps"] == [{"id": 7, "cellId": 0, "state": "AVAILABLE"}]
    row0, row1 = cs["my_team"]
    assert row0 == {
        "cellId": 0, "championId": 51, "champion_pick_intent": 51,
        "champion_locked": 0, "summonerId": 123456789012,
        "summonerName": "Ally 1", "puuid": "p-0", "completed": False,
        "assignedPosition": "top", "summoners": [4, 12]}
    assert row1["summonerName"] == "You"
    assert row1["completed"] is True
    assert row1["summonerId"] == 0
    assert row1["puuid"] == ""


def test_char_debug_breadcrumb_keeps_real_queue_shape():
    out = _shape(_REAL)
    assert out["cs_debug"]["queue_obj"] == {
        "id": 420, "mapId": 11, "gameMode": "CLASSIC",
        "type": "RANKED_SOLO_5x5", "category": "PvP"}
    # cycle 463 pin: the breadcrumb records the RAW live shape, a str stays.
    out = _shape({"gameData": {"queue": {"id": "450"}}})
    assert out["cs_debug"]["queue_obj"]["id"] == "450"


@pytest.mark.parametrize(("raw", "want"), [
    (0, 0), (5, 5), (-1, -1), ("3", 3), (" 3 ", 3), ("-1", -1), (4.0, 4),
    ("\t12\n", 12), (2**31 - 1, 2**31 - 1), (-(2**31), -(2**31)),
], ids=["zero", "int", "neg", "str", "json-ws-str", "neg-str", "int-float",
        "tab-lf-str", "int32-max", "int32-min"])
def test_char_as_int_real_shapes_read_through(raw, want):
    got = _as_int(raw, 99)
    assert got == want
    assert type(got) is int


def test_char_arena_real_roster():
    sess = {"localPlayerCellId": 1, "additionalSubteamData": [
        {"subteamId": 1, "name": "Poro", "members": [
            {"cellId": 0, "championId": 1}, {"cellId": 1, "championId": 2}]},
        {"subteamId": 2, "members": [{"cellId": 2, "championId": 3}]}]}
    assert arena_teams(sess) == [
        {"id": 1, "name": "Poro", "is_me": True,
         "cells": [{"cellId": 0, "championId": 1},
                   {"cellId": 1, "championId": 2}]},
        {"id": 2, "name": "Team 2", "is_me": False,
         "cells": [{"cellId": 2, "championId": 3}]}]


def test_char_real_payload_is_strict_json():
    _strict(_shape(_REAL))


# -- S144-T-2578 _as_int ------------------------------------------------------

@pytest.mark.parametrize("raw", [
    0.5, 67.9, -0.5, 1e30, 2**31, -(2**31) - 1, 10**30,
    "1_0", "+5", "\u0663", "\xa05\xa0", "\x0b5", "5\x0c", "1e3", "0x10",
    "--5", "-", "", "  ", "9" * 50, "9" * 5000, b"7", bytearray(b"7"), 1.5j,
], ids=["half", "67.9", "neg-half", "1e30", "int32-max+1", "int32-min-1",
        "10e30", "underscore", "plus", "arabic-digit", "nbsp-pad", "vt-pad",
        "ff-pad", "exp-str", "hex-str", "double-neg", "bare-minus", "empty",
        "blank", "fifty-nines", "past-int-str-limit", "bytes", "bytearray",
        "complex"])
def test_t2578_as_int_refuses_non_canonical(raw):
    assert _as_int(raw, -7) == -7
    assert _as_int(raw, None) is None


def test_t2578_fractional_cell_is_not_a_second_you():
    sess = {"localPlayerCellId": 0,
            "myTeam": [{"cellId": 0}, {"cellId": 0.5}, {"cellId": "\u0660"}]}
    names = [r["summonerName"] for r in _cs(sess)["my_team"]]
    assert names == ["You", "Ally 2", "Ally 3"]


def test_t2578_fractional_champion_is_not_truncated():
    cs = _cs({"localPlayerCellId": 0,
              "myTeam": [{"cellId": 0, "championId": 67.9}],
              "benchChampions": [{"championId": 22.5}, {"championId": 22}]})
    assert cs["my_champion"] == 0
    assert cs["my_team"][0]["championId"] == 0
    assert cs["bench"] == [22]


def test_t2578_fractional_actor_cell_does_not_lock_my_pick():
    sess = {"localPlayerCellId": 0, "myTeam": [{"cellId": 0}],
            "actions": [[{"actorCellId": 0.5, "type": "pick",
                          "completed": True}]]}
    assert _cs(sess)["my_completed"] is False


def test_t2578_fractional_local_cell_is_unset():
    sess = {"localPlayerCellId": 0.5, "myTeam": [{"cellId": 0}]}
    cs = _cs(sess)
    assert cs["local_cell"] == -1
    assert cs["my_team"][0]["summonerName"] == "Ally 1"


def test_t2578_out_of_range_queue_runs_the_gameflow_fallback():
    cs = _cs({"gameData": {"queue": {"id": 2**40 + 450}}},
             gameflow={"gameData": {"queue": {"id": 450}}})
    assert cs["queue_id"] == 450
    assert cs["is_aram"] is True


# -- S144-T-2579 published scalars ---------------------------------------------

_INF = float("inf")
_NAN = float("nan")


@pytest.mark.parametrize("junk", [_INF, _NAN, 5, ["TOP"], {"a": 1}, True],
                         ids=["inf", "nan", "int", "list", "dict", "bool"])
def test_t2579_assigned_position_is_a_string(junk):
    cs = _cs({"localPlayerCellId": 0,
              "myTeam": [{"cellId": 0, "assignedPosition": junk}]})
    assert cs["my_team"][0]["assignedPosition"] == ""


@pytest.mark.parametrize("junk", [_INF, 7, {"a": 1}, ["p"], True],
                         ids=["inf", "int", "dict", "list", "bool"])
def test_t2579_puuid_is_a_string(junk):
    cs = _cs({"myTeam": [{"cellId": 0, "puuid": junk}]})
    assert cs["my_team"][0]["puuid"] == ""


def test_t2579_oversized_strings_are_dropped():
    big = "x" * 5000
    cs = _cs({"myTeam": [{"cellId": 0, "puuid": big, "assignedPosition": big}],
              "timer": {"phase": big},
              "trades": [{"id": 1, "cellId": 0, "state": big}]})
    assert cs["my_team"][0]["puuid"] == ""
    assert cs["my_team"][0]["assignedPosition"] == ""
    assert cs["phase"] is None
    assert cs["trades"][0]["state"] is None


@pytest.mark.parametrize("junk", [_INF, _NAN, 3, ["BAN_PICK"], {"p": 1}, False],
                         ids=["inf", "nan", "int", "list", "dict", "bool"])
def test_t2579_timer_phase_is_a_string_or_none(junk):
    assert _cs({"timer": {"phase": junk}})["phase"] is None


@pytest.mark.parametrize("junk", [_INF, _NAN, {"a": 1}, ["1"], True, 1.5, "x"],
                         ids=["inf", "nan", "dict", "list", "bool", "frac",
                              "word"])
def test_t2579_summoner_id_is_an_int_or_none(junk):
    cs = _cs({"myTeam": [{"cellId": 0, "summonerId": junk}]})
    assert cs["my_team"][0]["summonerId"] is None


def test_t2579_summoner_id_keeps_int64_and_numeric_strings():
    big = 2**62 + 5
    cs = _cs({"myTeam": [{"cellId": 0, "summonerId": big},
                         {"cellId": 1, "summonerId": "123"},
                         {"cellId": 2, "summonerId": -3},
                         {"cellId": 3, "summonerId": 2**63},
                         {"cellId": 4, "summonerId": str(2**63 - 1)},
                         {"cellId": 5, "summonerId": "1" + "0" * 19}]})
    assert [r["summonerId"] for r in cs["my_team"]] == [
        big, 123, None, None, 2**63 - 1, None]


@pytest.mark.parametrize("key", ["trades", "positionSwaps", "pickOrderSwaps"])
def test_t2579_trade_and_swap_id_and_state_are_typed(key):
    out_key = {"trades": "trades", "positionSwaps": "position_swaps",
               "pickOrderSwaps": "pick_order_swaps"}[key]
    cs = _cs({key: [{"id": _INF, "cellId": 1, "state": ["x"]},
                    {"id": "4", "cellId": 2, "state": 9},
                    {"id": 5, "cellId": 3, "state": "SENT"}]})
    assert cs[out_key] == [
        {"id": None, "cellId": 1, "state": None},
        {"id": 4, "cellId": 2, "state": None},
        {"id": 5, "cellId": 3, "state": "SENT"}]


def test_t2579_swap_entries_direct_call_is_typed():
    assert swap_entries([{"id": _NAN, "cellId": 0, "state": {"s": 1}}]) == [
        {"id": None, "cellId": 0, "state": None}]


def test_t2579_arena_team_id_and_name_are_typed():
    sess = {"localPlayerCellId": 0, "additionalSubteamData": [
        {"subteamId": [1], "name": {"x": 1}, "members": [{"cellId": 0}]},
        {"subteamId": "2", "name": _INF, "members": []},
        {"subteamId": _NAN, "id": 3, "name": "Krugs", "members": []}]}
    teams = arena_teams(sess)
    assert [(t["id"], t["name"], t["is_me"]) for t in teams] == [
        (None, "Team None", False),
        (2, "Team 2", False),
        (3, "Krugs", False)]


def test_t2579_arena_is_me_survives_a_string_subteam_id():
    sess = {"localPlayerCellId": 4, "additionalSubteamData": [
        {"subteamId": "1", "members": [{"cellId": 0}]},
        {"subteamId": "2", "members": [{"cellId": 4}]}]}
    assert [t["is_me"] for t in arena_teams(sess)] == [False, True]


def test_t2579_debug_breadcrumb_is_strict_json():
    out = _shape({"gameData": {"queue": {
        "id": _INF, "mapId": {"m": 1}, "gameMode": _NAN, "type": ["t"],
        "category": "x" * 5000}}})
    q = out["cs_debug"]["queue_obj"]
    assert q["id"] == "inf"
    assert q["gameMode"] == "nan"
    assert q["mapId"] == "<dict>"
    assert q["type"] == "<list>"
    assert q["category"].startswith("x" * 64)
    assert len(q["category"]) <= 300
    _strict(out)


def test_t2579_debug_breadcrumb_names_a_huge_int_by_bit_length():
    out = _shape({"gameData": {"queue": {"id": 2**100, "mapId": 2**63 - 1}}})
    q = out["cs_debug"]["queue_obj"]
    assert q["id"] == "<int 101 bits>"
    assert q["mapId"] == 2**63 - 1


def test_t2579_whole_payload_is_strict_json_under_junk():
    sess = {
        "localPlayerCellId": 0,
        "gameData": {"queue": {"id": 1750, "gameMode": _INF}},
        "timer": {"phase": _NAN},
        "myTeam": [{"cellId": 0, "summonerId": _INF, "puuid": _NAN,
                    "assignedPosition": _INF, "completed": _NAN}],
        "theirTeam": [{"cellId": 5, "summonerId": _NAN}],
        "trades": [{"id": _INF, "cellId": 1, "state": _NAN}],
        "positionSwaps": [{"id": _NAN, "cellId": 1, "state": _INF}],
        "pickOrderSwaps": [{"id": _INF, "cellId": 1, "state": _NAN}],
        "additionalSubteamData": [{"subteamId": _INF, "name": _NAN,
                                   "members": [{"cellId": 0}]}],
    }
    _strict(_shape(sess))


# -- S144-T-2580 booleans ------------------------------------------------------

@pytest.mark.parametrize("junk", ["false", "true", 1, 1.0, [1], {"a": 1}, _NAN],
                         ids=["str-false", "str-true", "one", "one-float",
                              "list", "dict", "nan"])
def test_t2580_in_progress_must_be_true(junk):
    sess = {"actions": [[{"actorCellId": 3, "type": "ban",
                          "isInProgress": junk}]]}
    assert active_round(sess) is None


@pytest.mark.parametrize("junk", ["false", "true", 1, [1], {"a": 1}, _NAN],
                         ids=["str-false", "str-true", "one", "list", "dict",
                              "nan"])
def test_t2580_action_completed_must_be_true(junk):
    sess = {"localPlayerCellId": 0, "myTeam": [{"cellId": 0}],
            "actions": [[{"actorCellId": 0, "type": "pick",
                          "completed": junk}]]}
    assert _cs(sess)["my_completed"] is False


@pytest.mark.parametrize("junk", ["false", "true", 1, [1], _NAN, None],
                         ids=["str-false", "str-true", "one", "list", "nan",
                              "none"])
def test_t2580_row_completed_is_a_bool(junk):
    cs = _cs({"myTeam": [{"cellId": 0, "completed": junk}]})
    assert cs["my_team"][0]["completed"] is False


def test_t2580_real_true_still_reads_true():
    sess = {"localPlayerCellId": 0,
            "myTeam": [{"cellId": 0, "completed": True}],
            "actions": [[{"actorCellId": 0, "type": "pick", "completed": True,
                          "isInProgress": True}]]}
    cs = _cs(sess)
    assert cs["my_completed"] is True
    assert cs["my_team"][0]["completed"] is True
    assert cs["active_round"] == {"type": "pick", "cell_ids": [0]}


def test_t2580_nan_is_not_finite_sanity():
    # Guard the fixture itself: the NaN probes above must really be NaN.
    assert math.isnan(_NAN)
