"""Record which test file makes a worker's memory grow (RM-2132 / RM-2250).

`tools/landing_sampler.py` says which PROCESS of a suite grew, not which test
file it was running. This records it from inside each worker.

SWITCH ON:  python -m pytest ... --rc-mem-log=auto
READ:       python tests/_suite_memory.py report [DIR]     (default: newest run)

`auto` is ops/runtime/suite_memory/<utc stamp>-<pid>/ (gitignored, the newest
KEEP_RUNS kept); any other value is a directory of your own, relative to the
rootdir. A command-line option, not an environment variable, so the inner
pytest runs that tests start do not log too. Without it nothing is registered.

WHAT IS WRITTEN. One JSON-lines file per worker process, so no two processes
share a file: a "start" row at a test file's first setup and an "end" row after
its last teardown. A start with no end names the file a killed worker was in.
A worker's file stops at MAX_BYTES.

  rss_mb / priv_mb  [start, peak, end] of the worker: resident memory, and
                    private bytes (Windows only; the OS can trim resident
                    memory under pressure, private bytes it cannot).
  exact_peak        for private bytes where there are any, else resident.
                    true: the file raised the process's lifetime peak, so the
                    OS's own figure is used. false: the highest reading taken
                    after each test's call and teardown, so a short spike
                    below an earlier peak of the same worker is not seen.
  browser_mb        [start, peak, end] resident memory of the Chromium
                    processes the worker has as descendants (its session
                    browser). Never part of the worker's own figure. Shared
                    pages count once per process, and the peak is the highest
                    reading, taken at most every KIDS_EVERY_S.
  other_kids_mb     the same for every other descendant (Playwright's node).
  uses_browser      the file has a test that takes pw_browser.

A file's growth includes garbage not collected yet: this never calls gc.

It takes no part in the run: no thread, no change to order or distribution,
and an error in a reading or a write is dropped, never raised into a test.
Without psutil it stays off and says so. Pinned by tests/test_suite_memory_rm2132.py.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DIR = Path("ops") / "runtime" / "suite_memory"
PLUGIN_NAME = "rc-suite-memory"
_WORKER_KEY = "rc_mem_log_dir"
KEEP_RUNS = 10
MAX_BYTES = 8 * 1024 * 1024
KIDS_EVERY_S = 2.0
_MB = 1024 * 1024
_RUN_DIR = re.compile(r"\d{8}T\d{6}Z-\d+")
_BROWSER = re.compile(r"chrom|headless.shell|msedge", re.IGNORECASE)


def pytest_addoption(parser):
    parser.getgroup("rc-suite-memory", "RC per-file memory log").addoption(
        "--rc-mem-log", default=None, metavar="DIR",
        help="log each worker's memory per test file to DIR ('auto': a new "
             "ops/runtime/suite_memory/ run)")


def _mb(value) -> float | None:
    return None if value is None else round(value / _MB, 1)


def _linux_hwm(status: Path = Path("/proc/self/status")) -> int | None:
    """VmHWM: the peak resident memory of this process's own address space.

    Not ru_maxrss (RM-2288): Linux keeps that across fork and exec, so a child
    of a big pytest worker starts at the worker's peak and its own spikes never
    rise above it."""
    for line in status.read_text(encoding="ascii", errors="replace").splitlines():
        if line.startswith("VmHWM:"):
            return int(line.split()[1]) * 1024
    return None


def _lifetime_peak_rss(info) -> int | None:
    peak = getattr(info, "peak_wset", None)
    if peak is None and sys.platform == "linux":
        peak = _linux_hwm()
    return peak


class PsutilReader:
    """Memory of this process and of its descendants."""

    def __init__(self, psutil):
        self._error = psutil.Error
        self._me = psutil.Process()

    def own(self) -> dict:
        info = self._me.memory_info()
        return {"rss": info.rss, "priv": getattr(info, "private", None),
                "rss_life": _lifetime_peak_rss(info), "priv_life": getattr(info, "peak_pagefile", None)}

    def kids(self) -> tuple[int, int]:
        """(browser bytes, other descendants' bytes)."""
        browser = other = 0
        for proc in self._me.children(recursive=True):
            try:
                rss, name = proc.memory_info().rss, proc.name()
            except self._error:  # gone since the listing
                continue
            if _BROWSER.search(name):
                browser += rss
            else:
                other += rss
        return browser, other


class _Span:
    """[start, peak, end] of one figure over one test file."""

    def __init__(self, value, life=None):
        self.start = self.peak = self.end = value
        self._life = life
        self.exact = False

    def add(self, value, life=None) -> None:
        if value is None:
            return
        self.end = value
        self.peak = value if self.peak is None else max(self.peak, value)
        if life is not None and self._life is not None and life > self._life:
            self.exact = True
            self.peak = max(self.peak, life)

    def row(self) -> list:
        return [_mb(self.start), _mb(self.peak), _mb(self.end)]


class MemoryLog:
    """Writes one worker's rows. Hooks read around pytest's own work only."""

    def __init__(self, directory: Path, worker: str, reader, clock=time.monotonic, max_bytes: int = MAX_BYTES):
        self.path = directory / f"{worker}-{os.getpid()}.jsonl"
        self._worker, self._reader, self._clock = worker, reader, clock
        self._room = max_bytes
        self._file: str | None = None
        self._kids = (0, 0)
        self._kids_at: float | None = None
        self._errors = 0

    def _write(self, row: dict) -> None:
        if self._room <= 0:
            return
        line = json.dumps(row, separators=(",", ":")) + "\n"
        if len(line) > self._room:
            self._room, line = 0, '{"ev":"cap"}\n'
        else:
            self._room -= len(line)
        with self.path.open("a", encoding="ascii", newline="\n") as f:
            f.write(line)

    def _read_kids(self, force: bool = False) -> None:
        now = self._clock()
        if force or self._kids_at is None or now - self._kids_at >= KIDS_EVERY_S:
            self._kids_at = now
            self._kids = self._reader.kids()

    def _start(self, name: str) -> None:
        self._file = None  # until the first reading worked, there is no span to end
        self._t0, self._tests, self._uses_browser, self._errors = self._clock(), 0, False, 0
        own = self._reader.own()
        self._rss = _Span(own["rss"], own["rss_life"])
        self._priv = _Span(own["priv"], own["priv_life"])
        self._browser, self._other = _Span(self._kids[0]), _Span(self._kids[1])
        self._file = name
        self._write({"ev": "start", "worker": self._worker, "file": name, "ts": round(time.time(), 1),
                     "rss_mb": _mb(own["rss"]), "priv_mb": _mb(own["priv"])})

    def _sample(self, force_kids: bool = False) -> None:
        own = self._reader.own()
        self._rss.add(own["rss"], own["rss_life"])
        self._priv.add(own["priv"], own["priv_life"])
        self._read_kids(force_kids)
        self._browser.add(self._kids[0])
        self._other.add(self._kids[1])

    def _end(self) -> None:
        name, self._file = self._file, None
        self._write({"ev": "end", "worker": self._worker, "file": name, "tests": self._tests,
                     "wall_s": round(self._clock() - self._t0, 2),
                     "rss_mb": self._rss.row(), "priv_mb": self._priv.row(),
                     "exact_peak": (self._rss if self._priv.start is None else self._priv).exact, "browser_mb": self._browser.row(),
                     "other_kids_mb": self._other.row(), "uses_browser": self._uses_browser,
                     "errors": self._errors})

    def _quietly(self, step, *args) -> None:
        try:
            step(*args)
        except Exception:  # noqa: BLE001 - a lost reading must never fail a test
            self._errors += 1

    def _begin_item(self, item) -> None:
        name = item.nodeid.split("::")[0]
        if name != self._file:
            self._start(name)
        self._tests += 1
        if "pw_browser" in getattr(item, "fixturenames", ()):
            self._uses_browser = True

    def _finish_item(self, nextitem) -> None:
        if self._file is None:
            return
        last = nextitem is None or nextitem.nodeid.split("::")[0] != self._file
        self._quietly(self._sample, last)
        if last:
            self._end()

    @pytest.hookimpl(hookwrapper=True, tryfirst=True)
    def pytest_runtest_setup(self, item):
        self._quietly(self._begin_item, item)
        yield

    @pytest.hookimpl(hookwrapper=True, tryfirst=True)
    def pytest_runtest_call(self, item):
        yield
        if self._file is not None:
            self._quietly(self._sample)

    @pytest.hookimpl(hookwrapper=True, tryfirst=True)
    def pytest_runtest_teardown(self, item, nextitem):
        yield
        self._quietly(self._finish_item, nextitem)


class _Controller:
    """Hands the run's directory to the workers and names it at the end."""

    def __init__(self, directory: Path | None, off: str = ""):
        self._directory, self._off = directory, off

    @pytest.hookimpl(optionalhook=True)
    def pytest_configure_node(self, node):
        # Not through config.option: xdist copied that before this ran.
        node.workerinput[_WORKER_KEY] = str(self._directory or "")

    def pytest_terminal_summary(self, terminalreporter):
        text = f"OFF ({self._off})"
        if self._directory is not None:
            try:
                spans = len(load(self._directory)[0])
            except OSError as exc:
                spans = f"unreadable ({type(exc).__name__}),"
            text = f"{spans} file spans in {self._directory} (read: python tests/_suite_memory.py report)"
        terminalreporter.write_line(f"rc-mem-log: {text}")


def _runs(base: Path) -> list[Path]:
    return sorted(p for p in base.iterdir() if p.is_dir() and _RUN_DIR.fullmatch(p.name)) if base.is_dir() else []


def prune(base: Path, keep: int = KEEP_RUNS) -> None:
    """Drop all but the newest `keep` run directories this module named."""
    for run in _runs(base)[:-keep]:
        try:
            for log in run.glob("*.jsonl"):
                log.unlink()
            run.rmdir()
        except OSError:  # held open, or holds something that is not ours
            continue


def _open_run(config, spec: str) -> Path:
    root = Path(config.rootpath)
    if spec != "auto":
        directory = root / spec
        directory.mkdir(parents=True, exist_ok=True)
        return directory
    base = root / DEFAULT_DIR
    directory = base / f"{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}-{os.getpid()}"
    directory.mkdir(parents=True)
    prune(base)
    return directory


@pytest.hookimpl(trylast=True)
def pytest_configure(config):
    spec = config.getoption("--rc-mem-log", None)
    if not spec or config.pluginmanager.has_plugin(PLUGIN_NAME):
        return
    worker = getattr(config, "workerinput", None)
    if worker is not None and not worker.get(_WORKER_KEY):
        return  # off in the controlling process
    directory, off = None, ""
    try:
        import psutil
        directory = Path(worker[_WORKER_KEY]) if worker else _open_run(config, spec)
        name = worker["workerid"] if worker else "main"
        config.pluginmanager.register(MemoryLog(directory, name, PsutilReader(psutil)), PLUGIN_NAME)
    except (ImportError, OSError) as exc:
        directory, off = None, f"{type(exc).__name__}: {exc}"
    if worker is None:
        config.pluginmanager.register(_Controller(directory, off), PLUGIN_NAME + "-controller")


def load(directory: Path) -> tuple[list[dict], list[dict]]:
    """(end rows, start rows that never got their end), over every worker."""
    ends, open_starts = [], []
    for path in sorted(directory.glob("*.jsonl")):
        pending = None
        for line in path.read_text(encoding="ascii", errors="replace").splitlines():
            try:
                row = json.loads(line)
            except ValueError:  # a row cut short by a kill
                continue
            row["log"] = path.stem
            if row.get("ev") == "start":
                if pending:
                    open_starts.append(pending)
                pending = row
            elif row.get("ev") == "end":
                ends.append(row)
                pending = None
            elif row.get("ev") == "cap":
                pending = None
                open_starts.append({"log": path.stem, "file": "(log is full: later files not recorded)"})
        if pending:
            open_starts.append(pending)
    return ends, open_starts


def _own(row: dict) -> list:
    """Private bytes where the OS gives them, else resident memory."""
    return row["priv_mb"] if row["priv_mb"][0] is not None else row["rss_mb"]


def _grew(span: list) -> float:
    return span[2] - span[0]


def report_lines(ends: list[dict], open_starts: list[dict], top: int = 15) -> list[str]:
    if not ends and not open_starts:
        return ["no rows"]
    out = [f"{len(ends)} file spans; worker figures are private MB where the OS gives them, else resident MB", ""]
    out.append("WORKERS")
    for log in sorted({r["log"] for r in ends}):
        mine = [r for r in ends if r["log"] == log]
        high = max(mine, key=lambda r: _own(r)[1])
        out.append(f"  {log}: {_own(mine[0])[0]:.0f} -> {_own(mine[-1])[2]:.0f} MB over {len(mine)} files; "
                   f"peak {_own(high)[1]:.0f} MB in {high['file']}")
    out += ["", "GREW THE WORKER MOST (end - start)"]
    out += [f"  {_grew(_own(r)):+8.1f} MB  {r['wall_s']:7.1f} s  {r['log']}  {r['file']}"
            for r in sorted(ends, key=lambda r: -_grew(_own(r)))[:top]]
    out += ["", "HIGHEST SPIKE ABOVE THE FILE'S OWN START"]
    out += [f"  {_own(r)[1] - _own(r)[0]:+8.1f} MB  to {_own(r)[1]:.0f} MB  {r['log']}  {r['file']}"
            for r in sorted(ends, key=lambda r: _own(r)[0] - _own(r)[1])[:top]]
    out += ["", "GREW THE BROWSER MOST (Chromium processes, resident MB)"]
    out += [f"  {_grew(r['browser_mb']):+8.1f} MB  peak {r['browser_mb'][1]:.0f} MB  {r['log']}  {r['file']}"
            for r in sorted(ends, key=lambda r: -_grew(r["browser_mb"]))[:top] if r["browser_mb"][1]]
    out += ["", "SPLIT"]
    for label, wanted in (("browser files", True), ("other files", False)):
        rows = [r for r in ends if r["uses_browser"] is wanted]
        out.append(f"  {label}: {len(rows)} spans, {sum(r['wall_s'] for r in rows):.0f} worker-seconds, "
                   f"net growth {sum(_grew(_own(r)) for r in rows):+.0f} MB")
    if open_starts:
        out += ["", "NEVER FINISHED (the worker was stopped in it)"]
        out += [f"  {r['log']}  {r['file']}" for r in open_starts]
    errors = sum(r.get("errors", 0) for r in ends)
    if errors:
        out += ["", f"{errors} readings were lost"]
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="which test files grew a worker's memory")
    ap.add_argument("command", choices=["report"])
    ap.add_argument("directory", nargs="?", type=Path, help="a run's directory (default: the newest auto run)")
    ap.add_argument("--top", type=int, default=15)
    args = ap.parse_args(argv)
    runs = _runs(REPO_ROOT / DEFAULT_DIR)
    directory = args.directory or (runs[-1] if runs else None)
    if directory is None or not directory.is_dir():
        print("no memory log found: run pytest with --rc-mem-log=auto")
        return 1
    print(f"{directory}")
    print("\n".join(report_lines(*load(directory), top=args.top)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
