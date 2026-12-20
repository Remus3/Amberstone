"""File a fresh agent6-full-audit-pass task into the scheduler queue.

Invoked by the ``RC-Phase3-PeriodicAudit`` scheduled task on a weekly
cadence so Agent 6 does a self-review even when no human is asking.

Idempotent: if a non-terminal audit task already exists, this no-ops so
we don't pile up duplicate audits during multi-day outages. "Non-terminal"
means any status outside ``TERMINAL`` - the known ``NON_TERMINAL`` list
plus any other status the queue carries (a newer writer's status), so an
unrecognised status blocks a duplicate instead of letting one through.

The scheduled task runs this under ``pythonw.exe`` with no output
redirection, so ``sys.stdout`` is None and the console lines below go
nowhere; ``LastTaskResult`` is 0 on the skip path and the file path alike.
Every invocation therefore also appends one ISO-8601 UTC line to
``logs/phase3_file_audit.log`` - see ``_log`` - and a genuine failure
exits nonzero so the session-start banner can see it. The log line is
written BEFORE the console line, and the console line is best-effort, so a
broken stdout can never cost the record or flip a healthy run to rc 1.

The scheduler is built with its compactor OFF: the supervisor owns
``task_queue.jsonl`` compaction, and a compactor started from this
short-lived process would be a daemon thread rewriting the shared queue in
place while the interpreter exits around it.
"""
from __future__ import annotations

import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path

from agents.agent1_lead import Scheduler, TaskStatus
from core.jsonl_append import append_lines
from core.polled_json import _replace_with_retry

AUDIT_OP = "agent6-full-audit-pass"
NON_TERMINAL = (
    TaskStatus.READY, TaskStatus.IN_PROGRESS,
    TaskStatus.NEEDS_APPROVAL, TaskStatus.AGENT0_REVIEW,
    TaskStatus.RETRY_PENDING, TaskStatus.PENDING,
)
# Mirrors the scheduler's private terminal set; a test pins the two equal
# and pins TERMINAL + NON_TERMINAL as a partition of every TaskStatus.
TERMINAL = frozenset({
    TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.DEAD_LETTER,
})

# Resolved from __file__, never from cwd: the scheduled task happens to set
# WorkingDirectory to the repo root today, but that is not ours to rely on.
LOG_PATH = Path(__file__).resolve().parent.parent / "logs" / "phase3_file_audit.log"
# A weekly append is tiny, but this runs for years. One rotated generation is
# kept, so the pair is bounded at roughly twice the cap.
LOG_MAX_BYTES = 256 * 1024


def _write_log_line(line: str) -> None:
    """Append one line, rotating first if the file has hit the cap.

    A failed rotation (a reader holding the log or its ``.1``, WinError 5
    past the bounded retry) does not cost the line: it is appended to the
    oversize file and the next run retries the rotation. The append encodes
    with ``backslashreplace`` so a lone surrogate in an exception message
    cannot raise here and silently drop the error line.

    Split out from ``_log`` so a test can make the IO half fail on demand.
    """
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        oversize = LOG_PATH.stat().st_size >= LOG_MAX_BYTES
    except OSError:
        oversize = False
    if oversize:
        try:
            _replace_with_retry(LOG_PATH, LOG_PATH.with_suffix(LOG_PATH.suffix + ".1"))
        except OSError:
            pass
    append_lines(LOG_PATH, "")  # ends a half-written last line first
    with LOG_PATH.open(
        "a", encoding="utf-8", errors="backslashreplace", newline="\n"
    ) as fh:
        fh.write(line + "\n")


def _log(fields: str) -> None:
    """Best-effort ops-log append. A logging failure never costs us the audit.

    ``fields`` is folded onto one line first, so an exception message (or a
    queue-sourced task id) carrying a newline cannot split the record.
    """
    try:
        stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        _write_log_line(f"{stamp} {_flatten(fields)}")
    except Exception:  # noqa: BLE001 - the filing matters more than its log line
        pass


def _flatten(text: str) -> str:
    """Fold multi-line text (a traceback, a message) onto one greppable line."""
    return " | ".join(part.strip() for part in text.strip().splitlines() if part.strip())


def _say(message: str) -> None:
    """Best-effort console line for a manual run.

    Under pythonw ``sys.stdout`` is None and ``print`` is a no-op; on a
    closed pipe or a console that cannot encode the text it raises, and that
    must not turn a filed or skipped run into an error.
    """
    try:
        print(message)
    except (OSError, ValueError):
        pass


def main() -> int:
    """Run the shim, logging and swallowing any unexpected exception.

    Returns 0 on both the file and skip paths (both are healthy outcomes) and
    1 on an unexpected exception, so ``LastTaskResult`` is a real health
    signal instead of a constant 0.
    """
    try:
        return _run()
    except Exception as exc:  # noqa: BLE001 - invisible under pythonw otherwise
        _log(
            f"outcome=error task=- error={type(exc).__name__}: {exc} "
            f"traceback={_flatten(traceback.format_exc())}"
        )
        _say(f"error: {type(exc).__name__}: {exc}")
        return 1


def _blocking_statuses(s: Scheduler) -> list[str]:
    """Every status that holds a duplicate back.

    The known non-terminal statuses come first (their order is the skip
    report's order), then any other non-terminal status present in the
    queue, in a stable order.
    """
    extra = [
        status for status in s.snapshot().get("by_status", {})
        if status not in TERMINAL and status not in NON_TERMINAL
    ]
    return [*NON_TERMINAL, *sorted(extra, key=str)]


def _run() -> int:
    # Compactor OFF: see the module docstring.
    s = Scheduler(compact_interval_s=0)
    # Skip when a prior audit is still queued / running.
    for status in _blocking_statuses(s):
        for t in s.list_by_status(status):
            if t.op == AUDIT_OP:
                _log(f"outcome=skip op={AUDIT_OP} task={t.id} blocking_status={t.status}")
                _say(f"skip: {AUDIT_OP} already {t.status} ({t.id})")
                return 0

    t = s.file_task(
        op=AUDIT_OP,
        owner_agent="6",
        priority=0,
        categories=[],
        payload={
            "scope": "full-phase3-repo-audit",
            "blocks_all_subsequent": True,
            "trigger": "periodic-cron",
            "filed_at": datetime.now(timezone.utc).isoformat(),
            "spawn_budget_usd": 3.00,        # a bit more headroom than $2
            "spawn_timeout_sec": 1200,       # 20 min
        },
        user_override=True,                  # cron-filed counts as implicit approval
    )
    _log(f"outcome=filed op={AUDIT_OP} task={t.id} priority={t.priority} status={t.status}")
    _say(f"filed: {t.id} priority={t.priority} status={t.status}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
