"""S144-T-3328, S144-T-3350, S144-T-3351: core/enemy_aware_stats.py, second pass.

- 3328: a bare ``summonerName`` counted as a full Riot ID, so two rows "Sam"
  with the tags AAA and BBB stayed ambiguous even when the active player's own
  ``riotId`` settled it, and a lone "Sam#BBB" row was returned for "Sam#AAA".
- 3350: an active player named only by ``riotId`` matched nobody.
- 3351: a junk item row shifted every later champion onto the wrong items.

All Riot ids here are synthetic.
"""
from __future__ import annotations

import json

import pytest

from core import enemy_aware_stats as eas
from core.failed_load_gate import FailedLoadGate
from dashboard import _liveclient

ME = {"summonerName": "Sam", "riotId": "Sam#AAA", "team": "ORDER"}
TWIN = {"summonerName": "Sam", "riotId": "Sam#BBB", "team": "CHAOS"}


def _rows(active: dict, *players: dict) -> list[dict]:
    return eas.active_player_rows({"activePlayer": active, "allPlayers": list(players)})


# --- 3328: a full Riot ID decides ------------------------------------------

@pytest.mark.parametrize("active", [
    {"summonerName": "Sam", "riotId": "Sam#AAA"},
    {"summonerName": "Sam", "riotIdGameName": "Sam", "riotIdTagLine": "AAA"},
    {"summonerName": "Sam#AAA"},
    {"summonerName": "Sam", "riotId": "sam#aaa"},
    {"riotIdGameName": "Sam#AAA"},
    {"riotIdGameName": "Sam#AAA", "riotIdTagLine": "AAA"},
], ids=["riot-id", "name-and-tag", "summoner-name", "other-case",
        "tagged-game-name", "tagged-game-name-and-tag"])
def test_the_active_full_id_settles_a_shared_summoner_name(active):
    assert _rows(active, TWIN, ME) == [ME]
    assert eas.active_player_team(
        {"activePlayer": active, "allPlayers": [TWIN, ME]}) == "ORDER"


@pytest.mark.parametrize("twin", [
    TWIN,
    {"summonerName": "Sam#BBB", "riotIdGameName": "Sam"},
    {"riotIdGameName": "Sam", "riotIdTagLine": "BBB"},
    {"summonerName": "Sam#AAA", "riotId": "Sam#BBB"},
], ids=["riot-id", "summoner-name", "name-and-tag", "riot-id-outranks-summoner-name"])
def test_a_row_whose_full_id_names_somebody_else_is_never_returned(twin):
    assert _rows({"summonerName": "Sam", "riotId": "Sam#AAA"}, twin) == []


def test_a_full_match_beats_a_row_without_a_tag():
    assert _rows({"summonerName": "Sam", "riotId": "Sam#AAA"},
                 {"summonerName": "Sam"}, ME) == [ME]


@pytest.mark.parametrize("rid", ["", "Sam", "#BBB", "Sam#", "#", None, 7, ["Sam#BBB"]])
def test_a_row_id_that_is_not_a_full_id_does_not_contradict(rid):
    row = {"summonerName": "Sam", "riotId": rid}
    assert _rows({"summonerName": "Sam", "riotId": "Sam#AAA"}, row) == [row]


def test_a_tagless_active_player_leaves_twins_ambiguous():
    assert _rows({"summonerName": "Sam"}, TWIN, ME) == [TWIN, ME]


def test_a_tagless_active_name_still_refuses_a_tagged_summoner_name():
    """RM-456: "Sam" is not proof of "Sam#AAA" when that is all a row carries."""
    assert _rows({"summonerName": "Sam"}, {"summonerName": "Sam#AAA"}) == []


def test_an_equal_summoner_name_beats_another_rows_game_name():
    renamed = {"summonerName": "Sam", "riotIdGameName": "Kim", "team": "ORDER"}
    other = {"riotIdGameName": "Sam", "team": "CHAOS"}
    assert _rows({"summonerName": "Sam"}, other, renamed) == [renamed]


def test_the_summary_takes_its_row_from_the_shared_matcher_alone():
    active = {"summonerName": "Sam", "riotId": "Sam#AAA"}
    assert _liveclient._operator_row(active, [TWIN, ME]) is ME
    assert _liveclient._operator_row(active, [TWIN]) is None
    assert not hasattr(_liveclient, "_full_riot_id")


# --- 3350: an active player that carries only a riotId ---------------------

@pytest.mark.parametrize("row", [
    ME,
    {"riotIdGameName": "Sam", "team": "ORDER"},
    {"summonerName": "Sam", "team": "ORDER"},
], ids=["full-id", "game-name", "summoner-name"])
def test_an_active_player_named_only_by_riot_id_is_found(row):
    assert _rows({"riotId": "Sam#AAA"}, {"summonerName": "Kim"}, row) == [row]


def test_a_retyped_active_name_still_yields_nobody():
    """RM-456: the name is read first, then coerced; no other field stands in."""
    assert _rows({"summonerName": 5, "riotId": "Sam#AAA"}, ME) == []


# --- 3351: champions stay aligned with their own item row ------------------

@pytest.fixture
def catalogs(tmp_path, monkeypatch):
    champs = {n: {"id": n, "name": n, "stats": {"armor": a, "hp": 100}}
              for n, a in (("Zed", 1.0), ("Lux", 10.0), ("Ahri", 100.0))}
    items = {"3075": {"stats": {"FlatArmorMod": 1000}}}
    for attr, name, data in (("_CHAMPS_PATH", "champs.json", champs),
                             ("_ITEMS_PATH", "items.json", items)):
        path = tmp_path / name
        path.write_text(json.dumps({"data": data}), encoding="utf-8")
        monkeypatch.setattr(eas, attr, path)
    for attr in ("_CHAMP_INDEX", "_STAT_INDEX"):
        monkeypatch.setattr(eas, attr, None)
    for attr in ("_CHAMP_GATE", "_STAT_GATE"):
        monkeypatch.setattr(eas, attr, FailedLoadGate())


@pytest.mark.parametrize("bad", [None, "3075", 5, {"a": 1}],
                         ids=["none", "str", "int", "dict"])
def test_a_junk_item_row_does_not_shift_later_champions(catalogs, bad):
    res = eas.compute_target_stats_from_items(
        [bad, ["3075"], []], aggregator="top1",
        enemy_champions=["Zed", "Lux", "Ahri"], level=1)
    assert res["target_armor"] == 1010.0  # Lux's base + Lux's item
    assert res["n_enemies"] == 2
