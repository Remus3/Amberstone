"""tft/local_player.py second true-audit pass (S144-T-2921..2923).

S144-T-2921: an int-valued float id above 2**53 is not exact - two distinct
ids collapse onto one float, so a file that wrote another player's playerId
as a float could be read as the LCU summoner id and serve a stranger's HP,
standing and board. Such a float is not a usable id (0).

S144-T-2922 (filed, characterized only): the one id match wins today even
when its other id kind names someone else; see the section note below.

S144-T-2923: ``_num`` (the alive / eliminated rule's number reader) took any
string ``float()`` takes - "1_0" read as 10 and Arabic-Indic digits as 12 - so
a junk health string counted a player alive. A string is a number only in
plain ASCII decimal form.

All ids, puuids and values below are synthetic (RM-906).
"""
from __future__ import annotations

import pytest

from tft import local_player as lp

_ME_SID = 2**53
_OTHER_SID = 2**53 + 1  # rounds onto 2**53 as a float
_EDGE = 2**53 - 1  # the largest exact float id
_ME_P = "aaaaaaaa-1111-2222-3333-444444444444"
_OTHER_P = "bbbbbbbb-5555-6666-7777-888888888888"


# -- S144-T-2921 -----------------------------------------------------------


def test_inexact_float_id_is_not_an_id():
    assert lp.real_id(float(_OTHER_SID)) == 0
    assert lp.real_id(2.0**60) == 0
    assert lp.real_id(float(_ME_SID)) == 0


def test_exact_float_id_still_reads():
    assert lp.real_id(123456789.0) == 123456789
    assert lp.real_id(float(_EDGE)) == _EDGE


def test_a_stranger_float_id_never_matches_the_lcu_summoner_id():
    players = [
        {"playerId": float(_OTHER_SID), "isInteractable": True},
        {"playerId": 7, "isInteractable": True},
    ]
    idx, why = lp.local_player_index(players, summoner_id=_ME_SID)
    assert idx is None, why


# -- S144-T-2922 (FILED, not fixed) ---------------------------------------
# Characterization: the one id match wins even when its OTHER id kind names
# someone else. tests/test_tft_local_player_n13_s135.py's scouting watcher
# fixture pins exactly that (LCU puuid differs from the file's local PUUID),
# so making it unknown needs a live read-back that the LCU current-summoner
# puuid equals the round file's PUUID on every source first (MERGER FOLLOW-UP).


def test_sid_match_wins_over_a_disagreeing_puuid_today():
    players = [
        {"playerId": 11, "PUUID": _OTHER_P},
        {"playerId": 22, "PUUID": "00000000-0000-0000-0000-000000000000"},
    ]
    assert lp.local_player_index(players, summoner_id=11, puuid=_ME_P) == (
        0, lp.BASIS_SUMMONER_ID)


def test_both_ids_agreeing_on_one_entry_still_picks_it():
    players = [
        {"playerId": 22, "PUUID": _OTHER_P},
        {"playerId": 11, "PUUID": _ME_P.upper()},
    ]
    assert lp.local_player_index(players, summoner_id=11, puuid=_ME_P) == (
        1, lp.BASIS_SUMMONER_ID)


def test_sid_and_puuid_naming_two_entries_is_unknown_without_an_id():
    players = [
        {"playerId": 11, "PUUID": _OTHER_P},
        {"playerId": 22, "PUUID": _ME_P},
    ]
    idx, why = lp.local_player_index(players, summoner_id=11, puuid=_ME_P)
    assert idx is None
    for secret in ("11", "22", _OTHER_P, _ME_P):
        assert secret not in why


# -- S144-T-2923 -----------------------------------------------------------


@pytest.mark.parametrize("junk", ["1_0", "\u0661\u0662", "\uff15", "1e5000",
                                  "nan", "inf", "", "  "])
def test_junk_health_string_is_unknown(junk):
    assert lp.player_status({"health": junk, "ffaStanding": 3}) is None


@pytest.mark.parametrize(("text", "status"), [("12", lp.ALIVE), (" 0.5 ", lp.ALIVE),
                                                ("-3", lp.ELIMINATED), ("0", lp.ELIMINATED)])
def test_plain_ascii_number_strings_still_read(text, status):
    assert lp.player_status({"health": text, "ffaStanding": 4}) == status


def test_junk_standing_string_is_not_scored():
    assert lp.player_status({"health": 0, "ffaStanding": "1_0"}) is None
