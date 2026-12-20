"""SQLite databases for tests, closed when the test that opened them ends.

S144-Q-525: a connection nobody closes makes Python warn "unclosed database" at a
later garbage collection, often inside another test. A helper that returns an open
connection to its test leaves every caller to remember the close, and 34 test files
did not. ``tracked_db()`` remembers it for them.

Only connections opened through ``tracked_db()`` are tracked. ``sqlite3.connect`` is
not patched, so a connection that production code leaks still warns.

A module- or class-scoped fixture is set up before its first test starts, so a
database it opens is not closed by that test: such a fixture closes its own.
tests/test_tracked_db_s144q525.py holds all of this.
"""
from __future__ import annotations

import sqlite3

import pytest

_open: list[sqlite3.Connection] = []


def tracked_db(path=":memory:", **kwargs) -> sqlite3.Connection:
    """``sqlite3.connect``, closed at the end of the test. Closing it earlier is fine."""
    conn = sqlite3.connect(path, **kwargs)
    _open.append(conn)
    return conn


@pytest.fixture(autouse=True)
def close_tracked_dbs_between_tests():
    _open.clear()  # what is here now belongs to a wider-scoped fixture
    yield
    while _open:
        _open.pop().close()
