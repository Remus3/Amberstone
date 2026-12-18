"""Split the full dual suite into CI shards, and prove each shard finished.

WHY. Dispatched ci run 50034256033 ended on `session-timeout: 9000.0 sec
exceeded` at 96 percent: its summary read like any other red run, and about 4700
of 137195 tests had never run. The suite no longer fits one hosted runner
(`-n auto` is 2 workers there: pytest-xdist counts physical cores), so ci.yml's
`full-suite-shard` job runs it as a matrix of `--rc-shard=I/N` runs.

THE SPLIT. The test modules of both trees are listed from the git index, sorted
by path, and module k belongs to shard k mod N. Neighbours in path order are
usually one family of similar cost (180 `test_stop_claim_gate_*` modules), so
round-robin spreads a heavy family evenly with no timing table to go stale. A
shard IGNORES a module only when the list gives it to ANOTHER shard: a module
the list does not know runs in every shard, so the failure mode is a test run
twice, never a test nobody runs. A module is never cut in two, so
`--dist loadfile` ordering and file-scoped fixtures hold.

THE PROOF. `--rc-suite-report=PATH` makes the controlling process write
{collected, ran, never_ran, finished, ...} to PATH, at collection and then as
the run goes, so a process killed by a step ceiling still leaves a count. A test
"ran" once its teardown (or an xdist worker-crash report) was reported. An
incomplete run cannot exit 0, and `python tests/_suite_shard.py report` turns
the file into a red step and a run-page annotation naming how many collected
tests never ran.

Both are command-line options rather than environment variables on purpose:
xdist hands options to its workers, while an environment variable would also
reach every inner pytest a test spawns and filter or overwrite there.

Wiring: the rootdir conftest.py lists this module in `pytest_plugins`. Pinned by
tests/test_ci_full_suite_shards.py.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
TEST_TREES = ("tests", "agents/daemon_slayer/tests")
PLUGIN_NAME = "rc-suite-report"
INCOMPLETE = "INCOMPLETE"
# Past this share of --session-timeout a shard still passes but warns, so the
# next shard is added before a run is cut short (30 percent headroom floor).
WARN_AT = 0.70
_WRITE_EVERY = 500
_MAX_NAMED_FILES = 25
_SPEC = re.compile(r"(\d+)/(\d+)")
_MODULE = re.compile(r"(?:^|/)(?:test_[^/]*|[^/]*_test)\.py$")


def parse_shard(spec: str) -> tuple[int, int]:
    """'I/N' -> (I, N), 1-based; ValueError on anything else."""
    m = _SPEC.fullmatch(str(spec).strip())
    if not m:
        raise ValueError(f"--rc-shard wants I/N, got {spec!r}")
    index, total = int(m[1]), int(m[2])
    if not 1 <= index <= total:
        raise ValueError(f"--rc-shard index {index} is outside 1..{total}")
    return index, total


def suite_modules(root: Path = REPO_ROOT) -> list[str]:
    """Every tracked test module of both trees, sorted, as posix relpaths."""
    out = subprocess.run(
        ["git", "ls-files", "-z", "--", *TEST_TREES],
        cwd=root, capture_output=True, check=True, timeout=120,
    ).stdout.decode("utf-8")
    return sorted({p for p in out.split("\0") if _MODULE.search(p)})


def assign(modules: list[str], total: int) -> dict[str, int]:
    """Map each module to its 1-based shard."""
    return {m: k % total + 1 for k, m in enumerate(sorted(modules))}


def pytest_addoption(parser):
    group = parser.getgroup("rc-suite", "RC full-suite sharding (CI)")
    group.addoption("--rc-shard", default=None, metavar="I/N",
                    help="collect only shard I of N of the dual suite")
    group.addoption("--rc-suite-report", default=None, metavar="PATH",
                    help="write collected / ran / never-ran counts to PATH")


_FOREIGN = pytest.StashKey[frozenset]()


def _foreign_modules(config) -> frozenset:
    """The absolute paths that belong to another shard, read once per process."""
    found = config.stash.get(_FOREIGN, None)
    if found is None:
        try:
            index, total = parse_shard(config.getoption("--rc-shard"))
            modules = suite_modules(Path(config.rootpath))
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            raise pytest.UsageError(f"--rc-shard: {exc}") from exc
        if not modules:
            raise pytest.UsageError("--rc-shard: git ls-files named no test module")
        found = frozenset(
            os.path.normcase(str(Path(config.rootpath) / m))
            for m, owner in assign(modules, total).items() if owner != index)
        config.stash[_FOREIGN] = found
    return found


def pytest_ignore_collect(collection_path, config):
    if not config.getoption("--rc-shard", None):
        return None
    return True if os.path.normcase(str(collection_path)) in _foreign_modules(config) else None


class SuiteReport:
    """Counts collected and finished tests in the controlling process."""

    def __init__(self, path: Path, shard: str | None):
        self.path, self.shard = path, shard
        self.collected: set[str] = set()
        self.ran: set[str] = set()
        self._started = time.monotonic()
        self._write(finished=False)

    def doc(self, finished: bool) -> dict:
        missing = self.collected - self.ran
        files: dict[str, int] = {}
        for nodeid in missing:
            name = nodeid.split("::")[0]
            files[name] = files.get(name, 0) + 1
        return {
            "shard": self.shard,
            "collected": len(self.collected),
            "ran": len(self.collected & self.ran),
            "never_ran": len(missing),
            "never_ran_files": dict(sorted(files.items())) if finished else {},
            "finished": finished,
            "elapsed_s": round(time.monotonic() - self._started, 1),
        }

    def _write(self, finished: bool) -> None:
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(self.doc(finished), indent=1) + "\n", encoding="ascii", newline="\n")
        tmp.replace(self.path)

    @pytest.hookimpl(optionalhook=True)
    def pytest_xdist_node_collection_finished(self, node, ids):
        self.collected.update(ids)
        self._write(finished=False)

    def pytest_collection_finish(self, session):
        self.collected.update(item.nodeid for item in session.items)
        self._write(finished=False)

    def pytest_runtest_logreport(self, report):
        # A worker crash is reported once, with when="???", in place of the
        # phases the dead worker never sent.
        if report.when in ("setup", "call"):
            return
        self.ran.add(report.nodeid)
        if len(self.ran) % _WRITE_EVERY == 0:
            self._write(finished=False)

    @pytest.hookimpl(tryfirst=True)
    def pytest_sessionfinish(self, session):
        self._write(finished=True)
        if not is_complete(self.doc(True)) and int(session.exitstatus) == 0:
            session.exitstatus = pytest.ExitCode.TESTS_FAILED


def is_complete(doc: dict) -> bool:
    return bool(doc.get("finished")) and doc.get("collected", 0) > 0 and doc.get("never_ran") == 0


@pytest.hookimpl(trylast=True)
def pytest_configure(config):
    path = config.getoption("--rc-suite-report", None)
    if not path or hasattr(config, "workerinput") or config.pluginmanager.has_plugin(PLUGIN_NAME):
        return
    config.pluginmanager.register(SuiteReport(Path(path), config.getoption("--rc-shard")), PLUGIN_NAME)


def verdict_lines(doc: dict | None, shard: str, limit_s: float) -> tuple[int, list[str]]:
    """(exit code, output lines) for one shard's report; None = no report."""
    title = f"title=full suite shard {shard}"
    if doc is None:
        return 1, [f"::error {title}::{INCOMPLETE} - this shard wrote no report, so NONE of its "
                   "tests is known to have run. This run is not a full-suite result."]
    collected, ran, never = doc["collected"], doc["ran"], doc["never_ran"]
    if not is_complete(doc):
        how = "pytest stopped early" if doc["finished"] else "pytest was killed before it could finish"
        lines = [f"::error {title}::{INCOMPLETE} - {how}: {never} of {collected} collected tests never "
                 f"ran ({ran} did) after {doc['elapsed_s']:.0f} s of a {limit_s:.0f} s limit. "
                 "This run is not a full-suite result."]
        files = list(doc["never_ran_files"].items())
        lines += [f"  never ran: {count:5d} in {name}" for name, count in files[:_MAX_NAMED_FILES]]
        if len(files) > _MAX_NAMED_FILES:
            lines.append(f"  ... and {len(files) - _MAX_NAMED_FILES} more files")
        return 1, lines
    share = doc["elapsed_s"] / limit_s
    lines = [f"COMPLETE - shard {shard} ran all {collected} collected tests in "
             f"{doc['elapsed_s']:.0f} s ({share:.0%} of its {limit_s:.0f} s limit)"]
    if share > WARN_AT:
        lines.append(f"::warning {title}::complete, but at {share:.0%} of the {limit_s:.0f} s limit - "
                     "add a shard to the full-suite-shard matrix in ci.yml")
    return 0, lines


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="grade one shard's --rc-suite-report file")
    ap.add_argument("command", choices=["report"])
    ap.add_argument("--file", required=True, type=Path)
    ap.add_argument("--shard", required=True)
    ap.add_argument("--limit-s", required=True, type=float)
    args = ap.parse_args(argv)
    try:
        doc = json.loads(args.file.read_text(encoding="ascii"))
    except (OSError, ValueError):
        doc = None
    code, lines = verdict_lines(doc, args.shard, args.limit_s)
    print("\n".join(lines))
    return code


if __name__ == "__main__":
    sys.exit(main())
