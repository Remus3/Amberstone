"""RM-2200 and S144-Q-511: five test sites let go of what they started.

Each one left a live resource behind, so Python raised a ResourceWarning at a
later garbage collection, often inside another test:

- ``_TmpJsonBase._use`` in test_carry_benchmarks.py, called twice by one test,
  dropped its first TemporaryDirectory without removing it;
- ``_child`` and ``_serve`` in test_release_qa_rel8.py ended their child by pid
  and never told the Popen object, which then read as still running;
- ``_reap`` in test_proc_tree_kill.py killed its worker without waiting for it;
- the dead-lock-holder test in test_loop_concurrency.py never closed the output
  pipe of the controller it started;
- the four callers of ``_make_wr_db`` in test_spell_autopush_e6.py never closed
  the in-memory database it opened for them (S144-Q-511).

Python warns about an unclosed database only from 3.13, and CI runs 3.12, so the
databases are asked whether they are closed instead.

These are checks of test code. The loopback 404 sockets of the same row are
covered by tests/test_httperror_close_p3.py.
"""
from __future__ import annotations

import gc
import os
import sqlite3
import subprocess
import sys
import unittest
import warnings

import pytest

from tests import test_carry_benchmarks as carry
from tests import test_loop_concurrency as loops
from tests import test_proc_tree_kill as tree
from tests import test_spell_autopush_e6 as spells

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
SLEEPER = "import time; time.sleep(120)"


def _leaks_from(action) -> list[str]:
    """The ResourceWarnings `action` leaves; garbage from earlier tests is dropped."""
    with warnings.catch_warnings(record=True):
        warnings.simplefilter("always")
        gc.collect()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        action()
        gc.collect()
    return [str(w.message) for w in caught if issubclass(w.category, ResourceWarning)]


def _sleeper() -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, "-c", SLEEPER], stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)


def test_positive_control_a_popen_dropped_while_running_is_seen():
    """Without this, an empty list below could mean the recorder sees nothing."""
    pids: list[int] = []

    def drop():
        pids.append(_sleeper().pid)

    try:
        leaks = _leaks_from(drop)
    finally:
        os.kill(pids[0], 9)
    assert [m for m in leaks if f"subprocess {pids[0]} is still running" in m], leaks


def test_a_second_carry_fixture_removes_the_first(monkeypatch):
    # Set to their own values, so a failure here cannot leave the reader patched.
    for name in ("CARRY_BENCHMARKS_PATH", "_cache"):
        monkeypatch.setattr(carry.cb, name, getattr(carry.cb, name))
    paths = []

    class Twice(carry._TmpJsonBase):
        def runTest(self):
            for n in (1, 2):
                self._use(carry._doc({"ARAM|all": carry._grp(n)}))
                paths.append(carry.cb.CARRY_BENCHMARKS_PATH)

    real = carry.cb.CARRY_BENCHMARKS_PATH
    result = unittest.TestResult()
    leaks = _leaks_from(lambda: Twice().run(result))
    assert result.wasSuccessful(), result.errors + result.failures
    assert len(set(paths)) == 2
    assert [p for p in paths if p.parent.exists()] == []
    assert real == carry.cb.CARRY_BENCHMARKS_PATH, "a patch outlived the test"
    assert leaks == []


def test_release_qa_child_is_reaped():
    pytest.importorskip("psutil")
    from tests import test_release_qa_rel8 as rel8

    codes = []

    def run():
        with rel8._child(rel8.IDLE) as (proc, line):
            assert line == "ready"
            assert proc.poll() is None
        codes.append(proc.returncode)
        assert proc.stdout.closed

    assert _leaks_from(run) == []
    assert codes != [None]


def test_release_qa_fake_loop_is_reaped(tmp_path):
    pytest.importorskip("psutil")
    from tests import test_release_qa_rel8 as rel8

    def run():
        with rel8._serve(tmp_path, "--plain-http") as info:
            assert info["port"]

    assert _leaks_from(run) == []


def test_proc_tree_reap_waits_for_the_worker():
    pytest.importorskip("psutil")
    codes = []

    def run():
        proc = _sleeper()
        tree._reap(proc.pid, -1.0, proc)  # no process has this start time: no orphan
        codes.append(proc.returncode)

    assert _leaks_from(run) == []
    assert codes != [None]


def test_loop_controller_pipe_is_closed(tmp_path):
    leaks = _leaks_from(
        lambda: loops.test_controller_reclaims_a_lock_held_by_a_dead_pid(tmp_path))
    assert leaks == []


def _is_open(conn: sqlite3.Connection) -> bool:
    try:
        conn.execute("SELECT 1")
    except sqlite3.ProgrammingError:
        return False
    return True


def test_positive_control_an_unclosed_database_is_seen():
    conn = sqlite3.connect(":memory:")
    assert _is_open(conn)
    conn.close()
    assert not _is_open(conn)


@pytest.mark.parametrize(("case", "opens"), [
    (spells.HighestWrPairTests, 3), (spells.WrDataExposedTests, 1)])
def test_spell_winrate_databases_are_closed(monkeypatch, case, opens):
    opened = []
    real = spells._make_wr_db

    def counted(*args):
        opened.append(real(*args))
        return opened[-1]

    monkeypatch.setattr(spells, "_make_wr_db", counted)
    result = unittest.TestResult()
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(case)
    suite.run(result)
    assert result.wasSuccessful(), result.errors + result.failures
    assert len(opened) >= opens, "the tests no longer open a database: this check is empty"
    assert not any(map(_is_open, opened))
