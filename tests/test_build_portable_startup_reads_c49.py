"""s185 C49 (A): every file a launcher-run process reads at startup ships.

C47's install smoke of the packaged app measured the supervisor
(ops/rc_supervisor.py, frozen) exiting 1 six times in a row: its
fail-closed `_verify_decisions_version` reads
agents/state/resolved_decisions.json, and tools/build_portable.py dropped
all of agents/state/ (the Phase 3 rule, 2026-10-26). lib/modes.py reads the
same file at import (coaches/_adaptation_common.py imports it), so the app
could not have started even past the supervisor.

The tracked file is the operator's Phase 3 decision record (workflow prose,
scheduled-task recipes the boot scan flags), so the bundle carries a DERIVED
copy holding only what the two readers use. These tests pin:

* the whole tracked file still never ships, nor any other agents/state/ file;
* the derived copy satisfies both readers and carries nothing else;
* build() writes it and verify_bundle() refuses the whole file in its place;
* `excluded_path_reads` (an AST scan of the import closure for a literal
  path naming a tracked file the rules exclude) finds nothing on the real
  tree beyond the derived files and the named, absence-tolerant
  OPTIONAL_EXCLUDED_READS; it finds a planted read (positive control), and
  build() refuses an unshipped one.
"""
from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from tests import test_build_portable_bundle_pkg as pkg  # noqa: E402
from tools import build_portable as bp  # noqa: E402

DECISIONS = "agents/state/resolved_decisions.json"
fake_repo = pkg.fake_repo   # the PKG-4 fixture: a tiny git repo shaped like RC


def _supervisor_expected_version() -> str:
    # Read the frozen supervisor's constant from source (no import: its
    # module scope is not ours to execute in a test).
    tree = ast.parse((REPO / "ops" / "rc_supervisor.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "EXPECTED_DECISIONS_VERSION"
                for t in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError("EXPECTED_DECISIONS_VERSION not found in ops/rc_supervisor.py")


def _derived() -> bytes:
    return bp.STARTUP_READ_FILES[DECISIONS]((REPO / DECISIONS).read_bytes())


@pytest.mark.parametrize("rel", [
    DECISIONS, "agents/state/lockfile", "agents/state/x.json",
    "agents/state/task_queue.jsonl", "agents/supervisor.py",
])
def test_the_whole_agents_state_tree_stays_excluded(rel):
    assert bp.exclusion_reason(rel), rel


def test_derived_decisions_satisfy_both_startup_readers():
    data = json.loads(_derived().decode("ascii"))
    assert data["version"] == _supervisor_expected_version()
    from lib import modes
    full = json.loads((REPO / DECISIONS).read_text(encoding="utf-8"))
    assert modes._parse(data) == modes._parse(full)


def test_derived_decisions_carry_nothing_else(tmp_path):
    raw = _derived()
    assert raw.isascii() and b"\r" not in raw
    data = json.loads(raw)
    assert set(data) == {"version", "db", "_derived"}
    assert set(data["db"]) == {"files"}
    dst = tmp_path / DECISIONS
    dst.parent.mkdir(parents=True)
    dst.write_bytes(raw)
    assert bp.boot_signature_hits(tmp_path, [DECISIONS]) == {}
    assert bp.key_content_hits(tmp_path, [DECISIONS]) == []
    assert bp._is_derived_copy(dst)


def test_build_ships_the_derived_copy_and_verify_refuses_the_whole_file(fake_repo, tmp_path):
    pkg._replace_lfs_with_real(fake_repo)
    pkg._write(fake_repo, DECISIONS, (REPO / DECISIONS).read_text(encoding="utf-8"))
    pkg._commit(fake_repo, DECISIONS)
    out = tmp_path / "out"
    assert bp.build(fake_repo, out, embed="none", version="9.9.9") == 0
    shipped = out / DECISIONS
    assert shipped.read_bytes() == _derived()
    man = json.loads((out / bp.MANIFEST_NAME).read_text(encoding="utf-8"))
    assert DECISIONS in man["files"]
    assert bp.verify_bundle(out) == []
    shipped.write_bytes((REPO / DECISIONS).read_bytes())
    assert any(p.startswith(DECISIONS) for p in bp.verify_bundle(out))


def _real_plan():
    index = bp.git_index_files(REPO)
    universe = frozenset(index)
    plan = bp.plan_bundle(REPO, index)
    closure = bp.import_closure(REPO, bp.closure_roots(REPO, universe), universe)
    return plan, closure


def test_no_startup_read_of_an_unshipped_tracked_file_on_the_real_tree():
    plan, closure = _real_plan()
    readers = sorted(closure.files & set(plan.include))
    assert len(readers) > 100, "the closure scan read almost nothing; it is broken"
    hits = bp.excluded_path_reads(REPO, readers, bp.excluded_map(plan))
    assert DECISIONS in {h[0] for h in hits}, "the scan no longer sees the supervisor read"
    bad = [h for h in hits
           if h[0] not in bp.OPTIONAL_EXCLUDED_READS and h[0] not in bp.STARTUP_READ_FILES]
    assert bad == [], bad
    assert bp.startup_read_refusal(REPO, closure, set(plan.include), plan) is None


def test_optional_excluded_reads_are_live_and_still_excluded():
    plan, closure = _real_plan()
    readers = sorted(closure.files & set(plan.include))
    found = {h[0] for h in bp.excluded_path_reads(REPO, readers, bp.excluded_map(plan))}
    stale = sorted(set(bp.OPTIONAL_EXCLUDED_READS) - found)
    assert stale == [], f"no longer read by the closure, drop from OPTIONAL_EXCLUDED_READS: {stale}"
    for rel in bp.OPTIONAL_EXCLUDED_READS:
        assert bp.exclusion_reason(rel), f"{rel} ships now; drop it from the allow-list"


def test_scan_finds_a_planted_join_and_a_planted_literal(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "reader.py").write_text(
        "from pathlib import Path\n"
        "ROOT = Path(__file__).resolve().parent.parent\n"
        "A = ROOT / 'agents' / 'state' / 'resolved_decisions.json'\n"
        "B = 'docs/notes.md'\n"
        "C = Path(__file__).parent / 'local.json'\n"
        "D = ROOT / 'core' / 'fine.json'\n", encoding="utf-8")
    excluded = {"agents/state/resolved_decisions.json": "x", "docs/notes.md": "y",
                "pkg/local.json": "z"}
    hits = bp.excluded_path_reads(tmp_path, ["pkg/reader.py"], excluded)
    assert hits == [
        ("agents/state/resolved_decisions.json", "pkg/reader.py", 3),
        ("docs/notes.md", "pkg/reader.py", 4),
        ("pkg/local.json", "pkg/reader.py", 5),
    ]


def test_build_refuses_a_startup_read_nothing_ships(monkeypatch):
    monkeypatch.setattr(bp, "STARTUP_READ_FILES", {})
    plan, closure = _real_plan()
    why = bp.startup_read_refusal(REPO, closure, set(plan.include), plan)
    assert why and DECISIONS in why and "ops/rc_supervisor.py" in why, why
