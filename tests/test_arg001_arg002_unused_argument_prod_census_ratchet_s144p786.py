"""S144-P-786 - ruff ARG001 / ARG002 (an unused function or method argument) are pinned as an exact production census.

Measured 2026-11-12 with ``ruff --isolated --target-version py39 --select ARG001,ARG002`` over every tracked ``.py``
that is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite:
181 findings in 88 files (148 ARG001 on functions, 33 ARG002 on methods; re-pinned at the s180 repo landing), and neither rule had a ratchet (ARG003,
ARG004 and ARG005 do). Every finding is the name of one parameter of a ``def`` that never reads it (underscore names
are exempt by ruff's default, so none of these is). The shapes, read from the AST:

- 135 are required positional parameters, 26 are positional parameters with a default, 13 are keyword-only and 7 are
  ``*args`` / ``**kwargs``; all 181 sit in a synchronous ``def``, none in an ``async def``.
- 7 findings are in frozen or packaged-app modules (``app/_game_lifecycle.py``, ``app/_overlay_manager.py``,
  ``ops/rc_dev_runtime.py``, ``ops/rc_supervisor.py`` and two files under ``ops/launcher/``), so a tree-wide pass
  would reach them; the sites are counted, not rewritten.

The idiom is a callback, hook, override or registry-dispatch signature that a caller fixes (a handler table, a
``super()`` override, a monkeypatch seam, a stable keyword a caller passes by name). Dropping the parameter breaks
every call site, so the sites are counted, not rewritten.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row. A NEW unused production argument is a new finding: use it,
  prefix it with an underscore when the signature is fixed by a caller, or add a row here on purpose.
- ``test_every_finding_is_an_unused_parameter_and_shape_split_holds`` reads the AST at each finding position and
  pins the parameter-kind split, so a site cannot change kind under a count that happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``).
"""
from __future__ import annotations

import ast
import importlib.util
import json
import re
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

_RULES = "ARG001,ARG002"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    'agents/agent7_context/warm_session.py': 3,
    'agents/daemon_slayer/_passive_flat_mitigation_overrides.py': 1,
    'agents/daemon_slayer/ability_dps.py': 2,
    'agents/daemon_slayer/augment_formula_eval.py': 3,
    'agents/daemon_slayer/burst.py': 1,
    'agents/daemon_slayer/ehp.py': 1,
    'agents/daemon_slayer/engine.py': 1,
    'agents/daemon_slayer/mode_variants.py': 1,
    'agents/daemon_slayer/rank.py': 1,
    'agents/daemon_slayer/rune_procs.py': 6,
    'agents/daemon_slayer/self_shred.py': 3,
    'app/_game_lifecycle.py': 1,
    'app/_overlay_manager.py': 1,
    'coach_integration/_profiles.py': 5,
    'coaches/_arena_item_advisor.py': 2,
    'coaches/experimental_builder.py': 1,
    'composition_advisor.py': 5,
    'core/aftergame_summary.py': 4,
    'core/aram_comp_verdict.py': 1,
    'core/archetype_mismatch.py': 1,
    'core/build_order_precompute.py': 1,
    'core/build_planner/replan.py': 1,
    'core/cc_blended_ehp_context.py': 2,
    'core/cc_conditional_impact_context.py': 3,
    'core/champion_movespeed.py': 1,
    'core/decision_detector.py': 4,
    'core/defensive_picks.py': 2,
    'core/district_fusion.py': 3,
    'core/enemy_cc_threat_context.py': 2,
    'core/laning_scenario_precompute.py': 2,
    'core/live_event_deriver.py': 1,
    'core/moment_marks.py': 1,
    'core/post_game_score.py': 2,
    'core/resource_manager.py': 1,
    'core/ward_producer.py': 1,
    'core/zoi_influence.py': 1,
    'dashboard/_champ_select_deterministic.py': 1,
    'dashboard/_deterministic_coaching.py': 1,
    'dashboard/builders_last_match.py': 2,
    'dashboard/routes_build_plan.py': 1,
    'dashboard/routes_loop_monitor.py': 1,
    'dashboard/routes_team_context.py': 1,
    'dashboard/routes_vision_calibrator.py': 6,
    'docs/_rescore/tally.py': 1,
    'game_reader/snapshot_normalizer.py': 6,
    'item_advisor.py': 4,
    'lcu/lcu_postgame_collector.py': 1,
    'lcu/lcu_rune_writer.py': 2,
    'lcu/snapshot_shape.py': 1,
    'mc/server.py': 1,
    'ops/audit/ds_perm_swarm/win_anchor.py': 1,
    'ops/launcher/update_cycle.py': 1,
    'ops/launcher/updater.py': 1,
    'ops/loop/executor.py': 2,
    'ops/loop/inbox_tick.py': 1,
    'ops/rc_dev_runtime.py': 1,
    'ops/rc_supervisor.py': 2,
    'ops/rc_transactional_deploy.py': 1,
    'performance_tracker.py': 4,
    'role_profiles.py': 2,
    'scripts/data_pipeline.py': 1,
    'scripts/discover_champion_codes.py': 6,
    'scripts/patch_champion.py': 3,
    'scripts/postmortem_analyze.py': 2,
    'scripts/team_planner_sync.py': 6,
    'tft/setdata_infer.py': 1,
    'tft/tft_final_board.py': 1,
    'tft/tft_vision_reader.py': 1,
    'tools/champion_loadout_invariants.py': 1,
    'tools/daemon_slayer_abilities_extract.py': 1,
    'tools/daemon_slayer_cdragon_ratio_extract.py': 3,
    'tools/daemon_slayer_cdragon_spell_extract.py': 2,
    'tools/ds_patch_diff.py': 1,
    'tools/gated_g419_cache_freeze.py': 1,
    'tools/gated_g426_pgr_edge.py': 1,
    'tools/hz_mismatch_diagnose.py': 1,
    'tools/inbox_responder.py': 1,
    'tools/inbox_responder_export.py': 1,
    'tools/inbox_responder_runner.py': 2,
    'tools/live_write_tracer.py': 4,
    'tools/logger_leak_census.py': 1,
    'tools/phase_watcher.py': 2,
    'tools/replay_pickban_validate.py': 1,
    'tools/replay_session.py': 2,
    'tools/repo_insights.py': 2,
    'tools/sibling_sweep_ci.py': 1,
    'tools/upstream_drift_check.py': 1,
    'vision_server/_pool.py': 1,
}

_FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39", "--no-fix",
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


def _prod_findings() -> list[tuple[str, int, int, str]]:
    """(file, 1-based row, 0-based column, message) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"], d["location"]["column"] - 1, d["message"]))
    return sorted(out)


def _arg_at(tree: ast.Module, row: int, col: int) -> tuple[ast.arg, ast.AST, str]:
    """The single parameter node at (row, col), the ``def`` that owns it and its kind."""
    hits = [n for n in ast.walk(tree) if isinstance(n, ast.arg) and n.lineno == row and n.col_offset == col]
    assert len(hits) == 1, f"no single parameter at {row}:{col}"
    arg = hits[0]
    owners = [
        n for n in ast.walk(tree)
        if isinstance(n, _FUNCS)
        and any(arg is a for a in (*n.args.posonlyargs, *n.args.args, *n.args.kwonlyargs, n.args.vararg, n.args.kwarg))
    ]
    assert len(owners) == 1, f"parameter at {row}:{col} does not belong to one def (a lambda is ARG005's)"
    func = owners[0]
    a = func.args
    if arg is a.vararg or arg is a.kwarg:
        return arg, func, "star"
    if arg in a.kwonlyargs:
        return arg, func, "kwonly"
    positional = [*a.posonlyargs, *a.args]
    index = next(i for i, p in enumerate(positional) if p is arg)
    return arg, func, "pos_default" if index >= len(positional) - len(a.defaults) else "pos_required"


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _, _, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production ARG001 / ARG002 census moved: a new unused argument is a real finding "
        "(use it, underscore it when a caller fixes the signature, or add a row here on purpose), "
        f"a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    # s201 landing merge: re-measured on the merged tree of the seven s144 lanes
    assert sum(_CENSUS.values()) == 168
    assert len(_CENSUS) == 88


def test_every_finding_is_an_unused_parameter_and_shape_split_holds():
    """Each finding is a parameter its sync ``def`` never reads; the rule / kind split and the frozen count hold."""
    trees: dict[str, ast.Module] = {}
    kinds: Counter = Counter()
    rules: Counter = Counter()
    positions = set()
    for rel, row, col, message in _prod_findings():
        if rel not in trees:
            trees[rel] = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))
        arg, func, kind = _arg_at(trees[rel], row, col)
        assert isinstance(func, ast.FunctionDef), f"{rel}:{row} is in an async def"
        match = re.fullmatch(r"Unused (function|method) argument: `(\w+)`", message)
        assert match, message
        assert match.group(2) == arg.arg, f"{rel}:{row} message names {match.group(2)}, node is {arg.arg}"
        assert not arg.arg.startswith("_"), f"{rel}:{row} underscore name {arg.arg}"
        reads = [
            n for n in ast.walk(func)
            if isinstance(n, ast.Name) and n.id == arg.arg and isinstance(n.ctx, (ast.Load, ast.Del))
        ]
        assert not reads, f"{rel}:{row} parameter {arg.arg} is read in its own def"
        kinds[kind] += 1
        rules[match.group(1)] += 1
        positions.add((rel, row, col))
    assert rules == {"function": 141, "method": 27}
    assert kinds == {"pos_required": 128, "pos_default": 26, "kwonly": 13, "star": 1}
    assert len(positions) == 168
    reserved = (
        "app/", "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "ops/launcher/", "lcu/lcu_client.py",
        "main.py", "core/log_setup.py", "core/moon_proxy.py", "core/game_snapshot.py",
    )
    assert sum(n for rel, n in _CENSUS.items() if rel.startswith(reserved)) == 7


def test_probe_is_live():
    """The isolated run reports a function and a method argument that is never read, and nothing once each is read."""
    nl = chr(10)
    bad = nl.join(("def f(a, b):", "    return a", "", "class C:", "    def m(self, x):", "        return 1", ""))
    found = sorted(d["code"] for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=bad))
    assert found == ["ARG001", "ARG002"]
    good = nl.join(("def f(a, _b):", "    return a", "", "class C:", "    def m(self, x):", "        return x", ""))
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=good) == []
