"""Lane 8 true-audit of tools/rofl_tracked_backfill.py (s144 cycle 528).

The CLI writes tracked_* into rewind_history.db from .rofl stats sidecars it
did not author. Pinned here:

* S144-T-2058: --dry-run and --commit together is a usage error, never a
  silent commit (the explicit dry-run used to lose to --commit).
* S144-T-2059: an empty or blank --db / --archive is a usage error, never a
  silent fall back to the LIVE default database or archive.
* S144-T-2060: a sqlite or OS error (a non-database file at --db, a failed
  extraction scan) is one ERROR line on stderr and exit 1, as the docstring
  promised, never a traceback; a programming error still raises.
* S144-T-2061: every printed line is 7-bit printable ASCII, so a sidecar
  string carrying a control character cannot forge an output line or send a
  terminal escape, and a cp1252 stdout cannot raise UnicodeEncodeError after
  the commit already landed.
* S144-T-2062: replays that failed to extract make the exit non-zero and are
  named, like an unusable sidecar already does.
"""
from __future__ import annotations

import io
import sqlite3

import pytest

from core import rofl_archive, rofl_stats_backfill
from tests.test_rofl_stats_backfill import (
    OPERATOR,
    _hermetic_db,
    _lobby_with_operator,
    _match_row,
    _seed_match,
    _write_sidecar,
)
from tools import rofl_tracked_backfill as tool


@pytest.fixture
def seeded(tmp_path, monkeypatch):
    """A hermetic DB with one tracked-NULL row and one good sidecar."""
    monkeypatch.setattr(rofl_stats_backfill, "DEFAULT_ACCOUNTS", [OPERATOR])
    db = _hermetic_db(tmp_path)
    players = _lobby_with_operator()
    _seed_match(db, "NA1_1", 2400, "KIWI", players)
    archive = tmp_path / "arch"
    _write_sidecar(archive / "stats", "NA1_1", players)
    return db, archive


def _fake_report(**over):
    report = {
        "updated": [], "skipped_no_operator": [], "skipped_already_filled": [],
        "net_new": [], "unresolved_champions": [], "failed": [],
    }
    report.update(over)
    return report


# --- characterization (green before and after) -------------------------------

def test_default_is_a_dry_run_that_leaves_the_row_null(seeded, capsys):
    db, archive = seeded
    code = tool.main(["--archive", str(archive), "--db", str(db), "--no-extract"])
    assert code == 0
    assert _match_row(db, "NA1_1")["tracked_champion_name"] is None
    assert "DRY-RUN" in capsys.readouterr().out


def test_commit_fills_the_row_and_exits_zero(seeded, capsys):
    db, archive = seeded
    code = tool.main(
        ["--archive", str(archive), "--db", str(db), "--no-extract", "--commit"]
    )
    assert code == 0
    assert _match_row(db, "NA1_1")["tracked_champion_name"] == "Vayne"
    out = capsys.readouterr().out
    assert "updated=1" in out
    assert "  v NA1_1" in out


# --- S144-T-2058 --------------------------------------------------------------

def test_dry_run_and_commit_together_is_a_usage_error_and_writes_nothing(seeded):
    db, archive = seeded
    with pytest.raises(SystemExit) as exc:
        tool.main([
            "--archive", str(archive), "--db", str(db), "--no-extract",
            "--dry-run", "--commit",
        ])
    assert exc.value.code == 2
    assert _match_row(db, "NA1_1")["tracked_champion_name"] is None


# --- S144-T-2059 --------------------------------------------------------------

@pytest.mark.parametrize("blank", ["", "   ", "\t"])
def test_blank_db_is_a_usage_error_never_the_live_default(
        seeded, monkeypatch, blank):
    db, archive = seeded
    # Stand the seeded DB in for the live default: a blank --db must NOT
    # reach it, even with --commit.
    monkeypatch.setattr(tool, "_DEFAULT_DB", db)
    with pytest.raises(SystemExit) as exc:
        tool.main(["--archive", str(archive), "--db", blank, "--no-extract",
                   "--commit"])
    assert exc.value.code == 2
    assert _match_row(db, "NA1_1")["tracked_champion_name"] is None


