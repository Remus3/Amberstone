"""S144-P-862 - ruff D401 (the first line of a docstring is not in the imperative mood) is pinned as an exact production census.

Measured 2026-11-13 with ``ruff --isolated --target-version py39 --select D401`` over every tracked ``.py`` that is
not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite:
1972 findings in 629 files (re-pinned at the s180 repo landing) (one rule, so one row per file). ``ruff.toml`` selects only E, F, I, UP, B and BLE, so no
pydocstyle rule runs for D401; its siblings D101 (S144-P-785), D102 (S144-P-860), D103 (S144-P-856), D107
(S144-P-804), D205 (S144-P-861), D212 (S144-P-842) and D400 / D415 (S144-P-664) each have a census or a ratchet,
D401 had none. It is a stable rule on the pinned ruff (``--preview`` reports the same total). Every finding carries
the one message ``First line of docstring should be in imperative mood: "<summary>"``.

What the sites are, so a reader does not have to re-derive them:

- Ruff anchors one finding on the whole docstring literal of a FUNCTION: all 1972 span exactly the first statement
  of a def body (the AST ``Constant`` node, row and column of both ends). The rule never reads a module or a class.
- By owner: 1971 function docstrings and 1 async function docstring. 1889 sit on a module-level def, 73 on a
  method (a def directly in a class body) and 10 on a nested def; 16 defs are decorated.
- By shape: 1204 literals span more than one line, 6 open the literal on its own line, 10 are raw-prefixed.
- By top-level directory: core 607, tools 530, dashboard 215, tft 155, ops 176, agents 111, coaches 50, lcu 24,
  scripts 41, lib 21, vision_server 15, repo root 12, mc 5, coach_integration 4, docs 2, modules 2, app 1, oss 1.
- Four frozen files carry 7 rows (``app/_game_lifecycle.py`` 1, ``core/game_snapshot.py`` 2, ``lcu/lcu_client.py`` 1,
  ``ops/rc_supervisor.py`` 3): counted, never edited. One cross-repo byte-pinned file carries 2 rows
  (``ops/loop/slots.py``; ``ops/loop/winmutex.py`` none): counted, never edited. Four packaging-owned
  ``ops/launcher`` files carry 31 sites: counted only.

The sites are counted, not rewritten, on purpose: the rule is a grammar heuristic on the first word, and many of
these summaries are noun phrases that name a return value ("The model at path if it can drive predictions, else
None.") which read correctly and would read worse as a forced verb; a mass edit of 1972 summaries across 629 files,
some frozen or byte-pinned, is churn that changes no behaviour. A NEW finding is a new docstring whose summary opens
with a non-imperative word: reword it, or add a row here on purpose.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_is_a_function_docstring_node`` re-reads every finding against the parsed source (the span is
  exactly one function docstring literal) and pins the owner, scope, decoration, line-span, own-line-opener and
  raw-prefix splits, so a site cannot change shape under a count that happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``).

Re-pinned at the s197 true-audit landing to the merged tree: 1969 findings in 628 files (counts quoted above are
earlier measurements; the pinned constants below are authoritative).
"""
from __future__ import annotations

import ast
import importlib.util
import json
import subprocess
import sys
import tomllib
from collections import Counter
from pathlib import Path

import pytest

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("ruff") is None,
    reason="ruff is not importable by this interpreter",
)

