# arch: s144 true-audit, second pass - core/ward_producer.py | section=tests | frozen=no
"""s144 lane 8 (true-audit) - `core/ward_producer.py`, second pass.

`tick_from_snapshot` runs on every relay snapshot and feeds /api/ward-heat.
Each defect below is reproduced through the real functions:

  E1  `player.get("items") or []` read a null, missing or non-list `items` as
      an EMPTY inventory, so one torn snapshot recorded a placement for every
      control ward the player still held.
  E2  The per-player state survived the end of a game. A next game with the
      same roster (a practice-tool restart, a custom rematch) has the same
      signature, so control wards held at the old game's end were recorded
      as placed in the new one, and the old game's wards stayed on the strip.
  E3  The operator's row was found by exact summonerName only. When one side
      carries the Riot tag and the other does not, nobody matched and the
      ORDER=ally fallback swapped the sides for a CHAOS operator.
  E4  A failed listener install returned False with no log line, and main.py
      ignores the return value.
"""
from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest

from core import liveclient_cache, ward_events, ward_producer


@pytest.fixture(autouse=True)
def _clean():
    ward_events.reset()
    ward_producer.reset()
    yield
    ward_events.reset()
    ward_producer.reset()


def _control(count):
    return {"itemID": 2055, "count": count, "slot": 0}


def _player(name="Alice", team="ORDER", items=(), **extra):
    return {"summonerName": name, "team": team, "position": "MIDDLE",
            "items": list(items), **extra}


def _snap(players, *, game_time=None, active=None, ts=100.0):
    data = {"allPlayers": players}
    if game_time is not None:
        data["gameData"] = {"gameTime": game_time}
    if active is not None:
        data["activePlayer"] = active
    return SimpleNamespace(data=data, ts=ts, no_game=False)


NO_GAME = SimpleNamespace(data=None, ts=0.0, no_game=True)
TRANSIENT = SimpleNamespace(data=None, ts=0.0, no_game=False)


def _feed(*snaps):
    return [ward_producer.tick_from_snapshot(s) for s in snaps]


# E1 - an unreadable inventory is unknown, never empty.

@pytest.mark.parametrize("bad", [None, "", 0, False, {}, "junk", 7])
def test_e1_unreadable_items_is_not_a_placement(bad):
    torn = _player()
    torn["items"] = bad
    assert _feed(_snap([_player(items=[_control(2)])]), _snap([torn]),
                 _snap([_player(items=[_control(2)])])) == [0, 0, 0]
    assert ward_events.buffer_size() == 0


def test_e1_missing_items_keeps_the_baseline():
    torn = _player()
    del torn["items"]
    # 2 -> unknown -> 1 is one real placement, seen when items come back.
    assert _feed(_snap([_player(items=[_control(2)])]), _snap([torn]),
                 _snap([_player(items=[_control(1)])])) == [0, 0, 1]


def test_e1_other_players_are_still_read_on_a_torn_tick():
    torn = _player("A")
    torn["items"] = None
    assert _feed(
        _snap([_player("A", items=[_control(1)]), _player("B", items=[_control(1)])]),
        _snap([torn, _player("B")])) == [0, 1]


def test_keep_empty_list_is_a_real_empty_inventory():
    assert _feed(_snap([_player(items=[_control(2)])]),
                 _snap([_player()])) == [0, 2]


# E2 - a game boundary drops the old game's state.

def test_e2_no_game_drops_the_baseline():
    assert _feed(_snap([_player(items=[_control(2)])]), NO_GAME,
                 _snap([_player()])) == [0, 0, 0]
    assert ward_events.buffer_size() == 0


def test_e2_game_clock_going_back_is_a_new_game():
    assert _feed(_snap([_player(items=[_control(2)])], game_time=900.0),
                 _snap([_player()], game_time=1.0)) == [0, 0]


@pytest.mark.parametrize("between", [[], [NO_GAME], [TRANSIENT]])
def test_e2_old_games_wards_leave_the_strip(between):
    _feed(_snap([_player(items=[_control(1)])], game_time=900.0),
          _snap([_player()], game_time=901.0))
    assert ward_events.buffer_size() == 1
    _feed(*between, _snap([_player()], game_time=1.0))
    assert ward_events.buffer_size() == 0


def test_e2_no_game_alone_keeps_the_recorded_wards():
    # A relay 404 can be a blip: recorded wards go only on a proven new game.
    _feed(_snap([_player(items=[_control(1)])], game_time=900.0),
          _snap([_player()], game_time=901.0), NO_GAME,
          _snap([_player()], game_time=903.0))
    assert ward_events.buffer_size() == 1


def test_keep_transient_failure_keeps_the_baseline():
    assert _feed(_snap([_player(items=[_control(2)])], game_time=900.0),
                 TRANSIENT,
                 _snap([_player(items=[_control(1)])], game_time=902.0)) == [0, 0, 1]


