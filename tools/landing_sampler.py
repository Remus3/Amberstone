"""Landing-run sampler: launch ONE gated whole-suite command and enforce its STOPs.

The s152 NA2 ruling (docs/_archive/2026-11/2026-11-07-s152-na2-gated-suite-
launch-ruling.md, condition 8 and STOPS) requires the landing agent's sampler
to run BEFORE launch, read every 10 s, write to a file in its own scratch
subfolder and enforce the stops. Until NA6 it existed only as prose. This tool
enforces the two STOPs owed by the s151 hand-off (LEDGER 2056):

- physical-memory STOP: available physical memory under PHYS_STOP_MB (1024)
  on PHYS_STOP_READS (2) CONSECUTIVE reads. A read at or above the floor
  resets the count; an unreadable read neither counts nor resets it.
- game-process STOP: any League / Riot / TFT process image (game_hits) on
  ONE read. An unreadable process list is no evidence, not a stop. Vanguard's
  tray and service (VANGUARD_IMAGES) are never a game (RM-2052).

It also RECORDS (no stop) free commit and, with --repo, that checkout's HEAD.
The other ruling stops (free commit on 3 reads, a HEAD / porcelain straddle,
harness reaps, WinError 1455) stay with the landing agent.

"Stop the run" targets ONLY the ONE child this sampler launched itself (the
gate process; its descendants are pytest and the xdist workers). It never
targets any other pid and never kills a game process: a game is a reason to
stop the suite, not a target. Once a STOP is decided the KILL runs FIRST and
unconditionally: no log write, git call or clock read sits between the
decision and PopenChild.stop():
1. `taskkill /F /T /PID <child pid>` (the whole tree), then a REAP_TIMEOUT_S
   wait for the child;
2. on ANY taskkill failure - TimeoutExpired, a missing taskkill
   (FileNotFoundError), a non-zero rc, or rc 0 with the child still alive -
   the fallback Popen.kill() (TerminateProcess on the held handle: the child
   pid only, NOT its descendants), then another REAP_TIMEOUT_S wait.
3. a child that EXITED BEFORE the kill (its pytest tree may not have):
   taskkill /F /T on its pid ONLY while handle_held() proves this sampler
   still holds the child's open process handle; else no taskkill. Either way
   it is 92 unless taskkill returned 0 ("child exited before kill;
   descendants unverified"); in practice taskkill reports an exited root as
   not found.
VOID.json records taskkill_rc / taskkill_error, fallback, child_rc,
child_exited, exited_before_kill, handle_held, note and tree_confirmed
(taskkill rc 0 AND the child exited).

Pid-reuse basis for step 3 (checked 2026-11-07): Microsoft Learn "Process
Handles and Identifiers" documents that a process handle stays valid until
closed even after the process terminates, but formally promises the
identifier only "until the process has been terminated". The reservation
past termination is kernel behaviour described by Microsoft's Raymond Chen
(The Old New Thing, 2011-01-07, "When does a process ID become available for
reuse?"): the PID lives as long as the process object, and the object lives
while any handle to it is open. CPython's Windows Popen keeps that handle in
`_handle` and its poll() / wait() / kill() never close it (Lib/subprocess.py,
Python 3.14: Handle.Close runs only on Close() or garbage collection), and
PopenChild holds the Popen for the sampler's lifetime.

Diagnostics come AFTER the kill and are best-effort, each guarded: a failed
samples.jsonl row never stops monitoring or the kill (loud stderr once), and
a failed VOID.json write forces exit 92 with a loud stderr line - never a
traceback exit 1. The kill never depends on poll(): poll is a guarded
diagnostic (exited_before_kill / poll_error), confirmation is a guarded reap
of the held handle, and a failed poll with the handle held still runs
taskkill (without the handle, the Popen.kill fallback).

Residual (documented, not fixed): `/T` walks descendants by their recorded
parent pid at kill time. Windows does not invalidate a parent pid when the
parent exits, so pid reuse can, rarely, put an unrelated process whose dead
parent had the same pid as a member of this tree under the /T walk. The held
handle protects only the child's own pid.

Sequence: one "pre" read; a stop already holding there REFUSES. With
--min-launch-physical-mb N (the standing launch ruling's line, S144-R-20: s152
NA2 condition 2, at -n 4 the s159 adjudicator ruling 2 in LEDGER 2101) a
second "pre" read follows LAUNCH_READ_GAP_S (10) s later, and the launch
needs BOTH reads at or above N: a read under N, or an unreadable one
(fail-closed, unlike the in-run rule), REFUSES with REFUSED.json naming the
line and both readings. Nothing sits between the second read and the launch
but its own log row. N is the landing agent's argument, never a constant
here: the ruling's reverses-if moves it. Then the command is launched
(child stdout and stderr to --child-log, CREATE_NO_WINDOW on Windows) and
read every --interval seconds until the child exits or a
stop holds. From the launch on, the launch and the whole monitoring loop sit
in ONE try / except BaseException: any exception or KeyboardInterrupt (a
reader, wait(), a log row, the void itself) takes the same kill-first path
(VOID.json reason "sampler_interrupted" or "sampler_error: <type>") and
nothing is re-raised. Every stdout / stderr line goes through _emit, which
never raises and leaves nothing buffered for the exit flush.

Exit codes (the one table; docs/OPERATIONS.md Session procedure repeats it):
- the child's own exit code: it exited by itself, no STOP (assert the gate's
  summary line in --child-log);
- 90 EXIT_VOID: a real STOP; taskkill /F /T returned 0, the child is
  confirmed exited, and VOID.json was written;
- 91 EXIT_REFUSED: a STOP at a pre-launch read, or a pre-launch read
  short of the launch line (--min-launch-physical-mb; each of the two reads
  must meet it); nothing launched; REFUSED.json best-effort;
- 92 EXIT_VOID_UNCONFIRMED: a STOP or an interruption whose kill is NOT
  confirmed - the fallback was needed (the gate is dead but pytest and its
  workers are NOT confirmed dead: the gate holds no job object), the child
  exited before the kill and taskkill did not return 0, the child is not
  confirmed exited, stop() itself raised - or VOID.json could not be
  written. A loud stderr line says which; the landing agent must find and
  end the remaining suite tree by hand;
- 93 EXIT_LAUNCH_FAILED: launch raised any Exception (or was interrupted)
  and handed back no child; nothing to kill, no VOID.json;
- 94 EXIT_INTERRUPTED: the sampler itself was interrupted or failed after
  the launch (no STOP); the child tree kill is confirmed as for 90 and
  VOID.json was written. Never graded.

Readers reuse the vendored kit and the launcher (no subprocess per read):
physical = ops/fleet_kit/fleet_lanes.py free_ram_mb (GlobalMemoryStatusEx
ullAvailPhys; read 2026-11-07 against GetPerformanceInfo PhysicalAvailable:
25045.1 vs 25045.3 MB), commit = ops/fleet_kit/fleet_suite_gate.py
free_commit_mb, process names = ops/launcher/updater.py running_process_names
(Toolhelp32 snapshot).

Usage (from the repo root; the gate command words unchanged after `--`):
    python tools/landing_sampler.py --dir <scratch>/landing-sampler \
        --child-log <scratch>/suite.txt --repo <main checkout> \
        --min-launch-physical-mb <the standing launch line> \
        -- python ops/fleet_kit/fleet_suite_gate.py run --owner <id> ...
Output: <dir>/samples.jsonl (one ASCII JSON line per read), plus VOID.json or
REFUSED.json; one final stdout line `landing_sampler: ...`.
"""

