"""True-audit of tft/tft_standalone.py, the live source of a standalone TFT match.

Six weaknesses, one section each. The log lines are TEMPLATED from the shapes
measured on the client's own TFT.log (ids, addresses and keys replaced); the
order is the measured one: Matchmaking, the IN_PROGRESS push, the remote
Browse, InGame, Bootstrap?closed, EndOfGame*, Frontend.
"""
from __future__ import annotations

import json
import logging
import os
import time
from typing import TYPE_CHECKING

import pytest

from tft import tft_standalone as ts

if TYPE_CHECKING:
    from pathlib import Path

GAME_1, GAME_2 = 1000000911, 1000000912
SID = 2000000000000077
IDLE = {"phase": "None"}
LOGGER = "rc.tft.standalone"

HEADER = "Log file open, 11/08/26 19:58:51\n"
MATCHMAKING = "TFT: Entering LobbyState[ETFTLobbyState::Matchmaking]"
REMOTE = 'LogGlobalStatus: UEngine::Browse Started Browse: "192.0.2.50:7377/Mode"'
IN_GAME = "TFT: Entering LobbyState[ETFTLobbyState::InGame]"
GAME_OVER = [
    'LogGlobalStatus: UEngine::Browse Started Browse: "/Mode_Bootstrap/B?closed"',
    "TFT: Entering LobbyState[ETFTLobbyState::EndOfGameSummary]",
    "TFT: Entering LobbyState[ETFTLobbyState::Frontend]",
]


def _push(game_id: int) -> str:
    body = {"id": game_id, "gameState": "IN_PROGRESS",
            "playerCredentials": {"gameId": game_id, "playerId": SID}}
    return "payload '" + json.dumps(body, separators=(",", ":")) + "'"


MATCH_1 = [MATCHMAKING, _push(GAME_1), REMOTE, IN_GAME]


def _player(**kw: object) -> dict:
    return {"isInteractable": True, "playerId": SID, "health": 61,
            "ffaStanding": 2, "boardPieces": [], **kw}


def _eog(game_id: int = GAME_1, **kw: object) -> dict:
    return {"gameId": game_id, "gameMode": "TFT", "queueId": 1090,
            "statsBlock": {"gameLengthSeconds": 650, "players": [_player(**kw)]}}


class _Logs:
    def __init__(self, root: Path) -> None:
        self.eog = root / "TFTEoGStats.json"
        self.log = root / "TFT.log"

    def write(self, lines: list) -> None:
        self.log.write_bytes((HEADER + "\n".join(lines) + "\n").encode("ascii"))

    def append(self, lines: list) -> None:
        with self.log.open("ab") as fh:
            fh.write(("\n".join(lines) + "\n").encode("ascii"))

    def write_eog(self, doc: dict) -> None:
        self.eog.write_text(json.dumps(doc), encoding="utf-8")


@pytest.fixture(autouse=True)
def _clear_caches() -> object:
    ts._reset_caches_for_tests()
    yield
    ts._reset_caches_for_tests()


@pytest.fixture
def logs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _Logs:
    out = _Logs(tmp_path)
    monkeypatch.setattr(ts, "eog_stats_path", lambda: out.eog)
    return out


def _state() -> dict:
    return ts.client_log_state(force=True)


# -- 1. a finished game's id never names the next match -------------------------

def test_new_match_without_its_push_does_not_keep_the_last_game_id(logs):
    """Game 1 ended, game 2 was joined, and its IN_PROGRESS push never reached
    the log: game 1's id stood, so game 1's file was served as the live one."""
    logs.write([*MATCH_1, *GAME_OVER, MATCHMAKING, REMOTE, IN_GAME])
    logs.write_eog(_eog(GAME_1))
    st = _state()
    assert st["verdict"] is True
    assert (st["game_id"], st["summoner_id"]) == ("", None)
    rs = ts.synth_allgamedata(lcu=IDLE, running=True)["rc_standalone"]
    assert rs["eog"] is False
    assert rs["local"] == {}


def test_new_match_with_its_push_is_named_by_it(logs):
    logs.write([*MATCH_1, *GAME_OVER, MATCHMAKING, _push(GAME_2), REMOTE, IN_GAME])
    st = _state()
    assert (st["game_id"], st["summoner_id"]) == (str(GAME_2), SID)


