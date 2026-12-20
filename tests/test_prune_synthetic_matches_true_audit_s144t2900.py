"""scripts/prune_synthetic_matches.py first true-audit pass (S144-T-2900..2904).

Each test pins one defect the audit measured on the pre-fix file:

  S144-T-2900  The match-DB backup was ``shutil.copy2`` of the ``.db`` file
               alone. match_history.db is WAL (core/match_db.py sets it and it
               persists), so while RC holds a connection, committed rows live
               in ``-wal`` and the copy silently lacked them - the "backup"
               the prune promised could not restore what it deleted.
  S144-T-2901  A calibration line that is valid JSON but not an object
               (``[1]``, ``5``, ``null``) or whose ``champion`` is not a
               string raised AttributeError and aborted the whole prune. Such
               a line is ambiguous, so it is KEPT, like a non-JSON line.
  S144-T-2902  A DB without a ``matches`` table, a file that is not a
               database, or an unreadable (non-UTF-8) calibration file was a
               raw traceback. Now: one stderr line, exit 2, nothing written.
  S144-T-2903  "Deleted" was ``rows before - rows after``, so a row another
               writer inserted between the two counts was subtracted from the
               deletions. It is now the DELETE statements' own row count.
  S144-T-2904  A second run in the same second reused the epoch-suffixed
               backup name and ``copy2`` overwrote the earlier backup.
"""
from __future__ import annotations

import json
import pathlib
import sqlite3
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import prune_synthetic_matches as psm  # noqa: E402

_SCHEMA = (
    "CREATE TABLE matches (id INTEGER PRIMARY KEY AUTOINCREMENT, "
    "timestamp TEXT NOT NULL DEFAULT '', mode TEXT NOT NULL DEFAULT 'SR', "
    "champion TEXT DEFAULT '', game_time_s REAL DEFAULT 0)"
)


def _make_db(path: pathlib.Path, rows) -> None:
    conn = sqlite3.connect(str(path))
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute(_SCHEMA)
        conn.executemany(
            "INSERT INTO matches (champion, game_time_s) VALUES (?, ?)", rows)
        conn.commit()
    finally:
        conn.close()


def _champions(path: pathlib.Path) -> list:
    conn = sqlite3.connect(str(path))
    try:
        return [r[0] for r in conn.execute(
            "SELECT champion FROM matches ORDER BY id")]
    finally:
        conn.close()


def _backups(directory: pathlib.Path) -> list[pathlib.Path]:
    return sorted(p for p in directory.iterdir()
                  if ".bak-" in p.name and not p.name.endswith(("-wal", "-shm")))


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "match_history.db"
    _make_db(path, [("Quinn", 1800.0), ("Dark Star Vertical", 900.0),
                    ("", 0.0), ("Ahri", 1500.0)])
    monkeypatch.setattr(psm, "MATCH_DB", path)
    monkeypatch.setattr(psm, "DS_JSONL", tmp_path / "ds_calibration.jsonl")
    return path


# -- S144-T-2900 -------------------------------------------------------------

def test_backup_holds_rows_still_in_the_wal_of_a_live_holder(db):
    holder = sqlite3.connect(str(db))
    try:
        holder.execute("PRAGMA wal_autocheckpoint = 0")
        holder.execute(
            "INSERT INTO matches (champion, game_time_s) VALUES ('Vayne', 1200)")
        holder.commit()
        # The committed row is in -wal, not yet in the .db bytes.
        result = psm.prune_match_db(dry_run=False)
        (bak,) = _backups(db.parent)
        assert _champions(bak) == ["Quinn", "Dark Star Vertical", "", "Ahri",
                                   "Vayne"]
    finally:
        holder.close()
    assert result["deleted"] == 2
    assert _champions(db) == ["Quinn", "Ahri", "Vayne"]


def test_backup_is_a_standalone_database_file(db):
    psm.prune_match_db(dry_run=False)
    (bak,) = _backups(db.parent)
    conn = sqlite3.connect(str(bak))
    try:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        conn.close()


# -- S144-T-2901 -------------------------------------------------------------

@pytest.mark.parametrize("line", [
    "[1, 2]", "5", '"Quinn"', "null", "true",
    json.dumps({"champion": 7}),
    json.dumps({"champion": ["Quinn"]}),
    json.dumps({"champion": {"name": ""}}),
])
def test_a_wrong_shape_calibration_line_is_kept_not_a_crash(line):
    keep, drop = psm._split_synthetic([line])
    assert keep == [line]
    assert drop == []


def test_none_and_empty_champion_still_drop():
    lines = [json.dumps({"champion": None}), json.dumps({}),
             json.dumps({"champion": "  "})]
    keep, drop = psm._split_synthetic(lines)
    assert keep == []
    assert len(drop) == 3


def test_wrong_shape_lines_survive_a_real_prune(tmp_path, monkeypatch):
    log = tmp_path / "ds_calibration.jsonl"
    real = json.dumps({"champion": "Quinn"})
    odd = "[1]"
    synth = json.dumps({"champion": ""})
    log.write_bytes(("\n".join([real, odd, synth]) + "\n").encode("utf-8"))
    monkeypatch.setattr(psm, "DS_JSONL", log)
    result = psm.prune_ds_calibration(dry_run=False)
    assert log.read_bytes() == ("\n".join([real, odd]) + "\n").encode("utf-8")
    assert result == {"in": 3, "dropped": 1, "kept": 2}


