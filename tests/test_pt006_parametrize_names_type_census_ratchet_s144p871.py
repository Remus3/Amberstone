"""S144-P-871 - ruff PT006 (``pytest.mark.parametrize`` names passed as a comma string, not a tuple) is pinned as an exact census.

Measured 2026-11-13 with ``ruff --isolated --target-version py39 --select PT006`` over every tracked
``.py`` minus the vendored ``ops/fleet_kit`` and the agent3 suite: 875 findings in 493 files (re-pinned at s185 C13), one message, ALL of them
test code (production carries zero, asserted separately). ``ruff.toml`` selects only E, F, I, UP, B and BLE, so PT006
never runs and no test named it. Every finding is the first argument of a ``pytest.mark.parametrize`` call written as a
string literal that names more than one argument (``"a, b"``), where the pytest style guide wants ``("a", "b")``.

The sites are counted, not rewritten: the string form is valid pytest at every supported version, and a bulk
``--unsafe-fixes`` rewrite is a 493-file edit to test modules other lanes are changing, for no behaviour gain. A NEW comma
string cannot enter unless this census is edited on purpose.

Each row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the census, so
the table never carries a dead or stale row (the baseline only shrinks). The run uses NO config (``--isolated``).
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

_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# test file -> exact PT006 finding count.
_CENSUS = {
    "agents/daemon_slayer/tests/test_a07_passive_aura_ability_damage.py": 1,
    "agents/daemon_slayer/tests/test_ability_base_overrides.py": 1,
    "agents/daemon_slayer/tests/test_cdragon_ratio_matcher.py": 1,
    "agents/daemon_slayer/tests/test_cdragon_surplus_ad_a29.py": 7,
    "agents/daemon_slayer/tests/test_ehp_nonfinite_knobs_s144d164.py": 2,
    "agents/daemon_slayer/tests/test_hps_targets_override_range_s144d163.py": 1,
    "agents/daemon_slayer/tests/test_kit_conversion_live_data_s144d424.py": 2,
    "agents/daemon_slayer/tests/test_kit_penetration_nan_clamp_s144d167.py": 1,
    "agents/daemon_slayer/tests/test_missile_item233.py": 1,
    "agents/daemon_slayer/tests/test_null_damage_type_overrides_2026_05_31.py": 4,
    "agents/daemon_slayer/tests/test_onhit_dps.py": 1,
    "agents/daemon_slayer/tests/test_rm595_flat_reduction_zero_skip.py": 3,
    "agents/daemon_slayer/tests/test_rune_offense_nonfinite_s144d111.py": 1,
    "agents/daemon_slayer/tests/test_rune_procs_nonfinite_s144d115.py": 1,
    "agents/daemon_slayer/tests/test_server_blank_numeric_and_only_s144d50.py": 3,
    "agents/daemon_slayer/tests/test_server_block_index_integral_float_s144d47.py": 2,
    "agents/daemon_slayer/tests/test_server_combo_sequence_whitespace_s144d49.py": 1,
    "agents/daemon_slayer/tests/test_server_dict_key_non_dict_s144d43.py": 1,
    "agents/daemon_slayer/tests/test_server_dict_key_whitespace_s144d51.py": 1,
    "agents/daemon_slayer/tests/test_server_float_key_overflow_s144d54.py": 2,
    "agents/daemon_slayer/tests/test_server_int_key_fractional_s144d46.py": 1,
    "agents/daemon_slayer/tests/test_server_list_element_type_s144d44.py": 1,
    "agents/daemon_slayer/tests/test_server_list_float_element_s144d45.py": 1,
    "agents/daemon_slayer/tests/test_server_max_priority_whitespace_s144d48.py": 2,
    "agents/daemon_slayer/tests/test_server_nested_dict_key_whitespace_s144d52.py": 1,
    "agents/daemon_slayer/tests/test_server_opt_bool_garbage_string_s144d41.py": 1,
    "agents/daemon_slayer/tests/test_server_opt_bool_nonfinite_s144d40.py": 1,
    "agents/daemon_slayer/tests/test_server_string_key_non_string_s144d42.py": 1,
    "agents/daemon_slayer/tests/test_spell_shield_ally_grant_registries_live_text_s144d310.py": 1,
    "agents/daemon_slayer/tests/test_sweep_scenarios_junk_axis_s144d186.py": 1,
    "agents/daemon_slayer/tests/test_target_current_hp_pct_range_s144d157.py": 2,
    "tests/snapshot_panels/test_active_match_narrow_reflow.py": 2,
    "tests/snapshot_panels/test_active_match_review_r30.py": 1,
    "tests/snapshot_panels/test_active_match_view.py": 1,
    "tests/snapshot_panels/test_active_match_view_fits_viewport.py": 3,
    "tests/snapshot_panels/test_am_map_overlay_canvas_fits.py": 3,
    "tests/snapshot_panels/test_am_sub_brawl_words_s144u894.py": 2,
    "tests/snapshot_panels/test_am_sub_idle_words_s144u830.py": 2,
    "tests/snapshot_panels/test_am_sub_live_words_s144u832.py": 3,
    "tests/snapshot_panels/test_am_sub_mayhem_words_s144u892.py": 1,
    "tests/snapshot_panels/test_build_insights_min_change_in_flight_s144u950.py": 1,
    "tests/snapshot_panels/test_build_insights_narrow_table_scroll.py": 2,
    "tests/snapshot_panels/test_champ_select_aram_family_mode_s144u905.py": 1,
    "tests/snapshot_panels/test_champ_select_build_chooser_keyboard.py": 1,
    "tests/snapshot_panels/test_champ_select_cc_chip_mode_s144u908.py": 1,
    "tests/snapshot_panels/test_champ_select_cell_shape.py": 1,
    "tests/snapshot_panels/test_champ_select_counter_keyboard.py": 1,
    "tests/snapshot_panels/test_champ_select_display_names.py": 1,
    "tests/snapshot_panels/test_champ_select_personal_build_mode_s144u910.py": 1,
    "tests/snapshot_panels/test_champ_select_pickban_keyboard.py": 2,
    "tests/snapshot_panels/test_champ_select_rune_side_keyboard.py": 1,
    "tests/snapshot_panels/test_champ_select_view.py": 1,
    "tests/snapshot_panels/test_chrome_narrow_reflow.py": 1,
    "tests/snapshot_panels/test_clicked_controls_named_s144u815.py": 2,
    "tests/snapshot_panels/test_close_buttons_name_their_surface.py": 1,
    "tests/snapshot_panels/test_companion_reflow.py": 2,
    "tests/snapshot_panels/test_ctrl_k_needs_a_rendered_prompt.py": 1,
    "tests/snapshot_panels/test_ds_champ_display_name.py": 1,
    "tests/snapshot_panels/test_ds_matchup_grid_fits.py": 5,
    "tests/snapshot_panels/test_ds_matchup_swing_marker_whole.py": 5,
    "tests/snapshot_panels/test_ds_shaper_preview_holds_height.py": 1,
    "tests/snapshot_panels/test_duration_winrate_measured_per_mode.py": 1,
    "tests/snapshot_panels/test_every_control_named_s144u791.py": 1,
    "tests/snapshot_panels/test_footer_chip_parity.py": 1,
    "tests/snapshot_panels/test_footer_controls_floor.py": 3,
    "tests/snapshot_panels/test_footer_status_items.py": 1,
    "tests/snapshot_panels/test_footer_version_stamp.py": 3,
    "tests/snapshot_panels/test_home_find_match_pick_focus.py": 1,
    "tests/snapshot_panels/test_hotkey_letter_owners.py": 1,
    "tests/snapshot_panels/test_item_tooltip_keyboard.py": 1,
    "tests/snapshot_panels/test_letter_shortcuts_input_kinds.py": 2,
    "tests/snapshot_panels/test_op_score_measured_per_mode.py": 1,
    "tests/snapshot_panels/test_overlay_capgap_below_top_anchored_build.py": 3,
    "tests/snapshot_panels/test_overlay_capgap_yields_bottom_anchored_build.py": 2,
    "tests/snapshot_panels/test_overlay_capgap_yields_to_later_growth.py": 1,
    "tests/snapshot_panels/test_overlay_stats_kda_one_decimal.py": 1,
    "tests/snapshot_panels/test_overlay_tft_heads_semantics.py": 2,
    "tests/snapshot_panels/test_overlay_tft_title_overflow_semantics.py": 2,
    "tests/snapshot_panels/test_overlay_tft_vitals_semantics.py": 1,
    "tests/snapshot_panels/test_perf_curve_measured_per_mode.py": 2,
    "tests/snapshot_panels/test_pgr_arena_build_item_names.py": 2,
    "tests/snapshot_panels/test_pgr_build_wpa_trinket_slot.py": 2,
    "tests/snapshot_panels/test_pgr_chart_arena_team.py": 1,
    "tests/snapshot_panels/test_pgr_chart_vision_row.py": 1,
    "tests/snapshot_panels/test_pgr_damage_bench_names_share_s144u824.py": 2,
    "tests/snapshot_panels/test_pgr_team_column_mode_wording.py": 2,
    "tests/snapshot_panels/test_replay_minimap_map_family_s144u915.py": 2,
    "tests/snapshot_panels/test_replay_queue_game_mode_s144u918.py": 1,
    "tests/snapshot_panels/test_spike_curve.py": 1,
    "tests/snapshot_panels/test_stale_fade_view_t12.py": 1,
    "tests/snapshot_panels/test_tab_bars_selected_state.py": 4,
    "tests/snapshot_panels/test_text_inputs_named_s144u790.py": 1,
    "tests/snapshot_panels/test_tft_board_item_lines.py": 1,
    "tests/snapshot_panels/test_tft_board_more_cue.py": 2,
    "tests/snapshot_panels/test_tft_board_unit_columns.py": 3,
    "tests/snapshot_panels/test_tft_board_unit_names_whole.py": 2,
    "tests/snapshot_panels/test_tft_compbook_head_meta_s144u844.py": 1,
    "tests/snapshot_panels/test_tft_compbook_merged_words_s144u846.py": 1,
    "tests/snapshot_panels/test_tft_compbook_pick_switch_s144u859.py": 1,
    "tests/snapshot_panels/test_tft_compbook_sample_wrap_s144u839.py": 4,
    "tests/snapshot_panels/test_tft_lobby_row_fits.py": 4,
    "tests/snapshot_panels/test_tft_stat_strip_reflow.py": 2,
    "tests/snapshot_panels/test_theme_swap_reads_settled.py": 1,
    "tests/snapshot_panels/test_ui_mock_active_match_mayhem.py": 1,
    "tests/snapshot_panels/test_ui_mock_arena_last_match_shape.py": 1,
    "tests/snapshot_panels/test_user_builds_editor_title_clamp.py": 1,
    "tests/snapshot_panels/test_user_builds_form_caps_are_the_store_caps.py": 1,
    "tests/snapshot_panels/test_user_builds_row_actions_hit.py": 1,
    "tests/snapshot_panels/test_user_builds_rune_tabs.py": 4,
    "tests/snapshot_panels/test_view_section_sub_floor.py": 1,
    "tests/snapshot_panels/test_view_sections_named_s144u887.py": 1,
    "tests/test_adaptation_hint_aggregates_true_audit_s144.py": 1,
    "tests/test_adaptation_hint_digest_true_audit_s144.py": 1,
    "tests/test_adaptation_hint_since_count_s144r31a2.py": 2,
    "tests/test_adaptation_latch_true_audit_s144.py": 2,
    "tests/test_adr012_adr013_claims_s144p976.py": 1,
    "tests/test_adr014_laning_cites_by_symbol_s144d194.py": 1,
    "tests/test_agent0_evaluator_hardening_s144t686.py": 2,
    "tests/test_anthropic_key_true_audit_s144.py": 1,
    "tests/test_ap_assassin_override.py": 1,
    "tests/test_api_key_single_lookup_env_apikey.py": 1,
    "tests/test_aram_coach_item_interaction_wiring.py": 1,
    "tests/test_aram_comp_verdict.py": 1,
    "tests/test_aram_item_interaction.py": 1,
    "tests/test_aram_macro_modules_cite_symbols_s144p83.py": 2,
    "tests/test_archetype_axis_correction.py": 2,
    "tests/test_archetype_dispatch_true_audit_s144t168.py": 2,
    "tests/test_archetype_picks_ddragon_drift_s156.py": 1,
    "tests/test_arena_coach_shadow_focus_board_rm844.py": 1,
    "tests/test_arena_item_advisor_load_failure.py": 3,
    "tests/test_arena_item_advisor_true_audit_s144t164.py": 5,
    "tests/test_arena_modules_cite_symbols_s144p81.py": 1,
    "tests/test_arena_shadow_report_class_map_rm868.py": 5,
    "tests/test_arm_confirm_steer_cites_s144p50.py": 1,
    "tests/test_arm_window_finite_s144q54.py": 1,
    "tests/test_atlas_fonts.py": 1,
    "tests/test_atomic_write_guard_rm258_rm261.py": 1,
    "tests/test_backfill_home_items_from_rewind_true_audit_s144.py": 1,
    "tests/test_benchmarks_true_audit_s144t225.py": 3,
    "tests/test_boots_ids_complete_s144q228.py": 1,
    "tests/test_build_order_content_freshness.py": 3,
    "tests/test_build_planner_scoring_true_audit_s144.py": 1,
    "tests/test_build_portable_backend_manifest_pkg6b.py": 1,
    "tests/test_build_portable_bundle_pkg.py": 1,
    "tests/test_builders_ascii_s144r33c.py": 1,
    "tests/test_builders_lcu_enrich_hardening_s144t217.py": 2,
    "tests/test_cache_db_modules_cite_symbols_s144p84.py": 2,
    "tests/test_cache_engine_true_audit_s144.py": 1,
    "tests/test_calc_win_pct_type_clamp.py": 1,
    "tests/test_carry_benchmarks_true_audit_s144.py": 2,
    "tests/test_carry_share_hardening_s144t597.py": 20,
    "tests/test_cc_conditional_impact_context_hardening.py": 1,
    "tests/test_cdragon_writers_polled_json_s144p15.py": 3,
    "tests/test_champ_kit_data_hardening_s144t161.py": 1,
    "tests/test_champ_select_advisor_true_audit_s144t727.py": 1,
    "tests/test_champ_select_coach_audit_s144.py": 2,
    "tests/test_champ_select_shape_true_audit_s144t463.py": 1,
    "tests/test_champion_fallback_true_audit_s144.py": 2,
    "tests/test_champion_movespeed.py": 1,
    "tests/test_ci_collects_orphan_suite_trees.py": 2,
    "tests/test_ci_fail_fast_names_rm2037.py": 1,
    "tests/test_ci_impact_selector.py": 3,
    "tests/test_ci_sibling_sweep_tree_wiring.py": 1,
    "tests/test_clamp_expression_ratchet_s144p124.py": 5,
    "tests/test_claude_project.py": 1,
    "tests/test_claude_project_true_audit_s144t472.py": 2,
    "tests/test_claude_settings_template.py": 1,
    "tests/test_coaches_feedback_true_audit_s144t309.py": 1,
    "tests/test_coherence_rerank_true_audit_s144.py": 1,
    "tests/test_cohort_baseline_true_audit_s144.py": 1,
    "tests/test_corpus_hygiene_true_audit_s144t156.py": 2,
    "tests/test_dash_token_callers_wa7_pkg6.py": 2,
    "tests/test_dashboard_bind_profile_pkg.py": 7,
    "tests/test_dashboard_errors_true_audit_s144.py": 2,
    "tests/test_dashboard_modules_cite_symbols_s144p87.py": 2,
    "tests/test_dashboard_redirect_allowlist_rm772.py": 1,
    "tests/test_dashboard_redirect_location_rm745.py": 2,
    "tests/test_ddragon_fetch_true_audit_s144t240.py": 2,
    "tests/test_ddragon_mirror_atomic_write_rm258.py": 1,
    "tests/test_ddragon_mirror_refresh.py": 2,
    "tests/test_dead_weight_lint_bundle_ratchet_s144p270.py": 1,
    "tests/test_death_patterns_loader_hardening_s144t133.py": 1,
    "tests/test_decision_detector_lane8_cycle12.py": 1,
    "tests/test_det_coach_shadow_true_audit_s144.py": 2,
    "tests/test_discover_champion_codes_hardening_s144t1075.py": 1,
    "tests/test_disk_guard.py": 1,
    "tests/test_drain_waves_2_3_worktree_setup.py": 1,
    "tests/test_ds_burst_target_audit_s144t981.py": 5,
    "tests/test_ds_capability_gap_true_audit_s144t147.py": 1,
    "tests/test_ds_champion_fight_length_hardening.py": 1,
    "tests/test_ds_client_onhit_tags_s144d27.py": 1,
    "tests/test_ds_cross_eval_probe_champion_true_audit_s144t519.py": 1,
    "tests/test_ds_engine_reject_log_clip_s144d55.py": 1,
    "tests/test_ds_extract_aram_neutral_rm805.py": 1,
    "tests/test_ds_extract_ddragon_counts.py": 1,
    "tests/test_ds_extract_import_no_log_rm828b.py": 2,
    "tests/test_ds_extract_lolmath_block_coverage.py": 1,
    "tests/test_ds_extract_lolmath_blocks_rm807.py": 3,
    "tests/test_ds_extract_lolmath_cooldowns_rm807c.py": 4,
    "tests/test_ds_extract_lolmath_ratings.py": 1,
    "tests/test_ds_extract_upstream_counts_rm807.py": 1,
    "tests/test_ds_file_line_cites_ag_s144d33.py": 1,
    "tests/test_ds_file_line_cites_ai_s144d33.py": 1,
    "tests/test_ds_onhit_ap_roster_true_audit_s144t365.py": 1,
    "tests/test_ds_post_int_fields_http_contract_q090.py": 3,
    "tests/test_ds_route_override_rm80_onhit_siblings.py": 1,
    "tests/test_ds_scaling_hint.py": 2,
    "tests/test_ds_sidecar_edge_block_refusal_s134d04.py": 1,
    "tests/test_ds_support_route_overrides.py": 2,
    "tests/test_duration_winrate_hardening_s144t126.py": 1,
    "tests/test_dynamic_sql_site_ratchet_s144p324.py": 1,
    "tests/test_e_move_helpers.py": 2,
    "tests/test_edge_watcher_true_audit_s144.py": 1,
    "tests/test_enemy_aware_stats_true_audit_s144.py": 1,
    "tests/test_experimental_builder_true_audit_s144.py": 1,
    "tests/test_fetch_cdragon_tft.py": 1,
    "tests/test_fetch_tft_icons_cli_s144t.py": 1,
    "tests/test_fleet_route_true_audit_s144t178.py": 1,
    "tests/test_game_data_build_true_audit_s144t1575.py": 3,
    "tests/test_game_data_fetch_true_audit_s144t1539.py": 1,
    "tests/test_game_data_sources_hardening_s144t702.py": 3,
    "tests/test_game_host.py": 1,
    "tests/test_game_ingest_hardening_s144t163.py": 1,
    "tests/test_gated_b29_window_parity.py": 6,
    "tests/test_gated_g101_cs_cards.py": 6,
    "tests/test_gated_g103_cc_pressure.py": 1,
    "tests/test_gated_g232_layout_diff.py": 1,
    "tests/test_gated_g232_layout_diff_true_audit_s144.py": 1,
    "tests/test_gated_g237_lband_shadow.py": 1,
    "tests/test_gated_g238_top_pick_flip.py": 1,
    "tests/test_gated_g239_wave_clock.py": 1,
    "tests/test_gated_g240_ratio_spot.py": 10,
    "tests/test_gated_g241_ocr_native.py": 3,
    "tests/test_gated_g313_mayhem_aug.py": 2,
    "tests/test_gated_g412_capgap_chip_true_audit_s144t529.py": 1,
    "tests/test_gated_g416_counter_chips.py": 1,
    "tests/test_gated_g417_onhit_render.py": 1,
    "tests/test_gated_g418_jhin_lethality.py": 1,
    "tests/test_gated_g426_pgr_edge_true_audit_s144.py": 1,
    "tests/test_gated_g601_shell_fresh.py": 3,
    "tests/test_gated_g704_st_census.py": 2,
    "tests/test_gated_lx01_draft_check.py": 1,
    "tests/test_gated_lx09_mark_check.py": 1,
    "tests/test_gated_lx11_minimap_check.py": 1,
    "tests/test_gated_tft15_planner.py": 3,
    "tests/test_gated_tft_live_keys.py": 3,
    "tests/test_gated_tls_2999_probe.py": 5,
    "tests/test_gated_y01_chain_report.py": 1,
    "tests/test_get_query_caps_rm299b.py": 2,
    "tests/test_guard_data_split_rc2.py": 3,
    "tests/test_hermeticity_prod_writes.py": 1,
    "tests/test_host_allowlist_rm759.py": 5,
    "tests/test_host_allowlist_servers_rm819.py": 1,
    "tests/test_host_head_defects_rm773.py": 1,
    "tests/test_http_host_gate_true_audit_s144.py": 1,
    "tests/test_hz_build_shadow_hardening_s144.py": 2,
    "tests/test_hz_choice_shadow_true_audit_s144.py": 3,
    "tests/test_hz_shadow_arena_contamination.py": 3,
    "tests/test_icon_downloader_true_audit_s144t448.py": 1,
    "tests/test_inbox_responder_exec.py": 1,
    "tests/test_inbox_responder_mutants.py": 3,
    "tests/test_inbox_responder_runner.py": 13,
    "tests/test_inbox_responder_spawn.py": 2,
    "tests/test_inbox_tick_v8.py": 1,
    "tests/test_inbox_watcher.py": 1,
    "tests/test_ingest_receipt_hardening_s144t700.py": 2,
    "tests/test_input_parser_true_audit_s144.py": 3,
    "tests/test_json_flags_true_audit_s144.py": 2,
    "tests/test_keybind_listener_true_audit_s144.py": 2,
    "tests/test_l3_crit_adc_fight_length.py": 2,
    "tests/test_lane_progress_v7.py": 1,
    "tests/test_lane_status_log_mo2215_item6.py": 2,
    "tests/test_lane_sync_landed_marker_rm2089.py": 1,
    "tests/test_laning_verdict_flip_retired.py": 1,
    "tests/test_laning_verdicts_true_audit_s144.py": 3,
    "tests/test_launcher_first_run.py": 4,
    "tests/test_launcher_host_restart_pkg6b.py": 1,
    "tests/test_launcher_key_read_rm810.py": 1,
    "tests/test_launcher_service_host.py": 3,
    "tests/test_launcher_update_cycle_pkg6b.py": 1,
    "tests/test_launcher_updater.py": 2,
    "tests/test_lcu_cmd_payload_schema_rm296a.py": 1,
    "tests/test_lcu_core_modules_cite_symbols_s144p85.py": 2,
    "tests/test_lcu_events.py": 1,
    "tests/test_lcu_inprocess_cites_symbols_s144p75.py": 1,
    "tests/test_lcu_pool_hardening_s144.py": 1,
    "tests/test_lcu_pregame_true_audit_s144.py": 3,
    "tests/test_lcu_push_watcher.py": 1,
    "tests/test_lcu_rune_writer_ddragon_drift_rm1379.py": 1,
    "tests/test_lcu_rune_writer_spell_pref_true_audit_s144.py": 1,
    "tests/test_lead_projection.py": 1,
    "tests/test_lead_projection_economy.py": 1,
    "tests/test_league_settings_true_audit_s144.py": 2,
    "tests/test_leak_classes_push_gate.py": 3,
    "tests/test_live_benchmark_band_robustness.py": 3,
    "tests/test_live_benchmark_band_shadow_true_audit_s144.py": 2,
    "tests/test_live_benchmark_band_true_audit_s144.py": 1,
    "tests/test_live_flip_watcher_hardening_s144t707.py": 1,
    "tests/test_live_item_tape_store.py": 2,
    "tests/test_live_item_tape_wiring.py": 1,
    "tests/test_live_log_isolation_rm812.py": 1,
    "tests/test_live_metrics.py": 1,
    "tests/test_live_metrics_hardening_s144.py": 1,
    "tests/test_liveclient_cache_failure_kind.py": 1,
    "tests/test_liveclient_coerce_rm602.py": 1,
    "tests/test_liveclient_true_audit_s144.py": 2,
    "tests/test_loadout_item_ids_map_legal_s144u.py": 1,
    "tests/test_loadout_sweep_guard_item_s8.py": 3,
    "tests/test_log_retention.py": 1,
    "tests/test_log_scrub_residuals_rm811b.py": 2,
    "tests/test_log_scrub_secret_redaction_s144t108.py": 2,
    "tests/test_loop_adjudicator_junk_s144t720.py": 2,
    "tests/test_loop_director_prompt_cites_s144p46.py": 1,
    "tests/test_loop_executor.py": 1,
    "tests/test_loop_monitor_true_audit_s144t304.py": 2,
    "tests/test_loopback_only_listeners_s185c35.py": 1,
    "tests/test_macro_context_true_audit_s144t349.py": 2,
    "tests/test_math_core_true_audit_s144.py": 3,
    "tests/test_mayhem_augment_source_hardening_s144.py": 1,
    "tests/test_mayhem_augment_source_rm866.py": 2,
    "tests/test_md_guard_selector_bound_argv_s144q40b.py": 1,
    "tests/test_md_guard_selector_pathspec_base_s144q39.py": 1,
    "tests/test_mia_reachability_cites_symbols_s144p78.py": 1,
    "tests/test_minimap_zoi_modules_cite_symbols_s144p82.py": 2,
    "tests/test_misc_modules_cite_symbols_s144p88.py": 2,
    "tests/test_mode_router_true_audit_s144.py": 1,
    "tests/test_module_stamp_monotonic_s144p371.py": 2,
    "tests/test_moon_sync_config_worktree_readers.py": 3,
    "tests/test_moon_sync_poller.py": 2,
    "tests/test_no_bot_push_or_ui_merge.py": 1,
    "tests/test_no_process_wide_stdlib_fakes_rm801.py": 1,
    "tests/test_no_vacuous_assert_s144p98.py": 1,
    "tests/test_obj_participation_true_audit_s144t148.py": 1,
    "tests/test_obs_publisher_audit.py": 1,
    "tests/test_obs_recorder.py": 2,
    "tests/test_onhit_ap_routing.py": 1,
    "tests/test_opening_tendency.py": 1,
    "tests/test_operator_identity_true_audit_s144t159.py": 1,
    "tests/test_ops_atomic_writers_rm261.py": 2,
    "tests/test_outbound_reciprocity_check.py": 1,
    "tests/test_overlay_legibility_cites_symbols_s144p95.py": 1,
    "tests/test_party_mains_hardening.py": 1,
    "tests/test_patch_impact_true_audit_s144t356.py": 1,
    "tests/test_pgr_death_line_family_s144u923.py": 5,
    "tests/test_pgr_first_tower_why_family_s144u921.py": 3,
    "tests/test_pgr_gold_deficit_why_family_s144u925.py": 3,
    "tests/test_pgr_wrong_team_family_s144u917.py": 7,
    "tests/test_player_gpi_robustness.py": 1,
    "tests/test_player_gpi_true_audit_s144.py": 1,
    "tests/test_plr1730_minmax_ratchet_s144p127.py": 2,
    "tests/test_polled_json_fsync_rm263.py": 1,
    "tests/test_polled_json_lane8_cycle24.py": 1,
    "tests/test_poller_true_audit_s144.py": 1,
    "tests/test_post_body_validator_rejects_rm243.py": 2,
    "tests/test_precedence_and_dead_branch_ratchet_s144p112.py": 1,
    "tests/test_precomputed_anvil_advisor_true_audit_s144t136.py": 1,
    "tests/test_precomputed_build_coach.py": 2,
    "tests/test_precomputed_build_coach_hardening_s144t673.py": 1,
    "tests/test_precomputed_laning_coach.py": 5,
    "tests/test_precomputed_replay_narrative_cites_symbols_s144p79.py": 1,
    "tests/test_probe_missing_codes_hardening_s144t1081.py": 1,
    "tests/test_proc_tree_hardening_s144t731.py": 2,
    "tests/test_progress_reaper_rm728.py": 2,
    "tests/test_pt018_ruf036_prod_ratchet_s144p175.py": 1,
    "tests/test_pth100_pth120_ratchet_s144p531.py": 1,
    "tests/test_pytest_ini_addopts_pin_s144p909.py": 1,
    "tests/test_queue_loop.py": 1,
    "tests/test_queue_loop_lane_status_rm1270.py": 2,
    "tests/test_queue_modes_true_audit_s144t177.py": 1,
    "tests/test_range_startswith_dictcomp_ratchet_s144p123.py": 4,
    "tests/test_rank_tier_live_budget.py": 1,
    "tests/test_rc_facts_cli_dispatch.py": 1,
    "tests/test_rc_state_validator_lane8_s134.py": 1,
    "tests/test_regex_match_and_implicit_optional_ratchet_s144p113.py": 1,
    "tests/test_repeated_comparison_ratchet_s144p121.py": 3,
    "tests/test_repin_designed_negative_rc5.py": 2,
    "tests/test_replay_build_order_validate_robustness.py": 1,
    "tests/test_replay_camera_audit_s144.py": 5,
    "tests/test_replay_history_audit_s144.py": 3,
    "tests/test_replay_laning_verdict_validate.py": 1,
    "tests/test_replay_roster_true_audit_s144.py": 1,
    "tests/test_repo_review_driver.py": 2,
    "tests/test_request_target_form_rm774.py": 4,
    "tests/test_responder_arming_contract.py": 2,
    "tests/test_responder_grammar_table.py": 1,
    "tests/test_responder_runner_spec_claims_s144p951.py": 2,
    "tests/test_return_ratchet_s144p144.py": 1,
    "tests/test_riot_api_match_key_namespace_rm317.py": 1,
    "tests/test_rm234_runes_single_get.py": 1,
    "tests/test_rm236_snapshot_normalizer_defects.py": 1,
    "tests/test_rm259_rating_save_outcome.py": 1,
    "tests/test_rm303_tft_unit_list_sanitizer.py": 1,
    "tests/test_rm314_rationale_cites_s144p45.py": 1,
    "tests/test_rm344_tft_coercion.py": 1,
    "tests/test_rm413_wal_pragma_result_checked.py": 7,
    "tests/test_rm414_json_flag_truthiness.py": 5,
    "tests/test_rm415_replay_seek.py": 1,
    "tests/test_rm443_core_loader_retry.py": 1,
    "tests/test_rm450_core_residuals.py": 1,
    "tests/test_rm456_champ_select_shape.py": 1,
    "tests/test_rm456_liveclient_numeric.py": 2,
    "tests/test_rm461_champ_select_shape.py": 2,
    "tests/test_rm461_liveclient.py": 2,
    "tests/test_rm813_push_gate_mount_spellings.py": 1,
    "tests/test_rm825_jsonrpc_scrub_host_residuals.py": 3,
    "tests/test_rm838_reply_scrub_ds.py": 1,
    "tests/test_rm875_apply_mode_modifiers_archetype_dispatch.py": 1,
    "tests/test_rm876_structural_mount_spellings.py": 3,
    "tests/test_rofl_archive.py": 1,
    "tests/test_rofl_highlights.py": 1,
    "tests/test_rofl_pull.py": 2,
    "tests/test_rofl_stats_backfill.py": 1,
    "tests/test_route_plain_echo_s144q65.py": 3,
    "tests/test_routes_archetype_hardening_s144t077.py": 3,
    "tests/test_routes_cc_blended_ehp_threat_true_audit_s144t371.py": 2,
    "tests/test_routes_cc_conditional_pressure_true_audit_s144t370.py": 2,
    "tests/test_routes_cc_pairing_true_audit_s144t368.py": 1,
    "tests/test_routes_coach_choice_lane8_cycle82.py": 1,
    "tests/test_routes_coach_true_audit_s144.py": 2,
    "tests/test_routes_draft_hygiene_no_echo_s144q51.py": 1,
    "tests/test_routes_duo_synergy_true_audit_s144t601.py": 3,
    "tests/test_routes_history_true_audit_s144.py": 5,
    "tests/test_routes_item_wpa_audit_s144.py": 1,
    "tests/test_routes_loadout_lane8_cycle38.py": 4,
    "tests/test_routes_metrics_true_audit_s144.py": 1,
    "tests/test_routes_moon_sync_true_audit_s144.py": 2,
    "tests/test_routes_peel_priority_true_audit_s144t369.py": 1,
    "tests/test_routes_replay_events_audit_s144.py": 1,
    "tests/test_routes_rune_wpa_audit_s144.py": 1,
    "tests/test_routes_skill_wpa_audit_s144.py": 1,
    "tests/test_routes_state_residuals_rm244.py": 1,
    "tests/test_routes_summspell_wpa_audit_s144.py": 1,
    "tests/test_safe_coach_output_true_audit_s144.py": 2,
    "tests/test_scattered_cite_symbols_s144p93.py": 2,
    "tests/test_scrapers_target_shape_s144t599.py": 6,
    "tests/test_self_cast_log_true_audit_s144.py": 1,
    "tests/test_session_hygiene.py": 1,
    "tests/test_session_hygiene_hardening_s144t355.py": 1,
    "tests/test_shadow_appenders_lf_s144p190.py": 1,
    "tests/test_shadow_archive_split_rm859.py": 1,
    "tests/test_sibling_name_sweep.py": 1,
    "tests/test_sibling_sweep_config_fail_open_rm799.py": 2,
    "tests/test_sibling_sweep_run_record_rm688.py": 1,
    "tests/test_silent_except_liveclient_subresource.py": 2,
    "tests/test_situational_true_audit_s144t425.py": 2,
    "tests/test_skins_hardening_s144t640.py": 1,
    "tests/test_skins_negative_cell_s144q292.py": 2,
    "tests/test_skip_condition_hygiene.py": 3,
    "tests/test_sleep_under_lock_census_s144p357.py": 1,
    "tests/test_small_idiom_ratchet_s144p122.py": 3,
    "tests/test_snapshot_normalizer_cites_symbols_s144p76.py": 1,
    "tests/test_snapshot_normalizer_wire_coercion.py": 1,
    "tests/test_spell_winrates_mode_table_parity_s144q60.py": 1,
    "tests/test_spend_gates_cutoff.py": 1,
    "tests/test_spike_curve_cache_bound_statcheck_mode_s144r32b.py": 1,
    "tests/test_sr_aram_worker_true_audit_s144t357.py": 1,
    "tests/test_sr_user_builds_nonstring_fields_s144q66.py": 1,
    "tests/test_stale_prose_claims_s144p227.py": 2,
    "tests/test_startswith_tuple_and_identity_comprehension_ratchet_s144p114.py": 1,
    "tests/test_stop_claim_gate_bypass_env_chdir_s144q136.py": 1,
    "tests/test_stop_claim_gate_bypass_launchers_s144q127.py": 1,
    "tests/test_stop_claim_gate_quiet_chat.py": 3,
    "tests/test_stop_claim_gate_subagent_evidence_rm687.py": 16,
    "tests/test_supervisor_ephemeral_auth_env.py": 1,
    "tests/test_supervisor_ephemeral_true_audit_s144.py": 2,
    "tests/test_supervisor_http_body_origin_rm753.py": 1,
    "tests/test_team_planner_sync_hardening_s144t1068.py": 1,
    "tests/test_tft_board_panel_s134.py": 1,
    "tests/test_tft_context.py": 1,
    "tests/test_tft_cv_ocr_fields.py": 1,
    "tests/test_tft_engine_comps_true_audit_s134.py": 1,
    "tests/test_tft_engine_milestone_floor_s144q29.py": 3,
    "tests/test_tft_engine_recommend_small_sample_s144q27.py": 1,
    "tests/test_tft_engine_recommend_true_audit_s134.py": 1,
    "tests/test_tft_engine_sample_count_s144q31.py": 1,
    "tests/test_tft_lcu_core_modules_cite_symbols_s144p89.py": 2,
    "tests/test_tft_lcu_set_wiring_s134.py": 3,
    "tests/test_tft_live_analysis_stage_gate_rm615.py": 1,
    "tests/test_tft_meta_provenance_rm846.py": 1,
    "tests/test_tft_ocr_reader_true_audit_s134.py": 2,
    "tests/test_tft_rating_from_store_n8.py": 1,
    "tests/test_tft_roll_odds.py": 15,
    "tests/test_tft_roll_odds_true_audit_s144t408.py": 1,
    "tests/test_tft_rounds_accuracy_true_audit_s134.py": 1,
    "tests/test_tft_scouting_s134.py": 2,
    "tests/test_tft_set18_schedule_lt01.py": 1,
    "tests/test_tft_set_resolver.py": 1,
    "tests/test_tft_set_true_audit_s144.py": 1,
    "tests/test_tft_stage_gate_cites_symbols_s144p80.py": 1,
    "tests/test_tft_stage_gate_rm615.py": 1,
    "tests/test_tft_standalone_client_log_s156.py": 1,
    "tests/test_tft_standalone_client_s134.py": 2,
    "tests/test_tft_standalone_true_audit_s134.py": 3,
    "tests/test_tft_strategy_review_s156.py": 1,
    "tests/test_tls_noverify_census_s144p313.py": 1,
    "tests/test_tools_vision_lib_cite_symbols_s144p92.py": 2,
    "tests/test_tracked_writer_lf_bytes.py": 1,
    "tests/test_truth_gate_head_hardening_rm775.py": 2,
    "tests/test_u2500_candidate_sweep.py": 1,
    "tests/test_usage_mcp_server_true_audit_s144.py": 2,
    "tests/test_vision_calibrator_true_audit_s144.py": 4,
    "tests/test_vision_frame_dimension_cap_rm247.py": 4,
    "tests/test_vision_game_window_true_audit_s144.py": 1,
    "tests/test_vision_http_true_audit_s144t358.py": 1,
    "tests/test_vision_obs_grab_reasons_s144q47.py": 1,
    "tests/test_vision_routing_true_audit_s144t375.py": 1,
    "tests/test_vision_template_match_true_audit_s144t132.py": 1,
    "tests/test_wallclock_wait_loop_census_s144p363.py": 1,
    "tests/test_web_js_cite_symbols_s144p101.py": 2,
    "tests/test_wiki_fetch_refusal_rm1227.py": 1,
    "tests/test_ws_server_true_audit.py": 1,
    "tests/test_xml_parser_import_census_s144p442.py": 1,
    "tests/test_zoi_district_plan_doc_claims_s144p950.py": 1,
    "tools/tests/test_wiki_ability_extract.py": 1,
}


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39", "--no-fix",
         "--no-cache", "--output-format", "json", "--select", "PT006", *args],
        cwd=REPO_ROOT, capture_output=True, text=True, timeout=300, input=stdin, check=False, **kwargs,
    )
    # ruff exits 1 when it reports anything; 2 is a real failure.
    assert proc.returncode in (0, 1), proc.stderr[-400:]
    return json.loads(proc.stdout)


def _held() -> set[str]:
    tracked = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    held = {t for t in tracked if not t.startswith(_OUT_OF_SCOPE)}
    assert len(held) > 500, "the tracked-file walk returned almost nothing"
    return held


def _raw() -> list[tuple[str, dict]]:
    held = _held()
    return [
        (rel, d)
        for d in _ruff(["."])
        if (rel := relative_posix(Path(d["filename"]).resolve())) in held
    ]


def _findings() -> list[str]:
    return sorted(rel for rel, _ in _raw())


def _is_test_code(rel: str) -> bool:
    return rel.startswith("tests/") or "/tests/" in rel or rel.rsplit("/", 1)[-1].startswith("test_")


def test_census_is_exact():
    got = dict(Counter(_findings()))
    assert got == _CENSUS, (
        "PT006 census moved (pass parametrize names as a tuple, not a comma string): "
        f"new or changed {sorted(set(got.items()) ^ set(_CENSUS.items()))}"
    )


def test_production_code_has_zero_pt006():
    assert [rel for rel in _findings() if not _is_test_code(rel)] == []


def test_census_files_are_tracked_test_code():
    held = _held()
    gone = sorted(rel for rel in _CENSUS if rel not in held)
    assert not gone, f"census rows name files that are no longer tracked: {gone}"
    assert [rel for rel in _CENSUS if not _is_test_code(rel)] == []


def test_census_total_is_pinned():
    assert sum(_CENSUS.values()) == 923
    assert len(_CENSUS) == 514


def _is_parametrize(func: ast.expr) -> bool:
    return isinstance(func, ast.Attribute) and func.attr == "parametrize"


def test_every_site_is_a_comma_string_parametrize_name_list():
    """Each finding anchors on the first argument of a ``parametrize`` call: a string literal naming 2+ arguments."""
    bad = []
    trees: dict[str, ast.Module] = {}
    for rel, d in _raw():
        tree = trees.setdefault(rel, ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8")))
        row, col = d["location"]["row"], d["location"]["column"] - 1
        ok = any(
            isinstance(n, ast.Call)
            and _is_parametrize(n.func)
            and n.args
            and isinstance(n.args[0], ast.Constant)
            and isinstance(n.args[0].value, str)
            and "," in n.args[0].value
            and (n.args[0].lineno, n.args[0].col_offset) == (row, col)
            for n in ast.walk(tree)
        )
        if not ok:
            bad.append((rel, row))
    assert bad == []


def test_ruff_toml_does_not_select_pt006():
    """The rule is unselected, which is why the census is the only gate on it."""
    text = (REPO_ROOT / "ruff.toml").read_text(encoding="utf-8")
    select = text.split("select = [", 1)[1].split("]", 1)[0]
    assert '"PT' not in select


def test_probe_is_live():
    """The isolated run reports the shape the ratchet is about, and not the tuple form."""
    comma = (
        "import pytest" + chr(10)
        + "@pytest.mark.parametrize('a, b', [(1, 2)])" + chr(10)
        + "def test_x(a, b):" + chr(10)
        + "    assert a < b" + chr(10)
    )
    tup = comma.replace("'a, b'", "('a', 'b')")
    assert [d["code"] for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=comma)] == ["PT006"]
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=tup) == []
