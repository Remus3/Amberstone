"""S144-P-823 - ruff FURB113 (repeated ``list.append`` calls that could be one ``extend``, preview rule) is pinned as an exact production census.

Measured 2026-11-12 with ``ruff --isolated --preview --target-version py39 --select FURB113`` over every tracked ``.py``
that is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite:
149 findings in 63 files (re-pinned at the s180 repo landing), and no test named the rule. The rule is preview-only: the stable rule set reports nothing, so
this is the only place the sites are watched. Ruff anchors a finding on the whole run: it starts at the first statement and
ends at the last statement of two or more consecutive expression statements that each call ``<name>.append(<one arg>)`` on
the SAME bare name in one statement list. Every site is exactly that shape: runs of 2 (72), 3 (31), 4 (14), 5 (19), 6 (1),
7 (8), 10 (1), 11 (2) and 20 (1) appends; the target is a plain ``Name`` in all 149, and no appended expression reads the
target list itself (measured, so the order-of-evaluation difference between ``append`` x N and one ``extend`` is not
exercised at any current site).

The sites are counted, not rewritten, on purpose: the rewrite gains no behaviour and touches 63 files, 11 of them Daemon
Slayer engine modules where any edit is Tier-2 work. ``extend((a, b))`` also builds every element BEFORE the first one is
added, so an element expression that raises leaves the list empty instead of part-filled, and a one-per-line run reads
better beside the comments that often sit between the appends. A NEW finding is a run to keep (add a row here on purpose)
or one worth collapsing into a literal / ``extend`` (do that and shrink the row).

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_is_a_run_of_appends`` locates each finding's statement run by its start and end position and pins its
  shape (consecutive ``Expr`` statements, each ``<same Name>.append(<one positional arg>)``) and the per-file run-length
  split, so a run cannot change shape under a count that happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``).
"""
from __future__ import annotations

import ast
import importlib.util
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("ruff") is None,
    reason="ruff is not importable by this interpreter",
)

_RULES = "FURB113"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/daemon_slayer/_rank_mage.py": 3,
    "agents/daemon_slayer/ability_dps.py": 2,
    "agents/daemon_slayer/ability_hps.py": 3,
    "agents/daemon_slayer/beam.py": 1,
    "agents/daemon_slayer/burst.py": 5,
    "agents/daemon_slayer/dps.py": 2,
    "agents/daemon_slayer/ehp.py": 3,
    "agents/daemon_slayer/hps.py": 5,
    "agents/daemon_slayer/hybrid.py": 4,
    "agents/daemon_slayer/onhit_dps.py": 2,
    "agents/daemon_slayer/rank.py": 1,
    "core/data_retention.py": 5,
    "core/player_gpi.py": 2,
    "core/vod_retention.py": 2,
    "dashboard/routes_ds_profile.py": 1,
    "docs/_overlap/tally_overlap.py": 5,
    "docs/_rsc_score/calibrate.py": 1,
    "docs/_rsc_score/calibrate_rep.py": 1,
    "ops/audit/ds_perm_swarm/live_flip_eyeball.py": 2,
    "ops/audit/ds_perm_swarm/run_consolidate.py": 2,
    "ops/audit/ds_perm_swarm/run_harness.py": 1,
    "ops/audit/p0_inventory.py": 3,
    "ops/audit/p6g4_regen.py": 1,
    "ops/loop/drain_waves_2_3.py": 1,
    "scripts/audit_api_surface.py": 2,
    "tools/build_order_coverage.py": 1,
    "tools/build_third_party_notices.py": 7,
    "tools/console_flash_attribute.py": 3,
    "tools/ds_cross_eval/aggregate.py": 4,
    "tools/ds_feed_watch.py": 1,
    "tools/ds_mobility_build.py": 1,
    "tools/ds_patch_diff.py": 1,
    "tools/game_data_pipeline.py": 1,
    "tools/gated_g312_aram_debounce_lag.py": 1,
    "tools/gated_g506_debounce_lag.py": 1,
    "tools/gated_g5_focus_layout.py": 1,
    "tools/gated_g704_st_census.py": 1,
    "tools/gated_g717_arena_readback.py": 1,
    "tools/gated_live_probe.py": 3,
    "tools/gated_lx01_draft_check.py": 2,
    "tools/gated_lx07_recap_check.py": 1,
    "tools/gated_lx08_ranks_check.py": 1,
    "tools/gated_tft_qa_summary.py": 1,
    "tools/gen_archmap.py": 2,
    "tools/gen_state_schema.py": 2,
    "tools/hz_mismatch_diagnose.py": 8,
    "tools/inbox_responder_exec.py": 4,
    "tools/laning_verdict_information_probe.py": 1,
    "tools/lcu_push_watcher.py": 1,
    "tools/live_benchmark_band_report.py": 1,
    "tools/liveclient_shape_audit.py": 1,
    "tools/moon_sync_poller.py": 4,
    "tools/outbound_reciprocity_check.py": 4,
    "tools/rc_facts.py": 1,
    "tools/repo_insights.py": 1,
    "tools/rm_id_registry.py": 2,
    "tools/run_phase2_perf.py": 3,
    "tools/sibling_name_sweep.py": 5,
    "tools/sibling_sweep_ci.py": 3,
    "tools/stop_claim_gate.py": 2,
    "tools/tft_cv_accuracy.py": 1,
    "tools/vision_atlas_validate.py": 7,
    "tools/web_ascii_sweep.py": 4,
}

