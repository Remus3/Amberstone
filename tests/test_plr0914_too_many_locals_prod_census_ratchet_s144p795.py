"""S144-P-795 - ruff PLR0914 (too many local variables) is pinned as an exact production census.

Measured 2026-11-12 with ``ruff --isolated --preview --target-version py39 --select PLR0914`` (the rule is
preview-only, so ``--preview`` is required) over every tracked ``.py`` that is not test code (a ``tests/`` or
``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 362 findings in 276 files, and the rule
had no ratchet (the PLR0911 / PLR0912 / PLR0913 / PLR0915 / PLR0917 / PLR1702 size family was pinned in S144-P-787 to
S144-P-794). Every finding is a ``def`` whose body binds more than 15 local names (the default ``max-locals``). The
shapes, read from the AST:

- ruff's tally is its own: it counts the names a function body binds by plain assignment (``=``, an annotated or
  augmented assignment, a walrus, a ``with ... as`` target, tuple unpacking) and does not count parameters, ``for``
  targets, ``except ... as`` names, imports or nested ``def`` names. A plain AST recount of the assigned names agrees
  with ruff on 286 of the 362 and disagrees by a few names on the rest, so the test pins ruff's number per finding from
  its own message (the size histogram) and cross-checks it against an AST recount with a loose bound: the function
  binds between 0.7 and 1.35 times that many assigned names, measured at 0.75 to 1.25 over all 362.
- 332 are module-level functions, 29 are methods of a class and 1 is an ``async`` method; no module-level ``async def``
  is flagged. 44 are a function named ``main``.
- 16 to 128 locals; 94 sites sit at 16 or 17 and 17 hold 50 or more. The largest are the Daemon Slayer calculators
  (``compute_burst_damage`` 128, ``compute_dps`` 114, ``compute_ehp`` 110).
- 8 findings are in frozen or packaged-app modules (``ops/launcher/``, ``ops/rc_dev_runtime.py``,
  ``ops/rc_supervisor.py``, ``main.py``, ``core/log_setup.py`` and the frozen ``app/`` modules) and 117 are in
  ``tools/``, so a tree-wide pass would reach them; the sites are counted, not rewritten.

The idiom is a calculator that names every intermediate term, or a CLI ``main`` that parses, loads, computes and
prints in a straight line. Fewer locals means inlining named terms (less readable) or splitting the function and
threading state through arguments (new PLR0913 findings), so the sites are counted, not rewritten.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row. A NEW function with many locals is a new finding: split it, or
  add a row here on purpose.
- ``test_every_finding_is_a_def_with_assigned_names_in_bound`` reads the AST at each finding position and pins the
  function / method / async split, the per-size histogram, the ``main`` count and the loose recount bound.

Test code is not pinned. The run uses NO config (``--isolated``).

Re-pinned at the s180 repo landing to the merged tree: 373 findings in 281 files (counts quoted above are the original measurement; the pinned constants below are authoritative).

Re-pinned at the s197 true-audit landing to the merged tree: 373 findings in 284 files (counts quoted above are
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

_RULES = "PLR0914"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")
_RESERVED = ("ops/launcher/", "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/", "lcu/lcu_client.py",
             "main.py", "core/log_setup.py", "core/moon_proxy.py", "core/game_snapshot.py")

# repo-relative file -> exact production finding count.
_CENSUS = {
    'agents/_supervisor_ephemeral.py': 1,
    'agents/_supervisor_http.py': 2,
    'agents/agent2_backend/game_ingest.py': 1,
    'agents/agent2_backend/migration_rewind.py': 1,
    'agents/agent4_coach_mentor/advisory_sweeper.py': 1,
    'agents/agent4_coach_mentor/analyzer.py': 1,
    "agents/agent4_coach_mentor/cold_streak_detector.py": 1,
    'agents/agent4_coach_mentor/insight_detector.py': 1,
    'agents/daemon_slayer/_passive_resist_overrides.py': 1,
    'agents/daemon_slayer/_rank_mage.py': 1,
    'agents/daemon_slayer/ability_dps.py': 2,
    'agents/daemon_slayer/ability_hps.py': 1,
    'agents/daemon_slayer/beam.py': 1,
    'agents/daemon_slayer/burst.py': 2,
    'agents/daemon_slayer/cc_pressure.py': 1,
    'agents/daemon_slayer/combo.py': 1,
    'agents/daemon_slayer/data_loader.py': 1,
    'agents/daemon_slayer/dps.py': 1,
    'agents/daemon_slayer/ehp.py': 2,
    'agents/daemon_slayer/engine.py': 1,
    'agents/daemon_slayer/fight_report.py': 1,
    'agents/daemon_slayer/focus_board.py': 1,
    'agents/daemon_slayer/hps.py': 2,
    'agents/daemon_slayer/hybrid.py': 2,
    'agents/daemon_slayer/mana_sim.py': 2,
    'agents/daemon_slayer/matchup.py': 1,
    'agents/daemon_slayer/onhit_dps.py': 1,
    'agents/daemon_slayer/rank.py': 1,
    'agents/daemon_slayer/recharge_ledger.py': 1,
    'agents/daemon_slayer/self_shred.py': 1,
    'agents/daemon_slayer/server.py': 14,
    'app/_game_lifecycle.py': 2,
    'coach_integration/_coach.py': 2,
    'coach_integration/_sr_prompt.py': 1,
    'coach_integration/archetype_dispatch.py': 1,
    'coach_integration/enemy_stats.py': 1,
    'coaches/adaptation_hint_champion.py': 2,
    'coaches/adaptation_hint_digest.py': 1,
    'coaches/adaptation_hint_session.py': 1,
    'coaches/aram_coach.py': 2,
    'coaches/aram_team_analyzer.py': 1,
    'coaches/arena_coach.py': 2,
    'coaches/brawl_coach.py': 2,
    'coaches/champ_pool_recommender.py': 1,
    'coaches/champ_select_coach.py': 1,
    'coaches/loadout_resolver.py': 1,
    'coaches/replay_coach.py': 1,
    'coaches/sr_draft_profile.py': 1,
    'core/aram_comp_verdict.py': 2,
    'core/aram_item_interaction.py': 1,
    'core/archetype_mismatch.py': 1,
    'core/augment_recommender.py': 1,
    'core/build_order.py': 1,
    'core/build_planner/champ_kit_data.py': 1,
    'core/build_planner/planner.py': 1,
    'core/build_planner/relax.py': 1,
    'core/build_planner/replan.py': 1,
    'core/build_planner/situational.py': 4,
    'core/comp_coverage.py': 1,
    'core/daemon_slayer_resolver.py': 1,
    'core/damage_mix.py': 1,
    'core/defensive_picks.py': 1,
    'core/det_coach_shadow.py': 1,
    'core/draft_score.py': 1,
    'core/ds_calibration_agreement.py': 1,
    'core/ds_scaling_hint.py': 1,
    'core/duration_winrate.py': 1,
    'core/enemy_aware_stats.py': 1,
    'core/highlight_reel.py': 1,
    'core/hud_settings.py': 1,
    'core/hz_build_shadow.py': 1,
    'core/hz_choice_shadow.py': 1,
    'core/item_wpa.py': 1,
    'core/laning_scenario_precompute.py': 1,
    'core/lcu_ranked.py': 1,
    'core/lead_projection.py': 1,
    'core/live_event_deriver.py': 1,
    'core/live_item_tape.py': 1,
    'core/macro_response_shadow.py': 1,
    'core/mia_reachability.py': 1,
    'core/minimap_blob_detect.py': 1,
    'core/minimap_geometry.py': 1,
    'core/minimap_identity.py': 1,
    'core/obj_participation.py': 1,
    'core/objective_playbook_shadow.py': 1,
    'core/obs_recorder.py': 1,
    'core/op_score_curve.py': 1,
    'core/ops_panels.py': 1,
    'core/patch_impact.py': 1,
    'core/perf_curve.py': 1,
    'core/personal_build_wr.py': 1,
    'core/player_gpi.py': 2,
    'core/playstyle_labels.py': 1,
    'core/post_game_rubric.py': 1,
    'core/post_game_score.py': 2,
    'core/precomputed_replay_narrative.py': 1,
    'core/recycle_bin.py': 1,
    'core/replay_history.py': 1,
    'core/rofl_stats_backfill.py': 1,
    'core/rune_wpa.py': 1,
    'core/session_hygiene.py': 1,
    'core/skill_wpa.py': 1,
    'core/summoner_spell_wpa.py': 1,
    'core/vision_tesseract.py': 1,
    'core/vision_tracker.py': 1,
    'core/vod_retention.py': 1,
    'core/zoi_field.py': 1,
    'core/zoi_influence.py': 1,
    'dashboard/_deterministic_coaching.py': 7,
    'dashboard/_liveclient.py': 1,
    'dashboard/_state_builder.py': 1,
    'dashboard/builders.py': 1,
    'dashboard/builders_home.py': 1,
    'dashboard/builders_last_match.py': 3,
    'dashboard/builders_lcu_enrich.py': 1,
    'dashboard/routes_ban_suggest.py': 1,
    'dashboard/routes_build_plan.py': 1,
    'dashboard/routes_damage_mix.py': 1,
    'dashboard/routes_draft_elo.py': 1,
    'dashboard/routes_ds_combo.py': 1,
    'dashboard/routes_ds_profile.py': 1,
    'dashboard/routes_ds_statcheck.py': 1,
    'dashboard/routes_item_wpa.py': 1,
    'dashboard/routes_last_match.py': 1,
    'dashboard/routes_loadout.py': 2,
    'dashboard/routes_lobby_aux.py': 1,
    'dashboard/routes_loop_monitor.py': 1,
    'dashboard/routes_personal_vs.py': 1,
    'dashboard/routes_pickban.py': 1,
    'dashboard/routes_replay_events.py': 1,
    'dashboard/routes_rune_wpa.py': 1,
    'dashboard/routes_skill_wpa.py': 1,
    'dashboard/routes_spike_curve.py': 1,
    'dashboard/routes_sr_draft.py': 1,
    'dashboard/routes_state.py': 2,
    'dashboard/routes_summspell_wpa.py': 1,
    'docs/_overlap/tally_overlap.py': 1,
    'docs/_rescore/aggregation_sweep.py': 2,
    'docs/_rescore/tally.py': 2,
    'docs/_rsc_score/calibrate.py': 1,
    'docs/_rsc_score/calibrate_rep.py': 1,
    'docs/_rsc_score/tally_ab.py': 1,
    'docs/_rsc_score/tally_cal.py': 2,
    'game_reader/snapshot_normalizer.py': 3,
    'lcu/lcu_postgame_collector.py': 3,
    'lcu/snapshot_shape.py': 1,
    'ops/audit/ds_perm_swarm/dsp10_pass2_verify.py': 1,
    'ops/audit/ds_perm_swarm/rf4_verify.py': 1,
    'ops/audit/lolmath_ds_sweep/g7_comp_harness.py': 1,
    'ops/audit/p0_inventory.py': 1,
    'ops/launcher/update_cycle.py': 2,
    'ops/launcher/updater.py': 3,
    'ops/loop/adjudicator.py': 1,
    'ops/loop/drain_waves_2_3.py': 2,
    'ops/loop/executor.py': 1,
    'ops/loop/fleet_route.py': 1,
    'ops/loop/loop_controller.py': 1,
    'ops/loop/repo_review.py': 3,
    'ops/migrate/e_move_helpers.py': 1,
    'ops/rc_dev_runtime.py': 1,
    'ops/rc_self_monitor.py': 1,
    'ops/rc_transactional_deploy.py': 1,
    'performance_tracker.py': 2,
    'scripts/build_carry_benchmarks.py': 1,
    'scripts/build_spell_cast_rates.py': 1,
    'scripts/champion_drift_alerts.py': 1,
    'scripts/data_pipeline.py': 1,
    'scripts/postmortem_analyze.py': 1,
    'scripts/rewind_catchup.py': 1,
    'scripts/rewind_scraper.py': 1,
    'scripts/team_planner_sync.py': 1,
    'tft/assets/icon_cache.py': 2,
    'tft/cv/ocr_fields.py': 2,
    'tft/engine/comps.py': 2,
    'tft/engine/recommend.py': 2,
    'tft/rounds/ground_truth.py': 1,
    'tft/rounds/store.py': 1,
    'tft/tft_coach_engine.py': 2,
    'tft/tft_live_analysis.py': 1,
    'tft/tft_state_reader.py': 1,
    'tools/aram_shadow_report.py': 1,
    'tools/arena_shadow_report.py': 1,
    'tools/ascii_escape_py.py': 1,
    'tools/atlas_fonts.py': 1,
    'tools/backfill_home_items_from_rewind.py': 1,
    'tools/backfill_match_ingest_misattribution.py': 1,
    'tools/bootstrap_env_check.py': 1,
    'tools/build_icons.py': 1,
    'tools/build_portable.py': 1,
    'tools/build_rank_baselines.py': 1,
    'tools/build_third_party_notices.py': 2,
    'tools/champion_loadout_cleanup_pollution_item213.py': 1,
    'tools/champion_loadout_collapse_to_paths.py': 1,
    'tools/champion_loadout_sweep_item_s8.py': 1,
    'tools/ci_impact_selector.py': 1,
    'tools/ci_watchdog.py': 1,
    'tools/citation_audit.py': 1,
    'tools/cost_health_watchdog.py': 1,
    'tools/daemon_slayer_abilities_extract.py': 1,
    'tools/daemon_slayer_cdragon_ratio_extract.py': 1,
    'tools/daemon_slayer_extract.py': 4,
    'tools/daemon_slayer_wiki_ability_extract.py': 1,
    'tools/daemon_slayer_wiki_stats_extract.py': 1,
    'tools/ds_allyamp_build.py': 1,
    'tools/ds_antitank_build.py': 1,
    'tools/ds_block_scanner.py': 1,
    'tools/ds_cc_output_build.py': 1,
    'tools/ds_cross_eval/probe_champion.py': 2,
    'tools/ds_extendedduel_build.py': 1,
    'tools/ds_feed_watch.py': 1,
    'tools/ds_mobility_build.py': 1,
    'tools/ds_objdamage_build.py': 1,
    'tools/ds_patch_diff.py': 1,
    'tools/ds_sustain_build.py': 1,
    'tools/ds_threatrange_build.py': 1,
    'tools/ds_wiki_staleness_check.py': 1,
    'tools/ds_zonecontrol_build.py': 1,
    'tools/gated_bench_swap_probe.py': 1,
    'tools/gated_ds_flag_eyeball.py': 1,
    'tools/gated_g101_cs_cards.py': 1,
    'tools/gated_g103_cc_pressure.py': 1,
    'tools/gated_g237_lband_shadow.py': 1,
    'tools/gated_g241_ocr_native.py': 1,
    'tools/gated_g242_zoi_check.py': 1,
    'tools/gated_g246_killer_readers.py': 1,
    'tools/gated_g311_cc_blended_chip.py': 1,
    'tools/gated_g313_mayhem_aug.py': 1,
    'tools/gated_g314_tower_input.py': 1,
    'tools/gated_g413_pulse_ration.py': 1,
    'tools/gated_g416_counter_chips.py': 2,
    'tools/gated_g417_onhit_render.py': 1,
    'tools/gated_g418_jhin_lethality.py': 1,
    'tools/gated_g423_base_capture.py': 1,
    'tools/gated_g426_pgr_edge.py': 1,
    'tools/gated_live_probe.py': 1,
    'tools/gated_lx02_payload_check.py': 1,
    'tools/gated_lx04_cast_check.py': 1,
    'tools/gated_lx05_tape_check.py': 1,
    'tools/gated_lx06_events_check.py': 3,
    'tools/gated_lx07_recap_check.py': 2,
    'tools/gated_lx09_mark_check.py': 1,
    'tools/gated_lx11_minimap_check.py': 1,
    'tools/gated_tft_qa_summary.py': 1,
    'tools/gated_y01_chain_report.py': 2,
    'tools/hz_mismatch_diagnose.py': 1,
    'tools/hz_shadow_report.py': 2,
    'tools/inbox_responder_runner.py': 4,
    'tools/ladder_role_scout.py': 1,
    'tools/laning_verdict_information_probe.py': 1,
    'tools/lcu_agent.py': 1,
    'tools/md_guard_selector.py': 2,
    'tools/mine_event_patterns.py': 1,
    'tools/moon_sync_poller.py': 1,
    'tools/perf/soak.py': 1,
    'tools/precommit_gate.py': 1,
    'tools/progress_watch.py': 2,
    'tools/ratchet_rules_union.py': 1,
    'tools/rc_facts.py': 3,
    'tools/recover_match_via_match_v5.py': 1,
    'tools/regen_arena_laning_table.py': 1,
    'tools/regen_ranged_marksman_builds_item213.py': 1,
    'tools/repair_mojibake.py': 1,
    'tools/replay_build_order_validate.py': 1,
    'tools/replay_laning_verdict_validate.py': 1,
    'tools/repo_insights.py': 2,
    'tools/rofl_archiver.py': 1,
    'tools/run_packaged_smoke.py': 1,
    'tools/screen_agent.py': 1,
    'tools/shadow_archive_split.py': 1,
    'tools/sibling_name_sweep.py': 2,
    'tools/slot_bucket_audit.py': 1,
    'tools/stop_claim_gate.py': 7,
    'tools/strip_smart_quotes.py': 1,
    'tools/tft_cv_accuracy.py': 1,
    'tools/timeline_ingest.py': 1,
    'tools/upstream_drift_check.py': 1,
    'tools/vision_atlas_validate.py': 1,
    'vision_server/_frame.py': 1,
    'vision_server/_http.py': 1,
}

# ruff's reported local count -> number of findings.
# s185 C49: tools/build_portable.py build 33 -> 32 (the copy loops moved to _write_bundle_files).
# s144 S144-P-1109: lane/repo 5c42a9201f (S144-P-1106) dropped the dead overlay status-bar reads from
# coaches/aram_coach.py, so Coach._run_coach 54 -> 53.
# s144 S144-P-1262: ops/loop/loop_controller.py main 27 -> 28 (the vetted slot width is read once into `lanes`).
# s144 S144-Q-430: lane/queue gate growth moved three tools/stop_claim_gate.py
# local counts (buckets 19, 32 and 48 down one each; 23, 36 and 50 up one each), on purpose.
# s144 S144-Q-473: the group reading moved _has_bypass_walk 23 -> 27 and
# _placed_reading 36 -> 43 (tools/stop_claim_gate.py), on purpose.
# S144-R-99: -1 tft/tft_coach_engine.py _parse_response (26 locals; the level clamp moved out).
# S144-R-94: tft/tft_coach_engine.py _build_prompt 81 -> 78 locals (the roll-odds block moved to _roll_odds_lines).
# S144-R-239: tools/build_rank_baselines.py main 23 -> 25 locals (the sample day and the patches of each cohort).
# S144-Q-551: tools/ladder_role_scout.py main 27 -> 30 (a thin run leaves a larger stored list alone).
# S144-P-1378: the --log-file open moved to core.jsonl_append.open_log_sink; three
# tools/ main() lost one local each (ladder_role_scout, timeline_ingest, build_rank_baselines).
# S144-P-1380: core/hz_build_shadow.py log_precomputed_build 19 -> 18 (no separate encoded line).
# s201 landing merge: re-measured on the merged tree of the seven s144 lanes
_SIZES = {
    26: 12, 17: 33, 20: 28, 16: 59, 53: 2, 19: 29, 28: 9, 81: 1, 56: 1, 31: 6, 128: 1, 40: 1, 29: 7, 22: 15, 114: 1,
    110: 1, 57: 1, 34: 7, 54: 1, 18: 30, 37: 3, 27: 12, 23: 19, 58: 2, 35: 4, 25: 12, 21: 15, 41: 2, 33: 6, 52: 1,
    55: 1, 43: 3, 30: 4, 49: 2, 38: 2, 32: 5, 36: 2, 39: 2, 24: 12, 44: 1, 50: 2, 48: 3, 90: 1, 78: 1, 45: 2, 64: 1,
    73: 1,
}

_FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)
_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)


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


def _prod_findings() -> list[tuple[str, int, int, str]]:
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"], d["location"]["column"] - 1, d["message"]))
    return sorted(out)


def assigned_names(func: ast.AST) -> set[str]:
    """Names bound by plain assignment in ``func``'s own scope (a nested def, class or lambda is not entered)."""
    names: set[str] = set()
    declared: set[str] = set()

    def targets(node: ast.AST) -> None:
        names.update(n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store))

    def walk(node: ast.AST) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, _SCOPES):
                continue
            if isinstance(child, (ast.Global, ast.Nonlocal)):
                declared.update(child.names)
            elif isinstance(child, ast.Assign):
                for target in child.targets:
                    targets(target)
            elif isinstance(child, ast.AnnAssign):
                if child.value is not None:
                    targets(child.target)
            elif isinstance(child, (ast.AugAssign, ast.NamedExpr)):
                targets(child.target)
            elif isinstance(child, (ast.With, ast.AsyncWith)):
                for item in child.items:
                    if item.optional_vars is not None:
                        targets(item.optional_vars)
            walk(child)

    walk(func)
    return names - declared


