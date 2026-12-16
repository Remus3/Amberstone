"""lcu/snapshot_shape.py - second true-audit pass (lane 8, s144 cycle 628).

``shape_snapshot`` shapes LCU bodies RC does not author into the snapshot
the LCU agent posts and the dashboard renders. The first pass (cycle 35,
tests/rc2_l3/test_snapshot_shape_malformed_l3.py) made three raise paths
degrade quietly. This pass measured four more defect classes on HEAD by
calling the real functions:

* S144-T-2574 - a non-finite or wrong-typed lobby / mastery field still
  raised out of ``shape_snapshot`` and cost the whole snapshot: ``int()``
  over ``queueId`` / ``maxLobbySize`` / ``championId`` caught TypeError and
  ValueError but not the OverflowError ``int(float("inf"))`` raises (the
  transports' ``json.loads`` accepts ``Infinity``), a non-dict
  ``gameConfig`` raised AttributeError and a non-list ``members`` int
  raised TypeError.
* S144-T-2575 - in-game and lobby fields were published unvalidated: a
  ``gameId`` of true / 1.5 / -5 / "abc" / a dict became ``game_id`` "True"
  / "1.5" / ... and was handed to the draft log; ``queue.id`` was copied
  raw (a str, a dict, a bool, Infinity); ``gameMode`` / ``mapId`` /
  ready-check fields were copied raw, so a non-finite float made the
  snapshot non-strict JSON.
* S144-T-2576 - the local summoner id was cached for the life of the
  process, so after an account switch (the client restarts, the agent
  process does not) the snapshot kept the old id and every lobby member
  read ``is_self`` false; the mastery cache was not keyed by summoner.
* S144-T-2577 - summoner ids were not bounded: a bool read as id 1, a
  negative id reached the request path, and a huge int raised out of the
  path f-string in ``_lookup_summoner_by_id``.

Characterization tests pin the real-shape behaviour that must not change.
All authored content here is 7-bit ASCII.
"""
from __future__ import annotations

import json

import pytest

from lcu import snapshot_shape as ss

_PHASE = "/lol-gameflow/v1/gameflow-phase"
_LOBBY = "/lol-lobby/v2/lobby"
_CURRENT = "/lol-summoner/v1/current-summoner"
_MASTERY = "/lol-champion-mastery/v1/local-player/champion-mastery"
_SESSION = "/lol-gameflow/v1/session"
_READY = "/lol-matchmaking/v1/ready-check"
_INF = json.loads("Infinity")
_NEG_INF = json.loads("-Infinity")
_NAN = json.loads("NaN")
_GAME_ID = 7_000_000_001
_SID_A = 111_111
_SID_B = 222_222


class _Lcu:
    """Request stub: path -> payload (a callable is called per request)."""

    def __init__(self, routes: dict) -> None:
        self.routes = routes
        self.calls: list[str] = []

    def __call__(self, method: str, path: str, body=None):
        self.calls.append(path)
        value = self.routes.get(path)
        if callable(value):
            value = value()
        return value, None


@pytest.fixture(autouse=True)
def recorded_ids(monkeypatch):
    ss._reset_mastery_cache_for_tests()
    ss._reset_summoner_lookup_cache_for_tests()
    noted: list = []
    monkeypatch.setattr(ss._draft_log, "note_game_id", noted.append)
    yield noted
    ss._reset_mastery_cache_for_tests()
    ss._reset_summoner_lookup_cache_for_tests()


def _strict_json(state: dict) -> None:
    json.dumps(state, allow_nan=False)


def _in_game(game_data, phase: str = "InProgress") -> _Lcu:
    return _Lcu({_PHASE: phase, _SESSION: {"gameData": game_data}})


# -- characterization (green at HEAD) ---------------------------------------


def test_char_real_lobby_shape_unchanged():
    lcu = _Lcu({
        _PHASE: "Lobby",
        _CURRENT: {"summonerId": _SID_A},
        _LOBBY: {
            "gameConfig": {"queueId": 420, "maxLobbySize": 2,
                           "gameMode": "CLASSIC", "mapId": 11},
            "members": [{"summonerId": _SID_A, "gameName": "Me",
                         "tagLine": "T1", "isLeader": True}],
        },
    })
    lobby = ss.shape_snapshot(lcu, {}, enrich=False)["lobby"]
    assert lobby["queue_id"] == 420
    assert lobby["queue_name"] == "Ranked Solo/Duo"
    assert lobby["max_party_size"] == 2
    assert lobby["game_mode"] == "CLASSIC"
    assert lobby["map_id"] == 11
    assert lobby["is_leader"] is True
    assert lobby["local_member"]["riot_id"] == "Me#T1"