# repo-relative file -> {run length (number of consecutive appends): number of runs}.
_RUNS = {
    "agents/daemon_slayer/_rank_mage.py": {2: 1, 3: 1, 5: 1},
    "agents/daemon_slayer/ability_dps.py": {2: 1, 5: 1},
    "agents/daemon_slayer/ability_hps.py": {2: 1, 3: 1, 4: 1},
    "agents/daemon_slayer/beam.py": {5: 1},
    "agents/daemon_slayer/burst.py": {3: 1, 4: 2, 5: 1, 6: 1},
    "agents/daemon_slayer/dps.py": {3: 1, 4: 1},
    "agents/daemon_slayer/ehp.py": {2: 1, 5: 1, 7: 1},
    "agents/daemon_slayer/hps.py": {3: 2, 5: 3},
    "agents/daemon_slayer/hybrid.py": {2: 1, 3: 1, 5: 1, 7: 1},
    "agents/daemon_slayer/onhit_dps.py": {2: 1, 5: 1},
    "agents/daemon_slayer/rank.py": {5: 1},
    "core/data_retention.py": {2: 3, 3: 1, 4: 1},
    "core/player_gpi.py": {2: 2},
    "core/vod_retention.py": {2: 1, 3: 1},
    "dashboard/routes_ds_profile.py": {2: 1},
    "docs/_overlap/tally_overlap.py": {2: 4, 3: 1},
    "docs/_rsc_score/calibrate.py": {7: 1},
    "docs/_rsc_score/calibrate_rep.py": {7: 1},
    "ops/audit/ds_perm_swarm/live_flip_eyeball.py": {2: 1, 3: 1},
    "ops/audit/ds_perm_swarm/run_consolidate.py": {2: 1, 3: 1},
    "ops/audit/ds_perm_swarm/run_harness.py": {5: 1},
    "ops/audit/p0_inventory.py": {5: 2, 10: 1},
    "ops/audit/p6g4_regen.py": {2: 1},
    "ops/loop/drain_waves_2_3.py": {2: 1},
    "scripts/audit_api_surface.py": {4: 2},
    "tools/build_order_coverage.py": {2: 1},
    "tools/build_third_party_notices.py": {2: 2, 3: 2, 4: 2, 5: 1},
    "tools/console_flash_attribute.py": {2: 3},
    "tools/ds_cross_eval/aggregate.py": {3: 3, 11: 1},
    "tools/ds_feed_watch.py": {2: 1},
    "tools/ds_mobility_build.py": {2: 1},
    "tools/ds_patch_diff.py": {2: 1},
    "tools/game_data_pipeline.py": {2: 1},
    "tools/gated_g312_aram_debounce_lag.py": {3: 1},
    "tools/gated_g506_debounce_lag.py": {3: 1},
    "tools/gated_g5_focus_layout.py": {4: 1},
    "tools/gated_g704_st_census.py": {2: 1},
    "tools/gated_g717_arena_readback.py": {2: 1},
    "tools/gated_live_probe.py": {3: 2, 5: 1},
    "tools/gated_lx01_draft_check.py": {2: 1, 3: 1},
    "tools/gated_lx07_recap_check.py": {3: 1},
    "tools/gated_lx08_ranks_check.py": {2: 1},
    "tools/gated_tft_qa_summary.py": {2: 1},
    "tools/gen_archmap.py": {2: 1, 3: 1},
    "tools/gen_state_schema.py": {2: 2},
    "tools/hz_mismatch_diagnose.py": {2: 3, 3: 1, 4: 1, 5: 1, 7: 2},
    "tools/inbox_responder_exec.py": {2: 4},
    "tools/laning_verdict_information_probe.py": {2: 1},
    "tools/lcu_push_watcher.py": {2: 1},
    "tools/live_benchmark_band_report.py": {3: 1},
    "tools/liveclient_shape_audit.py": {2: 1},
    "tools/moon_sync_poller.py": {2: 3, 4: 1},
    "tools/outbound_reciprocity_check.py": {2: 4},
    "tools/rc_facts.py": {2: 1},
    "tools/repo_insights.py": {2: 1},
    "tools/rm_id_registry.py": {3: 2},
    "tools/run_phase2_perf.py": {3: 2, 5: 1},
    "tools/sibling_name_sweep.py": {2: 3, 7: 1, 20: 1},
    "tools/sibling_sweep_ci.py": {2: 3},
    "tools/stop_claim_gate.py": {2: 2},
    "tools/tft_cv_accuracy.py": {2: 1},
    "tools/vision_atlas_validate.py": {2: 1, 3: 1, 4: 2, 5: 1, 7: 1, 11: 1},
    "tools/web_ascii_sweep.py": {2: 4},
}


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--preview", "--target-version", "py39", "--no-fix",
         "--no-cache", "--output-format", "json", "--select", _RULES, *args],
        cwd=REPO_ROOT, capture_output=True, text=True, timeout=300, input=stdin, check=False, **kwargs,
    )
    # ruff exits 1 when it reports anything; 2 is a real failure.
    assert proc.returncode in (0, 1), proc.stderr[-400:]
    return json.loads(proc.stdout)


