"""S144-Q-200 - test code carries no new unused import (F401), and a ratchet holds it.

ruff.toml ignores F401, so no gate sees an unused import: the pre-commit net-new
ruff check reads ruff.toml, and tests/test_unused_import_ratchet_s144p108.py
(RM-1408) covers production code only and leaves test code out of scope. That gap
let nine ``import re`` lines land in census guard modules (p338, p343, p347,
p357, p359, p363, p437, p439, p442): each was added by a queue-lane guard edit
whose regex later moved into the shared tests/_census_doc_counts.py helper, and
only a verifier's ``ruff --select F401`` caught five of them. Every one of those
files was clean on main. This row drops the nine (none is read as
``<module>.re``) and pins the rest.

Measured 2026-11-11 with ``ruff check --select F401 --isolated`` (ruff 0.17.3,
target py39) over the tracked tree: 120 findings in 33 files, 29 of them in 17
test files. ruff.toml is not changed: un-ignoring F401 tree-wide would also fire
on the production files p108 baselines and on ``__init__.py`` re-exports, so the
scoped ratchet is the gate, the same shape as p108.

``_BASELINE`` holds the remaining test files (rel path -> count). S144-Q-214
drained three entries: tests/test_inbox_responder_mutants.py imports four autouse
pytest fixtures from tests/test_inbox_responder_runner.py, which apply because
they sit in the module namespace (no test names them as an argument), so it
reads them in a module-level ``_AUTOUSE_FIXTURES`` tuple (S144-Q-237: its first
spelling, ``name as name``, tripped ruff PLC0414, which
tests/test_bug_class_lint_bundle_zero_ratchet_s144p319.py holds at zero);
tests/phase2_smoke/test_snapshot_translation.py's import smoke check now asserts
on every name it imports; tests/test_ascii_source_sweep.py drops an unused
``import pytest``.

The ratchet, over tracked ``.py`` files under ``tests/`` or any ``*/tests/``
directory (``__init__.py`` re-exports stay out of scope, as in p108):

- a file not in ``_BASELINE`` carries no unused import;
- a baselined file may not gain one (its count may not rise);
- a baselined count that dropped fails until it is lowered or dropped, so the
  pinned numbers only fall.

Reverses if: ruff.toml stops ignoring F401 for test code (then this ratchet is
redundant and goes), or ruff changes what F401 reports (re-measure the baseline
with the new ruff).
"""
from __future__ import annotations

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

# rel path -> number of unused imports it may keep. Only shrinks.
_BASELINE: dict[str, int] = {}


def _in_scope(rel: str) -> bool:
    if rel.endswith("__init__.py"):
        return False
    return rel.startswith("tests/") or "/tests/" in rel


def _count_in_scope(diagnostics: list[dict], tracked: set[str]) -> dict[str, int]:
    """rel path -> number of F401 findings, for tracked in-scope files only."""
    root = REPO_ROOT.resolve()
    out: dict[str, int] = {}
    for d in diagnostics:
        if d.get("code") != "F401":
            continue
        rel = Path(d["filename"]).resolve().relative_to(root).as_posix()
        if rel in tracked and _in_scope(rel):
            out[rel] = out.get(rel, 0) + 1
    return out


def _unused_imports_by_file() -> dict[str, int]:
    """Run ruff for F401 only.

    ``--isolated`` drops ruff.toml, whose ``ignore`` carries F401; the
    tracked-file filter stands in for its ``exclude`` list.
    """
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--select", "F401", "--isolated",
         "--target-version", "py39", "--no-fix", "--no-cache", "--output-format", "json",
         "--", "."],
        cwd=REPO_ROOT, capture_output=True, text=True, timeout=300, check=False, **kwargs,
    )
    # ruff exits 1 when it reports anything; 2 is a real failure.
    assert proc.returncode in (0, 1), proc.stderr[-400:]
    tracked = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    return _count_in_scope(json.loads(proc.stdout), tracked)


@pytest.fixture(scope="module")
def found() -> dict[str, int]:
    return _unused_imports_by_file()


def test_no_unused_import_outside_the_baseline(found):
    new = {rel: n for rel, n in sorted(found.items()) if rel not in _BASELINE}
    assert not new, (
        f"unused import in test code {new}: drop it (a deliberate fixture import is read "
        "once, for instance in a module-level tuple; `name as name` trips ruff PLC0414)"
    )


