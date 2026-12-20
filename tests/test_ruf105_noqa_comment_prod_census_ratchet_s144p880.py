"""S144-P-880 - ruff RUF105 (a ``noqa`` comment where a ``ruff: ignore`` comment reads, a preview rule) is pinned as an exact production census.

Measured 2026-11-13 with ``ruff --isolated --preview --target-version py39 --select RUF105`` (ruff 0.17.3, the CI pin)
over every tracked ``.py`` that is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored
``ops/fleet_kit`` and the agent3 suite: 2414 findings in 594 files (re-pinned at the s180 repo landing), one message ("`noqa` comment used instead of
`ruff: ignore`"), and no test named the rule (``ruff.toml`` does not select it and the stable rule set reports nothing
for it). It is the one rule that counts every inline suppression directive in the tree, so the census doubles as a
suppression ratchet. Ruff anchors one finding on the ``# noqa: ...`` comment, from the ``#`` to the end of the
directive. The shapes, read from the source lines:

- every directive is a trailing comment (code before it on the line) and names at least one rule code; no bare
  ``# noqa`` exists in production code. 2312 name one code and 19 name two.
- 21 distinct codes: ``BLE001`` 1802 (a deliberate broad handler), ``E402`` 395 (an import after ``sys.path`` setup),
  ``PLC0415`` 88 (a lazy import), ``F401`` 31 (a re-export or probe import), and 17 other codes with 1 to 7 each.
- 16 findings sit in frozen or packaged-app modules (``app/_game_lifecycle.py`` 2, ``lcu/lcu_client.py`` 1,
  ``ops/rc_supervisor.py`` 3 and three ``ops/launcher`` files 10): counted, never edited, pinned by name.

The sites are counted, not rewritten: ``ruff: ignore`` is a ruff-0.17-only spelling, the tree still runs older ruff in
places (and ``# noqa`` is read by other tools), and rewriting 2414 comments would touch frozen and packaging files for
no behaviour gain. A NEW suppression is a new finding: fix the code, or add or bump a row here on purpose.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_finding_is_a_trailing_coded_noqa_directive`` reads the source line at each finding position.
- The rule is preview-only: ``test_rule_is_preview_only`` fails if a stable ruff starts reporting it, so a promoted
  rule is re-measured instead of silently double-counted.

Test code is not pinned. The run uses NO config (``--isolated``). Run it under the CI ruff (0.17.3); a different ruff
may count differently (S144-P-874 measured the same trap for E272).

Re-pinned at the s197 true-audit landing to the merged tree: 2400 findings in 602 files (counts quoted above are
earlier measurements; the pinned constants below are authoritative).
"""
from __future__ import annotations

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

_RULES = "RUF105"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")
_RESERVED = ("ops/launcher/", "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/", "lcu/lcu_client.py",
             "main.py", "core/log_setup.py", "core/moon_proxy.py", "core/game_snapshot.py")