def _is_prod(rel: str) -> bool:
    return not (rel.startswith("tests/") or "/tests/" in rel or rel.startswith(_OUT_OF_SCOPE))


def _held() -> set[str]:
    tracked = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    held = {t for t in tracked if _is_prod(t)}
    assert len(held) > 300, "the tracked-file walk returned almost nothing for production code"
    return held


def _prod_findings() -> list[tuple[str, tuple[int, int], tuple[int, int]]]:
    """(file, (1-based row, 0-based column) of the start, the same for the end) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            start = (d["location"]["row"], d["location"]["column"] - 1)
            end = (d["end_location"]["row"], d["end_location"]["column"] - 1)
            out.append((rel, start, end))
    return sorted(out)


def _statement_lists(tree: ast.AST):
    for node in ast.walk(tree):
        for field in ("body", "orelse", "finalbody"):
            stmts = getattr(node, field, None)
            if isinstance(stmts, list) and stmts and isinstance(stmts[0], ast.stmt):
                yield stmts


def _is_append_stmt(stmt: ast.stmt) -> bool:
    call = getattr(stmt, "value", None)
    return (
        isinstance(stmt, ast.Expr)
        and isinstance(call, ast.Call)
        and isinstance(call.func, ast.Attribute)
        and call.func.attr == "append"
        and isinstance(call.func.value, ast.Name)
        and len(call.args) == 1
        and not call.keywords
    )


def _run_length(source: str, start: tuple[int, int], end: tuple[int, int]) -> int:
    """Length of the append run that starts and ends exactly at a finding's range; asserts its shape."""
    tree = ast.parse(source)
    matches = []
    for stmts in _statement_lists(tree):
        for i, stmt in enumerate(stmts):
            if (stmt.lineno, stmt.col_offset) != start:
                continue
            j = i
            while j < len(stmts) and (stmts[j].end_lineno, stmts[j].end_col_offset) != end:
                j += 1
            if j < len(stmts):
                matches.append(stmts[i:j + 1])
    assert len(matches) == 1, f"{start}: expected exactly one statement run at the finding, got {len(matches)}"
    run = matches[0]
    assert len(run) >= 2, f"{start}: a run of fewer than two statements"
    assert all(_is_append_stmt(s) for s in run), f"{start}: not every statement is <Name>.append(<one arg>)"
    assert len({s.value.func.value.id for s in run}) == 1, f"{start}: the appends target different names"
    return len(run)


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production FURB113 census moved: a new finding is a run to keep (add a row here on purpose) or one worth "
        f"collapsing into a literal / extend (shrink the row); a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == 149
    assert len(_CENSUS) == 63
    assert set(_RUNS) == set(_CENSUS)
    assert all(sum(runs.values()) == _CENSUS[rel] for rel, runs in _RUNS.items())
    lengths: Counter = Counter()
    for runs in _RUNS.values():
        for length, n in runs.items():
            lengths[length] += n
    assert dict(sorted(lengths.items())) == {2: 72, 3: 31, 4: 14, 5: 19, 6: 1, 7: 8, 10: 1, 11: 2, 20: 1}
    reserved = ("main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
                "ops/rc_dev_runtime.py", "ops/rc_supervisor.py")
    assert not [rel for rel in _CENSUS if rel in reserved or rel.startswith("app/")], "a frozen file carries a row"
    assert not [rel for rel in _CENSUS if rel.startswith("ops/fleet_kit/")], "the vendored kit carries a row"


