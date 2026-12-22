"""S144-R-82: closing the round store always stops its writer.

`close()` used to tell the writer to stop with one queue entry only. With the
queue full that entry was dropped, so the writer thread and its SQLite
connection lived until the process exited, the WAL was never checkpointed, and
the caller was told nothing. The recorder of RM-2241 opens one store per game
in a long-lived process, so every such close would leak one of each.
"""
from __future__ import annotations

import sqlite3
import time

import pytest

from ops.fleet_kit import fleet_test_guard
from tft.rounds.store import RoundStore

T0 = 1_700_000_000.0


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "tft" / "tft_rounds.db"


def _stalled_full_store(db_path):
    """A store whose stalled writer has a full queue: (store, rounds accepted)."""
    s = RoundStore.open(db_path, queue_max=4)
    s._run_gate.clear()  # test seam: stall the writer thread
    mid = s.begin_match({"match_id": "m-close", "started_at": T0})
    # The writer must be holding that row before the queue is filled. Taking it
    # later would free a slot for the stop entry, and the old close() passed.
    deadline = time.monotonic() + fleet_test_guard.budget(5.0)
    while not s._q.empty():
        assert time.monotonic() < deadline, "the writer never took the first row"
        time.sleep(0.005)
    taken = sum(s.upsert_round(mid, i) for i in range(1, 11))
    assert (taken, s._q.full(), s.stats()["queue_full"]) == (4, True, 6)
    return s, taken


def _count(db_path, table):
    conn = sqlite3.connect(db_path)
    try:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    finally:
        conn.close()


def _wait_dead(thread, seconds):
    thread.join(fleet_test_guard.budget(seconds))
    return not thread.is_alive()


def test_a_close_on_a_full_queue_still_stops_the_writer(db_path):
    s, taken = _stalled_full_store(db_path)
    try:
        assert s.close(timeout=0.3) is False  # stalled: the caller is told
    finally:
        s._run_gate.set()
    assert _wait_dead(s._thread, 2.0)
    wal = db_path.with_name(db_path.name + "-wal")
    assert not wal.exists() or wal.stat().st_size == 0
    assert _count(db_path, "round") == taken  # what was accepted is written


def test_a_second_close_reports_the_writer_that_stopped_meanwhile(db_path):
    s, _ = _stalled_full_store(db_path)
    assert s.close(timeout=0.1) is False
    assert s.close(timeout=0.1) is False  # still stalled: not a silent no-op
    s._run_gate.set()
    assert s.close(timeout=fleet_test_guard.budget(5.0)) is True


def test_a_close_waits_no_longer_than_its_timeout(db_path):
    s, _ = _stalled_full_store(db_path)
    try:
        t = time.perf_counter()
        s.close(timeout=2.0)
        # the put and the join used to spend the timeout each: 4 s in all
        assert time.perf_counter() - t < min(fleet_test_guard.budget(3.0), 3.9)
    finally:
        s._run_gate.set()
    assert _wait_dead(s._thread, 5.0)


def test_a_clean_close_says_so(db_path):
    s = RoundStore.open(db_path)
    s.begin_match({"match_id": "m-clean", "started_at": T0})
    assert s.close() is True
    assert s.close() is True
    assert _count(db_path, "match") == 1
    ro = RoundStore.open(db_path, readonly=True)
    assert ro.close() is True
