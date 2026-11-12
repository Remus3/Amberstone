"""RM-1700 - W291, W293, D200 and D202 held in production code at a baseline that only shrinks.

ruff.toml selects none of these, and no earlier ratchet covers them. Measured 2026-11-05 with
``ruff check --isolated`` (target py39): production code carried 48 findings in 7 modules. Twenty-five
are fixed (trailing whitespace on comment rules and one docstring line, whitespace-only blank lines, a blank
line after a function docstring, a one-line docstring spread over three lines); none touches executable code.
D208 (over-indented docstring) is deliberately NOT held: the flagged docstrings indent a bullet list on purpose.

``_BASELINE`` holds what stays: ``ops/rc_supervisor.py`` is a frozen file (CLAUDE.md) whose comments carry
trailing whitespace, and its row there counts those findings. An entry in ``_BASELINE`` that stops offending fails
``test_baseline_is_exact`` until it is dropped; a new finding anywhere else fails ``test_no_new_findings``.

Scope: tracked ``.py`` files. ``tests/``, any ``*/tests/`` directory, ``agents/daemon_slayer``, the vendored
``ops/fleet_kit`` and the ``agents/agent3_testing/suite`` suite are out of scope. The run uses NO config
(``--isolated``) so a per-file-ignore cannot hide a finding.
"""
from __future__ import annotations

import collections
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests._census_doc_counts import beyond_kept, local_counts, running_counts, stale_counts
from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("ruff") is None,
    reason="ruff is not importable by this interpreter",
)

_RULES = "W291,W293,D200,D202"
_OUT_OF_SCOPE = (
    "tests/",
    "tools/tests/",
    "agents/daemon_slayer/",
    "agents/agent3_testing/suite/",
    "ops/fleet_kit/",
)
# file -> finding count that stays (reason in the module docstring). Only shrinks.
_BASELINE = {
    "ops/rc_supervisor.py": 23,
}
_FIXED = (
    "core/coach_choices.py",
    "core/safe_coach_output.py",
    "item_advisor.py",
    "ops/rc_self_monitor.py",
    "tft/tft_coach_engine.py",
    "tft/tft_ocr_reader.py",
)


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39",
         "--no-fix", "--no-cache", "--output-format", "json", *args],
        cwd=REPO_ROOT, capture_output=True, text=True, timeout=300, input=stdin, check=False,
        **kwargs,
    )
    # ruff exits 1 when it reports anything; 2 is a real failure.
    assert proc.returncode in (0, 1), proc.stderr[-400:]
    return json.loads(proc.stdout)


@pytest.fixture(scope="module")
def tree_counts() -> dict[str, int]:
    tracked = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    assert len(tracked) > 100, "the tracked-file walk returned almost nothing"
    counts: collections.Counter = collections.Counter()
    for d in _ruff(["--select", _RULES, "."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in tracked and not rel.startswith(_OUT_OF_SCOPE) and "/tests/" not in rel:
            counts[rel] += 1
    return dict(counts)


def test_no_new_findings(tree_counts):
    extra = {f: n for f, n in tree_counts.items() if n > _BASELINE.get(f, 0)}
    assert not extra, f"ruff {_RULES} findings beyond the baseline, file: count: {extra}"


def test_baseline_is_exact(tree_counts):
    """A baseline row that no longer offends (or offends less) must shrink or go."""
    stale = {f: n for f, n in _BASELINE.items() if tree_counts.get(f, 0) != n}
    assert not stale, f"baseline rows to shrink or drop (file: recorded): {stale}"


@pytest.mark.parametrize("rel", _FIXED)
def test_fixed_module_stays_clean(rel, tree_counts):
    assert rel not in tree_counts


@pytest.mark.parametrize(
    ("code", "probe"),
    [
        ("W291", "x = 1 \n"),
        ("W293", "def f():\n    x = 1\n    \n    return x\n"),
        ("D200", 'def f():\n    """\n    One line.\n    """\n    return 1\n'),
        ("D202", 'def f():\n    """Doc."""\n\n    return 1\n'),
    ],
)
def test_probe_is_live(code, probe):
    """The isolated run reports a minimal offender per rule, so an empty tree result is a real scan."""
    found = _ruff(["--select", _RULES, "--stdin-filename", "probe_mod.py", "-"], stdin=probe)
    assert code in {d["code"] for d in found}


def test_the_docstring_restates_no_count_of_the_baseline() -> None:
    """S144-Q-194 slice 6: the docstring names ``_BASELINE`` and restates no count of it.

    The counts it keeps are dated: the 2026-11-05 measurement's "48 findings" in "7 modules", fixed by RM-1700 bar
    the row ``_BASELINE`` holds, and "three lines", the one-line docstring that was spread over them. "lines" is
    read as a noun and "trailing-whitespace" as a qualifier, so "23 trailing-whitespace lines" fails.
    Read through the shared detector, and through ``local_counts`` for the ratchet's own nouns (findings, hits,
    modules, rows, lines), so any other count fails.
    """
    doc = __doc__ or ""
    assert "``_BASELINE``" in doc, "the docstring must point at the dict that holds the baseline"
    stale = beyond_kept(stale_counts(doc, qualifiers=("production", "test", "trailing-whitespace")), ())
    assert not stale, f"the docstring restates a count (drop it, name the dict): {stale}"
    running = running_counts(doc)
    assert not running, f"the docstring carries a running count parenthetical (drop it, name the dict): {running}"
    local = beyond_kept(
        local_counts(
            doc, ("findings?", "hits?", "modules?", "rows?", "lines?"), ("production", "test", "trailing-whitespace")
        ),
        ("48 findings", "7 modules", "three lines"),
    )
    assert not local, f"the docstring restates a count of findings, hits, modules, rows or lines: {local}"