# repo-relative file -> exact production finding count.
_CENSUS = {
    'agents/_supervisor_common.py': 1,
    'agents/_supervisor_http.py': 25,
    'agents/agent0_gatekeeper/evaluator.py': 1,
    'agents/agent1_lead/scheduler.py': 1,
    'agents/agent2_backend/file_ingest.py': 5,
    'agents/agent2_backend/ws_server.py': 1,
    'agents/agent4_coach_mentor/advisory_sweeper.py': 2,
    'agents/agent4_coach_mentor/analyzer.py': 1,
    'agents/agent4_coach_mentor/cold_streak_detector.py': 1,
    'agents/agent4_coach_mentor/insight_detector.py': 1,
    'agents/agent7_context/input_parser.py': 2,
    'agents/agent7_context/ui_feedback.py': 2,
    'agents/agent7_context/warm_session.py': 2,
    'agents/daemon_slayer/_hsp_amp.py': 1,
    'agents/daemon_slayer/_item_ally_grant.py': 7,
    'agents/daemon_slayer/_item_health_stack.py': 4,
    'agents/daemon_slayer/_item_resist_grants.py': 7,
    'agents/daemon_slayer/_kit_penetration.py': 1,
    'agents/daemon_slayer/_lifeline_target_shield.py': 6,
    'agents/daemon_slayer/_passive_as_lock_overrides.py': 4,
    'agents/daemon_slayer/_passive_as_overrides.py': 5,
    'agents/daemon_slayer/_passive_damage_overrides.py': 6,
    'agents/daemon_slayer/_rune_flat_mitigation.py': 4,
    'agents/daemon_slayer/_rune_health_grants.py': 4,
    'agents/daemon_slayer/_rune_offense_grants.py': 2,
    'agents/daemon_slayer/_rune_resist_grants.py': 7,
    'agents/daemon_slayer/_rune_self_heal.py': 1,
    'agents/daemon_slayer/_rune_shield_grants.py': 6,
    'agents/daemon_slayer/ability_dps.py': 3,
    'agents/daemon_slayer/antitank.py': 1,
    'agents/daemon_slayer/boot_utility.py': 2,
    'agents/daemon_slayer/burst.py': 1,
    'agents/daemon_slayer/cc_pairing.py': 1,
    'agents/daemon_slayer/combo.py': 2,
    'agents/daemon_slayer/enemy_runes.py': 3,
    'agents/daemon_slayer/fight_report.py': 3,
    'agents/daemon_slayer/focus_board.py': 3,
    'agents/daemon_slayer/geometry.py': 1,
    'agents/daemon_slayer/kit_axis_credit.py': 1,
    'agents/daemon_slayer/mana_sim.py': 2,
    'agents/daemon_slayer/matchup.py': 1,
    'agents/daemon_slayer/rank.py': 1,
    'agents/daemon_slayer/rune_procs.py': 2,
    'agents/daemon_slayer/scenario_matrix.py': 7,
    'agents/daemon_slayer/self_shred.py': 2,
    'agents/daemon_slayer/server.py': 4,
    'agents/daemon_slayer/spike_markers.py': 4,
    'agents/daemon_slayer/summoners.py': 2,
    'agents/daemon_slayer/survivability_credit.py': 1,
    'agents/daemon_slayer/ult_rates.py': 1,
    'agents/supervisor.py': 18,
    'app/_game_lifecycle.py': 2,
    'coach_integration/__init__.py': 3,
    'coach_integration/_coach.py': 14,
    'coach_integration/archetype_dispatch.py': 2,
    'coach_integration/enemy_stats.py': 3,
    'coaches/_base_coach.py': 17,
    'coaches/aram_coach.py': 14,
    'coaches/aram_team_analyzer.py': 4,
    'coaches/arena_coach.py': 19,
    'coaches/brawl_coach.py': 8,
    'coaches/champ_select_coach.py': 5,
    'coaches/experimental_builder.py': 4,
    'coaches/feedback.py': 3,
    'coaches/loadout_resolver.py': 5,
    'coaches/replay_coach.py': 3,
    'coaches/rune_pages.py': 1,
    'coaches/sr_coach.py': 3,
    'coaches/sr_user_builds.py': 2,
    'coaches/voice_coach.py': 2,
    'conftest.py': 2,
    'core/aftergame_summary.py': 2,
    'core/anthropic_client.py': 1,
    'core/anvil_shadow.py': 6,
    'core/aram_action_rule.py': 1,
    'core/aram_coach_shadow.py': 3,
    'core/aram_comp_verdict.py': 1,
    'core/aram_deterministic_coach.py': 8,
    'core/aram_fight_risk.py': 3,
    'core/aram_item_interaction_context.py': 3,
    'core/archetype_mismatch.py': 2,
    'core/archetype_picks.py': 6,
    'core/arena_action_rule.py': 1,
    'core/arena_augment_playline.py': 2,
    'core/arena_coach_shadow.py': 3,
    'core/arena_deterministic_coach.py': 7,
    'core/arena_target_rule.py': 2,
    'core/augment_shadow.py': 5,
    'core/base_worker.py': 2,
    'core/build_order.py': 4,
    'core/build_order_precompute.py': 6,
    'core/build_order_variants.py': 5,
    'core/build_planner/coherence.py': 4,
    'core/build_planner/fed_threat.py': 3,
    'core/build_planner/kit_synergy.py': 2,
    'core/build_planner/planner.py': 2,
    'core/build_planner/replan.py': 2,
    'core/build_planner/scoring.py': 2,
    'core/cc_blended_ehp_context.py': 2,
    'core/cc_conditional_impact_context.py': 2,
    'core/champ_select_advisor_deterministic.py': 5,
    'core/champ_select_shadow.py': 4,
    'core/champion_fallback.py': 4,
    'core/champion_movespeed.py': 6,
    'core/coach_trace.py': 5,
    'core/coaching_data_lock.py': 3,
    'core/coaching_timestamps.py': 1,
    'core/comp_coverage.py': 3,
    'core/config_validator.py': 1,
    'core/cost_tracker.py': 7,
    'core/daemon_slayer_client.py': 13,
    'core/death_recap.py': 9,
    'core/decision_detector.py': 6,
    'core/defensive_picks.py': 2,
    'core/det_coach_shadow.py': 2,
    'core/disk_guard.py': 5,
    'core/district_fusion.py': 5,
    'core/draft_elo.py': 3,
    'core/draft_score.py': 5,
    'core/ds_antitank_hint.py': 1,
    'core/ds_calibration.py': 4,
    'core/ds_calibration_agreement.py': 1,
    'core/ds_capability_gap.py': 10,
    'core/ds_coach_shadow.py': 6,
    'core/ds_scaling_hint.py': 1,
    'core/edge_watcher.py': 3,
    'core/enemy_cc_threat_context.py': 2,
    'core/event_callouts.py': 1,
    'core/feature_policy.py': 7,
    'core/focus_board_live.py': 6,
    'core/game_window.py': 13,
    'core/highlight_reel.py': 1,
    'core/hot_reload.py': 7,
    'core/hotkeys.py': 1,
    'core/http_host_gate.py': 2,
    'core/hz_build_shadow.py': 4,
    'core/hz_choice_shadow.py': 5,
    'core/laning_cv_overrides.py': 5,
    'core/laning_scenario_precompute.py': 10,
    'core/lcu_events.py': 3,
    'core/lcu_mastery.py': 1,
    'core/lcu_pool.py': 1,
    'core/lcu_ranked.py': 2,
    'core/live_benchmark_band.py': 4,
    'core/live_benchmark_band_shadow.py': 2,
    'core/live_event_deriver.py': 1,
    'core/live_event_hub.py': 3,
    'core/live_item_tape.py': 1,
    'core/live_item_tape_store.py': 3,
    'core/live_metrics.py': 3,
    'core/live_session_recorder.py': 13,
    'core/liveclient_cache.py': 15,
    'core/log_retention.py': 5,
    'core/log_scrub.py': 7,
    'core/macro_context.py': 4,
    'core/macro_decision_tree.py': 7,
    'core/macro_response.py': 3,
    'core/macro_response_shadow.py': 4,
    'core/match_db.py': 5,
    'core/mayhem_detect.py': 1,
    'core/meta_crawl.py': 2,
    'core/metrics_cache.py': 7,
    'core/mia_reachability.py': 3,
    'core/minimap_blob_detect.py': 11,
    'core/minimap_districts.py': 7,
    'core/minimap_identity.py': 9,
    'core/minimap_presence.py': 7,
    'core/mode_capabilities.py': 5,
    'core/next_buy_fallback.py': 8,
    'core/objective_playbook.py': 1,
    'core/objective_playbook_shadow.py': 4,
    'core/obs_frame_source.py': 7,
    'core/obs_publisher.py': 18,
    'core/obs_recorder.py': 20,
    'core/opening_tendency.py': 1,
    'core/operator_notify.py': 2,
    'core/ops_panels.py': 1,
    'core/patch_impact.py': 2,
    'core/player_gpi.py': 2,
    'core/polled_json.py': 1,
    'core/port_handoff.py': 3,
    'core/precomputed_anvil_advisor.py': 1,
    'core/precomputed_build_coach.py': 1,
    'core/provider_cascade.py': 4,
    'core/rank_tier_bench.py': 1,
    'core/replay_narrative_shadow.py': 4,
    'core/resource_manager.py': 3,
    'core/riot_api.py': 2,
    'core/rune_wpa.py': 2,
    'core/safe_coach_output.py': 3,
    'core/screen_grab.py': 3,
    'core/self_cast_log.py': 3,
    'core/sgp_client.py': 2,
    'core/skins.py': 1,
    'core/smoothed_rates_101qq.py': 4,
    'core/sr_aram_worker.py': 9,
    'core/tft_worker.py': 9,
    'core/vision_atlas_precompute.py': 11,
    'core/vision_fusion.py': 9,
    'core/vision_profiles.py': 20,
    'core/vision_region_atlas.py': 6,
    'core/vision_routing.py': 7,
    'core/vision_template_match.py': 13,
    'core/vision_tesseract.py': 8,
    'core/vision_tracker.py': 4,
    'core/vod_retention.py': 1,
    'core/ward_producer.py': 1,
    'core/zoi_capability.py': 2,
    'core/zoi_field.py': 3,
    'core/zoi_influence.py': 3,
    'dashboard/_champ_select_deterministic.py': 5,
    'dashboard/_context.py': 2,
    'dashboard/_deterministic_coaching.py': 24,
    'dashboard/_dispatch.py': 1,
    'dashboard/_errors.py': 2,
    'dashboard/_handler.py': 14,
    'dashboard/_lcu_inprocess.py': 3,
    'dashboard/_liveclient.py': 12,
    'dashboard/_party_mains.py': 3,
    'dashboard/_screen_read.py': 4,
    'dashboard/_state_builder.py': 20,
    'dashboard/_vision_watchdog.py': 8,
    'dashboard/builders.py': 6,
    'dashboard/builders_home.py': 1,
    'dashboard/builders_last_match.py': 4,
    'dashboard/builders_lcu_enrich.py': 2,
    'dashboard/routes_adaptive_summoners.py': 3,
    'dashboard/routes_aram_balance.py': 1,
    'dashboard/routes_ban_suggestions.py': 1,
    'dashboard/routes_bench_rank_tier.py': 2,
    'dashboard/routes_bench_role_bracket.py': 2,
    'dashboard/routes_build_plan.py': 10,
    'dashboard/routes_cc_blended_ehp_threat.py': 2,
    'dashboard/routes_cc_conditional_pressure.py': 2,
    'dashboard/routes_cc_pairing.py': 2,
    'dashboard/routes_champ_benchmarks.py': 2,
    'dashboard/routes_coach.py': 13,
    'dashboard/routes_damage_mix.py': 2,
    'dashboard/routes_diag.py': 10,
    'dashboard/routes_draft_elo.py': 1,
    'dashboard/routes_draft_score.py': 5,
    'dashboard/routes_ds_combo.py': 4,
    'dashboard/routes_ds_knobs.py': 3,
    'dashboard/routes_ds_matchup.py': 4,
    'dashboard/routes_ds_profile.py': 4,
    'dashboard/routes_ds_relscore.py': 3,
    'dashboard/routes_ds_shape.py': 1,
    'dashboard/routes_ds_skill_order.py': 3,
    'dashboard/routes_ds_statcheck.py': 4,
    'dashboard/routes_ds_sweep.py': 6,
    'dashboard/routes_duo_synergy.py': 3,
    'dashboard/routes_duration_winrate.py': 2,
    'dashboard/routes_events.py': 3,
    'dashboard/routes_history.py': 3,
    'dashboard/routes_last_match.py': 1,
    'dashboard/routes_loadout.py': 4,
    'dashboard/routes_lobby_aux.py': 3,
    'dashboard/routes_loop_control.py': 7,
    'dashboard/routes_loop_monitor.py': 4,
    'dashboard/routes_loop_status.py': 11,
    'dashboard/routes_metrics.py': 6,
    'dashboard/routes_moon_sync.py': 2,
    'dashboard/routes_op_score.py': 2,
    'dashboard/routes_patch_impact.py': 2,
    'dashboard/routes_peel_priority.py': 3,
    'dashboard/routes_perf_curve.py': 2,
    'dashboard/routes_personal_build.py': 2,
    'dashboard/routes_personal_context.py': 1,
    'dashboard/routes_personal_vs.py': 1,
    'dashboard/routes_pickban.py': 6,
    'dashboard/routes_player_profile.py': 1,
    'dashboard/routes_playstyle_labels.py': 1,
    'dashboard/routes_post_game_rubric.py': 2,
    'dashboard/routes_post_game_wpa.py': 1,
    'dashboard/routes_recordings.py': 3,
    'dashboard/routes_replay_events.py': 1,
    'dashboard/routes_scouting.py': 4,
    'dashboard/routes_snowball_elasticity.py': 2,
    'dashboard/routes_spike_curve.py': 4,
    'dashboard/routes_spike_markers.py': 3,
    'dashboard/routes_sr_draft.py': 1,
    'dashboard/routes_sr_user_builds.py': 2,
    'dashboard/routes_state.py': 34,
    'dashboard/routes_static.py': 2,
    'dashboard/routes_team_context.py': 4,
    'dashboard/routes_tft.py': 10,
    'dashboard/routes_vision_calibrator.py': 11,
    'dashboard/routes_ward_heat.py': 2,
    'dashboard/server.py': 10,
    'docs/_rescore/aggregation_sweep.py': 1,
    'docs/_rescore/band_recompute.py': 1,
    'game_reader/poller.py': 11,
    'game_reader/snapshot_normalizer.py': 31,
    'item_advisor.py': 2,
    'lcu/draft_log.py': 3,
    'lcu/lcu_client.py': 1,
    'lcu/lcu_postgame_collector.py': 21,
    'lcu/lcu_pregame.py': 2,
    'lcu/lcu_rune_writer.py': 17,
    'lcu/lockfile_notice.py': 1,
    'lib/ingest_receipt.py': 2,
    'lib/rewind_live_writer.py': 7,
    'mc/handler.py': 2,
    'mc/server.py': 6,
    'modes/shared_vision.py': 6,
    'ops/audit/ds_latency_probe.py': 4,
    'ops/audit/ds_perm_swarm/build_aram_archetype_override.py': 2,
    'ops/audit/ds_perm_swarm/build_kit_axis_item_credit.py': 1,
    'ops/audit/ds_perm_swarm/build_marksman_offclass_exempt.py': 4,
    'ops/audit/ds_perm_swarm/build_survivability_item_credit.py': 2,
    'ops/audit/ds_perm_swarm/build_survivability_item_credit_enchanter.py': 2,
    'ops/audit/ds_perm_swarm/build_survivability_item_credit_tank.py': 2,
    'ops/audit/ds_perm_swarm/dsp10_pass2_verify.py': 3,
    'ops/audit/ds_perm_swarm/dsv5_lean_probe.py': 1,
    'ops/audit/ds_perm_swarm/live_flip_eyeball.py': 3,
    'ops/audit/ds_perm_swarm/rf4_verify.py': 4,
    'ops/audit/ds_perm_swarm/run_consolidate.py': 5,
    'ops/audit/ds_perm_swarm/run_harness.py': 4,
    'ops/audit/lolmath_ds_sweep/g7_comp_harness.py': 1,
    'ops/audit/p0_inventory.py': 1,
    'ops/audit/p2w5_sweep_sliceA.py': 1,
    'ops/audit/p3c24_b1b_sweep.py': 1,
    'ops/audit/p6g4_regen.py': 2,
    'ops/audit/p7_arena_boots_regen.py': 3,
    'ops/launcher/service_host.py': 5,
    'ops/launcher/update_cycle.py': 3,
    'ops/launcher/updater.py': 2,
    'ops/loop/adjudicator.py': 2,
    'ops/loop/done_sentinel.py': 1,
    'ops/loop/drain_waves_2_3.py': 7,
    'ops/loop/executor.py': 3,
    'ops/loop/fleet_route.py': 4,
    'ops/loop/headless_env.py': 4,
    'ops/loop/inbox_tick.py': 5,
    'ops/loop/interrupt.py': 3,
    'ops/loop/lane_backoff.py': 4,
    'ops/loop/lane_launcher.py': 3,
    'ops/loop/lane_model_log.py': 1,
    'ops/loop/lane_progress.py': 5,
    'ops/loop/lane_status_landdue.py': 1,
    'ops/loop/lanes.py': 1,
    'ops/loop/loop_controller.py': 8,
    'ops/loop/queue_loop.py': 3,
    'ops/loop/repo_review.py': 2,
    'ops/migrate/e_move_helpers.py': 1,
    'ops/phase3_file_audit.py': 2,
    'ops/phase3_setup.py': 1,
    'ops/rc_incident_log.py': 2,
    'ops/rc_self_monitor.py': 14,
    'ops/rc_state_validator.py': 3,
    'ops/rc_supervisor.py': 3,
    'ops/rc_transactional_deploy.py': 3,
    'performance_tracker.py': 18,
    'scripts/audit_api_surface.py': 1,
    'scripts/audit_ddragon_items.py': 2,
    'scripts/build_champion_benchmarks.py': 3,
    'scripts/build_spell_cast_rates.py': 2,
    'scripts/cache_ddragon_assets.py': 3,
    'scripts/champion_drift_alerts.py': 1,
    'scripts/data_pipeline.py': 25,
    'scripts/db_size_monitor.py': 2,
    'scripts/discover_champion_codes.py': 1,
    'scripts/download_aram_icons.py': 5,
    'scripts/extract_champion_profiles.py': 1,
    'scripts/fetch_cdragon_pbe.py': 5,
    'scripts/fetch_cdragon_tft.py': 2,
    'scripts/fetch_external_tft_meta.py': 4,
    'scripts/fetch_tft_icons.py': 2,
    'scripts/merge_refresh_builds.py': 1,
    'scripts/patch_champion.py': 1,
    'scripts/postmortem_analyze.py': 5,
    'scripts/precommit_msg_check.py': 1,
    'scripts/probe_missing_codes.py': 2,
    'scripts/prune_synthetic_matches.py': 2,
    'scripts/repair_match_db_column_types.py': 1,
    'scripts/repair_tft_match_rows.py': 8,
    'scripts/retrofill_match_metrics.py': 2,
    'scripts/rewind_catchup.py': 6,
    'scripts/rewind_dedup_children.py': 1,
    'scripts/rewind_scraper.py': 2,
    'scripts/rewind_timeline_backfill.py': 1,
    'scripts/tft_patch_delta.py': 3,
    'scripts/wakeup_prune.py': 1,
    'tft/cv/ocr_fields.py': 2,
    'tft/rounds/__init__.py': 2,
    'tft/rounds/store.py': 4,
    'tft/setdata_cache.py': 1,
    'tft/setdata_infer.py': 1,
    'tft/sources/__init__.py': 2,
    'tft/sources/eog_file.py': 4,
    'tft/sources/tft_log.py': 6,
    'tft/tft_coach_engine.py': 16,
    'tft/tft_final_board.py': 4,
    'tft/tft_live_analysis.py': 19,
    'tft/tft_ocr_reader.py': 8,
    'tft/tft_placement.py': 1,
    'tft/tft_prompt.py': 5,
    'tft/tft_scouting.py': 6,
    'tft/tft_standalone.py': 7,
    'tft/tft_state_reader.py': 12,
    'tft/tft_vision_reader.py': 4,
    'tools/aram_item_interaction_precompute.py': 3,
    'tools/aram_raw_replay.py': 2,
    'tools/ascii_escape_py.py': 1,
    'tools/backfill_match_ingest_misattribution.py': 1,
    'tools/bootstrap_env_check.py': 5,
    'tools/bot_merge_check.py': 1,
    'tools/build_amberstone_app_mock.py': 1,
    'tools/build_cohort_baseline.py': 6,
    'tools/build_icons.py': 1,
    'tools/build_installer.py': 2,
    'tools/build_order_coverage.py': 4,
    'tools/build_portable.py': 4,
    'tools/build_rank_baselines.py': 10,
    'tools/build_shell.py': 2,
    'tools/build_third_party_notices.py': 1,
    'tools/calibrate_vision.py': 2,
    'tools/caveman_default.py': 1,
    'tools/champion_loadout_align.py': 4,
    'tools/champion_loadout_autogen.py': 2,
    'tools/champion_loadout_cleanup_pollution_item213.py': 4,
    'tools/champion_loadout_collapse_to_paths.py': 1,
    'tools/champion_loadout_sweep_item_s8.py': 6,
    'tools/ci_watchdog.py': 2,
    'tools/claude_quota_watch.py': 1,
    'tools/console_flash_attribute.py': 1,
    'tools/console_flash_control.py': 1,
    'tools/console_flash_detector.py': 1,
    'tools/cost_health_watchdog.py': 2,
    'tools/credential_history_scan.py': 2,
    'tools/daemon_slayer_abilities_extract.py': 2,
    'tools/daemon_slayer_build_orders_generate.py': 1,
    'tools/daemon_slayer_cdragon_ratio_extract.py': 4,
    'tools/daemon_slayer_cdragon_spell_extract.py': 4,
    'tools/daemon_slayer_extract.py': 5,
    'tools/daemon_slayer_pickban_targets_generate.py': 1,
    'tools/daemon_slayer_wiki_ability_extract.py': 3,
    'tools/daemon_slayer_wiki_stats_extract.py': 6,
    'tools/ddragon_mirror_refresh.py': 5,
    'tools/desktop_e2e/backend.py': 7,
    'tools/desktop_e2e/harness.py': 1,
    'tools/desktop_e2e/smoke.py': 5,
    'tools/dev_cli.py': 1,
    'tools/drift_guard.py': 1,
    'tools/ds_allyamp_build.py': 1,
    'tools/ds_antitank_build.py': 1,
    'tools/ds_block_scanner.py': 1,
    'tools/ds_calibration_report.py': 3,
    'tools/ds_cc_conditional_to_json.py': 1,
    'tools/ds_cc_output_build.py': 2,
    'tools/ds_cross_eval/aggregate.py': 1,
    'tools/ds_cross_eval/probe_champion.py': 3,
    'tools/ds_cross_eval/run_all.py': 2,
    'tools/ds_extendedduel_build.py': 1,
    'tools/ds_feed_watch.py': 3,
    'tools/ds_form_index_prefilter.py': 1,
    'tools/ds_keepalive.py': 4,
    'tools/ds_matchdb_mcp_server.py': 15,
    'tools/ds_max_priority_prefilter.py': 1,
    'tools/ds_mobility_build.py': 1,
    'tools/ds_objdamage_build.py': 1,
    'tools/ds_parity_map.py': 2,
    'tools/ds_parity_run.py': 6,
    'tools/ds_patch_diff.py': 1,
    'tools/ds_scaling_build.py': 2,
    'tools/ds_sustain_build.py': 1,
    'tools/ds_threatrange_build.py': 1,
    'tools/ds_unmapped_key_prefilter.py': 1,
    'tools/ds_waveclear_build.py': 2,
    'tools/ds_wiki_staleness_check.py': 3,
    'tools/ds_windup_offset_compare.py': 2,
    'tools/ds_zonecontrol_build.py': 1,
    'tools/edit_lint_check.py': 2,
    'tools/game_data_pipeline.py': 2,
    'tools/gated_b29_window_parity.py': 1,
    'tools/gated_bench_swap_probe.py': 1,
    'tools/gated_ds_flag_eyeball.py': 1,
    'tools/gated_frame_readback.py': 1,
    'tools/gated_g238_top_pick_flip.py': 2,
    'tools/gated_g239_wave_clock.py': 1,
    'tools/gated_g240_ratio_spot.py': 6,
    'tools/gated_g241_ocr_native.py': 13,
    'tools/gated_g242_zoi_check.py': 3,
    'tools/gated_g245_spawn_stream.py': 2,
    'tools/gated_g246_killer_readers.py': 3,
    'tools/gated_g312_aram_debounce_lag.py': 1,
    'tools/gated_g313_mayhem_aug.py': 4,
    'tools/gated_g314_tower_input.py': 3,
    'tools/gated_g413_pulse_ration.py': 1,
    'tools/gated_g418_jhin_lethality.py': 1,
    'tools/gated_g426_pgr_edge.py': 1,
    'tools/gated_g505_mode_mods.py': 9,
    'tools/gated_g5_focus_layout.py': 4,
    'tools/gated_g704_st_census.py': 1,
    'tools/gated_g714_hp_curve.py': 1,
    'tools/gated_g715_crit_share.py': 1,
    'tools/gated_g717_arena_readback.py': 3,
    'tools/gated_g718_carry_fold.py': 4,
    'tools/gated_live_probe.py': 5,
    'tools/gated_lx01_draft_check.py': 2,
    'tools/gated_lx02_payload_check.py': 3,  # s201: active_player_rows joins the E402 bootstrap imports
    'tools/gated_lx03_session_check.py': 2,
    'tools/gated_lx04_cast_check.py': 2,
    'tools/gated_lx05_tape_check.py': 3,
    'tools/gated_lx06_events_check.py': 2,
    'tools/gated_lx07_recap_check.py': 2,
    'tools/gated_lx08_ranks_check.py': 2,
    'tools/gated_lx09_mark_check.py': 2,
    'tools/gated_rm869_vision_fields.py': 2,
    'tools/gated_rm881_duo_lobby.py': 1,
    'tools/gated_tft15_planner.py': 4,
    'tools/gated_tft_live_keys.py': 1,
    'tools/gated_tft_lt02r.py': 1,
    'tools/gated_tls_2999_probe.py': 5,
    'tools/gated_vision_pillow.py': 5,
    'tools/gated_y01_chain_report.py': 3,
    'tools/gen_state_schema.py': 4,
    'tools/hotfix_kaisa_aram_ashe_sr_item263.py': 1,
    'tools/hotfix_ranged_only_melee_loadouts.py': 4,
    'tools/hotfix_sibling_pollution_item269.py': 1,
    'tools/hotfix_thin_aram_adc_item275.py': 1,
    'tools/hotfix_thin_aram_pollution_item276.py': 1,
    'tools/hotfix_zaahen_loadout_item277.py': 1,
    'tools/hotkey_listener.py': 13,
    'tools/hz_mismatch_diagnose.py': 1,
    'tools/hz_shadow_arena_contamination.py': 7,
    'tools/ignored_prune_manifest.py': 1,
    'tools/inbox_responder_runner.py': 4,
    'tools/inbox_responder_spawn.py': 1,
    'tools/ladder_role_scout.py': 5,
    'tools/landing_sampler.py': 10,
    'tools/lane_usage_median.py': 1,
    'tools/laning_verdict_information_probe.py': 2,
    'tools/lcu_agent.py': 26,
    'tools/lcu_push_watcher.py': 5,
    'tools/live_flip_watcher.py': 2,
    'tools/live_write_tracer.py': 7,
    'tools/liveclient_relay.py': 2,
    'tools/logger_leak_census.py': 2,
    'tools/match_monitor.py': 1,
    'tools/migrate_abilities_nested_hp_s223.py': 1,
    'tools/migrate_abilities_unit_variants_s224.py': 2,
    'tools/mine_event_patterns.py': 4,
    'tools/moon_sync_poller.py': 9,
    'tools/overlay_legibility_preview.py': 7,
    'tools/p3_ascii_sweep.py': 1,
    'tools/package_portable.py': 2,
    'tools/perseus_sync.py': 1,
    'tools/pgr_event_report.py': 3,
    'tools/phase_watcher.py': 8,
    'tools/precommit_gate.py': 1,
    'tools/progress_watch.py': 4,
    'tools/pseudo_screen_overlay.py': 1,
    'tools/pytest_guard.py': 1,
    'tools/rc_facts.py': 23,
    'tools/recover_match_via_match_v5.py': 1,
    'tools/regen_arena_laning_table.py': 1,
    'tools/regen_ranged_marksman_builds_item213.py': 3,
    'tools/repair_mojibake.py': 1,
    'tools/repin_subagent_cli.py': 3,
    'tools/replay_build_order_validate.py': 5,
    'tools/replay_chain_watch.py': 3,
    'tools/replay_laning_verdict_validate.py': 4,
    'tools/replay_matchup_validate.py': 6,
    'tools/replay_pickban_validate.py': 3,
    'tools/replay_roster_pull.py': 8,
    'tools/replay_session.py': 7,
    'tools/rewrite_sha_citations.py': 1,
    'tools/rofl_archiver.py': 3,
    'tools/rofl_dedupe.py': 2,
    'tools/rofl_tracked_backfill.py': 2,
    'tools/run_packaged_smoke.py': 4,
    'tools/run_phase2_perf.py': 2,
    'tools/sanitize_agent6_reports.py': 1,
    'tools/screen_agent.py': 6,
    'tools/session_checklist.py': 4,
    'tools/session_intent.py': 1,
    'tools/session_steer.py': 1,
    'tools/shadow_archive_split.py': 2,
    'tools/shadow_jsonl.py': 1,
    'tools/sibling_name_sweep.py': 7,
    'tools/sibling_sweep_ci.py': 1,
    'tools/slot_bucket_audit.py': 2,
    'tools/spec_watch.py': 3,
    'tools/start_daemon_slayer.py': 1,
    'tools/start_ds_matchdb_mcp.py': 8,
    'tools/stop_claim_gate.py': 3,
    'tools/strip_em_dashes.py': 1,
    'tools/strip_smart_quotes.py': 1,
    'tools/strip_u2500.py': 1,
    'tools/text_first_guard.py': 1,
    'tools/tft_cv_accuracy.py': 2,
    'tools/timeline_ingest.py': 6,
    'tools/upstream_drift_check.py': 12,
    'tools/vision_atlas_validate.py': 1,
    'tools/web_ascii_sweep.py': 1,
    'vision_server/__init__.py': 2,
    'vision_server/_config.py': 1,
    'vision_server/_frame.py': 11,
    'vision_server/_http.py': 4,
    'vision_server/_inference.py': 2,
    'vision_server/_pool.py': 3,
    'vision_server/_reap.py': 7,
    'vision_server/_relay.py': 3,
    'web_dashboard.py': 10,
}

