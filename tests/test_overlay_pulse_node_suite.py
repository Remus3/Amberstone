"""Run web/js/overlay_pulse.test.mjs under `node --test` (S144-T-931..935).

web/js/overlay_pulse.js sits at the web/js root, outside both node-test globs
(tests/test_web_panels_node_suite.py covers web/js/panels only) and CI runs no
bare `node --test`, so without this wrapper its behaviour tests would never run
in the gated suite. Before them the module carried only source greps
(tests/test_overlay_pulse_flip_rc2.py, tests/test_gated_g413_pulse_ration.py)
and three Playwright checks that never fed it a chrome-only mutation, a clock
step or a second init.

It asserts the runner exit code, a zero fail count AND a pass floor, so a runner
that silently executes nothing cannot read as green. A missing node is a
failure, not a skip (same reason as tests/test_dedup_fetch_node_suite.py): a
gate that excuses itself when its runner is missing reports green over zero
coverage.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NODE_TEST = ROOT / "web" / "js" / "overlay_pulse.test.mjs"
NODE = shutil.which("node")

# Measured at authoring: 22 tests. A floor, not an exact count, so adding a
# test never needs this file edited; dropping below it means the runner lost
# most of the file.
_PASS_FLOOR = 22


def test_node_test_file_exists() -> None:
    assert NODE_TEST.is_file(), f"missing {NODE_TEST}"


def test_overlay_pulse_node_suite_passes() -> None:
    assert NODE is not None, "node is not on PATH; the overlay_pulse node tests cannot run"
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    proc = subprocess.run(
        [NODE, "--test", str(NODE_TEST.relative_to(ROOT))],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        creationflags=flags,
        check=False,
    )
    out = proc.stdout + proc.stderr
    assert proc.returncode == 0, f"node --test exited {proc.returncode}\n{out[-4000:]}"
    passed = re.search(r"^\S* ?pass (\d+)$", out, re.MULTILINE)
    failed = re.search(r"^\S* ?fail (\d+)$", out, re.MULTILINE)
    assert passed and failed, f"no pass / fail summary in node output\n{out[-4000:]}"
    assert int(failed.group(1)) == 0, out[-4000:]
    assert int(passed.group(1)) >= _PASS_FLOOR, (
        f"only {passed.group(1)} node tests passed (floor {_PASS_FLOOR})\n{out[-4000:]}"
    )
