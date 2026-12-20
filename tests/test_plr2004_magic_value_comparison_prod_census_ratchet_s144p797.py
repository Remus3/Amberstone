"""S144-P-797 - ruff PLR2004 (magic value used in comparison) is pinned as an exact production census.

Measured 2026-11-12 with ``ruff --isolated --target-version py39 --select PLR2004`` (a stable rule, no ``--preview``)
over every tracked ``.py`` that is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored
``ops/fleet_kit`` and the agent3 suite. The rule had no ratchet (the size family PLR0904 / PLR0911 / PLR0912 / PLR0913 /
PLR0914 / PLR0915 / PLR0916 / PLR0917 / PLR1702 was pinned in S144-P-787 to S144-P-796).

1425 findings in 416 files (re-pinned at the s180 repo landing, at S144-T-2198 and at S144-T-2243). Each finding is one numeric literal that is an operand of a comparison and is not one of
the values ruff allows (0, 1, -1, 0.0, 1.0; a str or bytes literal is never flagged, a literal inside a tuple on the
right of ``in`` is not a comparison operand). By the AST: 1232 are a plain int, 179 a plain float and 14 a signed
number (a unary minus over a literal); 1369 are the comparator and 56 the left operand (``2 < x``); 211 sit in a
chained comparison (``a <= x <= b``) and 286 in an equality-only comparison. 321 are in 130 ``tools/`` files, 28 in
10 frozen or packaged-app files (``ops/launcher/``, ``ops/rc_dev_runtime.py``, ``ops/rc_supervisor.py``, ``app/``,
``lcu/lcu_client.py``, ``main.py`` and the frozen ``core/`` modules); the largest single file is
``game_reader/snapshot_normalizer.py`` at 58. The idiom is a threshold, a status code or a clamp bound written where
it is read (``len(x) >= 2``, ``status == 200``, ``score > 0.5``); naming each one is a per-site readability choice
and a rewrite of 1425 sites would touch frozen code and tuned scorer thresholds, so the sites are counted, not
rewritten.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row. A NEW finding is a new defect: name the constant or add a row
  here on purpose.
- ``test_every_finding_matches_the_ast_and_split_holds`` reads the AST at each finding position, checks that the
  literal is an operand of a ``Compare`` and that ruff's quoted value equals the literal's source text.

Test code is not pinned. The run uses NO config (``--isolated``).

Re-pinned at the s182 Comp Book merge: +3 findings (``dashboard/routes_tft.py`` 2: the select route's comp-id and
set bounds; ``tft/compbook_files.py`` 1: the set-id bound), 1436 in 421 files.

Re-pinned at the s197 true-audit landing to the merged tree: 1426 findings in 418 files (counts quoted above are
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

_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")
_RESERVED = ("ops/launcher/", "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/", "lcu/lcu_client.py",
             "main.py", "core/log_setup.py", "core/moon_proxy.py", "core/game_snapshot.py")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/_minimap_bbox.py": 2,
    "agents/_supervisor_common.py": 1,
    "agents/_supervisor_http.py": 7,
    "agents/agent0_gatekeeper/evaluator.py": 4,
    "agents/agent1_lead/scheduler.py": 3,
    "agents/agent2_backend/game_ingest.py": 4,
    "agents/agent4_coach_mentor/analyzer.py": 6,
    "agents/agent4_coach_mentor/ui_applier.py": 2,
    "agents/agent7_context/ui_feedback.py": 3,
    "agents/daemon_slayer/_ability_base_overrides.py": 1,
    "agents/daemon_slayer/_ability_wiki_damage_registry.py": 1,
    "agents/daemon_slayer/_ability_wiki_form_damage.py": 1,
    "agents/daemon_slayer/_item_ability_haste.py": 1,
    "agents/daemon_slayer/_item_caster_hp_proc.py": 2,
    "agents/daemon_slayer/_passive_as_overrides.py": 1,
    "agents/daemon_slayer/_passive_damage_overrides.py": 1,
    "agents/daemon_slayer/_registries.py": 2,
    "agents/daemon_slayer/_rune_offense_grants.py": 1,
    "agents/daemon_slayer/ability_dps.py": 1,
    "agents/daemon_slayer/augments.py": 3,
    "agents/daemon_slayer/burst.py": 1,
    "agents/daemon_slayer/cc_conditional.py": 2,
    "agents/daemon_slayer/ehp.py": 2,
    "agents/daemon_slayer/enemy_runes.py": 5,
    "agents/daemon_slayer/modifier_blocks.py": 2,
    "agents/daemon_slayer/rune_procs.py": 3,
    "agents/daemon_slayer/scenario_matrix.py": 1,
    "agents/daemon_slayer/server.py": 2,
    "agents/daemon_slayer/spike_markers.py": 2,
    "agents/daemon_slayer/summoners.py": 1,
    "agents/supervisor.py": 1,
    "app/_game_lifecycle.py": 3,
    "app/_health_monitor.py": 2,
    "app/_state_authority.py": 7,
    "coach_integration/_coach.py": 5,
    "coach_integration/_sr_prompt.py": 10,
    "coach_integration/archetype_dispatch.py": 1,
    "coach_integration/enemy_stats.py": 1,
    "coaches/_arena_item_advisor.py": 3,
    "coaches/_base_coach.py": 1,
    "coaches/adaptation_hint_champion.py": 18,
    "coaches/adaptation_hint_digest.py": 8,
    "coaches/aram_coach.py": 15,
    "coaches/arena_coach.py": 11,
    "coaches/brawl_coach.py": 3,
    "coaches/champ_pool_recommender.py": 1,
    "coaches/experimental_builder.py": 4,
    "coaches/rune_pages.py": 1,
    "coaches/sr_draft_profile.py": 5,
    "coaches/sr_user_builds.py": 1,
    "coaches/tft_coach.py": 1,
    "composition_advisor.py": 13,
    "core/aftergame_summary.py": 16,
    "core/anthropic_client.py": 2,
    "core/aram_action_rule.py": 8,
    "core/aram_coach_shadow.py": 1,
    "core/aram_comp_verdict.py": 2,
    "core/aram_item_interaction.py": 2,
    "core/archetype_picks.py": 2,
    "core/arena_action_rule.py": 2,
    "core/augment_external_source.py": 1,
    "core/build_order.py": 3,
    "core/build_planner/champ_kit_data.py": 5,
    "core/build_planner/kit_synergy.py": 2,
    "core/build_planner/replan.py": 1,
    "core/build_planner/situational.py": 1,
    "core/carry_benchmarks.py": 2,
    "core/champ_select_advisor_deterministic.py": 1,
    "core/claude_project.py": 7,
    "core/coach_choices.py": 1,
    "core/coaching_data_lock.py": 1,
    "core/cohort_baseline.py": 2,
    "core/comp_coverage.py": 2,
    "core/cost_tracker.py": 1,
    "core/daemon_slayer_client.py": 1,
    "core/damage_mix.py": 1,
    "core/data_retention.py": 1,
    "core/death_patterns_loader.py": 1,
    "core/decision_detector.py": 14,
    "core/defensive_picks.py": 18,
    "core/district_fusion.py": 1,
    "core/draft_elo.py": 1,
    "core/draft_score.py": 3,
    "core/enemy_aware_stats.py": 1,
    "core/event_callouts.py": 1,
    "core/event_patterns.py": 4,
    "core/game_window.py": 1,
    "core/hud_settings.py": 1,
    "core/item_wpa.py": 1,
    "core/lcu_events.py": 1,
    "core/lcu_pool.py": 1,
    "core/lead_projection.py": 1,
    "core/live_item_tape.py": 3,
    "core/live_item_tape_store.py": 2,
    "core/liveclient_cache.py": 1,
    "core/log_scrub.py": 2,
    "core/macro_decision_tree.py": 2,
    "core/match_db.py": 2,
    "core/math_core.py": 4,
    "core/minimap_blob_detect.py": 10,
    "core/minimap_districts.py": 3,
    "core/minimap_identity.py": 3,
    "core/moon_proxy.py": 1,
    "core/obs_frame_source.py": 1,
    "core/obs_publisher.py": 5,
    "core/obs_recorder.py": 3,
    "core/opening_tendency.py": 2,
    "core/operator_notify.py": 1,
    "core/ops_panels.py": 4,
    "core/patch_impact.py": 3,
    "core/playstyle_labels.py": 1,
    "core/port_handoff.py": 3,
    "core/post_game_rubric.py": 5,
    "core/post_game_score.py": 25,
    "core/precomputed_build_coach.py": 3,
    "core/precomputed_laning_coach.py": 5,
    "core/precomputed_replay_narrative.py": 1,
    "core/pro_match_index.py": 1,
    "core/prom_metrics.py": 1,
    "core/prompt_sanitize.py": 4,
    "core/rank_tier_source.py": 2,
    "core/recycle_bin.py": 3,
    "core/replay_analysis.py": 2,
    "core/replay_camera.py": 5,
    "core/riot_api.py": 7,
    "core/rofl_archive.py": 1,
    "core/rofl_stats_backfill.py": 1,
    "core/runtime_paths.py": 1,
    "core/safe_coach_output.py": 1,
    "core/self_cast_log.py": 3,
    "core/session_hygiene.py": 2,
    "core/sgp_client.py": 2,
    "core/shaper.py": 3,
    "core/skill_point_tracker.py": 1,
    "core/snowball_elasticity.py": 1,
    "core/sr_aram_worker.py": 1,
    "core/synergy_external_source.py": 1,
    "core/tft_stage_gate.py": 4,
    "core/vision_atlas_precompute.py": 3,
    "core/vision_profiles.py": 3,
    "core/vision_region_atlas.py": 1,
    "core/vision_routing.py": 1,
    "core/vision_template_match.py": 4,
    "core/vision_tesseract.py": 37,
    "core/vision_token.py": 2,
    "core/vision_tracker.py": 29,
    "core/vod_retention.py": 2,
    "core/ward_events.py": 7,
    "core/ward_producer.py": 1,
    "core/zoi_field.py": 1,
    "core/zoi_influence.py": 18,
    "dashboard/_arm_confirm.py": 1,
    "dashboard/_champ_select_deterministic.py": 4,
    "dashboard/_deterministic_coaching.py": 2,
    "dashboard/_dispatch.py": 1,
    "dashboard/_errors.py": 4,
    "dashboard/_handler.py": 2,
    "dashboard/_liveclient.py": 4,
    "dashboard/_party_mains.py": 2,
    "dashboard/_state_builder.py": 1,
    "dashboard/_vision_watchdog.py": 2,
    "dashboard/builders.py": 3,
    "dashboard/builders_home.py": 1,
    "dashboard/builders_last_match.py": 11,
    "dashboard/builders_lcu_enrich.py": 2,
    "dashboard/routes_adaptive_summoners.py": 2,
    "dashboard/routes_build_plan.py": 1,
    "dashboard/routes_damage_mix.py": 1,
    "dashboard/routes_diag.py": 1,
    "dashboard/routes_draft_score.py": 2,
    "dashboard/routes_ds_shape.py": 1,
    "dashboard/routes_last_match.py": 1,
    "dashboard/routes_loadout.py": 3,
    "dashboard/routes_lobby_aux.py": 5,
    "dashboard/routes_loop_control.py": 1,
    "dashboard/routes_loop_monitor.py": 2,
    "dashboard/routes_loop_status.py": 1,
    "dashboard/routes_pickban.py": 2,
    "dashboard/routes_player_snapshot.py": 4,
    "dashboard/routes_recordings.py": 4,
    "dashboard/routes_replay_events.py": 1,
    "dashboard/routes_spike_curve.py": 2,
    "dashboard/routes_sr_draft.py": 1,
    "dashboard/routes_state.py": 5,
    "dashboard/routes_team_context.py": 3,
    "dashboard/routes_tft.py": 2,
    "dashboard/routes_vision_calibrator.py": 1,
    "dashboard/server.py": 5,
    "docs/_overlap/tally_overlap.py": 5,
    "docs/_rescore/aggregation_sweep.py": 1,
    "docs/_rescore/band_recompute.py": 2,
    "docs/_rescore/tally.py": 1,
    "docs/_rsc_score/calibrate.py": 5,
    "docs/_rsc_score/calibrate_rep.py": 5,
    "docs/_rsc_score/tally_ab.py": 5,
    "docs/_rsc_score/tally_cal.py": 5,
    "game_reader/poller.py": 6,
    "game_reader/snapshot_normalizer.py": 59,
    "item_advisor.py": 12,
    "lcu/lcu_client.py": 3,
    "lcu/lcu_postgame_collector.py": 3,
    "lcu/lcu_pregame.py": 1,
    "lcu/lcu_rune_writer.py": 5,
    "lib/ddragon/fetch.py": 2,
    "lib/game_data/fetch.py": 1,
    "lib/http/client.py": 2,
    "lib/icons/downloader.py": 1,
    "lib/rewind_live_writer.py": 2,
    "lib/scrapers/_base.py": 2,
    "mc/auth.py": 2,
    "modules/cache_engine.py": 9,
    "ops/audit/ds_perm_swarm/perm_score.py": 2,
    "ops/audit/item_pen_drift_check.py": 1,
    "ops/audit/lolmath_ds_sweep/g2_remeasure_probe.py": 4,
    "ops/audit/lolmath_ds_sweep/g7_comp_harness.py": 6,
    "ops/audit/lolmath_ds_sweep/gen_md.py": 8,
    "ops/audit/opponent_prior_gonogo.py": 4,
    "ops/audit/p2w5_sweep_sliceA.py": 1,
    "ops/audit/p2w5h2_partition.py": 1,
    "ops/audit/p3c24_b1b_sweep.py": 3,
    "ops/launcher/first_run.py": 3,
    "ops/launcher/service_host.py": 4,
    "ops/launcher/update_cycle.py": 1,
    "ops/launcher/updater.py": 3,
    "ops/loop/adjudicator.py": 1,
    "ops/loop/executor.py": 1,
    "ops/loop/interrupt.py": 1,
    "ops/loop/lane_backoff.py": 1,
    "ops/loop/lane_run_ledger.py": 3,
    "ops/loop/lanes.py": 1,
    "ops/loop/loop_controller.py": 2,
    "ops/loop/repo_review.py": 5,
    "ops/loop/scratch_root.py": 2,
    "ops/loop/slots.py": 1,
    "ops/phase3_setup.py": 1,
    "ops/rc_incident_log.py": 1,
    "ops/rc_self_monitor.py": 1,
    "ops/rc_state_validator.py": 4,
    "ops/rc_supervisor.py": 1,
    "ops/rc_transactional_deploy.py": 2,
    "performance_tracker.py": 53,
    "role_profiles.py": 4,
    "scripts/audit_api_surface.py": 1,
    "scripts/audit_ddragon_items.py": 3,
    "scripts/build_carry_benchmarks.py": 2,
    "scripts/cache_ddragon_assets.py": 1,
    "scripts/champion_drift_alerts.py": 2,
    "scripts/data_pipeline.py": 4,
    "scripts/db_size_monitor.py": 1,
    "scripts/discover_champion_codes.py": 7,
    "scripts/download_aram_icons.py": 1,
    "scripts/fetch_cdragon_tft.py": 2,
    "scripts/postmortem_analyze.py": 1,
    "scripts/precommit_msg_check.py": 1,
    "scripts/precommit_pycompile.py": 2,
    "scripts/probe_missing_codes.py": 3,
    "scripts/rewind_catchup.py": 3,
    "scripts/rewind_scraper.py": 5,
    "scripts/team_planner_sync.py": 3,
    "scripts/tft_patch_delta.py": 1,
    "tft/assets/icon_cache.py": 1,
    "tft/compbook_files.py": 1,
    "tft/cv/layout.py": 2,
    "tft/cv/ocr_fields.py": 25,
    "tft/cv/profile.py": 6,
    "tft/engine/comps.py": 2,
    "tft/engine/milestones.py": 2,
    "tft/engine/recommend.py": 1,
    "tft/local_player.py": 1,
    "tft/placement_aggregator.py": 1,
    "tft/rounds/ground_truth.py": 1,
    "tft/rounds/store.py": 13,
    "tft/setdata_cache.py": 1,
    "tft/sources/eog_file.py": 1,
    "tft/sources/tft_log.py": 1,
    "tft/tft_coach_engine.py": 13,
    "tft/tft_final_board.py": 4,
    "tft/tft_live_analysis.py": 9,
    "tft/tft_ocr_reader.py": 6,
    "tft/tft_placement.py": 5,
    "tft/tft_scouting.py": 10,
    "tft/tft_set.py": 2,
    "tft/tft_standalone.py": 2,
    "tft/tft_state_reader.py": 9,
    "tools/anvil_shadow_probe.py": 2,
    "tools/aram_item_interaction_precompute.py": 1,
    "tools/ascii_escape_py.py": 7,
    "tools/ascii_rule.py": 1,
    "tools/atlas_fonts.py": 8,
    "tools/backfill_match_ingest_misattribution.py": 1,
    "tools/build_portable.py": 1,
    "tools/build_python_embed.py": 1,
    "tools/build_third_party_notices.py": 10,
    "tools/calibrate_vision.py": 1,
    "tools/champion_loadout_align.py": 2,
    "tools/champion_loadout_cleanup_pollution_item213.py": 2,
    "tools/champion_loadout_collapse_to_paths.py": 2,
    "tools/champion_loadout_invariants.py": 1,
    "tools/champion_loadout_validate_meta.py": 1,
    "tools/cost_health_watchdog.py": 1,
    "tools/credential_history_scan.py": 2,
    "tools/credential_patterns.py": 3,
    "tools/daemon_slayer_cdragon_ratio_extract.py": 5,
    "tools/daemon_slayer_cdragon_spell_extract.py": 3,
    "tools/daemon_slayer_extract.py": 1,
    "tools/ddragon_mirror_refresh.py": 8,
    "tools/det_coach_shadow_report.py": 1,
    "tools/dev_cli.py": 1,
    "tools/ds_allyamp_build.py": 1,
    "tools/ds_antitank_build.py": 1,
    "tools/ds_block_scanner.py": 2,
    "tools/ds_cc_output_build.py": 2,
    "tools/ds_cdragon_drift_audit.py": 1,
    "tools/ds_cond_pair_prefilter.py": 2,
    "tools/ds_cross_eval/probe_champion.py": 4,
    "tools/ds_execute_prefilter.py": 1,
    "tools/ds_extendedduel_build.py": 1,
    "tools/ds_feed_index.py": 1,
    "tools/ds_feed_watch.py": 7,
    "tools/ds_form_index_prefilter.py": 1,
    "tools/ds_max_priority_prefilter.py": 1,
    "tools/ds_mobility_build.py": 1,
    "tools/ds_objdamage_build.py": 1,
    "tools/ds_parity_map.py": 1,
    "tools/ds_patch_diff.py": 5,
    "tools/ds_scaling_build.py": 1,
    "tools/ds_sustain_build.py": 1,
    "tools/ds_threatrange_build.py": 1,
    "tools/ds_unmapped_key_prefilter.py": 1,
    "tools/ds_waveclear_build.py": 1,
    "tools/ds_wiki_staleness_check.py": 1,
    "tools/ds_windup_offset_compare.py": 1,
    "tools/ds_zonecontrol_build.py": 1,
    "tools/gated_b29_window_parity.py": 1,
    "tools/gated_frame_readback.py": 2,
    "tools/gated_g101_cs_cards.py": 2,
    "tools/gated_g103_cc_pressure.py": 3,
    "tools/gated_g232_layout_diff.py": 1,
    "tools/gated_g239_wave_clock.py": 3,
    "tools/gated_g241_ocr_native.py": 2,
    "tools/gated_g242_zoi_check.py": 1,
    "tools/gated_g245_spawn_stream.py": 2,
    "tools/gated_g246_killer_readers.py": 2,
    "tools/gated_g303_variant_reach.py": 1,
    "tools/gated_g311_cc_blended_chip.py": 3,
    "tools/gated_g314_tower_input.py": 2,
    "tools/gated_g416_counter_chips.py": 2,
    "tools/gated_g417_onhit_render.py": 1,
    "tools/gated_g419_cache_freeze.py": 3,
    "tools/gated_g5_focus_layout.py": 1,
    "tools/gated_g601_shell_fresh.py": 1,
    "tools/gated_g715_crit_share.py": 1,
    "tools/gated_lx01_draft_check.py": 1,
    "tools/gated_lx04_cast_check.py": 2,
    "tools/gated_lx06_events_check.py": 5,
    "tools/gated_lx08_ranks_check.py": 1,
    "tools/gated_lx11_minimap_check.py": 5,
    "tools/gated_rm881_duo_lobby.py": 2,
    "tools/gated_tft15_planner.py": 1,
    "tools/gated_tft_lt02r.py": 3,
    "tools/gated_tls_2999_probe.py": 1,
    "tools/gated_y01_chain_report.py": 1,
    "tools/hotfix_thin_aram_pollution_item276.py": 2,
    "tools/hotkey_listener.py": 2,
    "tools/hz_mismatch_diagnose.py": 9,
    "tools/hz_shadow_report.py": 1,
    "tools/inbox_responder.py": 3,
    "tools/inbox_responder_exec.py": 3,
    "tools/inbox_responder_runner.py": 1,
    "tools/keybind_listener.py": 6,
    "tools/laning_verdict_information_probe.py": 2,
    "tools/lcu_agent.py": 9,
    "tools/live_benchmark_band_report.py": 1,
    "tools/live_flip_watcher.py": 2,
    "tools/liveclient_relay.py": 1,
    "tools/liveclient_shape_audit.py": 1,
    "tools/match_monitor.py": 1,
    "tools/md_guard_selector.py": 2,
    "tools/migrate_abilities_nested_hp_s223.py": 1,
    "tools/mine_event_patterns.py": 2,
    "tools/objective_playbook_shadow_report.py": 1,
    "tools/overlay_legibility_preview.py": 2,
    "tools/p3_ascii_census.py": 1,
    "tools/p3_ascii_sweep.py": 2,
    "tools/perseus_sync.py": 5,
    "tools/phase_watcher.py": 3,
    "tools/precommit_gate.py": 2,
    "tools/probe_101qq_hero_rank_double.py": 3,
    "tools/progress_watch.py": 2,
    "tools/rc_facts.py": 4,
    "tools/recover_match_via_match_v5.py": 2,
    "tools/regen_arena_laning_table.py": 1,
    "tools/regen_ranged_marksman_builds_item213.py": 2,
    "tools/replay_build_order_validate.py": 1,
    "tools/replay_matchup_validate.py": 3,
    "tools/replay_pickban_validate.py": 3,
    "tools/repo_insights.py": 1,
    "tools/rofl_dedupe.py": 1,
    "tools/rofl_tracked_backfill.py": 4,
    "tools/run_packaged_smoke.py": 2,
    "tools/sanitize_agent6_reports.py": 1,
    "tools/screen_agent.py": 3,
    "tools/session_checklist.py": 1,
    "tools/shadow_archive_split.py": 1,
    "tools/sibling_name_sweep.py": 5,
    "tools/spec_watch.py": 2,
    "tools/stop_claim_gate.py": 22,
    "tools/tft_cv_accuracy.py": 15,
    "tools/truth_gate.py": 1,
    "tools/upstream_drift_check.py": 1,
    "tools/validate_loadouts.py": 1,
    "tools/vision_atlas_validate.py": 2,
    "tools/web_ascii_sweep.py": 2,
    "vision_server/_inference.py": 5,
    "vision_server/_reap.py": 1,
    "vision_server/_relay.py": 1,
}

_MESSAGE = re.compile(r"Magic value used in comparison, consider replacing `(.+)` with a constant variable")


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39", "--no-fix",
         "--no-cache", "--output-format", "json", "--select", "PLR2004", *args],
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
        assert d["code"] == "PLR2004", d["code"]
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"], d["location"]["column"] - 1, d["message"]))
    return sorted(out)


def _operand_at(tree: ast.Module, row: int, col: int) -> ast.expr:
    """The single literal (or signed literal) node starting at row:col."""
    hits = [n for n in ast.walk(tree)
            if isinstance(n, (ast.Constant, ast.UnaryOp)) and n.lineno == row and n.col_offset == col]
    assert len(hits) == 1, f"no single numeric operand at {row}:{col}"
    return hits[0]


def _kind(node: ast.expr) -> str:
    if isinstance(node, ast.UnaryOp):
        assert isinstance(node.op, (ast.USub, ast.UAdd))
        assert isinstance(node.operand, ast.Constant) and type(node.operand.value) in (int, float)
        return "signed"
    assert type(node.value) in (int, float), node.value
    return type(node.value).__name__


def test_production_census_matches_exactly():
    census = dict(Counter(rel for rel, _, _, _ in _prod_findings()))
    assert census == _CENSUS, (
        "production PLR2004 census moved: a new magic comparison value is a real finding "
        "(name the constant, or add a row here on purpose), a missing one means the row is stale"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    # S144-R-99: tft/tft_coach_engine.py (the level clamp moved out of _parse_response, the round sanitiser removed): -4.
    assert sum(_CENSUS.values()) == 1391  # S144-T-2869: -1 credential_history_scan; s201 landing merge: re-measured on the merged tree of the seven s144 lanes
    assert len(_CENSUS) == 416
    assert max(_CENSUS.values()) == 59
    assert _CENSUS["game_reader/snapshot_normalizer.py"] == 59
    assert sum(n for rel, n in _CENSUS.items() if rel.startswith("tools/")) == 314
    assert sum(1 for rel in _CENSUS if rel.startswith("tools/")) == 129
    assert sum(n for rel, n in _CENSUS.items() if rel.startswith(_RESERVED)) == 28
    assert sum(1 for rel in _CENSUS if rel.startswith(_RESERVED)) == 10


def test_every_finding_matches_the_ast_and_split_holds():
    trees: dict[str, tuple[ast.Module, str, dict]] = {}
    kinds: Counter = Counter()
    side: Counter = Counter()
    shape: Counter = Counter()
    for rel, row, col, message in _prod_findings():
        if rel not in trees:
            text = (REPO_ROOT / rel).read_text(encoding="utf-8")
            tree = ast.parse(text)
            parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
            trees[rel] = (tree, text, parents)
        tree, text, parents = trees[rel]
        node = _operand_at(tree, row, col)
        match = _MESSAGE.fullmatch(message)
        assert match, message
        assert ast.get_source_segment(text, node) == match.group(1), f"{rel}:{row} quoted value differs from source"
        compare = parents.get(node)
        assert isinstance(compare, ast.Compare), f"{rel}:{row} the literal is not a comparison operand"
        kinds[_kind(node)] += 1
        side["left" if compare.left is node else "comparator"] += 1
        if len(compare.ops) > 1:
            shape["chained"] += 1
        if all(isinstance(op, (ast.Eq, ast.NotEq)) for op in compare.ops):
            shape["equality"] += 1
    # S144-T-2869: -1 int comparator, tools/credential_history_scan.py
    # `len(header) < 3` became a named-field check.
    assert dict(kinds) == {"int": 1204, "float": 177, "signed": 10}
    assert dict(side) == {"comparator": 1338, "left": 53}
    assert dict(shape) == {"chained": 208, "equality": 273}


def test_probe_is_live():
    nl = chr(10)
    flagged = nl.join(("def f(x):", "    a = x > 2", "    b = x < -2", "    c = x > 0.5", "    d = 2 < x < 3",
                       "    return a, b, c, d", ""))
    found = _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=flagged)
    assert [d["location"]["row"] for d in found] == [2, 3, 4, 5, 5]
    allowed = nl.join(("def f(x):", "    a = x > 0", "    b = x > 1", "    c = x == -1", "    d = x == 0.0",
                       "    e = x == 1.0", '    g = x == "abc"', '    h = x == b"ab"', "    i = x in (2, 3)",
                       "    return a, b, c, d, e, g, h, i", ""))
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=allowed) == []