_RULE = "D401"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/_supervisor_common.py": 2,
    "agents/_supervisor_ephemeral.py": 3,
    "agents/_supervisor_http.py": 2,
    "agents/agent0_gatekeeper/evaluator.py": 2,
    "agents/agent1_lead/scheduler.py": 1,
    "agents/agent2_backend/backfill_kda.py": 1,
    "agents/agent2_backend/file_ingest.py": 2,
    "agents/agent2_backend/game_ingest.py": 3,
    "agents/agent2_backend/pipeline/orchestrator.py": 4,
    "agents/agent2_backend/ws_server.py": 2,
    "agents/agent4_coach_mentor/analyzer.py": 2,
    "agents/agent4_coach_mentor/cold_streak_detector.py": 5,
    "agents/agent4_coach_mentor/insight_detector.py": 4,
    "agents/agent4_coach_mentor/ui_applier.py": 1,
    "agents/agent7_context/input_parser.py": 5,
    "agents/agent7_context/ui_feedback.py": 2,
    "agents/agent7_context/warm_session.py": 4,
    "agents/daemon_slayer/_ability_amp_overrides.py": 1,
    "agents/daemon_slayer/_ability_base_overrides.py": 2,
    "agents/daemon_slayer/_ability_wiki_damage_registry.py": 2,
    "agents/daemon_slayer/_burst_off_axis.py": 2,
    "agents/daemon_slayer/_item_omnivamp.py": 1,
    "agents/daemon_slayer/_item_resist_grants.py": 2,
    "agents/daemon_slayer/_item_revive.py": 1,
    "agents/daemon_slayer/_item_survival_window.py": 1,
    "agents/daemon_slayer/_item_tenacity.py": 1,
    "agents/daemon_slayer/_melee_ranged.py": 1,
    "agents/daemon_slayer/_passive_as_overrides.py": 1,
    "agents/daemon_slayer/_rune_offense_grants.py": 1,
    "agents/daemon_slayer/_rune_resist_grants.py": 2,
    "agents/daemon_slayer/abilities.py": 7,
    "agents/daemon_slayer/ability_dps.py": 1,
    "agents/daemon_slayer/ability_hps.py": 2,
    "agents/daemon_slayer/augment_formula_eval.py": 4,
    "agents/daemon_slayer/boot_utility.py": 2,
    "agents/daemon_slayer/burst.py": 2,
    "agents/daemon_slayer/cc_pairing.py": 3,
    "agents/daemon_slayer/combo.py": 1,
    "agents/daemon_slayer/dps_sweep.py": 1,
    "agents/daemon_slayer/dsp_live_consumers.py": 1,
    "agents/daemon_slayer/enemy_runes.py": 2,
    "agents/daemon_slayer/engine.py": 1,
    "agents/daemon_slayer/fight_report.py": 1,
    "agents/daemon_slayer/focus_board.py": 1,
    "agents/daemon_slayer/geometry.py": 1,
    "agents/daemon_slayer/mana_sim.py": 1,
    "agents/daemon_slayer/mode_variants.py": 2,
    "agents/daemon_slayer/onhit_dps.py": 1,
    "agents/daemon_slayer/rank.py": 4,
    "agents/daemon_slayer/rune_procs.py": 1,
    "agents/daemon_slayer/scenario_matrix.py": 1,
    "agents/daemon_slayer/self_shred.py": 1,
    "agents/daemon_slayer/server.py": 4,
    "agents/daemon_slayer/spike_markers.py": 1,
    "agents/supervisor.py": 2,
    "app/_game_lifecycle.py": 1,
    "coach_integration/_coach.py": 1,
    "coach_integration/_sr_prompt.py": 2,
    "coach_integration/archetype_dispatch.py": 1,
    "coaches/_arena_item_advisor.py": 5,
    "coaches/_base_coach.py": 4,
    "coaches/adaptation_hint_aggregates.py": 7,
    "coaches/adaptation_hint_champion.py": 3,
    "coaches/adaptation_hint_digest.py": 2,
    "coaches/adaptation_hint_session.py": 2,
    "coaches/adaptation_hint_temporal.py": 2,
    "coaches/aram_coach.py": 2,
    "coaches/aram_team_analyzer.py": 1,
    "coaches/champ_pool_recommender.py": 2,
    "coaches/champ_select_coach.py": 5,
    "coaches/experimental_builder.py": 6,
    "coaches/loadout_resolver.py": 1,
    "coaches/replay_coach.py": 1,
    "coaches/rune_pages.py": 1,
    "coaches/sr_draft_profile.py": 7,
    "coaches/sr_user_builds.py": 1,
    "coaches/tft_coach.py": 1,
    "composition_advisor.py": 7,
    "core/anthropic_key.py": 2,
    "core/anvil_shadow.py": 6,
    "core/aram_action_rule.py": 2,
    "core/aram_balance_context.py": 6,
    "core/aram_coach_shadow.py": 1,
    "core/aram_comp_verdict.py": 6,
    "core/aram_deterministic_coach.py": 4,
    "core/aram_fight_risk.py": 2,
    "core/aram_item_interaction.py": 2,
    "core/aram_tenacity_context.py": 4,
    "core/archetype_mismatch.py": 3,
    "core/arena_action_rule.py": 2,
    "core/arena_augment_playline.py": 4,
    "core/arena_coach_shadow.py": 3,
    "core/arena_deterministic_coach.py": 3,
    "core/arena_target_rule.py": 1,
    "core/augment_recommender.py": 1,
    "core/augment_shadow.py": 3,
    "core/auto_accept_pref.py": 1,
    "core/base_worker.py": 2,
    "core/benchmarks.py": 4,
    "core/branch_review.py": 5,
    "core/build_order_precompute.py": 4,
    "core/build_order_variants.py": 1,
    "core/build_planner/champ_kit_data.py": 6,
    "core/build_planner/coherence.py": 3,
    "core/build_planner/fed_threat.py": 7,
    "core/build_planner/kit_synergy.py": 3,
    "core/build_planner/planner.py": 3,
    "core/build_planner/relax.py": 2,
    "core/build_planner/replan.py": 4,
    "core/build_planner/scoring.py": 5,
    "core/build_planner/situational.py": 6,
    "core/build_planner_legality.py": 1,
    "core/carry_benchmarks.py": 5,
    "core/carry_share.py": 2,
    "core/champ_select_advisor_deterministic.py": 3,
    "core/champ_select_shadow.py": 1,
    "core/champion_fallback.py": 3,
    "core/champion_info_overrides.py": 1,
    "core/champion_movespeed.py": 2,
    "core/claude_project.py": 1,
    "core/coach_choices.py": 3,
    "core/coach_trace.py": 3,
    "core/coaching_data_lock.py": 1,
    "core/coaching_payload.py": 2,
    "core/coaching_timestamps.py": 2,
    "core/cohort_baseline.py": 3,
    "core/comp_coverage.py": 2,
    "core/corpus_hygiene.py": 2,
    "core/cost_tracker.py": 2,
    "core/daemon_slayer_client.py": 6,
    "core/daemon_slayer_resolver.py": 5,
    "core/damage_mix.py": 2,
    "core/data_retention.py": 1,
    "core/death_patterns_loader.py": 4,
    "core/death_recap.py": 3,
    "core/decision_detector.py": 1,
    "core/defensive_picks.py": 1,
    "core/det_coach_shadow.py": 7,
    "core/disk_guard.py": 1,
    "core/district_fusion.py": 4,
    "core/draft_elo.py": 3,
    "core/draft_elo_db.py": 2,
    "core/draft_meta_freshness.py": 2,
    "core/draft_score.py": 4,
    "core/ds_burst_target.py": 1,
    "core/ds_calibration.py": 3,
    "core/ds_coach_shadow.py": 4,
    "core/ds_onhit_ap_roster.py": 1,
    "core/ds_scaling_hint.py": 2,
    "core/ds_support_route_overrides.py": 1,
    "core/duration_winrate.py": 1,
    "core/enemy_aware_stats.py": 4,
    "core/event_callouts.py": 1,
    "core/event_patterns.py": 8,
    "core/external_sources.py": 3,
    "core/failed_load_gate.py": 1,
    "core/feature_policy.py": 2,
    "core/focus_board_live.py": 11,
    "core/game_host.py": 2,
    "core/game_snapshot.py": 2,
    "core/game_window.py": 4,
    "core/heal_threat.py": 1,
    "core/highlight_reel.py": 1,
    "core/hot_reload.py": 4,
    "core/hotkeys.py": 1,
    "core/http_head_deadline.py": 1,
    "core/http_host_gate.py": 6,
    "core/hud_settings.py": 2,
    "core/hz_build_shadow.py": 6,
    "core/hz_choice_shadow.py": 8,
    "core/item_wpa.py": 1,
    "core/laning_cv_overrides.py": 2,
    "core/laning_scenario_precompute.py": 5,
    "core/laning_verdicts.py": 4,
    "core/lcu_events.py": 1,
    "core/lcu_mastery.py": 4,
    "core/lcu_pool.py": 5,
    "core/lcu_ranked.py": 2,
    "core/lead_projection.py": 5,
    "core/league_settings.py": 4,
    "core/live_benchmark_band.py": 3,
    "core/live_benchmark_band_shadow.py": 4,
    "core/live_event_deriver.py": 2,
    "core/live_event_hub.py": 1,
    "core/live_game_gate.py": 2,
    "core/live_item_tape_store.py": 2,
    "core/live_metrics.py": 5,
    "core/live_session_recorder.py": 1,
    "core/liveclient_cache.py": 3,
    "core/log_retention.py": 4,
    "core/log_rotation.py": 4,
    "core/log_scrub.py": 1,
    "core/macro_context.py": 2,
    "core/macro_decision_tree.py": 6,
    "core/macro_response.py": 5,
    "core/macro_response_shadow.py": 4,
    "core/match_metrics.py": 3,
    "core/math_core.py": 3,
    "core/mayhem_augment_source.py": 2,
    "core/mayhem_detect.py": 2,
    "core/meta_crawl.py": 3,
    "core/metric_streamer.py": 3,
    "core/minimap_blob_detect.py": 2,
    "core/minimap_districts.py": 4,
    "core/minimap_geometry.py": 1,
    "core/minimap_identity.py": 2,
    "core/minimap_presence.py": 1,
    "core/mode_capabilities.py": 1,
    "core/moment_marks.py": 4,
    "core/next_buy_fallback.py": 3,
    "core/objective_playbook.py": 4,
    "core/objective_playbook_shadow.py": 4,
    "core/obs_frame_source.py": 4,
    "core/obs_publisher.py": 1,
    "core/obs_recorder.py": 3,
    "core/op_score_curve.py": 4,
    "core/opening_tendency.py": 3,
    "core/operator_identity.py": 6,
    "core/operator_notify.py": 3,
    "core/ops_panels.py": 5,
    "core/patch_impact.py": 7,
    "core/perf_curve.py": 4,
    "core/personal_build_wr.py": 2,
    "core/pgr_event_report.py": 1,
    "core/pickban_targets.py": 2,
    "core/player_gpi.py": 1,
    "core/playstyle_labels.py": 1,
    "core/polled_json.py": 1,
    "core/port_handoff.py": 3,
    "core/precomputed_anvil_advisor.py": 3,
    "core/precomputed_build_coach.py": 1,
    "core/precomputed_laning_coach.py": 6,
    "core/prom_metrics.py": 1,
    "core/prompt_sanitize.py": 2,
    "core/provider_cascade.py": 2,
    "core/queue_modes.py": 3,
    "core/rank_tier_bench.py": 1,
    "core/rank_tier_source.py": 5,
    "core/raw_documents.py": 3,
    "core/recycle_bin.py": 2,
    "core/relay_age.py": 1,
    "core/replay_analysis.py": 5,
    "core/replay_camera.py": 5,
    "core/replay_history.py": 3,
    "core/replay_narrative_shadow.py": 2,
    "core/replay_roster.py": 4,
    "core/replay_seek.py": 6,
    "core/resolved_wr.py": 4,
    "core/resource_manager.py": 1,
    "core/riot_api.py": 2,
    "core/riot_api_cache.py": 4,
    "core/rofl_archive.py": 5,
    "core/role_bracket_bench.py": 2,
    "core/rune_wpa.py": 3,
    "core/safe_coach_output.py": 1,
    "core/screen_grab.py": 3,
    "core/self_cast_log.py": 5,
    "core/session_hygiene.py": 3,
    "core/sgp_client.py": 4,
    "core/skill_point_tracker.py": 6,
    "core/skill_wpa.py": 1,
    "core/skins.py": 3,
    "core/smoothed_rates_101qq.py": 1,
    "core/snowball_elasticity.py": 2,
    "core/sr_aram_worker.py": 1,
    "core/sr_schedule.py": 1,
    "core/summoner_spell_wpa.py": 2,
    "core/synergy_external_source.py": 3,
    "core/tft_stage_gate.py": 3,
    "core/tft_worker.py": 1,
    "core/tls_policy.py": 3,
    "core/version.py": 1,
    "core/vision_atlas_precompute.py": 1,
    "core/vision_fusion.py": 4,
    "core/vision_profiles.py": 6,
    "core/vision_region_atlas.py": 3,
    "core/vision_routing.py": 3,
    "core/vision_server_argv.py": 1,
    "core/vision_template_match.py": 2,
    "core/vision_tracker.py": 1,
    "core/vod_alignment.py": 1,
    "core/vod_retention.py": 1,
    "core/ward_events.py": 3,
    "core/ward_producer.py": 2,
    "core/zoi_capability.py": 1,
    "core/zoi_field.py": 1,
    "core/zoi_influence.py": 2,
    "dashboard/_adaptation_latch.py": 4,
    "dashboard/_arm_confirm.py": 3,
    "dashboard/_champ_select_deterministic.py": 2,
    "dashboard/_context.py": 1,
    "dashboard/_deterministic_coaching.py": 7,
    "dashboard/_dispatch.py": 1,
    "dashboard/_errors.py": 1,
    "dashboard/_handler.py": 2,
    "dashboard/_idempotency.py": 2,
    "dashboard/_json_flags.py": 1,
    "dashboard/_liveclient.py": 5,
    "dashboard/_party_mains.py": 6,
    "dashboard/_state_builder.py": 3,
    "dashboard/_vision_watchdog.py": 4,
    "dashboard/_wave_timing.py": 1,
    "dashboard/builders.py": 1,
    "dashboard/builders_last_match.py": 1,
    "dashboard/builders_lcu_enrich.py": 5,
    "dashboard/routes_adaptive_summoners.py": 3,
    "dashboard/routes_aram_balance.py": 2,
    "dashboard/routes_ban_suggestions.py": 2,
    "dashboard/routes_bench_rank_tier.py": 2,
    "dashboard/routes_bench_role_bracket.py": 4,
    "dashboard/routes_build_plan.py": 4,
    "dashboard/routes_cc_blended_ehp_threat.py": 2,
    "dashboard/routes_cc_conditional_pressure.py": 2,
    "dashboard/routes_cc_pairing.py": 1,
    "dashboard/routes_champ_benchmarks.py": 3,
    "dashboard/routes_champions.py": 2,
    "dashboard/routes_coach.py": 1,
    "dashboard/routes_coach_choice.py": 1,
    "dashboard/routes_damage_mix.py": 1,
    "dashboard/routes_dictionary.py": 2,
    "dashboard/routes_draft_elo.py": 1,
    "dashboard/routes_draft_score.py": 4,
    "dashboard/routes_ds_knobs.py": 2,
    "dashboard/routes_ds_profile.py": 1,
    "dashboard/routes_ds_relscore.py": 2,
    "dashboard/routes_ds_shape.py": 1,
    "dashboard/routes_ds_statcheck.py": 2,
    "dashboard/routes_ds_sweep.py": 2,
    "dashboard/routes_duo_synergy.py": 3,
    "dashboard/routes_duration_winrate.py": 1,
    "dashboard/routes_history.py": 1,
    "dashboard/routes_item_wpa.py": 1,
    "dashboard/routes_last_match.py": 4,
    "dashboard/routes_loadout.py": 1,
    "dashboard/routes_lobby_aux.py": 3,
    "dashboard/routes_loop_control.py": 3,
    "dashboard/routes_loop_monitor.py": 5,
    "dashboard/routes_loop_status.py": 7,
    "dashboard/routes_moon_sync.py": 4,
    "dashboard/routes_op_score.py": 1,
    "dashboard/routes_ops_panels.py": 2,
    "dashboard/routes_patch_impact.py": 1,
    "dashboard/routes_peel_priority.py": 1,
    "dashboard/routes_perf_curve.py": 1,
    "dashboard/routes_personal_context.py": 3,
    "dashboard/routes_personal_vs.py": 1,
    "dashboard/routes_pickban.py": 6,
    "dashboard/routes_player_profile.py": 2,
    "dashboard/routes_player_snapshot.py": 2,
    "dashboard/routes_playstyle_labels.py": 1,
    "dashboard/routes_post_game_rubric.py": 2,
    "dashboard/routes_post_game_wpa.py": 1,
    "dashboard/routes_recordings.py": 2,
    "dashboard/routes_replay_events.py": 4,
    "dashboard/routes_rune_wpa.py": 1,
    "dashboard/routes_scouting.py": 4,
    "dashboard/routes_session_hygiene.py": 1,
    "dashboard/routes_skill_wpa.py": 1,
    "dashboard/routes_snowball_elasticity.py": 4,
    "dashboard/routes_spike_curve.py": 4,
    "dashboard/routes_spike_markers.py": 3,
    "dashboard/routes_sr_draft.py": 4,
    "dashboard/routes_sr_user_builds.py": 1,
    "dashboard/routes_state.py": 1,
    "dashboard/routes_static.py": 1,
    "dashboard/routes_summspell_wpa.py": 1,
    "dashboard/routes_team_context.py": 2,
    "dashboard/routes_tft.py": 15,
    "dashboard/routes_vision_calibrator.py": 4,
    "dashboard/server.py": 8,
    "docs/_rescore/aggregation_sweep.py": 1,
    "docs/_rescore/band_recompute.py": 1,
    "item_advisor.py": 2,
    "lcu/champ_select_shape.py": 2,
    "lcu/draft_log.py": 4,
    "lcu/lcu_client.py": 1,
    "lcu/lcu_postgame_collector.py": 10,
    "lcu/lcu_pregame.py": 2,
    "lcu/lcu_rune_writer.py": 3,
    "lcu/local_cell.py": 1,
    "lcu/lockfile_notice.py": 1,
    "lib/game_data/build.py": 2,
    "lib/game_data/fetch.py": 3,
    "lib/game_data/lua_text.py": 3,
    "lib/game_data/sources.py": 3,
    "lib/icons/downloader.py": 1,
    "lib/ingest_receipt.py": 3,
    "lib/rewind_live_writer.py": 2,
    "lib/scrapers/_base.py": 2,
    "lib/wiki_consent.py": 2,
    "mc/auth.py": 1,
    "mc/handler.py": 4,
    "modules/cache_engine.py": 2,
    "ops/audit/ds_perm_swarm/build_kit_axis_item_credit.py": 2,
    "ops/audit/ds_perm_swarm/consolidate.py": 2,
    "ops/audit/ds_perm_swarm/credit_table_check.py": 8,
    "ops/audit/item_ah_drift_check.py": 1,
    "ops/audit/item_pen_drift_check.py": 2,
    "ops/audit/item_prose_drift_check.py": 3,
    "ops/audit/p3c24_b1b_sweep.py": 1,
    "ops/audit/p6g4_regen.py": 1,
    "ops/audit/p7_arena_boots_regen.py": 1,
    "ops/launcher/first_run.py": 7,
    "ops/launcher/service_host.py": 7,
    "ops/launcher/update_cycle.py": 6,
    "ops/launcher/updater.py": 11,
    "ops/loop/adjudicator.py": 5,
    "ops/loop/drain_waves_2_3.py": 3,
    "ops/loop/executor.py": 11,
    "ops/loop/fleet_route.py": 6,
    "ops/loop/headless_env.py": 3,
    "ops/loop/inbox_tick.py": 3,
    "ops/loop/intents.py": 3,
    "ops/loop/interrupt.py": 4,
    "ops/loop/lane_backoff.py": 7,
    "ops/loop/lane_launcher.py": 3,
    "ops/loop/lane_model_log.py": 3,
    "ops/loop/lane_progress.py": 1,
    "ops/loop/lane_run_ledger.py": 11,
    "ops/loop/lane_status_landdue.py": 2,
    "ops/loop/lane_sync.py": 2,
    "ops/loop/lanes.py": 6,
    "ops/loop/loop_controller.py": 14,
    "ops/loop/proc_tree.py": 3,
    "ops/loop/queue_loop.py": 12,
    "ops/loop/repo_review.py": 3,
    "ops/loop/slots.py": 2,
    "ops/loop/steer.py": 4,
    "ops/loop/usage_cause.py": 5,
    "ops/rc_state_validator.py": 2,
    "ops/rc_supervisor.py": 3,
    "ops/rc_transactional_deploy.py": 3,
    "oss/win32_atomic_io/src/win32_atomic_io/_atomic.py": 1,
    "performance_tracker.py": 3,
    "scripts/build_spell_cast_rates.py": 1,
    "scripts/cache_ddragon_assets.py": 2,
    "scripts/champion_drift_alerts.py": 5,
    "scripts/discover_champion_codes.py": 3,
    "scripts/fetch_cdragon_tft.py": 9,
    "scripts/fetch_external_tft_meta.py": 2,
    "scripts/fetch_tft_icons.py": 2,
    "scripts/patch_champion.py": 1,
    "scripts/precommit_pycompile.py": 1,
    "scripts/probe_missing_codes.py": 1,
    "scripts/repair_tft_match_rows.py": 6,
    "scripts/rewind_dedup_children.py": 1,
    "scripts/rewind_timeline_backfill.py": 3,
    "scripts/team_planner_sync.py": 3,
    "scripts/tft_patch_delta.py": 3,
    "tft/assets/icon_cache.py": 6,
    "tft/cv/ocr_fields.py": 5,
    "tft/cv/profile.py": 5,
    "tft/engine/__init__.py": 1,
    "tft/engine/compare.py": 1,
    "tft/engine/comps.py": 11,
    "tft/engine/milestones.py": 7,
    "tft/engine/recommend.py": 8,
    "tft/engine/solver.py": 2,
    "tft/local_player.py": 4,
    "tft/placement_aggregator.py": 1,
    "tft/rounds/accuracy.py": 3,
    "tft/rounds/ground_truth.py": 8,
    "tft/rounds/schema.py": 1,
    "tft/rounds/store.py": 11,
    "tft/sources/eog_file.py": 4,
    "tft/sources/tft_log.py": 4,
    "tft/tft_coach_engine.py": 9,
    "tft/tft_data.py": 3,
    "tft/tft_final_board.py": 8,
    "tft/tft_live_analysis.py": 4,
    "tft/tft_ocr_reader.py": 2,
    "tft/tft_placement.py": 10,
    "tft/tft_prompt.py": 4,
    "tft/tft_roll_odds.py": 3,
    "tft/tft_scouting.py": 3,
    "tft/tft_set.py": 8,
    "tft/tft_standalone.py": 13,
    "tft/tft_state_reader.py": 7,
    "tft/tft_vision_reader.py": 1,
    "tools/aram_shadow_report.py": 10,
    "tools/arena_shadow_report.py": 6,
    "tools/ascii_rule.py": 1,
    "tools/atlas_fonts.py": 2,
    "tools/backfill_home_items_from_rewind.py": 1,
    "tools/backup_irreplaceable.py": 3,
    "tools/bot_merge_check.py": 1,
    "tools/build_installer.py": 2,
    "tools/build_order_coverage.py": 3,
    "tools/build_portable.py": 2,
    "tools/build_python_embed.py": 1,
    "tools/build_third_party_notices.py": 2,
    "tools/bytecode_hygiene.py": 2,
    "tools/champ_select_shadow_report.py": 7,
    "tools/champion_loadout_cleanup_pollution_item213.py": 1,
    "tools/ci_impact_selector.py": 1,
    "tools/ci_watchdog.py": 11,
    "tools/citation_audit.py": 2,
    "tools/console_flash_attribute.py": 1,
    "tools/console_flash_control.py": 2,
    "tools/console_flash_detector.py": 3,
    "tools/cost_health_watchdog.py": 2,
    "tools/credential_history_scan.py": 1,
    "tools/credential_patterns.py": 6,
    "tools/daemon_slayer_abilities_extract.py": 1,
    "tools/daemon_slayer_cdragon_ratio_extract.py": 7,
    "tools/daemon_slayer_cdragon_spell_extract.py": 9,
    "tools/daemon_slayer_extract.py": 8,
    "tools/daemon_slayer_pickban_targets_generate.py": 1,
    "tools/daemon_slayer_wiki_ability_extract.py": 7,
    "tools/daemon_slayer_wiki_stats_extract.py": 2,
    "tools/ddragon_mirror_refresh.py": 1,
    "tools/det_coach_shadow_report.py": 8,
    "tools/drift_guard.py": 6,
    "tools/ds_block_scanner.py": 1,
    "tools/ds_cross_eval/probe_champion.py": 2,
    "tools/ds_feed_index.py": 1,
    "tools/ds_feed_watch.py": 2,
    "tools/ds_keepalive.py": 1,
    "tools/ds_matchdb_mcp_server.py": 3,
    "tools/ds_parity_map.py": 1,
    "tools/ds_scaling_build.py": 1,
    "tools/ds_waveclear_build.py": 1,
    "tools/ds_wiki_staleness_check.py": 1,
    "tools/edit_lint_check.py": 1,
    "tools/gated_b29_window_parity.py": 4,
    "tools/gated_bench_swap_probe.py": 1,
    "tools/gated_ds_flag_eyeball.py": 2,
    "tools/gated_frame_readback.py": 1,
    "tools/gated_g101_cs_cards.py": 1,
    "tools/gated_g103_cc_pressure.py": 1,
    "tools/gated_g236_loadout_push.py": 1,
    "tools/gated_g237_lband_shadow.py": 2,
    "tools/gated_g238_top_pick_flip.py": 1,
    "tools/gated_g239_wave_clock.py": 1,
    "tools/gated_g240_ratio_spot.py": 8,
    "tools/gated_g245_spawn_stream.py": 1,
    "tools/gated_g246_killer_readers.py": 1,
    "tools/gated_g303_variant_reach.py": 1,
    "tools/gated_g311_cc_blended_chip.py": 1,
    "tools/gated_g312_aram_debounce_lag.py": 1,
    "tools/gated_g313_mayhem_aug.py": 1,
    "tools/gated_g314_tower_input.py": 3,
    "tools/gated_g412_capgap_chip.py": 4,
    "tools/gated_g413_pulse_ration.py": 1,
    "tools/gated_g416_counter_chips.py": 3,
    "tools/gated_g417_onhit_render.py": 2,
    "tools/gated_g418_jhin_lethality.py": 1,
    "tools/gated_g423_base_capture.py": 1,
    "tools/gated_g424_calib_ready.py": 3,
    "tools/gated_g426_pgr_edge.py": 1,
    "tools/gated_g505_mode_mods.py": 3,
    "tools/gated_g506_debounce_lag.py": 1,
    "tools/gated_g5_focus_layout.py": 4,
    "tools/gated_g601_shell_fresh.py": 5,
    "tools/gated_g704_st_census.py": 1,
    "tools/gated_g714_hp_curve.py": 1,
    "tools/gated_g717_arena_readback.py": 2,
    "tools/gated_g718_carry_fold.py": 2,
    "tools/gated_live_probe.py": 1,
    "tools/gated_lx01_draft_check.py": 3,
    "tools/gated_lx02_payload_check.py": 4,
    "tools/gated_lx05_tape_check.py": 1,
    "tools/gated_lx07_recap_check.py": 2,
    "tools/gated_lx09_mark_check.py": 1,
    "tools/gated_lx11_minimap_check.py": 1,
    "tools/gated_rm881_duo_lobby.py": 3,
    "tools/gated_tft15_planner.py": 4,
    "tools/gated_tft_live_keys.py": 1,
    "tools/gated_tft_lt02r.py": 3,
    "tools/gated_tls_2999_probe.py": 4,
    "tools/gated_vision_pillow.py": 2,
    "tools/gated_y01_chain_report.py": 2,
    "tools/gen_archmap.py": 3,
    "tools/hotfix_zaahen_loadout_item277.py": 1,
    "tools/hotkey_listener.py": 1,
    "tools/hz_mismatch_diagnose.py": 4,
    "tools/hz_shadow_arena_contamination.py": 6,
    "tools/hz_shadow_report.py": 10,
    "tools/ignored_prune_manifest.py": 3,
    "tools/inbox_responder.py": 2,
    "tools/inbox_responder_exec.py": 4,
    "tools/inbox_responder_procs.py": 2,
    "tools/inbox_responder_runner.py": 24,
    "tools/inbox_responder_spawn.py": 4,
    "tools/keybind_listener.py": 1,
    "tools/landing_sampler.py": 6,
    "tools/lane_usage_median.py": 2,
    "tools/laning_verdict_information_probe.py": 1,
    "tools/lcu_agent.py": 4,
    "tools/lcu_push_watcher.py": 1,
    "tools/live_flip_watcher.py": 6,
    "tools/live_write_tracer.py": 2,
    "tools/liveclient_shape_audit.py": 2,
    "tools/macro_response_shadow_report.py": 2,
    "tools/md_guard_selector.py": 7,
    "tools/moon_sync_poller.py": 11,
    "tools/objective_playbook_shadow_report.py": 2,
    "tools/ocr_shadow_report.py": 4,
    "tools/outbound_reciprocity_check.py": 5,
    "tools/p3_ascii_sweep.py": 4,
    "tools/perf/sampler.py": 1,
    "tools/precommit_gate.py": 5,
    "tools/progress_watch.py": 7,
    "tools/ratchet_rules_union.py": 13,
    "tools/rc_facts.py": 12,
    "tools/recover_match_via_match_v5.py": 1,
    "tools/regen_arena_laning_table.py": 1,
    "tools/repair_spend_ledger.py": 2,
    "tools/repin_subagent_cli.py": 2,
    "tools/replay_build_order_validate.py": 1,
    "tools/replay_laning_verdict_validate.py": 1,
    "tools/replay_matchup_validate.py": 1,
    "tools/rm_id_registry.py": 4,
    "tools/run_packaged_smoke.py": 3,
    "tools/screen_agent.py": 2,
    "tools/session_checklist.py": 6,
    "tools/shadow_archive_split.py": 4,
    "tools/sibling_name_sweep.py": 8,
    "tools/sibling_sweep_ci.py": 2,
    "tools/spec_watch.py": 1,
    "tools/start_daemon_slayer.py": 1,
    "tools/stop_claim_gate.py": 68,
    "tools/text_first_guard.py": 4,
    "tools/tft_cv_accuracy.py": 3,
    "tools/timeline_ingest.py": 3,
    "tools/truth_gate.py": 5,
    "vision_server/__init__.py": 1,
    "vision_server/_config.py": 2,
    "vision_server/_frame.py": 3,
    "vision_server/_http.py": 3,
    "vision_server/_pool.py": 2,
    "vision_server/_relay.py": 1,
    "vision_server/_stats.py": 3,
}