def test_char_custom_lobby_queue_minus_one_kept():
    lcu = _Lcu({_PHASE: "Lobby", _LOBBY: {
        "gameConfig": {"queueId": -1, "isCustom": True}, "members": []}})
    lobby = ss.shape_snapshot(lcu, {}, enrich=False)["lobby"]
    assert lobby["queue_id"] == -1
    assert lobby["is_custom"] is True


def test_char_real_in_game_session(recorded_ids):
    lcu = _in_game({"gameId": _GAME_ID,
                    "queue": {"id": 1100, "gameMode": "TFT"}})
    out = ss.shape_snapshot(lcu, {})
    assert out["game_id"] == str(_GAME_ID)
    assert out["game_queue_id"] == 1100
    assert out["game_queue_mode"] == "TFT"
    assert recorded_ids == [str(_GAME_ID)]


def test_char_numeric_string_game_id_kept(recorded_ids):
    out = ss.shape_snapshot(_in_game({"gameId": "123456", "queue": {}}), {})
    assert out["game_id"] == "123456"
    assert recorded_ids == ["123456"]


def test_char_zero_game_id_not_stamped(recorded_ids):
    out = ss.shape_snapshot(_in_game({"gameId": 0, "queue": {}}), {})
    assert "game_id" not in out
    assert recorded_ids == []


def test_char_arena_probe_fires_on_int_queue():
    lcu = _in_game({"gameId": _GAME_ID, "queue": {"id": 1750}})
    lcu.routes["/lol-cherry-game-intra-event/v1/augments"] = {
        "available": [1]}
    assert ss.shape_snapshot(lcu, {})["cherry_augment_open"] is True


def test_char_real_ready_check_forwarded():
    lcu = _Lcu({_PHASE: "ReadyCheck", _READY: {
        "state": "InProgress", "playerResponse": "None", "timer": 3.5}})
    rc = ss.shape_snapshot(lcu, {}, enrich=False)["ready_check"]
    assert rc == {"state": "InProgress", "playerResponse": "None",
                  "timer": 3.5}


def test_char_summoner_id_cached_within_ttl():
    lcu = _Lcu({_CURRENT: {"summonerId": _SID_A}})
    assert ss._resolve_local_summoner_id(lcu) == _SID_A
    assert ss._resolve_local_summoner_id(lcu) == _SID_A
    assert lcu.calls == [_CURRENT]


def test_char_mastery_cached_within_ttl():
    lcu = _Lcu({_CURRENT: {"summonerId": _SID_A},
                _MASTERY: [{"championId": 1, "championLevel": 7}]})
    first = ss._maybe_refresh_mastery(lcu)
    second = ss._maybe_refresh_mastery(lcu)
    assert first == second
    assert first[1]["level"] == 7
    assert lcu.calls == [_CURRENT, _MASTERY]


def test_char_lookup_real_id_requests_path():
    lcu = _Lcu({})
    ss._lookup_summoner_by_id(lcu, _SID_A)
    ss._lookup_summoner_by_id(lcu, str(_SID_A))
    assert lcu.calls == [f"/lol-summoner/v1/summoners/{_SID_A}"]


# -- S144-T-2574: a bad field never raises out of shape_snapshot ------------


@pytest.mark.parametrize("gconf", [
    {"queueId": _INF}, {"queueId": _NEG_INF},
    {"maxLobbySize": _INF}, {"maxLobbySize": _NEG_INF},
])
def test_t2574_non_finite_lobby_int_does_not_raise(gconf):
    lcu = _Lcu({_PHASE: "Lobby", _LOBBY: {"gameConfig": gconf,
                                          "members": []}})
    lobby = ss.shape_snapshot(lcu, {}, enrich=False)["lobby"]
    assert lobby["queue_id"] == 0
    assert lobby["max_party_size"] == 0


@pytest.mark.parametrize("gconf", [[1], "x", 5, True])
def test_t2574_non_dict_game_config_does_not_raise(gconf):
    lcu = _Lcu({_PHASE: "Lobby", _LOBBY: {
        "gameConfig": gconf,
        "members": [{"summonerId": _SID_A, "gameName": "A", "tagLine": "B"}]}})
    lobby = ss.shape_snapshot(lcu, {}, enrich=False)["lobby"]
    assert lobby["queue_id"] == 0
    assert lobby["game_mode"] == ""
    assert lobby["party_size"] == 1


@pytest.mark.parametrize("members", [5, 1.5, True])
def test_t2574_non_iterable_members_does_not_raise(members):
    lcu = _Lcu({_PHASE: "Lobby", _LOBBY: {"gameConfig": {"queueId": 450},
                                          "members": members}})
    lobby = ss.shape_snapshot(lcu, {}, enrich=False)["lobby"]
    assert lobby["members"] == []
    assert lobby["queue_id"] == 450


