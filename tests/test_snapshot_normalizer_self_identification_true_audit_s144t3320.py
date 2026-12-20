# arch: regression - snapshot_normalizer finds the operator by full Riot ID and never guesses a side | section=vision | frozen=no
"""S144-T-3320..3322 - who the operator is, and on which side.

Two players can share a game name under different tags. The normalizer
compared names with the tag removed and took the first row, so a twin listed
earlier supplied the champion, items and score, and a twin on the other side
swapped allies and enemies. With no row found at all the side was guessed as
ORDER. Both reach the SR and ARAM coach state through `_process_game`.
"""

import json

import pytest

from app._state_authority import StateAuthority
from game_reader.snapshot_normalizer import _NormalizerMixin


class _Host(_NormalizerMixin):
    def __init__(self):
        self._enemy_last_seen: dict = {}
        self._enemy_death_time: dict = {}

    def _try_lcu_game_id(self):
        return None

    def _get(self, url):
        raise RuntimeError("subresource not available in this test")


def _player(champ, name, tag, team, **over):
    row = {"championName": champ, "riotIdGameName": name, "riotIdTagLine": tag,
           "riotId": f"{name}#{tag}", "summonerName": f"{name}#{tag}",
           "team": team, "level": 9, "isDead": False, "items": [],
           "scores": {"creepScore": 50, "kills": 1, "deaths": 2, "assists": 3},
           "position": {"x": 0.0, "z": 0.0}}
    row.update(over)
    return row


def _active(name="Me", tag="NA1", **over):
    row = {"riotIdGameName": name, "riotIdTagLine": tag,
           "riotId": f"{name}#{tag}", "summonerName": f"{name}#{tag}",
           "level": 9, "currentGold": 500, "championStats": {}}
    row.update(over)
    return row


_BARE = {"riotIdTagLine": "", "riotId": "", "summonerName": "Me"}


def _state(players, active=None, host=None, events=(), mode="CLASSIC"):
    return (host or _Host())._process_game({
        "activePlayer": _active() if active is None else active,
        "gameData": {"gameMode": mode, "gameTime": 600.0, "mapNumber": 11},
        "allPlayers": players,
        "events": {"Events": list(events)},
    })


def _twin_first(me_team="ORDER", twin_team="CHAOS"):
    return [
        _player("Zed", "Me", "EUW", twin_team,
                items=[{"displayName": "Eclipse"}]),
        _player("Ahri", "Me", "NA1", me_team,
                items=[{"displayName": "Malignance"}],
                scores={"creepScore": 120, "kills": 7, "deaths": 0, "assists": 4}),
        _player("Sona", "Ally", "NA1", me_team),
        _player("Lux", "Foe", "NA1", "CHAOS" if me_team == "ORDER" else "ORDER"),
    ]


# -- S144-T-3320: a game-name twin -------------------------------------------

@pytest.mark.parametrize("me_team", ["ORDER", "CHAOS"])
def test_full_riot_id_beats_an_earlier_game_name_twin(me_team):
    other = "CHAOS" if me_team == "ORDER" else "ORDER"
    st = _state(_twin_first(me_team, other))
    assert st["champion"] == "Ahri"
    assert st["items"] == ["Malignance"]
    assert (st["kda"], st["cs"]) == ("7/0/4", 120)
    assert st["ally_comp"] == ["Sona"]
    assert st["enemy_comp"] == ["Zed", "Lux"]
    assert "operator_found" not in st


@pytest.mark.parametrize("keep", ["riotId", "summonerName", "parts",
                                  "riotIdPlusTagLine"])
def test_each_full_id_form_identifies_the_operator(keep):
    full = {"riotId": "", "summonerName": "", "riotIdTagLine": ""}
    if keep == "parts":
        full["riotIdTagLine"] = "na1"
    else:
        full[keep] = "me#NA1 "
    st = _state(_twin_first(), _active(**full))
    assert st["champion"] == "Ahri"


def test_the_only_game_name_match_with_another_tag_is_not_the_operator():
    """A partial payload without the operator's own row holds only the twin."""
    st = _state([_player("Zed", "Me", "EUW", "CHAOS"),
                 _player("Lux", "Foe", "NA1", "CHAOS")])
    assert st["operator_found"] is False
    assert st["champion"] == "Unknown"
    assert st["items"] == []