# S144-P-1380: -4, the _torn_tail copies in four core/*_shadow.py files gave way to core/jsonl_append.py.
# s201 landing merge: re-measured on the merged tree of the seven s144 lanes
_TOTAL = 1968
_FILES = 633
_TOP_DIRS = {
    "core": 604, "tools": 522, "dashboard": 215, "ops": 176, "tft": 157, "agents": 111, "coaches": 53, "scripts": 43, "lcu": 24, "lib": 21, "vision_server": 15, "<root>": 12, "mc": 5, "coach_integration": 4, "docs": 2, "modules": 2, "app": 1, "oss": 1,
}
_SPLITS = {
    "docstring_node": 1968, "function": 1967, "async_function": 1, "module_level": 1884,
    "in_class": 74, "nested": 10, "decorated": 17, "multiline": 1209, "opens_on_own_line": 6, "raw_prefix": 10,
}

# The frozen files (counted, never edited), the cross-repo byte-pinned files and the launcher.
_FROZEN_ROWS = {
    "app/_game_lifecycle.py": 1, "core/game_snapshot.py": 2, "lcu/lcu_client.py": 1,
    "ops/rc_supervisor.py": 3,
}
_FROZEN = {
    "main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
    "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/__init__.py", "app/_loop.py", "app/_health_monitor.py",
    "app/_remediation.py", "app/_state_authority.py", "app/_overlay_manager.py", "app/_game_lifecycle.py",
}
_BYTE_PINNED = {"ops/loop/slots.py", "ops/loop/winmutex.py"}
_BYTE_PINNED_ROWS = {"ops/loop/slots.py": 2}
_LAUNCHER_ROWS = {
    "ops/launcher/first_run.py": 7, "ops/launcher/service_host.py": 7,
    "ops/launcher/update_cycle.py": 6, "ops/launcher/updater.py": 11,
}


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    cmd = [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39", "--no-fix",
           "--no-cache", "--output-format", "json", "--select", _RULE, *args]
    proc = subprocess.run(
        cmd, cwd=REPO_ROOT, capture_output=True, text=True, timeout=300, input=stdin, check=False, **kwargs,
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


def _prod_diagnostics() -> list[tuple[str, dict]]:
    """(file, raw ruff diagnostic) of every production finding, sorted by file and position."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d))
    return sorted(out, key=lambda t: (t[0], t[1]["location"]["row"], t[1]["location"]["column"]))


def _top_dir(rel: str) -> str:
    return rel.split("/", maxsplit=1)[0] if "/" in rel else "<root>"


def _docstring_owners(tree: ast.Module) -> dict[int, tuple[ast.AST, ast.Constant]]:
    """Every docstring literal in the file, keyed by the row it starts on, with the node that owns it."""
    out: dict[int, tuple[ast.AST, ast.Constant]] = {}
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and n.body:
            first = n.body[0]
            if (
                isinstance(first, ast.Expr)
                and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)
            ):
                out[first.value.lineno] = (n, first.value)
    return out


def _char_col(line: str, byte_offset: int) -> int:
    """The 0-based character column of an AST UTF-8 byte offset (ruff reports character columns)."""
    return len(line.encode("utf-8")[:byte_offset].decode("utf-8"))


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _ in _prod_diagnostics())
    assert dict(actual) == _CENSUS, (
        "production census of non-imperative function docstring summaries moved: a new finding is a new "
        "docstring whose summary opens with a non-imperative word (reword it, or add a row here on purpose); "
        f"a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals_and_directory_split():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == _TOTAL
    assert len(_CENSUS) == _FILES
    assert not [rel for rel in _CENSUS if rel.startswith("ops/fleet_kit/")], "the vendored kit carries a row"
    assert all(n >= 1 for n in _CENSUS.values())
    by_dir: Counter = Counter()
    for rel, n in _CENSUS.items():
        by_dir[_top_dir(rel)] += n
    assert dict(by_dir) == _TOP_DIRS


def test_frozen_launcher_and_byte_pinned_rows():
    """Frozen, byte-pinned and launcher rows are counted by name and never edited."""
    assert {rel: n for rel, n in _CENSUS.items() if rel in _FROZEN} == _FROZEN_ROWS
    assert {rel: n for rel, n in _CENSUS.items() if rel in _BYTE_PINNED} == _BYTE_PINNED_ROWS
    assert {rel: n for rel, n in _CENSUS.items() if rel.startswith("ops/launcher/")} == _LAUNCHER_ROWS


def _parent_of(tree: ast.Module, row: int):
    """Return (parent node, def) of the function whose docstring literal starts on ``row``."""
    for n in ast.walk(tree):
        for ch in ast.iter_child_nodes(n):
            if (
                isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef))
                and ch.body
                and isinstance(ch.body[0], ast.Expr)
                and isinstance(ch.body[0].value, ast.Constant)
                and isinstance(ch.body[0].value.value, str)
                and ch.body[0].value.lineno == row
            ):
                return n, ch
    return None


def test_every_site_is_a_function_docstring_node():
    """Each finding is exactly one function docstring literal (same span as the AST node); the splits are exact."""
    trees: dict[str, tuple[ast.Module, list[str]]] = {}
    splits: Counter = Counter()
    total = 0
    for rel, d in _prod_diagnostics():
        total += 1
        start, end = d["location"], d["end_location"]
        if rel not in trees:
            text = (REPO_ROOT / rel).read_text(encoding="utf-8")
            trees[rel] = (ast.parse(text), text.splitlines())
        tree, lines = trees[rel]
        hit = _parent_of(tree, start["row"])
        assert hit is not None, f"{rel}:{start['row']}: the finding does not start a function docstring literal"
        parent, func = hit
        const = func.body[0].value
        assert end["row"] == const.end_lineno, f"{rel}:{start['row']}: the finding ends off the docstring"
        assert start["column"] - 1 == _char_col(lines[start["row"] - 1], const.col_offset), (
            f"{rel}:{start['row']}: the finding starts off the docstring"
        )
        splits["docstring_node"] += 1
        splits["async_function" if isinstance(func, ast.AsyncFunctionDef) else "function"] += 1
        if isinstance(parent, ast.Module):
            splits["module_level"] += 1
        elif isinstance(parent, ast.ClassDef):
            splits["in_class"] += 1
        else:
            splits["nested"] += 1
        splits["decorated"] += bool(func.decorator_list)
        splits["multiline"] += const.end_lineno > const.lineno
        splits["opens_on_own_line"] += not const.value.split("\n", 1)[0].strip()
        splits["raw_prefix"] += lines[start["row"] - 1][start["column"] - 1] in ("r", "R")
    assert total == _TOTAL
    assert {k: splits.get(k, 0) for k in _SPLITS} == _SPLITS


def test_the_d401_rule_stays_unselected():
    """Pinned as a census BECAUSE ruff.toml never selects it; if it is selected, ruff itself enforces the rule."""
    cfg = tomllib.loads((REPO_ROOT / "ruff.toml").read_text(encoding="utf-8"))
    selected = cfg["lint"]["select"]
    assert not [s for s in selected if s in ("ALL", "D") or s.startswith("D4")], (
        "D401 is selected: retire this census for the rule gate"
    )


def test_census_files_report_the_same_total_directly():
    """A run over just the census files (no walk, no filter) reports the pinned total."""
    found = _ruff(sorted(_CENSUS))
    assert len(found) == _TOTAL


def test_probe_flags_a_non_imperative_summary_but_not_the_near_misses():
    """Positive control: the rule sees a descriptive first word, and not an imperative one or a non-function."""
    src = (
        "def descriptive():\n"
        '    """Returns the value."""\n'  # D401: "Returns" is not imperative
        "def imperative():\n"
        '    """Return the value."""\n'  # clean
        "class Noun:\n"
        '    """Returns nothing, but a class is never read by D401."""\n'  # clean: not a function
    )
    found = _ruff(["--stdin-filename", "probe.py", "-"], stdin=src)
    assert [d["location"]["row"] for d in found] == [2]