from __future__ import annotations

import argparse
import contextlib
import functools
import importlib
import json
import math
import operator
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable, Optional

_REPO = Path(__file__).resolve().parent.parent
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from core.jsonl_append import append_lines

PHYS_STOP_MB = 1024
PHYS_STOP_READS = 2
INTERVAL_S = 10.0
# The launch ruling's "2 reads 10 s apart" (S144-R-20); the line itself is
# the caller's argument (min_launch_physical_mb), never a constant here.
LAUNCH_READ_GAP_S = 10.0
KILL_TIMEOUT_S = 30
REAP_TIMEOUT_S = 10.0
EXIT_LAUNCH_FAILED = 93
EXIT_VOID = 90
EXIT_REFUSED = 91
EXIT_VOID_UNCONFIRMED = 92
EXIT_INTERRUPTED = 94

# Lower-case image names. The s152 ruling's list: LeagueClient*, League of
# Legends, RiotClient*; plus "Riot Client.exe" and the TFT game image
# (core/hot_reload.py GAME_PROCESS_NAMES).
GAME_IMAGE_PREFIXES = ("league of legends", "leagueclient", "riotclient", "riot client")
GAME_IMAGES = frozenset({"tftclient-win64-shipping.exe"})
# RM-2052: the s152 list also named vgc and vgtray, but Vanguard's tray and
# service stay resident whenever Vanguard is installed, game or no game, so
# they refused every graded run. They are never a game here (the same rule
# as core/hot_reload.py, ops/launcher/updater.py and rc-shell riot_watcher.js);
# a real game always brings a League / Riot / TFT image above. game_hits
# drops these even if a later pattern would match them.
VANGUARD_IMAGES = frozenset({"vgc.exe", "vgtray.exe"})