def test_ended_game_stays_named_for_the_postgame_capture(logs):
    """lcu_postgame_collector reads the ended game's id after the match, even
    when the player has already queued again."""
    logs.write(MATCH_1 + GAME_OVER)
    assert _state()["game_id"] == str(GAME_1)
    logs.append([MATCHMAKING])
    st = _state()
    assert st["verdict"] is False
    assert (st["game_id"], st["summoner_id"]) == (str(GAME_1), SID)


def test_reconnect_to_the_same_game_keeps_its_id(logs):
    """No Matchmaking between the two joins: the same game."""
    logs.write([*MATCH_1, GAME_OVER[0], REMOTE])
    st = _state()
    assert st["verdict"] is True
    assert st["game_id"] == str(GAME_1)


# -- 2. one failed open does not end the match ------------------------------------

class _Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def monotonic(self) -> float:
        return self.t

    @staticmethod
    def time() -> float:
        return time.time()


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> _Clock:
    c = _Clock()
    monkeypatch.setattr(ts, "time", c)
    return c


def _refuse(_path: object) -> object:
    raise PermissionError(13, "sharing violation")


def test_a_refused_open_keeps_the_verdict_and_the_offset(logs, clock, monkeypatch):
    """A scanner holding TFT.log for one poll threw the whole state away: with
    League idle the live match read as over, and the log was re-read from 0."""
    logs.write(MATCH_1)
    assert ts.lcu_tft_verdict(IDLE) is True
    offset = ts._client_log["offset"]
    with monkeypatch.context() as m:
        m.setattr(ts, "_open_client_log", _refuse)
        clock.t += 1.0
        assert ts.lcu_tft_verdict(IDLE) is True
        assert ts._client_log["offset"] == offset
    logs.append(GAME_OVER)
    clock.t += 1.0
    assert _state()["verdict"] is False


def test_a_log_refused_for_long_cannot_vouch_for_a_match(logs, clock, monkeypatch):
    logs.write(MATCH_1)
    assert _state()["verdict"] is True
    monkeypatch.setattr(ts, "_open_client_log", _refuse)
    clock.t += ts.CLIENT_LOG_HOLD_S + 1.0
    st = _state()
    assert st["verdict"] is None
    assert st["caught_up"] is False


def test_a_removed_log_is_dropped_at_once(logs, clock):
    logs.write(MATCH_1)
    assert _state()["verdict"] is True
    logs.log.unlink()
    clock.t += 1.0
    st = _state()
    assert st["verdict"] is None
    assert st["game_id"] == ""


def test_a_removed_log_directory_is_dropped_at_once(tmp_path, clock, monkeypatch):
    """Win32 says "path not found" (3) here, not "file not found" (2)."""
    root = tmp_path / "Logs"
    root.mkdir()
    inside = _Logs(root)
    monkeypatch.setattr(ts, "eog_stats_path", lambda: inside.eog)
    inside.write(MATCH_1)
    assert _state()["verdict"] is True
    inside.log.unlink()
    root.rmdir()
    clock.t += 1.0
    st = _state()
    assert (st["verdict"], st["game_id"]) == (None, "")


# -- 3. one unreadable set file does not cost the names for the process ---------

