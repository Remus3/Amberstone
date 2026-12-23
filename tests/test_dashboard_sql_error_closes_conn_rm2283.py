"""RM-2283 - a SQL error in a dashboard builder closes the connection it evicts.

Six ``except sqlite3.Error`` arms took the shared per-thread connection out of
the cache and dropped it. A sqlite3 connection sits in a reference cycle with
its statement cache, so the file handle stayed open until the garbage collector
ran, which on Windows blocks deleting or replacing the database. Every arm now
calls ``dashboard._context.evict_conn``, which removes and closes.
"""
from __future__ import annotations

import sqlite3

import pytest

from dashboard import _context, builders, builders_home, builders_last_match


def _home_summary(db):
    with pytest.raises(sqlite3.Error):
        builders_home._build_home_summary()


_SITES = {
    "match-rows": ("match_history.db", lambda _db: builders._load_match_rows()),
    "history-season": ("rewind_history.db", lambda _db: builders._build_history("all")),
    "home-summary": ("match_history.db", _home_summary),
    "home-trends": ("match_history.db", builders_home._home_trends_14d),
    "home-streaks": ("match_history.db", builders_home._home_streaks),
    "last-match": ("match_history.db", lambda _db: builders_last_match._build_last_match()),
}


def _broken_db(path):
    """A readable database whose ``matches`` table has none of the columns asked for."""
    conn = sqlite3.connect(path)
    try:
        conn.execute("CREATE TABLE matches (id INTEGER, mode TEXT)")
        conn.commit()
    finally:
        conn.close()
    return path


@pytest.fixture
def data_root(tmp_path, monkeypatch):
    (tmp_path / "data").mkdir()
    for module in (builders, builders_home, builders_last_match):
        monkeypatch.setattr(module, "_APP_DIR", tmp_path)
    monkeypatch.setattr(builders_last_match, "_latest_tft_record", lambda: None)
    return tmp_path


@pytest.mark.parametrize("site", _SITES)
def test_a_sql_error_closes_the_evicted_connection(data_root, site):
    name, build = _SITES[site]
    db = _broken_db(data_root / "data" / name)
    conn = _context.ro_conn(db)
    try:
        build(db)
        assert str(db) not in _context.DB_CONN_LOCAL.conns, "the error arm did not run"
        assert not _context._is_open(conn)
    finally:
        conn.close()
        _context.DB_CONN_LOCAL.conns.pop(str(db), None)


def test_evict_conn_reopens_cleanly_and_leaves_other_databases_alone(tmp_path):
    first, other = (_broken_db(tmp_path / n) for n in ("a.db", "b.db"))
    try:
        conn, kept = _context.ro_conn(first), _context.ro_conn(other)
        _context.evict_conn(first)
        assert not _context._is_open(conn)
        assert _context.ro_conn(other) is kept
        assert _context.ro_conn(first).execute("SELECT count(*) FROM matches").fetchone() == (0,)
    finally:
        _context.evict_conn(first)
        _context.evict_conn(other)
    _context.evict_conn(first)  # nothing cached: no error
