"""True-audit s144 cycle 463 - lcu/champ_select_shape.py, the reads the
RM-313 / RM-417 / RM-456 / RM-461 passes did not reach.

The module's own rule (RM-456, ``_as_int``): every champ-select id coming
off the LCU is coerced through ``_as_int``, a bool is refused, a non-finite
or uncoercible value degrades to the field default, and nothing raises -
both callers swallow an exception and lose the WHOLE champ-select payload
for that tick. Six reads still bypassed it (S144-T-1706..1711):

  F1 ``queue_id`` was read raw. A list or dict id RAISED (``in frozenset``
     hashes it); a string id ("450") read is_aram False and skipped the Arena
     roster; a string "0" is truthy, so the s154 gameflow fallback never ran.
  F2 ``my_champion`` / ``_locked`` / ``_intent`` were read raw - the RM-313
     defect fixed in ``_team_picks`` and missed here: a string-typing build
     emitted ``"0"`` locked, the ``or`` chain kept it and the hover was
     dropped, so the lock button never activated.
  F3 ``_local_pick_completed`` used bare ``int()``: an Infinity actorCellId
     RAISED OverflowError, and a bool True read as cell 1.
  F4 ``_obfuscated_name`` used bare ``int()``: an Infinity cellId RAISED,
     and a bool True cell named a second slot "You" (Riot compliance: the
     designation must be one slot, the local player's).
  F5 ``bench`` forwarded championId raw: strings, nulls and bools reached
     champ_select.js, which keys ``CHAMPS.byId`` and the render key off it.
  F6 ``my_summoners`` / per-player ``summoners`` were raw: a present-null
     spell read ``None`` and a string-typed one ``"4"``, against the
     documented "0/0 when not yet picked".
"""
from __future__ import annotations

import math

import pytest

from lcu.champ_select_shape import shape_champ_select


def _shape(sess, gameflow=None):
    calls = []

    def request(method, path, body=None):
        calls.append(path)
        if path == "/lol-champ-select/v1/session":
            return sess, None
        return gameflow, None

    out = shape_champ_select(request, "ChampSelect")
    return out, calls


def _cs(sess, gameflow=None):
    out, _ = _shape(sess, gameflow)
    return out["champ_select"]


# -- F1 queue_id ---------------------------------------------------------------

@pytest.mark.parametrize("junk", [[450], {"id": 450}, [], {}],
                         ids=["list", "dict", "empty-list", "empty-dict"])
def test_f1_unhashable_queue_id_does_not_raise(junk):
    cs = _cs({"gameData": {"queue": {"id": junk}}})
    assert cs["queue_id"] == 0
    assert cs["is_aram"] is False


@pytest.mark.parametrize("raw,want_aram", [("450", True), ("2400", True),
                                           ("420", False)])
def test_f1_string_queue_id_is_coerced(raw, want_aram):
    cs = _cs({"gameData": {"queue": {"id": raw}}})
    assert cs["queue_id"] == int(raw)
    assert type(cs["queue_id"]) is int
    assert cs["is_aram"] is want_aram


def test_f1_string_arena_queue_id_still_ships_the_arena_roster():
    cs = _cs({"localPlayerCellId": 0,
              "gameData": {"queue": {"id": "1750"}},
              "additionalSubteamData": [
                  {"subteamId": 1, "members": [{"cellId": 0, "championId": 67}]}]})
    assert cs["queue_id"] == 1750
    assert "arena_teams" in cs
    assert cs["arena_teams"][0]["is_me"] is True


def test_f1_string_zero_queue_id_still_runs_the_gameflow_fallback():
    out, calls = _shape({"gameData": {"queue": {"id": "0"}}},
                        gameflow={"gameData": {"queue": {"id": 420}}})
    assert "/lol-gameflow/v1/session" in calls
    assert out["champ_select"]["queue_id"] == 420


def test_f1_gameflow_queue_id_is_coerced_too():
    cs = _cs({}, gameflow={"gameData": {"queue": {"id": "450"}}})
    assert cs["queue_id"] == 450
    assert cs["is_aram"] is True


@pytest.mark.parametrize("junk", [True, False, math.inf, float("nan"), "abc"],
                         ids=["true", "false", "inf", "nan", "abc"])
def test_f1_bool_or_uncoercible_queue_id_reads_zero(junk):
    cs = _cs({"gameData": {"queue": {"id": junk}}},
             gameflow={"gameData": {"queue": {"id": junk}}})
    assert cs["queue_id"] == 0
    assert type(cs["queue_id"]) is int


def test_f1_debug_breadcrumb_keeps_the_raw_queue_shape():
    """cs_debug exists to capture the REAL shape live; it is not coerced."""
    out, _ = _shape({"gameData": {"queue": {"id": "450"}}})
    assert out["cs_debug"]["queue_obj"]["id"] == "450"


# -- F2 my_champion ------------------------------------------------------------

def _me(**fields):
    return {"localPlayerCellId": 0, "myTeam": [{"cellId": 0, **fields}]}


def test_f2_string_zero_lock_does_not_drop_the_hover():
    cs = _cs(_me(championId="0", championPickIntent="22"))
    assert cs["my_champion"] == 22
    assert cs["my_champion_locked"] == 0
    assert cs["my_champion_intent"] == 22


