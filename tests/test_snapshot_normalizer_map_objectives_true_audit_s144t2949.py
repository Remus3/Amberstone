# arch: regression - snapshot_normalizer gives no drake / Baron on maps without them | section=vision | frozen=no
"""S144-T-2949 - epic objectives exist on Summoner's Rift only.

An ARAM game (map 12) at 400 s used to read "Drake UP / Baron in 13:20", with
timers to match and a walk time to both pits. The text reached the "objective"
field and the win estimate counted the drake. The map number decides, so URF
and One for All, which are played on map 11, keep their objectives.
"""

import math

import pytest

from app._state_authority import StateAuthority
from game_reader.snapshot_normalizer import _is_sr_geometry, _NormalizerMixin

_NO_CLOCK = {"dragon": None, "baron": None}


class _Host(_NormalizerMixin):
    def __init__(self):
        self._enemy_last_seen: dict = {}
        self._enemy_death_time: dict = {}

    def _try_lcu_game_id(self):
        return None

    def _get(self, url):
        raise RuntimeError("subresource not available in this test")


def _state(mode, map_number, game_time=400.0, events=(), host=None):
    def player(champ, name, team):
        return {"championName": champ, "riotIdGameName": name, "team": team,
                "level": 9, "isDead": False, "scores": {}, "items": [],
                "position": {"x": 5000.0, "z": 5000.0}}

    game_data = {"gameMode": mode, "gameTime": game_time}
    if map_number is not None:
        game_data["mapNumber"] = map_number
    return (host or _Host())._process_game({
        "activePlayer": {"level": 9, "riotIdGameName": "Me",
                         "championName": "Ahri", "championStats": {}},
        "gameData": game_data,
        "allPlayers": [player("Ahri", "Me", "ORDER"),
                       player("Zed", "En", "CHAOS")],
        "events": {"Events": list(events)},
    })


_OFF_RIFT = [("ARAM", 12), ("KIWI", 12), ("CHERRY", 30), ("NEXUSBLITZ", 21)]


@pytest.mark.parametrize(("mode", "map_number"), _OFF_RIFT)
@pytest.mark.parametrize("game_time", [0.0, 290.0, 400.0, 1500.0])
def test_no_epic_objective_off_the_rift(mode, map_number, game_time):
    st = _state(mode, map_number, game_time)
    assert st["objectives"] == ""
    assert st["obj_timers_dict"] == _NO_CLOCK
    assert st["walk_time_drake"] is None
    assert st["walk_time_baron"] is None


@pytest.mark.parametrize("mode", ["ARAM", "KIWI", "CHERRY"])
def test_mode_decides_when_there_is_no_map_number(mode):
    st = _state(mode, None)
    assert st["objectives"] == ""
    assert st["obj_timers_dict"] == _NO_CLOCK


@pytest.mark.parametrize("mode", ["CLASSIC", "URF", "ARURF", "ONEFORALL"])
@pytest.mark.parametrize("map_number", [11, None])
def test_the_rift_keeps_its_objectives_in_every_mode(mode, map_number):
    st = _state(mode, map_number)
    assert st["objectives"].splitlines() == ["Drake UP", "Baron in 13:20"]
    assert st["obj_timers_dict"] == {"dragon": 0, "baron": 800}
    assert isinstance(st["walk_time_drake"], int)
    assert isinstance(st["walk_time_baron"], int)


def test_win_estimate_has_no_drake_bonus_on_aram():
    st = _state("ARAM", 12)
    assert (StateAuthority.calc_win_pct(st)
            == StateAuthority.calc_win_pct({**st, "objectives": ""}))


def test_structures_are_still_counted_off_the_rift():
    events = [
        {"EventName": "TurretKilled", "EventTime": 300.0,
         "TurretKilled": "Turret_T2_C_05_A"},
        {"EventName": "InhibKilled", "EventTime": 350.0},
        {"EventName": "FirstBloodKill", "EventTime": 60.0},
    ]
    host = _Host()
    st = _state("ARAM", 12, events=events, host=host)
    assert host._chaos_towers_down == 1
    assert host._inhib_kill_count == 1
    assert st["first_blood"] is True


@pytest.mark.parametrize("junk", [math.nan, math.inf, -math.inf, 0, -1, True,
                                  "12", 10 ** 400])
def test_a_junk_map_number_falls_back_to_the_mode(junk):
    assert _is_sr_geometry(junk, "CLASSIC") is True
    assert _is_sr_geometry(junk, "ARAM") is False
    assert _state("CLASSIC", junk)["obj_timers_dict"] == {"dragon": 0, "baron": 800}


def test_the_map_number_outranks_the_mode():
    assert _is_sr_geometry(12, "CLASSIC") is False
    assert _is_sr_geometry(11, "ARAM") is True
    assert _is_sr_geometry(11.0, "URF") is True


def test_one_reader_follows_the_map_from_game_to_game():
    host = _Host()
    assert _state("ARAM", 12, host=host)["objectives"] == ""
    assert _state("CLASSIC", 11, host=host)["objectives"].startswith("Drake UP")
    assert _state("CHERRY", 30, host=host)["objectives"] == ""
