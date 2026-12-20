"""s144 true-audit cycle 767: the game-length curve and an unreadable db.

- S144-T-3059 core: a history db that exists but cannot be opened or read was
              reported as ok: true with zero games, the same as no db at all.
- S144-T-3060 route: that false "no games" was sent as a 200 and cached for
              5 minutes, so it outlived the fault.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from core import duration_winrate as dw
from dashboard import routes_duration_winrate as rdw
from tests._tracked_db import tracked_db

_JUNK = b"this is not a sqlite file, padded out" * 40


class _Harness:
    def __init__(self, qs: str = "") -> None:
        self.path = "/api/duration-winrate" + (f"?{qs}" if qs else "")
        self.sends: list[tuple[int, dict]] = []

    def _send(self, status: int, body: bytes, _content_type: str) -> None:
        self.sends.append((status, json.loads(body)))


@pytest.fixture(autouse=True)
def _fresh_cache():
    rdw._reset_caches()
    yield
    rdw._reset_caches()


@pytest.fixture
def db(tmp_path: Path, monkeypatch) -> Path:
    path = tmp_path / "rewind_history.db"
    monkeypatch.setattr(dw, "_REWIND_DB", path)
    return path


def _fill(path: Path, games: int) -> None:
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE matches (map_id INTEGER, game_duration_s "
                 "INTEGER, tracked_win INTEGER, tracked_champion_id INTEGER)")
    conn.executemany("INSERT INTO matches VALUES (12, 1300, 1, ?)",
                     [(64,)] * games)
    conn.commit()
    conn.close()


def _ask(qs: str = "") -> tuple[int, dict]:
    h = _Harness(qs)
    rdw._serve_duration_winrate(h)
    assert len(h.sends) == 1, "exactly one response per request"
    return h.sends[0]


def _script(monkeypatch, *answers) -> list:
    calls = []
    queue = list(answers)

    def fake(**kwargs):
        calls.append(kwargs)
        return dict(queue.pop(0))

    monkeypatch.setattr(rdw.duration_winrate, "compute_duration_winrate", fake)
    return calls


# --- core ---------------------------------------------------------------

def test_a_file_that_is_not_a_db_is_unavailable(db):
    db.write_bytes(_JUNK)
    assert dw.compute_duration_winrate() == {
        "ok": False, "source": "unavailable", "error": "query"}


def test_a_db_without_the_matches_table_is_unavailable(db):
    sqlite3.connect(db).close()
    db.touch()
    assert dw.compute_duration_winrate()["source"] == "unavailable"


def test_a_db_that_cannot_be_opened_is_unavailable(db):
    db.mkdir()  # exists, and sqlite cannot open a directory
    assert dw.compute_duration_winrate() == {
        "ok": False, "source": "unavailable", "error": "open"}


def test_a_path_that_cannot_be_resolved_is_unavailable(monkeypatch):
    class _BadPath:
        def exists(self):
            return True

        def resolve(self):
            raise OSError(1, "device gone")

    monkeypatch.setattr(dw, "_REWIND_DB", _BadPath())
    out = dw.compute_duration_winrate()
    assert out == {"ok": False, "source": "unavailable", "error": "open"}


def test_a_locked_db_is_unavailable_and_then_reads_again(db, monkeypatch):
    _fill(db, 6)
    real = dw._open_ro

    def impatient():
        conn = real()
        conn.execute("PRAGMA busy_timeout = 0")
        return conn

    monkeypatch.setattr(dw, "_open_ro", impatient)
    writer = sqlite3.connect(db, isolation_level=None)
    writer.execute("BEGIN EXCLUSIVE")
    try:
        assert dw.compute_duration_winrate()["ok"] is False
    finally:
        writer.execute("ROLLBACK")
        writer.close()
    assert dw.compute_duration_winrate()["n"] == 6


def test_an_injected_conn_that_fails_is_unavailable_and_stays_open():
    conn = tracked_db()
    assert dw.compute_duration_winrate(conn=conn)["source"] == "unavailable"
    assert conn.execute("SELECT 1").fetchone() == (1,)
    conn.close()


def test_an_absent_or_empty_db_is_still_an_ok_answer(db):
    absent = dw.compute_duration_winrate()
    _fill(db, 0)
    assert dw.compute_duration_winrate() == absent
    assert (absent["ok"], absent["n"]) == (True, 0)
    assert len(absent["buckets"]) == len(dw.DEFAULT_BUCKETS)


def test_a_champion_nothing_can_match_needs_no_db(db):
    db.write_bytes(_JUNK)
    out = dw.compute_duration_winrate(champion=True)
    assert (out["ok"], out["n"]) == (True, 0)


def test_the_own_handle_is_closed_when_the_query_fails(db):
    db.write_bytes(_JUNK)
    dw.compute_duration_winrate()
    db.unlink()  # Windows refuses this while a handle is open
    assert not db.exists()


# --- route --------------------------------------------------------------

def test_an_unreadable_db_is_a_503_then_recovers(db):
    db.write_bytes(_JUNK)
    status, body = _ask()
    assert status == 503
    assert body["ok"] is False
    assert body["source"] == "unavailable"
    assert body["cached"] is False
    assert body["elapsed_ms"] >= 0
    assert rdw._CACHE == {}

    db.unlink()
    _fill(db, 6)
    status, body = _ask()
    assert (status, body["ok"], body["n"], body["cached"]) == (200, True, 6, False)
    status, body = _ask()
    assert (status, body["n"], body["cached"]) == (200, 6, True)


def test_an_absent_db_is_still_a_200(db):
    status, body = _ask()
    assert (status, body["ok"], body["n"]) == (200, True, 0)


@pytest.mark.parametrize("ok", [None, 0, 1, "true", "missing"])
def test_only_ok_true_is_an_answer(monkeypatch, ok):
    payload = {"ok": ok, "n": 0, "buckets": []}
    if ok == "missing":
        del payload["ok"]
    _script(monkeypatch, payload)
    assert _ask()[0] == 503
    assert rdw._CACHE == {}


def test_a_failure_on_one_filter_leaves_another_filters_entry(monkeypatch):
    good = {"ok": True, "n": 0, "buckets": []}
    down = {"ok": False, "source": "unavailable", "error": "query"}
    calls = _script(monkeypatch, good, down)
    assert _ask("mode=aram")[0] == 200
    assert _ask("mode=sr")[0] == 503
    status, body = _ask("mode=aram")
    assert (status, body["cached"], len(calls)) == (200, True, 2)
