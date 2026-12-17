"""True-audit pins for agents/agent3_testing/suite/_smoke_agent1.py (S144-T-2331..2335).

The Agent 1 scheduler smoke is a manual build-validation script (not collected
by pytest - the leading underscore). Each test below pins one audited weakness:

  * S144-T-2331 - the queue log went into ``tempfile.mkdtemp()`` and was never
    removed, so every run left a ``tmp*/q.jsonl`` + ``q.jsonl.lock`` pair behind.
  * S144-T-2332 - both Scheduler instances started the hourly daemon compactor
    thread and nothing stopped it.
  * S144-T-2333 - a restored or approved task that is ABSENT (``get`` -> None)
    crashed the smoke with AttributeError instead of printing a FAIL line and
    the "N/M cases OK" summary.
  * S144-T-2334 - dispatch #2 was checked by op only; t3 and t5 are both
    ``push-web-ui`` at priority 30, so a broken FIFO tie-break passed. A
    dead-lettered task being dispatched was never checked at all.
  * S144-T-2335 - ``python agents/agent3_testing/suite/_smoke_agent1.py`` from
    the repo root died with ModuleNotFoundError: No module named 'agents'.
  * S144-T-2336 - the scheduler was handed the process-wide agent0
    ``evaluate`` singleton, whose repeat window made a second run in one
    process a false FAIL and leaked the smoke's tasks into that singleton.
"""
from __future__ import annotations

import importlib
import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import pytest

from agents.agent1_lead import Scheduler, TaskStatus

REPO = Path(__file__).resolve().parent.parent
SMOKE = REPO / "agents" / "agent3_testing" / "suite" / "_smoke_agent1.py"
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@pytest.fixture
def smoke(monkeypatch, tmp_path):
    """The smoke module, with tempfile rooted in a fresh, empty directory."""
    base = tmp_path / "tmproot"
    base.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(base))
    mod = importlib.import_module("agents.agent3_testing.suite._smoke_agent1")
    return mod, base


def _compactors() -> set[threading.Thread]:
    return {t for t in threading.enumerate() if t.name == "agent1-compact" and t.is_alive()}


def test_clean_run_passes(smoke, capsys):
    mod, _base = smoke
    assert mod.main() == 0
    out = capsys.readouterr().out
    assert "FAIL" not in out
    assert "cases OK" in out


def test_run_leaves_no_temp_dir_behind(smoke):
    # S144-T-2331
    mod, base = smoke
    assert mod.main() == 0
    assert list(base.iterdir()) == []


def test_run_leaves_no_compactor_thread_running(smoke):
    # S144-T-2332
    mod, _base = smoke
    before = _compactors()
    assert mod.main() == 0
    assert _compactors() - before == set()


def test_absent_task_is_a_fail_line_not_a_crash(smoke, monkeypatch, capsys):
    # S144-T-2333: get() returning None must read FAIL, exit 1, with the summary.
    mod, base = smoke

    class _Lossy(Scheduler):
        def get(self, task_id):
            return None

    monkeypatch.setattr(mod, "Scheduler", _Lossy)
    assert mod.main() == 1
    out = capsys.readouterr().out
    assert "FAIL approved->ready" in out
    assert "FAIL restore t1 status" in out
    assert "cases OK" in out
    assert list(base.iterdir()) == []


def test_fifo_tie_break_regression_is_caught(smoke, monkeypatch, capsys):
    # S144-T-2334: hand out the LATER-filed push-web-ui (t5) before t3.
    mod, _base = smoke

    class _TieFlip(Scheduler):
        def next_ready(self):
            got = super().next_ready()
            if got is not None and got.op == "push-web-ui":
                others = [t for t in self.list_by_status(TaskStatus.READY)
                          if t.op == "push-web-ui"]
                if others:
                    return others[-1]
            return got

    monkeypatch.setattr(mod, "Scheduler", _TieFlip)
    assert mod.main() == 1
    assert "FAIL dispatch#2" in capsys.readouterr().out


def test_dead_letter_dispatch_is_caught(smoke, monkeypatch, capsys):
    # S144-T-2334: once the READY set is drained, a dead-lettered task must
    # never come out of next_ready.
    mod, _base = smoke

    class _DeadLeak(Scheduler):
        def next_ready(self):
            got = super().next_ready()
            if got is None:
                dead = self.list_by_status(TaskStatus.DEAD_LETTER)
                if dead:
                    return dead[0]
            return got

    monkeypatch.setattr(mod, "Scheduler", _DeadLeak)
    assert mod.main() == 1
    assert "FAIL drained" in capsys.readouterr().out


def test_back_to_back_runs_both_pass_and_spare_the_shared_evaluator(smoke):
    # S144-T-2336: the module-level agent0 ``evaluate`` singleton keeps a
    # 3-in-60s repeat window, so a second run in one process saw t3 rejected
    # (retry_pending) and failed four cases; it also polluted that singleton
    # for every other caller in the process.
    from agents.agent0_gatekeeper import evaluator as ev

    mod, _base = smoke
    before = ev._default_eval
    assert mod.main() == 0
    assert mod.main() == 0
    assert mod.main() == 0
    assert ev._default_eval is before


def test_runs_as_a_script_from_the_repo_root(tmp_path):
    # S144-T-2335 (and S144-T-2331 again, across a real process boundary).
    base = tmp_path / "tmproot"
    base.mkdir()
    env = dict(os.environ)
    for key in ("TMPDIR", "TEMP", "TMP"):
        env[key] = str(base)
    proc = subprocess.run(
        [sys.executable, str(SMOKE)],
        cwd=str(REPO), env=env, capture_output=True, text=True,
        timeout=120, creationflags=_NO_WINDOW, check=False,
    )
    assert proc.returncode == 0, proc.stderr[-2000:]
    assert "cases OK" in proc.stdout
    assert list(base.iterdir()) == []