def test_f2_string_lock_is_coerced():
    cs = _cs(_me(championId="67", championPickIntent="0"))
    assert cs["my_champion"] == 67
    assert type(cs["my_champion"]) is int
    assert cs["my_champion_locked"] == 67


@pytest.mark.parametrize("junk", [None, True, math.inf, "abc", [67]],
                         ids=["none", "true", "inf", "abc", "list"])
def test_f2_junk_champion_ids_read_zero(junk):
    cs = _cs(_me(championId=junk, championPickIntent=junk))
    assert cs["my_champion"] == 0
    assert cs["my_champion_locked"] == 0
    assert cs["my_champion_intent"] == 0


def test_f2_my_champion_agrees_with_my_team_row():
    cs = _cs(_me(championId="0", championPickIntent="22"))
    row = cs["my_team"][0]
    assert (cs["my_champion"], cs["my_champion_locked"],
            cs["my_champion_intent"]) == (row["championId"],
                                          row["champion_locked"],
                                          row["champion_pick_intent"])


# -- F3 _local_pick_completed --------------------------------------------------

def _pick(actor, local=0):
    return {"localPlayerCellId": local,
            "actions": [[{"type": "pick", "actorCellId": actor,
                          "completed": True}]]}


def test_f3_infinite_actor_cell_does_not_raise():
    cs = _cs(_pick(math.inf))
    assert cs["my_completed"] is False


def test_f3_bool_actor_cell_is_not_cell_one():
    cs = _cs(_pick(True, local=1))
    assert cs["my_completed"] is False


def test_f3_string_actor_cell_still_matches():
    cs = _cs(_pick("1", local=1))
    assert cs["my_completed"] is True


# -- F4 _obfuscated_name -------------------------------------------------------

def test_f4_infinite_cell_does_not_raise_and_is_obfuscated():
    cs = _cs({"localPlayerCellId": 0, "myTeam": [{"cellId": math.inf}]})
    assert [p["summonerName"] for p in cs["my_team"]] == ["Ally 1"]


def test_f4_bool_cell_is_not_named_you():
    cs = _cs({"localPlayerCellId": 1,
              "myTeam": [{"cellId": True}, {"cellId": 1}]})
    assert [p["summonerName"] for p in cs["my_team"]] == ["Ally 1", "You"]


def test_f4_string_cell_still_named_you():
    cs = _cs({"localPlayerCellId": "2",
              "myTeam": [{"cellId": "1"}, {"cellId": "2"}]})
    assert [p["summonerName"] for p in cs["my_team"]] == ["Ally 1", "You"]


def test_f4_unset_local_cell_names_nobody_you():
    """localPlayerCellId absent reads -1; a cell -1 row is not the player."""
    cs = _cs({"myTeam": [{"cellId": -1}, {"cellId": 0}]})
    assert [p["summonerName"] for p in cs["my_team"]] == ["Ally 1", "Ally 2"]


# -- F7 the -1 "no local cell" sentinel matched a cell -1 row -----------------
# arena_teams already gates on ``local_cell >= 0``; the my_pick lookup and
# _local_pick_completed did not, so an unset localPlayerCellId adopted a
# cell -1 row as the player's own pick and lock state.

def test_f7_unset_local_cell_adopts_no_row_as_my_pick():
    cs = _cs({"myTeam": [{"cellId": -1, "championId": 67, "spell1Id": 4,
                          "spell2Id": 7}]})
    assert cs["local_cell"] == -1
    assert cs["my_champion"] == 0
    assert cs["my_summoners"] == [0, 0]


def test_f7_unset_local_cell_reads_no_pick_completed():
    cs = _cs({"actions": [[{"type": "pick", "actorCellId": -1,
                            "completed": True}]]})
    assert cs["my_completed"] is False


def test_f7_negative_local_cell_is_unset_too():
    cs = _cs({"localPlayerCellId": -5,
              "myTeam": [{"cellId": -5, "championId": 67}],
              "actions": [[{"type": "pick", "actorCellId": -5,
                            "completed": True}]]})
    assert cs["my_champion"] == 0
    assert cs["my_completed"] is False
    assert cs["my_team"][0]["summonerName"] == "Ally 1"


# -- F5 bench ------------------------------------------------------------------

def test_f5_bench_ids_are_coerced_and_junk_dropped():
    cs = _cs({"benchChampions": [
        {"championId": "67"}, {"championId": None}, {"championId": True},
        {"championId": math.inf}, {"championId": 22}, {}]})
    assert cs["bench"] == [67, 22]
    assert all(type(c) is int for c in cs["bench"])


def test_f5_bench_len_still_counts_the_raw_entries():
    out, _ = _shape({"benchChampions": [{"championId": None}, {"championId": 1}]})
    assert out["cs_debug"]["bench_len"] == 2


# -- F6 summoner spells --------------------------------------------------------

def test_f6_my_summoners_are_coerced():
    cs = _cs(_me(spell1Id=None, spell2Id="4"))
    assert cs["my_summoners"] == [0, 4]


def test_f6_team_row_summoners_are_coerced():
    cs = _cs(_me(spell1Id=True, spell2Id="14"))
    assert cs["my_team"][0]["summoners"] == [0, 14]


def test_f6_real_spells_read_through():
    cs = _cs(_me(spell1Id=4, spell2Id=7))
    assert cs["my_summoners"] == [4, 7]
    assert cs["my_team"][0]["summoners"] == [4, 7]
