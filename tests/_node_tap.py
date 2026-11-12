"""Run one ``*.test.mjs`` file under ``node --test`` and read what it really ran.

S144-U-371. Shared by ``tests/test_web_lib_node_suite.py`` and ``tests/test_web_panels_node_suite.py`` so
the two directory runners apply ONE rule and cannot drift.

A PASS COUNT IS NOT EVIDENCE THAT A FILE RAN A TEST. MEASURED on Node v24.15.0: ``node --test`` given a file
that defines no test at all prints ``tests 1 / pass 1`` and exits 0, because it reports the FILE as one
passing test named after its path. So each file runs as its own process under the TAP reporter and must show
at least one top-level ``ok`` line whose name is not its own path (``own_tests``), no failing, cancelled or
``not ok`` result, and a summary whose ``pass`` is at least 1.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

# Tally lines of node's spec or TAP summary. The spec reporter's marker glyph is a Unicode letter, so a
# \W-based marker fails (RM-342, tests/test_lane_widget_node_suite.py).
TALLY = re.compile(
    r"^\s*(?:#\s*|\S\s+)?(tests|pass|fail|cancelled|skipped|todo)"
    r"[ \t]+(\d+)[ \t]*$", re.M)

# A top-level TAP result line. Not indented, so a nested case inside a describe() block is not counted twice.
_TOP_RESULT = re.compile(r"^(ok|not ok) \d+ - (.*?)[ \t]*$", re.M)

# A TAP directive: a skipped or todo test reports "ok" but ran nothing (S144-U-364 verifier round 1, measured).
_DIRECTIVE = re.compile(r"\s#\s*(?:SKIP|TODO)\b", re.I)

# Windows: no console window for the node child (no-op elsewhere).
_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def run_file(node: str, path: Path, cwd: Path, timeout_s: int) -> subprocess.CompletedProcess:
    """Run ``node --test --test-reporter=tap <path>`` as its own process."""
    return subprocess.run(
        [node, "--test", "--test-reporter=tap", str(path)], cwd=str(cwd), capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=timeout_s, check=False, creationflags=_FLAGS,
    )


def tally(proc: subprocess.CompletedProcess) -> dict:
    """Return the summary counts (tests / pass / fail / cancelled / skipped / todo) node printed."""
    out = {}
    for key, val in TALLY.findall((proc.stdout or "") + (proc.stderr or "")):
        out[key] = int(val)
    return out


def own_tests(stdout: str, file_name: str) -> list[tuple[str, str]]:
    """Return the top-level (status, name) TAP results that ran: not node's per-file stand-in, not SKIP / TODO."""
    return [(st, name) for st, name in _TOP_RESULT.findall(stdout or "")
            if not name.endswith(file_name) and not _DIRECTIVE.search(name)]


def tail(proc: subprocess.CompletedProcess, limit: int = 40) -> str:
    """Return the last lines of the run's output, ASCII-safe for an assertion message."""
    blob = (proc.stdout or "") + (proc.stderr or "")
    lines = blob.encode("ascii", "replace").decode("ascii").splitlines()
    return "\n".join(lines[-limit:])


def assert_file_passed(path: Path, proc: subprocess.CompletedProcess) -> None:
    """Fail unless ``proc`` (the run of ``path``) exited 0 and ran at least one passing test of its own."""
    counts = tally(proc)
    assert proc.returncode == 0, f"node --test {path.name} exited {proc.returncode}:\n{tail(proc)}"
    assert "pass" in counts, f"no tally parsed for {path.name}:\n{tail(proc)}"
    assert counts.get("fail", 0) == 0, f"failures in {path.name}:\n{tail(proc)}"
    assert counts.get("cancelled", 0) == 0, f"cancelled tests in {path.name}:\n{tail(proc)}"
    # A describe() whose cases all skip prints a top-level "ok" with no directive but pass 0 (S144-U-364
    # verifier round 2).
    assert counts["pass"] >= 1, f"{path.name} ran no passing test:\n{tail(proc)}"
    own = own_tests(proc.stdout, path.name)
    assert [name for st, name in own if st == "ok"], (
        f"{path.name} defines no test of its own (node reports a test-free file as one passing test named "
        f"after it):\n{tail(proc)}")
    assert [name for st, name in own if st != "ok"] == [], f"failing tests in {path.name}:\n{tail(proc)}"
