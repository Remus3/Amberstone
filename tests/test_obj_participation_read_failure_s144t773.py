"""s144 true-audit cycle 773: a failed read is not "no objectives".

- S144-T-3074: compute_obj_participation returned 0.0 when SQLite could not
  read the db (busy, interrupted, I/O, corrupt), so /api/post-game-rubric
  graded the game with that axis at zero and cached the grade for 5 minutes.
  It now raises sqlite3.Error, which the route already answers with a 503
  that is never cached.
- S144-T-3075: the same kind of failure on the query that reads
  challenges_json was taken for "this schema has no such column", and the
  six-column retry scored the game without heralds, grubs and turrets.
- S144-T-3076: one challenges_json or teammate puuid that is not valid UTF-8
  failed the whole team query; it now costs only its own cell.

The schema fail-soft contract (a missing table or column reads as 0.0 or as
the six-column model) is characterized here and unchanged.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from core.obj_participation import (
    _is_read_failure,
    compute_obj_participation,
)
from dashboard import routes_post_game_rubric as rt
from tests._tracked_db import tracked_db

_COLS = (
    "dragon_kills", "baron_kills", "objectives_stolen",
    "objectives_stolen_assists", "first_tower_kill", "first_tower_assist",
)
# SELF: 1 dragon + 2 heralds = 3. MATE: 1 dragon = 1. Share 3/4; the
# six-column model would say 1/2.
_FULL = 0.75
_SIX_COLUMN = 0.5


class _Conn(sqlite3.Connection):
    """SQLite itself interrupts every statement containing ``fail_on``."""

    fail_on: str | None = None
    fail_once = False

    def execute(self, sql, *args):
        if self.fail_on is None or self.fail_on not in sql:
            return super().execute(sql, *args)
        if self.fail_once:
            self.fail_on = None
        self.set_progress_handler(lambda: 1, 1)
        try:
            return super().execute(sql, *args)
        finally:
            self.set_progress_handler(None, 0)


def _fill(path: Path, *, challenges_column: bool = True) -> None:
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE matches (match_id TEXT, "
                 "game_duration_s INTEGER)")
    conn.execute("INSERT INTO matches VALUES ('M1', 1800)")
    conn.execute(
        "CREATE TABLE participants (match_id TEXT, team_id INTEGER, "
        "puuid TEXT, team_position TEXT, kills INTEGER, deaths INTEGER, "
        "assists INTEGER, total_minions_killed INTEGER, "
        "neutral_minions_killed INTEGER, vision_score INTEGER, "
        "total_damage_dealt_to_champs INTEGER, "
        + ", ".join(f"{c} INTEGER" for c in _COLS)
        + (", challenges_json TEXT)" if challenges_column else ")"))
    for puuid, heralds in (("SELF", 2), ("MATE", 0)):
        conn.execute(
            "INSERT INTO participants (match_id, team_id, puuid, "
            "team_position, kills, deaths, assists, total_minions_killed, "
            "neutral_minions_killed, vision_score, "
            "total_damage_dealt_to_champs, dragon_kills) "
            "VALUES ('M1', 100, ?, 'JUNGLE', 5, 3, 7, 20, 150, 25, 15000, 1)",
            (puuid,))
        if challenges_column:
            conn.execute(
                "UPDATE participants SET challenges_json = ? WHERE puuid = ?",
                (json.dumps({"riftHeraldTakedowns": heralds}), puuid))
    conn.commit()
    conn.close()


@pytest.fixture
def db(tmp_path: Path) -> Path:
    path = tmp_path / "rewind_history.db"
    _fill(path)
    return path


@pytest.fixture
def conn(db: Path):
    c = sqlite3.connect(db, timeout=0, factory=_Conn)
    yield c
    c.close()


def _share(c) -> float:
    return compute_obj_participation(c, "M1", "SELF")


def test_healthy_db_scores_the_full_model(conn):
    assert _share(conn) == _FULL


# ----- S144-T-3074: a read failure raises


@pytest.mark.parametrize("fail_on", ["SELECT team_id", "dragon_kills"])
def test_an_interrupted_read_raises(conn, fail_on):
    conn.fail_on = fail_on
    with pytest.raises(sqlite3.OperationalError, match="interrupted"):
        _share(conn)
    conn.fail_on = None
    assert _share(conn) == _FULL


def test_a_locked_db_raises(db, conn):
    writer = sqlite3.connect(db, isolation_level=None)
    try:
        writer.execute("BEGIN EXCLUSIVE")
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            _share(conn)
        writer.execute("ROLLBACK")
    finally:
        writer.close()
    assert _share(conn) == _FULL


def test_a_file_that_is_not_a_database_raises(tmp_path):
    path = tmp_path / "junk.db"
    path.write_bytes(b"this is not a sqlite file, padded out" * 40)
    c = sqlite3.connect(path)
    try:
        with pytest.raises(sqlite3.DatabaseError):
            _share(c)
    finally:
        c.close()


# ----- S144-T-3075: only a missing column selects the six-column model


def test_one_failed_wide_read_never_downgrades_the_model(conn):
    conn.fail_on = "challenges_json"
    conn.fail_once = True
    with pytest.raises(sqlite3.OperationalError, match="interrupted"):
        _share(conn)


def test_schema_without_challenges_json_uses_six_columns(tmp_path):
    path = tmp_path / "legacy.db"
    _fill(path, challenges_column=False)
    c = sqlite3.connect(path)
    try:
        assert _share(c) == _SIX_COLUMN
    finally:
        c.close()


def test_schema_without_the_table_is_zero():
    c = tracked_db()
    try:
        assert _share(c) == 0.0
    finally:
        c.close()


def test_closed_connection_carries_no_sqlite_code_and_is_zero():
    c = tracked_db()
    c.close()
    assert _share(c) == 0.0


@pytest.mark.parametrize(("code", "failed"), [
    (sqlite3.SQLITE_ERROR, False),
    (sqlite3.SQLITE_ERROR_MISSING_COLLSEQ, False),
    (sqlite3.SQLITE_BUSY, True),
    (sqlite3.SQLITE_BUSY_SNAPSHOT, True),
    (sqlite3.SQLITE_IOERR_READ, True),
    (sqlite3.SQLITE_CORRUPT, True),
])
def test_an_extended_code_is_judged_by_its_primary_code(code, failed):
    exc = sqlite3.OperationalError("x")
    exc.sqlite_errorcode = code
    assert _is_read_failure(exc) is failed


# ----- S144-T-3076: undecodable text costs its own cell only


def test_undecodable_teammate_blob_keeps_the_operator_heralds(conn):
    conn.execute("UPDATE participants SET challenges_json = "
                 "CAST(X'7BFF7D' AS TEXT) WHERE puuid = 'MATE'")
    assert _share(conn) == _FULL


def test_undecodable_teammate_puuid_keeps_the_game(conn):
    conn.execute("UPDATE participants SET puuid = CAST(X'FFFE' AS TEXT) "
                 "WHERE puuid = 'MATE'")
    assert _share(conn) == _FULL


def test_null_teammate_puuid_is_not_the_operator(conn):
    conn.execute("UPDATE participants SET puuid = NULL WHERE puuid = 'MATE'")
    assert _share(conn) == _FULL


# ----- the live consumer


class _H:
    path = "/api/post-game-rubric?match_id=M1"

    def __init__(self) -> None:
        self.sends: list[tuple[int, dict]] = []

    def _send(self, status, body, _ctype, cache_control=None) -> None:
        self.sends.append((status, json.loads(body)))


def _get() -> tuple[int, dict]:
    h = _H()
    rt._serve_post_game_rubric(h)
    assert len(h.sends) == 1
    return h.sends[0]


def test_route_answers_503_and_regrades_on_the_next_request(db, monkeypatch):
    real_connect = sqlite3.connect
    fail_on: list[str | None] = ["dragon_kills"]

    def connect(*args, **kwargs):
        c = real_connect(*args, factory=_Conn, **kwargs)
        c.fail_on = fail_on[0]
        return c

    monkeypatch.setattr(rt, "_REWIND_DB", db)
    monkeypatch.setattr(rt, "_load_operator_puuid", lambda: ("SELF", None))
    monkeypatch.setattr(rt, "_CACHE", type(rt._CACHE)())
    monkeypatch.setattr(rt.sqlite3, "connect", connect)

    assert _get() == (503, {"ok": False,
                            "error": "rewind_history.db unavailable"})
    fail_on[0] = None
    status, body = _get()
    assert (status, body["ok"], body["cached"]) == (200, True, False)
    assert body["components"]["obj_participation"] > 0
