"""scripts/db_size_monitor.py, s144 true-audit cycle 830.

The size check the weekly health run calls. Each test names one fault of the
old script: the JSON was never written when it ran as documented, the breach
report died on a cp1252 pipe, and stores that were missing or unreadable read
as clean.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

import scripts.db_size_monitor as mon  # noqa: E402
from core.data_retention import DEFAULT_MAX_CACHE_BYTES  # noqa: E402


@pytest.fixture
def tree(tmp_path, monkeypatch):
    """Return a fake repo root holding one small file per limited store."""
    (tmp_path / "data" / "spend").mkdir(parents=True)
    (tmp_path / "logs").mkdir()
    (tmp_path / "data" / "rewind_history.db").write_bytes(b"r" * 10)
    (tmp_path / "data" / "riot_api_cache.db").write_bytes(b"c" * 20)
    (tmp_path / "data" / "spend" / "a.json").write_bytes(b"s" * 30)
    (tmp_path / "logs" / "a.log").write_bytes(b"l" * 40)
    monkeypatch.setattr(mon, "ROOT", tmp_path)
    monkeypatch.setattr(mon, "OUT", tmp_path / "out" / "db_sizes.json")
    return tmp_path


def _row(report, label):
    return next(r for r in report["rows"] if r["label"] == label)


# -- run as documented ---------------------------------------------------

def _copy_repo(tmp_path):
    """Return a minimal copy of the repo, so a real run writes only under tmp_path."""
    (tmp_path / "scripts").mkdir()
    shutil.copy(ROOT / "scripts" / "db_size_monitor.py", tmp_path / "scripts")
    shutil.copytree(ROOT / "core", tmp_path / "core", ignore=shutil.ignore_patterns("__pycache__"))
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "a.log").write_bytes(b"x" * 100)
    return tmp_path


def _run(repo, *args):
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONUTF8")}
    env["PYTHONIOENCODING"] = "cp1252"
    return subprocess.run(
        [sys.executable, "scripts/db_size_monitor.py", *args], cwd=repo, env=env, capture_output=True,
        timeout=120, check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def test_the_documented_command_writes_the_json(tmp_path):
    repo = _copy_repo(tmp_path)
    proc = _run(repo)
    assert proc.returncode == 0, proc.stderr
    assert proc.stderr == b""
    saved = json.loads((repo / "data" / "coach_reference" / "db_sizes.json").read_text(encoding="utf-8"))
    assert _row(saved, "logs")["bytes"] == 100


def test_a_breach_report_is_ascii_and_complete_on_a_cp1252_pipe(tmp_path):
    proc = _run(_copy_repo(tmp_path), "--no-write", "--max-logs-mb", "0")
    assert proc.returncode == 1
    assert proc.stderr == b""
    assert b"WARNING: 1 threshold breach(es):" in proc.stdout
    assert b"ok all sizes" not in proc.stdout
    assert b"over by" in proc.stdout
    assert proc.stdout.isascii()


# -- what is measured ----------------------------------------------------

def test_the_riot_api_cache_is_watched_at_the_shared_cap(tree):
    assert mon.DEFAULT_THRESHOLDS["riot_api_cache.db"] == DEFAULT_MAX_CACHE_BYTES
    report = mon.collect()
    assert _row(report, "data/riot_api_cache.db")["bytes"] == 20
    breaches = mon.evaluate(report, {"riot_api_cache.db": 19})
    assert [b["label"] for b in breaches] == ["data/riot_api_cache.db"]


def test_a_store_at_its_limit_is_not_a_breach_and_one_byte_more_is(tree):
    report = mon.collect()
    assert mon.evaluate(report, {"logs": 40}) == []
    assert mon.evaluate(report, {"logs": 39}) == [{"label": "logs", "bytes": 40, "threshold": 39, "over_by": 1}]


def test_every_threshold_key_is_evaluated(tree):
    breaches = mon.evaluate(mon.collect(), dict.fromkeys(mon.DEFAULT_THRESHOLDS, 0))
    assert len(breaches) == len(mon.DEFAULT_THRESHOLDS) == 4


@pytest.mark.parametrize("suffix", ["-wal", "-shm", "-journal"])
def test_sqlite_sidecars_count_towards_their_database(tree, suffix):
    (tree / "data" / f"rewind_history.db{suffix}").write_bytes(b"w" * 1000)
    assert _row(mon.collect(), "data/rewind_history.db")["bytes"] == 1010


def test_directories_are_summed_recursively(tree):
    (tree / "logs" / "old").mkdir()
    (tree / "logs" / "old" / "b.log").write_bytes(b"l" * 5)
    assert _row(mon.collect(), "logs")["bytes"] == 45


def test_paths_are_posix(tree):
    assert _row(mon.collect(), "data/rewind_history.db")["path"] == "data/rewind_history.db"


# -- unknown is not clean ------------------------------------------------

def _deny(monkeypatch, name, exc=PermissionError):
    real = os.stat

    def fake(path, *a, **kw):
        if isinstance(path, (str, os.PathLike)) and Path(path).name == name:
            raise exc(13, "denied")
        return real(path, *a, **kw)
    monkeypatch.setattr(mon.os, "stat", fake)


def test_an_unreadable_database_is_not_clean(tree, monkeypatch, capsys):
    _deny(monkeypatch, "rewind_history.db")
    assert mon.main([]) == 2
    out = capsys.readouterr().out
    assert "ok all sizes" not in out
    assert "WARNING: data/rewind_history.db could not be measured:" in out
    assert "? data/rewind_history.db" in out
    assert _row(json.loads(mon.OUT.read_text(encoding="utf-8")), "data/rewind_history.db")["error"]


def test_an_unreadable_file_in_a_directory_is_not_clean(tree, monkeypatch):
    (tree / "logs" / "b.log").write_bytes(b"l" * 5)
    _deny(monkeypatch, "b.log")
    row = _row(mon.collect(), "logs")
    assert (row["bytes"], bool(row["error"])) == (40, True)
    assert mon.main(["--no-write"]) == 2


def test_an_unlistable_directory_is_not_clean(tree, monkeypatch):
    real = os.scandir

    def fake(path):
        if Path(path).name == "spend":
            raise PermissionError(13, "denied")
        return real(path)
    monkeypatch.setattr(os, "scandir", fake)
    assert _row(mon.collect(), "data/spend")["error"]
    assert mon.main(["--no-write"]) == 2


def test_a_file_that_vanishes_during_the_walk_is_not_an_error(tree, monkeypatch):
    (tree / "logs" / "gone.log").write_bytes(b"l")
    _deny(monkeypatch, "gone.log", FileNotFoundError)
    row = _row(mon.collect(), "logs")
    assert (row["bytes"], row["error"]) == (40, None)


def test_a_breach_wins_over_an_unreadable_store(tree, monkeypatch, capsys):
    _deny(monkeypatch, "rewind_history.db")
    assert mon.main(["--no-write", "--max-logs-mb", "0"]) == 1
    assert "could not be measured" in capsys.readouterr().out


def test_a_store_over_its_limit_is_reported_once_even_when_part_of_it_is_unreadable(tree, monkeypatch, capsys):
    (tree / "logs" / "b.log").write_bytes(b"l")
    _deny(monkeypatch, "b.log")
    assert mon.main(["--no-write", "--max-logs-mb", "0"]) == 1
    assert "could not be measured" not in capsys.readouterr().out


def test_a_folder_that_vanishes_during_the_walk_is_not_an_error(tree, monkeypatch):
    (tree / "logs" / "old").mkdir()
    real = os.scandir

    def fake(path):
        if Path(path).name == "old":
            raise FileNotFoundError(2, "gone")
        return real(path)
    monkeypatch.setattr(os, "scandir", fake)
    row = _row(mon.collect(), "logs")
    assert (row["bytes"], row["error"]) == (40, None)


def test_a_non_ascii_error_text_is_still_printed_as_ascii(tree, monkeypatch, capsys):
    real = os.stat

    def fake(path, *a, **kw):
        if isinstance(path, (str, os.PathLike)) and Path(path).name == "rewind_history.db":
            raise PermissionError(13, "acc\u00e8s refus\u00e9")
        return real(path, *a, **kw)
    monkeypatch.setattr(mon.os, "stat", fake)
    assert mon.main(["--no-write"]) == 2
    out = capsys.readouterr().out
    assert out.isascii()
    assert "acc\\xe8s" in out


def test_an_unreadable_store_without_a_limit_does_not_change_the_verdict(tree, monkeypatch):
    (tree / "data" / "decisions.db").write_bytes(b"d")
    _deny(monkeypatch, "decisions.db")
    assert mon.main(["--no-write"]) == 0


def test_no_store_at_all_is_not_clean(tmp_path, monkeypatch, capsys):
    """The cloud run in a fresh clone reported 'Clean sweep' over eight missing stores."""
    monkeypatch.setattr(mon, "ROOT", tmp_path)
    assert mon.main(["--no-write"]) == 2
    out = capsys.readouterr().out
    assert "ok all sizes" not in out
    assert "nothing to check" in out


def test_one_missing_store_is_marked_and_stays_clean(tree, capsys):
    (tree / "data" / "riot_api_cache.db").unlink()
    assert mon.main(["--no-write"]) == 0
    out = capsys.readouterr().out
    assert "x data/riot_api_cache.db" in out
    assert "ok all sizes under threshold." in out


# -- command line --------------------------------------------------------

@pytest.mark.parametrize("flag", ["--max-rewind-gb", "--max-cache-gb", "--max-logs-mb", "--max-spend-mb"])
@pytest.mark.parametrize("value", ["nan", "inf", "-1", "1e308", "x"])
def test_a_junk_limit_is_refused(tree, capsys, flag, value):
    with pytest.raises(SystemExit) as exc:
        mon.main(["--no-write", f"{flag}={value}"])
    assert exc.value.code == 2
    assert flag in capsys.readouterr().err


@pytest.mark.parametrize(("flag", "key", "unit"), [
    ("--max-rewind-gb", "rewind_history.db", 1024 ** 3), ("--max-cache-gb", "riot_api_cache.db", 1024 ** 3),
    ("--max-logs-mb", "logs", 1024 ** 2), ("--max-spend-mb", "data/spend", 1024 ** 2)])
def test_each_flag_sets_its_own_limit(tree, capsys, flag, key, unit):
    assert mon.main(["--no-write", "--json", flag, "1.5"]) == 0
    limits = json.loads(capsys.readouterr().out)["thresholds"]
    assert limits == {**mon.DEFAULT_THRESHOLDS, key: 1.5 * unit}


def test_a_failed_write_is_reported_and_is_not_exit_0(tree, monkeypatch, capsys):
    def fail(*_a, **_kw):
        raise PermissionError(13, "denied")
    monkeypatch.setattr(mon, "atomic_write_json", fail)
    assert mon.main([]) == 2
    got = capsys.readouterr()
    assert "denied" in got.err
    assert "logs" in got.out
    assert mon.main(["--max-logs-mb", "0"]) == 1


def test_no_write_leaves_the_file_alone(tree):
    assert mon.main(["--no-write"]) == 0
    assert not mon.OUT.exists()


def test_json_mode_prints_only_the_report_it_saved(tree, capsys):
    assert mon.main(["--json", "--max-logs-mb", "0"]) == 1
    printed = json.loads(capsys.readouterr().out)
    assert printed == json.loads(mon.OUT.read_text(encoding="utf-8"))
    assert [b["label"] for b in printed["breaches"]] == ["logs"]


@pytest.mark.parametrize(("size", "text"), [(0, "0.00 B"), (1023, "1023.00 B"), (1024, "1.00 KB"),
                                           (1024 ** 5, "1024.00 TB")])
def test_fmt(size, text):
    assert mon._fmt(size).strip() == text
