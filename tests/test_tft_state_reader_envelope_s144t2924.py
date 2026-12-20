"""S144-T-2924..2926: tft/tft_state_reader.py true-audit pass.

The Live Client :2999 envelope is input RC does not author. Before this pass a
single field of the wrong shape raised out of ``TftStateReader.read()``
(gameData / activePlayer null or scores a list -> AttributeError, gameMode null
or an item name that is no string -> TypeError, gameTime or level null / non-numeric -> TypeError / ValueError,
level Infinity -> OverflowError, kills a string -> TypeError on ``k-d``,
health a non-numeric string -> ValueError). core/tft_worker.py catches that as
"read error" and publishes NOTHING for the poll, so one drifted field silenced
TFT coaching for the whole game (S144-T-2924).

A non-finite or negative gameTime reached ``game_time_s`` as is, and a level
outside the tactician range 1-11 (or a bool) was taken as a KNOWN level
(S144-T-2925).

``RoundClock.note_start`` given a NaN start advanced one round on EVERY later
call, valid starts included (every comparison with NaN is False, so the
"same rewrite" and "rewind" guards never fired again), and
``_observed_round_start`` passed a NaN ``game_length_s`` through
(S144-T-2926).
"""
from __future__ import annotations

import copy
import math
import threading

import pytest

from tft import tft_data, tft_standalone
from tft import tft_state_reader as tsr

NAN = float("nan")
INF = float("inf")

# Synthetic ids only (RM-906).
_VALID = {
    "activePlayer": {"summonerName": "Player One", "level": 6},
    "allPlayers": [
        {"summonerName": "Player One", "health": 61, "isDead": False,
         "scores": {"kills": 2, "deaths": 1}, "items": []},
        {"summonerName": "Player Two", "isDead": False},
        {"summonerName": "Player Three", "isDead": True},
    ],
    "gameData": {"gameMode": "TFT", "gameTime": 300.0, "mapTerrain": "Default",
                 "mapName": "Map22", "mapNumber": 22, "queueId": 1090},
}


def _reader() -> tsr.TftStateReader:
    """Return a reader without its OCR thread (the test_tft_stage_clock_load_s136 shape)."""
    rdr = object.__new__(tsr.TftStateReader)
    rdr._my_name = ""
    rdr._last_level = 1
    rdr._confirmed_stage = 1
    rdr._confirmed_round = 1
    rdr._ocr_cache = {}
    rdr._ocr_lock = threading.Lock()
    return rdr


def _read(raw: dict) -> dict | None:
    """Return read() of a reader whose fetch serves ``raw``."""
    rdr = _reader()
    rdr._fetch = lambda: raw
    return rdr.read()


def _mut(section: str, key: str | None, value: object) -> dict:
    """Return the valid envelope with one field replaced (key None: the section)."""
    raw = copy.deepcopy(_VALID)
    if key is None:
        raw[section] = value
    elif section == "me":
        raw["allPlayers"][0][key] = value
    else:
        raw[section][key] = value
    return raw


def test_valid_envelope_is_characterized() -> None:
    st = _read(copy.deepcopy(_VALID))
    assert st is not None
    assert st["game_time_s"] == 300.0
    assert st["level"] == 6
    assert st["level_known"] is True
    assert st["health"] == 61
    # S144-R-90: kills - deaths is no streak; with no observed round start it is unknown.
    assert (st["kills"], st["deaths"]) == (2, 1)
    assert (st["streak"], st["streak_known"]) == (0, False)
    assert (st["alive_others"], st["dead_others"], st["total_players"]) == (1, 1, 3)
    assert st["variant"] == "standard"
    assert tsr.TftStateReader.to_tft_snapshot(st) is not None


def test_numeric_strings_still_read() -> None:
    raw = _mut("gameData", "gameTime", "123.5")
    raw["allPlayers"][0]["health"] = "40"
    st = _read(raw)
    assert st["game_time_s"] == 123.5
    assert st["health"] == 40


@pytest.mark.parametrize(("section", "key", "value"), [
    ("gameData", None, None),
    ("gameData", None, ["TFT"]),
    ("gameData", None, "TFT"),
    ("gameData", "gameMode", None),
    ("gameData", "gameMode", 5),
])
def test_unreadable_game_data_is_no_game(section: str, key: str | None, value: object) -> None:
    assert _read(_mut(section, key, value)) is None


@pytest.mark.parametrize("value", [None, "abc", NAN, INF, -INF, -5, True, [1], {}])
def test_bad_game_time_reads_zero(value: object) -> None:
    st = _read(_mut("gameData", "gameTime", value))
    assert st is not None
    assert st["game_time_s"] == 0.0
    assert tsr.TftStateReader.to_tft_snapshot(st) is not None


@pytest.mark.parametrize("value", [None, "x", NAN, INF, True, False, 0, 12, 42, -3, 6.5, [6]])
def test_bad_level_is_unknown(value: object) -> None:
    st = _read(_mut("activePlayer", "level", value))
    assert st is not None
    assert st["level"] == 1
    assert st["level_known"] is False
    assert tsr.TftStateReader.to_tft_snapshot(st) is not None