def test_every_site_is_a_run_of_appends():
    """Each finding is a run of consecutive ``<Name>.append(x)`` statements, split per file by run length."""
    runs: dict[str, Counter] = {}
    checked = 0
    for rel, start, end in _prod_findings():
        length = _run_length((REPO_ROOT / rel).read_text(encoding="utf-8"), start, end)
        runs.setdefault(rel, Counter())[length] += 1
        checked += 1
    assert checked == 149
    assert {rel: dict(sorted(c.items())) for rel, c in runs.items()} == _RUNS


def test_probe_flags_a_run_of_appends_but_not_a_single_append_or_mixed_targets():
    """Positive control: the rule sees consecutive appends to one name, skips one append and different targets."""
    src = (
        "def f(a, b):\n"
        "    xs = []\n"
        "    xs.append(1)\n"
        "    xs.append(2)\n"
        "    xs.append(3)\n"
        "    ys = []\n"
        "    ys.append(1)\n"
        "    ys = ys + [2]\n"
        "    a.append(1)\n"
        "    b.append(2)\n"
        "    return xs, ys\n"
    )
    found = [
        ((d["location"]["row"], d["location"]["column"] - 1), (d["end_location"]["row"], d["end_location"]["column"] - 1))
        for d in _ruff(["--stdin-filename", "probe.py", "-"], stdin=src)
    ]
    assert len(found) == 1
    assert found[0][0] == (3, 4)
    assert _run_length(src, *found[0]) == 3
