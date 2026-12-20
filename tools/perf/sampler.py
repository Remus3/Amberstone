#!/usr/bin/env python
"""Process-tree sampler for the REL-8 perf harness (ADR-021 D8).

Every --interval seconds it records, per selected process: pid, ppid, name,
exe path, private bytes, working set, handles, threads, GDI / USER objects
(Windows GetGuiResources), CPU percent (of the whole machine) and job-object
membership (Windows IsProcessInJob). One JSONL row per tick.

Selection: --pid N (that process and every descendant; `self` = this
process), and / or --match a,b (case-insensitive name substring) and / or
--exe-dir D (exe path under D); a matched process brings its descendants.

Reuse from tools/landing_sampler.py: psutil is imported lazily (its
read_tree_rss in tools/landing_sampler.py records that a module-level
import broke the docs-guards CI job, which has no psutil), and the tree walk
is the same root + children(recursive=True) shape as that read_tree_rss.
This module only READS the process table: it launches nothing, and it
never launches League, the Riot client, Vanguard or a game.
"""

from __future__ import annotations

import argparse
import contextlib
import ctypes
import functools
import importlib
import json
import math
import os
import sys
import time
from ctypes import wintypes
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable
    from types import ModuleType

SCHEMA = 1
MB = 1024 * 1024

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_GR_GDIOBJECTS = 0
_GR_USEROBJECTS = 1
# A pid is a DWORD on Windows; nothing above this can name a process.
_PID_MAX = 0xFFFFFFFF


def load_psutil() -> ModuleType:
    """Import psutil on first use (never at module import: docs-guards CI has none)."""
    return importlib.import_module("psutil")


@functools.lru_cache(maxsize=1)
def _win_api() -> tuple | None:
    """kernel32 / user32 entry points with argtypes set, or None off Windows."""
    if sys.platform != "win32":
        return None
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    u32 = ctypes.WinDLL("user32", use_last_error=True)
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL
    k32.IsProcessInJob.argtypes = [
        wintypes.HANDLE,
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.BOOL),
    ]
    k32.IsProcessInJob.restype = wintypes.BOOL
    u32.GetGuiResources.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    u32.GetGuiResources.restype = wintypes.DWORD
    return k32, u32


def win_probe(pid: int) -> dict:
    """{"gdi", "user", "in_job"} for pid through ONE OpenProcess handle.

    Any value it cannot read is None (off Windows, access denied, a process
    that just exited). in_job is membership in ANY job (IsProcessInJob with a
    NULL job handle).
    """
    out: dict = {"gdi": None, "user": None, "in_job": None}
    api = _win_api()
    if api is None:
        return out
    k32, u32 = api
    handle = k32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, 0, int(pid))
    if not handle:
        return out
    try:
        out["gdi"] = int(u32.GetGuiResources(handle, _GR_GDIOBJECTS))
        out["user"] = int(u32.GetGuiResources(handle, _GR_USEROBJECTS))
        flag = wintypes.BOOL(0)
        if k32.IsProcessInJob(handle, None, ctypes.byref(flag)):
            out["in_job"] = bool(flag.value)
    finally:
        k32.CloseHandle(handle)
    return out


def _no_probe(_pid: int) -> dict:
    return {"gdi": None, "user": None, "in_job": None}


def process_table(ps: ModuleType | None = None) -> list:
    """Return [{"pid", "ppid", "name", "exe"}] for every process in the table.

    An unreadable field is None (psutil's ad_value), never a failure.
    """
    ps = ps or load_psutil()
    rows = []
    for proc in ps.process_iter(["pid", "ppid", "name", "exe"], ad_value=None):
        info = proc.info
        rows.append(
            {
                "pid": info.get("pid"),
                "ppid": info.get("ppid"),
                "name": info.get("name") or "",
                "exe": info.get("exe"),
            },
        )
    return rows


def _under(exe: str | None, exe_dir: str) -> bool:
    if not exe:
        return False
    base = os.path.normcase(str(Path(exe_dir).resolve())).rstrip("\\/")
    got = os.path.normcase(str(Path(exe).resolve()))
    return got.startswith(base + os.sep)


def select_pids(
    table: Iterable[dict],
    root_pid: int | None = None,
    match: Iterable[str] = (),
    exe_dir: str | None = None,
) -> set:
    """Pids picked by the selectors plus every descendant of a picked pid.

    Pure over a table of {"pid", "ppid", "name", "exe"} rows, so tests feed
    fakes. No selector picks nothing (never the whole machine).
    """
    rows = list(table)
    needles = [m.strip().lower() for m in match if m and m.strip()]
    seeds = set()
    for row in rows:
        pid = row.get("pid")
        if pid is None:
            continue
        if root_pid is not None and pid == root_pid:
            seeds.add(pid)
        name = (row.get("name") or "").lower()
        if needles and any(n in name for n in needles):
            seeds.add(pid)
        if exe_dir and _under(row.get("exe"), exe_dir):
            seeds.add(pid)
    children: dict = {}
    for row in rows:
        if (
            row.get("pid") is not None
            and row.get("ppid") is not None
            and row["pid"] != row["ppid"]
        ):
            children.setdefault(row["ppid"], []).append(row["pid"])
    picked = set()
    stack = list(seeds)
    while stack:
        pid = stack.pop()
        if pid in picked:
            continue
        picked.add(pid)
        stack.extend(children.get(pid, ()))
    return picked


