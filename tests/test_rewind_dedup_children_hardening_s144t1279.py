"""S144-T-1279..1283 - scripts/rewind_dedup_children.py hardening (true-audit lane, s144 cycle 385).

Each test pins one audited weakness of the rewind_history.db duplicate-row repair tool:

* S144-T-1279: a match whose frames were written more than once but which carries NO event rows was
  reported "[EVENTS SKIPPED: copy count ambiguous]" and dedup_match returned False, although there is
  nothing to plan (gcd over zero groups is 0, which never equals the frame copy count).
* S144-T-1280: the DRY RUN (the default mode) let every sqlite3.Error escape as a traceback - a --db
  that is not a SQLite file, or a SQLite file without the rewind tables - while --apply caught the
  same class and returned 1. A --db naming a DIRECTORY passed the exists() check and crashed in
  sqlite3.connect in both modes.
* S144-T-1281: the module docstring said --apply works "per affected match, in ONE transaction"; the
  code holds ALL matches in one transaction (one commit after the loop), so an error on a later match
  rolls back the earlier ones. The test pins the all-or-nothing behaviour the docstring now states.
* S144-T-1282: column names read from PRAGMA table_info were spliced into SELECT DISTINCT / GROUP BY
  unquoted, so a column whose name is an SQL keyword (a later ALTER TABLE) broke every scan and apply.
* S144-T-1283: ERROR lines went to stdout; they now go to stderr so a caller piping the report still
  sees the failure.

Synthetic match ids only (RM-906).
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import rewind_catchup as rc  # noqa: E402
from scripts import rewind_dedup_children as dd  # noqa: E402
from scripts import rewind_scraper as rs  # noqa: E402


def _detail() -> dict:
    return {"info": {
        "queueId": 400, "gameMode": "CLASSIC", "gameDuration": 1800,
        "gameCreation": 1_700_000_000_000, "platformId": "NA1",
        "gameVersion": "16.14.1",
        "participants": [
            {"participantId": i, "puuid": f"P{i}", "teamId": 100 if i <= 5 else 200,
             "championName": f"C{i}", "kills": i}
            for i in range(1, 11)
        ],
        "teams": [{"teamId": 100, "win": True}, {"teamId": 200, "win": False}],
    }}


def _timeline(with_events: bool = True) -> dict:
    """3 frames x 10 participants = 30 frame rows; 2 event rows when with_events."""
    return {"info": {"frames": [
        {"timestamp": t,
         "participantFrames": {str(i): {"participantId": i, "totalGold": t + i}
                               for i in range(1, 11)},
         "events": ([{"type": "ITEM_PURCHASED", "timestamp": t + 5,
                      "participantId": 1, "itemId": 1055}]
                    if with_events and t else [])}
        for t in (0, 60000, 120000)
    ]}}


@pytest.fixture
def db_path(tmp_path, monkeypatch):
    path = tmp_path / "rewind_history.db"
    conn = sqlite3.connect(str(path))
    conn.executescript(rs.SCHEMA)
    conn.commit()
    conn.close()
    monkeypatch.setattr(rc, "STATE_PATH", tmp_path / "state.json")
    monkeypatch.setattr(rc, "DB_PATH", path)
    return path


def _seed(path: Path, mid: str, copies: int, *, with_events: bool = True) -> None:
    """Production pollution shape: participants, teams and timeline rows appended copies times."""
    conn = sqlite3.connect(str(path))
    tl = _timeline(with_events)
    rc.write_match(conn, mid, _detail(), tl)
    info = _detail()["info"]
    for _ in range(copies - 1):
        rs.insert_rows(conn, "participants",
                       [rs.parse_participant(p, mid) for p in info["participants"]])
        rs.insert_rows(conn, "teams", [rs.parse_team(t, mid) for t in info["teams"]])
        rc._insert_timeline_rows(conn, mid, tl)
    conn.commit()
    conn.close()


def _count(path: Path, table: str, mid: str) -> int:
    conn = sqlite3.connect(str(path))
    try:
        return conn.execute(f"SELECT COUNT(*) FROM {table} WHERE match_id=?",
                            (mid,)).fetchone()[0]
    finally:
        conn.close()


# --- S144-T-1279 ---------------------------------------------------------

def test_duplicated_frames_without_events_are_not_reported_skipped(db_path):
    _seed(db_path, "NA1_NOEV", 3, with_events=False)
    conn = sqlite3.connect(str(db_path))
    try:
        entry = dd.scan(conn)[0]
        assert entry["frames"] == (90, 30)
        assert entry["events"] == (0, 0)
        assert entry["events_skipped"] is False
        assert dd.dedup_match(conn, "NA1_NOEV", queue_refetch=False) is True
        conn.commit()
    finally:
        conn.close()
    assert _count(db_path, "timeline_frames", "NA1_NOEV") == 30


def test_apply_report_has_no_skip_marker_for_an_event_free_match(db_path, capsys):
    _seed(db_path, "NA1_NOEV", 2, with_events=False)
    assert dd.main(["--db", str(db_path), "--apply"]) == 0
    assert "EVENTS SKIPPED" not in capsys.readouterr().out


# --- S144-T-1280 + S144-T-1283 -------------------------------------------

@pytest.mark.parametrize("apply", [False, True], ids=["dry-run", "apply"])
def test_non_sqlite_file_is_an_error_line_not_a_traceback(tmp_path, apply, capsys):
    bogus = tmp_path / "not_a_db.db"
    bogus.write_bytes(b"this is not a sqlite database " * 64)
    argv = ["--db", str(bogus)] + (["--apply"] if apply else [])
    assert dd.main(argv) == 1
    captured = capsys.readouterr()
    assert "ERROR" in captured.err
    assert "ERROR" not in captured.out


@pytest.mark.parametrize("apply", [False, True], ids=["dry-run", "apply"])
def test_sqlite_file_without_rewind_tables_is_an_error_line(tmp_path, apply, capsys):
    other = tmp_path / "other.db"
    conn = sqlite3.connect(str(other))
    conn.execute("CREATE TABLE unrelated (x INTEGER)")
    conn.commit()
    conn.close()
    argv = ["--db", str(other)] + (["--apply"] if apply else [])
    assert dd.main(argv) == 1
    assert "ERROR" in capsys.readouterr().err


@pytest.mark.parametrize("apply", [False, True], ids=["dry-run", "apply"])
def test_db_path_naming_a_directory_is_refused(tmp_path, apply, capsys):
    argv = ["--db", str(tmp_path)] + (["--apply"] if apply else [])
    assert dd.main(argv) == 2
    captured = capsys.readouterr()
    assert "no database" in captured.err
    assert captured.out == ""


def test_missing_db_error_goes_to_stderr(tmp_path, capsys):
    assert dd.main(["--db", str(tmp_path / "absent.db")]) == 2
    captured = capsys.readouterr()
    assert "no database" in captured.err
    assert captured.out == ""


# --- S144-T-1281 ---------------------------------------------------------

def test_apply_is_all_or_nothing_across_matches(db_path, monkeypatch, capsys):
    _seed(db_path, "NA1_A", 3)
    _seed(db_path, "NA1_B", 3)
    real = dd.dedup_match
    calls: list[str] = []

    def failing_second(conn, match_id, *, queue_refetch):
        calls.append(match_id)
        if len(calls) == 2:
            raise sqlite3.OperationalError("injected failure on the second match")
        return real(conn, match_id, queue_refetch=queue_refetch)

    monkeypatch.setattr(dd, "dedup_match", failing_second)
    assert dd.main(["--db", str(db_path), "--apply"]) == 1
    assert calls == ["NA1_A", "NA1_B"]
    # The first match's deletes were rolled back with the second's failure.
    assert _count(db_path, "participants", "NA1_A") == 30
    assert _count(db_path, "timeline_frames", "NA1_A") == 90
    assert "rolled back" in capsys.readouterr().err


def test_docstring_states_one_transaction_for_all_matches():
    doc = dd.__doc__ or ""
    assert "per affected match, in ONE transaction" not in doc
    assert "ONE transaction" in doc


# --- S144-T-1282 ---------------------------------------------------------

def test_keyword_column_names_are_quoted(db_path):
    conn = sqlite3.connect(str(db_path))
    conn.execute('ALTER TABLE participants ADD COLUMN "order" INTEGER')
    conn.execute('ALTER TABLE timeline_events ADD COLUMN "group" TEXT')
    conn.commit()
    conn.close()
    _seed(db_path, "NA1_KW", 3)
    conn = rc.open_db_readonly(db_path)
    try:
        entry = dd.scan(conn)[0]
    finally:
        conn.close()
    assert entry["participants"] == (30, 10)
    assert entry["events"] == (6, 2)
    assert dd.main(["--db", str(db_path), "--apply"]) == 0
    assert _count(db_path, "participants", "NA1_KW") == 10
    assert _count(db_path, "timeline_events", "NA1_KW") == 2
    assert _count(db_path, "timeline_frames", "NA1_KW") == 30


def test_quote_ident_escapes_embedded_double_quotes():
    assert dd._quote_ident("plain") == '"plain"'
    assert dd._quote_ident('we"ird') == '"we""ird"'
