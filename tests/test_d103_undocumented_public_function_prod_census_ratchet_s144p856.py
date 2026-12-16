"""S144-P-856 - ruff D103 (a public function with no docstring) is pinned as an exact production census.

Measured 2026-11-13 with ``ruff --isolated --target-version py39 --select D103`` over every tracked ``.py`` that is
not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite:
1173 findings in 418 files (re-pinned at the s180 repo landing; one rule, so one row per file). ``ruff.toml`` selects only E, F, I, UP, B and BLE, so no
pydocstyle rule runs for D103; its siblings D101 (S144-P-785), D107 (S144-P-804) and D212 (S144-P-842) each have a
census, D103 had none. It is a stable rule on the pinned ruff (no preview flag is needed).

What the sites are, so a reader does not have to re-derive them:

- Ruff anchors one finding on the name token of the ``def`` (all 1173: the span is exactly the function name).
- 1171 are module-level ``def`` statements; the other 2 are ``core/aftergame_summary.py`` functions defined inside an
  ``except`` handler (``rank_value`` and ``games_for``). None is async (the one decorated function is a plain ``def``),
  none is a method (that is D102), none is nested in another function and none has a dunder name.
- 1024 carry a return annotation (the signature already says what they return) and 3 hold a ``yield``.
- By top-level directory: tools 677, ops 178, scripts 87, core 64, docs 53, tft 52, agents 21, <root> 12, lib 9, lcu 7, modules 6, dashboard 5, coaches 2.
  The one-shot CLI tools (``tools``, ``scripts``, ``docs/_rescore``, ``ops``) carry most: a ``main()`` or a small
  helper whose name and signature are the documentation.
- Two frozen files carry rows (``main.py`` 1, ``ops/rc_supervisor.py`` 3): counted, never edited. No cross-repo
  byte-pinned file carries a row. Four packaging-owned ``ops/launcher`` files carry 25 sites: counted only.

The sites are counted, not documented, on purpose: a docstring written to silence the rule restates the function
name, and a wrong docstring is worse than none. A NEW finding is a new undocumented public function: document it, or
add a row here on purpose.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_is_a_function_name_token`` re-reads every finding against the parsed source (the span is exactly
  one function name on its ``def`` line) and pins the scope, async, decorated, yield and return-annotation splits, so
  a site cannot change shape under a count that happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``).

Re-pinned at the s197 true-audit landing to the merged tree: 1169 findings in 417 files (counts quoted above are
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

_RULE = "D103"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/agent0_gatekeeper/evaluator.py": 1,
    "agents/agent2_backend/backfill_kda.py": 2,
    "agents/agent2_backend/db_migrate_kda.py": 1,
    "agents/agent2_backend/db_schema.py": 1,
    "agents/agent2_backend/migration_rewind.py": 2,
    "agents/agent2_backend/pipeline/orchestrator.py": 4,
    "agents/agent2_backend/win_reconcile.py": 1,
    "agents/agent4_coach_mentor/analyzer.py": 3,
    "agents/daemon_slayer/augments.py": 2,
    "agents/daemon_slayer/cli.py": 2,
    "agents/daemon_slayer/stats.py": 1,
    "agents/supervisor.py": 1,
    "coaches/experimental_builder.py": 2,
    "core/aftergame_summary.py": 2,
    "core/build_order_precompute.py": 1,
    "core/cost_tracker.py": 1,
    "core/daemon_slayer_client.py": 2,
    "core/data_retention.py": 1,
    "core/death_recap.py": 6,
    "core/decision_detector.py": 1,
    "core/disk_guard.py": 2,
    "core/event_patterns.py": 1,
    "core/game_window.py": 2,
    "core/highlight_reel.py": 1,
    "core/laning_scenario_precompute.py": 1,
    "core/live_event_hub.py": 1,
    "core/live_item_tape.py": 1,
    "core/live_item_tape_store.py": 1,
    "core/live_session_recorder.py": 4,
    "core/math_core.py": 4,
    "core/mayhem_augment_source.py": 6,
    "core/moment_marks.py": 1,
    "core/opening_tendency.py": 1,
    "core/operator_notify.py": 1,
    "core/raw_documents.py": 2,
    "core/replay_analysis.py": 1,
    "core/replay_roster.py": 3,
    "core/resolved_wr.py": 2,
    "core/riot_api_cache.py": 4,
    "core/self_cast_log.py": 3,
    "core/skins.py": 1,
    "core/vision_profiles.py": 1,
    "core/vision_tesseract.py": 1,
    "core/vision_tracker.py": 1,
    "core/vod_retention.py": 4,
    "dashboard/routes_loop_monitor.py": 1,
    "dashboard/routes_loop_status.py": 1,
    "dashboard/routes_skins.py": 1,
    "dashboard/routes_tft.py": 2,
    "docs/_overlap/tally_overlap.py": 1,
    "docs/_rescore/aggregation_sweep.py": 11,
    "docs/_rescore/band_recompute.py": 5,
    "docs/_rescore/tally.py": 4,
    "docs/_rsc_score/calibrate.py": 10,
    "docs/_rsc_score/calibrate_rep.py": 11,
    "docs/_rsc_score/tally_ab.py": 7,
    "docs/_rsc_score/tally_cal.py": 4,
    "lcu/draft_log.py": 6,
    "lcu/lcu_postgame_collector.py": 1,
    "lib/ddragon/fetch.py": 2,
    "lib/game_data/build.py": 1,
    "lib/game_data/fetch.py": 1,
    "lib/http/client.py": 1,
    "lib/icons/downloader.py": 1,
    "lib/ingest_receipt.py": 3,
    "main.py": 1,
    "mission_control.py": 1,
    "modules/cache_engine.py": 6,
    "ops/audit/boot_utility_preview_diff.py": 1,
    "ops/audit/ds_latency_probe.py": 1,
    "ops/audit/ds_perm_swarm/build_aram_archetype_override.py": 1,
    "ops/audit/ds_perm_swarm/build_kit_axis_item_credit.py": 2,
    "ops/audit/ds_perm_swarm/build_marksman_offclass_exempt.py": 1,
    "ops/audit/ds_perm_swarm/build_survivability_item_credit.py": 2,
    "ops/audit/ds_perm_swarm/build_survivability_item_credit_enchanter.py": 2,
    "ops/audit/ds_perm_swarm/build_survivability_item_credit_tank.py": 2,
    "ops/audit/ds_perm_swarm/cross_eval_loader.py": 2,
    "ops/audit/ds_perm_swarm/dsp10_pass2_verify.py": 1,
    "ops/audit/ds_perm_swarm/dsv5_lean_probe.py": 2,
    "ops/audit/ds_perm_swarm/live_flip_eyeball.py": 1,
    "ops/audit/ds_perm_swarm/perm_score.py": 1,
    "ops/audit/ds_perm_swarm/rf4_verify.py": 1,
    "ops/audit/ds_perm_swarm/run_consolidate.py": 1,
    "ops/audit/ds_perm_swarm/run_harness.py": 1,
    "ops/audit/ds_perm_swarm/win_anchor.py": 1,
    "ops/audit/item_ah_drift_check.py": 1,
    "ops/audit/item_pen_drift_check.py": 1,
    "ops/audit/item_prose_drift_check.py": 4,
    "ops/audit/lolmath_ds_sweep/g2_remeasure_probe.py": 7,
    "ops/audit/lolmath_ds_sweep/g7_comp_harness.py": 1,
    "ops/audit/lolmath_ds_sweep/gen_md.py": 8,
    "ops/audit/opponent_prior_gonogo.py": 1,
    "ops/audit/p0_inventory.py": 2,
    "ops/audit/p3c23_token_equiv.py": 4,
    "ops/audit/p3c24_b1b_sweep.py": 1,
    "ops/audit/p3c24_token_equiv.py": 3,
    "ops/audit/p6g4_regen.py": 1,
    "ops/audit/p7_arena_boots_regen.py": 1,
    "ops/launcher/first_run.py": 3,
    "ops/launcher/service_host.py": 5,
    "ops/launcher/update_cycle.py": 6,
    "ops/launcher/updater.py": 11,
    "ops/loop/adjudicator.py": 1,
    "ops/loop/claude_stub.py": 2,
    "ops/loop/done_sentinel.py": 2,
    "ops/loop/drain_waves_2_3.py": 5,
    "ops/loop/inbox_tick.py": 3,
    "ops/loop/lane_backoff.py": 7,
    "ops/loop/lane_launcher.py": 2,
    "ops/loop/lane_model_log.py": 7,
    "ops/loop/lane_run_ledger.py": 7,
    "ops/loop/lane_status_landdue.py": 4,
    "ops/loop/lane_sync.py": 1,
    "ops/loop/loop_controller.py": 19,
    "ops/loop/repo_review.py": 10,
    "ops/loop/scratch_root.py": 2,
    "ops/loop/steer.py": 1,
    "ops/loop/usage_cause.py": 2,
    "ops/migrate/e_move_helpers.py": 6,
    "ops/phase3_setup.py": 2,
    "ops/rc_supervisor.py": 3,
    "ops/rc_transactional_deploy.py": 9,
    "performance_tracker.py": 10,
    "scripts/audit_api_surface.py": 2,
    "scripts/audit_ddragon_items.py": 2,
    "scripts/build_carry_benchmarks.py": 2,
    "scripts/build_champ_kda.py": 1,
    "scripts/build_champion_benchmarks.py": 1,
    "scripts/build_spell_cast_rates.py": 1,
    "scripts/cache_ddragon_assets.py": 2,
    "scripts/champion_drift_alerts.py": 1,
    "scripts/db_size_monitor.py": 3,
    "scripts/discover_champion_codes.py": 2,
    "scripts/download_aram_icons.py": 2,
    "scripts/fetch_cdragon_pbe.py": 2,
    "scripts/fetch_cdragon_tft.py": 6,
    "scripts/fetch_external_tft_meta.py": 1,
    "scripts/fetch_tft_icons.py": 3,
    "scripts/install_hooks.py": 1,
    "scripts/merge_refresh_builds.py": 4,
    "scripts/patch_champion.py": 5,
    "scripts/postmortem_analyze.py": 3,
    "scripts/precommit_msg_check.py": 1,
    "scripts/precommit_pycompile.py": 1,
    "scripts/probe_missing_codes.py": 1,
    "scripts/prune_synthetic_matches.py": 3,
    "scripts/repair_match_db_column_types.py": 1,
    "scripts/repair_tft_match_rows.py": 4,
    "scripts/retrofill_match_metrics.py": 2,
    "scripts/rewind_catchup.py": 8,
    "scripts/rewind_dedup_children.py": 1,
    "scripts/rewind_scraper.py": 7,
    "scripts/rewind_timeline_backfill.py": 1,
    "scripts/team_planner_sync.py": 1,
    "scripts/tft_patch_delta.py": 7,
    "scripts/validate_build_data.py": 2,
    "scripts/wakeup_prune.py": 3,
    "tft/assets/icon_cache.py": 2,
    "tft/cv/layout.py": 1,
    "tft/cv/ocr_fields.py": 13,
    "tft/cv/profile.py": 1,
    "tft/engine/compare.py": 2,
    "tft/engine/comps.py": 8,
    "tft/engine/milestones.py": 3,
    "tft/engine/recommend.py": 1,
    "tft/rounds/ground_truth.py": 1,
    "tft/rounds/store.py": 3,
    "tft/tft_final_board.py": 2,
    "tft/tft_placement.py": 2,
    "tft/tft_prompt.py": 1,
    "tft/tft_scouting.py": 2,
    "tft/tft_set.py": 10,
    "tools/anvil_shadow_probe.py": 1,
    "tools/aram_item_interaction_precompute.py": 1,
    "tools/aram_raw_replay.py": 2,
    "tools/aram_shadow_report.py": 1,
    "tools/arena_shadow_report.py": 1,
    "tools/ascii_escape_py.py": 2,
    "tools/atlas_fonts.py": 1,
    "tools/backfill_match_ingest_misattribution.py": 1,
    "tools/backup_irreplaceable.py": 3,
    "tools/bootstrap_env_check.py": 1,
    "tools/bot_merge_check.py": 3,
    "tools/build_cohort_baseline.py": 1,
    "tools/build_installer.py": 2,
    "tools/build_order_coverage.py": 1,
    "tools/build_portable.py": 3,
    "tools/build_python_embed.py": 9,
    "tools/build_rank_baselines.py": 2,
    "tools/build_third_party_notices.py": 12,
    "tools/bytecode_hygiene.py": 1,
    "tools/calibrate_vision.py": 2,
    "tools/caveman_default.py": 1,
    "tools/champ_select_shadow_report.py": 1,
    "tools/champion_loadout_align.py": 2,
    "tools/champion_loadout_autogen.py": 2,
    "tools/champion_loadout_cleanup_pollution_item213.py": 1,
    "tools/champion_loadout_collapse_to_paths.py": 3,
    "tools/champion_loadout_sweep_item_s8.py": 1,
    "tools/champion_loadout_validate_meta.py": 1,
    "tools/ci_impact_selector.py": 3,
    "tools/citation_audit.py": 2,
    "tools/claude_quota_watch.py": 1,
    "tools/compare_101qq_vs_ddragon.py": 1,
    "tools/console_flash_attribute.py": 2,
    "tools/console_flash_control.py": 1,
    "tools/console_flash_detector.py": 1,
    "tools/cost_health_watchdog.py": 2,
    "tools/credential_history_scan.py": 5,
    "tools/daemon_slayer_abilities_extract.py": 1,
    "tools/daemon_slayer_build_orders_generate.py": 1,
    "tools/daemon_slayer_cdragon_ratio_extract.py": 2,
    "tools/daemon_slayer_cdragon_spell_extract.py": 2,
    "tools/daemon_slayer_extract.py": 5,
    "tools/daemon_slayer_pickban_targets_generate.py": 1,
    "tools/daemon_slayer_wiki_ability_extract.py": 2,
    "tools/daemon_slayer_wiki_stats_extract.py": 1,
    "tools/ddragon_mirror_refresh.py": 13,
    "tools/det_coach_shadow_report.py": 1,
    "tools/dev_cli.py": 1,
    "tools/drift_guard.py": 1,
    "tools/ds_allyamp_build.py": 1,
    "tools/ds_antitank_build.py": 1,
    "tools/ds_block_scanner.py": 2,
    "tools/ds_calibration_report.py": 1,
    "tools/ds_cc_conditional_to_json.py": 3,
    "tools/ds_cc_output_build.py": 1,
    "tools/ds_cdragon_drift_audit.py": 1,
    "tools/ds_cond_inspect.py": 1,
    "tools/ds_cond_pair_prefilter.py": 1,
    "tools/ds_cross_eval/aggregate.py": 2,
    "tools/ds_cross_eval/probe_champion.py": 2,
    "tools/ds_cross_eval/run_all.py": 2,
    "tools/ds_execute_prefilter.py": 1,
    "tools/ds_extendedduel_build.py": 1,
    "tools/ds_feed_index.py": 2,
    "tools/ds_feed_watch.py": 8,
    "tools/ds_form_index_prefilter.py": 1,
    "tools/ds_keepalive.py": 2,
    "tools/ds_matchdb_mcp_server.py": 12,
    "tools/ds_max_priority_prefilter.py": 1,
    "tools/ds_mobility_build.py": 1,
    "tools/ds_objdamage_build.py": 1,
    "tools/ds_onhit_ap_prefilter.py": 1,
    "tools/ds_parity_map.py": 2,
    "tools/ds_parity_run.py": 3,
    "tools/ds_patch_diff.py": 5,
    "tools/ds_scaling_build.py": 1,
    "tools/ds_sustain_build.py": 1,
    "tools/ds_threatrange_build.py": 1,
    "tools/ds_unmapped_key_prefilter.py": 1,
    "tools/ds_waveclear_build.py": 1,
    "tools/ds_wiki_staleness_check.py": 2,
    "tools/ds_windup_offset_compare.py": 4,
    "tools/ds_zonecontrol_build.py": 1,
    "tools/edit_lint_check.py": 1,
    "tools/freeze_witness.py": 4,
    "tools/game_data_pipeline.py": 3,
    "tools/gated_b29_window_parity.py": 1,
    "tools/gated_bench_swap_probe.py": 1,
    "tools/gated_ds_flag_eyeball.py": 2,
    "tools/gated_frame_readback.py": 1,
    "tools/gated_g101_cs_cards.py": 5,
    "tools/gated_g103_cc_pressure.py": 2,
    "tools/gated_g232_layout_diff.py": 7,
    "tools/gated_g236_loadout_push.py": 1,
    "tools/gated_g237_lband_shadow.py": 1,
    "tools/gated_g238_top_pick_flip.py": 1,
    "tools/gated_g239_wave_clock.py": 4,
    "tools/gated_g240_ratio_spot.py": 4,
    "tools/gated_g241_ocr_native.py": 1,
    "tools/gated_g242_zoi_check.py": 5,
    "tools/gated_g245_spawn_stream.py": 3,
    "tools/gated_g246_killer_readers.py": 2,
    "tools/gated_g303_variant_reach.py": 1,
    "tools/gated_g311_cc_blended_chip.py": 2,
    "tools/gated_g312_aram_debounce_lag.py": 4,
    "tools/gated_g313_mayhem_aug.py": 3,
    "tools/gated_g314_tower_input.py": 6,
    "tools/gated_g316_shadow_game_id.py": 1,
    "tools/gated_g412_capgap_chip.py": 6,
    "tools/gated_g413_pulse_ration.py": 4,
    "tools/gated_g416_counter_chips.py": 4,
    "tools/gated_g417_onhit_render.py": 6,
    "tools/gated_g418_jhin_lethality.py": 5,
    "tools/gated_g419_cache_freeze.py": 3,
    "tools/gated_g423_base_capture.py": 6,
    "tools/gated_g424_calib_ready.py": 3,
    "tools/gated_g426_pgr_edge.py": 3,
    "tools/gated_g505_mode_mods.py": 7,
    "tools/gated_g506_debounce_lag.py": 5,
    "tools/gated_g5_focus_layout.py": 6,
    "tools/gated_g601_shell_fresh.py": 3,
    "tools/gated_g704_st_census.py": 7,
    "tools/gated_g714_hp_curve.py": 3,
    "tools/gated_g715_crit_share.py": 3,
    "tools/gated_g717_arena_readback.py": 9,
    "tools/gated_g718_carry_fold.py": 2,
    "tools/gated_live_probe.py": 2,
    "tools/gated_lx01_draft_check.py": 4,
    "tools/gated_lx02_payload_check.py": 1,
    "tools/gated_lx03_session_check.py": 1,
    "tools/gated_lx04_cast_check.py": 2,
    "tools/gated_lx05_tape_check.py": 3,
    "tools/gated_lx06_events_check.py": 4,
    "tools/gated_lx07_recap_check.py": 4,
    "tools/gated_lx08_ranks_check.py": 3,
    "tools/gated_lx09_mark_check.py": 5,
    "tools/gated_lx11_minimap_check.py": 12,
    "tools/gated_rm869_vision_fields.py": 6,
    "tools/gated_rm881_duo_lobby.py": 1,
    "tools/gated_tft15_planner.py": 4,
    "tools/gated_tft_live_keys.py": 4,
    "tools/gated_tft_lt02r.py": 6,
    "tools/gated_tft_qa_summary.py": 1,
    "tools/gated_tls_2999_probe.py": 7,
    "tools/gated_vision_pillow.py": 1,
    "tools/gated_y01_chain_report.py": 3,
    "tools/gen_archmap.py": 1,
    "tools/gen_state_schema.py": 1,
    "tools/hotfix_kaisa_aram_ashe_sr_item263.py": 2,
    "tools/hotfix_ranged_only_melee_loadouts.py": 2,
    "tools/hotfix_sibling_pollution_item269.py": 2,
    "tools/hotfix_thin_aram_adc_item275.py": 3,
    "tools/hotfix_thin_aram_pollution_item276.py": 3,
    "tools/hotfix_zaahen_loadout_item277.py": 3,
    "tools/hotkey_listener.py": 2,
    "tools/hz_mismatch_diagnose.py": 1,
    "tools/hz_shadow_arena_contamination.py": 1,
    "tools/hz_shadow_report.py": 1,
    "tools/ignored_prune_manifest.py": 1,
    "tools/inbox_responder_runner.py": 15,
    "tools/keybind_listener.py": 1,
    "tools/ladder_role_scout.py": 1,
    "tools/landing_sampler.py": 6,
    "tools/lane_doc_sections.py": 4,
    "tools/lane_usage_median.py": 3,
    "tools/laning_verdict_information_probe.py": 4,
    "tools/lcu_agent.py": 7,
    "tools/lcu_push_watcher.py": 1,
    "tools/live_benchmark_band_report.py": 1,
    "tools/live_flip_watcher.py": 1,
    "tools/live_write_tracer.py": 5,
    "tools/liveclient_shape_audit.py": 3,
    "tools/logger_leak_census.py": 1,
    "tools/macro_response_shadow_report.py": 1,
    "tools/match_monitor.py": 4,
    "tools/md_guard_selector.py": 1,
    "tools/migrate_abilities_nested_hp_s223.py": 1,
    "tools/migrate_abilities_unit_variants_s224.py": 1,
    "tools/mine_event_patterns.py": 2,
    "tools/moon_sync_poller.py": 4,
    "tools/objective_playbook_shadow_report.py": 1,
    "tools/ocr_shadow_report.py": 1,
    "tools/outbound_reciprocity_check.py": 5,
    "tools/overlay_legibility_preview.py": 1,
    "tools/overlay_live_frame_probe.py": 2,
    "tools/p3_ascii_census.py": 4,
    "tools/p3_ascii_sweep.py": 1,
    "tools/package_portable.py": 2,
    "tools/perseus_recall.py": 1,
    "tools/perseus_sync.py": 4,
    "tools/pgr_event_report.py": 1,
    "tools/phase_watcher.py": 10,
    "tools/probe_101qq_hero_rank_double.py": 1,
    "tools/progress_watch.py": 5,
    "tools/pseudo_screen_overlay.py": 1,
    "tools/pytest_guard.py": 1,
    "tools/ratchet_rules_union.py": 4,
    "tools/rc_facts.py": 1,
    "tools/recover_match_via_match_v5.py": 2,
    "tools/regen_arena_laning_table.py": 1,
    "tools/regen_ranged_marksman_builds_item213.py": 1,
    "tools/repair_mojibake.py": 1,
    "tools/repair_spend_ledger.py": 2,
    "tools/repin_subagent_cli.py": 3,
    "tools/replay_build_order_validate.py": 1,
    "tools/replay_chain_watch.py": 3,
    "tools/replay_laning_verdict_validate.py": 1,
    "tools/replay_matchup_validate.py": 1,
    "tools/replay_pickban_validate.py": 7,
    "tools/replay_roster_pull.py": 1,
    "tools/replay_session.py": 5,
    "tools/repo_insights.py": 11,
    "tools/rewrite_sha_citations.py": 1,
    "tools/rm_id_registry.py": 3,
    "tools/rofl_archiver.py": 1,
    "tools/rofl_dedupe.py": 2,
    "tools/rofl_tracked_backfill.py": 1,
    "tools/run_packaged_smoke.py": 4,
    "tools/run_phase2_perf.py": 1,
    "tools/run_phase2_smoke.py": 1,
    "tools/sanitize_agent6_reports.py": 1,
    "tools/scheduled_boot_verify.py": 1,
    "tools/screen_agent.py": 2,
    "tools/session_checklist.py": 1,
    "tools/session_intent.py": 1,
    "tools/session_steer.py": 1,
    "tools/shadow_archive_split.py": 3,
    "tools/sibling_name_sweep.py": 3,
    "tools/sibling_sweep_ci.py": 6,
    "tools/slice_orchestrator.py": 9,
    "tools/slot_bucket_audit.py": 3,
    "tools/spec_watch.py": 3,
    "tools/stop_claim_gate.py": 3,
    "tools/strip_em_dashes.py": 1,
    "tools/strip_smart_quotes.py": 1,
    "tools/strip_u2500.py": 1,
    "tools/text_first_guard.py": 3,
    "tools/tft_cv_accuracy.py": 9,
    "tools/timeline_ingest.py": 2,
    "tools/truth_gate.py": 2,
    "tools/unresolved_token_scan.py": 1,
    "tools/upstream_drift_check.py": 9,
    "tools/validate_loadouts.py": 1,
    "tools/vision_atlas_validate.py": 1,
    "tools/web_ascii_sweep.py": 8,
}

_TOTAL = 1169
_FILES = 417
_TOP_DIRS = {
    "tools": 673, "ops": 178, "scripts": 87, "core": 64, "docs": 53, "tft": 52, "agents": 21, "<root>": 12, "lib": 9, "lcu": 7, "modules": 6, "dashboard": 5, "coaches": 2,
}
_SPLITS = {
    "name_token": 1169, "module_level": 1167, "in_except_handler": 2, "async": 0, "decorated": 1, "dunder": 0,
    "method": 0, "nested": 0, "yield": 3, "annotated_return": 1020,
}

# The frozen files (counted, never edited), the cross-repo byte-pinned files (none carries a row) and the launcher.
_FROZEN_ROWS = {"main.py": 1, "ops/rc_supervisor.py": 3}
_FROZEN = {
    "main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
    "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/__init__.py", "app/_loop.py", "app/_health_monitor.py",
    "app/_remediation.py", "app/_state_authority.py", "app/_overlay_manager.py", "app/_game_lifecycle.py",
}
_BYTE_PINNED = {"ops/loop/slots.py", "ops/loop/winmutex.py"}
_LAUNCHER_ROWS = {
    "ops/launcher/first_run.py": 3, "ops/launcher/service_host.py": 5, "ops/launcher/update_cycle.py": 6,
    "ops/launcher/updater.py": 11,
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


def _defs_by_row(tree: ast.Module) -> dict[int, list[ast.FunctionDef | ast.AsyncFunctionDef]]:
    """Every function definition in the file, keyed by the row of its ``def`` keyword."""
    out: dict[int, list[ast.FunctionDef | ast.AsyncFunctionDef]] = {}
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out.setdefault(n.lineno, []).append(n)
    return out


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _ in _prod_diagnostics())
    assert dict(actual) == _CENSUS, (
        "production census of undocumented public functions moved: a new finding is a new public function with no "
        "docstring (document it, or add a row here on purpose); a missing one means the row is stale. "
        f"actual={dict(actual)}"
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
    """Frozen and launcher rows are counted by name and never edited; the byte-pinned pair carries none."""
    assert {rel: n for rel, n in _CENSUS.items() if rel in _FROZEN} == _FROZEN_ROWS
    assert not [rel for rel in _CENSUS if rel in _BYTE_PINNED], "a cross-repo byte-pinned file carries a row"
    assert {rel: n for rel, n in _CENSUS.items() if rel.startswith("ops/launcher/")} == _LAUNCHER_ROWS


def test_every_site_is_a_function_name_token():
    """Each finding is exactly the name token of one ``def``; the shape splits are exact."""
    trees: dict[str, tuple[dict, list[str]]] = {}
    parents: dict[int, ast.AST] = {}
    splits: Counter = Counter()
    total = 0
    for rel, d in _prod_diagnostics():
        total += 1
        start, end = d["location"], d["end_location"]
        if rel not in trees:
            text = (REPO_ROOT / rel).read_text(encoding="utf-8")
            tree = ast.parse(text)
            for parent in ast.walk(tree):
                for child in ast.iter_child_nodes(parent):
                    parents[id(child)] = parent
            trees[rel] = (_defs_by_row(tree), text.splitlines())
        defs, lines = trees[rel]
        hits = defs.get(start["row"], [])
        assert len(hits) == 1, f"{rel}:{start['row']}: expected exactly one function definition, got {len(hits)}"
        fn = hits[0]
        assert start["row"] == end["row"], f"{rel}:{start['row']} the finding spans more than one line"
        token = lines[start["row"] - 1][start["column"] - 1:end["column"] - 1]
        assert token == fn.name, f"{rel}:{start['row']} the finding spans {token!r}, not the name {fn.name!r}"
        scope = parents[id(fn)]
        splits["name_token"] += 1
        splits["module_level"] += isinstance(scope, ast.Module)
        splits["in_except_handler"] += isinstance(scope, ast.ExceptHandler)
        splits["method"] += isinstance(scope, ast.ClassDef)
        splits["nested"] += isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef))
        splits["async"] += isinstance(fn, ast.AsyncFunctionDef)
        splits["decorated"] += bool(fn.decorator_list)
        splits["dunder"] += fn.name.startswith("__")
        splits["yield"] += any(isinstance(n, (ast.Yield, ast.YieldFrom)) for n in ast.walk(fn))
        splits["annotated_return"] += fn.returns is not None
    assert total == _TOTAL
    assert {k: splits.get(k, 0) for k in _SPLITS} == _SPLITS


def test_the_d103_rule_stays_unselected():
    """Pinned as a census BECAUSE ruff.toml never selects it; if it is selected, ruff itself enforces the rule."""
    cfg = tomllib.loads((REPO_ROOT / "ruff.toml").read_text(encoding="utf-8"))
    selected = cfg["lint"]["select"]
    assert not [s for s in selected if s in ("ALL", "D") or s.startswith("D1")], (
        "D103 is selected: retire this census for the rule gate"
    )


def test_census_files_report_the_same_total_directly():
    """A run over just the census files (no walk, no filter) reports the pinned total."""
    found = _ruff(sorted(_CENSUS))
    assert len(found) == _TOTAL


def test_probe_flags_undocumented_public_functions_but_not_the_near_misses():
    """Positive control: the rule sees a public module-level function with no docstring, and not the near misses."""
    src = (
        "def undocumented():\n"  # D103
        "    return 1\n"
        "def documented():\n"  # clean: has a docstring
        '    """Say what it does."""\n'
        "    return 2\n"
        "def _private():\n"  # clean: private
        "    return 3\n"
        "class C:\n"
        "    def method(self):\n"  # clean for D103 (a method is D102)
        "        return 4\n"
        "async def undocumented_async():\n"  # D103
        "    return 5\n"
    )
    found = _ruff(["--stdin-filename", "probe.py", "-"], stdin=src)
    assert sorted(d["location"]["row"] for d in found) == [1, 11]