def test_every_level_with_roll_odds_is_known() -> None:
    levels = {lv for n in (17, 18) for lv in tft_data.tier_odds_for_set(n)}
    assert max(levels) == 11
    for lv in sorted(levels):
        st = _read(_mut("activePlayer", "level", lv))
        assert (st["level"], st["level_known"]) == (lv, True)


@pytest.mark.parametrize("value", [None, [], "me", 3])
def test_bad_active_player_is_no_level(value: object) -> None:
    st = _read(_mut("activePlayer", None, value))
    assert st is not None
    assert st["level_known"] is False
    assert tsr.TftStateReader.to_tft_snapshot(st) is not None


@pytest.mark.parametrize(("key", "value"), [
    ("scores", None), ("scores", [2, 1]), ("scores", "2/1"),
])
def test_bad_scores_count_zero(key: str, value: object) -> None:
    st = _read(_mut("me", key, value))
    assert (st["kills"], st["deaths"], st["streak"]) == (0, 0, 0)
    assert tsr.TftStateReader.to_tft_snapshot(st) is not None


@pytest.mark.parametrize("value", ["two", NAN, INF, True, None, [2]])
def test_bad_kill_count_is_zero(value: object) -> None:
    raw = copy.deepcopy(_VALID)
    raw["allPlayers"][0]["scores"]["kills"] = value
    st = _read(raw)
    assert st["kills"] == 0
    assert st["deaths"] == 1
    assert tsr.TftStateReader.to_tft_snapshot(st) is not None


@pytest.mark.parametrize("value", ["abc", NAN, INF, True, [61], {"hp": 61}])
def test_bad_health_falls_back(value: object) -> None:
    st = _read(_mut("me", "health", value))
    assert st is not None
    assert st["health"] is None  # the OCR fallback, silent here
    assert tsr.TftStateReader.to_tft_snapshot(st) is not None


@pytest.mark.parametrize(("key", "value"), [
    ("mapTerrain", 7), ("mapName", ["Map22"]), ("mapTerrain", None),
])
def test_bad_map_strings_read_standard(key: str, value: object) -> None:
    st = _read(_mut("gameData", key, value))
    assert st is not None
    assert st["variant"] == "standard"


_JUNK = [None, True, NAN, INF, -1, 10**400, 7, 6.5, "", "x", "\u00b2", [], [None], [7], {},
         {"displayName": 7}, [{"displayName": 7}], [{"name": ["x"]}]]


def _paths(node: object, prefix: tuple = ()) -> list[tuple]:
    """Return the path of every value inside a JSON document."""
    pairs = (node.items() if isinstance(node, dict)
             else enumerate(node) if isinstance(node, list) else ())
    out = []
    for key, child in pairs:
        out.append((*prefix, key))
        out += _paths(child, (*prefix, key))
    return out


@pytest.mark.parametrize("path", _paths(_VALID), ids=str)
def test_no_single_junk_field_raises(path: tuple) -> None:
    for junk in _JUNK:
        raw = copy.deepcopy(_VALID)
        node = raw
        for key in path[:-1]:
            node = node[key]
        node[path[-1]] = junk
        st = _read(raw)
        if st is not None:
            assert tsr.TftStateReader.to_tft_snapshot(st) is not None, junk


def test_readable_items_survive_an_unreadable_one() -> None:
    items = ["Sword", {"displayName": "Bow"}, {"name": "Rod"}, {"displayName": 7}, 7, None]
    st = _read(_mut("me", "items", items))
    assert st["items"] == ["Sword", "Bow", "Rod"]
    assert st["items_str"] == "Sword, Bow, Rod"


def test_cleaning_never_mutates_the_fetched_envelope() -> None:
    raw = _mut("gameData", "gameTime", NAN)
    raw["allPlayers"][0]["scores"]["kills"] = "two"
    before = repr(raw)
    _read(raw)
    assert repr(raw) == before


@pytest.mark.parametrize("bad", [NAN, INF, -INF, "abc", None])
def test_round_clock_ignores_a_non_finite_start(bad: object) -> None:
    table = tsr._TIME_TO_ROUND_SET18
    clk = tsr.RoundClock()
    # a fast game: three observed starts put the clock ahead of the time table,
    # so a reset that falls back to the table cannot pass for "ignored"
    for start in (600.0, 620.0, 640.0):
        clk.note_start("g1", start, table)
    placed = clk.round_at(640.0, table)
    assert placed != tsr.RoundClock().round_at(640.0, table)
    clk.note_start("g1", bad, table)
    assert clk.round_at(640.0, table) == placed
    for _ in range(5):  # the same rewrite read again on later polls
        clk.note_start("g1", 640.0, table)
    assert clk.round_at(640.0, table) == placed


def test_observed_round_start_rejects_non_finite_length() -> None:
    for bad in (NAN, INF):
        raw = {"rc_source": tft_standalone.SOURCE_TAG,
               "rc_standalone": {"eog": True, "game_length_s": bad, "game_id": "g1"},
               "allPlayers": []}
        assert tsr._observed_round_start(raw) is None
    raw["rc_standalone"]["game_length_s"] = 640.0
    assert tsr._observed_round_start(raw) == ("g1", 640.0, ())
    assert not math.isnan(tsr._observed_round_start(raw)[1])