@pytest.mark.parametrize("cid", [_INF, _NEG_INF])
def test_t2574_non_finite_champion_id_skips_only_that_row(cid):
    lcu = _Lcu({_CURRENT: {"summonerId": _SID_A},
                _MASTERY: [{"championId": cid},
                           {"championId": 1, "championLevel": 7}]})
    out = ss._maybe_refresh_mastery(lcu)
    assert out == {1: out[1]}
    assert out[1]["level"] == 7


# -- S144-T-2575: published in-game / lobby fields are typed ----------------


@pytest.mark.parametrize("gid", [
    True, False, 1.5, -5, "abc", {"a": 1}, [1], 1e30, "-5", "1_0",
    "\u0661\u0662", _INF, _NAN, 2**64, str(2**64),
])
def test_t2575_junk_game_id_not_stamped(gid, recorded_ids):
    out = ss.shape_snapshot(_in_game({"gameId": gid, "queue": {}}), {})
    assert "game_id" not in out
    assert recorded_ids == []
    _strict_json(out)


def test_t2575_over_long_digit_string_game_id_does_not_raise(recorded_ids):
    # int() of a str past the 4300-digit limit raises ValueError; the
    # digit-count cap refuses it first.
    out = ss.shape_snapshot(_in_game({"gameId": "9" * 5000, "queue": {}}), {})
    assert "game_id" not in out
    assert recorded_ids == []


@pytest.mark.parametrize(("qid", "want"), [
    ("1750", 1750), ({"a": 1}, 0), (True, 0), (1750.0, 1750),
    (_INF, 0), (_NAN, 0), (1.5, 0), (2**40, 0), (None, 0),
])
def test_t2575_queue_id_is_a_bounded_int(qid, want):
    lcu = _in_game({"gameId": _GAME_ID, "queue": {"id": qid}})
    out = ss.shape_snapshot(lcu, {})
    assert out["game_queue_id"] == want
    assert type(out["game_queue_id"]) is int
    _strict_json(out)


def test_t2575_string_arena_queue_fires_the_probe():
    lcu = _in_game({"gameId": _GAME_ID, "queue": {"id": "1750"}})
    lcu.routes["/lol-cherry-game-intra-event/v1/augments"] = {
        "available": [1]}
    assert ss.shape_snapshot(lcu, {})["cherry_augment_open"] is True


@pytest.mark.parametrize("mode", [{"x": 1}, 5, True, [1]])
def test_t2575_non_str_queue_mode_reads_empty(mode):
    lcu = _in_game({"gameId": _GAME_ID, "queue": {"id": 1, "gameMode": mode}})
    assert ss.shape_snapshot(lcu, {})["game_queue_mode"] == ""


@pytest.mark.parametrize(("gconf", "mode", "map_id"), [
    ({"gameMode": {"x": 1}, "mapId": "abc"}, "", 0),
    ({"gameMode": 5, "mapId": _INF}, "", 0),
    ({"gameMode": "ARAM", "mapId": "12"}, "ARAM", 12),
    ({"gameMode": "CHERRY", "mapId": True}, "CHERRY", 0),
])
def test_t2575_lobby_mode_and_map_typed(gconf, mode, map_id):
    lcu = _Lcu({_PHASE: "Lobby", _LOBBY: {"gameConfig": gconf,
                                          "members": []}})
    out = ss.shape_snapshot(lcu, {}, enrich=False)
    assert out["lobby"]["game_mode"] == mode
    assert out["lobby"]["map_id"] == map_id
    _strict_json(out)


@pytest.mark.parametrize("body", [
    {"state": {"x": 1}, "playerResponse": 5, "timer": _INF},
    {"state": None, "playerResponse": None, "timer": _NAN},
    {"state": "InProgress", "playerResponse": "None", "timer": True},
    {"state": "InProgress", "playerResponse": "None", "timer": "8"},
])
def test_t2575_ready_check_fields_typed(body):
    lcu = _Lcu({_PHASE: "ReadyCheck", _READY: body})
    out = ss.shape_snapshot(lcu, {}, enrich=False)
    rc = out["ready_check"]
    assert rc["state"] is None or isinstance(rc["state"], str)
    assert rc["playerResponse"] is None or isinstance(
        rc["playerResponse"], str)
    assert rc["timer"] is None
    _strict_json(out)


# -- S144-T-2576: an account switch is picked up ----------------------------