@pytest.mark.parametrize("blank", ["", "  "])
def test_blank_archive_is_a_usage_error_never_the_default_archive(
        seeded, monkeypatch, blank):
    db, archive = seeded
    monkeypatch.setattr(rofl_archive, "default_archive_dir", lambda: archive)
    calls = []
    monkeypatch.setattr(rofl_archive, "extract_archive",
                        lambda *a, **k: calls.append(a))
    with pytest.raises(SystemExit) as exc:
        tool.main(["--archive", blank, "--db", str(db), "--commit"])
    assert exc.value.code == 2
    assert calls == []
    assert _match_row(db, "NA1_1")["tracked_champion_name"] is None


def test_omitted_db_and_archive_still_use_the_defaults(seeded, monkeypatch):
    db, archive = seeded
    monkeypatch.setattr(tool, "_DEFAULT_DB", db)
    monkeypatch.setattr(rofl_archive, "default_archive_dir", lambda: archive)
    assert tool.main(["--no-extract", "--commit"]) == 0
    assert _match_row(db, "NA1_1")["tracked_champion_name"] == "Vayne"


# --- S144-T-2060 --------------------------------------------------------------

def test_non_database_file_is_one_error_line_and_exit_1(tmp_path, capsys):
    bad = tmp_path / "not.db"
    bad.write_bytes(b"this is not a sqlite database at all " * 40)
    archive = tmp_path / "arch"
    _write_sidecar(archive / "stats", "NA1_1", _lobby_with_operator())
    code = tool.main(["--archive", str(archive), "--db", str(bad),
                      "--no-extract", "--commit"])
    assert code == 1
    captured = capsys.readouterr()
    err_lines = captured.err.strip().splitlines()
    assert len(err_lines) == 1
    assert err_lines[0].startswith("ERROR")
    assert "Traceback" not in captured.err


def test_extraction_os_error_is_one_error_line_and_no_backfill(
        seeded, monkeypatch, capsys):
    db, archive = seeded

    def boom(*_a, **_k):
        raise PermissionError(13, "denied", str(archive))

    called = []
    monkeypatch.setattr(rofl_archive, "extract_archive", boom)
    monkeypatch.setattr(rofl_stats_backfill, "backfill_tracked_summary",
                        lambda *a, **k: called.append(a))
    code = tool.main(["--archive", str(archive), "--db", str(db), "--commit"])
    assert code == 1
    assert called == []
    err = capsys.readouterr().err
    assert err.startswith("ERROR")
    assert "PermissionError" in err


def test_absent_db_is_reported_on_stderr_exit_1(tmp_path, capsys):
    code = tool.main(["--db", str(tmp_path / "missing.db"), "--no-extract",
                      "--archive", str(tmp_path)])
    assert code == 1
    captured = capsys.readouterr()
    assert "db absent" in captured.err
    assert "db absent" not in captured.out


def test_a_programming_error_is_not_swallowed(seeded, monkeypatch):
    db, archive = seeded

    def bug(*_a, **_k):
        raise KeyError("updated")

    monkeypatch.setattr(rofl_stats_backfill, "backfill_tracked_summary", bug)
    with pytest.raises(KeyError):
        tool.main(["--archive", str(archive), "--db", str(db), "--no-extract"])


# --- S144-T-2061 --------------------------------------------------------------

def _printable_ascii(text: str) -> bool:
    return all(ch == "\n" or 0x20 <= ord(ch) < 0x7F for ch in text)