def _def_at(tree: ast.Module, row: int) -> tuple[ast.AST, bool]:
    parents = {id(c): p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
    hits = [n for n in ast.walk(tree) if isinstance(n, _FUNCS) and n.lineno == row]
    assert len(hits) == 1, f"no single def at line {row}"
    return hits[0], isinstance(parents.get(id(hits[0])), ast.ClassDef)


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _, _, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production PLR0914 census moved: a new function with many locals is a real finding "
        "(split it, or add a row here on purpose), "
        f"a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    assert sum(_CENSUS.values()) == 366
    assert len(_CENSUS) == 279
    assert sum(_SIZES.values()) == 366


def test_every_finding_is_a_def_with_assigned_names_in_bound():
    trees: dict[str, ast.Module] = {}
    kinds: Counter = Counter()
    sizes: Counter = Counter()
    mains = 0
    for rel, row, _col, message in _prod_findings():
        if rel not in trees:
            trees[rel] = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))
        func, in_class = _def_at(trees[rel], row)
        match = re.fullmatch(r"Too many local variables \((\d+) > 15\)", message)
        assert match, message
        counted = int(match.group(1))
        assert counted > 15
        mine = len(assigned_names(func))
        assert 0.7 * counted <= mine <= 1.35 * counted, (
            f"{rel}:{row} ruff reports {counted} locals, the AST binds {mine} assigned names"
        )
        kind = ("async " if isinstance(func, ast.AsyncFunctionDef) else "") + ("method" if in_class else "function")
        kinds[kind] += 1
        sizes[counted] += 1
        mains += func.name == "main"
    assert kinds == {"function": 336, "method": 29, "async method": 1}
    assert dict(sizes) == _SIZES
    assert min(sizes) == 16
    assert max(sizes) == 128
    assert sum(n for s, n in sizes.items() if s <= 17) == 92
    assert sum(n for s, n in sizes.items() if s >= 50) == 19
    assert mains == 40
    assert sum(n for rel, n in _CENSUS.items() if rel.startswith(_RESERVED)) == 8
    assert sum(n for rel, n in _CENSUS.items() if rel.startswith("tools/")) == 123


def test_probe_is_live():
    nl = chr(10)

    def many(count: int) -> str:
        lines = ["def f():"] + [f"    v{i} = {i}" for i in range(count)] + ["    return v0"]
        return nl.join(lines) + nl

    over = many(16)
    got = _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=over)
    assert [(d["code"], d["location"]["row"], d["location"]["column"]) for d in got] == [("PLR0914", 1, 5)], got
    assert got[0]["message"] == "Too many local variables (16 > 15)"
    assert len(assigned_names(ast.parse(over).body[0])) == 16
    # fifteen is the limit, not over it.
    at = many(15)
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=at) == []
    assert len(assigned_names(ast.parse(at).body[0])) == 15
    # parameters, loop targets and a nested def name do not count: 15 assigned names plus all three stay under.
    other = nl.join(["def g(p0, p1, p2):"] + [f"    v{i} = {i}" for i in range(15)]
                    + ["    for a, b in p0:", "        pass", "    def inner():", "        w = 1", "        return w",
                       "    return inner", ""])
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=other) == []
    assert len(assigned_names(ast.parse(other).body[0])) == 15
