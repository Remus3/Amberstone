"""S144-P-768 - ruff TRY004 (a type check that raises something other than TypeError) is pinned as an exact production census.

Measured 2026-11-11 with ``ruff --isolated --target-version py39 --select TRY004`` over every tracked ``.py`` that is
not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 98 sites
in 55 files (re-pinned at the s181 merge), and the rule had no production ratchet (the test-code twin was measured and deliberately not taken by
RM-1689). Every site is a ``raise`` directly under an ``if`` whose test is an ``isinstance`` check (95, 12 of them
inside a boolean expression) or ``callable`` (2): 94 raise ``ValueError`` and 3 raise ``RuntimeError``. These are
validators and loaders whose refusal type is part of their contract (a caller that catches ``ValueError`` would stop
catching a ``TypeError``), so the sites are counted, not rewritten.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row. A NEW type check that raises ``ValueError`` is a new finding:
  raise ``TypeError``, or add a row here on purpose.
- ``test_every_site_is_a_non_type_error_raise_under_a_type_check`` reads each finding's raise node and pins the shape
  (exception type, and the test of the innermost enclosing ``if``), so a site cannot change kind under a count that
  happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``).

Re-pinned at the s197 true-audit landing to the merged tree: 99 findings in 56 files (counts quoted above are
earlier measurements; the pinned constants below are authoritative).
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

_RULE = "TRY004"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/_minimap_bbox.py": 2,
    "agents/_supervisor_common.py": 1,
    "agents/daemon_slayer/_registries.py": 3,
    "coaches/sr_draft_profile.py": 1,
    "coaches/sr_user_builds.py": 1,
    "core/aram_comp_verdict.py": 1,
    "core/build_planner/planner.py": 1,
    "core/build_planner/relax.py": 10,
    "core/cohort_baseline.py": 4,
    "core/comp_coverage.py": 1,
    "core/damage_mix.py": 2,
    "core/ds_onhit_ap_roster.py": 2,
    "core/ds_support_route_overrides.py": 2,
    "core/edge_watcher.py": 1,
    "core/live_metrics.py": 1,
    "core/mayhem_augment_source.py": 1,
    "core/moment_marks.py": 1,
    "core/port_handoff.py": 1,
    "core/raw_documents.py": 3,
    "core/replay_camera.py": 1,
    "core/replay_history.py": 2,
    "core/replay_seek.py": 1,
    "core/rofl_stats_backfill.py": 2,
    "core/shaper.py": 1,
    "core/sr_schedule.py": 1,
    "dashboard/_deterministic_coaching.py": 1,
    "dashboard/routes_cc_blended_ehp_threat.py": 1,
    "dashboard/routes_cc_conditional_pressure.py": 1,
    "dashboard/routes_dictionary.py": 3,
    "lcu/lcu_rune_writer.py": 2,
    "ops/audit/ds_perm_swarm/credit_table_check.py": 3,
    "ops/loop/lane_model_log.py": 1,
    "ops/loop/lane_run_ledger.py": 1,
    "ops/loop/lane_status_landdue.py": 1,
    "ops/rc_transactional_deploy.py": 1,
    "scripts/build_spell_cast_rates.py": 1,
    "scripts/cache_ddragon_assets.py": 1,
    "scripts/discover_champion_codes.py": 3,
    "scripts/fetch_cdragon_tft.py": 2,
    "tft/cv/profile.py": 10,
    "tft/sources/tft_log.py": 1,
    "tft/tft_roll_odds.py": 1,
    "tools/backup_irreplaceable.py": 2,
    "tools/champion_loadout_invariants.py": 1,
    "tools/daemon_slayer_abilities_extract.py": 1,
    "tools/daemon_slayer_extract.py": 2,
    "tools/ddragon_mirror_refresh.py": 2,
    "tools/gated_g412_capgap_chip.py": 1,
    "tools/gated_g416_counter_chips.py": 1,
    "tools/gated_g417_onhit_render.py": 1,
    "tools/gated_g419_cache_freeze.py": 1,
    "tools/perf/release_qa.py": 1,
    "tools/progress_watch.py": 1,
    "tools/slot_bucket_audit.py": 1,
    "tools/tft_cv_accuracy.py": 1,
    "tools/upstream_drift_check.py": 3,
    "vision_server/_inference.py": 1,
}


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39", "--no-fix",
         "--no-cache", "--output-format", "json", "--select", _RULE, *args],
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


def _prod_findings() -> list[tuple[str, int, int]]:
    """(file, 1-based row, 0-based column) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"], d["location"]["column"] - 1))
    return sorted(out)


def _raise_and_test(rel: str, row: int, col: int) -> tuple[ast.Raise, ast.expr]:
    """The raise node at the finding position and the test of its innermost enclosing `if`."""
    tree = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))
    parent = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    found = [n for n in ast.walk(tree) if isinstance(n, ast.Raise) and (n.lineno, n.col_offset) == (row, col)]
    assert len(found) == 1, f"{rel}:{row} expected exactly one raise at the finding position, got {len(found)}"
    node = found[0]
    while node in parent and not isinstance(node, ast.If):
        node = parent[node]
    assert isinstance(node, ast.If), f"{rel}:{row} the raise is not under an if"
    return found[0], node.test


def _type_check_names(test: ast.expr) -> set[str]:
    """Callee names of the (possibly negated, possibly or/and-joined) calls an if-test is made of."""
    if isinstance(test, ast.UnaryOp):
        return _type_check_names(test.operand)
    if isinstance(test, ast.BoolOp):
        names: set[str] = set()
        for value in test.values:
            names |= _type_check_names(value)
        return names
    if isinstance(test, ast.Call):
        return {ast.unparse(test.func)}
    return {"?"}


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production TRY004 census moved: a new type check that raises ValueError is a real finding (raise "
        f"TypeError, or add a row here on purpose), a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    # s201 landing merge: re-measured on the merged tree of the seven s144 lanes
    assert sum(_CENSUS.values()) == 101
    assert len(_CENSUS) == 57


def test_every_site_is_a_non_type_error_raise_under_a_type_check():
    """Each finding raises ValueError / RuntimeError directly under an isinstance (or callable) test."""
    raised: Counter = Counter()
    checks: Counter = Counter()
    checked = 0
    for rel, row, col in _prod_findings():
        node, test = _raise_and_test(rel, row, col)
        assert isinstance(node.exc, ast.Call), f"{rel}:{row} the raise is not an exception constructor call"
        raised[ast.unparse(node.exc.func)] += 1
        names = _type_check_names(test)
        assert names <= {"isinstance", "callable"}, f"{rel}:{row} the if-test is not a type check: {names}"
        checks["callable" if "callable" in names else "isinstance"] += 1
        checked += 1
    assert checked == 101
    assert dict(raised) == {"ValueError": 97, "RuntimeError": 4}, f"the raised-type split moved: {dict(raised)}"
    assert dict(checks) == {"isinstance": 99, "callable": 2}, f"the type-check split moved: {dict(checks)}"


def test_probe_is_live():
    """The isolated run reports a ValueError under an isinstance check, not a TypeError or a non-type test."""
    nl = chr(10)
    plain = nl.join(("def f(x):", "    if not isinstance(x, int):", "        raise ValueError('bad')", ""))
    assert [d["code"] for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=plain)] == ["TRY004"]
    typed = plain.replace("ValueError", "TypeError")
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=typed) == []
    value = nl.join(("def f(x):", "    if x < 0:", "        raise ValueError('bad')", ""))
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=value) == []
