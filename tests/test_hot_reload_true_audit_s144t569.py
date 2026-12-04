"""True-audit pins for core/hot_reload.py change detection (s144 cycle 569).

The watcher restarts the RC process (restart_trigger.txt) when a module RC
loaded changes on disk. Three defects, each measured red at main 4f6101565c0f
before the fix:

S144-T-2269  A re-save within 0.5 s of the mtime the last scan saw was never a
             change (``mtime > known + 0.5``). An editor that writes a file in
             two steps, or a formatter run right after a save, leaves the
             first scan holding a half-written file: it fails to compile, the
             pending restart is dropped ("the fixing edit triggers on its
             own"), and the fixing write 0.3 s later never triggers - RC keeps
             running the stale module. A file restored to an OLDER mtime (a
             backup copy that keeps its timestamp) was never a change either.
S144-T-2270  A watch directory that one scan could not list (a transient
             PermissionError on Windows, a delete-pending directory) dropped
             every file under it from ``known``; on the next scan each one
             was "new", and a new loaded file is a change, so an unchanged
             tree restarted RC (or, during a game, queued a restart for when
             the game ended).
S144-T-2271  The compile check was ``py_compile.compile``, which also WRITES a
             .pyc into __pycache__. A source that compiles but whose .pyc
             cannot be written (a read-only or locked __pycache__, a file
             named __pycache__) was reported as "py_compile failed", the
             pending restart was dropped and RC kept the stale module. The
             check also put the absolute checkout path into the status file.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import core.hot_reload as hr

_LIVE = "core/live.py"


def _write(root: Path, rel: str, text: str, mtime: float) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    os.utime(p, (mtime, mtime))


def _watcher(root: Path, *, scan=None, game=None):
    kwargs = {}
    if scan is not None:
        kwargs["scan"] = scan
    return hr.HotReloadWatcher(
        root,
        status_path=root / "ops" / "runtime" / "hot_reload.json",
        loaded=lambda: frozenset({_LIVE}),
        game=game if game is not None else (lambda: None),
        **kwargs,
    )


class _Scans:
    """Scripted scanner: answers the queued listings in order, then repeats."""

    def __init__(self, *answers: dict) -> None:
        self.answers = list(answers)

    def __call__(self, root: Path) -> dict:
        if len(self.answers) > 1:
            return dict(self.answers.pop(0))
        return dict(self.answers[0])


# -- S144-T-2269: every mtime move is a change -------------------------------

def test_fixing_resave_within_half_a_second_triggers(tmp_path):
    _write(tmp_path, _LIVE, "X = 1\n", 1_000.0)
    w = _watcher(tmp_path)
    # Half-written file: the scan sees it, the compile check refuses it.
    _write(tmp_path, _LIVE, "def broken(:\n", 1_010.0)
    assert w.tick() == "compile_failed"
    # The rest of the write lands 0.3 s later (mtime 1010.3).
    _write(tmp_path, _LIVE, "X = 2\n", 1_010.3)
    assert w.tick() == "triggered"
    assert (tmp_path / "restart_trigger.txt").exists()


def test_older_mtime_is_a_change(tmp_path):
    _write(tmp_path, _LIVE, "X = 1\n", 1_000.0)
    w = _watcher(tmp_path)
    _write(tmp_path, _LIVE, "X = 0\n", 500.0)
    assert w.tick() == "triggered"


def test_unchanged_mtime_stays_idle(tmp_path):
    _write(tmp_path, _LIVE, "X = 1\n", 1_000.0)
    w = _watcher(tmp_path)
    assert w.tick() == "idle"
    assert w.tick() == "idle"
    assert not (tmp_path / "restart_trigger.txt").exists()


# -- S144-T-2270: a listing gap is not a change ------------------------------

def test_file_missing_from_one_scan_is_not_new_when_it_returns(tmp_path):
    _write(tmp_path, _LIVE, "X = 1\n", 1_000.0)
    scans = _Scans({_LIVE: 1_000.0}, {}, {_LIVE: 1_000.0})
    w = _watcher(tmp_path, scan=scans)
    assert w.tick() == "idle"  # the listing of core/ failed this tick
    assert w.tick() == "idle"  # back, same mtime: nothing changed
    assert not (tmp_path / "restart_trigger.txt").exists()


def test_listing_gap_does_not_queue_a_restart_during_a_game(tmp_path):
    _write(tmp_path, _LIVE, "X = 1\n", 1_000.0)
    scans = _Scans({_LIVE: 1_000.0}, {}, {_LIVE: 1_000.0})
    w = _watcher(tmp_path, scan=scans, game=lambda: "lcu phase InProgress")
    assert w.tick() == "idle"
    assert w.tick() == "idle"
    assert w.pending == {}


def test_file_that_returns_with_a_new_mtime_is_a_change(tmp_path):
    _write(tmp_path, _LIVE, "X = 1\n", 1_000.0)
    scans = _Scans({_LIVE: 1_000.0}, {}, {_LIVE: 1_020.0})
    w = _watcher(tmp_path, scan=scans)
    assert w.tick() == "idle"
    assert w.tick() == "triggered"


def test_status_file_count_is_the_current_listing(tmp_path):
    _write(tmp_path, _LIVE, "X = 1\n", 1_000.0)
    scans = _Scans({_LIVE: 1_000.0}, {})
    w = _watcher(tmp_path, scan=scans)
    w.tick()
    assert w.known == {}


# -- S144-T-2271: the compile check writes nothing ---------------------------

def test_unwritable_pycache_does_not_block_a_valid_restart(tmp_path):
    _write(tmp_path, _LIVE, "X = 1\n", 1_000.0)
    w = _watcher(tmp_path)
    # A FILE where the cache directory would go: no .pyc can be written.
    (tmp_path / "core" / "__pycache__").write_text("", encoding="utf-8")
    _write(tmp_path, _LIVE, "X = 2\n", 1_010.0)
    assert w.tick() == "triggered"


def test_compile_check_leaves_no_bytecode_behind(tmp_path):
    _write(tmp_path, _LIVE, "X = 1\n", 1_000.0)
    w = _watcher(tmp_path)
    _write(tmp_path, _LIVE, "X = 2\n", 1_010.0)
    assert w.tick() == "triggered"
    assert not (tmp_path / "core" / "__pycache__").exists()


def test_failed_compile_status_names_no_absolute_path(tmp_path):
    _write(tmp_path, _LIVE, "X = 1\n", 1_000.0)
    w = _watcher(tmp_path)
    _write(tmp_path, _LIVE, "def broken(:\n", 1_010.0)
    assert w.tick() == "compile_failed"
    doc = json.loads((tmp_path / "ops" / "runtime" / "hot_reload.json")
                     .read_text(encoding="utf-8"))
    assert doc["last_compile"].startswith("FAILED: ")
    assert str(tmp_path) not in doc["last_compile"]
    assert tmp_path.as_posix() not in doc["last_compile"]


def test_parser_overflow_is_a_compile_failure_not_a_crash(tmp_path):
    # CPython answers MemoryError ("too complex to parse") for this source.
    _write(tmp_path, _LIVE, "X = 1\n", 1_000.0)
    w = _watcher(tmp_path)
    _write(tmp_path, _LIVE, "-" * 200_000 + "1\n", 1_010.0)
    assert w.tick() == "compile_failed"
    assert not (tmp_path / "restart_trigger.txt").exists()


def test_null_byte_and_bad_encoding_are_compile_failures(tmp_path):
    _write(tmp_path, _LIVE, "X = 1\n", 1_000.0)
    w = _watcher(tmp_path)
    p = tmp_path / _LIVE
    p.write_bytes(b"X = 1\x00\n")
    os.utime(p, (1_010.0, 1_010.0))
    assert w.tick() == "compile_failed"
    p.write_bytes(b"# -*- coding: bogus -*-\nX = 1\n")
    os.utime(p, (1_020.0, 1_020.0))
    assert w.tick() == "compile_failed"


def test_vanished_pending_file_is_a_compile_failure(tmp_path):
    _write(tmp_path, _LIVE, "X = 1\n", 1_000.0)
    scans = _Scans({_LIVE: 1_000.0}, {_LIVE: 1_010.0})
    w = _watcher(tmp_path, scan=scans)
    (tmp_path / _LIVE).unlink()
    assert w.tick() == "compile_failed"
    assert not (tmp_path / "restart_trigger.txt").exists()
