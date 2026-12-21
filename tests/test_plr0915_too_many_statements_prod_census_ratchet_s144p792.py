"""S144-P-792 - ruff PLR0915 (too many statements) is pinned as an exact production census.

Measured 2026-11-12 with ``ruff --isolated --target-version py39 --select PLR0915`` over every tracked ``.py`` that
is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite:
277 findings in 212 files (re-pinned at the s180 repo landing), and the rule had no ratchet (its siblings PLR0911 returns, PLR0913 and PLR0917
parameters were pinned in S144-P-790, S144-P-788 and S144-P-787). Every finding is a ``def`` whose body ruff counts
at more than 50 statements (the default ``max-statements``). The shapes, read from the AST:

- ruff's statement count is its own pylint-style tally (a compound statement and each of its ``elif`` / ``else`` /
  ``except`` clauses add to it, a nested ``def`` counts with its body), and it does not reduce to a plain count of
  ``ast.stmt`` nodes. The test therefore pins ruff's number per finding from its own message (the size histogram)
  and cross-checks it against the AST with a loose bound: the function holds between 0.75 and 1.5 times that many
  ``ast.stmt`` nodes, measured at 0.84 to 1.34 times over all 277.
- 240 are module-level functions, 35 are methods of a class and 2 are ``async`` methods; no module-level
  ``async def`` is flagged.
- 51 to 729 statements; 99 sites sit between 51 and 59, the largest function holds 729
  (``_build_threatrange_registry`` in ``agents/daemon_slayer/threatrange.py``) and 13 hold 200 or more (seven are
  Daemon Slayer ``_build_*_registry`` table builders, the others ``compute_dps`` / ``compute_burst_damage`` /
  ``compute_ehp``, a ``main``, ``run_once`` and the ``execute_command`` dispatcher).
- 45 of the 277 are a function named ``main``.
- 12 findings are in frozen or packaged-app modules (``ops/launcher/``, ``ops/rc_dev_runtime.py``,
  ``ops/rc_supervisor.py``, ``main.py``, ``core/log_setup.py`` and the frozen ``app/`` modules), so a tree-wide pass
  would reach them; the sites are counted, not rewritten.

The idiom is a registry / data-table builder, or a CLI ``main`` that parses, loads, computes and prints in a straight
line. Splitting them means inventing helper boundaries and threading local state through arguments
(which would add PLR0913 findings), so the sites are counted, not rewritten.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row. A NEW over-long function is a new finding: split it, or add
  a row here on purpose.
- ``test_every_finding_is_a_long_def_and_shape_split_holds`` reads the AST at each finding position and pins the
  function / method / async split, the per-size histogram and the loose AST bound.

Test code is not pinned. The run uses NO config (``--isolated``).

Re-pinned at the s197 true-audit landing to the merged tree: 274 findings in 211 files (counts quoted above are
earlier measurements; the pinned constants below are authoritative).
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

_RULES = "PLR0915"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")
_RESERVED = ("ops/launcher/", "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/", "lcu/lcu_client.py",
             "main.py", "core/log_setup.py", "core/moon_proxy.py", "core/game_snapshot.py")

# repo-relative file -> exact production finding count.
_CENSUS = {
    'agents/_supervisor_ephemeral.py': 1,
    'agents/_supervisor_http.py': 1,
    'agents/agent2_backend/migration_rewind.py': 1,
    'agents/agent4_coach_mentor/analyzer.py': 1,
    'agents/agent4_coach_mentor/ui_applier.py': 1,
    'agents/daemon_slayer/_per_spell_cc.py': 1,
    'agents/daemon_slayer/_rank_mage.py': 1,
    'agents/daemon_slayer/abilities.py': 1,
    'agents/daemon_slayer/ability_dps.py': 1,
    'agents/daemon_slayer/ability_hps.py': 1,
    'agents/daemon_slayer/allyamp.py': 1,
    'agents/daemon_slayer/antitank.py': 1,
    'agents/daemon_slayer/beam.py': 1,
    'agents/daemon_slayer/burst.py': 2,
    'agents/daemon_slayer/cc_output.py': 1,
    'agents/daemon_slayer/cli.py': 1,
    'agents/daemon_slayer/combo.py': 1,
    'agents/daemon_slayer/dps.py': 1,
    'agents/daemon_slayer/ehp.py': 2,
    'agents/daemon_slayer/engine.py': 1,
    'agents/daemon_slayer/extendedduel.py': 1,
    'agents/daemon_slayer/fight_report.py': 1,
    'agents/daemon_slayer/hps.py': 2,
    'agents/daemon_slayer/hybrid.py': 1,
    'agents/daemon_slayer/mana_sim.py': 2,
    'agents/daemon_slayer/mobility.py': 1,
    'agents/daemon_slayer/objdamage.py': 1,
    'agents/daemon_slayer/onhit_dps.py': 1,
    'agents/daemon_slayer/rank.py': 1,
    'agents/daemon_slayer/recharge_ledger.py': 1,
    'agents/daemon_slayer/scaling.py': 1,
    'agents/daemon_slayer/server.py': 4,
    'agents/daemon_slayer/sustain.py': 1,
    'agents/daemon_slayer/threatrange.py': 1,
    'agents/daemon_slayer/waveclear.py': 1,
    'agents/daemon_slayer/zonecontrol.py': 1,
    'agents/supervisor.py': 1,
    'app/_game_lifecycle.py': 3,
    'coach_integration/_coach.py': 3,
    'coach_integration/_sr_prompt.py': 1,
    'coach_integration/archetype_dispatch.py': 1,
    'coaches/adaptation_hint_champion.py': 2,
    'coaches/adaptation_hint_cli.py': 1,
    'coaches/adaptation_hint_digest.py': 1,
    'coaches/adaptation_hint_session.py': 1,
    'coaches/aram_coach.py': 1,
    'coaches/aram_team_analyzer.py': 1,
    'coaches/arena_coach.py': 1,
    'coaches/brawl_coach.py': 1,
    'coaches/champ_select_coach.py': 1,
    'core/build_order.py': 1,
    'core/build_planner/planner.py': 1,
    'core/build_planner/replan.py': 1,
    'core/comp_coverage.py': 1,
    'core/cost_tracker.py': 1,
    'core/daemon_slayer_client.py': 1,
    'core/daemon_slayer_resolver.py': 1,
    'core/ds_calibration_agreement.py': 1,
    'core/duration_winrate.py': 1,
    'core/highlight_reel.py': 1,
    'core/item_wpa.py': 1,
    'core/log_setup.py': 1,
    'core/minimap_identity.py': 1,
    'core/obs_recorder.py': 1,
    'core/op_score_curve.py': 1,
    'core/patch_impact.py': 1,
    'core/perf_curve.py': 1,
    'core/player_gpi.py': 1,
    'core/post_game_score.py': 1,
    'core/rank_tier_source.py': 1,
    'core/replay_history.py': 1,
    'core/rofl_archive.py': 1,
    'core/rofl_stats_backfill.py': 1,
    'core/rune_wpa.py': 1,
    'core/session_hygiene.py': 1,
    'core/skill_wpa.py': 1,
    'core/sr_aram_worker.py': 1,
    'core/summoner_spell_wpa.py': 1,
    'core/tft_worker.py': 1,
    'core/vision_routing.py': 1,
    'core/zoi_influence.py': 1,
    'dashboard/_deterministic_coaching.py': 4,
    'dashboard/_liveclient.py': 1,
    'dashboard/_state_builder.py': 1,
    'dashboard/builders_home.py': 1,
    'dashboard/builders_last_match.py': 2,
    'dashboard/builders_lcu_enrich.py': 2,
    'dashboard/routes_build_plan.py': 1,
    'dashboard/routes_ds_combo.py': 1,
    'dashboard/routes_ds_knobs.py': 1,
    'dashboard/routes_ds_statcheck.py': 1,
    'dashboard/routes_events.py': 1,
    'dashboard/routes_loop_monitor.py': 1,
    'dashboard/routes_post_game_wpa.py': 1,
    'dashboard/routes_sr_user_builds.py': 1,
    'dashboard/routes_state.py': 3,
    'docs/_overlap/tally_overlap.py': 2,
    'docs/_rescore/aggregation_sweep.py': 2,
    'docs/_rescore/band_recompute.py': 1,
    'docs/_rescore/tally.py': 2,
    'docs/_rsc_score/calibrate.py': 2,
    'docs/_rsc_score/calibrate_rep.py': 2,
    'docs/_rsc_score/tally_ab.py': 1,
    'docs/_rsc_score/tally_cal.py': 2,
    'game_reader/snapshot_normalizer.py': 2,
    'lcu/lcu_postgame_collector.py': 1,
    'lcu/lcu_rune_writer.py': 1,
    'lcu/snapshot_shape.py': 1,
    'lib/http/client.py': 1,
    'lib/rewind_live_writer.py': 1,
    'main.py': 1,
    'ops/audit/lolmath_ds_sweep/g7_comp_harness.py': 1,
    'ops/audit/p0_inventory.py': 1,
    'ops/launcher/service_host.py': 1,
    'ops/launcher/updater.py': 3,
    'ops/loop/drain_waves_2_3.py': 1,
    'ops/loop/executor.py': 1,
    'ops/loop/inbox_tick.py': 1,
    'ops/loop/loop_controller.py': 1,
    'ops/loop/queue_loop.py': 2,
    'ops/loop/repo_review.py': 1,
    'ops/migrate/e_move_helpers.py': 1,
    'ops/rc_dev_runtime.py': 1,
    'ops/rc_self_monitor.py': 3,
    'ops/rc_supervisor.py': 2,
    'ops/rc_transactional_deploy.py': 1,
    'performance_tracker.py': 2,
    'scripts/build_carry_benchmarks.py': 1,
    'scripts/data_pipeline.py': 1,
    'scripts/discover_champion_codes.py': 1,
    'scripts/repair_tft_match_rows.py': 1,
    'scripts/rewind_catchup.py': 1,
    'scripts/rewind_scraper.py': 1,
    'scripts/team_planner_sync.py': 1,
    'tft/assets/icon_cache.py': 1,
    'tft/cv/ocr_fields.py': 1,
    'tft/cv/profile.py': 1,
    'tft/engine/comps.py': 1,
    'tft/rounds/ground_truth.py': 1,
    'tft/tft_coach_engine.py': 2,
    'tft/tft_live_analysis.py': 1,
    'tft/tft_state_reader.py': 1,
    'tools/aram_shadow_report.py': 1,
    'tools/backfill_home_items_from_rewind.py': 1,
    'tools/backfill_match_ingest_misattribution.py': 1,
    'tools/bootstrap_env_check.py': 1,
    'tools/build_portable.py': 1,
    'tools/build_rank_baselines.py': 1,
    'tools/build_third_party_notices.py': 2,
    'tools/champion_loadout_cleanup_pollution_item213.py': 1,
    'tools/champion_loadout_sweep_item_s8.py': 1,
    'tools/ci_watchdog.py': 1,
    'tools/console_flash_detector.py': 1,
    'tools/daemon_slayer_cdragon_ratio_extract.py': 1,
    'tools/daemon_slayer_extract.py': 3,
    'tools/daemon_slayer_wiki_ability_extract.py': 1,
    'tools/daemon_slayer_wiki_stats_extract.py': 2,
    'tools/ddragon_mirror_refresh.py': 1,
    'tools/dev_cli.py': 1,
    'tools/ds_allyamp_build.py': 1,
    'tools/ds_antitank_build.py': 1,
    'tools/ds_cc_output_build.py': 1,
    'tools/ds_extendedduel_build.py': 1,
    'tools/ds_mobility_build.py': 1,
    'tools/ds_objdamage_build.py': 1,
    'tools/ds_sustain_build.py': 1,
    'tools/ds_threatrange_build.py': 1,
    'tools/ds_zonecontrol_build.py': 1,
    'tools/gated_g101_cs_cards.py': 1,
    'tools/gated_g103_cc_pressure.py': 1,
    'tools/gated_g237_lband_shadow.py': 1,
    'tools/gated_g241_ocr_native.py': 1,
    'tools/gated_g246_killer_readers.py': 1,
    'tools/gated_g311_cc_blended_chip.py': 1,
    'tools/gated_g313_mayhem_aug.py': 1,
    'tools/gated_g418_jhin_lethality.py': 1,
    'tools/gated_lx02_payload_check.py': 1,
    'tools/gated_lx06_events_check.py': 3,
    'tools/gated_lx09_mark_check.py': 1,
    'tools/gated_lx11_minimap_check.py': 1,
    'tools/gated_tft_qa_summary.py': 1,
    'tools/gated_y01_chain_report.py': 1,
    'tools/inbox_responder_procs.py': 1,
    'tools/inbox_responder_runner.py': 3,
    'tools/ladder_role_scout.py': 1,
    'tools/landing_sampler.py': 1,
    'tools/lcu_agent.py': 1,
    'tools/md_guard_selector.py': 3,
    'tools/mine_event_patterns.py': 1,
    'tools/outbound_reciprocity_check.py': 1,
    'tools/overlay_legibility_preview.py': 2,
    'tools/progress_watch.py': 1,
    'tools/rc_facts.py': 3,
    'tools/regen_arena_laning_table.py': 1,
    'tools/regen_ranged_marksman_builds_item213.py': 1,
    'tools/repair_mojibake.py': 1,
    'tools/rofl_archiver.py': 1,
    'tools/run_packaged_smoke.py': 1,
    'tools/run_phase2_perf.py': 2,
    'tools/shadow_archive_split.py': 1,
    'tools/sibling_name_sweep.py': 3,
    'tools/stop_claim_gate.py': 12,
    'tools/strip_em_dashes.py': 1,
    'tools/strip_smart_quotes.py': 1,
    'tools/tft_cv_accuracy.py': 1,
    'tools/timeline_ingest.py': 1,
    'tools/upstream_drift_check.py': 1,
    'tools/vision_atlas_validate.py': 1,
    'vision_server/_http.py': 1,
    'vision_server/_inference.py': 1,
}

# number of statements (ruff's own count) -> number of findings.
# s185 C45a: tools/run_packaged_smoke.py check_launcher_from_unpacked 70 -> 68 (WA9 file checks moved to a helper).
# s185 C49: tools/build_portable.py build 100 -> 97 (the copy loops moved to _write_bundle_files).
# s185 C48 (re-derived at the C8b merge): ops/rc_supervisor.py _Phase3Watcher.check 52 -> 54 (task-route-off branch).
# s144 S144-P-1109: lane/repo 5c42a9201f (S144-P-1106) dropped the dead overlay status-bar reads from
# coaches/aram_coach.py, so Coach._run_coach 144 -> 133.
# s144 S144-Q-543: Coach._run_coach 133 -> 132 (the write result is tested where it is made).
# s144 S144-P-1262: ops/loop/loop_controller.py main 88 -> 89 (the vetted slot width is read once into `lanes`).
# S144-R-99: tft/tft_coach_engine.py (the level clamp moved out of _parse_response, the round sanitiser removed): 85 -> 54.
# S144-R-94: tft/tft_coach_engine.py _build_prompt 185 -> 180 (the roll-odds block moved to _roll_odds_lines).
# s144 S144-Q-544: aram / arena coach _run_coach 132 -> 133, 97 -> 98 (the stamp waits for the write).
# S144-R-240: tools/ladder_role_scout.py main 87 -> 89 (an empty ladder leaves the stored list alone).
# S144-R-239: tools/build_rank_baselines.py main 69 -> 73 (the sample day and the patches of each cohort).
# S144-Q-547: tools/mine_event_patterns.py main 59 -> 61 (a corpus with no usable game leaves the stored rates alone).
# S144-Q-548: tools/build_rank_baselines.py main 73 -> 71 (two helpers took the match-list loop and the skip rule).
# S144-Q-551: tools/ladder_role_scout.py main 89 -> 94 (a thin run leaves a larger stored list alone).
# S144-P-1363: agents/supervisor.py Supervisor._file_post_game_summary 52 -> 47, under the limit.
# S144-P-1378: the --log-file open moved to core.jsonl_append.open_log_sink; three
# tools/ main() lost two statements each (ladder_role_scout, timeline_ingest, build_rank_baselines).
# s201 landing merge: re-measured on the merged tree of the seven s144 lanes
# s202 C9: ops/rc_supervisor.py _Phase3Watcher.check 54 -> 61 (a held kill is reported, not run).
# RM-2249: agents/supervisor.py Supervisor._auto_analyze_after_idle 56 -> 69 (the run keeps a queue row);
#   agents/_supervisor_ephemeral.py spawn_ephemeral_llm 82 -> 80 (the time limit moved to _spawn_timeout).
_SIZES = {
    51: 15, 52: 8, 53: 16, 54: 10, 55: 9, 56: 8, 57: 9, 58: 12, 59: 8, 60: 6, 61: 5, 62: 7, 63: 10, 64: 10, 65: 5,
    66: 5, 67: 3, 68: 6, 69: 5, 70: 5, 71: 4, 72: 1, 73: 8, 74: 1, 75: 1, 76: 2, 77: 2, 78: 2, 79: 2, 80: 3, 81: 3,
    82: 2, 83: 3, 85: 1, 87: 5, 89: 3, 92: 2, 93: 3, 94: 1, 95: 2, 96: 1, 97: 4, 98: 2, 99: 3, 100: 2, 102: 2, 103: 2,
    107: 3, 110: 2, 111: 1, 116: 2, 120: 1, 123: 1, 126: 1, 127: 1, 129: 2, 131: 2, 133: 2, 135: 3, 139: 1, 155: 1,
    162: 1, 170: 1, 180: 1, 182: 1, 189: 1, 193: 1, 209: 1, 231: 1, 258: 1, 262: 1, 275: 1, 287: 1, 289: 1, 294: 1,
    319: 1, 342: 1, 347: 1, 380: 1, 729: 1,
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
    parents = {id(c): p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
    hits = [n for n in ast.walk(tree) if isinstance(n, _FUNCS) and n.lineno == row]
    assert len(hits) == 1, f"no single def at line {row}"
    func = hits[0]
    assert func.col_offset + len("async def " if isinstance(func, ast.AsyncFunctionDef) else "def ") == col, (
        f"finding at {row}:{col} is not the name of the def at that line"
    )
    return func, isinstance(parents.get(id(func)), ast.ClassDef)


def _stmt_nodes(func: ast.AST) -> int:
    """Every ``ast.stmt`` node under the body of ``func``, nested defs included."""
    return sum(isinstance(n, ast.stmt) for stmt in func.body for n in ast.walk(stmt))


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _, _, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production PLR0915 census moved: a new over-long function is a real finding "
        "(split it, or add a row here on purpose), "
        f"a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    # s144 S144-Q-430: +1 tools/stop_claim_gate.py `_func_calls` (51), and lane
    # growth moved `_memo_has_bypass` 52 -> 54 and `_placed_reading` 95 -> 107; on purpose.
    # s144 S144-Q-465: `_placed_reading` 107 -> 108 (the child-piece mark); on purpose.
    # s144 S144-Q-542: CoachIntegration._write_fields 64 -> 65 (a lost write drops the signature); on purpose.
    # s144 S144-Q-473: +1 tools/stop_claim_gate.py `_has_bypass_walk` (56),
    # and `_placed_reading` 108 -> 120 (the group reading); on purpose.
    assert sum(_CENSUS.values()) == 271
    assert len(_CENSUS) == 210
    assert sum(_SIZES.values()) == 271


def test_every_finding_is_a_long_def_and_shape_split_holds():
    trees: dict[str, ast.Module] = {}
    kinds: Counter = Counter()
    sizes: Counter = Counter()
    mains = 0
    positions = set()
    for rel, row, col, message in _prod_findings():
        if rel not in trees:
            trees[rel] = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))
        func, in_class = _def_at(trees[rel], row, col)
        match = re.fullmatch(r"Too many statements \((\d+) > 50\)", message)
        assert match, message
        counted = int(match.group(1))
        nodes = _stmt_nodes(func)
        assert 0.75 * counted <= nodes <= 1.5 * counted, (
            f"{rel}:{row} ruff counts {counted} statements but the AST holds {nodes} statement nodes"
        )
        kind = ("async " if isinstance(func, ast.AsyncFunctionDef) else "") + ("method" if in_class else "function")
        kinds[kind] += 1
        mains += func.name == "main"
        sizes[counted] += 1
        positions.add((rel, row, col))
    assert kinds == {"function": 235, "method": 34, "async method": 2}
    assert dict(sizes) == _SIZES
    assert len(positions) == 271
    assert mains == 45
    assert sum(1 for n in sizes.elements() if n < 60) == 95
    assert sum(1 for n in sizes.elements() if n >= 200) == 13
    assert sum(n for rel, n in _CENSUS.items() if rel.startswith(_RESERVED)) == 12


def test_probe_is_live():
    nl = chr(10)
    many = nl.join(f"    x{i} = {i}" for i in range(51))
    bad = nl.join(("def f():", many, ""))
    found = [d["code"] for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=bad)]
    assert found == ["PLR0915"]
    # 39 assignments + the nested def (1 + 9 body statements) + the return = exactly 50, which is not over the limit.
    few = nl.join(f"    x{i} = {i}" for i in range(39))
    nested = nl.join(("def g():", few, "    def inner():", nl.join(f"        y{i} = {i}" for i in range(9)),
                      "    return inner", ""))
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=nested) == []
