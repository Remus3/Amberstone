"""The weekly rewind catch-up never walks past a match it did not get.

S144-P-1395: the walk started at the newest row in the DB. The live writer, an
interrupted run and a --limit run all add newer rows while older matches are
still missing, so the next window began after them and they were lost for good.
The state file now holds, per account, the time up to which every match was
handled; only a run that reached the end moves it.

S144-P-1396: a dropped connection, a 5xx reply or a missing key was read as
"Riot has no such match": a timeline stayed at has_timeline=0, a detail was
dropped, and a parked match left the retry queue.

S144-P-1398: a parked match whose reply could not be read raised out of the
retry drain. The run was not recorded, the matches after it in the queue were
not handled, and the same entry raised again in every later run.

Offline: the Riot helpers are faked and publish their outcome through
``riot_api._record_outcome``, the seam the script reads.
"""

from __future__ import annotations

import json
import sqlite3
import time
from types import SimpleNamespace

import pytest

from core import riot_api
from scripts import rewind_catchup as rc
from scripts.rewind_scraper import SCHEMA

_PUUID = "PUUID_WINDOW_FIXTURE"
_DAY_MS = 86_400_000
_NOW_MS = int(time.time() * 1000)
_T0 = _NOW_MS - 60 * _DAY_MS


class FakeRiot:
    """Serve a match list the way Match-V5 does: newest first, from a start time."""

    def __init__(self) -> None:
        self.games: dict[str, int] = {}
        self.detail_outcome: dict[str, str] = {}
        self.timeline_outcome: dict[str, str] = {}
        self.payload: dict[str, object] = {}
        self.stop_at = ""
        self.starts: list[int] = []

    def ids(self, _puuid, count=20, start=0, start_time_unix_s=0, **_kw):
        self.starts.append(start_time_unix_s)
        listed = sorted((ts, mid) for mid, ts in self.games.items()
                        if ts // 1000 >= start_time_unix_s)
        return [mid for _ts, mid in reversed(listed)][start:start + count]

    def detail(self, mid, **_kw):
        if mid == self.stop_at:
            raise KeyboardInterrupt
        if mid in self.detail_outcome:
            riot_api._record_outcome(self.detail_outcome[mid])
            return None
        return self.payload.get(mid) or {"info": {
            "queueId": 420, "gameMode": "CLASSIC", "gameDuration": 1800,
            "gameCreation": self.games.get(mid, _T0), "platformId": "NA1",
            "gameVersion": "16.14.1", "participants": [], "teams": []}}

    def timeline(self, mid, **_kw):
        if mid in self.timeline_outcome:
            riot_api._record_outcome(self.timeline_outcome[mid])
            return None
        return {"info": {"frames": []}}


@pytest.fixture
def box(tmp_path, monkeypatch):
    db, state = tmp_path / "rewind.db", tmp_path / "state.json"
    conn = sqlite3.connect(str(db))
    conn.executescript(SCHEMA)
    conn.commit()
    conn.close()
    riot = FakeRiot()
    monkeypatch.setattr(rc, "DB_PATH", db)
    monkeypatch.setattr(rc, "STATE_PATH", state)
    monkeypatch.setattr(rc, "setup_file_logging", lambda: None)
    monkeypatch.setattr(rc, "DEFAULT_BACKOFF_S", ())
    monkeypatch.setattr(riot_api, "is_configured", lambda: True)
    monkeypatch.setattr(riot_api, "bucket_snapshot", dict)
    monkeypatch.setattr(riot_api, "get_recent_matches", riot.ids)
    monkeypatch.setattr(riot_api, "get_match", riot.detail)
    monkeypatch.setattr(riot_api, "get_match_timeline", riot.timeline)
    return SimpleNamespace(db=db, state=state, riot=riot)


def _run(*argv: str) -> int:
    return rc.main(["--puuid", _PUUID, *argv])


def _rows(box, sql: str) -> list[tuple]:
    conn = sqlite3.connect(str(box.db))
    try:
        return conn.execute(sql).fetchall()
    finally:
        conn.close()


def _stored(box) -> list[str]:
    return [r[0] for r in _rows(box, "SELECT match_id FROM matches ORDER BY match_id")]


def _store(box, mid: str, ts: int) -> None:
    """Add a row the way the live writer does: without the catch-up."""
    conn = sqlite3.connect(str(box.db))
    conn.execute("INSERT INTO matches (match_id, game_creation_ts, has_timeline) "
                 "VALUES (?,?,1)", (mid, ts))
    conn.commit()
    conn.close()


def _mark(box) -> int:
    return json.loads(box.state.read_bytes())["listed_through_ms"][_PUUID]


# --- S144-P-1395: the window ------------------------------------------------

def test_a_match_older_than_a_live_written_one_is_still_fetched(box):
    _store(box, "NA1_0", _T0)
    box.riot.games = {"NA1_0": _T0}
    assert _run() == 0
    # Two games are played; the live writer gets only the second one.
    later = _NOW_MS
    box.riot.games |= {"NA1_1": later - 2000, "NA1_2": later - 1000}
    _store(box, "NA1_2", later - 1000)
    assert _run() == 0
    assert _stored(box) == ["NA1_0", "NA1_1", "NA1_2"]


def test_the_first_run_goes_back_to_the_last_run_that_stored_something(box):
    """A state written before this fix holds only newest_creation_ts_ms."""
    box.state.write_text(json.dumps({"newest_creation_ts_ms": _T0}), encoding="utf-8")
    box.riot.games = {"NA1_1": _T0 + _DAY_MS, "NA1_2": _T0 + 2 * _DAY_MS}
    _store(box, "NA1_2", _T0 + 2 * _DAY_MS)
    assert _run() == 0
    assert _stored(box) == ["NA1_1", "NA1_2"]


def test_an_interrupted_run_is_completed_by_the_next_one(box, monkeypatch):
    opened, real = [], rc.open_db
    monkeypatch.setattr(rc, "open_db", lambda: opened.append(real()) or opened[-1])
    _store(box, "NA1_0", _T0)
    box.riot.games = {f"NA1_{i}": _T0 + i * _DAY_MS for i in range(4)}
    box.riot.stop_at = "NA1_2"
    with pytest.raises(KeyboardInterrupt):
        _run()
    opened.pop().close()  # main() leaves it open; the end of a real process closes it
    assert "NA1_3" in _stored(box), "the probe needs a newer match to be stored"
    box.riot.stop_at = ""
    assert _run() == 0
    assert _stored(box) == ["NA1_0", "NA1_1", "NA1_2", "NA1_3"]


def test_limit_runs_reach_every_match_in_the_end(box):
    _store(box, "NA1_0", _T0)
    box.riot.games = {f"NA1_{i}": _T0 + i * _DAY_MS for i in range(5)}
    assert _run("--limit", "2") == 0
    assert len(_stored(box)) == 3
    assert _run("--limit", "2") == 0
    assert _run() == 0
    assert _stored(box) == [f"NA1_{i}" for i in range(5)]


def test_a_page_cap_does_not_move_the_window(box):
    _store(box, "NA1_000", _T0)
    box.riot.games = {f"NA1_{i:03d}": _T0 + i * 1000 for i in range(150)}
    assert _run("--max-pages", "1") == 0
    assert len(_stored(box)) == 101
    assert _run() == 0
    assert len(_stored(box)) == 150


def test_a_complete_run_moves_the_window_close_to_now(box):
    _store(box, "NA1_0", _T0)
    box.riot.games = {"NA1_0": _T0, "NA1_1": _T0 + _DAY_MS}
    assert _run() == 0
    # A game being played when the run starts is listed only once it is over.
    assert _NOW_MS - 2 * _DAY_MS < _mark(box) < _NOW_MS - _DAY_MS // 24


def test_the_window_never_starts_after_the_newest_row(box):
    box.state.write_text(json.dumps(
        {"listed_through_ms": {_PUUID: _NOW_MS}}), encoding="utf-8")
    _store(box, "NA1_0", _T0)
    assert _run() == 0
    assert box.riot.starts == [_T0 // 1000]


def test_the_window_of_one_account_is_not_used_for_another(box):
    box.state.write_text(json.dumps(
        {"listed_through_ms": {"PUUID_OTHER": 1000}}), encoding="utf-8")
    _store(box, "NA1_0", _T0)
    assert _run() == 0
    assert box.riot.starts == [_T0 // 1000]
    assert json.loads(box.state.read_bytes())["listed_through_ms"]["PUUID_OTHER"] == 1000


@pytest.mark.parametrize("bad", [None, [], "x", {_PUUID: "x"}, {_PUUID: True},
                                 {_PUUID: -5}, {_PUUID: 1.5}])
def test_a_damaged_window_mark_reads_as_none(box, bad):
    box.state.write_text(json.dumps({"listed_through_ms": bad}), encoding="utf-8")
    _store(box, "NA1_0", _T0)
    assert _run() == 0
    assert box.riot.starts == [_T0 // 1000]


def test_one_malformed_match_does_not_stop_the_others(box):
    """It would raise again in every later run, before the older matches."""
    _store(box, "NA1_0", _T0)
    box.riot.games = {f"NA1_{i}": _T0 + i * _DAY_MS for i in range(4)}
    box.riot.payload["NA1_2"] = {"info": ["not", "an", "object"]}
    assert _run() == 1
    assert _stored(box) == ["NA1_0", "NA1_1", "NA1_3"]
    assert _run() == 0, "a match that can never be stored is reported once"


def test_a_failed_write_keeps_the_match_in_the_window(box, monkeypatch):
    _store(box, "NA1_0", _T0)
    box.riot.games = {f"NA1_{i}": _T0 + i * _DAY_MS for i in range(3)}
    real = rc.record_hydrated

    def locked(conn, mid, *rest):
        if mid == "NA1_1":
            msg = "database is locked"
            raise sqlite3.OperationalError(msg)
        real(conn, mid, *rest)
    monkeypatch.setattr(rc, "record_hydrated", locked)
    assert _run() == 1
    monkeypatch.setattr(rc, "record_hydrated", real)
    assert _run() == 0
    assert _stored(box) == ["NA1_0", "NA1_1", "NA1_2"]


# --- S144-P-1396: a failed call is not an answer ----------------------------

@pytest.mark.parametrize("outcome", ["error", "no_key"])
def test_a_failed_call_is_its_own_status(outcome):
    def call():
        riot_api._record_outcome(outcome)
    assert rc.fetch_with_rate_limit_retry(call, backoff_s=()) == (None, rc.FETCH_FAILED)


@pytest.mark.parametrize("outcome", ["not_found", "forbidden"])
def test_an_answer_of_no_stays_absent(outcome):
    def call():
        riot_api._record_outcome(outcome)
    assert rc.fetch_with_rate_limit_retry(call, backoff_s=()) == (None, rc.FETCH_ABSENT)


def test_a_detail_that_failed_is_fetched_by_a_later_run(box):
    _store(box, "NA1_0", _T0)
    box.riot.games = {"NA1_1": _T0 + _DAY_MS}
    box.riot.detail_outcome["NA1_1"] = "error"
    assert _run() == 1
    assert _rows(box, "SELECT match_id, kind FROM fetch_retry") == [("NA1_1", "match")]
    box.riot.detail_outcome.clear()
    assert _run() == 0
    assert _stored(box) == ["NA1_0", "NA1_1"]


def test_a_timeline_that_failed_is_fetched_by_a_later_run(box):
    _store(box, "NA1_0", _T0)
    box.riot.games = {"NA1_1": _T0 + _DAY_MS}
    box.riot.timeline_outcome["NA1_1"] = "error"
    _run()
    assert _rows(box, "SELECT match_id, kind FROM fetch_retry") == [("NA1_1", "timeline")]
    box.riot.timeline_outcome.clear()
    assert _run("--retry-only") == 0
    assert _rows(box, "SELECT has_timeline FROM matches WHERE match_id='NA1_1'") == [(1,)]


def test_a_timeline_riot_does_not_serve_is_not_parked(box):
    _store(box, "NA1_0", _T0)
    box.riot.games = {"NA1_1": _T0 + _DAY_MS}
    box.riot.timeline_outcome["NA1_1"] = "forbidden"
    assert _run() == 0
    assert _rows(box, "SELECT * FROM fetch_retry") == []


def test_a_parked_match_that_fails_again_stays_parked_and_is_bounded(box):
    conn = sqlite3.connect(str(box.db))
    rc.enqueue_retry(conn, "NA1_1", "match", "test")
    conn.commit()
    box.riot.detail_outcome["NA1_1"] = "error"
    first = rc.drain_retry_queue(conn, max_runs=2, backoff_s=())
    second = rc.drain_retry_queue(conn, max_runs=2, backoff_s=())
    conn.close()
    assert (first["deferred"], first["permanent"]) == (1, 0)
    assert second["abandoned"] == 1
    assert _rows(box, "SELECT * FROM fetch_retry") == []


def test_a_parked_match_whose_timeline_fails_waits_for_the_timeline(box):
    conn = sqlite3.connect(str(box.db))
    rc.enqueue_retry(conn, "NA1_1", "match", "test")
    conn.commit()
    box.riot.timeline_outcome["NA1_1"] = "error"
    rc.drain_retry_queue(conn, backoff_s=())
    conn.close()
    assert _stored(box) == ["NA1_1"]
    assert _rows(box, "SELECT kind, attempts FROM fetch_retry") == [("timeline", 1)]


def test_one_failing_match_does_not_hold_the_queue(box):
    conn = sqlite3.connect(str(box.db))
    for mid in ("NA1_1", "NA1_2"):
        rc.enqueue_retry(conn, mid, "match", "test")
    conn.commit()
    box.riot.detail_outcome["NA1_1"] = "error"
    rc.drain_retry_queue(conn, backoff_s=())
    rc.drain_retry_queue(conn, backoff_s=())
    conn.close()
    assert _stored(box) == ["NA1_2"]


# --- S144-P-1398: a malformed reply in the retry drain ----------------------

_BAD_DETAIL = {"info": ["not", "an", "object"]}


def _park(box, *mids: str, kind: str = "match") -> None:
    conn = sqlite3.connect(str(box.db))
    for mid in mids:
        rc.enqueue_retry(conn, mid, kind, "test")
    conn.commit()
    conn.close()


def test_a_parked_match_with_a_malformed_reply_leaves_the_queue(box, caplog):
    _park(box, "NA1_1", "NA1_2")
    box.riot.payload["NA1_1"] = _BAD_DETAIL
    conn = sqlite3.connect(str(box.db))
    with caplog.at_level("WARNING", logger="rc.scripts.rewind_catchup"):
        counts = rc.drain_retry_queue(conn, backoff_s=())
    conn.close()
    assert (counts["malformed"], counts["recovered"]) == (1, 1)
    assert _stored(box) == ["NA1_2"], "the entry after it is still handled"
    assert _rows(box, "SELECT * FROM fetch_retry") == []
    assert any("NA1_1" in r.getMessage() and "malformed" in r.getMessage()
               for r in caplog.records)


def test_a_malformed_late_timeline_leaves_the_queue_and_the_row(box, monkeypatch):
    _store(box, "NA1_1", _T0)
    conn = sqlite3.connect(str(box.db))
    conn.execute("UPDATE matches SET has_timeline = 0")
    conn.execute("INSERT INTO timeline_frames (match_id) VALUES ('NA1_1')")
    conn.commit()
    conn.close()
    _park(box, "NA1_1", kind="timeline")
    monkeypatch.setattr(riot_api, "get_match_timeline",
                        lambda *_a, **_k: {"info": {"frames": ["not a frame"]}})
    conn = sqlite3.connect(str(box.db))
    counts = rc.drain_retry_queue(conn, backoff_s=())
    conn.close()
    assert counts["malformed"] == 1
    assert _rows(box, "SELECT has_timeline FROM matches") == [(0,)]
    assert _rows(box, "SELECT COUNT(*) FROM timeline_frames") == [(1,)], \
        "the half-done replace is rolled back"
    assert _rows(box, "SELECT * FROM fetch_retry") == []


def test_a_malformed_reply_in_the_drain_is_reported_once_and_recorded(box):
    _park(box, "NA1_1")
    box.riot.payload["NA1_1"] = _BAD_DETAIL
    assert _run("--retry-only") == 1
    state = json.loads(box.state.read_bytes())
    assert (state["last_run_outcome"], state["last_run_rc"]) == (rc.RUN_RETRY_ONLY, 1)
    assert _run("--retry-only") == 0
