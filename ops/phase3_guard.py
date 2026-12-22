"""Checks the Phase 3 watcher of ops/rc_supervisor.py makes before it ends a process."""
# identify (RM-2248): the lockfile outlives its process and Windows reuses
# process ids, so the recorded id can belong to an unrelated program. A match
# needs two things. The process was created no later than the lockfile's own
# time, because a reused id is always created after its first owner ended. And
# its command line runs `-m agents.supervisor`, which also covers a clock that
# was set back. Anything that cannot be read is UNKNOWN, and the watcher never
# ends an UNKNOWN process.
#
# KillGuard.code_hold (RM-2246): a stale-code kill replaces a WORKING process,
# so the code on disk must be able to start first. Each changed file is
# compiled, then a child process imports agents.supervisor. The check runs on a
# thread of its own, because the caller is the loop that also watches the app.
# It repeats when the code changes and every RETRY_S, so a fix anywhere lets
# the reload go ahead.
from __future__ import annotations

import contextlib
import itertools
import os
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING

try:
    import psutil
except ImportError:   # then every identity reads UNKNOWN and nothing is ended
    psutil = None

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    # argv, folder, environment, timeout -> exit code (None = timeout), stderr
    Runner = Callable[[list[str], Path, dict[str, str], float], tuple[int | None, bytes]]
    # files, folders, folders to skip (relative to the checkout root)
    Watched = tuple[Iterable[str], Iterable[str], Iterable[str]]

PHASE3 = "phase3"     # the process that wrote the lockfile
OTHER = "other"       # a running process, but not that one
GONE = "gone"
UNKNOWN = "unknown"   # it could not be read

CHECKING = "stale_code_checking"
UNSTARTABLE = "stale_code_unstartable"

_MODULE_ARGS = ("-m", "agents.supervisor")
# Clock granularity only; the same slack ops/launcher/service_host.py
# lock_holder_alive uses for the same comparison.
_CREATED_SLACK_S = 2.0

# The import takes about 1 s; the limit leaves room for a loaded machine. Past
# it the answer is "cannot start", and the retry asks again.
IMPORT_TIMEOUT_S = 60.0
RETRY_S = 120.0
# An older pass is asked again: a running task can hold the kill for half an
# hour after the check.
PASS_FRESH_S = 30.0
# The check ends itself after IMPORT_TIMEOUT_S; one that has not is given up.
ABANDON_S = 180.0


def _epoch(value: object) -> float | None:
    try:
        stamp = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.timestamp()


# started_at, else heartbeat_at: an old lockfile has no start time, but its
# process was running when it wrote the heartbeat.
def recorded_epoch(lock: dict[str, object]) -> float | None:
    """Return the time by which the lockfile's process already existed."""
    started = _epoch(lock.get("started_at"))
    return _epoch(lock.get("heartbeat_at")) if started is None else started


def identify(pid: int, lock: dict[str, object]) -> str:
    """Say whether a process id still belongs to the process that wrote the lockfile."""
    recorded = recorded_epoch(lock)
    if psutil is None or recorded is None:
        return UNKNOWN
    try:
        proc = psutil.Process(pid)
        if proc.create_time() > recorded + _CREATED_SLACK_S:
            return OTHER
        argv = proc.cmdline()
    except psutil.NoSuchProcess:
        return GONE
    except (psutil.Error, OSError, ValueError, OverflowError):
        return UNKNOWN
    if not argv:
        return UNKNOWN
    return PHASE3 if _MODULE_ARGS in itertools.pairwise(argv) else OTHER


def changed_sources(root: Path, watched: Watched, since: float) -> list[Path]:
    """List the watched Python files that changed after a time."""
    files, dirs, skipped = watched
    skip = {root / rel for rel in skipped}
    found = [root / rel for rel in files]
    for rel in dirs:
        for folder, subdirs, names in os.walk(root / rel):
            here = Path(folder)
            subdirs[:] = [d for d in subdirs if d != "__pycache__"
                          and not d.startswith(".") and here / d not in skip]
            found += [here / name for name in names if name.endswith(".py")]
    changed = []
    for path in found:
        with contextlib.suppress(OSError):
            if path.stat().st_mtime > since:
                changed.append(path)
    return changed


