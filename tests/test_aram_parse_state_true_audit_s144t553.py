"""s144 true-audit cycle 553: coaches/aram_coach.py _parse_state hardening.

_parse_state turns the foreign Live Client :2999 envelope into the ARAM
coach state. Any exception it raises is swallowed at debug level by the
BaseCoach poll loop, so one junk field silently drops the whole tick and
the ARAM coach goes stale. All ids are synthetic.

- S144-T-2187: a nameless active player adopted the first nameless
  allPlayers row ('' == '' and None == None), serving a stranger's scores,
  items and team to the coach.
- S144-T-2190: a wrong-typed container (activePlayer / gameData /
  championStats / allPlayers / scores / items / a name) raised out of the
  parse instead of reading as absent.
- S144-T-2191: a non-str championName (list / dict) raised TypeError
  (unhashable dict key) or leaked a non-str into the comp lists.
- S144-T-2192: hp_pct / mana_pct were unclamped (50000 percent when
  maxHealth read 0), a negative gameTime rendered "-1:59", and the kda
  string carried whatever junk the scores dict held.
"""

from __future__ import annotations

import pytest

from coaches.aram_coach import _parse_state


def _row(name, champ, team, **extra):
    row = {"summonerName": name, "championName": champ, "team": team}
    row.update(extra)
    return row


# -- S144-T-2187: nameless active player ------------------------------------


def test_nameless_active_player_does_not_adopt_nameless_row():
    raw = {
        "activePlayer": {"level": 3},
        "allPlayers": [
            {"championName": "Ezreal", "team": "CHAOS",
             "scores": {"kills": 9, "deaths": 0, "assists": 4},
             "items": [{"displayName": "Trinity Force"}]},
        ],
    }
    s = _parse_state(raw)
    assert s["kda"] == "0/0/0"
    assert s["items"] == []
    assert s["champion"] != "Ezreal"


def test_none_champion_does_not_match_none_champion_row():
    raw = {
        "activePlayer": {"summonerName": "PlayerA#T1"},
        "allPlayers": [
            {"summonerName": "PlayerB#T2", "team": "CHAOS",
             "scores": {"kills": 7}},
        ],
    }
    s = _parse_state(raw)
    assert s["kda"] == "0/0/0"


def test_named_active_player_still_matches_own_row():
    raw = {
        "activePlayer": {"summonerName": "PlayerA#T1", "level": 5},
        "allPlayers": [
            _row("PlayerB#T2", "Garen", "ORDER"),
            _row("PlayerA#T1", "Lux", "CHAOS",
                 scores={"kills": 2, "deaths": 1, "assists": 3},
                 items=[{"displayName": "Luden's Companion"}]),
            _row("PlayerC#T3", "Annie", "CHAOS"),
        ],
    }
    s = _parse_state(raw)
    assert s["champion"] == "Lux"
    assert s["my_team"] == "CHAOS"
    assert s["kda"] == "2/1/3"
    assert s["items"] == ["Luden's Companion"]
    assert s["ally_comp"] == ["Annie"]
    assert s["enemy_comp"] == ["Garen"]


def test_riot_id_game_name_fallback_still_matches():
    raw = {
        "activePlayer": {"riotIdGameName": "PlayerA"},
        "allPlayers": [_row("PlayerA#T1", "Lux", "CHAOS",
                            scores={"kills": 1})],
    }
    s = _parse_state(raw)
    assert s["champion"] == "Lux"
    assert s["my_team"] == "CHAOS"


# -- S144-T-2190: wrong-typed containers read as absent -----------------------


@pytest.mark.parametrize("raw", [
    {"activePlayer": None},
    {"activePlayer": ["x"]},
    {"gameData": None},
    {"gameData": "ARAM"},
    {"activePlayer": {"championStats": ["hp"]}},
    {"activePlayer": {"summonerName": 12345}},
    {"activePlayer": {"summonerName": ["a"]}},
    {"allPlayers": 7},
    {"allPlayers": {"a": 1}},
    {"activePlayer": {"summonerName": "PlayerA"},
     "allPlayers": [{"summonerName": 99, "championName": "Lux"}]},
    {"activePlayer": {"summonerName": "PlayerA"},
     "allPlayers": [_row("PlayerA", "Lux", "ORDER", scores=["k"])]},
    {"activePlayer": {"summonerName": "PlayerA"},
     "allPlayers": [_row("PlayerA", "Lux", "ORDER", items=5)]},
    {"allPlayers": [_row("PlayerB", "Garen", "CHAOS", items=5)]},
])
def test_wrong_typed_payload_parses(raw):
    s = _parse_state(raw)
    assert isinstance(s, dict)
    assert isinstance(s["champion"], str)
    assert isinstance(s["game_mode"], str)
    assert isinstance(s["kda"], str)
    assert isinstance(s["my_team"], str)
    assert all(isinstance(n, str) for n in s["enemy_comp"])
    assert all(isinstance(n, str) for n in s["ally_comp"])