def test_t2576_summoner_id_refreshes_after_ttl(monkeypatch):
    clock = {"t": 1_000_000.0}
    monkeypatch.setattr(ss.time, "time", lambda: clock["t"])
    who = {"v": {"summonerId": _SID_A}}
    lcu = _Lcu({_CURRENT: lambda: who["v"]})
    assert ss._resolve_local_summoner_id(lcu) == _SID_A
    who["v"] = {"summonerId": _SID_B}
    clock["t"] += ss._SUMMONER_ID_TTL_S + 1
    assert ss._resolve_local_summoner_id(lcu) == _SID_B


def test_t2576_failed_refresh_keeps_last_id(monkeypatch):
    clock = {"t": 1_000_000.0}
    monkeypatch.setattr(ss.time, "time", lambda: clock["t"])
    who = {"v": {"summonerId": _SID_A}}
    lcu = _Lcu({_CURRENT: lambda: who["v"]})
    assert ss._resolve_local_summoner_id(lcu) == _SID_A
    who["v"] = None
    clock["t"] += ss._SUMMONER_ID_TTL_S + 1
    assert ss._resolve_local_summoner_id(lcu) == _SID_A


def test_t2576_snapshot_after_account_switch(monkeypatch):
    clock = {"t": 1_000_000.0}
    monkeypatch.setattr(ss.time, "time", lambda: clock["t"])
    who = {"v": {"summonerId": _SID_A}}
    lcu = _Lcu({
        _PHASE: "Lobby",
        _CURRENT: lambda: who["v"],
        _LOBBY: {"gameConfig": {}, "members": [
            {"summonerId": _SID_B, "gameName": "B", "tagLine": "T",
             "isLeader": True}]},
    })
    assert ss.shape_snapshot(lcu, {}, enrich=False)["summoner_id"] == _SID_A
    who["v"] = {"summonerId": _SID_B}
    clock["t"] += ss._SUMMONER_ID_TTL_S + 1
    out = ss.shape_snapshot(lcu, {}, enrich=False)
    assert out["summoner_id"] == _SID_B
    assert out["lobby"]["local_member"]["summoner_id"] == _SID_B
    assert out["lobby"]["is_leader"] is True


def test_t2576_mastery_refetched_for_a_new_summoner(monkeypatch):
    clock = {"t": 1_000_000.0}
    monkeypatch.setattr(ss.time, "time", lambda: clock["t"])
    who = {"v": {"summonerId": _SID_A}}
    rows = {"v": [{"championId": 1, "championLevel": 7}]}
    lcu = _Lcu({_CURRENT: lambda: who["v"], _MASTERY: lambda: rows["v"]})
    assert ss._maybe_refresh_mastery(lcu)[1]["level"] == 7
    who["v"] = {"summonerId": _SID_B}
    rows["v"] = [{"championId": 2, "championLevel": 3}]
    clock["t"] += ss._SUMMONER_ID_TTL_S + 1
    assert ss._SUMMONER_ID_TTL_S + 1 < ss.MASTERY_TTL_S
    out = ss._maybe_refresh_mastery(lcu)
    assert set(out) == {2}


def test_t2576_reset_clears_new_keys():
    ss._mastery_cache["summoner_id"] = _SID_A
    ss._mastery_cache["summoner_id_at"] = 5.0
    ss._mastery_cache["data_summoner_id"] = _SID_A
    ss._reset_mastery_cache_for_tests()
    assert ss._mastery_cache["summoner_id"] is None
    assert ss._mastery_cache["summoner_id_at"] == 0.0
    assert ss._mastery_cache["data_summoner_id"] is None


# -- S144-T-2577: summoner ids are bounded positive ints --------------------


@pytest.mark.parametrize("sid", [
    True, -7, 0, 2**63, pytest.param(10**5000, id="huge"), "1_0", "+5", "\u0661", 1.5, _INF, _NAN,
    b"42", {"a": 1},
])
def test_t2577_lookup_bad_id_sends_nothing(sid):
    lcu = _Lcu({})
    assert ss._lookup_summoner_by_id(lcu, sid) is None
    assert lcu.calls == []


@pytest.mark.parametrize("sid", [True, -5, 2**63, 1.5, "abc", _INF])
def test_t2577_resolver_refuses_bad_id(sid):
    lcu = _Lcu({_CURRENT: {"summonerId": sid}})
    assert ss._resolve_local_summoner_id(lcu) is None


@pytest.mark.parametrize("sid", [True, -5, 2**63])
def test_t2577_slim_member_bad_id_reads_zero(sid):
    out = ss._slim_lobby_member(_Lcu({}), {"summonerId": sid,
                                           "isLocalMember": True})
    assert out["summoner_id"] == 0
    assert out["is_self"] is True


def test_t2577_int64_id_accepted():
    big = 2**63 - 1
    lcu = _Lcu({_CURRENT: {"summonerId": big}})
    assert ss._resolve_local_summoner_id(lcu) == big
