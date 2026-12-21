"""Agent 1 - Lead: the single writer of ``agents/state/task_queue.jsonl``.

Responsibilities (S7, S11.7):

  * In-memory priority queue of :class:`QueueTask`.
  * Append-only JSONL persistence of every status transition.
  * Recovery on startup: replay the JSONL and reconstruct in-memory state.
  * Tail-reload: ``refresh()`` picks up records appended by ANOTHER
    process (e.g. the weekly ``ops/phase3_file_audit.py`` cron shim) so a
    long-lived supervisor does not need a restart to see them.
  * Gate policy:
      - Hard gates (categories 1, 7, 8) -> ``needs_explicit_approval``.
        Caller (supervisor UI) must approve before the task becomes dispatchable.
      - Soft gate via Agent 0 (category 5, cross-machine) -> ``agent0_review``.
        Agent 0 accepts or rejects autonomously.
      - Ungated (2, 3, 4, 6) -> straight to ``ready``.
  * User-override flag bypasses Agent 0 rejection (S7).
  * Dispatch: the scheduler exposes ``next_ready()`` - the supervisor pulls
    the highest-priority ready task and invokes the right substrate.
"""
from __future__ import annotations

import contextlib
import heapq
import itertools
import json
import logging
import math
import reprlib
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from core.polled_json import atomic_write_text

# Platform-specific file-lock primitives. On Windows we use msvcrt, on
# POSIX fcntl. Spec targets Windows but scripts run under WSL bash so we
# handle both. See audit P-audit-h2.
try:
    import msvcrt  # type: ignore[import-not-found]
    _HAS_MSVCRT = True
except ImportError:
    _HAS_MSVCRT = False
try:
    import fcntl  # type: ignore[import-not-found]
    _HAS_FCNTL = True
except ImportError:
    _HAS_FCNTL = False

_APPEND_LOCK_RETRY_SEC = 0.05
_APPEND_LOCK_MAX_WAIT_SEC = 5.0

# Compaction policy: the queue log is append-only, but every reader
# (`_load`, `_latest_status_from_log`, `recent_events`) scans the whole
# file. Without periodic compaction the file grows unbounded and slows
# the cold-start `_load()`. Compaction keeps only the latest event per
# task_id - `_load()` already has latest-wins semantics, so this preserves
# the in-memory state reconstruction exactly.
_COMPACT_INTERVAL_S = 3600.0  # hourly check
_COMPACT_THRESHOLD_BYTES = 2 * 1024 * 1024  # compact above 2 MB

# Reconciler policy (audit-8 H-02): in_progress envelopes that never
# receive a terminal completed/failed event are state-machine leaks.
# Stale threshold = 30 minutes per the audit-8 proposal; reconcile cadence
# 5 minutes keeps the scan cheap (in-memory dict iteration only).
_RECONCILE_STALE_SEC = 1800.0     # 30 min - audit-8 H-02 threshold
_RECONCILE_INTERVAL_S = 300.0     # 5 min between scans
_RECONCILE_TIMEOUT_REASON = "timeout-no-terminal-event"

# Gate-limbo reaper (WP-F5-H02): the audit-8 reconciler only closes
# IN_PROGRESS envelopes. Tasks that land in a gate-limbo state
# (needs_explicit_approval / agent0_review / retry_pending) and are never
# approved/accepted/promoted sit forever - a second state-machine leak
# (the live queue accumulated 1567 such orphans from a non-hermetic
# integration test POSTing a frozen-file payload to the running
# supervisor). Threshold is intentionally generous (7 days) so a genuine
# pending approval the operator is about to action is never reaped; only
# long-abandoned limbo envelopes are dead-lettered.
_GATE_LIMBO_STALE_SEC = 7 * 86400.0   # 7 days
_GATE_LIMBO_REASON = "stale-gate-limbo-no-approval"

# What json.loads raises for a line no reader can use. A torn line is a
# JSONDecodeError (a ValueError), a number with too many digits is a plain
# ValueError, and a line nested too deep is a RecursionError (S144-P-1364).
_UNREADABLE_LINE = (ValueError, RecursionError)

# What _append_log() raises, before it opens the log, for a value the log
# cannot hold: one nested too deep or holding itself is a RecursionError, a
# dict key JSON has no form for is a TypeError (S144-P-1370).
_UNWRITABLE_VALUE = (ValueError, TypeError, RecursionError)

# The type a task field must have when a queue record carries it. Only fields
# some reader uses without checking are listed: ``blocks``, ``last_error`` and
# ``result`` take any value. ``blocked_by`` is also checked item by item.
_FIELD_TYPES: dict[str, type | tuple[type, ...]] = {
    "id": str,
    "op": str,
    "owner_agent": str,
    "priority": (int, float),
    "categories": list,
    "payload": dict,
    "status": str,
    "created_at": str,
    "updated_at": str,
    "blocked_by": list,
    "user_override": bool,
    "retry_count": int,
}
_REQUIRED_FIELDS = frozenset({"id", "op", "owner_agent", "priority"})

# Short, and safe on a deeply nested value, where a plain repr() can raise.
_SHORT = reprlib.Repr(maxstring=80, maxother=80)

logger = logging.getLogger("agent1.scheduler")

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
STATE_DIR = _PROJECT_ROOT / "agents" / "state"
QUEUE_LOG = STATE_DIR / "task_queue.jsonl"

# S7 hard gates: categories 1 (destructive file ops), 7 (git-adjacent),
# 8 (large file ops). Declared by the task author; we enforce here.
HARD_GATES = {1, 7, 8}
SOFT_AGENT0 = {5}  # cross-machine

# Files that must not be modified without explicit user approval. Synced
# with CLAUDE.md SHard rules. If a task payload references any of these
# paths, the scheduler auto-adds category 1 (hard gate) unless the task
# carries user_override=True. Makes the "charter rule" runtime-enforced
# rather than just prose.
FROZEN_FILES = frozenset({
    "main.py",
    "core/log_setup.py",
    "core/moon_proxy.py",
    "lcu/lcu_client.py",
    "core/game_snapshot.py",
    "ops/rc_dev_runtime.py",
    "ops/rc_supervisor.py",
    "app/__init__.py",
    "app/_loop.py",
    "app/_health_monitor.py",
    "app/_remediation.py",
    "app/_state_authority.py",
    "app/_overlay_manager.py",
    "app/_game_lifecycle.py",
    "tools/diagnose.md",
    "tools/caveman.md",
})


