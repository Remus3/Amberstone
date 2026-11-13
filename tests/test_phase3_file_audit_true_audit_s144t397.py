"""True-audit (s144 cycle 397) of ``ops/phase3_file_audit.py``, the weekly cron shim.

Findings pinned here (S144-T-1335 .. S144-T-1340):

- T-1335 The shim built ``Scheduler()`` with the default hourly compactor, so a
  short-lived cron process started a daemon thread whose FIRST iteration may
  truncate and rewrite the shared ``task_queue.jsonl`` in place - and the
  interpreter kills a daemon thread at exit, mid-rewrite if it lost the race.
  The supervisor owns compaction; the shim must never start a compactor.
- T-1336 The skip check enumerated six statuses by hand. The docstring promises
  "a non-terminal audit task already exists" - a status the queue carries that
  is neither terminal nor in the hand list (a newer writer's status) filed a
  duplicate audit.
- T-1337 ``_log`` wrote ``fields`` raw, so an exception message carrying a
  newline split the one-line-per-run ops log.
- T-1338 An exception message carrying a lone surrogate raised
  UnicodeEncodeError inside the utf-8 append, ``_log`` swallowed it, and the
  error run - the one the log exists for - left NO line at all.
- T-1339 A failed rotation (a reader holding the log, WinError 5) raised out of
  ``_write_log_line`` before the append, so the line was lost.
- T-1340 ``print()`` ran BEFORE ``_log`` and was not guarded: a broken stdout
  after a successful filing lost the ``filed`` line and returned 1 with an
  ``error`` line for a task that WAS filed; on the error path a failing print
  escaped ``main()`` as a traceback.
"""
from __future__ import annotations

import io
import sys
from typing import TYPE_CHECKING

import agents.agent1_lead.scheduler as sched_mod
import ops.phase3_file_audit as pfa
from agents.agent1_lead import Scheduler, TaskStatus

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


class _FakeTask:
    def __init__(self, task_id: str, op: str, status: str, priority: int = 0) -> None:
        self.id = task_id
        self.op = op
        self.status = status
        self.priority = priority


