"""s144 true-audit (S144-T-3304): who the live routes think the operator is.

``dashboard.routes_state`` had its own copy of the active-player matcher. It
returned the first roster row sharing the operator's game name, so another
player with the same game name and a different tag supplied the champion. And
when the operator's team could not be told, the DS target averaged BOTH teams
and labelled the result live enemy items.

All Riot ids here are synthetic.
"""
from __future__ import annotations

import time
from types import SimpleNamespace

import pytest

from core import enemy_aware_stats as eas
from core import liveclient_cache
from dashboard import routes_state as rs

ME = {"riotId": "Me#AAA", "summonerName": "Me#AAA", "riotIdGameName": "Me",
      "championName": "Ashe", "team": "ORDER"}
TWIN = {"riotId": "Me#BBB", "summonerName": "Me#BBB", "riotIdGameName": "Me",
        "championName": "Zed", "team": "CHAOS"}
BARE_ME = {"riotIdGameName": "Me", "championName": "Ashe", "team": "ORDER"}
BARE_TWIN = {"riotIdGameName": "Me", "championName": "Zed", "team": "CHAOS"}


def _data(active: dict, *players: dict) -> dict:
    return {"activePlayer": active, "allPlayers": list(players)}


def _with_items(row: dict, *ids: int) -> dict:
    return {**row, "items": [{"itemID": i, "slot": n} for n, i in enumerate(ids)]}


@pytest.fixture
def live(monkeypatch):
    def install(data: dict) -> None:
        snap = SimpleNamespace(data=data, age_s=0.5, ts=time.time())
        monkeypatch.setattr(liveclient_cache, "get", lambda *a, **k: snap)
    return install


@pytest.mark.parametrize("active", [
    {"summonerName": "Me#AAA"},
    {"riotIdGameName": "Me", "riotId": "Me#AAA"},
], ids=["summoner-name", "riot-id"])
def test_full_riot_id_beats_an_earlier_game_name_twin(active):
    assert rs._resolve_my_champion(_data(active, TWIN, ME)) == "Ashe"


def test_ambiguous_game_name_is_no_champion_not_the_first_row():
    data = _data({"summonerName": "Me#AAA"}, BARE_TWIN, BARE_ME)
    assert rs._resolve_my_champion(data) == ""


def test_one_twin_without_a_champion_name_is_still_ambiguous():
    data = _data({"summonerName": "Me#AAA"}, {**BARE_TWIN, "championName": None}, BARE_ME)
    assert rs._resolve_my_champion(data) == ""


def test_twins_on_the_same_champion_are_not_ambiguous():
    data = _data({"summonerName": "Me#AAA"}, {**BARE_TWIN, "championName": "Ashe"}, BARE_ME)
    assert rs._resolve_my_champion(data) == "Ashe"


def test_champion_and_team_come_from_the_same_row():
    data = _data({"summonerName": "Me#AAA"}, TWIN, ME)
    assert eas.active_player_rows(data) == [ME]
    assert eas.active_player_team(data) == "ORDER"


@pytest.mark.parametrize("junk", [None, [], "x", 5, {}, {"activePlayer": 3},
                                  {"activePlayer": {"summonerName": "Me"}, "allPlayers": 7}])
def test_junk_snapshot_has_no_active_rows(junk):
    assert eas.active_player_rows(junk) == []
    assert rs._resolve_my_champion(junk) == ""


@pytest.mark.parametrize("active", [{}, {"summonerName": "Me#CCC"}],
                         ids=["no-active-name", "twins-on-both-teams"])
def test_unknown_own_team_uses_the_curve_not_both_teams(live, active):
    live(_data(active, _with_items(BARE_ME, 3075), _with_items(BARE_TWIN, 3075)))
    got = rs._resolve_ds_target_stats({}, mode="SR", level=11)
    assert got["source"] == "mode-level-curve"
    assert got["n_enemies"] == 0


def test_known_own_team_still_targets_the_live_enemies_only(live):
    live(_data({"summonerName": "Me#AAA"}, _with_items(ME, 3075), _with_items(TWIN, 3075)))
    got = rs._resolve_ds_target_stats({}, mode="SR", level=11)
    assert got["source"] == "live-items+base"
    assert got["n_enemies"] == 1


@pytest.mark.parametrize("bad", [5, True, ["Zed"], {"n": "Zed"}],
                         ids=["int", "bool", "list", "dict"])
def test_non_string_live_enemy_name_is_never_stringified(live, bad):
    data = _data({"summonerName": "Me#AAA"}, ME,
                 {"team": "CHAOS", "championName": bad},
                 {"team": "CHAOS", "championName": "Lux"})
    live(data)
    assert rs._resolve_enemy_champions({}) == ["Lux"]
    # Positional alignment with the item lists is kept: "" holds the slot.
    assert rs._enemy_champions_for_target(data, "ORDER") == ["", "Lux"]
