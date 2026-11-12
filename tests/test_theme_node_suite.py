"""Run web/js/lib/theme.test.mjs under `node --test` (S144-T-1266..1269).

web/js/lib/theme.js resolves the dashboard palette (?theme= > stored > default)
and its logic is hand-copied into the pre-paint <head> guards of web/index.html
and web/ops.html. The node file pins the module (a ?theme= value is taken
whole, never cut down to a whitelisted prefix; THEMES is frozen) and runs both
inline guards against the module on one corpus. It sits in web/js/lib, outside
tests/test_web_panels_node_suite.py's web/js/panels glob, and CI runs no bare
`node --test`, so without this wrapper it would never run in the gated suite.

It asserts the runner exit code, a zero fail count AND a pass floor, so a runner
that silently executes nothing cannot read as green. A missing node is a
failure, not a skip (same reason as tests/test_combat_mode_node_suite.py): a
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
NODE_TEST = ROOT / "web" / "js" / "lib" / "theme.test.mjs"
NODE = shutil.which("node")

# Measured at authoring: 13 tests. A floor, not an exact count, so adding a
# test never needs this file edited; dropping below it means the runner lost
# most of the file.
_PASS_FLOOR = 13


def test_node_test_file_exists() -> None:
    assert NODE_TEST.is_file(), f"missing {NODE_TEST}"


def test_theme_node_suite_passes() -> None:
    assert NODE is not None, "node is not on PATH; the theme node tests cannot run"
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


def test_no_prefix_regex_left_in_any_theme_copy() -> None:
    # S144-T-1266: the old /[?&]theme=([A-Za-z]+)/ read took a whitelisted
    # prefix out of a longer value. All three copies now read the parameter
    # with one expression; a copy that drifts back to a regex fails here even
    # when node is the thing that is broken.
    reads = {
        "web/js/lib/theme.js": 'v = new URLSearchParams(location.search).get("theme");',
        "web/index.html": 'q = new URLSearchParams(location.search).get("theme");',
        "web/ops.html": 'q = new URLSearchParams(location.search).get("theme");',
    }
    for rel, read in reads.items():
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert "theme=([A-Za-z]+)" not in text, rel
        assert read in text, rel