def _now_iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%S.%fZ",
    )


class Sampler:
    """Read one row of the selected process tree per sample().

    Process objects are cached by (pid, create_time) so psutil's cpu_percent
    has a previous reading; a process's FIRST observation records cpu_pct None.
    """

    def __init__(
        self,
        root_pid: int | None = None,
        *,
        match: Iterable[str] = (),
        exe_dir: str | None = None,
        ps: ModuleType | None = None,
        probe: Callable | None = None,
        cpu_count: int | None = None,
        clock: Callable = time.time,
    ) -> None:
        """Select by root_pid, match and / or exe_dir (ps, probe: test seams)."""
        match = tuple(match)
        if root_pid is not None and not _is_pid(root_pid):
            # 0 roots the walk at the idle / System pid, whose descendants
            # are most of the machine; a negative or non-int picks nothing
            # and samples empty rows for the whole run (S144-T-2709).
            msg = f"root_pid must be an int in 1..{_PID_MAX}"
            raise ValueError(msg)
        if root_pid is None and not match and not exe_dir:
            msg = "no selector: give root_pid, match or exe_dir"
            raise ValueError(msg)
        self.root_pid = root_pid
        self.match = match
        self.exe_dir = exe_dir
        self._ps = ps or load_psutil()
        self._probe = probe if probe is not None else win_probe
        self._cpus = max(1, int(cpu_count or self._ps.cpu_count() or 1))
        self._clock = clock
        self._cache: dict = {}
        self._seq = 0

    def _selected(self) -> list:
        return sorted(
            select_pids(
                process_table(self._ps),
                self.root_pid,
                self.match,
                self.exe_dir,
            ),
        )

    def _proc(self, pid: int) -> tuple:
        proc = self._ps.Process(pid)
        key = (pid, proc.create_time())
        cached = self._cache.get(key)
        if cached is not None:
            return cached, False
        self._cache[key] = proc
        return proc, True

    def _measure(self, pid: int, errors: list) -> dict | None:
        ps = self._ps
        try:
            proc, fresh = self._proc(pid)
            with proc.oneshot():
                mi = proc.memory_info()
                row = {
                    "pid": pid,
                    "ppid": _safe(proc.ppid),
                    "name": _safe(proc.name) or "",
                    "exe": _safe(proc.exe),
                    "create_time": proc.create_time(),
                    "private_bytes": int(getattr(mi, "private", mi.rss)),
                    "working_set": int(getattr(mi, "wset", mi.rss)),
                    "handles": _safe(
                        getattr(proc, "num_handles", None) or proc.num_fds,
                    ),
                    "threads": _safe(proc.num_threads),
                }
                cpu = _safe(lambda: proc.cpu_percent(None))
            row["cpu_pct"] = (
                None if fresh or cpu is None else round(cpu / self._cpus, 3)
            )
        except ps.NoSuchProcess:
            return None
        except ps.Error as exc:
            errors.append(f"pid {pid}: {type(exc).__name__}")
            return None
        try:
            row.update(self._probe(pid))
        except OSError as exc:
            errors.append(f"pid {pid} probe: {type(exc).__name__}")
            row.update(_no_probe(pid))
        return row

    def sample(self) -> dict:
        """Return one row: every selected process's metrics at this instant."""
        now = self._clock()
        errors: list = []
        procs = []
        try:
            pids = self._selected()
        except self._ps.Error as exc:
            pids = []
            errors.append(f"table: {type(exc).__name__}")
        for pid in pids:
            row = self._measure(pid, errors)
            if row is not None:
                procs.append(row)
        live = {(p["pid"], p["create_time"]) for p in procs}
        self._cache = {k: v for k, v in self._cache.items() if k in live}
        self._seq += 1
        return {
            "schema": SCHEMA,
            "seq": self._seq,
            "t": now,
            "ts": _now_iso(now),
            "root_pid": self.root_pid,
            "count": len(procs),
            "procs": procs,
            "errors": errors,
        }


def _is_pid(value: object) -> bool:
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and 1 <= value <= _PID_MAX
    )


