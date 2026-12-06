"""s181 C7: migration_rewind.migrate closes every connection it opened when a
later open_db() raises.

Before the fix the mode connections were opened in a dict comprehension BEFORE
the try block, so a failing second open_db() skipped the finally clause and
leaked the rewind connection plus the first mode connection (on Windows the
handle keeps the file undeletable while the exception lives).
"""
from __future__ import annotations

import sqlite3

import pytest

from agents.agent2_backend import migration_rewind as mr


class _Tracked:
    """Thin wrapper recording close() on a real sqlite connection."""

    def __init__(self, conn):
        self._conn = conn
        self.closed = False

    def close(self):
        self.closed = True
        self._conn.close()

    def __getattr__(self, name):
        return getattr(self._conn, name)


def test_failed_second_open_db_closes_rewind_and_first_mode_conn(tmp_path, monkeypatch):
    rewind_path = tmp_path / "rewind.db"
    sqlite3.connect(rewind_path).close()
    monkeypatch.setattr(mr, "REWIND_DB", rewind_path)
    monkeypatch.setattr(mr, "init_all", lambda: None)

    made: list[_Tracked] = []

    def _fake_rewind():
        t = _Tracked(sqlite3.connect(":memory:"))
        made.append(t)
        return t

    monkeypatch.setattr(mr, "_open_rewind", _fake_rewind)

    calls = {"n": 0}

    def _fake_open_db(mode):
        calls["n"] += 1
        if calls["n"] == 2:
            raise sqlite3.DatabaseError("file is not a database")
        t = _Tracked(sqlite3.connect(":memory:"))
        made.append(t)
        return t

    monkeypatch.setattr(mr, "open_db", _fake_open_db)

    with pytest.raises(sqlite3.DatabaseError):
        mr.migrate(dry_run=True)

    assert calls["n"] == 2
    assert len(made) == 2  # rewind + the one mode connection that opened
    assert [t.closed for t in made] == [True, True]
