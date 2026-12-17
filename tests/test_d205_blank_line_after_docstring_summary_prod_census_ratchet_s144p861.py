"""S144-P-861 - ruff D205 (no blank line between a docstring summary and its description) is pinned as an exact production census.

Measured 2026-11-13 with ``ruff --isolated --target-version py39 --select D205`` over every tracked ``.py`` that is
not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite:
3093 findings in 599 files (re-pinned at the s180 repo landing) (one rule, so one row per file). ``ruff.toml`` selects only E, F, I, UP, B and BLE, so no
pydocstyle rule runs for D205; its siblings D101 (S144-P-785), D102 (S144-P-860), D103 (S144-P-856), D107
(S144-P-804), D212 (S144-P-842), D301 and D400 / D415 (S144-P-664) each have a census, a ratchet or a zero pin, D205
had none. It is a stable rule on the pinned ruff (``--preview`` reports the same 3093). Every finding carries the
one message ``1 blank line required between summary line and description``.

What the sites are, so a reader does not have to re-derive them:

- Ruff anchors one finding on the whole docstring literal: all 3093 span exactly the first statement of a module,
  class or function body (the AST ``Constant`` node, row and column of both ends).
- By owner: 138 module docstrings, 124 class docstrings, 2812 function docstrings and 19 async function docstrings.
  143 open the literal on its own line (the opening quotes, then a newline), 26 are raw-prefixed.
- By top-level directory: core 854, tools 802, dashboard 399, ops 305, tft 222, agents 150, coaches 106, scripts 84,
  lcu 58, repo root 26, vision_server 25, app 15, game_reader 15, lib 12, mc 8, oss 4, modules 3, coach_integration 2,
  modes 2, docs 1.
- Eleven frozen files carry 59 rows (``app/_game_lifecycle.py`` 4, ``app/_health_monitor.py`` 1, ``app/_loop.py`` 4,
  ``app/_remediation.py`` 2, ``app/_state_authority.py`` 4, ``core/game_snapshot.py`` 11, ``core/log_setup.py`` 2,
  ``core/moon_proxy.py`` 2, ``lcu/lcu_client.py`` 9, ``ops/rc_dev_runtime.py`` 3, ``ops/rc_supervisor.py`` 17): counted,
  never edited. One cross-repo byte-pinned file carries a row (``ops/loop/slots.py`` 1; ``ops/loop/winmutex.py``
  none): counted, never edited. Four packaging-owned ``ops/launcher`` files carry 113 sites: counted only.

The sites are counted, not rewritten, on purpose: a mass edit that splices a blank line into 3093 docstrings across
599 files, a dozen of them frozen or byte-pinned, is churn that changes no behaviour and re-flows prose a reader
wrote as one wrapped paragraph. A NEW finding is a new docstring whose first paragraph runs into its description:
put a blank line after the summary, or add a row here on purpose.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_is_a_docstring_node`` re-reads every finding against the parsed source (the span is exactly one
  docstring literal) and pins the owner, own-line-opener and raw-prefix splits, so a site cannot change shape under a
  count that happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``).

Re-pinned at the s197 true-audit landing to the merged tree: 3091 findings in 598 files (counts quoted above are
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

_RULE = "D205"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    'agents/_minimap_bbox.py': 1,
    'agents/_supervisor_common.py': 6,
    'agents/_supervisor_ephemeral.py': 7,
    'agents/_supervisor_http.py': 11,
    'agents/agent0_gatekeeper/evaluator.py': 8,
    'agents/agent1_lead/scheduler.py': 4,
    'agents/agent2_backend/backfill_kda.py': 4,
    'agents/agent2_backend/db_migrate_kda.py': 2,
    'agents/agent2_backend/file_ingest.py': 1,
    'agents/agent2_backend/game_ingest.py': 4,
    'agents/agent2_backend/migration_rewind.py': 1,
    'agents/agent2_backend/pipeline/orchestrator.py': 6,
    'agents/agent2_backend/win_reconcile.py': 1,
    'agents/agent2_backend/ws_server.py': 4,
    'agents/agent4_coach_mentor/advisory_sweeper.py': 1,
    'agents/agent4_coach_mentor/analyzer.py': 1,
    'agents/agent4_coach_mentor/cold_streak_detector.py': 5,
    'agents/agent4_coach_mentor/insight_detector.py': 5,
    'agents/agent4_coach_mentor/ui_applier.py': 2,
    'agents/agent5_ui/champion_fallback.py': 5,
    'agents/agent7_context/input_parser.py': 4,
    'agents/agent7_context/ui_feedback.py': 1,
    'agents/agent7_context/warm_session.py': 6,
    'agents/daemon_slayer/_ability_wiki_damage_registry.py': 1,
    'agents/daemon_slayer/_ad_axis_ability.py': 1,
    'agents/daemon_slayer/_effects_types.py': 1,
    'agents/daemon_slayer/_extra_shot_overrides.py': 1,
    'agents/daemon_slayer/_passive_damage_overrides.py': 1,
    'agents/daemon_slayer/_passive_heal_overrides.py': 1,
    'agents/daemon_slayer/_passive_health_overrides.py': 1,
    'agents/daemon_slayer/_passive_revive_overrides.py': 2,
    'agents/daemon_slayer/_passive_shield_overrides.py': 1,
    'agents/daemon_slayer/_per_spell_cc.py': 1,
    'agents/daemon_slayer/_rank_mage.py': 1,
    'agents/daemon_slayer/_registries.py': 2,
    'agents/daemon_slayer/abilities.py': 1,
    'agents/daemon_slayer/augments.py': 3,
    'agents/daemon_slayer/boot_utility.py': 2,
    'agents/daemon_slayer/burst.py': 1,
    'agents/daemon_slayer/cast_propensity.py': 1,
    'agents/daemon_slayer/data_loader.py': 2,
    'agents/daemon_slayer/dps_sweep.py': 1,
    'agents/daemon_slayer/dsp_live_consumers.py': 1,
    'agents/daemon_slayer/effects.py': 2,
    'agents/daemon_slayer/ehp.py': 1,
    'agents/daemon_slayer/enemy_runes.py': 6,
    'agents/daemon_slayer/engine.py': 2,
    'agents/daemon_slayer/focus_board.py': 1,
    'agents/daemon_slayer/onhit_dps.py': 1,
    'agents/daemon_slayer/rank.py': 3,
    'agents/daemon_slayer/rune_procs.py': 1,
    'agents/daemon_slayer/scenario_matrix.py': 1,
    'agents/daemon_slayer/server.py': 6,
    'agents/daemon_slayer/summoners.py': 3,
    'agents/daemon_slayer/ult_rates.py': 1,
    'agents/supervisor.py': 7,
    'app/_game_lifecycle.py': 4,
    'app/_health_monitor.py': 1,
    'app/_loop.py': 4,
    'app/_remediation.py': 2,
    'app/_state_authority.py': 4,
    'coach_integration/_coach.py': 1,
    'coach_integration/_sr_prompt.py': 1,
    'coaches/__init__.py': 1,
    'coaches/_adaptation_common.py': 1,
    'coaches/_arena_item_advisor.py': 10,
    'coaches/_base_coach.py': 7,  # S144-P-1105: the dead :2999 reader docstring
    'coaches/adaptation_hint_aggregates.py': 8,
    'coaches/adaptation_hint_champion.py': 3,
    'coaches/adaptation_hint_digest.py': 2,
    'coaches/adaptation_hint_session.py': 4,
    'coaches/adaptation_hint_temporal.py': 4,
    'coaches/aram_coach.py': 3,
    'coaches/arena_coach.py': 5,
    'coaches/brawl_coach.py': 2,
    'coaches/champ_pool_recommender.py': 11,
    'coaches/champ_select_coach.py': 10,
    'coaches/experimental_builder.py': 10,
    'coaches/feedback.py': 1,
    'coaches/loadout_resolver.py': 4,
    'coaches/replay_coach.py': 6,
    'coaches/rune_pages.py': 3,
    'coaches/sr_coach.py': 2,
    'coaches/sr_draft_profile.py': 7,
    'coaches/sr_user_builds.py': 6,
    'coaches/tft_coach.py': 1,
    'composition_advisor.py': 5,
    'core/aftergame_summary.py': 3,
    'core/anthropic_client.py': 1,
    'core/anvil_shadow.py': 6,
    'core/aram_balance_context.py': 9,
    'core/aram_coach_shadow.py': 3,
    'core/aram_comp_verdict.py': 3,
    'core/aram_item_interaction.py': 2,
    'core/aram_item_interaction_context.py': 1,
    'core/aram_tenacity_context.py': 7,
    'core/archetype_mismatch.py': 5,
    'core/archetype_picks.py': 8,
    'core/arena_coach_shadow.py': 6,
    'core/augment_external_source.py': 17,
    'core/augment_recommender.py': 5,
    'core/augment_shadow.py': 7,
    'core/base_worker.py': 6,
    'core/benchmarks.py': 5,
    'core/branch_review.py': 7,
    'core/build_order.py': 4,
    'core/build_order_precompute.py': 9,
    'core/build_order_variants.py': 4,
    'core/build_planner/champ_kit_data.py': 5,
    'core/build_planner/fed_threat.py': 4,
    'core/build_planner/kit_synergy.py': 2,
    'core/build_planner/relax.py': 5,
    'core/build_planner/replan.py': 1,
    'core/build_planner_legality.py': 2,
    'core/carry_benchmarks.py': 7,
    'core/carry_share.py': 1,
    'core/cc_threat.py': 1,
    'core/champ_select_advisor_deterministic.py': 8,
    'core/champ_select_shadow.py': 3,
    'core/champion_info_overrides.py': 2,
    'core/champion_movespeed.py': 7,
    'core/coach_choices.py': 1,
    'core/coach_registry.py': 1,
    'core/coach_trace.py': 6,
    'core/coaching_data_lock.py': 7,
    'core/coaching_payload.py': 1,
    'core/coaching_timestamps.py': 1,
    'core/comp_coverage.py': 3,
    'core/config_validator.py': 3,
    'core/cost_tracker.py': 11,
    'core/daemon_slayer_client.py': 8,
    'core/daemon_slayer_resolver.py': 2,
    'core/damage_mix.py': 2,
    'core/data_retention.py': 1,
    'core/death_patterns_loader.py': 2,
    'core/death_recap.py': 7,
    'core/decision_detector.py': 18,
    'core/defensive_picks.py': 3,
    'core/disk_guard.py': 3,
    'core/draft_elo.py': 1,
    'core/draft_meta_freshness.py': 1,
    'core/draft_score.py': 8,
    'core/ds_calibration.py': 3,
    'core/ds_capability_gap.py': 4,
    'core/duration_winrate.py': 1,
    'core/edge_watcher.py': 1,
    'core/enemy_aware_stats.py': 2,
    'core/event_callouts.py': 5,
    'core/event_patterns.py': 1,
    'core/failed_load_gate.py': 1,
    'core/feature_policy.py': 7,
    'core/focus_board_live.py': 11,
    'core/game_snapshot.py': 11,
    'core/game_window.py': 6,
    'core/heal_threat.py': 2,
    'core/highlight_reel.py': 4,
    'core/hotkeys.py': 1,
    'core/http_head_deadline.py': 1,
    'core/http_host_gate.py': 5,
    'core/hud_settings.py': 7,
    'core/hz_build_shadow.py': 5,
    'core/item_wpa.py': 2,
    'core/laning_cv_overrides.py': 2,
    'core/laning_scenario_precompute.py': 8,
    'core/laning_verdicts.py': 4,
    'core/lcu_events.py': 2,
    'core/lcu_pool.py': 8,
    'core/lcu_ranked.py': 1,
    'core/lead_projection.py': 11,
    'core/league_settings.py': 3,
    'core/live_benchmark_band.py': 6,
    'core/live_event_hub.py': 1,
    'core/live_item_tape.py': 8,
    'core/live_item_tape_store.py': 10,
    'core/live_metrics.py': 6,
    'core/liveclient_cache.py': 6,
    'core/log_retention.py': 1,
    'core/log_rotation.py': 9,
    'core/log_scrub.py': 3,
    'core/log_setup.py': 2,
    'core/macro_context.py': 5,
    'core/macro_decision_tree.py': 8,
    'core/macro_response_shadow.py': 5,
    'core/match_db.py': 4,
    'core/match_metrics.py': 10,
    'core/mayhem_augment_source.py': 6,
    'core/mayhem_detect.py': 1,
    'core/meta_crawl.py': 5,
    'core/metric_streamer.py': 4,
    'core/metrics_cache.py': 9,
    'core/mia_reachability.py': 3,
    'core/minimap_blob_detect.py': 12,
    'core/minimap_districts.py': 9,
    'core/minimap_geometry.py': 1,
    'core/minimap_identity.py': 7,
    'core/minimap_presence.py': 6,
    'core/moment_marks.py': 4,
    'core/moon_proxy.py': 2,
    'core/next_buy_fallback.py': 1,
    'core/obj_participation.py': 1,
    'core/objective_playbook.py': 1,
    'core/objective_playbook_shadow.py': 5,
    'core/obs_frame_source.py': 8,
    'core/obs_publisher.py': 16,
    'core/obs_recorder.py': 9,
    'core/op_score_curve.py': 1,
    'core/opening_tendency.py': 7,
    'core/operator_notify.py': 3,
    'core/patch_impact.py': 3,
    'core/perf_curve.py': 1,
    'core/personal_build_wr.py': 1,
    'core/player_gpi.py': 7,
    'core/polled_json.py': 5,
    'core/post_game_score.py': 13,
    'core/precomputed_anvil_advisor.py': 3,
    'core/precomputed_build_coach.py': 5,
    'core/precomputed_laning_coach.py': 1,
    'core/prompt_sanitize.py': 3,
    'core/rank_tier_bench.py': 9,
    'core/rank_tier_source.py': 11,
    'core/raw_documents.py': 4,
    'core/recycle_bin.py': 3,
    'core/relay_age.py': 2,
    'core/replay_camera.py': 4,
    'core/replay_history.py': 5,
    'core/replay_seek.py': 3,
    'core/resolved_wr.py': 2,
    'core/resource_manager.py': 4,
    'core/riot_api.py': 6,
    'core/riot_api_cache.py': 2,
    'core/rofl_archive.py': 7,
    'core/role_bracket_bench.py': 5,
    'core/rune_wpa.py': 8,
    'core/safe_coach_output.py': 1,
    'core/screen_grab.py': 3,
    'core/self_cast_log.py': 11,
    'core/session_hygiene.py': 5,
    'core/sgp_client.py': 6,
    'core/skill_point_tracker.py': 9,
    'core/skill_wpa.py': 4,
    'core/smoothed_rates_101qq.py': 6,
    'core/snowball_elasticity.py': 7,
    'core/sr_aram_worker.py': 2,
    'core/summoner_spell_wpa.py': 7,
    'core/synergy_external_source.py': 9,
    'core/tft_stage_gate.py': 5,
    'core/tft_worker.py': 7,
    'core/theme.py': 1,
    'core/version.py': 1,
    'core/vision_profiles.py': 17,
    'core/vision_routing.py': 8,
    'core/vision_template_match.py': 11,
    'core/vision_tesseract.py': 14,
    'core/vision_token.py': 2,
    'core/vision_tracker.py': 3,
    'core/vod_alignment.py': 2,
    'core/ward_cue.py': 1,
    'core/ward_events.py': 3,
    'core/zoi_influence.py': 9,
    'dashboard/_adaptation_latch.py': 1,
    'dashboard/_champ_select.py': 1,
    'dashboard/_champ_select_deterministic.py': 6,
    'dashboard/_context.py': 1,
    'dashboard/_cs_retention.py': 1,
    'dashboard/_deterministic_coaching.py': 21,
    'dashboard/_diagnostics.py': 1,
    'dashboard/_dispatch.py': 2,
    'dashboard/_handler.py': 3,
    'dashboard/_lcu_inprocess.py': 3,
    'dashboard/_liveclient.py': 5,
    'dashboard/_party_mains.py': 6,
    'dashboard/_screen_read.py': 4,
    'dashboard/_state_builder.py': 6,
    'dashboard/_static.py': 3,
    'dashboard/_vision_watchdog.py': 4,
    'dashboard/_writers.py': 2,
    'dashboard/api_schema.py': 1,
    'dashboard/builders.py': 2,
    'dashboard/builders_home.py': 9,
    'dashboard/builders_last_match.py': 3,
    'dashboard/builders_lcu_enrich.py': 5,
    'dashboard/routes_adaptive_summoners.py': 6,
    'dashboard/routes_aram_balance.py': 2,
    'dashboard/routes_archetype.py': 2,
    'dashboard/routes_ban_suggestions.py': 5,
    'dashboard/routes_bench_rank_tier.py': 4,
    'dashboard/routes_bench_role_bracket.py': 1,
    'dashboard/routes_build_plan.py': 5,
    'dashboard/routes_cc_blended_ehp_threat.py': 3,
    'dashboard/routes_cc_conditional_pressure.py': 2,
    'dashboard/routes_cc_pairing.py': 2,
    'dashboard/routes_champ_benchmarks.py': 3,
    'dashboard/routes_champions.py': 1,
    'dashboard/routes_coach.py': 5,
    'dashboard/routes_diag.py': 2,
    'dashboard/routes_dictionary.py': 6,
    'dashboard/routes_draft_elo.py': 1,
    'dashboard/routes_draft_score.py': 7,
    'dashboard/routes_ds_combo.py': 3,
    'dashboard/routes_ds_knobs.py': 7,
    'dashboard/routes_ds_matchup.py': 2,
    'dashboard/routes_ds_profile.py': 7,
    'dashboard/routes_ds_relscore.py': 6,
    'dashboard/routes_ds_statcheck.py': 4,
    'dashboard/routes_ds_sweep.py': 5,
    'dashboard/routes_duo_synergy.py': 8,
    'dashboard/routes_events.py': 1,
    'dashboard/routes_history.py': 3,
    'dashboard/routes_item_wpa.py': 3,
    'dashboard/routes_last_match.py': 8,
    'dashboard/routes_loadout.py': 1,
    'dashboard/routes_lobby_aux.py': 14,
    'dashboard/routes_loop_monitor.py': 4,
    'dashboard/routes_loop_status.py': 1,
    'dashboard/routes_moon_sync.py': 8,
    'dashboard/routes_ops_panels.py': 1,
    'dashboard/routes_peel_priority.py': 2,
    'dashboard/routes_personal_vs.py': 6,
    'dashboard/routes_pickban.py': 31,
    'dashboard/routes_playstyle_labels.py': 2,
    'dashboard/routes_post_game_rubric.py': 1,
    'dashboard/routes_post_game_wpa.py': 4,
    'dashboard/routes_recordings.py': 1,
    'dashboard/routes_replay_events.py': 14,
    'dashboard/routes_rune_wpa.py': 3,
    'dashboard/routes_scouting.py': 5,
    'dashboard/routes_session_hygiene.py': 2,
    'dashboard/routes_skill_wpa.py': 3,
    'dashboard/routes_spike_curve.py': 11,
    'dashboard/routes_spike_markers.py': 2,
    'dashboard/routes_sr_user_builds.py': 1,
    'dashboard/routes_state.py': 13,
    'dashboard/routes_summspell_wpa.py': 3,
    'dashboard/routes_team_context.py': 12,
    'dashboard/routes_tft.py': 22,
    'dashboard/routes_vision_calibrator.py': 17,
    'dashboard/server.py': 7,
    'docs/_rsc_score/tally_ab.py': 1,
    'game_reader/mode_router.py': 1,
    'game_reader/poller.py': 4,
    'game_reader/snapshot_normalizer.py': 10,
    'item_advisor.py': 4,
    'lcu/champ_select_shape.py': 2,
    'lcu/draft_log.py': 2,
    'lcu/lcu_client.py': 9,
    'lcu/lcu_postgame_collector.py': 24,
    'lcu/lcu_pregame.py': 4,
    'lcu/lcu_rune_writer.py': 15,
    'lcu/lockfile_notice.py': 1,
    'lcu/snapshot_shape.py': 1,
    'lib/ddragon/fetch.py': 1,
    'lib/game_data/build.py': 1,
    'lib/game_data/fetch.py': 1,
    'lib/http/client.py': 4,
    'lib/icons/downloader.py': 3,
    'lib/rewind_live_writer.py': 1,
    'lib/scrapers/_base.py': 1,
    'mc/handler.py': 1,
    'mc/server.py': 7,
    'modes/shared_vision.py': 2,
    'modules/cache_engine.py': 3,
    'ops/audit/ds_perm_swarm/cross_eval_loader.py': 1,
    'ops/audit/ds_perm_swarm/run_consolidate.py': 1,
    'ops/audit/ds_perm_swarm/run_harness.py': 1,
    'ops/audit/ds_perm_swarm/win_anchor.py': 1,
    'ops/audit/item_pen_drift_check.py': 1,
    'ops/audit/lolmath_ds_sweep/g5_live_rank_probe.py': 1,
    'ops/audit/p2w5h2_partition.py': 1,
    'ops/audit/p6g4_regen.py': 1,
    'ops/audit/p7_arena_boots_regen.py': 3,
    'ops/launcher/first_run.py': 28,
    'ops/launcher/service_host.py': 27,
    'ops/launcher/update_cycle.py': 23,
    'ops/launcher/updater.py': 35,
    'ops/loop/adjudicator.py': 3,
    'ops/loop/drain_waves_2_3.py': 9,
    'ops/loop/executor.py': 5,
    'ops/loop/fleet_route.py': 9,
    'ops/loop/headless_env.py': 1,
    'ops/loop/inbox_tick.py': 15,
    'ops/loop/lane_backoff.py': 8,
    'ops/loop/lane_launcher.py': 5,
    'ops/loop/lane_model_log.py': 5,
    'ops/loop/lane_progress.py': 3,
    'ops/loop/lane_run_ledger.py': 16,
    'ops/loop/lane_status_landdue.py': 3,
    'ops/loop/lane_sync.py': 3,
    'ops/loop/lanes.py': 9,
    'ops/loop/loop_controller.py': 13,
    'ops/loop/proc_tree.py': 7,
    'ops/loop/queue_loop.py': 1,
    'ops/loop/repo_review.py': 8,
    'ops/loop/scratch_root.py': 1,
    'ops/loop/slots.py': 1,
    'ops/loop/steer.py': 2,
    'ops/loop/usage_cause.py': 7,
    'ops/rc_dev_runtime.py': 3,
    'ops/rc_incident_log.py': 1,
    'ops/rc_self_monitor.py': 2,
    'ops/rc_state_validator.py': 8,
    'ops/rc_supervisor.py': 17,
    'ops/rc_transactional_deploy.py': 13,
    'oss/win32_atomic_io/src/win32_atomic_io/_atomic.py': 4,
    'performance_tracker.py': 16,
    'role_profiles.py': 1,
    'scripts/audit_ddragon_items.py': 3,
    'scripts/build_carry_benchmarks.py': 1,
    'scripts/build_champ_kda.py': 1,
    'scripts/build_champion_benchmarks.py': 1,
    'scripts/build_spell_cast_rates.py': 1,
    'scripts/cache_ddragon_assets.py': 5,
    'scripts/champion_drift_alerts.py': 4,
    'scripts/data_pipeline.py': 1,
    'scripts/discover_champion_codes.py': 4,
    'scripts/download_aram_icons.py': 1,
    'scripts/extract_champion_profiles.py': 1,
    'scripts/fetch_cdragon_tft.py': 7,
    'scripts/fetch_external_tft_meta.py': 1,
    'scripts/fetch_tft_icons.py': 3,
    'scripts/merge_refresh_builds.py': 2,
    'scripts/postmortem_analyze.py': 1,
    'scripts/probe_missing_codes.py': 1,
    'scripts/prune_synthetic_matches.py': 1,
    'scripts/repair_tft_match_rows.py': 14,
    'scripts/retrofill_match_metrics.py': 1,
    'scripts/rewind_catchup.py': 8,
    'scripts/rewind_dedup_children.py': 5,
    'scripts/rewind_timeline_backfill.py': 1,
    'scripts/team_planner_sync.py': 3,
    'scripts/tft_patch_delta.py': 10,
    'scripts/validate_build_data.py': 1,
    'scripts/wakeup_prune.py': 2,
    'tft/assets/icon_cache.py': 5,
    'tft/cv/ocr_fields.py': 10,
    'tft/engine/compare.py': 1,
    'tft/engine/comps.py': 5,
    'tft/engine/milestones.py': 7,
    'tft/engine/recommend.py': 5,
    'tft/local_player.py': 8,
    'tft/placement_aggregator.py': 5,
    'tft/rounds/accuracy.py': 5,
    'tft/rounds/ground_truth.py': 13,
    'tft/rounds/store.py': 21,
    'tft/sources/__init__.py': 1,
    'tft/sources/eog_file.py': 9,
    'tft/sources/tft_log.py': 8,
    'tft/tft_coach_engine.py': 12,
    'tft/tft_data.py': 3,
    'tft/tft_final_board.py': 12,
    'tft/tft_live_analysis.py': 8,
    'tft/tft_ocr_reader.py': 6,
    'tft/tft_pbe_data.py': 1,
    'tft/tft_placement.py': 16,
    'tft/tft_prompt.py': 3,
    'tft/tft_roll_odds.py': 1,
    'tft/tft_scouting.py': 16,
    'tft/tft_set.py': 8,
    'tft/tft_standalone.py': 21,
    'tft/tft_state_reader.py': 9,
    'tft/tft_vision_reader.py': 4,
    'tools/_perseus_rpc.py': 1,
    'tools/anvil_shadow_probe.py': 2,
    'tools/aram_shadow_report.py': 9,
    'tools/arena_shadow_report.py': 6,
    'tools/ascii_rule.py': 1,
    'tools/atlas_fonts.py': 2,
    'tools/backfill_home_items_from_rewind.py': 6,
    'tools/backfill_match_ingest_misattribution.py': 11,
    'tools/backup_irreplaceable.py': 7,
    'tools/bootstrap_env_check.py': 2,
    'tools/bot_merge_check.py': 3,
    'tools/build_installer.py': 1,
    'tools/build_portable.py': 10,
    'tools/build_python_embed.py': 2,
    'tools/caveman_default.py': 1,
    'tools/champ_select_shadow_report.py': 12,
    'tools/champion_loadout_align.py': 6,
    'tools/champion_loadout_autogen.py': 2,
    'tools/champion_loadout_cleanup_pollution_item213.py': 2,
    'tools/champion_loadout_collapse_to_paths.py': 2,
    'tools/champion_loadout_sweep_item_s8.py': 1,
    'tools/champion_loadout_validate_meta.py': 3,
    'tools/ci_impact_selector.py': 3,
    'tools/ci_watchdog.py': 6,
    'tools/citation_audit.py': 2,
    'tools/compare_101qq_vs_ddragon.py': 2,
    'tools/cost_health_watchdog.py': 3,
    'tools/daemon_slayer_abilities_extract.py': 3,
    'tools/daemon_slayer_build_orders_generate.py': 2,
    'tools/daemon_slayer_cdragon_ratio_extract.py': 5,
    'tools/daemon_slayer_cdragon_spell_extract.py': 4,
    'tools/daemon_slayer_extract.py': 3,
    'tools/det_coach_shadow_report.py': 14,
    'tools/dev_cli.py': 4,
    'tools/ds_cdragon_drift_audit.py': 1,
    'tools/ds_cond_pair_prefilter.py': 2,
    'tools/ds_cross_eval/probe_champion.py': 3,
    'tools/ds_execute_prefilter.py': 2,
    'tools/ds_feed_watch.py': 1,
    'tools/ds_matchdb_mcp_server.py': 5,
    'tools/ds_wiki_staleness_check.py': 1,
    'tools/edit_lint_check.py': 1,
    'tools/freeze_witness.py': 1,
    'tools/gated_b29_window_parity.py': 2,
    'tools/gated_bench_swap_probe.py': 1,
    'tools/gated_g101_cs_cards.py': 1,
    'tools/gated_g103_cc_pressure.py': 1,
    'tools/gated_g238_top_pick_flip.py': 2,
    'tools/gated_g239_wave_clock.py': 1,
    'tools/gated_g246_killer_readers.py': 3,
    'tools/gated_g303_variant_reach.py': 1,
    'tools/gated_g311_cc_blended_chip.py': 1,
    'tools/gated_g412_capgap_chip.py': 2,
    'tools/gated_g416_counter_chips.py': 3,
    'tools/gated_g417_onhit_render.py': 1,
    'tools/gated_g423_base_capture.py': 1,
    'tools/gated_g424_calib_ready.py': 4,
    'tools/gated_g5_focus_layout.py': 2,
    'tools/gated_live_probe.py': 2,
    'tools/gated_lx01_draft_check.py': 9,
    'tools/gated_lx02_payload_check.py': 1,
    'tools/gated_lx04_cast_check.py': 4,
    'tools/gated_lx05_tape_check.py': 7,
    'tools/gated_lx07_recap_check.py': 2,
    'tools/gated_lx09_mark_check.py': 2,
    'tools/gated_tft15_planner.py': 4,
    'tools/gated_tls_2999_probe.py': 3,
    'tools/hotfix_ranged_only_melee_loadouts.py': 1,
    'tools/hotfix_thin_aram_adc_item275.py': 1,
    'tools/hotfix_thin_aram_pollution_item276.py': 1,
    'tools/hotfix_zaahen_loadout_item277.py': 1,
    'tools/hotkey_listener.py': 10,
    'tools/hz_mismatch_diagnose.py': 13,
    'tools/hz_shadow_arena_contamination.py': 1,
    'tools/hz_shadow_report.py': 13,
    'tools/ignored_prune_manifest.py': 2,
    'tools/inbox_responder_export.py': 5,
    'tools/landing_sampler.py': 10,
    'tools/lane_usage_median.py': 1,
    'tools/lcu_agent.py': 23,
    'tools/lcu_push_watcher.py': 2,
    'tools/live_benchmark_band_report.py': 2,
    'tools/live_flip_watcher.py': 2,
    'tools/live_write_tracer.py': 3,
    'tools/liveclient_relay.py': 1,
    'tools/macro_response_shadow_report.py': 10,
    'tools/md_guard_selector.py': 19,
    'tools/migrate_abilities_nested_hp_s223.py': 2,
    'tools/migrate_abilities_unit_variants_s224.py': 1,
    'tools/moon_sync_poller.py': 6,
    'tools/objective_playbook_shadow_report.py': 10,
    'tools/ocr_shadow_report.py': 5,
    'tools/outbound_reciprocity_check.py': 1,
    'tools/phase_watcher.py': 7,
    'tools/precommit_gate.py': 9,
    'tools/probe_101qq_hero_rank_double.py': 7,
    'tools/progress_watch.py': 17,
    'tools/ratchet_rules_union.py': 11,
    'tools/rc_facts.py': 14,
    'tools/recover_match_via_match_v5.py': 3,
    'tools/regen_ranged_marksman_builds_item213.py': 3,
    'tools/repair_spend_ledger.py': 3,
    'tools/repin_subagent_cli.py': 3,
    'tools/replay_build_order_validate.py': 8,
    'tools/replay_laning_verdict_validate.py': 7,
    'tools/replay_matchup_validate.py': 1,
    'tools/rm_id_registry.py': 1,
    'tools/rofl_archiver.py': 1,
    'tools/run_packaged_smoke.py': 8,
    'tools/run_phase2_perf.py': 1,
    'tools/run_phase2_smoke.py': 1,
    'tools/run_phase3_snapshot_regressions.py': 1,
    'tools/scheduled_boot_verify.py': 1,
    'tools/screen_agent.py': 7,
    'tools/session_checklist.py': 5,
    'tools/session_steer.py': 1,
    'tools/shadow_archive_split.py': 2,
    'tools/sibling_name_sweep.py': 14,
    'tools/sibling_sweep_ci.py': 3,
    'tools/slice_orchestrator.py': 1,
    'tools/slot_bucket_audit.py': 4,
    'tools/spec_watch.py': 1,
    'tools/start_daemon_slayer.py': 1,
    'tools/stop_claim_gate.py': 264,
    'tools/strip_smart_quotes.py': 1,
    'tools/strip_u2500.py': 1,
    'tools/text_first_guard.py': 2,
    'tools/tft_cv_accuracy.py': 7,
    'tools/truth_gate.py': 6,
    'tools/upstream_drift_check.py': 3,
    'tools/vision_atlas_validate.py': 3,
    'vision_server/__init__.py': 1,
    'vision_server/_frame.py': 9,
    'vision_server/_http.py': 2,
    'vision_server/_inference.py': 2,
    'vision_server/_pool.py': 3,
    'vision_server/_reap.py': 4,
    'vision_server/_relay.py': 4,
}

_TOTAL = 3087
_FILES = 598
_TOP_DIRS = {
    '<root>': 26,
    'agents': 151,
    'app': 15,
    'coach_integration': 2,
    'coaches': 111,
    'core': 851,
    'dashboard': 395,
    'docs': 1,
    'game_reader': 15,
    'lcu': 58,
    'lib': 12,
    'mc': 8,
    'modes': 2,
    'modules': 3,
    'ops': 302,
    'oss': 4,
    'scripts': 84,
    'tft': 223,
    'tools': 799,
    'vision_server': 25,
}
_SPLITS = {
    "docstring_node": 3087, "module": 138, "class": 123, "function": 2807, "async_function": 19,
    "opens_on_own_line": 142, "raw_prefix": 26,
}

# The frozen files (counted, never edited), the cross-repo byte-pinned files and the launcher.
_FROZEN_ROWS = {
    "app/_game_lifecycle.py": 4, "app/_health_monitor.py": 1, "app/_loop.py": 4, "app/_remediation.py": 2,
    "app/_state_authority.py": 4, "core/game_snapshot.py": 11, "core/log_setup.py": 2, "core/moon_proxy.py": 2,
    "lcu/lcu_client.py": 9, "ops/rc_dev_runtime.py": 3, "ops/rc_supervisor.py": 17,
}
_FROZEN = {
    "main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
    "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/__init__.py", "app/_loop.py", "app/_health_monitor.py",
    "app/_remediation.py", "app/_state_authority.py", "app/_overlay_manager.py", "app/_game_lifecycle.py",
}
_BYTE_PINNED = {"ops/loop/slots.py", "ops/loop/winmutex.py"}
_BYTE_PINNED_ROWS = {"ops/loop/slots.py": 1}
_LAUNCHER_ROWS = {
    "ops/launcher/first_run.py": 28, "ops/launcher/service_host.py": 27, "ops/launcher/update_cycle.py": 23,
    "ops/launcher/updater.py": 35,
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
        "production census of docstrings with no blank line after the summary moved: a new finding is a new "
        "docstring whose summary runs into its description (add the blank line, or add a row here on purpose); "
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


def test_every_site_is_a_docstring_node():
    """Each finding is exactly one docstring literal (same span as the AST node); the shape splits are exact."""
    trees: dict[str, tuple[dict, list[str]]] = {}
    splits: Counter = Counter()
    total = 0
    for rel, d in _prod_diagnostics():
        total += 1
        start, end = d["location"], d["end_location"]
        if rel not in trees:
            text = (REPO_ROOT / rel).read_text(encoding="utf-8")
            trees[rel] = (_docstring_owners(ast.parse(text)), text.splitlines())
        owners, lines = trees[rel]
        hit = owners.get(start["row"])
        assert hit is not None, f"{rel}:{start['row']}: the finding does not start a docstring literal"
        owner, const = hit
        assert end["row"] == const.end_lineno, f"{rel}:{start['row']}: the finding ends off the docstring"
        assert start["column"] - 1 == _char_col(lines[start["row"] - 1], const.col_offset), (
            f"{rel}:{start['row']}: the finding starts off the docstring"
        )
        splits["docstring_node"] += 1
        if isinstance(owner, ast.Module):
            splits["module"] += 1
        elif isinstance(owner, ast.ClassDef):
            splits["class"] += 1
        elif isinstance(owner, ast.AsyncFunctionDef):
            splits["async_function"] += 1
        else:
            splits["function"] += 1
        splits["opens_on_own_line"] += not const.value.split("\n", 1)[0].strip()
        splits["raw_prefix"] += lines[start["row"] - 1][start["column"] - 1] in ("r", "R")
    assert total == _TOTAL
    assert {k: splits.get(k, 0) for k in _SPLITS} == _SPLITS


def test_the_d205_rule_stays_unselected():
    """Pinned as a census BECAUSE ruff.toml never selects it; if it is selected, ruff itself enforces the rule."""
    cfg = tomllib.loads((REPO_ROOT / "ruff.toml").read_text(encoding="utf-8"))
    selected = cfg["lint"]["select"]
    assert not [s for s in selected if s in ("ALL", "D") or s.startswith("D2")], (
        "D205 is selected: retire this census for the rule gate"
    )


def test_census_files_report_the_same_total_directly():
    """A run over just the census files (no walk, no filter) reports the pinned total."""
    found = _ruff(sorted(_CENSUS))
    assert len(found) == _TOTAL


def test_probe_flags_a_summary_that_runs_into_its_description_but_not_the_near_misses():
    """Positive control: the rule sees a docstring with no blank line after the summary, and not the near misses."""
    src = (
        "def runs_on():\n"
        '    """Summary line.\n'  # D205: the next line is not blank
        "    Description straight after.\n"
        '    """\n'
        "def spaced():\n"
        '    """Summary line.\n'  # clean: a blank line follows
        "\n"
        "    Description after a blank line.\n"
        '    """\n'
        "def one_liner():\n"
        '    """Just a summary."""\n'  # clean: nothing to separate
    )
    found = _ruff(["--stdin-filename", "probe.py", "-"], stdin=src)
    assert [d["location"]["row"] for d in found] == [2]
