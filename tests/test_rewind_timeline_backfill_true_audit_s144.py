"""True-audit pins for scripts/rewind_timeline_backfill.py (S144-T-1284..1288).

The script is the one-shot recovery that parks suspected-429 has_timeline=0
rows of rewind_history.db in the fetch_retry queue. These tests pin:

- S144-T-1284: a bad --db never ends in a traceback. A directory exits 2 in
  both modes (it passed the old exists() check and sqlite3.connect raised
  outside every try); a non-database or table-less file is one stderr ERROR
  line and exit 1 in the dry run too (the dry run had no except at all).
- S144-T-1285: every ERROR line goes to stderr, never stdout.
- S144-T-1286: the apply path classifies INSIDE its write transaction, so a
  row the live writer or the catchup drain changes between the read and the
  enqueue cannot be queued from a stale read (classify ran in autocommit
  before the first INSERT opened the implicit transaction).
- S144-T-1287: the apply path never re-creates a DB that vanished after the
  file check (a plain sqlite3.connect creates an empty file).
- S144-T-1288: a junk cell never crashes the report or reaches the queue: a
  queue_id that is not an integer is an unknown queue (it cannot be judged),
  a has_stats that is not a non-zero integer is "no stats", and a non-text
  game_mode is read as no mode; the report sort never compares mixed types.
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import rewind_catchup as rc  # noqa: E402
from scripts import rewind_scraper as rs  # noqa: E402
from scripts import rewind_timeline_backfill as bf  # noqa: E402


def _make_db(path: Path) -> Path:
    conn = sqlite3.connect(str(path))
    try:
        conn.executescript(rs.SCHEMA)
        conn.commit()
    finally:
        conn.close()
    return path


def _insert(path: Path, rows: list[tuple]) -> None:
    conn = sqlite3.connect(str(path))
    try:
        conn.executemany(
            "INSERT INTO matches (match_id, platform, queue_id, game_mode, "
            "has_stats, has_timeline) VALUES (?,?,?,?,?,0)", rows)
        conn.commit()
    finally:
        conn.close()


def _queued(path: Path) -> list[str]:
    conn = sqlite3.connect(str(path))
    try:
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                        "AND name='fetch_retry'").fetchone() is None:
            return []
        return [r[0] for r in conn.execute(
            "SELECT match_id FROM fetch_retry ORDER BY match_id")]
    finally:
        conn.close()


# --- S144-T-1284 / 1285: bad --db, stderr ERROR lines --------------------

def test_directory_db_exits_2_in_dry_run(tmp_path, capsys):
    assert bf.main(["--db", str(tmp_path), "--dry-run"]) == 2
    out, err = capsys.readouterr()
    assert "ERROR" in err
    assert "ERROR" not in out


def test_directory_db_exits_2_in_apply(tmp_path, capsys):
    assert bf.main(["--db", str(tmp_path)]) == 2
    out, err = capsys.readouterr()
    assert "ERROR" in err
    assert "ERROR" not in out


def test_missing_db_error_goes_to_stderr(tmp_path, capsys):
    missing = tmp_path / "absent.db"
    assert bf.main(["--db", str(missing)]) == 2
    out, err = capsys.readouterr()
    assert "ERROR: no database at" in err
    assert "ERROR" not in out
    assert not missing.exists()


def test_non_database_file_dry_run_is_one_error_line(tmp_path, capsys):
    junk = tmp_path / "junk.db"
    junk.write_bytes(b"this is not a sqlite database at all" * 40)
    assert bf.main(["--db", str(junk), "--dry-run"]) == 1
    out, err = capsys.readouterr()
    assert err.count("ERROR") == 1
    assert "Traceback" not in err
    assert "ERROR" not in out


def test_table_less_db_dry_run_is_one_error_line(tmp_path, capsys):
    empty = tmp_path / "empty.db"
    conn = sqlite3.connect(str(empty))
    conn.execute("CREATE TABLE other (x INTEGER)")
    conn.commit()
    conn.close()
    assert bf.main(["--db", str(empty), "--dry-run"]) == 1
    out, err = capsys.readouterr()
    assert err.count("ERROR") == 1
    assert "ERROR" not in out


def test_table_less_db_apply_error_goes_to_stderr(tmp_path, capsys):
    empty = tmp_path / "empty.db"
    conn = sqlite3.connect(str(empty))
    conn.execute("CREATE TABLE other (x INTEGER)")
    conn.commit()
    conn.close()
    assert bf.main(["--db", str(empty)]) == 1
    out, err = capsys.readouterr()
    assert "ERROR: backfill failed, rolled back" in err
    assert "ERROR" not in out


# --- S144-T-1286: classify runs inside the write transaction --------------

def test_apply_classifies_under_the_write_lock(tmp_path, monkeypatch):
    db = _make_db(tmp_path / "rewind_history.db")
    _insert(db, [("NA1_1", "NA1", 420, "CLASSIC", 1)])
    seen: dict = {}
    real_classify = bf.classify

    def _probe(conn):
        seen["in_transaction"] = conn.in_transaction
        other = sqlite3.connect(str(db), timeout=0)
        try:
            other.execute("BEGIN IMMEDIATE")
            other.rollback()
            seen["other_writer_got_lock"] = True
        except sqlite3.OperationalError:
            seen["other_writer_got_lock"] = False
        finally:
            other.close()
        return real_classify(conn)

    monkeypatch.setattr(bf, "classify", _probe)
    assert bf.main(["--db", str(db)]) == 0
    assert seen == {"in_transaction": True, "other_writer_got_lock": False}
    assert _queued(db) == ["NA1_1"]


def test_apply_lock_busy_is_rolled_back_error(tmp_path, monkeypatch, capsys):
    db = _make_db(tmp_path / "rewind_history.db")
    _insert(db, [("NA1_1", "NA1", 420, "CLASSIC", 1)])
    holder = sqlite3.connect(str(db))
    holder.execute("BEGIN IMMEDIATE")
    monkeypatch.setattr(bf, "CONNECT_TIMEOUT_S", 0.0)
    try:
        rc_code = bf.main(["--db", str(db)])
    finally:
        holder.rollback()
        holder.close()
    out, err = capsys.readouterr()
    assert rc_code == 1
    assert "ERROR: backfill failed, rolled back" in err
    assert _queued(db) == []


# --- S144-T-1287: never re-create a vanished DB ---------------------------

class _AlwaysFile(type(Path())):
    def is_file(self, *a, **k):  # noqa: ARG002
        return True

    def exists(self, *a, **k):  # noqa: ARG002
        return True


def test_apply_never_creates_a_vanished_db(tmp_path, monkeypatch, capsys):
    gone = tmp_path / "vanished.db"
    monkeypatch.setattr(bf, "Path", _AlwaysFile)
    assert bf.main(["--db", str(gone)]) == 1
    _out, err = capsys.readouterr()
    assert "ERROR" in err
    assert not gone.exists()


# --- S144-T-1288: junk cells ----------------------------------------------

def test_non_integer_queue_id_is_unknown_not_a_candidate(tmp_path):
    db = _make_db(tmp_path / "rewind_history.db")
    _insert(db, [
        ("NA1_TXT", "NA1", "abc", "CLASSIC", 1),
        ("NA1_REAL", "NA1", 2400.5, "KIWI_LIKE", 1),
        ("NA1_BLOB", "NA1", b"\x01", "CLASSIC", 1),
        ("NA1_SR", "NA1", 420, "CLASSIC", 1),
    ])
    conn = sqlite3.connect(str(db))
    try:
        report = bf.classify(conn)
    finally:
        conn.close()
    assert [c["match_id"] for c in report["candidates"]] == ["NA1_SR"]
    assert sorted(report["excluded_unknown_queue"]) == [
        "NA1_BLOB", "NA1_REAL", "NA1_TXT"]


def test_junk_has_stats_is_no_stats(tmp_path):
    db = _make_db(tmp_path / "rewind_history.db")
    _insert(db, [
        ("NA1_TXT", "NA1", 420, "CLASSIC", "no"),
        ("NA1_NULL", "NA1", 420, "CLASSIC", None),
        ("NA1_OK", "NA1", 420, "CLASSIC", 1),
    ])
    conn = sqlite3.connect(str(db))
    try:
        report = bf.classify(conn)
    finally:
        conn.close()
    assert [c["match_id"] for c in report["candidates"]] == ["NA1_OK"]
    assert sorted(report["excluded_no_stats"]) == ["NA1_NULL", "NA1_TXT"]


def test_mixed_game_mode_types_never_crash_the_report(tmp_path, capsys):
    db = _make_db(tmp_path / "rewind_history.db")
    _insert(db, [
        ("NA1_A", "NA1", 420, "CLASSIC", 1),
        ("NA1_B", "NA1", 420, b"CLASSIC", 1),
        ("NA1_C", "NA1", 420, 7, 1),
    ])
    assert bf.main(["--db", str(db), "--dry-run"]) == 0
    out, err = capsys.readouterr()
    assert "candidates (re-fetch): 3" in out
    assert err == ""
    conn = sqlite3.connect(str(db))
    try:
        modes = sorted(c["game_mode"] for c in bf.classify(conn)["candidates"])
    finally:
        conn.close()
    # game_mode has TEXT affinity: the int 7 is stored as the text "7"; only
    # the BLOB stays non-text and reads as no mode.
    assert modes == ["", "7", "CLASSIC"]


def test_mixed_rows_apply_enqueues_only_judgeable(tmp_path, capsys):
    db = _make_db(tmp_path / "rewind_history.db")
    _insert(db, [
        ("NA1_TXT", "NA1", "abc", "CLASSIC", 1),
        ("NA1_B", "NA1", 420, b"CLASSIC", 1),
        ("NA1_SR", "NA1", 420, "CLASSIC", 1),
        ("NA1_K", "NA1", 2400, "KIWI", 1),
    ])
    assert bf.main(["--db", str(db)]) == 0
    capsys.readouterr()
    assert _queued(db) == ["NA1_B", "NA1_SR"]


# --- characterization: valid rows behave as before -----------------------

def test_event_mode_by_mode_with_integer_queue_still_excluded(tmp_path):
    db = _make_db(tmp_path / "rewind_history.db")
    _insert(db, [("NA1_K", "NA1", 450, "KIWI", 1),
                 ("NA1_Q", "NA1", 2400, "CLASSIC", 1)])
    conn = sqlite3.connect(str(db))
    try:
        report = bf.classify(conn)
    finally:
        conn.close()
    assert report["candidates"] == []
    assert sorted(report["excluded_event_mode"]) == ["NA1_K", "NA1_Q"]
    assert frozenset({2400}) == rc.EVENT_MODE_NO_TIMELINE_QUEUES