def _detect_frozen_references(payload: dict[str, Any]) -> list[str]:
    r"""Scan payload values for references to any frozen file path.

    Returns the list of frozen files mentioned - empty when none.
    Scans string/list/dict values recursively. Matches on normalized
    forward-slash paths so ``app\__init__.py`` and ``app/__init__.py``
    both hit. Bounded scan depth prevents deep-nested payload runaway.
    """
    hits: list[str] = []
    seen: set[int] = set()

    def _walk(v: Any, depth: int = 0) -> None:
        if depth > 6:
            return
        if id(v) in seen:
            return
        seen.add(id(v))
        if isinstance(v, str):
            norm = v.replace("\\", "/").lower()
            for fp in FROZEN_FILES:
                if fp.lower() in norm and fp not in hits:
                    hits.append(fp)
        elif isinstance(v, dict):
            for sub in v.values():
                _walk(sub, depth + 1)
        elif isinstance(v, (list, tuple)):
            for item in v:
                _walk(item, depth + 1)

    _walk(payload)
    return hits


class TaskStatus:
    PENDING = "pending"
    NEEDS_APPROVAL = "needs_explicit_approval"
    READY = "ready"
    AGENT0_REVIEW = "agent0_review"
    RETRY_PENDING = "retry_pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    DEAD_LETTER = "dead_letter"


_TERMINAL_STATUSES = frozenset({
    TaskStatus.COMPLETED,
    TaskStatus.DEAD_LETTER,
    TaskStatus.FAILED,
})


@dataclass
class QueueTask:
    id: str
    op: str
    owner_agent: str              # "0", "1", ..., "7"
    priority: int                 # lower = more urgent (heap min-order)
    categories: list[int] = field(default_factory=list)
    payload: dict[str, Any] = field(default_factory=dict)
    status: str = TaskStatus.PENDING
    created_at: str = ""
    updated_at: str = ""
    blocks: list[str] = field(default_factory=list)   # task ids this blocks
    blocked_by: list[str] = field(default_factory=list)
    user_override: bool = False   # direct user order - bypass Agent 0 reject
    retry_count: int = 0
    last_error: str | None = None
    result: Any = None


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _atomic_write_text(path: Path, text: str) -> None:
    atomic_write_text(path, text)


