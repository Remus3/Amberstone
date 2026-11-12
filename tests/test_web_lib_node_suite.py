# arch: run every web/js/lib/*.test.mjs from pytest so CI gates them | section=tests | frozen=no
"""Harness and covers-the-dir guard: every ``web/js/lib/*.test.mjs``, run by ``node --test`` from pytest.

S144-U-364. ``tests/test_web_panels_node_suite.py`` globs ``web/js/panels/`` only, and no CI step runs a bare
``node --test``. MEASURED 2026-11-12 on lane/uiux: of the 11 ``web/js/lib/*.test.mjs`` files, five had a
per-file pytest wrapper (cs_adaptation, item_value, next_buy_model, overlay_phase, overlay_settings) and six
ran nowhere: champ_display_name, combat_mode, escape_layers, overlay_item_radial, overlay_layout and
overlay_layout.drag. Those six carry the node halves of the keyboard and Escape contracts the uiux lane
shipped (S144-U-41, S144-U-361, S144-U-363), so a regression in the pure helpers they pin would pass CI.
All 11 files measured 159 passing tests / 0 failing on Node v24.15.0 in one run.

THE UNIVERSE IS THE DIRECTORY, NOT A HAND LIST. The paths are globbed off disk and each file is run as its own
``node --test`` process, so a new ``*.test.mjs`` is gated the moment it lands and every file must show its own
exit 0, zero failures and at least one passing test of its own. A combined run cannot say which file
contributed nothing. The five files that already have a wrapper run twice; each lib file takes well under a
second, and the wrappers pin file-specific floors this guard does not.

A PASS COUNT IS NOT EVIDENCE THAT A FILE RAN A TEST. MEASURED on Node v24.15.0: ``node --test`` given a file
that defines no test at all prints ``tests 1 / pass 1`` and exits 0, because it reports the FILE as one
passing test named after its path. So each file runs under the TAP reporter and must show at least one
top-level ``ok`` line whose name is not its own path (``_own_tests``); the empty-file case is pinned by
``test_a_file_with_no_tests_is_not_counted``.

ASSERTS, NEVER SKIPS, WHEN node IS ABSENT - same reason as ``tests/test_web_panels_node_suite.py``: a gate
that excuses itself when its runner is missing reports green over zero coverage. ubuntu-latest ships Node.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
LIB = ROOT / "web" / "js" / "lib"
NODE = shutil.which("node")

# Same tally regex as tests/test_web_panels_node_suite.py: the spec reporter's marker glyph is a Unicode
# letter, so a \W-based marker fails.
_TALLY = re.compile(
    r"^\s*(?:#\s*|\S\s+)?(tests|pass|fail|cancelled|skipped|todo)"
    r"[ \t]+(\d+)[ \t]*$", re.M)

_TIMEOUT_S = 120

# Vacuity floor for the glob. Measured 2026-11-12: 11 files. It only catches "the glob reads (almost)
# nothing"; it is not a count pin, so legitimate churn does not trip it.
_MIN_FILES = 8

# Files whose contract a shipped item depends on and that had no other runner - must stay in the universe.
_REQUIRED = (
    # S144-U-41 / S144-U-363: one Escape closes the topmost layer; a layer whose anchor lost its box strands.
    "escape_layers.test.mjs",
    # S144-U-361: the build-order ring's focus restore index after a repaint.
    "overlay_item_radial.test.mjs",
    # The overlay layout menu focus carry and drag clamp.
    "overlay_layout.test.mjs",
    "overlay_layout.drag.test.mjs",
)

# Windows: no console window for the node child (no-op elsewhere).
_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_CACHE: dict = {}


def _files() -> list[Path]:
    return sorted(LIB.glob("*.test.mjs"))


def _run(path: Path) -> subprocess.CompletedProcess:
    if path.name not in _CACHE:
        _CACHE[path.name] = subprocess.run(
            [NODE, "--test", "--test-reporter=tap", str(path)], cwd=str(ROOT), capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=_TIMEOUT_S, check=False,
            creationflags=_FLAGS,
        )
    return _CACHE[path.name]


def _tally(proc: subprocess.CompletedProcess) -> dict:
    out = {}
    for key, val in _TALLY.findall((proc.stdout or "") + (proc.stderr or "")):
        out[key] = int(val)
    return out


# A top-level TAP result line. Not indented, so a nested case inside a describe() block is not counted twice.
_TOP_RESULT = re.compile(r"^(ok|not ok) \d+ - (.*?)[ \t]*$", re.M)


# A TAP directive: a skipped or todo test reports "ok" but ran nothing (verifier round 1, measured).
_DIRECTIVE = re.compile(r"\s#\s*(?:SKIP|TODO)\b", re.I)


def _own_tests(stdout: str, file_name: str) -> list[tuple[str, str]]:
    """Return the top-level (status, name) TAP results that ran: not node's per-file stand-in, not SKIP / TODO."""
    return [(st, name) for st, name in _TOP_RESULT.findall(stdout or "")
            if not name.endswith(file_name) and not _DIRECTIVE.search(name)]


