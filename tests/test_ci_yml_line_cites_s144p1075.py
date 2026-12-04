"""S144-P-1075 - tracked Python names a ci.yml step or block, never a ci.yml line.

`.github/workflows/ci.yml` is edited by almost every CI change, so a
`ci.yml:<n>` cite in a comment goes stale within a week. Measured 2026-12-04 at
lane/repo HEAD with the citation audit's claim grader over every tracked .py:
five cites in two tests had drifted - `ci.yml:403` (the comment is not at that
line), `ci.yml:125` / `:407` (neither is a pytest call now), `ci.yml:421`
(hook-gate step) and `ci.yml:113` / `:287` (install steps). Those two tests,
`test_ds_live_route_gate.py` and `test_ci_collects_orphan_suite_trees.py`, now
name the step.

This pins that no tracked .py spells a `ci.yml:<n>` / `ci.yml line <n>` cite
again, outside a small baseline that only shrinks (set EQUALITY: a fix must drop
its entry). Each baseline row carries its reason:

- tests/test_queue_loop.py: three cites that RM-964 files for repair; the file
  carries unlanded edits on lane/ds, so this lane does not touch it.
- tests/test_ds_file_line_cites_ai_s144d33.py: `ci.yml:125` is a NEGATIVE
  sample string proving a regex ignores it; it is test data, not a cite.
- tests/test_source_line_cites_ratchet_s144p100.py: its docstring records the
  old `ci.yml:38-40` cite it removed from queue_loop.py (history).

Scope: tracked .py outside ops/fleet_kit/ (vendored byte-for-byte) and this file.
"""
from __future__ import annotations

import re

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files, self_check

_SELF = "tests/test_ci_yml_line_cites_s144p1075.py"
_CI_LINE = re.compile(r"\bci\.yml(?::|\s+line\s+)\d+")

BASELINE = {
    "tests/test_queue_loop.py": "RM-964 repair pending; lane/ds holds unlanded "
    "edits to this file, so it is that lane's to re-point",
    "tests/test_ds_file_line_cites_ai_s144d33.py": "negative regex sample "
    "(test data, not a cite)",
    "tests/test_source_line_cites_ratchet_s144p100.py": "docstring records the "
    "old cite it removed (history)",
}


def _scoped() -> list[str]:
    return [
        rel
        for rel in (relative_posix(p) for p in repo_files())
        if rel.endswith(".py") and not rel.startswith("ops/fleet_kit/") and rel != _SELF
    ]


def _offenders() -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for rel in _scoped():
        text = (REPO_ROOT / rel).read_bytes().decode("utf-8", "replace")
        hits = [m.group(0) for m in _CI_LINE.finditer(text)]
        if hits:
            found[rel] = hits
    return found


def test_walker_reaches_the_repaired_files():
    self_check()
    scoped = _scoped()
    assert len(scoped) > 300, len(scoped)
    assert "tests/test_ds_live_route_gate.py" in scoped
    assert "tests/test_ci_collects_orphan_suite_trees.py" in scoped
    assert _SELF not in scoped


def test_no_ci_yml_line_cites_outside_baseline():
    unexpected = {k: v for k, v in _offenders().items() if k not in BASELINE}
    assert not unexpected, (
        "tracked .py cites a ci.yml LINE number (it drifts); name the step or "
        "block instead: " + repr(unexpected)
    )


def test_baseline_is_exactly_the_remaining_offenders():
    stale = sorted(set(BASELINE) - set(_offenders()))
    assert not stale, f"fixed - drop from BASELINE: {stale}"
    assert all(BASELINE.values())


def test_the_regex_fires_on_the_old_spellings():
    for sample in (
        "ci.yml:403",
        "`ci.yml:421`",
        ".github/workflows/ci.yml:38-40",
        "ci.yml line 113",
    ):
        assert _CI_LINE.search(sample), sample
    for sample in ("ci.yml step", "the ci.yml: block", "ci.yml and :287 prose"):
        assert not _CI_LINE.search(sample), sample