@pytest.fixture
def meta(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(ts._tft_set, "meta_dir", lambda root=None: tmp_path)
    for cache in (ts._UNIT_NAMES, ts._ITEM_NAMES):
        monkeypatch.setitem(cache, "map", None)
        monkeypatch.setitem(cache, "retry_at", None)
    monkeypatch.setattr(ts, "_ROSTER_NAMES", {})
    monkeypatch.setattr(ts, "_ROSTER_RETRY", {}, raising=False)
    return tmp_path


CDRAGON = {"units": [{"apiName": "DA_18_KhaZix", "name": "Kha'Zix"}],
           "items": [{"apiName": "DA_GuinsoosRageblade",
                      "name": "Guinsoo's Rageblade"}]}
ROSTER = {"champions_set17": ["Twisted Fate"]}

NAMES = [
    ("tft_set18_cdragon.json", CDRAGON, ts.clean_unit_name, "DA_18_KhaZix",
     "KhaZix", "Kha'Zix"),
    ("tft_set18_cdragon.json", CDRAGON, ts.clean_item_name,
     "DA_GuinsoosRageblade", "Guinsoos Rageblade", "Guinsoo's Rageblade"),
    ("tft_set17_meta.json", ROSTER, ts.clean_unit_name, "TFT17_TwistedFate",
     "TwistedFate", "Twisted Fate"),
]


@pytest.mark.parametrize(("fname", "doc", "clean", "raw", "split", "name"), NAMES)
def test_names_come_back_once_the_set_file_reads(
        meta, clock, fname, doc, clean, raw, split, name):
    """A set file torn at first use (a refresh in flight) cached an empty map
    until RC restarted."""
    path = meta / fname
    path.write_text('{"units": [', encoding="utf-8")
    assert clean(raw) == split
    path.write_text(json.dumps(doc), encoding="utf-8")
    assert clean(raw) == split, "the retry is throttled, not per call"
    clock.t += ts._NAMES_RETRY_S
    assert clean(raw) == name


@pytest.mark.parametrize(("fname", "doc", "clean", "raw", "split", "name"), NAMES)
def test_a_good_read_is_kept_for_the_process(
        meta, clock, fname, doc, clean, raw, split, name):
    path = meta / fname
    path.write_text(json.dumps(doc), encoding="utf-8")
    assert clean(raw) == name
    path.unlink()
    clock.t += ts._NAMES_RETRY_S * 10
    assert clean(raw) == name


# -- 4. a write time far in the future is not fresh -----------------------------

def test_future_stamped_files_are_not_fresh(logs):
    """A clock set back left the old file "fresh" until the clock caught up."""
    logs.write(MATCH_1)
    logs.write_eog(_eog())
    ahead = time.time() + 86400
    for p in (logs.log, logs.eog):
        os.utime(p, (ahead, ahead))
    assert ts.read_eog() is None
    assert _state()["verdict"] is None


def test_small_clock_skew_is_still_fresh(logs):
    logs.write(MATCH_1)
    logs.write_eog(_eog())
    ahead = time.time() + 5
    for p in (logs.log, logs.eog):
        os.utime(p, (ahead, ahead))
    assert ts.read_eog() is not None
    assert _state()["verdict"] is True


# -- 5. served board values stay inside the game's range ------------------------

@pytest.mark.parametrize(("health", "served"), [(0.5, 1), (0.0, 0), (61.9, 61), (1, 1)])
def test_an_alive_player_is_never_served_zero_hp(health, served):
    """0 HP means eliminated to every reader; 0.5 is alive by the one rule."""
    assert ts._status_hp(_player(health=health)) == served


@pytest.mark.parametrize(("star", "served"), [
    (1, 1), (3, 3), (4, 4), ("2", 2), (0, 1), (-1, 1), (99, 1), (10**400, 1),
    (None, 1), (True, 1)])
def test_star_level_outside_the_game_reads_one(star, served):
    rows = ts._board([{"championName": "DA_18_Yorick", "starLevel": star}])
    assert rows[0]["star"] == served


# -- 6. a live match lost to a fault is visible at the default log level --------

def _warnings(caplog: pytest.LogCaptureFixture) -> list:
    return [r.getMessage() for r in caplog.records
            if r.name == LOGGER and r.levelno == logging.WARNING]


def test_synth_fault_warns_once_per_window(caplog, clock, monkeypatch):
    caplog.set_level(logging.DEBUG, logger=LOGGER)

    def _boom(**_kw: object) -> None:
        raise KeyError("secret-name")
    monkeypatch.setattr(ts, "_synth_allgamedata", _boom)
    for _ in range(3):
        assert ts.synth_allgamedata(lcu=None) is None
    assert len(_warnings(caplog)) == 1
    assert "KeyError" in _warnings(caplog)[0]
    assert "secret-name" not in caplog.text
    clock.t += ts._FAULT_WARN_EVERY_S
    ts.synth_allgamedata(lcu=None)
    assert len(_warnings(caplog)) == 2


def test_process_probe_fault_warns_once_per_window(caplog, monkeypatch):
    caplog.set_level(logging.DEBUG, logger=LOGGER)

    def _boom() -> dict:
        raise OSError("process table")
    monkeypatch.setattr(ts, "_process_snapshot", _boom)
    for _ in range(3):
        ts._proc_cache["ts"] = -1e9
        assert ts.standalone_client_running() is False
    assert len(_warnings(caplog)) == 1
    assert "OSError" in _warnings(caplog)[0]