def test_non_dict_raw_reads_as_empty():
    for raw in (None, [], "x", 5):
        s = _parse_state(raw)
        assert s["kda"] == "0/0/0"
        assert s["items"] == []


def test_non_str_game_mode_reads_as_aram():
    s = _parse_state({"gameData": {"gameMode": ["KIWI"]}})
    assert s["game_mode"] == "ARAM"
    s = _parse_state({"gameData": {"gameMode": "KIWI"}})
    assert s["game_mode"] == "KIWI"


def test_non_str_team_reads_as_unknown():
    raw = {
        "activePlayer": {"summonerName": "PlayerA"},
        "allPlayers": [_row("PlayerA", "Lux", ["CHAOS"])],
    }
    s = _parse_state(raw)
    # S144-T-3318: an unknown side is "", no longer a guessed ORDER.
    assert s["my_team"] == ""


# -- S144-T-2191: non-str championName ----------------------------------------


@pytest.mark.parametrize("bad", [["Garen"], {"n": 1}, 7, None])
def test_non_str_enemy_champion_reads_as_unknown(bad):
    raw = {
        "activePlayer": {"summonerName": "PlayerA"},
        "allPlayers": [
            _row("PlayerA", "Lux", "ORDER"),
            _row("PlayerB", bad, "CHAOS",
                 items=[{"displayName": "Sunfire Aegis"}], isDead=True),
        ],
    }
    s = _parse_state(raw)
    assert s["enemy_comp"] == ["?"]
    assert s["dead_enemies"] == ["?"]
    assert s["enemies"][0]["name"] == "?"
    assert s["enemy_items"] == "?: Sunfire Aegis"


def test_non_str_own_champion_reads_as_unknown():
    s = _parse_state({"activePlayer": {"championName": None}})
    assert s["champion"] == "Unknown"
    s = _parse_state({"activePlayer": {"championName": ["Lux"]}})
    assert s["champion"] == "Unknown"


def test_non_str_item_display_name_dropped():
    raw = {
        "activePlayer": {"summonerName": "PlayerA"},
        "allPlayers": [
            _row("PlayerA", "Lux", "ORDER",
                 items=[{"displayName": ["x"]}, {"displayName": "Rabadon's Deathcap"}]),
            _row("PlayerB", "Garen", "CHAOS",
                 items=[{"displayName": {"a": 1}}, {"displayName": "Sunfire Aegis"}]),
        ],
    }
    s = _parse_state(raw)
    assert s["items"] == ["Rabadon's Deathcap"]
    assert s["enemy_items"] == "Garen: Sunfire Aegis"


# -- S144-T-2192: clamps ---------------------------------------------------------


def test_hp_and_mana_pct_clamped():
    raw = {"activePlayer": {"championStats": {
        "currentHealth": 500, "maxHealth": 0,
        "resourceValue": -40, "resourceMax": 100}}}
    s = _parse_state(raw)
    assert s["hp_pct"] == 100
    assert s["mana_pct"] == 0
    raw = {"activePlayer": {"championStats": {
        "currentHealth": 2500, "maxHealth": 1000,
        "resourceValue": 30, "resourceMax": 100}}}
    s = _parse_state(raw)
    assert s["hp_pct"] == 100
    assert s["mana_pct"] == 30
    # raw numerics stay as read (R5 self-HP seam derives its own percent)
    assert s["hp"] == 2500
    assert s["hp_max"] == 1000


def test_negative_game_time_reads_as_zero():
    s = _parse_state({"gameData": {"gameTime": -1.0}})
    assert s["game_time"] == "0:00"
    assert s["game_seconds"] == 0.0


def test_junk_scores_render_as_counts():
    raw = {
        "activePlayer": {"summonerName": "PlayerA"},
        "allPlayers": [_row("PlayerA", "Lux", "ORDER", scores={
            "kills": "x" * 500, "deaths": float("nan"), "assists": 4.9})],
    }
    s = _parse_state(raw)
    assert s["kda"] == "0/0/4"
    raw["allPlayers"][0]["scores"] = {"kills": True, "deaths": -3, "assists": 2}
    s = _parse_state(raw)
    assert s["kda"] == "0/0/2"