# Measured from the source lines (see the module docstring): the rule code each directive names.
# S144-P-1378: E402 +4, one import below the sys.path line in each --log-file tool.
_CODES = {
    "A002": 3,
    "ARG001": 1,
    "ARG002": 1,
    "B018": 1,
    "BLE001": 1831,
    "D401": 1,
    "E402": 430,  # s201: tools/gated_lx02_payload_check.py bootstrap import
    "E501": 1,
    "E731": 2,
    "F401": 31,
    "N802": 2,
    "N813": 1,
    "PLC0415": 88,
    "PLW0603": 4,
    "PTH123": 1,
    "S110": 7,
    "S310": 3,
    "S603": 2,
    "SIM115": 2,
    "SLF001": 3,
}
_TWO_CODE_DIRECTIVES = 19

# The reserved (frozen or packaged-app) rows, pinned by name so a frozen file gaining a suppression is visible.
_RESERVED_ROWS = {
    "app/_game_lifecycle.py": 2,
    "lcu/lcu_client.py": 1,
    "ops/launcher/service_host.py": 5,
    "ops/launcher/update_cycle.py": 3,
    "ops/launcher/updater.py": 2,
    "ops/rc_supervisor.py": 3,
}

_DIRECTIVE = re.compile(r"# noqa:\s*([A-Z]+[0-9]+(?:\s*,\s*[A-Z]+[0-9]+)*)")
_MESSAGE = "`noqa` comment used instead of `ruff: ignore`"


