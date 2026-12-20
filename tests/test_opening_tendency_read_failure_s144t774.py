"""s144 true-audit cycle 774: one bad cell or a failed read is not "no games".

- S144-T-3077: one TEXT cell that is not valid UTF-8, even a teammate's,
  failed the whole read, so every player in the request read as having no
  games. It now costs only its own row.
- S144-T-3078: a read SQLite could not do (busy, interrupted, corrupt)
  returned the same answer as a player with no games. It now reads None,
  which /api/scouting already documents as "that computation failed".
- S144-T-3079: a puuid holding a lone surrogate cannot be bound by sqlite3,
  and the UnicodeEncodeError cost every other player their metrics.

All data is SYNTHETIC (no real Riot ids or payloads).
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from core import opening_tendency as ot
from dashboard import routes_scouting as rt

A = "puuid-synthetic-a"
B = "puuid-synthetic-b"
MATE = "puuid-synthetic-mate"
GAMES = 4
_BAD_TEXT = "CAST(x'ff41' AS TEXT)"


@pytest.fixture(autouse=True)
def _fresh_cache():
    ot._reset_cache_for_tests()
    yield
    ot._reset_cache_for_tests()


@pytest.fixture
def db(tmp_path: Path) -> Path:
    """A and B each have GAMES jungle games of their own, with a laner."""
    path = tmp_path / "rewind_history.db"
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE matches (match_id TEXT PRIMARY KEY, queue_id INTEGER,
            map_id INTEGER, has_timeline INTEGER, game_creation_ts INTEGER);
        CREATE TABLE participants (match_id TEXT, participant_id INTEGER,
            team_id INTEGER, puuid TEXT, team_position TEXT,
            summoner1_id INTEGER, summoner2_id INTEGER);
        CREATE TABLE timeline_frames (match_id TEXT, timestamp_ms INTEGER,
            participant_id INTEGER, pos_x INTEGER, pos_y INTEGER);
        CREATE TABLE timeline_events (match_id TEXT, timestamp_ms INTEGER,
            event_type TEXT, killer_id INTEGER, assisting_ids_json TEXT,
            kill_pos_x INTEGER, kill_pos_y INTEGER);
    """)
    for owner in (A, B):
        for i in range(GAMES):
            mid = f"{owner}-{i}"
            conn.execute("INSERT INTO matches VALUES (?, 420, 11, 1, ?)",
                         (mid, i))
            for pid, puuid, pos, spell in ((2, owner, "JUNGLE", 11),
                                           (3, MATE, "MIDDLE", 14)):
                conn.execute(
                    "INSERT INTO participants VALUES (?, ?, 100, ?, ?, 4, ?)",
                    (mid, pid, puuid, pos, spell))
                conn.execute(
                    "INSERT INTO timeline_frames VALUES (?, 60011, ?, ?, ?)",
                    (mid, pid, 3800, 7900))
            conn.execute(
                "INSERT INTO timeline_events VALUES "
                "(?, 200000, 'CHAMPION_KILL', 3, '[2]', 11000, 1500)", (mid,))
    conn.commit()
    conn.close()
    return path


def _sql(db: Path, statement: str) -> None:
    conn = sqlite3.connect(db)
    changed = conn.execute(statement).rowcount
    conn.commit()
    conn.close()
    assert changed == 1


def _fail_for(monkeypatch, victim: str) -> None:
    """SQLite itself interrupts the read of ``victim`` only."""
    real = ot.load_games

    def load(conn, puuids, *args, **kwargs):
        if victim not in puuids:
            return real(conn, puuids, *args, **kwargs)
        conn.set_progress_handler(lambda: 1, 1)
        try:
            return real(conn, puuids, *args, **kwargs)
        finally:
            conn.set_progress_handler(None, 0)

    monkeypatch.setattr(ot, "load_games", load)


# --- S144-T-3077: a cell that is not valid UTF-8 ------------------------------

@pytest.mark.parametrize("column", ["puuid", "team_position"])
def test_bad_text_in_a_teammate_row_costs_no_player_anything(db, column):
    clean = ot.opening_tendencies([A, B], db_path=db)
    assert clean[A]["games"] == clean[B]["games"] == GAMES
    ot._reset_cache_for_tests()
    _sql(db, f"UPDATE participants SET {column} = {_BAD_TEXT} "
             f"WHERE match_id = '{A}-0' AND participant_id = 3")
    assert ot.opening_tendencies([A, B], db_path=db) == clean


def test_bad_text_in_assists_costs_only_that_kill(db):
    _sql(db, f"UPDATE timeline_events SET assisting_ids_json = {_BAD_TEXT} "
             f"WHERE match_id = '{A}-0'")
    out = ot.opening_tendencies([A, B], db_path=db)
    assert out[A]["games"] == GAMES
    assert out[A]["first_gank_lane"]["rates"] == {"bot": 0.667, "none": 0.333}
    assert out[B]["first_gank_lane"]["rates"] == {"bot": 0.833}


def test_bad_text_in_a_frame_position_costs_only_that_game(db):
    _sql(db, f"UPDATE timeline_frames SET pos_x = {_BAD_TEXT} "
             f"WHERE match_id = '{A}-0' AND participant_id = 2")
    out = ot.opening_tendencies([A, B], db_path=db)
    assert (out[A]["games"], out[B]["games"]) == (GAMES - 1, GAMES)


# --- S144-T-3078: a failed read is not an empty sample ------------------------

def test_failed_read_is_none_and_keeps_the_player_already_read(
        db, monkeypatch):
    _fail_for(monkeypatch, B)
    out = ot.opening_tendencies([A, B], db_path=db)
    assert out[A]["games"] == GAMES
    assert out[B] is None


def test_failed_read_is_retried_on_the_next_poll(db, monkeypatch):
    with monkeypatch.context() as patch:
        _fail_for(patch, B)
        assert ot.opening_tendencies([B], db_path=db) == {B: None}
    assert ot.opening_tendencies([B], db_path=db)[B]["games"] == GAMES


def test_file_that_is_not_a_database_is_none(tmp_path):
    path = tmp_path / "rewind_history.db"
    path.write_bytes(b"not a database " * 100)
    assert ot.opening_tendencies([A, B], db_path=path) == {A: None, B: None}


def test_player_without_games_and_absent_db_stay_empty_samples(db, tmp_path):
    for path in (db, tmp_path / "absent.db"):
        out = ot.opening_tendencies(["puuid-synthetic-none"], db_path=path)
        assert out["puuid-synthetic-none"] == ot.aggregate([])


def test_route_row_is_null_for_the_failed_player_only(db, monkeypatch):
    monkeypatch.setattr(ot, "_REWIND_DB", db)
    _fail_for(monkeypatch, B)
    players = [{"puuid": A}, {"puuid": B}]
    rt._attach_opening(players, [A, B])
    assert players[0]["opening"]["games"] == GAMES
    assert json.dumps(players[1]["opening"]) == "null"


# --- S144-T-3079: a puuid sqlite cannot bind ----------------------------------

def test_lone_surrogate_puuid_has_no_games_and_costs_nobody(db):
    out = ot.opening_tendencies([A, "\ud800", B], db_path=db)
    assert out["\ud800"] == ot.aggregate([])
    assert out[A]["games"] == out[B]["games"] == GAMES