def test_control_characters_in_sidecar_strings_cannot_forge_lines(
        seeded, monkeypatch, capsys):
    db, archive = seeded
    report = _fake_report(
        updated=["NA1_1\x1b[2J"],
        unresolved_champions=["NA1_2:Ka\n  v FORGED_ID"],
        net_new=["NA1_3\rOVERWRITE"],
        failed=[(str(archive / "stats" / "BAD\x07.json"), "bad\x1b]0;title\x07")],
    )
    monkeypatch.setattr(rofl_stats_backfill, "backfill_tracked_summary",
                        lambda *a, **k: report)
    code = tool.main(["--archive", str(archive), "--db", str(db), "--no-extract"])
    assert code == 2
    out = capsys.readouterr().out
    assert _printable_ascii(out), repr(out)
    lines = out.splitlines()
    # The forged "  v FORGED_ID" never becomes its own updated-row line.
    assert not any(line.startswith("  v FORGED_ID") for line in lines)
    assert sum(1 for line in lines if line.startswith("  v ")) == 1
    # The escaped forms are still legible.
    assert "\\x1b" in out
    assert "\\x0a" in out
    assert "\\x0d" in out


def test_unencodable_output_on_a_cp1252_stdout_never_tracebacks(
        seeded, monkeypatch):
    db, archive = seeded
    report = _fake_report(
        updated=["NA1_1"],
        unresolved_champions=["NA1_1:Kai\u2019Sa \u4e2d\u6587"],
    )
    monkeypatch.setattr(rofl_stats_backfill, "backfill_tracked_summary",
                        lambda *a, **k: report)
    raw = io.BytesIO()
    stream = io.TextIOWrapper(raw, encoding="cp1252", errors="strict")
    monkeypatch.setattr("sys.stdout", stream)
    code = tool.main(["--archive", str(archive), "--db", str(db), "--no-extract"])
    stream.flush()
    assert code == 0
    text = raw.getvalue().decode("ascii")
    assert "\\u2019" in text
    assert "\\u4e2d" in text


# --- S144-T-2062 --------------------------------------------------------------

def test_failed_extractions_make_the_exit_nonzero_and_are_named(
        seeded, monkeypatch, capsys):
    db, archive = seeded
    monkeypatch.setattr(
        rofl_archive, "extract_archive",
        lambda *a, **k: rofl_archive.ExtractResult(failed=["NA1_9"]),
    )
    code = tool.main(["--archive", str(archive), "--db", str(db), "--commit"])
    assert code == 2
    out = capsys.readouterr().out
    assert "NA1_9" in out
    # The good sidecar in the same run still landed.
    assert _match_row(db, "NA1_1")["tracked_champion_name"] == "Vayne"


def test_failed_extractions_with_no_stats_dir_still_exit_nonzero(
        tmp_path, monkeypatch, capsys):
    db = _hermetic_db(tmp_path)
    archive = tmp_path / "empty_arch"
    archive.mkdir()
    monkeypatch.setattr(
        rofl_archive, "extract_archive",
        lambda *a, **k: rofl_archive.ExtractResult(failed=["NA1_9"]),
    )
    code = tool.main(["--archive", str(archive), "--db", str(db)])
    assert code == 2
    assert "no sidecars to read" in capsys.readouterr().out


def test_no_stats_dir_and_no_failures_is_still_success(tmp_path, capsys):
    db = _hermetic_db(tmp_path)
    archive = tmp_path / "empty_arch"
    archive.mkdir()
    assert tool.main(["--archive", str(archive), "--db", str(db)]) == 0


def test_db_connection_is_never_left_open_after_an_error(tmp_path):
    """The error path must not leave the DB locked for the next run."""
    bad = tmp_path / "not.db"
    bad.write_bytes(b"x" * 4096)
    _write_sidecar(tmp_path / "stats", "NA1_1", _lobby_with_operator())
    assert tool.main(
        ["--archive", str(tmp_path), "--db", str(bad), "--no-extract"]
    ) == 1
    # Replacing the file only succeeds on Windows if no handle is open.
    bad.unlink()
    conn = sqlite3.connect(tmp_path / "fresh.db")
    conn.close()