@pytest.mark.parametrize("clock", [899.0, 895.0, None, float("nan"), True, "1", -1.0])
def test_keep_jitter_or_junk_clock_is_not_a_new_game(clock):
    assert _feed(_snap([_player(items=[_control(2)])], game_time=900.0),
                 _snap([_player(items=[_control(1)])], game_time=clock)) == [0, 1]


def test_e2_junk_clock_does_not_hide_the_next_new_game():
    assert _feed(_snap([_player(items=[_control(2)])], game_time=900.0),
                 _snap([_player(items=[_control(2)])], game_time="junk"),
                 _snap([_player()], game_time=1.0)) == [0, 0, 0]


def test_e2_reset_forgets_the_clock():
    _feed(_snap([_player()], game_time=900.0))
    ward_producer.reset()
    ward_events.record_ward("ally", "mid", "control", ts=100.0)
    _feed(_snap([_player()], game_time=1.0))
    assert ward_events.buffer_size() == 1


# E3 - the operator is found with or without the Riot tag.

def _sides(active, me, foe):
    """Sides recorded for the operator's (CHAOS) and the foe's (ORDER) ward."""
    def players(n):
        return [_player(team="ORDER", items=[_control(n)], **foe),
                _player(team="CHAOS", items=[_control(n)], **me)]
    _feed(_snap(players(1), active=active), _snap(players(0), active=active))
    return [w["side"] for w in ward_events.recent_wards(now_s=100.0)]


@pytest.mark.parametrize(("active", "me", "foe"), [
    ({"summonerName": "Me#TAG"}, {"name": "Me"}, {"name": "Foe"}),
    ({"summonerName": "Me"}, {"name": "Me#TAG"}, {"name": "Foe#TAG"}),
    ({"riotId": "Me#TAG"}, {"name": "Me"}, {"name": "Foe"}),
    ({"riotIdGameName": "Me"}, {"name": "Me"}, {"name": "Foe"}),
    ({"summonerName": "Me"}, {"name": "Old", "riotIdGameName": "Me"}, {"name": "Foe"}),
    # riotId that matches nobody must not hide a summonerName that does.
    ({"riotId": "Gone#TAG", "summonerName": "Me"}, {"name": "Me"}, {"name": "Foe"}),
    # The same bare name on both teams: the full Riot id decides.
    ({"riotId": "Me#TAG", "summonerName": "Me"},
     {"name": "Me", "riotId": "Me#TAG"}, {"name": "Me", "riotId": "Me#OTHER"}),
    # Two different tags are two different players.
    ({"summonerName": "Me#TAG"}, {"name": "Me#TAG"}, {"name": "Me#OTHER"}),
])
def test_e3_chaos_operator_is_ally(active, me, foe):
    assert _sides(active, me, foe) == ["enemy", "ally"]


@pytest.mark.parametrize(("active", "me", "foe"), [
    ({"summonerName": "Me"}, {"name": "Me"}, {"name": "Me"}),          # ambiguous
    ({"summonerName": "Me#X"}, {"name": "Me#TAG"}, {"name": "Foe"}),   # other tag
    ({"summonerName": "#TAG"}, {"name": "#TAG2"}, {"name": "Foe"}),    # no name part
    ({"summonerName": 7, "riotId": None}, {"name": "Me"}, {"name": "Foe"}),
])
def test_keep_unresolved_operator_uses_the_order_fallback(active, me, foe):
    assert _sides(active, me, foe) == ["ally", "enemy"]


@pytest.mark.parametrize(("active", "rows"), [
    ("Me", [("Me", "ORDER"), ("Me", "CHAOS")]),              # ambiguous
    ("Me", [("Me#A", "ORDER"), ("Me#B", "CHAOS")]),          # ambiguous, loose
    ("#TAG", [("", "CHAOS")]),                               # no name part
    ("Me", [("Me", [])]), ("Me", [("Me", None)]), ("Me", [("Me", "")]),
])
def test_e3_unresolvable_operator_has_no_team(active, rows):
    players = [None, *(_player(n, team=t) for n, t in rows)]
    assert ward_producer._find_active_team(players, active) is None


# E4 - a failed install is visible.

def test_e4_failed_install_is_warned_and_retryable(monkeypatch, caplog):
    def boom(_fn):
        raise RuntimeError("secret detail")

    monkeypatch.setattr(ward_producer, "_LISTENER_INSTALLED", False)
    monkeypatch.setattr(liveclient_cache, "add_listener", boom)
    with caplog.at_level(logging.WARNING, logger="rc.ward_producer"):
        assert ward_producer.install_liveclient_listener() is False
    assert [r.levelname for r in caplog.records] == ["WARNING"]
    assert "RuntimeError" in caplog.text and "secret detail" not in caplog.text
    assert ward_producer._LISTENER_INSTALLED is False