def _is_real(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def check_schedule(duration_s: float, interval_s: float) -> None:
    """Refuse a run() schedule that would never end.

    interval_s must be a finite number above 0 and duration_s a finite number
    at or above 0. An interval of 0, a negative or a NaN one never reaches
    the stop test and a NaN or infinite duration never satisfies it, so run()
    appended rows flat out until the disk filled (S144-T-2708).

    Raises:
        ValueError: the schedule is not finite and positive as above.

    """
    if not _is_real(interval_s) or not math.isfinite(interval_s) or interval_s <= 0:
        msg = f"--interval must be a finite number of seconds above 0, got {interval_s!r}"
        raise ValueError(msg)
    if not _is_real(duration_s) or not math.isfinite(duration_s) or duration_s < 0:
        msg = f"--duration must be a finite number of seconds at or above 0, got {duration_s!r}"
        raise ValueError(msg)


def _safe(fn: Callable) -> object:
    """Return fn(), or None on any psutil / OS read failure for ONE field."""
    with contextlib.suppress(Exception):
        return fn()
    return None


def run(
    sampler: Sampler,
    out_path: Path,
    duration_s: float,
    interval_s: float,
    *,
    mono: Callable = time.monotonic,
    sleep: Callable = time.sleep,
    on_row: Callable | None = None,
) -> int:
    """Sample every interval_s for duration_s (at least one row).

    Each row is appended to out_path as it is read, so a killed run keeps
    its samples. The schedule is checked before anything is opened.

    Raises:
        ValueError: check_schedule refused duration_s / interval_s.

    """
    check_schedule(duration_s, interval_s)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    start = mono()
    n = 0
    with out_path.open("a", encoding="ascii", newline="\n") as fh:
        while True:
            row = sampler.sample()
            fh.write(json.dumps(row, ensure_ascii=True) + "\n")
            fh.flush()
            n += 1
            if on_row is not None:
                on_row(row)
            due = start + n * interval_s
            if due - start > duration_s:
                break
            wait = due - mono()
            if wait > 0:
                sleep(wait)
    return n


def _is_sample_row(row: object) -> bool:
    """True for a row soak can read: a finite "t" and "procs" a list of dicts.

    soak.series_by_process and soak.totals iterate row["procs"] and call
    .get on every entry, and fit slopes over "t"; a row that breaks either
    crashed the whole judgement (S144-T-2710).
    """
    if not isinstance(row, dict):
        return False
    procs = row.get("procs")
    if not isinstance(procs, list) or not all(isinstance(p, dict) for p in procs):
        return False
    t = row.get("t")
    return _is_real(t) and math.isfinite(t)


def load_jsonl(path: Path) -> list:
    """Every readable sample row of a samples file.

    A torn last line, a non-JSON line and a row soak could not judge (see
    _is_sample_row) are skipped. An unreadable file raises OSError.
    """
    rows = []
    for raw in Path(path).read_text(encoding="ascii", errors="replace").splitlines():
        line = raw.strip()
        if not line:
            continue
        with contextlib.suppress(ValueError):
            row = json.loads(line)
            if _is_sample_row(row):
                rows.append(row)
    return rows


def parse_pid(value: str | None) -> int | None:
    """Return the --pid value as an int; 'self' is this process.

    Only plain ASCII digits naming a pid in 1.._PID_MAX are taken (surrounding
    blanks ignored). int() alone also took 0, negatives, "+5", "1_000" and
    full-width digits (S144-T-2709).

    Raises:
        ValueError: the value is neither 'self' nor such a pid.

    """
    if value is None:
        return None
    text = str(value).strip()
    if text.lower() == "self":
        return os.getpid()
    if not (text.isascii() and text.isdigit()) or not _is_pid(int(text)):
        msg = f"--pid must be 'self' or a whole number in 1..{_PID_MAX}"
        raise ValueError(msg)
    return int(text)


def add_selector_args(ap: argparse.ArgumentParser) -> None:
    """Add the shared --pid / --match / --exe-dir selector options."""
    ap.add_argument("--pid", help="root pid (with descendants); 'self' = this process")
    ap.add_argument(
        "--match",
        default="",
        help="comma list of case-insensitive name substrings",
    )
    ap.add_argument(
        "--exe-dir",
        default=None,
        help="select processes whose exe is under this dir",
    )


def split_match(value: str) -> tuple:
    """Split a --match comma list, dropping empty parts."""
    return tuple(m for m in (value or "").split(",") if m.strip())


def main(argv: list | None = None) -> int:
    """CLI: sample the selection to a JSONL file.

    Exit 0 when the run completes; 2 on a usage error (no selector, a bad
    --pid, --interval or --duration, argparse's own errors) and when --out
    cannot be written, with one stderr line, never a traceback.
    """
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    add_selector_args(ap)
    ap.add_argument("--interval", type=float, default=10.0)
    ap.add_argument("--duration", type=float, default=60.0)
    ap.add_argument("--out", required=True, help="JSONL output path")
    args = ap.parse_args(argv)
    try:
        check_schedule(args.duration, args.interval)
        sampler = Sampler(
            parse_pid(args.pid),
            match=split_match(args.match),
            exe_dir=args.exe_dir,
        )
    except ValueError as exc:
        sys.stderr.write(f"sampler: {exc}\n")
        return 2
    try:
        n = run(sampler, Path(args.out), args.duration, args.interval)
    except OSError as exc:
        # An unwritable --out was a traceback and exit 1 (S144-T-2711).
        sys.stderr.write(
            f"sampler: cannot write --out: {exc.strerror or type(exc).__name__}\n",
        )
        return 2
    sys.stdout.write(f"sampler: {n} rows -> {args.out}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