_CREATE_NO_WINDOW = 0x08000000


def _flags() -> int:
    """CREATE_NO_WINDOW on Windows (a windowless parent's console child);
    0 elsewhere, where creationflags must be 0."""
    return _CREATE_NO_WINDOW if sys.platform == "win32" else 0


def game_hits(names: Iterable[str]) -> list:
    """Sorted lower-case League / Riot / TFT images among `names`."""
    hits = set()
    for name in names:
        low = str(name).lower()
        if low in VANGUARD_IMAGES:  # never a game (RM-2052)
            continue
        if low in GAME_IMAGES or low.startswith(GAME_IMAGE_PREFIXES):
            hits.add(low)
    return sorted(hits)


class StopTracker:
    """The two STOPs over a stream of reads; update() returns a reason or None."""

    def __init__(self, phys_stop_mb: float = PHYS_STOP_MB, phys_stop_reads: int = PHYS_STOP_READS) -> None:
        self.phys_stop_mb = phys_stop_mb
        self.phys_stop_reads = phys_stop_reads
        self.low_streak = 0

    def update(self, physical_mb: Optional[float], names: Optional[Iterable[str]]) -> Optional[str]:
        if physical_mb is not None:
            if physical_mb < self.phys_stop_mb:
                self.low_streak += 1
            else:
                self.low_streak = 0
        hits = game_hits(names) if names is not None else []
        if hits:
            return "game process " + ", ".join(hits)
        if self.low_streak >= self.phys_stop_reads:
            return f"physical {physical_mb:.0f} MB < {self.phys_stop_mb} MB on {self.low_streak} consecutive reads"
        return None


# ---------------------------------------------------------------- readers


def _kit(name: str):
    return importlib.import_module(f"ops.fleet_kit.{name}")


def read_physical_mb() -> Optional[float]:
    return _kit("fleet_lanes").free_ram_mb()


def read_commit_mb() -> Optional[float]:
    return _kit("fleet_suite_gate").free_commit_mb()


def read_process_names() -> frozenset:
    from ops.launcher.updater import running_process_names

    return running_process_names()


def read_head(repo: Path) -> Optional[str]:
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            creationflags=_flags(),
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    out = proc.stdout.strip()
    return out if proc.returncode == 0 and out else None


# ---------------------------------------------------------------- the child


