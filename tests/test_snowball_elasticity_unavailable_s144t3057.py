"""s144 true-audit cycle 768: the snowball curve and an unreadable db.

- S144-T-3061 core: a history db that exists but cannot be opened or read was
              reported as ok: true with zero games, the same as no db at all.
              One checkpoint whose query failed read as "no games" there.
- S144-T-3062 route: that false "no games" was sent as a 200 and cached for
              5 minutes, so it outlived the fault.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from core import snowball_elasticity as se
from dashboard import routes_snowball_elasticity as rse
from tests._tracked_db import tracked_db

_JUNK = b"this is not a sqlite file, padded out" * 40
_DOWN_OPEN = {"ok": False, "source": "unavailable", "error": "open"}
_DOWN_QUERY = {"ok": False, "source": "unavailable", "error": "query"}


class _Harness:
    path = "/api/snowball-elasticity"

    def __init__(self) -> None:
        self.sends: list[tuple[int, dict]] = []

    def _send(self, status: int, body: bytes, _content_type: str) -> None:
        self.sends.append((status, json.loads(body)))


@pytest.fixture(autouse=True)
def _fresh_cache():
    rse._reset_caches()
    yield
    rse._reset_caches()


@pytest.fixture
def db(tmp_path: Path, monkeypatch) -> Path:
    path = tmp_path / "rewind_history.db"
    monkeypatch.setattr(se, "_REWIND_DB", path)
    return path


def _fill(path, games: int) -> None:
    """``games`` won SR matches, each 3000 gold ahead at 10 and 20 minutes."""
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE matches (match_id TEXT, map_id INTEGER, "
                 "has_timeline INTEGER, tracked_team_id INTEGER, "
                 "tracked_win INTEGER)")
    conn.execute("CREATE TABLE participants (match_id TEXT, "
                 "participant_id INTEGER, team_id INTEGER)")
    conn.execute("CREATE TABLE timeline_frames (match_id TEXT, "
                 "timestamp_ms INTEGER, participant_id INTEGER, "
                 "total_gold INTEGER)")
    for i in range(games):
        mid = f"g{i}"
        conn.execute("INSERT INTO matches VALUES (?, 11, 1, 100, 1)", (mid,))
        conn.executemany("INSERT INTO participants VALUES (?, ?, ?)",
                         [(mid, 1, 100), (mid, 6, 200)])
        conn.executemany("INSERT INTO timeline_frames VALUES (?, ?, ?, ?)",
                         [(mid, ts, pid, gold) for ts in (600_000, 1_200_000)
                          for pid, gold in ((1, 6000), (6, 3000))])
    conn.commit()
    conn.close()


def _counts(out: dict) -> list[int]:
    return [cp["n"] for cp in out["checkpoints"]]


def _ask() -> tuple[int, dict]:
    h = _Harness()
    rse._serve_snowball_elasticity(h)
    assert len(h.sends) == 1, "exactly one response per request"
    return h.sends[0]


# --- core ---------------------------------------------------------------

def test_a_file_that_is_not_a_db_is_unavailable(db):
    db.write_bytes(_JUNK)
    assert se.compute_snowball_elasticity() == _DOWN_QUERY


def test_a_db_that_cannot_be_opened_is_unavailable(db):
    db.mkdir()  # exists, and sqlite cannot open a directory
    assert se.compute_snowball_elasticity() == _DOWN_OPEN


def test_a_path_that_cannot_be_resolved_is_unavailable(monkeypatch):
    class _BadPath:
        def exists(self):
            return True

        def resolve(self):
            raise OSError(1, "device gone")

    monkeypatch.setattr(se, "_REWIND_DB", _BadPath())
    assert se.compute_snowball_elasticity() == _DOWN_OPEN


def test_a_missing_timeline_table_is_unavailable(db):
    _fill(db, 6)
    conn = sqlite3.connect(db)
    conn.execute("DROP TABLE timeline_frames")
    conn.commit()
    conn.close()
    assert se.compute_snowball_elasticity() == _DOWN_QUERY


def test_a_failure_at_the_second_checkpoint_is_not_a_half_answer(
        db, monkeypatch):
    _fill(db, 6)
    real = se._open_ro

    class _FailsLate:
        def __init__(self, conn):
            self._conn = conn
            self.closed = False

        def execute(self, sql, params=()):
            if 1_200_000 - se.CHECKPOINT_TOLERANCE_MS in params:
                raise sqlite3.OperationalError("disk I/O error")
            return self._conn.execute(sql, params)

        def close(self):
            self.closed = True
            self._conn.close()

    opened = []

    def late():
        opened.append(_FailsLate(real()))
        return opened[-1]

    monkeypatch.setattr(se, "_open_ro", late)
    assert se.compute_snowball_elasticity() == _DOWN_QUERY
    assert [c.closed for c in opened] == [True]


def test_a_locked_db_is_unavailable_and_then_reads_again(db, monkeypatch):
    _fill(db, 6)
    real = se._open_ro

    def impatient():
        conn = real()
        conn.execute("PRAGMA busy_timeout = 0")
        return conn

    monkeypatch.setattr(se, "_open_ro", impatient)
    writer = sqlite3.connect(db, isolation_level=None)
    writer.execute("BEGIN EXCLUSIVE")
    try:
        assert se.compute_snowball_elasticity() == _DOWN_QUERY
    finally:
        writer.execute("ROLLBACK")
        writer.close()
    assert _counts(se.compute_snowball_elasticity()) == [6, 6]


def test_an_injected_conn_that_fails_is_unavailable_and_stays_open():
    conn = tracked_db()
    assert se.compute_snowball_elasticity(conn=conn) == _DOWN_QUERY
    assert conn.execute("SELECT 1").fetchone() == (1,)
    conn.close()


def test_an_absent_or_empty_db_is_still_an_ok_answer(db):
    absent = se.compute_snowball_elasticity()
    _fill(db, 0)
    assert se.compute_snowball_elasticity() == absent
    assert absent["ok"] is True
    assert _counts(absent) == [0, 0]
    assert all(len(cp["buckets"]) == len(se.DEFAULT_BUCKETS)
               for cp in absent["checkpoints"])


def test_the_own_handle_is_closed_when_the_query_fails(db):
    db.write_bytes(_JUNK)
    se.compute_snowball_elasticity()
    db.unlink()  # Windows refuses this while a handle is open
    assert not db.exists()


# --- route --------------------------------------------------------------

def test_an_unreadable_db_is_a_503_then_recovers(db):
    db.write_bytes(_JUNK)
    status, body = _ask()
    assert status == 503
    assert body.pop("elapsed_ms") >= 0
    assert body == {**_DOWN_QUERY, "cached": False}
    assert rse._CACHE == {}

    db.unlink()
    _fill(db, 6)
    status, body = _ask()
    assert (status, _counts(body), body["cached"]) == (200, [6, 6], False)
    status, body = _ask()
    assert (status, _counts(body), body["cached"]) == (200, [6, 6], True)


def test_an_absent_db_is_still_a_200(db):
    status, body = _ask()
    assert (status, body["ok"], _counts(body)) == (200, True, [0, 0])


@pytest.mark.parametrize("ok", [None, 0, 1, "true", "missing"])
def test_only_ok_true_is_an_answer(monkeypatch, ok):
    payload = {"ok": ok, "checkpoints": []}
    if ok == "missing":
        del payload["ok"]
    monkeypatch.setattr(rse.snowball_elasticity, "compute_snowball_elasticity",
                        lambda: dict(payload))
    assert _ask()[0] == 503
    assert rse._CACHE == {}