def test_the_champion_does_not_bring_back_a_ruled_out_twin():
    st = _state([_player("Ahri", "Me", "EUW", "CHAOS"),
                 _player("Zed", "Foe", "NA1", "ORDER")],
                _active(championName="Ahri"))
    assert st["operator_found"] is False
    assert st["ally_comp"] == st["enemy_comp"] == []


def test_a_bare_game_name_still_matches_one_row():
    st = _state([_player("Lux", "Foe", "NA1", "ORDER"),
                 _player("Ahri", "Me", "NA1", "CHAOS")], _active(**_BARE))
    assert st["champion"] == "Ahri"
    assert st["enemy_comp"] == ["Lux"]


def test_a_tag_on_the_active_side_only_still_matches_one_row():
    row = _player("Ahri", "Me", "NA1", "CHAOS", riotId="", riotIdTagLine="",
                  summonerName="Me")
    assert _state([row])["champion"] == "Ahri"


def test_a_bare_name_shared_by_two_rows_claims_neither():
    st = _state(_twin_first(), _active(**_BARE))
    assert st["operator_found"] is False
    assert st["champion"] == "Unknown"
    assert st["items"] == []
    assert st["ally_comp"] == st["enemy_comp"] == []


def test_twins_on_one_side_still_tell_the_side():
    st = _state(_twin_first("CHAOS", "CHAOS"), _active(**_BARE))
    assert st["operator_found"] is False
    assert st["enemy_comp"] == ["Lux"]


@pytest.mark.parametrize("hint", [{"championName": "Ahri"}, {"level": 11}])
def test_champion_or_level_settles_a_shared_bare_name(hint):
    players = _twin_first()
    players[1]["level"] = 11
    active = _active(**{**_BARE, "level": 11, **hint})
    st = _state(players, active)
    assert st["champion"] == "Ahri"
    assert "operator_found" not in st


def test_the_champion_settles_a_shared_name_at_equal_levels():
    st = _state(_twin_first(), _active(**_BARE, championName="Ahri"))
    assert st["champion"] == "Ahri"
    assert st["enemy_comp"] == ["Zed", "Lux"]


def test_a_level_nobody_has_still_leaves_the_side_they_agree_on():
    st = _state(_twin_first("CHAOS", "CHAOS"), _active(**{**_BARE, "level": 3}))
    assert st["operator_found"] is False
    assert st["enemy_comp"] == ["Lux"]


def test_the_level_outside_the_shared_name_is_never_used():
    """The level narrows the candidates; a lone level match is not one."""
    st = _state([_player("Lux", "Foe", "NA1", "CHAOS", level=11)],
                _active(level=11))
    assert st["operator_found"] is False


def test_blank_names_do_not_match_each_other():
    blank = {"riotIdGameName": "", "riotIdTagLine": "", "riotId": "#",
             "summonerName": ""}
    st = _state([_player("Zed", "x", "x", "CHAOS", **blank)], _active(**blank))
    assert st["operator_found"] is False


# -- S144-T-3321: an unknown side is not ORDER --------------------------------

def _no_operator():
    return [_player("Zed", "A", "NA1", "CHAOS", isDead=True),
            _player("Vi", "B", "NA1", "CHAOS", isDead=True),
            _player("Lux", "C", "NA1", "ORDER", scores={"kills": 9})]


def test_unknown_side_lists_nobody_and_claims_nothing():
    st = _state(_no_operator())
    for key in ("ally_comp", "enemy_comp", "ally_details", "enemy_details",
                "dead_enemies", "alive_enemies"):
        assert st[key] == [], key
    assert st["dead_count"] == st["ally_kills_total"] == st["enemy_kills_total"] == 0
    assert st["ally_status_str"] == "unknown"
    assert st["my_tower_hp"] == st["enemy_tower_hp"] == "unknown"
    assert st["map_derived"] == "Teams unknown"
    assert st["risk_derived"] == "Threats unknown"


def test_unknown_side_leaves_the_win_estimate_alone():
    with_rows = StateAuthority.calc_win_pct(_state(_no_operator()))
    assert with_rows == StateAuthority.calc_win_pct(_state([]))


def test_unknown_side_does_not_track_allies_as_enemies():
    host = _Host()
    _state(_no_operator(), host=host)
    assert host._enemy_last_seen == {}
    assert host._enemy_death_time == {}


