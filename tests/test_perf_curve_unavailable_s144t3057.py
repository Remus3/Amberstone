"""s144 true-audit cycle 769: the per-minute curve and an unreadable db.

- S144-T-3063 core: a history db that exists but cannot be opened or read was
              reported as ok: true with zero games, the same as no db at all.
- S144-T-3064 route: that false "no games" was sent as a 200 and cached for
              5 minutes, so it outlived the fault.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from core import perf_curve as pc
from dashboard import routes_perf_curve as rpc
from tests._tracked_db import tracked_db

_JUNK = b"this is not a sqlite file, padded out" * 40
_DOWN_OPEN = {"ok": False, "source": "unavailable", "error": "open"}
_DOWN_QUERY = {"ok": False, "source": "unavailable", "error": "query"}


class _Harness:
    def __init__(self, qs: str = "") -> None:
        self.path = "/api/perf-curve" + (f"?{qs}" if qs else "")
        self.sends: list[tuple[int, dict]] = []

    def _send(self, status: int, body: bytes, _content_type: str) -> None:
        self.sends.append((status, json.loads(body)))


@pytest.fixture(autouse=True)
def _fresh_cache():
    rpc._reset_caches()
    yield
    rpc._reset_caches()


@pytest.fixture
def db(tmp_path: Path, monkeypatch) -> Path:
    path = tmp_path / "rewind_history.db"
    monkeypatch.setattr(pc, "_REWIND_DB", path)
    return path


def _fill(path: Path, games: int) -> None:
    """``games`` won ARAM matches, each with 1000 gold at minute 1."""
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE matches (match_id TEXT, tracked_win INTEGER, "
                 "tracked_champion_id INTEGER, tracked_team_id INTEGER, "
                 "map_id INTEGER, has_stats INTEGER, game_duration_s INTEGER)")
    conn.execute("CREATE TABLE participants (match_id TEXT, "
                 "participant_id INTEGER, champion_id INTEGER, "
                 "team_id INTEGER)")
    conn.execute("CREATE TABLE timeline_frames (match_id TEXT, "
                 "participant_id INTEGER, timestamp_ms INTEGER, "
                 "total_gold INTEGER, minions_killed INTEGER, "
                 "jungle_minions INTEGER)")
    for i in range(games):
        mid = f"g{i}"
        conn.execute("INSERT INTO matches VALUES (?, 1, 64, 100, 12, 1, 1200)",
                     (mid,))
        conn.execute("INSERT INTO participants VALUES (?, 3, 64, 100)", (mid,))
        conn.execute("INSERT INTO timeline_frames VALUES "
                     "(?, 3, 60000, 1000, 10, 0)", (mid,))
    conn.commit()
    conn.close()


def _ask(qs: str = "") -> tuple[int, dict]:
    h = _Harness(qs)
    rpc._serve_perf_curve(h)
    assert len(h.sends) == 1, "exactly one response per request"
    return h.sends[0]


def _script(monkeypatch, *answers) -> list:
    calls = []
    queue = list(answers)

    def fake(**kwargs):
        calls.append(kwargs)
        return dict(queue.pop(0))

    monkeypatch.setattr(rpc.perf_curve, "compute_perf_curve", fake)
    return calls


# --- core ---------------------------------------------------------------

def test_a_file_that_is_not_a_db_is_unavailable(db):
    db.write_bytes(_JUNK)
    assert pc.compute_perf_curve() == _DOWN_QUERY


def test_a_db_that_cannot_be_opened_is_unavailable(db):
    db.mkdir()  # exists, and sqlite cannot open a directory
    assert pc.compute_perf_curve() == _DOWN_OPEN


def test_a_path_that_cannot_be_resolved_is_unavailable(monkeypatch):
    class _BadPath:
        def exists(self):
            return True

        def resolve(self):
            raise OSError(1, "device gone")

    monkeypatch.setattr(pc, "_REWIND_DB", _BadPath())
    assert pc.compute_perf_curve() == _DOWN_OPEN


def test_a_missing_timeline_table_is_unavailable(db):
    _fill(db, 6)
    conn = sqlite3.connect(db)
    conn.execute("DROP TABLE timeline_frames")
    conn.commit()
    conn.close()
    assert pc.compute_perf_curve() == _DOWN_QUERY


def test_a_locked_db_is_unavailable_and_then_reads_again(db, monkeypatch):
    _fill(db, 6)
    real = pc._open_ro

    def impatient():
        conn = real()
        conn.execute("PRAGMA busy_timeout = 0")
        return conn

    monkeypatch.setattr(pc, "_open_ro", impatient)
    writer = sqlite3.connect(db, isolation_level=None)
    writer.execute("BEGIN EXCLUSIVE")
    try:
        assert pc.compute_perf_curve() == _DOWN_QUERY
    finally:
        writer.execute("ROLLBACK")
        writer.close()
    assert pc.compute_perf_curve()["n_games"] == 6


def test_an_injected_conn_that_fails_is_unavailable_and_stays_open():
    conn = tracked_db()
    assert pc.compute_perf_curve(conn=conn) == _DOWN_QUERY
    assert conn.execute("SELECT 1").fetchone() == (1,)
    conn.close()


def test_an_absent_or_empty_db_is_still_an_ok_answer(db):
    absent = pc.compute_perf_curve()
    _fill(db, 0)
    assert pc.compute_perf_curve() == absent
    assert (absent["ok"], absent["n_games"], absent["minutes"]) == (True, 0, [])


def test_a_champion_nothing_can_match_needs_no_db(db):
    db.mkdir()  # an open would fail, so none is tried
    out = pc.compute_perf_curve(champion=True)
    assert (out["ok"], out["n_games"]) == (True, 0)


def test_the_own_handle_is_closed_when_the_query_fails(db):
    db.write_bytes(_JUNK)
    pc.compute_perf_curve()
    db.unlink()  # Windows refuses this while a handle is open
    assert not db.exists()


# --- route --------------------------------------------------------------

def test_an_unreadable_db_is_a_503_then_recovers(db):
    db.write_bytes(_JUNK)
    status, body = _ask()
    assert status == 503
    assert body.pop("elapsed_ms") >= 0
    assert body == {**_DOWN_QUERY, "cached": False}
    assert rpc._CACHE == {}

    db.unlink()
    _fill(db, 6)
    status, body = _ask()
    assert (status, body["n_games"], body["cached"]) == (200, 6, False)
    assert body["minutes"][0]["win_avg"] == 1000.0
    status, body = _ask()
    assert (status, body["n_games"], body["cached"]) == (200, 6, True)


def test_an_absent_db_is_still_a_200(db):
    status, body = _ask()
    assert (status, body["ok"], body["n_games"]) == (200, True, 0)


@pytest.mark.parametrize("ok", [None, 0, 1, "true", "missing"])
def test_only_ok_true_is_an_answer(monkeypatch, ok):
    payload = {"ok": ok, "n_games": 0, "minutes": []}
    if ok == "missing":
        del payload["ok"]
    _script(monkeypatch, payload)
    assert _ask()[0] == 503
    assert rpc._CACHE == {}


def test_a_failure_on_one_filter_leaves_another_filters_entry(monkeypatch):
    good = {"ok": True, "n_games": 0, "minutes": []}
    calls = _script(monkeypatch, good, _DOWN_QUERY)
    assert _ask("metric=gold")[0] == 200
    assert _ask("metric=cs")[0] == 503
    status, body = _ask("metric=gold")
    assert (status, body["cached"], len(calls)) == (200, True, 2)