# -- S144-T-2902 -------------------------------------------------------------

def _run_main(argv, capsys):
    rc = psm.main(argv)
    out = capsys.readouterr()
    return rc, out.out, out.err


def test_a_db_without_a_matches_table_is_exit_2_and_writes_nothing(
        tmp_path, monkeypatch, capsys):
    path = tmp_path / "match_history.db"
    conn = sqlite3.connect(str(path))
    conn.execute("CREATE TABLE other (x INTEGER)")
    conn.commit()
    conn.close()
    before = path.read_bytes()
    monkeypatch.setattr(psm, "MATCH_DB", path)
    monkeypatch.setattr(psm, "DS_JSONL", tmp_path / "ds_calibration.jsonl")
    rc, _out, err = _run_main([], capsys)
    assert rc == 2
    assert len(err.strip().splitlines()) == 1
    assert "Traceback" not in err
    assert path.read_bytes() == before
    assert _backups(tmp_path) == []


def test_a_file_that_is_not_a_database_is_exit_2(tmp_path, monkeypatch, capsys):
    path = tmp_path / "match_history.db"
    path.write_bytes(b"this is not sqlite" * 64)
    monkeypatch.setattr(psm, "MATCH_DB", path)
    monkeypatch.setattr(psm, "DS_JSONL", tmp_path / "ds_calibration.jsonl")
    rc, _out, err = _run_main([], capsys)
    assert rc == 2
    assert len(err.strip().splitlines()) == 1
    assert _backups(tmp_path) == []


def test_a_non_utf8_calibration_file_is_exit_2_and_untouched(
        db, monkeypatch, capsys):
    log = db.parent / "ds_calibration.jsonl"
    raw = b'{"champion": ""}\n\xff\xfe broken\n'
    log.write_bytes(raw)
    monkeypatch.setattr(psm, "DS_JSONL", log)
    rc, _out, err = _run_main(["--dry-run"], capsys)
    assert rc == 2
    assert len(err.strip().splitlines()) == 1
    assert log.read_bytes() == raw


def test_a_clean_run_is_exit_0(db, capsys):
    rc, _out, err = _run_main(["--dry-run"], capsys)
    assert rc == 0
    assert err == ""


# -- S144-T-2903 -------------------------------------------------------------

def test_deleted_counts_the_deletes_not_a_concurrent_insert(db):
    conn = sqlite3.connect(str(db))
    # Stands in for a concurrent writer: a row lands as the prune deletes.
    conn.execute(
        "CREATE TRIGGER t AFTER DELETE ON matches WHEN OLD.champion = '' "
        "BEGIN INSERT INTO matches (champion, game_time_s) "
        "VALUES ('Jinx', 1000); END")
    conn.commit()
    conn.close()
    result = psm.prune_match_db(dry_run=False)
    assert result["deleted"] == 2
    assert _champions(db) == ["Quinn", "Ahri", "Jinx"]


# -- S144-T-2904 -------------------------------------------------------------

def test_a_taken_backup_name_is_never_overwritten(tmp_path, monkeypatch):
    target = tmp_path / "x.jsonl"
    target.write_bytes(b"x\n")
    monkeypatch.setattr(psm.time, "time", lambda: 1000.0)
    first = psm.backup_path(target, "prune-synthetic")
    first.write_bytes(b"first")
    second = psm._fresh_backup_path(target, "prune-synthetic")
    assert second != first
    second.write_bytes(b"second")
    third = psm._fresh_backup_path(target, "prune-synthetic")
    assert third not in (first, second)
    assert first.read_bytes() == b"first"
    assert second.read_bytes() == b"second"


def test_two_db_prunes_in_one_second_keep_both_backups(db, monkeypatch):
    monkeypatch.setattr(psm.time, "time", lambda: 1000.0)
    psm.prune_match_db(dry_run=False)
    conn = sqlite3.connect(str(db))
    conn.execute(
        "INSERT INTO matches (champion, game_time_s) VALUES ('', 0)")
    conn.commit()
    conn.close()
    psm.prune_match_db(dry_run=False)
    baks = _backups(db.parent)
    assert len(baks) == 2
    assert sorted(len(_champions(b)) for b in baks) == [3, 4]


def test_a_rewrite_failure_after_the_db_prune_is_exit_1_one_line(
        db, monkeypatch, capsys):
    from core import polled_json
    log = db.parent / "ds_calibration.jsonl"
    log.write_bytes(b'{"champion": ""}\n')
    monkeypatch.setattr(psm, "DS_JSONL", log)

    def always_denied(src, dst):
        raise PermissionError(5, "Access is denied")

    monkeypatch.setattr(polled_json.os, "replace", always_denied)
    monkeypatch.setattr(polled_json.time, "sleep", lambda _s: None)
    rc, _out, err = _run_main([], capsys)
    assert rc == 1
    assert len(err.strip().splitlines()) == 1
    assert "Traceback" not in err
    assert _champions(db) == ["Quinn", "Ahri"]


def test_an_unreadable_log_refuses_before_the_db_is_pruned(
        db, monkeypatch, capsys):
    log = db.parent / "ds_calibration.jsonl"
    log.write_bytes(b"\xff\xfe broken\n")
    monkeypatch.setattr(psm, "DS_JSONL", log)
    rc, _out, _err = _run_main([], capsys)
    assert rc == 2
    assert _champions(db) == ["Quinn", "Dark Star Vertical", "", "Ahri"]
    assert _backups(db.parent) == []