def test_a_baselined_file_gains_no_unused_import(found):
    grew = {rel: (n, found[rel]) for rel, n in _BASELINE.items() if found.get(rel, 0) > n}
    assert not grew, f"unused imports rose (baseline, now): {grew}"


def test_baseline_only_shrinks(found):
    healed = {rel: (n, found.get(rel, 0)) for rel, n in _BASELINE.items() if found.get(rel, 0) < n}
    assert not healed, f"fewer unused imports than baselined, lower or drop (baseline, now): {healed}"


def test_baseline_entries_are_tracked_in_scope_and_positive():
    tracked = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    for rel, n in _BASELINE.items():
        assert rel in tracked, rel
        assert _in_scope(rel), rel
        assert isinstance(n, int) and n > 0, (rel, n)


def test_the_probe_is_not_vacuous():
    # _BASELINE may be empty once every file is healed, so an empty tree result proves nothing:
    # feed the same ruff invocation one known unused import over stdin and require it to be seen.
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--select", "F401", "--isolated",
         "--target-version", "py39", "--no-fix", "--no-cache", "--output-format", "json",
         "--stdin-filename", "tests/test_probe.py", "-"],
        cwd=REPO_ROOT, input="import os\n", capture_output=True, text=True, timeout=300, check=False, **kwargs,
    )
    assert proc.returncode == 1, proc.stderr[-400:]
    assert [d["code"] for d in json.loads(proc.stdout)] == ["F401"], "the F401 probe is broken"


def test_scope_filter_keeps_test_code_and_drops_production_and_packages():
    assert _in_scope("tests/test_x.py")
    assert _in_scope("tests/_census_doc_counts.py")
    assert _in_scope("tests/conftest.py")
    assert _in_scope("tests/phase2_smoke/test_x.py")
    assert _in_scope("agents/daemon_slayer/tests/test_x.py")
    assert not _in_scope("tests/__init__.py")
    assert not _in_scope("core/benchmarks.py")
    assert not _in_scope("tools/tests_helper.py")
    assert not _in_scope("contests/test_x.py")


def test_counting_reads_only_tracked_in_scope_f401():
    root = REPO_ROOT.resolve()
    diags = [
        {"code": "F401", "filename": str(root / "tests" / "test_a.py")},
        {"code": "F401", "filename": str(root / "tests" / "test_a.py")},
        {"code": "F811", "filename": str(root / "tests" / "test_a.py")},
        {"code": "F401", "filename": str(root / "tests" / "test_untracked.py")},
        {"code": "F401", "filename": str(root / "core" / "x.py")},
        {"code": "F401", "filename": str(root / "tests" / "__init__.py")},
    ]
    tracked = {"tests/test_a.py", "core/x.py", "tests/__init__.py"}
    assert _count_in_scope(diags, tracked) == {"tests/test_a.py": 2}


_DOC_QUALIFIERS = ("production", "test", "F401")


def test_the_docstring_restates_no_count_of_the_baseline() -> None:
    """S144-Q-194 slice 11: the docstring names ``_BASELINE`` and restates no count of it.

    The counts it keeps are dated: the 2026-11-11 measurement's "120 findings" in "33 files" (its "17 test files"
    among them) and S144-Q-214's "three entries". The rule code is read as a qualifier, so "6 F401 findings" fails.
    Read through the shared detector, and through ``local_counts`` for the ratchet's own nouns (findings, hits,
    modules, rows), so any other count fails.
    """
    doc = __doc__ or ""
    assert "``_BASELINE``" in doc, "the docstring must point at the dict that holds the baseline"
    stale = beyond_kept(stale_counts(doc, qualifiers=_DOC_QUALIFIERS), ("33 files", "17 test files", "three entries"))
    assert not stale, f"the docstring restates a count (drop it, name the dict): {stale}"
    running = running_counts(doc)
    assert not running, f"the docstring carries a running count parenthetical (drop it, name the dict): {running}"
    local = beyond_kept(
        local_counts(doc, ("findings?", "hits?", "modules?", "rows?"), _DOC_QUALIFIERS),
        ("120 findings",),
    )
    assert not local, f"the docstring restates a count of findings, hits, modules or rows: {local}"
