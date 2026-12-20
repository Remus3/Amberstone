"""S144-T-3325..3327: which row ``liveclient_summary`` takes as the operator.

- 3325: the first row whose ``summonerName`` equalled the active player's won.
  A twin game name could supply the champion, score and items and swap the
  teams, two blank names matched each other, and a frame that names the
  operator only by Riot ID found nobody.
- 3326: an operator row without a team made every other player an enemy.
- 3327 (closes S144-T-47): gold, HP, mana, the stats block, creep scores and
  the lean roster's numbers had no bound, so 1e300 became a 301-digit int.
"""
from __future__ import annotations

import time
from unittest import mock

import pytest

from core.liveclient_cache import Snapshot
from dashboard import _liveclient

_HUGE = 1e300


def _row(champion, team, name=None, **extra):
    row = {"championName": champion, "team": team, "position": "MIDDLE",
           "level": 9, "items": [],
           "scores": {"kills": 2, "deaths": 1, "assists": 3, "creepScore": 50}}
    if name is not None:
        row["summonerName"] = name
    row.update(extra)
    return row


def _summary(active, rows):
    frame = {"activePlayer": active, "allPlayers": rows,
             "gameData": {"gameTime": 600, "gameMode": "CLASSIC"},
             "events": {"Events": []}}
    snap = Snapshot(data=frame, ts=time.time())
    with mock.patch("core.liveclient_cache.get", return_value=snap):
        return _liveclient.liveclient_summary()


def _active_flags(out):
    return [p["is_active"] for p in out["players"]]


def _assert_no_operator(out):
    """The summary still ships, but claims no operator and no sides."""
    assert out["game_time_s"] == 600
    assert "champion" not in out
    assert "players" not in out
    assert "kda" not in out
    assert out["enemy_team"] == []
    assert out["ally_team"] == []
    assert len(out["allPlayers"]) == 2


def test_full_riot_id_beats_an_earlier_twin():
    out = _summary(
        {"summonerName": "Sam", "riotId": "Sam#AAA"},
        [_row("Zed", "CHAOS", "Sam", riotId="Sam#BBB"),
         _row("Ahri", "ORDER", "Sam", riotId="Sam#AAA")])
    assert out["champion"] == "Ahri"
    assert out["ally_team"] == ["Ahri"]
    assert out["enemy_team"] == ["Zed"]
    assert _active_flags(out) == [False, True]


def test_lone_rows_that_carry_another_full_id_are_not_the_operator():
    _assert_no_operator(_summary(
        {"summonerName": "Sam", "riotId": "Sam#AAA"},
        [_row("Zed", "CHAOS", "Sam", riotId="Sam#BBB"),
         _row("Ahri", "ORDER", "Kim", riotId="Kim#CCC")]))


@pytest.mark.parametrize("rid", ["sam#aaa", "", "Sam", None, 7])
def test_a_row_id_that_does_not_contradict_keeps_the_match(rid):
    out = _summary({"summonerName": "Sam", "riotId": "Sam#AAA"},
                   [_row("Zed", "CHAOS", "Kim"),
                    _row("Ahri", "ORDER", "Sam", riotId=rid)])
    assert out["champion"] == "Ahri"


@pytest.mark.parametrize("other_team", ["CHAOS", "ORDER"])
def test_a_name_two_rows_share_claims_nobody(other_team):
    _assert_no_operator(_summary(
        {"summonerName": "Sam"},
        [_row("Zed", other_team, "Sam"), _row("Ahri", "ORDER", "Sam")]))


@pytest.mark.parametrize("name", ["", None])
def test_blank_names_do_not_match_each_other(name):
    active = {} if name is None else {"summonerName": name}
    _assert_no_operator(_summary(
        active, [_row("Zed", "CHAOS", name), _row("Ahri", "ORDER", name)]))


def test_a_frame_without_summoner_names_is_matched_by_riot_id():
    out = _summary(
        {"riotIdGameName": "Sam", "riotId": "Sam#AAA"},
        [_row("Zed", "CHAOS", riotIdGameName="Kim", riotId="Kim#BBB"),
         _row("Ahri", "ORDER", riotIdGameName="Sam", riotId="Sam#AAA")])
    assert out["champion"] == "Ahri"
    assert out["kda"] == "2/1/3"
    assert _active_flags(out) == [False, True]


def test_a_tagged_active_name_matches_a_bare_row():
    out = _summary({"summonerName": "Sam#AAA"},
                   [_row("Zed", "CHAOS", "Kim"), _row("Ahri", "ORDER", "Sam")])
    assert out["champion"] == "Ahri"


def test_an_object_shaped_roster_still_finds_the_operator():
    out = _summary({"summonerName": "Sam#AAA"},
                   {"0": _row("Zed", "CHAOS", "Kim#BBB"),
                    "1": _row("Ahri", "ORDER", "Sam#AAA")})
    assert out["champion"] == "Ahri"
    assert _active_flags(out) == [False, True]


@pytest.mark.parametrize("team", [None, "", 7, ["ORDER"]])
def test_an_operator_without_a_team_has_no_enemies(team):
    item = {"itemID": 3031, "displayName": "Infinity Edge"}
    out = _summary({"summonerName": "Sam#AAA"},
                   [_row("Zed", "CHAOS", "Kim#BBB", items=[item]),
                    _row("Ahri", team, "Sam#AAA", items=[item])])
    assert out["champion"] == "Ahri"
    assert out["kda"] == "2/1/3"
    assert out["owned_item_ids"] == ["3031"]
    for key in ("enemy_team", "ally_team", "enemy_item_ids", "ally_item_ids"):
        assert out[key] == [], key
    assert "kill_participation_pct" not in out


def test_no_live_number_is_unbounded():
    stats = dict.fromkeys(
        ("currentHealth", "maxHealth", "resourceValue", "resourceMax",
         "abilityHaste", "moveSpeed", "armor", "magicResist", "attackDamage",
         "abilityPower"), _HUGE)
    scores = dict.fromkeys(("kills", "deaths", "assists", "creepScore"), _HUGE)
    out = _summary(
        {"summonerName": "Sam#AAA", "currentGold": _HUGE, "championStats": stats},
        [_row("Ahri", "ORDER", "Sam#AAA", level=_HUGE, scores=scores)])
    assert [out[k] for k in ("hp_max", "mana", "mana_max")] == [0] * 3
    assert (out["gold"], out["hp"]) == (None, None)  # S144-T-894, S144-T-3374
    assert {v for k, v in out["stats"].items() if k != "resource_type"} == {0}
    assert out["cs"] is None
    assert out["players"][0]["creep_score"] is None
    assert out["allPlayers"][0]["level"] == 0
    assert set(out["allPlayers"][0]["scores"].values()) == {0}


def test_a_negative_creep_score_is_no_reading():
    row = _row("Ahri", "ORDER", "Sam#AAA")
    row["scores"]["creepScore"] = -5
    out = _summary({"summonerName": "Sam#AAA"}, [row])
    assert out["cs"] is None
    assert out["players"][0]["creep_score"] is None


def test_real_numbers_pass_unchanged_and_a_negative_resist_is_kept():
    out = _summary(
        {"summonerName": "Sam#AAA", "currentGold": 12345.6,
         "championStats": {"currentHealth": 812.4, "maxHealth": 9000,
                           "magicResist": -12.0}},
        [_row("Ahri", "ORDER", "Sam#AAA")])
    assert (out["gold"], out["hp"], out["hp_max"]) == (12345, 812, 9000)
    assert out["stats"]["magic_resist"] == -12
    assert out["cs"] == 50
    assert out["allPlayers"][0]["level"] == 9