def _err(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"[:200]


class PopenChild:
    """The one launched child. stop() is the sampler's ONLY kill."""

    def __init__(self, proc, run: Callable = subprocess.run) -> None:
        self.proc = proc
        self.pid = proc.pid
        self._run = run

    def wait(self, timeout: float) -> Optional[int]:
        try:
            return self.proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            return None

    def _reap(self, reap_s: float) -> Optional[int]:
        """Confirmation only: the exit code within reap_s, else None. Never
        raises, and independent of wait() so a broken monitor wait cannot
        void a confirmation."""
        try:
            return self.proc.wait(timeout=reap_s)
        except BaseException:  # noqa: BLE001 - unconfirmed on any failure, re-raise nothing
            return None

    def handle_held(self) -> bool:
        """True only while this sampler provably holds an OPEN process handle
        to the child: CPython's Windows Popen keeps it in `_handle`, a
        Handle(int) that poll() / wait() / kill() never close (only Close()
        or GC does). Anything else (POSIX, a closed or missing handle) is
        False: the pid is then not provably unreused."""
        handle = getattr(self.proc, "_handle", None)
        return handle is not None and getattr(handle, "closed", True) is False

    def _taskkill(self, out: dict) -> None:
        try:
            res = self._run(
                kill_tree_argv(self.pid),
                capture_output=True,
                text=True,
                timeout=KILL_TIMEOUT_S,
                creationflags=_flags(),
                check=False,
            )
            out["taskkill_rc"] = res.returncode
        except BaseException as exc:  # noqa: BLE001 - timeout, missing exe, anything: recorded
            out["taskkill_error"] = _err(exc)

    def stop(self, reap_s: float = REAP_TIMEOUT_S) -> dict:
        """Run taskkill /F /T on the child's pid; on any failure, Popen.kill on
        the held handle (child pid only). Never raises. The kill never
        depends on poll(): poll is a guarded diagnostic, confirmation is a
        guarded reap."""
        out = {
            "pid": self.pid,
            "taskkill_rc": None,
            "taskkill_error": None,
            "fallback": None,
            "child_rc": None,
            "child_exited": False,
            "tree_confirmed": False,
            "exited_before_kill": False,
            "handle_held": False,
            "poll_error": None,
            "note": None,
        }
        pre = None
        try:
            pre = self.proc.poll()
            out["exited_before_kill"] = pre is not None
        except BaseException as exc:  # noqa: BLE001 - diagnostic only; the kill goes on
            out["poll_error"] = _err(exc)
        with contextlib.suppress(BaseException):
            out["handle_held"] = self.handle_held()
        # /T only while the pid is provably this child's: the open handle
        # reserves it even after exit; else a poll that read it running.
        tried = out["handle_held"] or (out["poll_error"] is None and pre is None)
        if tried:
            self._taskkill(out)
        rc = self._reap(reap_s) if out["taskkill_rc"] == 0 else None
        if rc is None and out["exited_before_kill"]:
            rc = pre
        elif rc is None:
            try:
                self.proc.kill()
                out["fallback"] = "Popen.kill"
            except BaseException as exc:  # noqa: BLE001 - recorded; the child is then unconfirmed
                out["fallback"] = "Popen.kill failed: " + _err(exc)
            rc = self._reap(reap_s)
        out["child_rc"] = rc
        out["child_exited"] = rc is not None
        out["tree_confirmed"] = out["taskkill_rc"] == 0 and out["fallback"] is None and rc is not None
        if out["exited_before_kill"] and not out["tree_confirmed"]:
            out["note"] = "child exited before kill; descendants unverified" + (
                "" if tried else " (no open handle, so the pid may be reused: taskkill skipped)"
            )
        return out


def kill_tree_argv(pid: int) -> list:
    return ["taskkill", "/F", "/T", "/PID", str(int(pid))]


def launch_child(cmd: list, child_log: Path) -> PopenChild:
    """Start `cmd` with stdout + stderr appended to `child_log`."""
    child_log.parent.mkdir(parents=True, exist_ok=True)
    child = None
    try:
        with child_log.open("ab") as fh:
            proc = subprocess.Popen(
                cmd, stdin=subprocess.DEVNULL, stdout=fh, stderr=subprocess.STDOUT, creationflags=_flags()
            )
            child = PopenChild(proc)
    except OSError:
        if child is None:
            raise
        # Only the parent's log-handle close failed: the child runs and is held.
    return child


# ---------------------------------------------------------------- the loop


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _append(path: Path, row: dict) -> None:
    append_lines(path, json.dumps(row) + "\n")


def _marker(path: Path, row: dict) -> None:
    # The repo's one atomic writer (RM-258 / RM-261 guard): a per-writer
    # scratch name and the PermissionError retry, never a hand-rolled rename.
    from core.polled_json import atomic_write_bytes

    atomic_write_bytes(path, (json.dumps(row, indent=1) + "\n").encode("ascii"))


def _call(reader: Optional[Callable], errors: dict, key: str):
    if reader is None:
        return None
    try:
        return reader()
    except Exception as exc:  # noqa: BLE001 - a failed read is recorded, not fatal
        errors[key] = f"{type(exc).__name__}: {exc}"[:200]
        return None


def run_sampler(
    cmd: list,
    out_dir: Path,
    *,
    launch: Callable,
    physical: Optional[Callable] = read_physical_mb,
    commit: Optional[Callable] = read_commit_mb,
    names: Optional[Callable] = read_process_names,
    head: Optional[Callable] = None,
    interval: float = INTERVAL_S,
    clock: Callable[[], str] = _now,
    reap_s: float = REAP_TIMEOUT_S,
    min_launch_physical_mb: Optional[float] = None,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Read, launch, read every `interval` s. Returns the child's rc, or
    EXIT_REFUSED / EXIT_LAUNCH_FAILED / EXIT_VOID / EXIT_VOID_UNCONFIRMED.

    min_launch_physical_mb (None = today's single pre read): a second pre
    read `sleep(LAUNCH_READ_GAP_S)` after the first, and a launch only when
    BOTH physical reads are readable and >= the line (S144-R-20)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    log = out_dir / "samples.jsonl"
    tracker = StopTracker()
    warned = []

    def guarded(catch, fn: Callable, *args) -> Optional[str]:
        try:
            fn(*args)
        except catch as exc:
            msg = _err(exc)
            if not warned:
                warned.append(msg)
                _emit("stderr", f"landing_sampler: WARNING diagnostic write failed ({msg}); monitoring continues")
            return msg
        return None

    def write(fn: Callable, *args) -> Optional[str]:
        """A monitoring-time diagnostic write: an Exception is recorded, but a
        KeyboardInterrupt still reaches the kill path below."""
        return guarded(Exception, fn, *args)

    def final(fn: Callable, *args) -> Optional[str]:
        """An after-the-kill diagnostic write: re-raises nothing."""
        return guarded(BaseException, fn, *args)

    def read() -> tuple:
        """The stop-deciding reads only (no subprocess); commit rides along."""
        errors: dict = {}
        phys = _call(physical, errors, "physical")
        procs = _call(names, errors, "names")
        com = _call(commit, errors, "commit")
        return tracker.update(phys, procs), phys, procs, com, errors

    def stamp() -> Optional[str]:
        try:
            return clock()
        except Exception:  # noqa: BLE001 - a clock failure costs a timestamp, nothing else
            return None

    def row_for(phase: str, reason, phys, procs, com, errors: dict) -> dict:
        return {
            "phase": phase,
            "t": stamp(),
            "physical_mb": _mb(phys),
            "commit_mb": _mb(com),
            "games": None if procs is None else game_hits(procs),
            "head": _call(head, errors, "head"),
            "low_streak": tracker.low_streak,
            "stop": reason,
            "errors": errors,
        }

    reason, *vals = read()
    write(_append, log, row_for("pre", reason, *vals))
    line_info: dict = {}
    if not reason and min_launch_physical_mb is not None:
        first = vals[0]
        try:
            sleep(LAUNCH_READ_GAP_S)
        except Exception as exc:  # noqa: BLE001 - no second read, so the line is not met: refuse
            reason = f"launch line: the wait between the two reads failed ({_err(exc)})"
        else:
            # The second read is the last act before the launch but its own row.
            reason, *vals = read()
            write(_append, log, row_for("pre", reason, *vals))
            if not reason:
                reason = _launch_line_short(min_launch_physical_mb, first, vals[0])
                if reason:
                    line_info = {
                        "min_launch_physical_mb": min_launch_physical_mb,
                        "launch_reads_mb": [_finite_mb(first), _finite_mb(vals[0])],
                    }
    if reason:
        refused = {"phase": "refused", "t": stamp(), "reason": reason, "cmd": list(cmd), **line_info}
        failed = write(_marker, out_dir / "REFUSED.json", refused)
        if failed:
            _emit(
                "stderr",
                f"landing_sampler: REFUSED ({reason}) but REFUSED.json NOT written ({failed}); nothing launched",
            )
        return EXIT_REFUSED
    # From the launch on, ONE handler: any exception or KeyboardInterrupt
    # (a reader, wait(), a row, the void itself) goes through the same
    # kill-first path; nothing is re-raised.
    st: dict = {"child": None, "reason": None, "kill": None, "run_row": None}
    try:
        try:
            st["child"] = launch(cmd)
        except Exception as exc:  # noqa: BLE001 - any launch failure: no handle, nothing to kill
            write(_append, log, {"phase": "launch_failed", "t": stamp(), "error": _err(exc), "cmd": list(cmd)})
            return EXIT_LAUNCH_FAILED
        child = st["child"]
        while True:
            rc = child.wait(interval)
            if rc is not None:
                write(_append, log, {"phase": "exit", "t": stamp(), "rc": rc})
                return rc
            reason, *vals = read()
            if reason:
                # KILL FIRST: nothing (no write, no git, no clock) runs
                # between the stop decision and stop().
                st["reason"] = reason
                st["kill"] = _stop_child(child, reap_s)
                st["run_row"] = functools.partial(row_for, "run", reason, *vals)
                return _void(child, st["kill"], reason, out_dir, log, final, st["run_row"], stamp)
            write(_append, log, _with_tree(row_for("run", None, *vals), child))
    except BaseException as exc:  # noqa: BLE001 - re-raise nothing once launched: kill first
        child = st["child"]
        if child is None:
            final(_append, log, {"phase": "launch_failed", "t": stamp(), "error": _err(exc), "cmd": list(cmd)})
            _emit("stderr", f"landing_sampler: launch interrupted ({_err(exc)}); no child handle, nothing killed")
            return EXIT_LAUNCH_FAILED
        if st["kill"] is None:
            st["kill"] = _stop_child(child, reap_s)
        if st["reason"] is not None:
            # The STOP's kill already ran; only its diagnostics were cut short.
            return _void(child, st["kill"], st["reason"], out_dir, log, final, st["run_row"], stamp)
        why = "sampler_interrupted" if isinstance(exc, KeyboardInterrupt) else f"sampler_error: {type(exc).__name__}"
        return _void(child, st["kill"], why, out_dir, log, final, None, stamp, interrupted=_err(exc))


def _mb(value) -> Optional[float]:
    try:
        return None if value is None else round(float(value), 1)
    except (TypeError, ValueError):
        return None


def _finite_mb(value) -> Optional[float]:
    """_mb, with NaN / infinity as None, so REFUSED.json stays strict JSON."""
    mb = _mb(value)
    return mb if mb is not None and math.isfinite(mb) else None


def _meets(value, line: float) -> bool:
    """A read meets the launch line only when it is a finite number >= the
    line; None or NaN does not (fail-closed)."""
    mb = _finite_mb(value)
    return mb is not None and float(value) >= line


def _launch_line_short(line: float, first, second) -> Optional[str]:
    """None when both pre-launch reads meet the line; else the refusal
    reason, naming the line and both readings."""
    if _meets(first, line) and _meets(second, line):
        return None

    def shown(value) -> str:
        mb = _finite_mb(value)
        return "unreadable" if mb is None else f"{mb:.1f} MB"

    return (
        f"launch line {line:.1f} MB not met: physical {shown(first)} then {shown(second)} "
        f"on 2 reads {LAUNCH_READ_GAP_S:.0f} s apart (each must be >= {line:.1f} MB)"
    )


def _emit(stream_name: str, msg: str) -> None:
    """One line to sys.stdout / sys.stderr. Never raises, and leaves nothing
    buffered: a real fd gets os.write, so a closed pipe cannot fail the
    interpreter's exit flush (exit 120) after a VOID."""
    with contextlib.suppress(BaseException):
        stream = getattr(sys, stream_name, None)
        if stream is None:
            return
        data = msg + "\n"
        try:
            fd = stream.fileno()
        except (OSError, ValueError, AttributeError):
            stream.write(data)
            stream.flush()
            return
        stream.flush()
        os.write(fd, data.encode("ascii", "replace"))


def _stop_child(child, reap_s: float) -> dict:
    """child.stop(), never raising: an exception is recorded as unconfirmed."""
    try:
        return dict(child.stop(reap_s=reap_s))
    except BaseException as exc:  # noqa: BLE001 - VOID.json is written whatever stop() does
        return {"stop_error": _err(exc), "child_exited": False, "tree_confirmed": False}


def _void(
    child,
    kill: dict,
    reason: str,
    out_dir: Path,
    log: Path,
    write: Callable,
    run_row: Optional[Callable],
    stamp: Callable,
    interrupted: Optional[str] = None,
) -> int:
    """After the kill: best-effort, individually guarded diagnostics. 90 (a
    real STOP) or 94 (the sampler interrupted) only when the tree kill is
    confirmed AND VOID.json was written; else 92 + a loud stderr line."""
    failures = []
    if run_row is not None:
        failed = write(lambda: _append(log, run_row()))
        if failed:
            failures.append(f"samples.jsonl run row: {failed}")
    row = {"phase": "void", "t": stamp(), "reason": reason, "pid": getattr(child, "pid", None)}
    if interrupted is not None:
        row["error"] = interrupted
    row.update(kill)
    failed = write(_append, log, row)
    if failed:
        failures.append(f"samples.jsonl void row: {failed}")
    void_failed = write(_marker, out_dir / "VOID.json", row)
    confirmed = row.get("tree_confirmed") is True
    if confirmed and not void_failed:
        if failures:
            _emit("stderr", f"landing_sampler: VOID written, tree confirmed dead; log rows lost: {'; '.join(failures)}")
        return EXIT_INTERRUPTED if interrupted is not None else EXIT_VOID
    what = []
    if void_failed:
        what.append(f"VOID.json NOT written ({void_failed})")
    if row.get("stop_error"):
        what.append(f"stop() raised ({row['stop_error']})")
    if not row.get("child_exited"):
        what.append("child NOT confirmed exited")
    elif row.get("exited_before_kill") and not confirmed:
        what.append("child exited before kill; descendants unverified")
    elif not confirmed:
        what.append("suite tree NOT confirmed dead (fallback kill: the gate pid only)")
    _emit(
        "stderr",
        f"landing_sampler: VOID {reason}: {'; '.join(what)} (pid {row['pid']}; taskkill_rc "
        f"{row.get('taskkill_rc')}, fallback {row.get('fallback')}) - end the remaining suite tree by hand",
    )
    return EXIT_VOID_UNCONFIRMED


def main(argv: Optional[list] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--dir", required=True, type=Path, help="own scratch subfolder")
    p.add_argument("--child-log", required=True, type=Path, help="child stdout + stderr")
    p.add_argument("--repo", type=Path, default=None, help="checkout whose HEAD is recorded")
    p.add_argument("--interval", type=float, default=INTERVAL_S)
    p.add_argument(
        "--min-launch-physical-mb",
        type=float,
        default=None,
        help=(
            f"the standing launch line: launch only when 2 physical reads {LAUNCH_READ_GAP_S:.0f} s apart"
            " are each >= this many MB"
        ),
    )
    p.add_argument("cmd", nargs=argparse.REMAINDER)
    a = p.parse_args(argv)
    cmd = a.cmd[1:] if a.cmd[:1] == ["--"] else a.cmd
    if not cmd:
        p.error("no command after --")
    if a.interval <= 0:
        p.error("--interval must be > 0")
    line = a.min_launch_physical_mb
    if line is not None and not (math.isfinite(line) and line > 0):
        p.error("--min-launch-physical-mb must be a positive finite number")
    head = (lambda: read_head(a.repo)) if a.repo is not None else None
    rc = run_sampler(
        cmd,
        a.dir,
        launch=lambda c: launch_child(c, a.child_log),
        head=head,
        interval=a.interval,
        min_launch_physical_mb=line,
    )
    verdict = {
        EXIT_VOID: "VOID (see VOID.json)",
        EXIT_REFUSED: "REFUSED (see REFUSED.json)",
        EXIT_VOID_UNCONFIRMED: "VOID, suite tree NOT confirmed dead (see VOID.json)",
        EXIT_LAUNCH_FAILED: "launch failed (see samples.jsonl)",
        EXIT_INTERRUPTED: "sampler interrupted, child tree killed (see VOID.json)",
    }
    _emit("stdout", f"landing_sampler: exit {rc} {verdict.get(rc, 'child exit code')}")
    return rc


# RM-2132: each run row names the grower. s180's reaped -n 2 suite logged
# machine-wide figures only, so nothing could say WHICH process grew. A run
# row's "tree" is the launched child's process tree RSS (root + every live
# descendant), the top TREE_TOP_N kept. Defined down here, after main(), so
# the line-pinned census ratchets over this file keep their sites.
# psutil is imported inside read_tree_rss: a module-level import broke the
# docs-guards CI job, which does not install psutil (run 47994368502).
TREE_TOP_N = 8


def read_tree_rss(pid: int, process: Callable | None = None) -> dict:
    """Return {"total_mb", "count", "top": [{"pid", "name", "rss_mb"}]} for the tree under pid."""
    ps = importlib.import_module("psutil")
    root = (process or ps.Process)(pid)
    rows = [_proc_row(root, root.memory_info().rss, root.name())]
    kids: list = []
    with contextlib.suppress(ps.Error):
        kids = list(root.children(recursive=True))
    for proc in kids:
        with contextlib.suppress(ps.Error):
            rows.append(_proc_row(proc, proc.memory_info().rss, proc.name()))
    rows.sort(key=operator.itemgetter("rss_mb"), reverse=True)
    return {"total_mb": round(sum(r["rss_mb"] for r in rows), 1), "count": len(rows), "top": rows[:TREE_TOP_N]}


def _proc_row(proc: object, rss: int, name: str) -> dict:
    return {"pid": int(proc.pid), "name": str(name)[:64], "rss_mb": round(rss / (1024 * 1024), 1)}


def _with_tree(row: dict, child: object) -> dict:
    # The child's own read_tree() (a test stand-in) wins; the real PopenChild
    # reads its pid's tree. A failed read is errors["tree"], never a stop.
    reader = getattr(child, "read_tree", None)
    if reader is None and isinstance(child, PopenChild):
        reader = functools.partial(read_tree_rss, child.pid)
    row["tree"] = _call(reader, row["errors"], "tree")
    return row


if __name__ == "__main__":
    sys.exit(main())