def _ruff(args: list[str], stdin: str | None = None, preview: bool = True) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    cmd = [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39", "--no-fix",
           "--no-cache", "--output-format", "json", "--select", _RULES, *args]
    if preview:
        cmd.insert(5, "--preview")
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


def _prod_findings() -> list[tuple[str, int, int, int, str]]:
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            assert d["location"]["row"] == d["end_location"]["row"], d
            out.append((rel, d["location"]["row"], d["location"]["column"] - 1, d["end_location"]["column"] - 1,
                        d["message"]))
    return sorted(out)


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, *_ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production RUF105 census moved: a new noqa directive is a new suppression "
        "(fix the code, or add a row here on purpose), "
        f"a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    # s194: +1 scripts/precommit_msg_check.py (optional warn-only module fails open, BLE001; re-derived).
    # s144 true-audit cycle 707: +1 tools/desktop_e2e/harness.py (finish() teardown must
    # reach the kill when the real backend's PostMessage raises pywintypes.error, BLE001).
    # s144 true-audit cycle 715: +2 tools/desktop_e2e/smoke.py (3 -> 5: every run failure
    # and a failed teardown must reach finish() / one stderr line, BLE001 x2; the GUI
    # backend import moved into main() so the module imports without the venv, E402 -> PLC0415).
    # s144 true-audit cycle 806: -2 core/feature_policy.py (9 -> 7: two broad handlers narrowed, BLE001).
    # s144 true-audit cycle 811: -2 core/precomputed_laning_coach.py (2 -> 0: both broad handlers now log, BLE001).
    # RM-2017: -1 core/archetype_picks.py, -1 core/build_planner/kit_synergy.py (BLE001 pointer reads narrowed).
    # S144-Q-483: -1 core/build_order_precompute.py, -1 core/laning_scenario_precompute.py (resolve_patch narrowed).
    # S144-Q-488: +1 tools/gated_g5_focus_layout.py (E402, the is_patch_name import after its sys.path insert).
    # RM-2222: +1 ops/loop/executor.py (BLE001), +1 tools/repin_subagent_cli.py (E402, the shared FLAG import).
    # S144-R-135: +1 tools/replay_matchup_validate.py (E402, the champion resolver import after its sys.path insert).
    # S144-R-134: +2 tools/replay_pickban_validate.py (E402, the resolver and shared corpus readers after its sys.path insert).
    # S144-R-99: -1 tft/tft_coach_engine.py (BLE001, the dead stage read).
    # S144-R-92: -1 tft/tft_vision_reader.py (BLE001, the removed relay try).
    # S144-R-239: +2 tools/build_rank_baselines.py (E402, the two patch helpers after its sys.path insert).
    # S144-P-1264: -1 ops/loop/loop_controller.py (meter's per-file handler is a typed OSError, no BLE001 noqa).
    assert sum(_CENSUS.values()) == 2396  # s201 landing merge (+1 gated_lx02 E402 import): re-measured on the merged tree of the seven s144 lanes; was s185 C45b: +2 tools/build_shell.py (re-derived)
    assert len(_CENSUS) == 605
    assert sum(_CODES.values()) == 2396 + _TWO_CODE_DIRECTIVES  # s201: +1 gated_lx02 E402
    reserved = {rel: n for rel, n in _CENSUS.items() if rel.startswith(_RESERVED)}
    assert reserved == _RESERVED_ROWS
    assert sum(reserved.values()) == 16