def _point_log_at(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    log = tmp_path / "logs" / "phase3_file_audit.log"
    monkeypatch.setattr(pfa, "LOG_PATH", log)
    return log


def _real_queue(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Point the real Scheduler's default queue at tmp_path, never the live one."""
    queue = tmp_path / "state" / "task_queue.jsonl"
    queue.parent.mkdir(parents=True)
    monkeypatch.setattr(sched_mod, "QUEUE_LOG", queue)
    return queue


def _lines(log: Path) -> list[str]:
    return log.read_text(encoding="utf-8").splitlines()


# ----- T-1335: no compactor from a short-lived cron process ---------------


def test_shim_never_starts_the_queue_compactor(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    log = _point_log_at(monkeypatch, tmp_path)
    _real_queue(monkeypatch, tmp_path)
    started: list[object] = []
    monkeypatch.setattr(
        Scheduler, "_start_compactor", lambda self: started.append(self)
    )

    assert pfa.main() == 0
    assert started == [], "the cron shim must not start a queue compactor thread"
    assert "outcome=filed" in _lines(log)[0]


def test_shim_uses_the_scheduler_class_it_imports() -> None:
    """The compactor guard above patches the class the shim really builds."""
    assert pfa.Scheduler is Scheduler


# ----- characterization: the decision logic on a REAL scheduler -----------


def test_real_scheduler_files_once_then_skips(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    log = _point_log_at(monkeypatch, tmp_path)
    queue = _real_queue(monkeypatch, tmp_path)

    assert pfa.main() == 0
    assert pfa.main() == 0

    lines = _lines(log)
    assert len(lines) == 2
    assert "outcome=filed" in lines[0]
    assert "outcome=skip" in lines[1]
    assert "blocking_status=ready" in lines[1]
    reloaded = Scheduler(queue_log=queue, compact_interval_s=0)
    audits = reloaded.list_by_status(TaskStatus.READY)
    assert [t.op for t in audits] == [pfa.AUDIT_OP]
    assert audits[0].payload["trigger"] == "periodic-cron"
    assert audits[0].user_override is True


def test_a_completed_audit_does_not_block_the_next_one(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    log = _point_log_at(monkeypatch, tmp_path)
    queue = _real_queue(monkeypatch, tmp_path)
    s = Scheduler(queue_log=queue, compact_interval_s=0)
    done = s.file_task(op=pfa.AUDIT_OP, owner_agent="6", priority=0)
    s.complete(done.id)

    assert pfa.main() == 0
    assert "outcome=filed" in _lines(log)[0]


# ----- T-1336: any non-terminal status blocks, not just the hand list -----


def test_terminal_and_non_terminal_partition_every_known_status() -> None:
    known = {
        v for k, v in vars(TaskStatus).items()
        if not k.startswith("_") and isinstance(v, str)
    }
    assert set(pfa.NON_TERMINAL) | set(pfa.TERMINAL) == known
    assert not set(pfa.NON_TERMINAL) & set(pfa.TERMINAL)
    assert set(pfa.TERMINAL) == set(sched_mod._TERMINAL_STATUSES)


def test_an_unknown_non_terminal_status_blocks_a_duplicate(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    log = _point_log_at(monkeypatch, tmp_path)
    blocker = _FakeTask("t-newer-writer", pfa.AUDIT_OP, "paused_v2")
    filed: list[dict] = []

    class _Sched:
        def __init__(self, **_kw: object) -> None:
            pass

        def list_by_status(self, status: str) -> list[_FakeTask]:
            return [blocker] if status == "paused_v2" else []

        def snapshot(self) -> dict:
            return {"total": 1, "by_status": {"paused_v2": 1}}

        def file_task(self, **kw: object) -> _FakeTask:
            filed.append(kw)
            return _FakeTask("t-dup", pfa.AUDIT_OP, "ready")

    monkeypatch.setattr(pfa, "Scheduler", _Sched)

    assert pfa.main() == 0
    assert filed == [], "a non-terminal audit in an unknown status must block"
    line = _lines(log)[0]
    assert "outcome=skip" in line
    assert "blocking_status=paused_v2" in line


# ----- T-1337 / T-1338: the error line always lands, on one line ----------


def _raising_scheduler(monkeypatch: pytest.MonkeyPatch, exc: BaseException) -> None:
    class _Sched:
        def __init__(self, **_kw: object) -> None:
            raise exc

    monkeypatch.setattr(pfa, "Scheduler", _Sched)


def test_a_multiline_exception_message_is_one_log_line(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    log = _point_log_at(monkeypatch, tmp_path)
    _raising_scheduler(monkeypatch, RuntimeError("first line\nsecond line\r\nthird"))

    assert pfa.main() == 1
    lines = _lines(log)
    assert len(lines) == 1, lines
    assert "outcome=error" in lines[0]
    assert "second line" in lines[0]


def test_a_surrogate_in_the_exception_still_writes_the_error_line(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    log = _point_log_at(monkeypatch, tmp_path)
    _raising_scheduler(monkeypatch, RuntimeError("bad path \udcff here"))

    assert pfa.main() == 1
    lines = _lines(log)
    assert len(lines) == 1, "the error run must leave a line"
    assert "outcome=error" in lines[0]
    assert "\\udcff" in lines[0]


# ----- T-1339: a failed rotation does not lose the line -------------------


def test_a_failed_rotation_still_appends_the_line(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    log = _point_log_at(monkeypatch, tmp_path)
    monkeypatch.setattr(pfa, "LOG_MAX_BYTES", 16)
    log.parent.mkdir(parents=True)
    log.write_bytes(b"x" * 64 + b"\n")

    def _locked(_src: Path, _dst: Path) -> None:
        raise PermissionError(5, "Access is denied")

    monkeypatch.setattr(pfa, "_replace_with_retry", _locked)

    pfa._log("outcome=skip op=x task=t-1 blocking_status=ready")

    lines = _lines(log)
    assert lines[-1].endswith("outcome=skip op=x task=t-1 blocking_status=ready")
    assert not log.with_suffix(log.suffix + ".1").exists()


# ----- T-1340: stdout is best-effort and never outranks the log -----------


class _BrokenStdout(io.TextIOBase):
    def write(self, _s: str) -> int:
        raise BrokenPipeError(32, "Broken pipe")


def test_a_broken_stdout_after_filing_keeps_rc_0_and_the_filed_line(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    log = _point_log_at(monkeypatch, tmp_path)
    _real_queue(monkeypatch, tmp_path)
    monkeypatch.setattr(sys, "stdout", _BrokenStdout())

    assert pfa.main() == 0
    lines = _lines(log)
    assert len(lines) == 1, lines
    assert "outcome=filed" in lines[0]


def test_a_broken_stdout_on_the_skip_path_keeps_rc_0(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    log = _point_log_at(monkeypatch, tmp_path)
    queue = _real_queue(monkeypatch, tmp_path)
    Scheduler(queue_log=queue, compact_interval_s=0).file_task(
        op=pfa.AUDIT_OP, owner_agent="6", priority=0
    )
    monkeypatch.setattr(sys, "stdout", _BrokenStdout())

    assert pfa.main() == 0
    assert "outcome=skip" in _lines(log)[0]


def test_a_broken_stdout_on_the_error_path_still_returns_1(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    log = _point_log_at(monkeypatch, tmp_path)
    _raising_scheduler(monkeypatch, RuntimeError("queue unreadable"))
    monkeypatch.setattr(sys, "stdout", _BrokenStdout())

    assert pfa.main() == 1
    assert "outcome=error" in _lines(log)[0]


def test_pythonw_none_stdout_is_harmless(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Under pythonw.exe sys.stdout is None; the shim must still run clean."""
    log = _point_log_at(monkeypatch, tmp_path)
    _real_queue(monkeypatch, tmp_path)
    monkeypatch.setattr(sys, "stdout", None)

    assert pfa.main() == 0
    assert "outcome=filed" in _lines(log)[0]