class Scheduler:
    def __init__(
        self,
        queue_log: Path | None = None,
        agent0_evaluate: Callable | None = None,
        compact_interval_s: float = _COMPACT_INTERVAL_S,
        compact_threshold_bytes: int = _COMPACT_THRESHOLD_BYTES,
    ) -> None:
        # Resolve QUEUE_LOG at call time so tests / runtime reconfig
        # that monkeypatch the module-level constant take effect.
        self._queue_log = queue_log if queue_log is not None else QUEUE_LOG
        self._tasks: dict[str, QueueTask] = {}
        # heap holds (priority, counter, task_id) - counter breaks ties by
        # insertion order so heap is FIFO within same priority.
        self._heap: list[tuple[int, int, str]] = []
        self._counter = itertools.count()
        self._lock = threading.RLock()
        self._agent0_evaluate = agent0_evaluate
        self._compact_interval_s = float(compact_interval_s)
        self._compact_threshold_bytes = int(compact_threshold_bytes)
        self._compact_stop = threading.Event()
        self._compact_thread: threading.Thread | None = None
        # Tail-reload bookkeeping. ``_log_offset`` is the byte position up
        # to which the queue log has been consumed - always the end of the
        # last COMPLETE line, never mid-record. ``_log_identity`` is the
        # (st_dev, st_ino) pair of the file we read, so a replaced file is
        # detected even when its size happens to match.
        self._log_offset: int = 0
        self._log_identity: tuple[int, int] | None = None
        self._load()
        if self._compact_interval_s > 0:
            self._start_compactor()

    # ----- persistence --------------------------------------------
    @staticmethod
    def _lock_file_exclusive(f: Any) -> bool:
        """Block on a cross-process exclusive lock; True when acquired.

        Writers lock the dedicated sidecar handle (see ``_queue_lock``):
        msvcrt locks bytes at the CURRENT position, so locking the data file
        from an "a" handle (EOF) and an "r+" handle (0) never excluded. Every
        holder is pinned to offset 0. The one lock on the data file itself is
        compact()'s byte 0 under the sidecar (``_open_for_rewrite``), held so
        lockless readers fail instead of reading the mid-rewrite file.
        """
        deadline = time.monotonic() + _APPEND_LOCK_MAX_WAIT_SEC
        while True:
            try:
                if _HAS_MSVCRT:
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                elif _HAS_FCNTL:
                    fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                return True
            except (OSError, BlockingIOError):
                if time.monotonic() >= deadline:
                    logger.error("queue lock wait exceeded %ss",
                                 _APPEND_LOCK_MAX_WAIT_SEC)
                    return False
                time.sleep(_APPEND_LOCK_RETRY_SEC)

    @staticmethod
    def _unlock_file(f: Any) -> None:
        try:
            if _HAS_MSVCRT:
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            elif _HAS_FCNTL:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass

    @contextlib.contextmanager
    def _queue_lock(self):
        """Yield True if the cross-process sidecar lock was acquired."""
        lock_path = self._queue_log.with_name(self._queue_log.name + ".lock")
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        with lock_path.open("a+b") as lf:
            if lf.seek(0, 2) == 0:
                lf.write(b"0")
                lf.flush()
            got = self._lock_file_exclusive(lf)
            try:
                yield got
            finally:
                if got:
                    self._unlock_file(lf)

    @contextlib.contextmanager
    def _open_for_rewrite(self):
        """Yield the queue opened "r+" with byte 0 of the DATA file locked,
        or None when that lock is not acquired. Call only under _queue_lock.

        Writers are excluded by the sidecar; this lock is for READERS, which
        take none. On Windows it is mandatory, so a cross-process read that
        lands in compact()'s truncate + rewrite gap fails with PermissionError
        (_load then keeps its state) instead of reading an empty file and
        clearing the task list - the protection the pre-sidecar lock gave.
        POSIX flock is advisory, so there the gap stays as it always was.
        """
        # newline="\n": the rewrite goes out as LF on Windows too (RM-481).
        # surrogateescape: a byte that is not UTF-8 is written back as it was.
        with self._queue_log.open(
            "r+", encoding="utf-8", errors="surrogateescape", newline="\n",
        ) as f:
            if not self._lock_file_exclusive(f):
                yield None
                return
            try:
                yield f
            finally:
                self._unlock_file(f)

    def _append_log(self, event_type: str, task: QueueTask, extra: dict | None = None) -> None:
        rec: dict[str, Any] = {
            "event": event_type,
            "ts": _iso_now(),
            "task": asdict(task),
        }
        if extra:
            rec["extra"] = extra
        line = json.dumps(rec, separators=(",", ":"), default=str) + "\n"
        self._queue_log.parent.mkdir(parents=True, exist_ok=True)
        # Process-level lock on the append path. In-process calls are
        # already serialised by self._lock (RLock); this protects against
        # a second Python process writing to the same jsonl file (e.g.
        # the supervisor process + an ops/ helper script).
        # A lock timeout degrades to an unlocked append (logged), as before,
        # rather than dropping the event. That fallback is NOT atomic across
        # processes on Windows (the CRT's O_APPEND is seek-then-write), so it
        # can still interleave under contention; the locked path is the fix.
        with self._queue_lock(), self._queue_log.open("a+b") as f:
            # A write the disk cut short leaves half a record and no newline.
            # End that line first, or this record joins it and both are lost
            # (S144-P-1372).
            if f.seek(0, 2):
                f.seek(-1, 2)
                if f.read(1) != b"\n":
                    line = "\n" + line
            f.write(line.encode("utf-8"))
            f.flush()

    def _log_change(
        self, event_type: str, task: QueueTask, extra: dict | None = None, **changes: object,
    ) -> None:
        # Change the task and log it. A write the disk refused undoes the change:
        # memory must not run ahead of the log, because a task in_progress or
        # approved only here is never dispatched (S144-P-1371). An error for a
        # value the log cannot hold keeps the change, because the same write
        # would fail again and a caller that retried would never get past it.
        changes["updated_at"] = _iso_now()
        before = {name: getattr(task, name) for name in changes}
        for name, value in changes.items():
            setattr(task, name, value)
        try:
            self._append_log(event_type, task, extra)
        except OSError:
            for name, value in before.items():
                setattr(task, name, value)
            raise

    # ----- compaction ---------------------------------------------
    def compact(self) -> tuple[int, int]:
        """Rewrite ``task_queue.jsonl`` to keep only the latest event per task_id.

        Returns ``(lines_before, lines_after)``. Safe to call from any
        thread - holds the in-process RLock and the cross-process file
        lock for the entire read-truncate-rewrite cycle so concurrent
        ``_append_log`` calls from any process block until done.

        Latest-wins matches ``_load()`` semantics, so the reconstructed
        in-memory state after compaction is identical to before. Corrupt
        lines are dropped (already logged by ``_load`` on next reload).

        A record ``_load()`` refuses replaces nothing: the line it would
        have replaced is the one ``_load()`` uses, so that line stays. See
        _compact_key() for when the refused one stays too.
        """
        if not self._queue_log.exists():
            return (0, 0)

        with self._lock:
            try:
                with self._queue_lock() as got:
                    if not got:
                        return (0, 0)
                    with self._open_for_rewrite() as f:
                        if f is None:
                            return (0, 0)
                        f.seek(0)
                        # LF only, as _load() splits: splitlines() also cuts a
                        # record at U+2028 or U+0085, and both halves are lost.
                        lines = f.read().split("\n")

                        # dict preserves insertion order; del+set on hit
                        # keeps the most-recent occurrence of each task_id
                        # at the end, so iteration order matches "newest
                        # last" which `recent_events()` relies on.
                        # The key's second half is whether _load() can use
                        # the line.
                        latest: dict[tuple[str, bool], str] = {}
                        non_empty = 0
                        for raw_line in lines:
                            line = raw_line.strip()
                            if not line:
                                continue
                            non_empty += 1
                            try:
                                rec = json.loads(line)
                            except _UNREADABLE_LINE:
                                continue
                            key = self._compact_key(rec)
                            if key is None:
                                continue
                            tid, usable = key
                            # A usable line replaces both kinds, a refused
                            # one only an earlier refused one.
                            latest.pop((tid, False), None)
                            latest.pop((tid, usable), None)
                            latest[key] = line  # newest line goes last

                        if len(latest) >= non_empty:
                            return (non_empty, non_empty)

                        new_content = "".join(line + "\n" for line in latest.values())
                        f.seek(0)
                        f.truncate()
                        f.write(new_content)
                        f.flush()
                        # Invalidate the tail bookkeeping: every record
                        # just moved to a new byte position. _log_offset
                        # is only advanced by refresh(), so it routinely
                        # lags the end of the file, and a record appended
                        # since the last tick can land BELOW the stale
                        # offset in the rewritten file - silently skipped,
                        # never dispatched. Forcing the next refresh() down
                        # the full-reload path re-reads the compacted file
                        # instead, which reproduces identical in-memory
                        # state because compaction is latest-wins.
                        self._log_offset = 0
                        self._log_identity = None
                        logger.info(
                            "task_queue.jsonl compact: %d -> %d lines",
                            non_empty, len(latest),
                        )
                        return (non_empty, len(latest))
            except OSError as exc:
                logger.warning("task_queue.jsonl compact failed: %s", exc)
                return (0, 0)

    def _compact_key(self, rec: object) -> tuple[str, bool] | None:
        """Return (task id, can _load() use it), or None to drop the line."""
        task_dict = self._task_dict_from_record(rec)
        tid = task_dict.get("id") if task_dict else None
        if not tid or not isinstance(tid, str):
            return None
        if self._task_from_dict(task_dict) is not None:
            return (tid, True)
        # All that is read of a refused record is its status, in
        # _latest_status_from_log(), and only when that is text.
        status = task_dict.get("status")
        return (tid, False) if status and isinstance(status, str) else None

    def _maybe_compact(self) -> None:
        try:
            size = self._queue_log.stat().st_size
        except OSError:
            return
        if size < self._compact_threshold_bytes:
            return
        self.compact()

    def _compact_loop(self) -> None:
        while not self._compact_stop.is_set():
            try:
                self._maybe_compact()
            except Exception as exc:  # pragma: no cover - defensive  # noqa: BLE001
                logger.warning("compact loop iteration failed: %s", exc)
            self._compact_stop.wait(self._compact_interval_s)

    def _start_compactor(self) -> None:
        t = threading.Thread(
            target=self._compact_loop, daemon=True, name="agent1-compact",
        )
        self._compact_thread = t
        t.start()
        logger.info(
            "task_queue.jsonl compactor started (interval=%.0fs threshold=%dB)",
            self._compact_interval_s, self._compact_threshold_bytes,
        )

    def stop_compactor(self) -> None:
        """Stop the periodic compactor thread (mostly for tests)."""
        self._compact_stop.set()
        if self._compact_thread is not None:
            self._compact_thread.join(timeout=3)
            self._compact_thread = None

    def _stat_identity(self) -> tuple[int, int] | None:
        """(st_dev, st_ino) of the queue log, or None when unreadable.

        Used to notice that the file we are tailing was REPLACED rather
        than appended to. ``st_ino`` can be 0 on exotic Windows volumes;
        the size check in :meth:`refresh` is the independent backstop.
        """
        try:
            st = self._queue_log.stat()
        except OSError:
            return None
        return (st.st_dev, st.st_ino)

    @staticmethod
    def _task_dict_from_record(rec: Any) -> dict[str, Any] | None:
        """Pull the task envelope out of one decoded JSONL record.

        Returns None when the record is not the shape this scheduler
        writes. ``json.loads`` returns a list, a string or a number quite
        happily for a syntactically valid line, and a SECOND process
        appending to this log is under no obligation to match our schema
        - so the shape is checked, never assumed. Every reader of the log
        goes through here so the checks cannot drift apart again.
        """
        if not isinstance(rec, dict):
            return None
        task = rec.get("task")
        if not isinstance(task, dict):
            return None
        return task

    @staticmethod
    def _wrong_type_field(task_dict: dict[str, Any]) -> str | None:
        """Name the first field that is missing, of the wrong type or NaN, or None."""
        for name, kind in _FIELD_TYPES.items():
            if name not in task_dict:
                # Only a required field can be missing, the rest have a default.
                if name in _REQUIRED_FIELDS:
                    return name
                continue
            value = task_dict[name]
            # A bool is an int to isinstance(), but never a number here.
            if not isinstance(value, kind) or (isinstance(value, bool) and kind is not bool):
                return name
        if not all(isinstance(bid, str) for bid in task_dict.get("blocked_by", ())):
            return "blocked_by"
        # NaN is neither above nor below any number, so one on the heap puts
        # the dispatch order wrong without an error (S144-P-1367). Only a
        # float can be one, and isnan() raises on a very large int.
        priority = task_dict["priority"]
        if isinstance(priority, float) and math.isnan(priority):
            return "priority"
        return None

    @staticmethod
    def _validate_task_dict(task_dict: dict[str, Any]) -> bool:
        """Reject a record that would raise later, away from its own line.

        A record carrying ``"priority": "90"`` loads fine and then blows up
        with ``'<' not supported between instances of 'str' and 'int'`` the
        moment the heap compares it with an int-priority entry. A null
        ``blocked_by`` does the same in next_ready() and a number as
        ``updated_at`` in the reconcilers (S144-P-1366). Each is a crash on
        a tick, not at the record that caused it. Cheaper to refuse it.
        """
        bad = Scheduler._wrong_type_field(task_dict)
        if bad is None:
            return True
        logger.error(
            "task_queue.jsonl record %s has no usable %s: %s - skipped",
            _SHORT.repr(task_dict.get("id")), bad, _SHORT.repr(task_dict.get(bad)),
        )
        return False

    @staticmethod
    def _refuse_unloadable(task: QueueTask) -> None:
        # The next load skips a record with such a field, so the task would be
        # lost at a restart. Raise before it is stored (S144-P-1368).
        bad = Scheduler._wrong_type_field(vars(task))
        if bad is not None:
            msg = f"file_task: no usable {bad}: {_SHORT.repr(getattr(task, bad))}"
            raise ValueError(msg)

    @staticmethod
    def _task_from_dict(task_dict: dict[str, Any]) -> QueueTask | None:
        """Construct a QueueTask, tolerating fields this build lacks.

        Returns None (having logged) instead of raising when the record
        carries an unknown field - a record written by a NEWER build is
        a routine multi-process outcome, not a crash. Shared by the tail
        path and by ``_load()``: guarding only one of them meant an
        unknown field was tolerated until the first compaction and then
        raised TypeError on every dispatch tick, because a shrunk log
        routes ``refresh()`` into ``_load()``.
        """
        if not Scheduler._validate_task_dict(task_dict):
            return None
        try:
            return QueueTask(**task_dict)
        except TypeError as exc:
            logger.error(
                "task_queue.jsonl record %r is not constructible (%s) - skipped",
                task_dict.get("id"), exc,
            )
            return None

    @staticmethod
    def _complete_lines(raw: bytes) -> tuple[list[bytes], int]:
        """Split *raw* into COMPLETE newline-terminated lines.

        Returns ``(lines, consumed_bytes)``. A trailing fragment with no
        terminating newline is another process mid-append: it is neither
        returned nor counted as consumed, so the caller leaves its byte
        offset in front of it and picks the record up on a later tick
        once the writer has finished it.
        """
        end = raw.rfind(b"\n")
        if end < 0:
            return ([], 0)
        consumed = end + 1
        return (raw[:consumed].split(b"\n")[:-1], consumed)

    def _apply_task_record(self, task_dict: dict[str, Any]) -> bool:
        """Fold one on-disk task envelope into in-memory state.

        Latest-wins, matching :meth:`_load`. An already-known task is
        mutated IN PLACE rather than replaced, so a caller holding the
        object returned by :meth:`next_ready` keeps seeing live state.

        Heap pushes are deliberately conservative in the safe direction:
        a task is pushed when it is new-and-non-terminal, or when it has
        just become READY. That can leave a duplicate heap entry for one
        task, which :meth:`next_ready` already tolerates (it re-checks
        ``status`` after each pop), whereas a missed push would strand a
        dispatchable task forever.

        Returns True when the record was applied.
        """
        tid = task_dict.get("id")
        if not tid:
            return False
        # Checked before BOTH branches: the in-place update below would
        # otherwise setattr a bad priority onto a task already known to
        # be good, and poison the heap on its next push.
        if not self._validate_task_dict(task_dict):
            return False
        existing = self._tasks.get(tid)
        if existing is None:
            fresh = self._task_from_dict(task_dict)
            if fresh is None:
                return False
            self._tasks[tid] = fresh
            if fresh.status not in _TERMINAL_STATUSES:
                heapq.heappush(self._heap, (fresh.priority, next(self._counter), tid))
            return True

        was_ready = existing.status == TaskStatus.READY
        known = {f.name for f in fields(existing)}
        for key, value in task_dict.items():
            if key in known:
                setattr(existing, key, value)
        if existing.status == TaskStatus.READY and not was_ready:
            heapq.heappush(
                self._heap, (existing.priority, next(self._counter), tid),
            )
        return True

    def refresh(self) -> int:
        """Pick up queue-log records appended by ANOTHER process.

        The scheduler is the single writer *within* a process, but the
        weekly cron shim ``ops/phase3_file_audit.py`` and the ops helper
        scripts run standalone and append straight to the same JSONL.
        Before this existed, a long-lived supervisor's in-memory queue
        never saw those tasks and they could not dispatch until the whole
        stack restarted (measured: t-f65ba5e9c492, filed 2026-09-27,
        still ``ready`` days later).

        Cheap by design - the common case is one ``stat()`` and nothing
        else, so it is safe to call on every dispatch tick:

          * file grew  -> read ONLY the new bytes and fold them in.
          * file shrank or was replaced (compaction) -> full ``_load()``.
          * unchanged  -> no read at all.

        Never raises. A read error (on Windows the writer may hold the
        file) leaves the offset and in-memory state exactly as they were
        and is retried on the next tick.

        Returns the number of records applied - 0 when there was nothing
        to do or the read failed.
        """
        with self._lock:
            try:
                st = self._queue_log.stat()
            except OSError:
                # No log yet, or it vanished. Keep what we have.
                return 0
            identity = (st.st_dev, st.st_ino)
            replaced = (
                self._log_identity is not None and identity != self._log_identity
            )
            if self._log_identity is None or replaced or st.st_size < self._log_offset:
                # Adopted a newly created log, or the file was rewritten
                # smaller / swapped out underneath us. A tail read would
                # be meaningless, so rebuild from scratch.
                logger.info(
                    "task_queue.jsonl full reload (offset=%d size=%d replaced=%s)",
                    self._log_offset, st.st_size, replaced,
                )
                self._load()
                return len(self._tasks)
            if st.st_size == self._log_offset:
                return 0
            # Read one byte BEFORE the offset as a continuity probe. A
            # rewrite-in-place by another process (a compaction) moves
            # records to lower byte positions; when the rewritten file is
            # still larger than our consumed prefix the shrink check above
            # does not fire, and a plain tail read would start PAST a
            # record we never applied. Skipping a record is the one
            # outcome this bookkeeping must never produce - re-reading is
            # free by comparison - so if the offset no longer sits just
            # after a newline, the offset belongs to a file that is gone.
            probe = 1 if self._log_offset > 0 else 0
            try:
                with self._queue_log.open("rb") as f:
                    f.seek(self._log_offset - probe)
                    raw = f.read()
            except OSError as exc:
                logger.warning(
                    "task_queue.jsonl tail read failed (%s) - retrying next tick", exc,
                )
                return 0
            if probe:
                boundary, raw = raw[:1], raw[1:]
                if boundary != b"\n":
                    logger.info(
                        "task_queue.jsonl rewritten in place (offset=%d size=%d) "
                        "- full reload rather than a tail read",
                        self._log_offset, st.st_size,
                    )
                    self._load()
                    return len(self._tasks)
            lines, consumed = self._complete_lines(raw)
            if not lines:
                return 0
            applied = 0
            for bline in lines:
                line = bline.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except _UNREADABLE_LINE as e:
                    logger.error(
                        "task_queue.jsonl tail record corrupt (%s): %r", e, line[:120],
                    )
                    continue
                task_dict = self._task_dict_from_record(rec)
                if task_dict is None:
                    logger.error(
                        "task_queue.jsonl tail record has no task object: %r",
                        line[:120],
                    )
                    continue
                if self._apply_task_record(task_dict):
                    applied += 1
            # Advance past every byte we looked at, corrupt lines included
            # - re-reading them would just re-log the same error forever.
            self._log_offset += consumed
            if applied:
                logger.info(
                    "task_queue.jsonl tail: applied %d externally written record(s)",
                    applied,
                )
            return applied

    def _load(self) -> None:
        if not self._queue_log.exists():
            return
        try:
            raw = self._queue_log.read_bytes()
        except OSError as exc:
            logger.warning("task_queue.jsonl read failed on load: %s", exc)
            return

        # Full rebuild: _load() is both the cold-start path and the
        # fallback refresh() takes when the log was compacted or
        # replaced, so stale in-memory rows must not survive it.
        self._tasks.clear()
        self._heap.clear()

        # A trailing fragment with no newline is another process
        # mid-append; leave the offset in front of it (refresh() will
        # consume it once it is terminated) rather than parsing half a
        # record at boot.
        lines, consumed = self._complete_lines(raw)
        self._log_offset = consumed
        self._log_identity = self._stat_identity()

        loaded = 0
        corrupt = 0
        skipped = 0
        for lineno, bline in enumerate(lines, start=1):
            line = bline.decode("utf-8", errors="replace").strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except _UNREADABLE_LINE as e:
                # AUDIT P-audit3-m04 (2026-04-22): surface corruption
                # loudly instead of silently dropping the line. The
                # queue log is the scheduler's system of record.
                logger.error(
                    "task_queue.jsonl line %d corrupt (%s): %r",
                    lineno, e, line[:120],
                )
                corrupt += 1
                continue
            t = self._task_dict_from_record(rec)
            if t is None or not t.get("id"):
                continue
            # Guarded exactly like the tail path: this is a full reload,
            # which refresh() runs on the live dispatch tick after a
            # compaction, so one unconstructible record must not become a
            # TypeError out of next_ready().
            task = self._task_from_dict(t)
            if task is None:
                skipped += 1
                continue
            self._tasks[t["id"]] = task
            loaded += 1
        if corrupt:
            logger.error(
                "task_queue.jsonl: %d corrupt line(s) dropped on load - "
                "consider filing an audit-queue-corruption task",
                corrupt,
            )
        if skipped:
            logger.error(
                "task_queue.jsonl: %d record(s) dropped on load as unusable "
                "(unknown field, or a field missing, NaN or of the wrong type)",
                skipped,
            )

        # Rebuild heap from non-terminal tasks.
        for tid, task in self._tasks.items():
            if task.status in _TERMINAL_STATUSES:
                continue
            heapq.heappush(self._heap, (task.priority, next(self._counter), tid))

        logger.info("scheduler loaded %d tasks (%d non-terminal in heap)", loaded, len(self._heap))

    # ----- public API ---------------------------------------------
    def file_task(
        self,
        op: str,
        owner_agent: str,
        priority: int = 100,
        categories: list[int] | None = None,
        payload: dict | None = None,
        user_override: bool = False,
        blocks: list[str] | None = None,
        blocked_by: list[str] | None = None,
        task_id: str | None = None,
    ) -> QueueTask:
        with self._lock:
            tid = task_id or f"t-{uuid.uuid4().hex[:12]}"
            # Audit M4: drop any blocked_by ids that don't resolve - silently
            # blocking forever is worse than warning and running.
            raw_blocked_by = list(blocked_by or [])
            resolved_blocked_by: list[str] = []
            for bid in raw_blocked_by:
                if bid in self._tasks:
                    resolved_blocked_by.append(bid)
                else:
                    logger.warning(
                        "file_task %s: unknown blocked_by id %r - dropping", op, bid,
                    )
            # Frozen-file guardrail - scan payload for CLAUDE.md SHard
            # rules files. Without user_override, auto-add category 1 so
            # the task lands in NEEDS_APPROVAL rather than READY.
            final_categories = list(categories or [])
            frozen_hits = _detect_frozen_references(payload or {})
            if frozen_hits and not user_override:
                if 1 not in final_categories:
                    final_categories.append(1)
                logger.warning(
                    "file_task %s: frozen-file references detected (%s) - "
                    "gating to NEEDS_APPROVAL; pass user_override=True to bypass",
                    op, ", ".join(frozen_hits),
                )

            task = QueueTask(
                id=tid,
                op=op,
                owner_agent=str(owner_agent),
                priority=priority,
                categories=final_categories,
                payload=dict(payload or {}),
                created_at=_iso_now(),
                updated_at=_iso_now(),
                user_override=user_override,
                blocks=list(blocks or []),
                blocked_by=resolved_blocked_by,
            )
            self._refuse_unloadable(task)
            if frozen_hits:
                task.payload.setdefault("_frozen_file_hits", frozen_hits)

            # Initial status via gate policy.
            cats = set(task.categories)
            if cats & HARD_GATES:
                task.status = TaskStatus.NEEDS_APPROVAL
            elif cats & SOFT_AGENT0:
                task.status = TaskStatus.AGENT0_REVIEW
            else:
                task.status = TaskStatus.READY

            # Logged first: a payload the log cannot hold raises here, and the
            # task must not stay in memory, off the heap (S144-P-1370).
            self._append_log("filed", task)
            self._tasks[tid] = task

            if task.status == TaskStatus.READY:
                heapq.heappush(self._heap, (task.priority, next(self._counter), tid))
            elif task.status == TaskStatus.AGENT0_REVIEW:
                # Immediately run evaluator if wired.
                self._agent0_review(task)
            logger.info("filed task %s op=%s owner=%s status=%s", tid, op, owner_agent, task.status)
            return task

    def approve(self, task_id: str) -> QueueTask | None:
        """User approves a hard-gated task. Moves to READY."""
        with self._lock:
            t = self._tasks.get(task_id)
            if not t:
                return None
            if t.status != TaskStatus.NEEDS_APPROVAL:
                return t
            heapq.heappush(self._heap, (t.priority, next(self._counter), t.id))
            self._log_change("approved", t, status=TaskStatus.READY)
            return t

    def deny(self, task_id: str, reason: str = "user denied") -> QueueTask | None:
        with self._lock:
            t = self._tasks.get(task_id)
            if not t:
                return None
            self._log_change("denied", t, status=TaskStatus.DEAD_LETTER, last_error=reason)
            return t

    def _agent0_review(self, task: QueueTask) -> None:
        if self._agent0_evaluate is None:
            # Agent 0 not wired - tasks sit in agent0_review until enabled.
            logger.warning("agent0 not configured - task %s stalled in agent0_review", task.id)
            return
        # Build an agent0 Task from payload - caller is expected to have
        # populated payload.remote_path, payload.payload_ext, payload.tag.
        from agents.agent0_gatekeeper import Task as Agent0Task

        a0_task = Agent0Task(
            op=task.op,
            originating_agent=task.owner_agent,
            remote_path=task.payload.get("remote_path", ""),
            payload_ext=task.payload.get("payload_ext", ""),
            tag=task.payload.get("tag"),
            signature=task.payload.get("signature"),
        )
        decision = self._agent0_evaluate(a0_task)
        if decision.accepted:
            heapq.heappush(self._heap, (task.priority, next(self._counter), task.id))
            self._log_change("agent0_accepted", task,
                             extra={"criteria_passed": decision.criteria_passed},
                             status=TaskStatus.READY)
            return

        rej = decision.rejection
        last_error = f"agent0:{rej.reason_code}:{rej.reason_label}:{rej.message}"
        extra = {"reason_code": rej.reason_code, "label": rej.reason_label}

        if task.user_override:
            logger.warning("user_override=True - forcing task %s past agent0 rejection %s",
                           task.id, rej.reason_code)
            heapq.heappush(self._heap, (task.priority, next(self._counter), task.id))
            self._log_change("agent0_rejected_overridden", task, extra=extra,
                             status=TaskStatus.READY, last_error=last_error)
            return

        if rej.disposition == "retry_once" and task.retry_count == 0:
            self._log_change("agent0_rejected_retry", task, extra=extra,
                             status=TaskStatus.RETRY_PENDING, last_error=last_error,
                             retry_count=task.retry_count + 1)
            return

        self._log_change("agent0_rejected_dead", task, extra=extra,
                         status=TaskStatus.DEAD_LETTER, last_error=last_error)

    # ----- retry management ---------------------------------------
    def promote_retry(self, task_id: str) -> QueueTask | None:
        """Called by supervisor when a retry_pending task is eligible again."""
        with self._lock:
            t = self._tasks.get(task_id)
            if not t or t.status != TaskStatus.RETRY_PENDING:
                return t
            self._agent0_review(t)
            return t

    # ----- dispatch -----------------------------------------------
    def _blocked(self, task: QueueTask) -> bool:
        for bid in task.blocked_by:
            dep = self._tasks.get(bid)
            if dep is None or dep.status != TaskStatus.COMPLETED:
                return True
        return False

    def _latest_status_from_log(self, task_id: str) -> str | None:
        """Return the most-recent on-disk status for *task_id* in task_queue.jsonl.

        Scans the log forward, keeping the last match - the JSONL is
        append-only so the final entry for a task is authoritative.
        Returns None when the log is absent or the task has no entries.

        Used by next_ready() to reject stale in-memory heap entries that a
        concurrent Scheduler process already completed or failed.
        """
        if not self._queue_log.exists():
            return None
        latest: str | None = None
        try:
            with self._queue_log.open("r", encoding="utf-8", errors="replace") as f:
                for raw_line in f:
                    line = raw_line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                    except _UNREADABLE_LINE:
                        continue
                    t = self._task_dict_from_record(rec)
                    if t is not None and t.get("id") == task_id:
                        s = t.get("status")
                        if s and isinstance(s, str):
                            latest = s
        except OSError:
            pass
        return latest

    def next_ready(self) -> QueueTask | None:
        """Pop the highest-priority READY task whose dependencies are satisfied.

        Blocked tasks are re-queued for a later pass and the scan continues
        to lower-priority candidates - a blocked high-prio task must not
        starve ready lower-prio ones.

        Cross-process guard (P-audit3-followup-single-scheduler): before
        marking a candidate in-progress, re-reads its latest status from
        task_queue.jsonl so that a concurrent Scheduler instance that already
        wrote a terminal event does not get re-dispatched by a stale heap.

        Cross-process INTAKE: ``refresh()`` runs first so a task appended
        to task_queue.jsonl by a separate process (the weekly cron shim)
        is dispatchable without restarting the supervisor. It is a bare
        ``stat()`` when nothing changed, and it never raises.

        Raises when the dispatch cannot be logged. After an OSError the task
        is READY and back in its place, so a later call tries it again.
        """
        with self._lock:
            self.refresh()
            requeue: list[tuple[int, int, str]] = []
            picked: QueueTask | None = None
            while self._heap:
                prio, seq, tid = heapq.heappop(self._heap)
                t = self._tasks.get(tid)
                if not t:
                    continue
                if t.status != TaskStatus.READY:
                    continue
                if self._blocked(t):
                    requeue.append((prio, next(self._counter), tid))
                    continue
                # Disk-verify before dispatch: a second Scheduler process may
                # have already transitioned this task (e.g. to 'completed')
                # without our in-memory state knowing.
                disk_status = self._latest_status_from_log(tid)
                if disk_status and disk_status != TaskStatus.READY:
                    t.status = disk_status
                    t.updated_at = _iso_now()
                    logger.warning(
                        "next_ready: task %s heap says READY but disk=%s "
                        "- dropping stale entry (cross-process race guard)",
                        tid, disk_status,
                    )
                    continue
                picked = t
                break
            # Back on the heap before the write, which can raise.
            for entry in requeue:
                heapq.heappush(self._heap, entry)
            if picked is not None:
                self._log_dispatch(picked, (prio, seq, tid))
            return picked

    def _log_dispatch(self, task: QueueTask, entry: tuple[int, int, str]) -> None:
        try:
            self._log_change("dispatched", task, status=TaskStatus.IN_PROGRESS)
        except OSError:
            heapq.heappush(self._heap, entry)
            raise

    def complete(self, task_id: str, result: Any = None) -> QueueTask | None:
        with self._lock:
            t = self._tasks.get(task_id)
            if not t:
                return None
            try:
                self._log_change("completed", t, status=TaskStatus.COMPLETED, result=result)
            except _UNWRITABLE_VALUE as exc:
                # The work is done, so only the result is given up.
                logger.warning("task %s: result not stored (%s)", task_id, type(exc).__name__)
                note = {"result_not_stored": type(exc).__name__}
                self._log_change("completed", t, status=TaskStatus.COMPLETED, result=note)
            return t

    def fail(self, task_id: str, error: str) -> QueueTask | None:
        with self._lock:
            t = self._tasks.get(task_id)
            if not t:
                return None
            self._log_change("failed", t, status=TaskStatus.FAILED, last_error=error)
            return t

    def dismiss(self, task_id: str, result: dict[str, Any]) -> QueueTask | None:
        """Complete a task that is not running; None if it runs or is unknown."""
        # One locked step, so the dispatcher cannot take the task in between.
        with self._lock:
            t = self._tasks.get(task_id)
            if t is None or t.status == TaskStatus.IN_PROGRESS:
                return None
            return self.complete(task_id, result=result)

    def record_running(self, op: str, owner_agent: str) -> QueueTask:
        """Log work that starts now, outside the dispatch loop, as in_progress.

        The Phase 3 watcher (``ops/rc_supervisor.py``) reads the queue file to
        learn whether this process is busy. The caller ends the task with
        ``complete()`` or ``fail()``.
        """
        with self._lock:
            now = _iso_now()
            task = QueueTask(
                id=f"t-{uuid.uuid4().hex[:12]}", op=op, owner_agent=owner_agent,
                priority=100, status=TaskStatus.IN_PROGRESS,
                created_at=now, updated_at=now,
            )
            self._append_log("dispatched", task)
            self._tasks[task.id] = task
            return task

    # ----- inspection ---------------------------------------------
    def get(self, task_id: str) -> QueueTask | None:
        return self._tasks.get(task_id)

    def list_by_status(self, status: str) -> list[QueueTask]:
        return [t for t in self._tasks.values() if t.status == status]

    def snapshot(self) -> dict[str, Any]:
        counts: dict[str, int] = {}
        for t in self._tasks.values():
            counts[t.status] = counts.get(t.status, 0) + 1
        return {
            "total": len(self._tasks),
            "by_status": counts,
            "ts": _iso_now(),
        }

    def recent_events(self, limit: int = 10) -> list[dict[str, Any]]:
        """Return the most-recent N events from ``task_queue.jsonl`` in
        reverse-chronological order. Each entry carries only the fields
        the dashboard ticker needs so the response stays small.
        """
        if not self._queue_log.exists():
            return []
        cap = max(1, min(int(limit or 10), 200))
        events: list[dict[str, Any]] = []
        try:
            with self._queue_log.open("r", encoding="utf-8", errors="replace") as f:
                for raw_line in f:
                    line = raw_line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                    except _UNREADABLE_LINE:
                        continue
                    t = self._task_dict_from_record(rec)
                    if t is None:
                        continue
                    events.append({
                        "ts": rec.get("ts"),
                        "event": rec.get("event"),
                        "task_id": t.get("id"),
                        "op": t.get("op"),
                        "owner_agent": t.get("owner_agent"),
                        "status": t.get("status"),
                        "priority": t.get("priority"),
                    })
        except OSError:
            return []
        # Trim to the last `cap` entries then reverse for newest-first.
        return list(reversed(events[-cap:]))

    # ----- reconciliation (audit-8 H-02) --------------------------
    @staticmethod
    def _parse_iso_ts(ts: str | None) -> datetime | None:
        """Parse an ISO-8601 timestamp string to an aware datetime.

        Returns ``None`` for malformed / missing input so the caller
        can fall through to "skip this task" instead of raising. Both
        ``+00:00`` and ``Z`` suffixes are accepted; naive timestamps
        are treated as UTC (defensive - the scheduler always writes
        ``+00:00`` via ``_iso_now()``).
        """
        if not ts:
            return None
        try:
            s = ts.replace("Z", "+00:00") if ts.endswith("Z") else ts
            dt = datetime.fromisoformat(s)
        except (TypeError, ValueError):
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt

    def reconcile_stale_in_progress(
        self,
        stale_seconds: float = _RECONCILE_STALE_SEC,
        reason: str = _RECONCILE_TIMEOUT_REASON,
        stale_after: Callable[[QueueTask], float] | None = None,
    ) -> list[str]:
        """Close out any IN_PROGRESS task whose ``updated_at`` is older
        than ``stale_seconds``. Emits a terminal ``failed`` event for
        each via ``self.fail()`` so the per-task last-event view
        converges and the audit math (filed == completed + failed +
        dead-letter + ready-still-pending) reconciles.

        Audit-8 H-02 closes the state-machine leak where 449 dispatched
        envelopes never reached a terminal event. The 30-minute window
        matches the audit-8 proposal; bound generously to avoid racing
        long-running LLM tasks that legitimately stay in_progress.
        ``stale_after`` gives the age for one task when its own time limit
        is longer; it never shortens ``stale_seconds``.

        Returns the list of reconciled task IDs (empty when nothing
        was stale). Safe to call from any thread - takes the same RLock
        as ``fail()``.
        """
        if stale_seconds <= 0:
            return []
        now = datetime.now(timezone.utc)
        reconciled: list[str] = []
        with self._lock:
            # Snapshot ids first so we can call fail() (which takes the
            # same lock) without mutating the dict mid-iteration.
            stale_ids: list[str] = []
            for tid, t in self._tasks.items():
                if t.status != TaskStatus.IN_PROGRESS:
                    continue
                dt = self._parse_iso_ts(t.updated_at)
                if dt is None:
                    continue
                age_s = (now - dt).total_seconds()
                limit_s = stale_seconds
                if stale_after is not None:
                    limit_s = max(limit_s, stale_after(t))
                if age_s >= limit_s:
                    stale_ids.append(tid)
            for tid in stale_ids:
                t = self._tasks.get(tid)
                if t is None or t.status != TaskStatus.IN_PROGRESS:
                    continue
                self.fail(tid, error=reason)
                reconciled.append(tid)
            if reconciled:
                logger.warning(
                    "reconciler: closed %d stale in_progress task(s) "
                    "older than %.0fs (reason=%s): %s",
                    len(reconciled), stale_seconds, reason,
                    ", ".join(reconciled[:10])
                    + (" ..." if len(reconciled) > 10 else ""),
                )
        return reconciled

    # Gate-limbo states the reaper targets. IN_PROGRESS is handled by
    # reconcile_stale_in_progress; terminal states are already closed.
    _GATE_LIMBO_STATES = frozenset({
        TaskStatus.NEEDS_APPROVAL,
        TaskStatus.AGENT0_REVIEW,
        TaskStatus.RETRY_PENDING,
    })

    def reconcile_stale_gated(
        self,
        stale_seconds: float = _GATE_LIMBO_STALE_SEC,
        reason: str = _GATE_LIMBO_REASON,
    ) -> list[str]:
        """Dead-letter any gate-limbo task whose ``updated_at`` is older
        than ``stale_seconds``.

        Gate-limbo = a non-terminal state that waits on an external actor
        (NEEDS_APPROVAL -> operator approve, AGENT0_REVIEW -> agent 0,
        RETRY_PENDING -> promote_retry). When that actor never arrives the
        envelope leaks. WP-F5-H02 closes that leak by transitioning such
        long-abandoned tasks to DEAD_LETTER (terminal) with a
        ``reaped_gate_limbo`` event, so the filed == completed + failed +
        dead-letter + still-pending audit math converges.

        The threshold defaults to 7 days (vs the 30-minute IN_PROGRESS
        window) so a genuine pending approval is never reaped out from
        under the operator. ``stale_seconds <= 0`` disables the scan.

        Returns the list of reaped task IDs (empty when nothing was
        stale). Safe to call from any thread - takes the same RLock as
        ``_append_log``.
        """
        if stale_seconds <= 0:
            return []
        now = datetime.now(timezone.utc)
        reaped: list[str] = []
        with self._lock:
            stale_ids: list[str] = []
            for tid, t in self._tasks.items():
                if t.status not in self._GATE_LIMBO_STATES:
                    continue
                dt = self._parse_iso_ts(t.updated_at)
                if dt is None:
                    continue
                if (now - dt).total_seconds() >= stale_seconds:
                    stale_ids.append(tid)
            for tid in stale_ids:
                t = self._tasks.get(tid)
                if t is None or t.status not in self._GATE_LIMBO_STATES:
                    continue
                self._log_change("reaped_gate_limbo", t,
                                 status=TaskStatus.DEAD_LETTER, last_error=reason)
                reaped.append(tid)
            if reaped:
                logger.warning(
                    "gate-limbo reaper: dead-lettered %d stale task(s) "
                    "older than %.0fs (reason=%s): %s",
                    len(reaped), stale_seconds, reason,
                    ", ".join(reaped[:10])
                    + (" ..." if len(reaped) > 10 else ""),
                )
        return reaped


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    s = Scheduler()
    print(json.dumps(s.snapshot(), indent=2))