def test_every_finding_is_a_trailing_coded_noqa_directive():
    codes: Counter = Counter()
    two = 0
    lines_by_file: dict[str, list[str]] = {}
    for rel, row, col, end, message in _prod_findings():
        assert message == _MESSAGE, message
        if rel not in lines_by_file:
            lines_by_file[rel] = (REPO_ROOT / rel).read_text(encoding="utf-8").splitlines()
        line = lines_by_file[rel][row - 1]
        assert line[col:end].startswith("# noqa"), f"{rel}:{row} does not hold a noqa comment at {col}:{end}"
        assert line[:col].strip(), f"{rel}:{row} the directive is on a line of its own"
        match = _DIRECTIVE.match(line[col:end])
        assert match, f"{rel}:{row} the directive names no rule code (a bare noqa): {line[col:end]!r}"
        named = [c.strip() for c in match.group(1).split(",")]
        assert len(named) <= 2, f"{rel}:{row} names {len(named)} codes"
        two += len(named) == 2
        codes.update(named)
    assert dict(codes) == _CODES
    assert two == _TWO_CODE_DIRECTIVES


def test_rule_is_preview_only():
    """A stable ruff reports nothing for RUF105; if that changes the census must be re-measured."""
    assert _ruff(sorted(_CENSUS), preview=False) == []


def test_probe_flags_a_trailing_noqa_but_not_the_near_misses():
    """A trailing coded noqa is flagged; a ``ruff: ignore`` comment, a plain comment and a string holding the text
    are not."""
    src = (
        "import os  # noqa: F401\n"  # row 1: flagged
        "import sys  # ruff: ignore[F401]\n"  # row 2: the preferred spelling, not flagged
        "x = 1  # a plain comment about noqa\n"  # row 3: not a directive
        "y = '# noqa: F401'\n"  # row 4: a string, not a comment
        "try:\n"
        "    pass\n"
        "except Exception:  # noqa: BLE001, S110\n"  # row 7: flagged once for two codes
        "    pass\n"
    )
    found = [(d["location"]["row"], d["message"]) for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=src)]
    assert found == [(1, _MESSAGE), (7, _MESSAGE)]
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=src, preview=False) == []
