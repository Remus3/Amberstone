"""Run ops/audit/lolmath_ds_sweep/sweep.test.mjs under `node --test` (S144-T-1906..1913).

CI runs no bare `node --test` and the web/js node-suite wrappers do not reach
ops/audit/, so without this wrapper the behaviour tests for the lolmath sweep
would never run in the gated suite. Before them sweep.mjs had no test and could
not be imported without playwright installed.

It asserts the runner exit code, a zero fail count AND a pass floor, so a runner
that silently executes nothing cannot read as green. A missing node is a
failure, not a skip (same reason as tests/test_dedup_fetch_node_suite.py).

It also pins two CLI contracts end to end in a subprocess: a malformed limit
exits 2 with the usage line BEFORE playwright is imported (the old script ran a
full sweep on "abc"), and the module's helpers import with no node_modules.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SWEEP_DIR = ROOT / "ops" / "audit" / "lolmath_ds_sweep"
NODE_TEST = SWEEP_DIR / "sweep.test.mjs"
SWEEP = SWEEP_DIR / "sweep.mjs"
NODE = shutil.which("node")
_FLAGS = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

# Measured at authoring: 34 tests. A floor, not an exact count, so adding a
# test never needs this file edited; dropping below it means the runner lost
# most of the file.
_PASS_FLOOR = 34


def _run(args: list[str]) -> subprocess.CompletedProcess[str]:
    assert NODE is not None, "node is not on PATH; the lolmath sweep node tests cannot run"
    return subprocess.run(
        [NODE, *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        creationflags=_FLAGS,
        check=False,
    )


def test_node_test_file_exists() -> None:
    assert NODE_TEST.is_file(), f"missing {NODE_TEST}"
    assert SWEEP.is_file(), f"missing {SWEEP}"


def test_lolmath_sweep_node_suite_passes() -> None:
    proc = _run(["--test", str(NODE_TEST.relative_to(ROOT))])
    out = proc.stdout + proc.stderr
    assert proc.returncode == 0, f"node --test exited {proc.returncode}\n{out[-4000:]}"
    passed = re.search(r"^\S* ?pass (\d+)$", out, re.MULTILINE)
    failed = re.search(r"^\S* ?fail (\d+)$", out, re.MULTILINE)
    assert passed and failed, f"no pass / fail summary in node output\n{out[-4000:]}"
    assert int(failed.group(1)) == 0, out[-4000:]
    assert int(passed.group(1)) >= _PASS_FLOOR, (
        f"only {passed.group(1)} node tests passed (floor {_PASS_FLOOR})\n{out[-4000:]}"
    )


def test_malformed_limit_exits_2_before_any_browser() -> None:
    proc = _run([str(SWEEP.relative_to(ROOT)), "abc"])
    assert proc.returncode == 2, (proc.returncode, proc.stderr[-2000:])
    assert "bad limit" in proc.stderr
    assert "usage: node sweep.mjs" in proc.stderr
    # Usage is reported before playwright is imported, so a host without
    # node_modules still gets the usage error, not ERR_MODULE_NOT_FOUND.
    assert "ERR_MODULE_NOT_FOUND" not in proc.stderr


def test_malformed_patch_label_exits_2() -> None:
    proc = _run([str(SWEEP.relative_to(ROOT)), "--patch=latest"])
    assert proc.returncode == 2, (proc.returncode, proc.stderr[-2000:])
    assert "bad --patch label" in proc.stderr
