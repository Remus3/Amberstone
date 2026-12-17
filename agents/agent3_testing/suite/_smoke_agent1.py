"""Manual smoke-test for the Agent 1 scheduler (not a pytest - build validation).

Run from the repo root, either form:

    python agents/agent3_testing/suite/_smoke_agent1.py
    python -m agents.agent3_testing.suite._smoke_agent1

Exit 0 when every case is OK, 1 otherwise; one OK / FAIL line per case, then
an "N/M cases OK" summary. The queue log lives in a temporary directory that
is removed on exit, and no scheduler compactor thread is started, so a run
leaves nothing behind. Each run builds its own agent0 Evaluator, so runs do
not see each other through the shared evaluate() singleton. A task the
scheduler has lost reads as a FAIL line, never as a traceback (true-audit
S144-T-2331..2336).
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

_REPO = Path(__file__).resolve().parents[3]
if str(_REPO) not in sys.path:
    # Run as a script, sys.path[0] is this directory, not the repo root.
    sys.path.insert(0, str(_REPO))

from agents.agent0_gatekeeper.evaluator import Evaluator  # noqa: E402
from agents.agent1_lead import Scheduler, TaskStatus  # noqa: E402

_WEB_OK = r"\\192.0.2.237\RCClient\web\x.html"
_WEB_BAD_DEST = r"\\192.0.2.237\RCClient\etc\x.html"


def _status(task):
    """The task's status, or None when the scheduler returned no task."""
    return None if task is None else task.status


def _id(task):
    return None if task is None else task.id


def _new_scheduler(queue_log: Path, evaluate):
    # compact_interval_s=0: no hourly compactor thread for a one-shot smoke.
    return Scheduler(queue_log=queue_log, agent0_evaluate=evaluate,
                     compact_interval_s=0)


def _run(queue_log: Path) -> int:
    # A fresh Evaluator per run, never the module-level evaluate() singleton:
    # its repeat window (3 hits in 60 s) outlives a run, so a second run in
    # one process saw t3 rejected, and the smoke's tasks would count against
    # every other caller of that singleton (S144-T-2336).
    evaluate = Evaluator().evaluate
    s = _new_scheduler(queue_log, evaluate)

    ok = 0
    total = 0

    def check(label: str, got, want) -> None:
        nonlocal ok, total
        total += 1
        if got == want:
            ok += 1
            print(f"  OK   {label}: {got}")
        else:
            print(f"  FAIL {label}: got={got!r} want={want!r}")

    # Ungated
    t = s.file_task("audit-codebase", owner_agent="6", priority=10)
    check("ungated->ready", t.status, TaskStatus.READY)

    # Hard-gated
    t2 = s.file_task("archive-audit-dir", owner_agent="6", priority=50, categories=[8])
    check("hard->needs_approval", t2.status, TaskStatus.NEEDS_APPROVAL)

    # Cross-machine accepted
    t3 = s.file_task(
        "push-web-ui",
        owner_agent="5",
        priority=30,
        categories=[5],
        payload={"remote_path": _WEB_OK, "payload_ext": ".html"},
    )
    check("xmachine->ready", t3.status, TaskStatus.READY)

    # Cross-machine rejected (bad dest)
    t4 = s.file_task(
        "push-web-ui",
        owner_agent="5",
        priority=30,
        categories=[5],
        payload={"remote_path": _WEB_BAD_DEST, "payload_ext": ".html"},
    )
    check("xmachine->dead", t4.status, TaskStatus.DEAD_LETTER)

    # User override bypasses rejection
    t5 = s.file_task(
        "push-web-ui",
        owner_agent="5",
        priority=30,
        categories=[5],
        user_override=True,
        payload={"remote_path": _WEB_BAD_DEST, "payload_ext": ".html"},
    )
    check("user_override->ready", t5.status, TaskStatus.READY)

    # Approve hard-gated
    s.approve(t2.id)
    check("approved->ready", _status(s.get(t2.id)), TaskStatus.READY)

    # Dispatch order: priority first, FIFO within a priority. t3 and t5 are
    # both push-web-ui at priority 30, so the order is checked by task id.
    check("dispatch#1", _id(s.next_ready()), t.id)
    check("dispatch#2", _id(s.next_ready()), t3.id)
    check("dispatch#3", _id(s.next_ready()), t5.id)
    check("dispatch#4", _id(s.next_ready()), t2.id)
    # The dead-lettered t4 must never be handed out.
    check("drained", _id(s.next_ready()), None)

    # Persistence - rebuild scheduler from same log, verify state restored
    s2 = _new_scheduler(queue_log, evaluate)
    check("restore t1 status", _status(s2.get(t.id)), TaskStatus.IN_PROGRESS)
    check("restore t4 status", _status(s2.get(t4.id)), TaskStatus.DEAD_LETTER)

    print(f"\n{ok}/{total} cases OK")
    return 0 if ok == total else 1


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="rc_smoke_agent1_") as tmp:
        return _run(Path(tmp) / "q.jsonl")


if __name__ == "__main__":
    raise SystemExit(main())
