"""S144-T-3353..3357: coaches/_live_client_fields.py, the Arena / Brawl / ARAM reader.

- 3353: with no row of the operator's own, the tagless-name fallback took a row
  whose full Riot ID names somebody else.
- 3354: so did the champion stand-in.
- 3355: a huge HP value raised out of ``pct`` and lost the whole poll tick, and
  a huge score became a 301-digit int.
- 3356: an object-shaped list (``{"0": row}``) read as an empty roster, where
  the dashboard reads it as a list.
- 3357: a tagless active player never matched a row naming its ID only in
  ``riotId``.

All Riot ids here are synthetic.
"""
from __future__ import annotations

import pytest

from coaches import _live_client_fields as lcf
from coaches.aram_coach import _parse_state
from coaches.arena_coach import _parse_arena_state
from coaches.brawl_coach import _parse_brawl_state
from core import liveclient_coerce

PARSERS = [_parse_state, _parse_arena_state, _parse_brawl_state]
TWIN = {"summonerName": "Sam#BBB", "championName": "Lux", "team": "CHAOS"}
FULL_ID_ACTIVES = [
    {"summonerName": "Sam", "riotId": "Sam#AAA"},
    {"summonerName": "Sam", "riotIdGameName": "Sam", "riotIdTagLine": "AAA"},
    {"riotIdGameName": "Sam", "riotIdTagLine": "AAA"},
]


def _rows(active: object, *players: dict) -> list[dict]:
    return lcf.operator_rows({"activePlayer": active, "allPlayers": list(players)},
                             list(players))


# --- 3353: the tagless fallback ---------------------------------------------

@pytest.mark.parametrize("active", FULL_ID_ACTIVES)
def test_a_full_active_id_never_falls_back_to_another_tag(active):
    assert _rows(active, TWIN) == []


@pytest.mark.parametrize("parse", PARSERS)
def test_no_parser_serves_the_twin_as_the_operator(parse):
    state = parse({"activePlayer": FULL_ID_ACTIVES[0], "allPlayers": [TWIN]})
    assert state["champion"] == "Unknown"


def test_a_tagless_active_name_still_finds_its_one_tagged_row():
    assert _rows({"summonerName": "Sam"}, TWIN) == [TWIN]


def test_a_tagless_active_name_keeps_two_tags_ambiguous():
    other = {"summonerName": "Sam#AAA"}
    assert _rows({"summonerName": "Sam"}, TWIN, other) == [TWIN, other]


def test_a_longer_game_name_is_not_a_prefix_match():
    assert _rows({"summonerName": "Sam"}, {"summonerName": "Samuel#AAA"}) == []


# --- 3354: the champion stand-in --------------------------------------------

def test_the_champion_stand_in_refuses_a_row_with_another_full_id():
    assert _rows({"riotId": "Kim#AAA", "championName": "Lux"}, TWIN) == []


def test_the_champion_stand_in_still_takes_a_row_without_a_full_id():
    bare = {"championName": "Lux", "team": "ORDER"}
    assert _rows({"riotId": "Kim#AAA", "championName": "Lux"}, TWIN, bare) == [bare]


def test_the_champion_stand_in_still_works_for_a_tagless_active_player():
    assert _rows({"summonerName": "Kim", "championName": "Lux"}, TWIN) == [TWIN]


def test_the_champion_still_settles_two_rows():
    other = {"summonerName": "Sam#AAA", "championName": "Zed"}
    assert _rows({"summonerName": "Sam", "championName": "Zed"}, TWIN, other) == [other]


def test_a_champion_that_matches_neither_row_keeps_both():
    other = {"summonerName": "Sam#AAA", "championName": "Zed"}
    active = {"summonerName": "Sam", "championName": "Ashe"}
    assert _rows(active, TWIN, other) == [TWIN, other]


# --- 3357: a row that names its ID only in riotId ---------------------------

@pytest.mark.parametrize("active", [
    {"summonerName": "Sam"}, {"riotIdGameName": "Sam"}, {"riotId": "Sam"}])
def test_a_tagless_active_player_finds_a_riot_id_only_row(active):
    row = {"riotId": "Sam#AAA", "team": "ORDER"}
    assert _rows(active, {"riotId": "Kim#AAA"}, row) == [row]


def test_the_row_riot_id_outranks_its_summoner_name():
    row = {"summonerName": "Sam#AAA", "riotId": "Kim#BBB"}
    assert _rows({"summonerName": "Sam"}, row) == []


# --- 3355: numbers ----------------------------------------------------------

@pytest.mark.parametrize("parse", PARSERS)
def test_a_huge_hp_value_does_not_lose_the_tick(parse):
    raw = {"activePlayer": {"summonerName": "Sam", "championStats": {
               "currentHealth": 1e308, "maxHealth": 1}},
           "allPlayers": [{"summonerName": "Sam", "championName": "Lux"}]}
    state = parse(raw)
    assert (state["champion"], state["hp_pct"]) == ("Lux", 100)


@pytest.mark.parametrize(("cur", "cap", "want"), [
    (0, 100, 0), (1, 3, 33), (2, 3, 66), (999, 1000, 99), (100, 100, 100),
    (5, 0, 100), (-5, 100, 0), (int(1e308), 1, 100), (1, int(1e308), 0)])
def test_pct(cur, cap, want):
    assert lcf.pct(cur, cap) == want


@pytest.mark.parametrize(("value", "want"), [
    (7, 7), (7.9, 7), (10 ** 6, 10 ** 6), (10 ** 6 + 1, 0), (1e300, 0),
    (10 ** 400, 0), (-3, 0), (True, 0), ("7", 0), (None, 0), (float("nan"), 0)])
def test_count(value, want):
    assert lcf.count(value) == want


# --- 3356: object-shaped lists ----------------------------------------------

@pytest.mark.parametrize("parse", PARSERS)
def test_an_object_shaped_roster_is_read(parse):
    state = parse({"activePlayer": {"summonerName": "Sam"}, "allPlayers": {
        "0": {"summonerName": "Sam", "championName": "Lux", "team": "ORDER",
              "items": {"0": {"displayName": "Boots"}}},
        "1": {"summonerName": "Kim", "championName": "Zed", "team": "CHAOS"}}})
    assert (state["champion"], state["items"]) == ("Lux", ["Boots"])


def test_an_object_shaped_event_list_is_read():
    state = _parse_brawl_state({"events": {"Events": {
        "0": {"EventName": "PrizeFight"}}}})
    assert state["event_name"] == "PrizeFight"


@pytest.mark.parametrize("value", [None, "x", 3, True, {"a": {"b": 1}}, {}])
def test_dict_rows_refuses_what_is_not_a_list(value):
    assert lcf.dict_rows(value, "probe") == []


def test_dict_rows_drops_entries_that_are_not_dicts():
    row = {"a": 1}
    assert lcf.dict_rows([None, row, "x", 2], "probe") == [row]


def test_a_coerced_list_is_named_in_the_warning(caplog, monkeypatch):
    monkeypatch.setattr(liveclient_coerce, "_warned", set())
    with caplog.at_level("WARNING", logger="core.liveclient_coerce"):
        _parse_brawl_state({"allPlayers": {"0": {"items": {"0": {}}}},
                            "events": {"Events": {"0": {}}}})
        lcf.item_names({"items": {"0": {}}})
    text = caplog.text
    assert all(f"'{f}'" in text for f in ("allPlayers", "Events", "items"))
    assert "<unnamed>" not in text