def _tail(proc: subprocess.CompletedProcess, limit: int = 40) -> str:
    blob = (proc.stdout or "") + (proc.stderr or "")
    lines = blob.encode("ascii", "replace").decode("ascii").splitlines()
    return "\n".join(lines[-limit:])


def test_enumeration_is_not_empty():
    """The glob reads the lib directory, not (almost) nothing."""
    files = _files()
    assert len(files) >= _MIN_FILES, (
        f"globbed only {len(files)} *.test.mjs under web/js/lib; the layout changed and this guard is "
        f"reading (almost) nothing")


def test_required_files_are_in_the_universe():
    """The files that had no other runner stay in the glob."""
    names = {p.name for p in _files()}
    assert [n for n in _REQUIRED if n not in names] == []


def test_node_is_on_path():
    """A missing node fails the module instead of skipping it."""
    assert NODE is not None, (
        "node is not on PATH, so the web/js/lib node suite cannot run. This FAILS instead of skipping on "
        "purpose; add actions/setup-node to the job rather than softening it.")


def test_tally_regex_reads_the_spec_reporter_summary():
    """The tally parser reads node's spec summary lines, so an empty parse cannot pass as green."""
    sample = "\u2139 tests 7\n\u2139 pass 6\n\u2139 fail 1\n# todo 0\n"
    got = dict((k, int(v)) for k, v in _TALLY.findall(sample))
    assert got == {"tests": 7, "pass": 6, "fail": 1, "todo": 0}


def test_a_file_with_no_tests_is_not_counted():
    """Node's stand-in result for a test-free file yields no own test; real top-level results are kept."""
    # Verbatim shape of `node --test --test-reporter=tap <file>` on a file that defines no test (v24.15.0).
    empty = ("TAP version 13\n# Subtest: web\\\\js\\\\lib\\\\x.test.mjs\n"
             "ok 1 - web\\\\js\\\\lib\\\\x.test.mjs\n  ---\n  duration_ms: 29.0\n  type: 'test'\n  ...\n"
             "1..1\n# tests 1\n# pass 1\n# fail 0\n")
    assert _own_tests(empty, "x.test.mjs") == []
    real = ("# Subtest: pickTopmost: nothing open picks nothing\n"
            "ok 1 - pickTopmost: nothing open picks nothing\n"
            "    ok 1 - a nested case\n"
            "not ok 2 - strandedLayers: a boxless anchor strands\n")
    assert _own_tests(real, "x.test.mjs") == [
        ("ok", "pickTopmost: nothing open picks nothing"),
        ("not ok", "strandedLayers: a boxless anchor strands"),
    ]
    # A skipped or todo test reports "ok" with a directive; it ran nothing, so it is not counted.
    skipped = "ok 1 - a skipped case # SKIP\nok 2 - a todo case # TODO\n"
    assert _own_tests(skipped, "x.test.mjs") == []


@pytest.mark.parametrize("path", _files(), ids=lambda p: p.name)
def test_lib_file_passes(path: Path):
    """Each lib node file exits 0 with zero failures and at least one passing test."""
    assert NODE is not None, "node is not on PATH; see test_node_is_on_path"
    assert path.is_file(), f"{path.name} vanished; node --test exits 0 on a missing path"
    proc = _run(path)
    tally = _tally(proc)
    assert proc.returncode == 0, f"node --test {path.name} exited {proc.returncode}:\n{_tail(proc)}"
    assert "pass" in tally, f"no tally parsed for {path.name}:\n{_tail(proc)}"
    assert tally.get("fail", 0) == 0, f"failures in {path.name}:\n{_tail(proc)}"
    assert tally.get("cancelled", 0) == 0, f"cancelled tests in {path.name}:\n{_tail(proc)}"
    # A describe() whose cases all skip prints a top-level "ok" with no directive but pass 0 (verifier round 2).
    assert tally["pass"] >= 1, f"{path.name} ran no passing test:\n{_tail(proc)}"
    own = _own_tests(proc.stdout, path.name)
    assert [name for st, name in own if st == "ok"], (
        f"{path.name} defines no test of its own (node reports a test-free file as one passing test named "
        f"after it):\n{_tail(proc)}")
    assert [name for st, name in own if st != "ok"] == [], f"failing tests in {path.name}:\n{_tail(proc)}"
