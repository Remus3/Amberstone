"""S144-P-736 - test code carries no unused import, and a ratchet holds it.

tests/test_unused_import_ratchet_s144p108.py (RM-1408) ratchets the PRODUCTION
tree and deliberately skips test code. S144-P-589 then swept ten test files by
hand, but nothing stopped a dead import landing in a test again: ruff.toml
ignores F401 and the production ratchet never looks under tests/.

Measured 2026-11-11 with ``ruff check --select F401 --isolated`` over the tracked
test trees (``tests/``, ``agents/daemon_slayer/tests/``, ``agents/agent3_testing/``):
20 findings in 8 files. Five files were plain leftovers of a removed use and are
cleaned in this slice (asyncio and threading in test_p2w2_ds_h, time in
test_routes_patch_impact_true_audit_s144t222, logging in
test_routes_ward_heat_true_audit_s144, and one private DS constant each in
test_aa_empower_authored_item258 and test_target_vulnerability_overrides_r12;
none is read, patched by name or imported from the module by another test).

Three files stay in ``_BASELINE``, each for a stated reason:

- tests/phase2_smoke/test_snapshot_translation.py (9): ``test_imports`` IS an
  import probe - the unused names are the assertion ("importable with no live
  deps"), not a leftover.
- tests/test_inbox_responder_mutants.py (4): the names are pytest fixtures
  re-imported from tests/test_inbox_responder_runner.py so pytest injects them by
  name; ruff cannot see a fixture request.
- tests/test_ascii_source_sweep.py (1): ``pytest`` import, in a file the
  true-audit lane branch changes - left to that lane.

Re-pinned at the s180 repo landing: the three baseline rows above were cleaned on the lane, so
``_BASELINE`` is empty and those three files joined ``_CLEANED``.

The baseline only shrinks: a file that stops offending fails the exact match
until its row is dropped, and any other test file with an unused import fails.
Named blind spot, as every ruff-driven ratchet here: only what pyflakes reports.
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("ruff") is None,
    reason="ruff is not importable by this interpreter",
)

_TEST_PREFIXES = ("tests/", "agents/daemon_slayer/tests/", "agents/agent3_testing/")

# rel path -> number of unused imports it may keep. Only shrinks.
_BASELINE: dict[str, int] = {}

# Cleaned in S144-P-736: each must stay clean (the exact match below also says so;
# this names them so the failure reads as the regression it is).
_CLEANED = (
    # The three former baseline rows, cleaned by the lane/repo landing (s180 re-pin): each must stay clean.
    "tests/phase2_smoke/test_snapshot_translation.py",
    "tests/test_inbox_responder_mutants.py",
    "tests/test_ascii_source_sweep.py",
    "tests/test_p2w2_ds_h.py",
    "tests/test_routes_patch_impact_true_audit_s144t222.py",
    "tests/test_routes_ward_heat_true_audit_s144.py",
    "agents/daemon_slayer/tests/test_aa_empower_authored_item258.py",
    "agents/daemon_slayer/tests/test_target_vulnerability_overrides_r12.py",
)


def _unused_imports_by_file() -> dict[str, int]:
    """Map rel path -> number of F401 findings in the tracked test trees.

    ``--isolated`` drops ruff.toml, whose ``ignore`` carries F401; the tracked-file
    filter stands in for its ``exclude`` list.
    """
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--select", "F401", "--isolated",
         "--target-version", "py39", "--no-fix", "--no-cache", "--output-format", "json",
         "tests", "agents/daemon_slayer/tests", "agents/agent3_testing"],
        cwd=REPO_ROOT, capture_output=True, text=True, timeout=300, check=False, **kwargs,
    )
    # ruff exits 1 when it reports anything; 2 is a real failure.
    assert proc.returncode in (0, 1), proc.stderr[-400:]
    tracked = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    out: dict[str, int] = {}
    for d in json.loads(proc.stdout):
        if d["code"] != "F401":
            continue
        rel = Path(d["filename"]).resolve().relative_to(REPO_ROOT.resolve()).as_posix()
        if rel in tracked and rel.startswith(_TEST_PREFIXES):
            out[rel] = out.get(rel, 0) + 1
    return out


@pytest.fixture(scope="module")
def found() -> dict[str, int]:
    return _unused_imports_by_file()


def test_no_test_file_gains_an_unused_import(found):
    extra = {rel: n for rel, n in found.items() if n > _BASELINE.get(rel, 0)}
    assert extra == {}, f"test code carries unused imports (S144-P-736): {extra}"


def test_baseline_is_exact(found):
    """A baseline row whose count dropped (or whose file is clean) must be lowered or dropped."""
    stale = {rel: (n, found.get(rel, 0)) for rel, n in _BASELINE.items() if found.get(rel, 0) != n}
    assert stale == {}, f"baseline row(s) stale, lower or drop them (baseline, found): {stale}"


@pytest.mark.parametrize("rel", _CLEANED)
def test_cleaned_test_file_stays_clean(found, rel):
    assert rel not in found, f"{rel} carries an unused import again (S144-P-736)"


def test_scan_is_live(found):
    """The scan is live: a positive control reports one F401, and every tracked name resolves (no vacuous walk)."""
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--select", "F401", "--isolated", "--no-cache",
         "--output-format", "json", "--stdin-filename", "probe.py", "-"],
        cwd=REPO_ROOT, capture_output=True, text=True, timeout=300, check=False, input="import os" + chr(10), **kwargs,
    )
    assert [d["code"] for d in json.loads(proc.stdout)] == ["F401"]
    assert found == {}
    for rel in list(_BASELINE) + list(_CLEANED):
        assert (REPO_ROOT / rel).is_file(), rel