def _compile_error(path: Path) -> str:
    try:
        compile(path.read_bytes(), str(path), "exec", dont_inherit=True)
    except FileNotFoundError:   # gone again since the walk
        return ""
    except (SyntaxError, ValueError) as exc:
        return f"{path.name}: {type(exc).__name__}: {exc}"
    return ""


# The child leaves nothing behind: its log and state folders are a temp folder,
# -B keeps it from writing .pyc files, and importing agents.supervisor opens no
# port and starts no thread (tests/test_phase3_guard_code_check_rm2246.py). It
# runs this process's interpreter in the checkout root, as Phase 3 does: the
# service host starts both services that way.
def startup_error(root: Path, sources: Iterable[Path], run: Runner) -> str:
    """Return why the code on disk cannot start, or an empty string when it can."""
    broken = next(filter(None, map(_compile_error, sources)), "")
    if broken:
        return broken
    with tempfile.TemporaryDirectory(prefix="rc-phase3-check-",
                                     ignore_cleanup_errors=True) as tmp:
        env = {**os.environ, "RC_PHASE3_STATE_DIR": tmp, "RC_PHASE3_LOG_DIR": tmp}
        code, errors = run([sys.executable, "-B", "-c", "import agents.supervisor"],
                           root, env, IMPORT_TIMEOUT_S)
        if code == 0:
            return ""
        if code is None:
            return f"the import did not end in {IMPORT_TIMEOUT_S:.0f}s"
        lines = errors.decode("utf-8", "replace").split("\n")
        last = next((line.strip() for line in reversed(lines) if line.strip()), "")
        return last[:300] or f"the import ended with code {code}"


@dataclass
class _Job:
    # One running check: the code time it is for, and its answer.
    code: float
    began: float
    answers: list[str] = field(default_factory=list)
    thread: threading.Thread | None = None


# What the watcher asks before it ends a process.
class _KillGuard:
    identify = staticmethod(identify)

    def __init__(self, root: Path, log: Callable[[str], None], run: Runner,
                 watched: Watched) -> None:
        """Take the checkout root, the log, the child runner and what to watch."""
        # A plain attribute so a test can set its own clock and check.
        self._clock = time.monotonic
        self._check = lambda since: startup_error(
            root, changed_sources(root, watched, since), run)
        self._log = log
        self._job: _Job | None = None
        # The last answer: the code time it is for, the error ("" = it can
        # start) and when it came.
        self._answer: tuple[float | None, str, float] = (None, "", 0.0)
        self._logged: float | None = None

    # code = the newest change time of the watched files; since = the start
    # time of the running process.
    def code_hold(self, code: float | None, since: float | None) -> str | None:
        """Name the reason to keep the old process, or None to go ahead."""
        if code is None:
            return CHECKING
        now = self._clock()
        self._settle(now)
        known, error, at = self._answer
        current = known == code
        if current and not error and now - at < PASS_FRESH_S:
            return None
        if self._job is None and not (current and error and now - at < RETRY_S):
            self._job = self._start(_Job(code, now), since or 0.0)
        return UNSTARTABLE if current and error else CHECKING

    def _start(self, job: _Job, since: float) -> _Job:
        def run() -> None:
            try:
                job.answers.append(self._check(since))
            except OSError as exc:
                job.answers.append(f"no check: {type(exc).__name__}: {exc}")

        job.thread = threading.Thread(target=run, name="phase3-code-check", daemon=True)
        job.thread.start()
        return job

    # Takes the answer of a check that ended, or that is past any useful age,
    # and logs a refusal once for each state of the code.
    def _settle(self, now: float) -> None:
        job = self._job
        if job is None or (job.thread.is_alive() and now - job.began <= ABANDON_S):
            return
        self._job = None
        error = job.answers[0] if job.answers else "the check gave no answer"
        self._answer = (job.code, error, now)
        if error and self._logged != job.code:
            self._logged = job.code
            self._log("phase3 stale_code -- the new code cannot start, "
                      f"the old process stays: {error}")


KillGuard = _KillGuard
