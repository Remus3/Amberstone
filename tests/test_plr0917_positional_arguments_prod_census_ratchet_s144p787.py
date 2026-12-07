"""S144-P-787 - ruff PLR0917 (too many positional arguments) is pinned as an exact production census.

Measured 2026-11-12 with ``ruff --isolated --target-version py39 --select PLR0917`` over every tracked ``.py`` that
is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite:
208 findings in 134 files (re-pinned at the s180 repo landing), and the rule had no ratchet. Every finding is a ``def`` with more than five positional
parameters (the default ``max-positional-args``). The shapes, read from the AST:

- ruff counts positional-or-keyword plus positional-only parameters and leaves out ``self`` / ``cls`` of a method
  (a ``@staticmethod`` keeps all of them); the test recomputes that count per finding and compares it with the
  number in ruff's own message, so the count cannot drift from what ruff reports.
- 184 are module-level functions and 24 are methods; none is an ``async def``.
- 143 have at least one defaulted parameter and 65 have none. The largest signature has 63 positional parameters.
- 2 findings are in frozen or packaged-app modules (``ops/launcher/updater.py`` and ``ops/rc_dev_runtime.py``), so a
  tree-wide pass would reach them; the sites are counted, not rewritten.

The idiom is a signature that a caller or a base class fixes: the Daemon Slayer scorer and engine entry points that
their call sites fill positionally, the stdlib ``redirect_request`` handler overrides (six positional parameters by
contract), the ``tools/gated_*`` grade and report helpers, and a few ``__init__`` methods. Making the tail
keyword-only changes every call site that passes it by position, so the sites are counted, not rewritten.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row. A NEW wide positional signature is a new finding: make the
  tail keyword-only, or add a row here on purpose.
- ``test_every_finding_is_a_wide_def_and_shape_split_holds`` reads the AST at each finding position and pins the
  function / method split, the default split and the per-size histogram.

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

_RULES = "PLR0917"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")
_RESERVED = ("ops/launcher/", "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/", "lcu/lcu_client.py",
             "main.py", "core/log_setup.py", "core/moon_proxy.py", "core/game_snapshot.py")

# repo-relative file -> exact production finding count.
_CENSUS = {
    'agents/_supervisor_ephemeral.py': 1,
    'agents/agent1_lead/scheduler.py': 1,
    'agents/daemon_slayer/_ad_axis_ability.py': 1,
    'agents/daemon_slayer/_effects_types.py': 1,
    'agents/daemon_slayer/_rank_mage.py': 1,
    'agents/daemon_slayer/abilities.py': 1,
    'agents/daemon_slayer/ability_dps.py': 3,
    'agents/daemon_slayer/ability_hps.py': 4,
    'agents/daemon_slayer/antitank.py': 1,
    'agents/daemon_slayer/augments.py': 1,
    'agents/daemon_slayer/beam.py': 1,
    'agents/daemon_slayer/burst.py': 3,
    'agents/daemon_slayer/combo.py': 1,
    'agents/daemon_slayer/dps.py': 8,
    'agents/daemon_slayer/dps_sweep.py': 2,
    'agents/daemon_slayer/ehp.py': 6,
    'agents/daemon_slayer/engine.py': 1,
    'agents/daemon_slayer/fight_report.py': 1,
    'agents/daemon_slayer/focus_board.py': 2,
    'agents/daemon_slayer/hps.py': 3,
    'agents/daemon_slayer/hybrid.py': 4,
    'agents/daemon_slayer/mana_sim.py': 1,
    'agents/daemon_slayer/matchup.py': 4,
    'agents/daemon_slayer/onhit_dps.py': 2,
    'agents/daemon_slayer/rank.py': 2,
    'agents/daemon_slayer/recharge_ledger.py': 1,
    'agents/daemon_slayer/rune_procs.py': 1,
    'agents/daemon_slayer/scenario_matrix.py': 3,
    'agents/daemon_slayer/self_shred.py': 1,
    'agents/daemon_slayer/spike_markers.py': 1,
    'coaches/rune_pages.py': 1,
    'coaches/sr_draft_profile.py': 1,
    'composition_advisor.py': 3,
    'core/aram_comp_verdict.py': 2,
    'core/build_order.py': 1,
    'core/build_planner/fed_threat.py': 2,
    'core/config_validator.py': 1,
    'core/damage_mix.py': 2,
    'core/defensive_picks.py': 1,
    'core/ds_calibration.py': 1,
    'core/focus_board_live.py': 1,
    'core/laning_scenario_precompute.py': 7,
    'core/lcu_pool.py': 1,
    'core/live_item_tape.py': 1,
    'core/log_rotation.py': 1,
    'core/meta_crawl.py': 1,
    'core/operator_push.py': 1,
    'core/patch_impact.py': 2,
    'core/pickban_targets.py': 1,
    'core/playstyle_labels.py': 1,
    'core/precomputed_anvil_advisor.py': 1,
    'core/replay_camera.py': 1,
    'core/riot_api.py': 1,
    'core/session_hygiene.py': 2,
    'core/sgp_client.py': 1,
    'core/sr_aram_worker.py': 1,
    'core/vision_fusion.py': 1,
    'dashboard/routes_build_plan.py': 1,
    'dashboard/routes_ds_combo.py': 2,
    'dashboard/routes_ds_knobs.py': 2,
    'dashboard/routes_ds_sweep.py': 2,
    'dashboard/routes_duo_synergy.py': 1,
    'dashboard/routes_moon_sync.py': 1,
    'dashboard/routes_pickban.py': 3,
    'dashboard/routes_spike_curve.py': 1,
    'dashboard/routes_spike_markers.py': 2,
    'dashboard/routes_vision_calibrator.py': 1,
    'game_reader/mode_router.py': 1,
    'item_advisor.py': 1,
    'lcu/lcu_postgame_collector.py': 1,
    'lcu/lcu_rune_writer.py': 1,
    'lib/http/client.py': 2,
    'lib/wiki_consent.py': 1,
    'ops/launcher/updater.py': 1,
    'ops/loop/drain_waves_2_3.py': 1,
    'ops/loop/inbox_tick.py': 1,
    'ops/loop/lane_run_ledger.py': 1,
    'ops/loop/loop_controller.py': 1,
    'ops/loop/repo_review.py': 1,
    'ops/rc_dev_runtime.py': 1,
    'ops/rc_incident_log.py': 1,
    'ops/rc_self_monitor.py': 1,
    'performance_tracker.py': 1,
    'scripts/discover_champion_codes.py': 1,
    'scripts/repair_tft_match_rows.py': 1,
    'scripts/team_planner_sync.py': 1,
    'tft/engine/recommend.py': 1,
    'tft/rounds/store.py': 2,
    'tft/setdata_cache.py': 1,
    'tft/tft_scouting.py': 1,
    'tft/tft_state_reader.py': 1,
    'tools/bot_merge_check.py': 1,
    'tools/daemon_slayer_extract.py': 1,
    'tools/daemon_slayer_wiki_stats_extract.py': 2,
    'tools/ds_cross_eval/probe_champion.py': 1,
    'tools/ds_matchdb_mcp_server.py': 2,
    'tools/ds_patch_diff.py': 1,
    'tools/ds_wiki_staleness_check.py': 1,
    'tools/gated_g101_cs_cards.py': 1,
    'tools/gated_g232_layout_diff.py': 1,
    'tools/gated_g236_loadout_push.py': 1,
    'tools/gated_g241_ocr_native.py': 1,
    'tools/gated_g312_aram_debounce_lag.py': 1,
    'tools/gated_g314_tower_input.py': 1,
    'tools/gated_g417_onhit_render.py': 1,
    'tools/gated_g418_jhin_lethality.py': 1,
    'tools/gated_g505_mode_mods.py': 1,
    'tools/gated_g506_debounce_lag.py': 1,
    'tools/gated_g5_focus_layout.py': 1,
    'tools/gated_lx01_draft_check.py': 1,
    'tools/gated_lx04_cast_check.py': 1,
    'tools/gated_lx05_tape_check.py': 1,
    'tools/gated_lx06_events_check.py': 1,
    'tools/gated_lx09_mark_check.py': 2,
    'tools/gated_tft_live_keys.py': 1,
    'tools/gated_tls_2999_probe.py': 2,
    'tools/hotfix_kaisa_aram_ashe_sr_item263.py': 1,
    'tools/hotfix_zaahen_loadout_item277.py': 1,
    'tools/hz_mismatch_diagnose.py': 1,
    'tools/inbox_responder_runner.py': 3,
    'tools/landing_sampler.py': 2,
    'tools/laning_verdict_information_probe.py': 2,
    'tools/moon_sync_poller.py': 2,
    'tools/overlay_legibility_preview.py': 1,
    'tools/package_portable.py': 1,
    'tools/perseus_sync.py': 1,
    'tools/ratchet_rules_union.py': 1,
    'tools/rc_facts.py': 1,
    'tools/replay_laning_verdict_validate.py': 2,
    'tools/replay_matchup_validate.py': 4,
    'tools/replay_roster_pull.py': 1,
    'tools/repo_insights.py': 1,
    'tools/screen_agent.py': 1,
    'tools/session_checklist.py': 1,
    'tools/stop_claim_gate.py': 8,
}

# number of positional parameters (ruff's own count) -> number of findings.
_SIZES = {
    6: 82, 7: 47, 8: 18, 9: 15, 10: 9, 11: 6, 12: 9, 13: 4, 14: 4, 17: 2, 18: 1, 20: 1, 21: 1, 24: 1, 27: 1,
    29: 1, 33: 1, 34: 1, 36: 1, 47: 1, 57: 2, 63: 1,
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
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"], d["location"]["column"] - 1, d["message"]))
    return sorted(out)


def _def_at(tree: ast.Module, row: int, col: int) -> tuple[ast.AST, bool]:
    """Return the one def whose name sits at row / col, and whether its parent is a class."""
    parents = {id(c): p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
    hits = [n for n in ast.walk(tree) if isinstance(n, _FUNCS) and n.lineno == row]
    assert len(hits) == 1, f"no single def at line {row}"
    func = hits[0]
    assert func.col_offset + len("async def " if isinstance(func, ast.AsyncFunctionDef) else "def ") == col, (
        f"finding at {row}:{col} is not the name of the def at that line"
    )
    return func, isinstance(parents.get(id(func)), ast.ClassDef)


def _positional_count(func: ast.AST, in_class: bool) -> int:
    count = len(func.args.posonlyargs) + len(func.args.args)
    static = any(isinstance(d, ast.Name) and d.id == "staticmethod" for d in func.decorator_list)
    return count - 1 if in_class and not static else count


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _, _, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production PLR0917 census moved: a new wide positional signature is a real finding "
        "(make the tail keyword-only, or add a row here on purpose), "
        f"a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    assert sum(_CENSUS.values()) == 209
    assert len(_CENSUS) == 135
    assert sum(_SIZES.values()) == 209


def test_every_finding_is_a_wide_def_and_shape_split_holds():
    trees: dict[str, ast.Module] = {}
    kinds: Counter = Counter()
    sizes: Counter = Counter()
    defaults: Counter = Counter()
    positions = set()
    for rel, row, col, message in _prod_findings():
        if rel not in trees:
            trees[rel] = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))
        func, in_class = _def_at(trees[rel], row, col)
        assert isinstance(func, ast.FunctionDef), f"{rel}:{row} is an async def"
        match = re.fullmatch(r"Too many positional arguments \((\d+) > 5\)", message)
        assert match, message
        counted = _positional_count(func, in_class)
        assert counted == int(match.group(1)), f"{rel}:{row} ruff says {match.group(1)}, AST says {counted}"
        kinds["method" if in_class else "function"] += 1
        sizes[counted] += 1
        defaults["has_default" if func.args.defaults else "no_default"] += 1
        positions.add((rel, row, col))
    assert kinds == {"function": 185, "method": 24}
    assert dict(sizes) == _SIZES
    assert defaults == {"has_default": 144, "no_default": 65}
    assert len(positions) == 209
    assert sum(n for rel, n in _CENSUS.items() if rel.startswith(_RESERVED)) == 2


def test_probe_is_live():
    nl = chr(10)
    bad = nl.join(("def f(a, b, c, d, e, f):", "    return a", "", "class C:",
                   "    def m(self, a, b, c, d, e, f):", "        return a", ""))
    found = sorted(d["code"] for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=bad))
    assert found == ["PLR0917", "PLR0917"]
    good = nl.join(("def f(a, b, c, d, e, *, g):", "    return a", "", "class C:",
                    "    def m(self, a, b, c, d, e):", "        return a", ""))
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=good) == []