@pytest.mark.parametrize("team", [None, "", 100, ["ORDER"]])
def test_an_operator_row_without_a_side_is_found_but_takes_none(team):
    rows = [_player("Ahri", "Me", "NA1", team, position={"x": 3000.0, "z": 3000.0}),
            _player("Lux", "C", "NA1", "ORDER"), _player("Vi", "D", "NA1", "")]
    st = _state(rows)
    assert st["champion"] == "Ahri"
    assert "operator_found" not in st
    assert st["ally_comp"] == st["enemy_comp"] == []
    assert st["position_note"] == st["camp_hint"] == ""


def test_an_unknown_side_gets_no_camp_hint():
    at_raptors = {"x": 9050.0, "z": 3700.0}
    assert "Raptors" in _Host()._camp_hint(at_raptors, "ORDER", 600.0, {})
    assert _Host()._camp_hint(at_raptors, "", 600.0, {}) == ""


def test_a_row_without_a_side_is_not_an_enemy():
    rows = [_player("Ahri", "Me", "NA1", "ORDER"),
            _player("Lux", "C", "NA1", ""), _player("Zed", "D", "NA1", "CHAOS")]
    assert _state(rows)["enemy_comp"] == ["Zed"]


def test_a_known_side_still_reports_the_map_and_towers():
    st = _state([_player("Ahri", "Me", "NA1", "CHAOS"),
                 _player("Lux", "C", "NA1", "ORDER")],
                events=[{"EventName": "TurretKilled", "EventTime": 5.0,
                         "TurretKilled": "Turret_T1_C_05_A"}])
    assert st["map_derived"] == "Kills even (1 vs 1)\nEnemies: 1/5 alive"
    assert st["risk_derived"] == "No major threats detected"
    ours, theirs = st["my_tower_hp"].split("/"), st["enemy_tower_hp"].split("/")
    assert int(ours[0]) == int(theirs[0]) + 1


# -- S144-T-3322: one bad row, and One for All -------------------------------

def test_one_for_all_allies_keep_their_status():
    st = _state([_player("Ahri", "Me", "NA1", "ORDER"),
                 _player("Ahri", "A", "NA1", "ORDER"),
                 _player("Lux", "C", "NA1", "CHAOS")])
    assert st["ally_status_str"] == "Ahri 1/2/3"


def test_one_for_all_support_is_seen_nearby():
    here = {"x": 10800.0, "z": 3000.0}
    rows = [_player("Ahri", "Me", "NA1", "ORDER", position=here),
            _player("Ahri", "A", "NA1", "ORDER", position=here)]
    assert "Support not nearby" not in _state(rows)["position_note"]
    assert "Support not nearby" in _state(rows[:1])["position_note"]


_BAD = [None, 7, "x", ["x"], {"x": 1}]


@pytest.mark.parametrize("bad", _BAD)
@pytest.mark.parametrize("field", ["championName", "scores", "team", "position",
                                   "items", "summonerSpells", "level"])
@pytest.mark.parametrize("who", [0, 1, 2])
def test_one_bad_row_field_never_loses_the_tick(field, bad, who):
    rows = [_player("Ahri", "Me", "NA1", "ORDER"),
            _player("Sona", "A", "NA1", "ORDER", isDead=field == "level"),
            _player("Lux", "C", "NA1", "CHAOS", isDead=True)]
    rows[who][field] = bad
    json.dumps(_state(rows))


@pytest.mark.parametrize("pos", [{"x": "a", "z": 1.0}, {"x": 1.0, "z": None},
                                 {"x": float("nan"), "z": 1.0}, {"x": "5", "z": "6"}])
def test_a_junk_position_reads_as_not_seen(pos):
    host = _Host()
    st = _state([_player("Ahri", "Me", "NA1", "ORDER", position=pos),
                 _player("Lux", "C", "NA1", "CHAOS", position=pos)], host=host)
    assert host._enemy_last_seen == {}
    assert st["walk_time_drake"] is None


def test_a_junk_item_name_is_skipped():
    rows = [_player("Ahri", "Me", "NA1", "ORDER",
                    items=[{"displayName": 5}, {"displayName": "Malignance"}])]
    assert _state(rows)["items"] == ["Malignance"]


def test_the_payload_is_not_changed():
    rows = [_player("Ahri", "Me", "NA1", 5, scores=None)]
    before = json.dumps(rows)
    _state(rows)
    assert json.dumps(rows) == before
