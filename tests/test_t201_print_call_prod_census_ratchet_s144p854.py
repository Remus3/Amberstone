"""S144-P-854 - ruff T201 (a ``print`` call) is pinned as an exact production census.

Measured 2026-11-13 with ``ruff --isolated --target-version py39 --select T201`` over every tracked ``.py`` that is
not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite:
2167 findings in 328 files (re-pinned at the s180 repo landing and S144-T-2198; one rule, so one row per file). ``ruff.toml`` selects only E, F, I, UP, B and BLE, so the
flake8-print family never runs, and no test named T201 (the logger-leak census and the print-conversion guard for
three DS precompute CLIs look at other things). It is a stable rule (no preview flag is needed).

What the sites are, so a reader does not have to re-derive them:

- Ruff anchors one finding on the ``print`` name token of a call that is a whole expression statement (all 2167).
- 2128 sit in a function body and 39 at module level; 2 are in a method and 2 in a function nested in another
  function; none is in an ``async def``; 8 sit under an ``if __name__ == ...`` guard.
- 300 pass ``file=`` (stderr or a handle), 45 pass ``flush=``, 62 are a bare ``print()`` blank line, none passes
  ``end=``, ``sep=`` or a starred argument; 424 calls span more than one line.
- By top-level directory: tools 1481, scripts 326, ops 225, docs 55, core 29, agents 26, coaches 18, tft 5 and
  two in one repo-root file. They are mostly the output of command-line tools, so the prints are the product, not a
  stray debug call. The library-side rows (core, coaches, agents, tft, repo root: 80 sites in 20 files) are pinned
  separately so a new print in an importable module cannot hide inside the big tools / scripts counts.
- No frozen file and neither cross-repo byte-pinned file carries a row. The packaging-owned ``ops/launcher`` tree
  carries three files (``service_host.py`` 2, ``update_cycle.py`` 2, ``updater.py`` 1): counted only.
- ``tools/dev_cli.py`` (35), ``scripts/rewind_catchup.py`` (36) and a handful of replay validators at 31 carry the
  most.

The sites are counted, not converted, on purpose: a CLI tool's stdout is its interface (other tools and the
operator read it), and swapping ``print`` for a logger changes the stream, the format and the exit behaviour of
each tool (the three precompute CLIs showed what a careless conversion costs). A NEW finding is a new ``print``:
use a logger if the module is imported, or add a row here on purpose if it is a CLI.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_is_a_print_expression_statement`` re-reads every finding against the parsed source (the span is
  the ``print`` name of exactly one call, and the call is an expression statement) and pins the module-level,
  function, method, nested, guard, keyword and multi-line splits, so a site cannot change shape under a count that
  happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``).

Re-pinned at the s197 true-audit landing to the merged tree: 2173 findings in 329 files (counts quoted above are
earlier measurements; the pinned constants below are authoritative).
S144-R-240 added one ``print`` to ``tools/ladder_role_scout.py``: 2174 findings, still 329 files.
S144-R-239 added one ``print`` to ``tools/build_rank_baselines.py``: 2175 findings, still 329 files.
S144-Q-547 added one ``print`` to ``tools/mine_event_patterns.py``: 2176 findings, still 329 files.
S144-Q-551 added one ``print`` to ``tools/ladder_role_scout.py``: 2177 findings, still 329 files.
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

_RULE = "T201"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/agent1_lead/scheduler.py": 1,
    "agents/agent2_backend/backfill_kda.py": 4,
    "agents/agent2_backend/db_migrate_kda.py": 2,
    "agents/agent2_backend/db_schema.py": 1,
    "agents/agent2_backend/migration_rewind.py": 2,
    "agents/agent4_coach_mentor/analyzer.py": 3,
    "agents/agent6_auditor/_audit_probes.py": 5,
    "agents/daemon_slayer/cli.py": 8,
    "coaches/adaptation_hint_cli.py": 18,
    "core/aftergame_summary.py": 1,
    "core/config_validator.py": 9,
    "core/data_retention.py": 3,
    "core/highlight_reel.py": 5,
    "core/mayhem_augment_source.py": 5,
    "core/vision_atlas_precompute.py": 4,
    "core/vision_token.py": 1,
    "core/vod_retention.py": 1,
    "docs/_overlap/tally_overlap.py": 2,
    "docs/_rescore/tally.py": 1,
    "docs/_rsc_score/calibrate.py": 12,
    "docs/_rsc_score/calibrate_rep.py": 10,
    "docs/_rsc_score/tally_ab.py": 3,
    "docs/_rsc_score/tally_cal.py": 27,
    "item_advisor.py": 2,
    "ops/audit/boot_utility_preview_diff.py": 2,
    "ops/audit/ds_latency_probe.py": 4,
    "ops/audit/ds_perm_swarm/build_aram_archetype_override.py": 5,
    "ops/audit/ds_perm_swarm/build_kit_axis_item_credit.py": 5,
    "ops/audit/ds_perm_swarm/build_marksman_offclass_exempt.py": 5,
    "ops/audit/ds_perm_swarm/build_survivability_item_credit.py": 5,
    "ops/audit/ds_perm_swarm/build_survivability_item_credit_enchanter.py": 5,
    "ops/audit/ds_perm_swarm/build_survivability_item_credit_tank.py": 5,
    "ops/audit/ds_perm_swarm/dsp10_pass2_verify.py": 2,
    "ops/audit/ds_perm_swarm/dsv5_lean_probe.py": 9,
    "ops/audit/ds_perm_swarm/live_flip_eyeball.py": 2,
    "ops/audit/ds_perm_swarm/rf4_verify.py": 2,
    "ops/audit/ds_perm_swarm/run_consolidate.py": 2,
    "ops/audit/ds_perm_swarm/run_harness.py": 3,
    "ops/audit/item_ah_drift_check.py": 15,
    "ops/audit/item_pen_drift_check.py": 19,
    "ops/audit/item_prose_drift_check.py": 10,
    "ops/audit/lolmath_ds_sweep/g2_remeasure_probe.py": 6,
    "ops/audit/lolmath_ds_sweep/g5_live_rank_probe.py": 4,
    "ops/audit/lolmath_ds_sweep/g5_pool_probe.py": 11,
    "ops/audit/lolmath_ds_sweep/g7_comp_harness.py": 12,
    "ops/audit/lolmath_ds_sweep/gen_md.py": 4,
    "ops/audit/opponent_prior_gonogo.py": 8,
    "ops/audit/p0_inventory.py": 1,
    "ops/audit/p2w5_partition.py": 2,
    "ops/audit/p2w5_sweep_sliceA.py": 3,
    "ops/audit/p2w5h2_partition.py": 5,
    "ops/audit/p3c23_token_equiv.py": 4,
    "ops/audit/p3c24_b1b_sweep.py": 3,
    "ops/audit/p3c24_token_equiv.py": 9,
    "ops/audit/p6g4_regen.py": 6,
    "ops/audit/p7_arena_boots_regen.py": 6,
    "ops/launcher/service_host.py": 2,
    "ops/launcher/update_cycle.py": 2,
    "ops/launcher/updater.py": 1,
    "ops/loop/claude_stub.py": 5,
    "ops/loop/done_sentinel.py": 1,
    "ops/loop/drain_waves_2_3.py": 7,
    "ops/loop/inbox_tick.py": 9,
    "ops/loop/loop_controller.py": 1,
    "ops/loop/queue_loop.py": 1,
    "ops/loop/scratch_root.py": 3,
    "ops/phase3_file_audit.py": 1,
    "ops/phase3_setup.py": 6,
    "ops/rc_transactional_deploy.py": 2,
    "scripts/audit_api_surface.py": 2,
    "scripts/audit_ddragon_items.py": 16,
    "scripts/build_carry_benchmarks.py": 5,
    "scripts/build_champ_kda.py": 7,
    "scripts/build_champion_benchmarks.py": 5,
    "scripts/build_spell_cast_rates.py": 5,
    "scripts/cache_ddragon_assets.py": 2,
    "scripts/champion_drift_alerts.py": 7,
    "scripts/data_pipeline.py": 2,
    "scripts/db_size_monitor.py": 2,
    "scripts/discover_champion_codes.py": 23,
    "scripts/download_aram_icons.py": 15,
    "scripts/extract_champion_profiles.py": 1,
    "scripts/fetch_cdragon_pbe.py": 18,
    "scripts/fetch_cdragon_tft.py": 2,
    "scripts/fetch_external_tft_meta.py": 10,
    "scripts/fetch_tft_icons.py": 8,
    "scripts/install_hooks.py": 5,
    "scripts/merge_refresh_builds.py": 7,
    "scripts/postmortem_analyze.py": 7,
    "scripts/precommit_msg_check.py": 5,
    "scripts/precommit_pycompile.py": 7,
    "scripts/probe_missing_codes.py": 9,
    "scripts/prune_synthetic_matches.py": 19,
    "scripts/repair_match_db_column_types.py": 8,
    "scripts/repair_tft_match_rows.py": 1,
    "scripts/retrofill_match_metrics.py": 13,
    "scripts/rewind_catchup.py": 36,
    "scripts/rewind_dedup_children.py": 9,
    "scripts/rewind_scraper.py": 22,
    "scripts/rewind_timeline_backfill.py": 10,
    "scripts/team_planner_sync.py": 16,
    "scripts/tft_patch_delta.py": 3,
    "scripts/validate_build_data.py": 7,
    "scripts/wakeup_prune.py": 7,
    "tft/placement_aggregator.py": 1,
    "tft/rounds/ground_truth.py": 4,
    "tools/_perseus_rpc.py": 2,
    "tools/anvil_shadow_probe.py": 1,
    "tools/aram_item_interaction_precompute.py": 5,
    "tools/aram_raw_replay.py": 2,
    "tools/aram_shadow_report.py": 14,
    "tools/arena_shadow_report.py": 12,
    "tools/ascii_escape_py.py": 3,
    "tools/backfill_home_items_from_rewind.py": 4,
    "tools/backfill_match_ingest_misattribution.py": 1,
    "tools/backup_irreplaceable.py": 6,
    "tools/bootstrap_env_check.py": 28,
    "tools/bot_merge_check.py": 1,
    "tools/build_amberstone_app_mock.py": 3,
    "tools/build_cohort_baseline.py": 8,
    "tools/build_installer.py": 5,
    "tools/build_order_coverage.py": 3,
    "tools/build_portable.py": 5,
    "tools/build_python_embed.py": 4,
    "tools/build_rank_baselines.py": 12,
    "tools/build_third_party_notices.py": 3,
    "tools/bytecode_hygiene.py": 8,
    "tools/calibrate_vision.py": 6,
    "tools/champ_select_shadow_report.py": 9,
    "tools/champion_loadout_align.py": 6,
    "tools/champion_loadout_autogen.py": 10,
    "tools/champion_loadout_cleanup_pollution_item213.py": 12,
    "tools/champion_loadout_collapse_to_paths.py": 11,
    "tools/champion_loadout_sweep_item_s8.py": 2,
    "tools/champion_loadout_validate_meta.py": 16,
    "tools/ci_impact_selector.py": 3,
    "tools/citation_audit.py": 12,
    "tools/compare_101qq_vs_ddragon.py": 4,
    "tools/cost_health_watchdog.py": 1,
    "tools/credential_history_scan.py": 18,
    "tools/daemon_slayer_build_orders_generate.py": 8,
    "tools/daemon_slayer_cdragon_ratio_extract.py": 9,
    "tools/daemon_slayer_cdragon_spell_extract.py": 7,
    "tools/daemon_slayer_pickban_targets_generate.py": 9,
    "tools/daemon_slayer_wiki_ability_extract.py": 8,
    "tools/daemon_slayer_wiki_stats_extract.py": 16,
    "tools/ddragon_mirror_refresh.py": 5,
    "tools/det_coach_shadow_report.py": 2,
    "tools/dev_cli.py": 35,
    "tools/drift_guard.py": 3,
    "tools/ds_allyamp_build.py": 6,
    "tools/ds_antitank_build.py": 6,
    "tools/ds_block_scanner.py": 9,
    "tools/ds_calibration_report.py": 7,
    "tools/ds_cc_conditional_to_json.py": 4,
    "tools/ds_cc_output_build.py": 6,
    "tools/ds_cdragon_drift_audit.py": 8,
    "tools/ds_cond_inspect.py": 6,
    "tools/ds_cond_pair_prefilter.py": 4,
    "tools/ds_cross_eval/aggregate.py": 4,
    "tools/ds_cross_eval/probe_champion.py": 3,
    "tools/ds_cross_eval/run_all.py": 2,
    "tools/ds_execute_prefilter.py": 3,
    "tools/ds_extendedduel_build.py": 6,
    "tools/ds_feed_index.py": 7,
    "tools/ds_feed_watch.py": 3,
    "tools/ds_form_index_prefilter.py": 4,
    "tools/ds_keepalive.py": 1,
    "tools/ds_matchdb_mcp_server.py": 1,
    "tools/ds_max_priority_prefilter.py": 3,
    "tools/ds_mobility_build.py": 4,
    "tools/ds_objdamage_build.py": 6,
    "tools/ds_onhit_ap_prefilter.py": 7,
    "tools/ds_parity_map.py": 3,
    "tools/ds_parity_run.py": 6,
    "tools/ds_patch_diff.py": 3,
    "tools/ds_scaling_build.py": 5,
    "tools/ds_sustain_build.py": 4,
    "tools/ds_threatrange_build.py": 6,
    "tools/ds_unmapped_key_prefilter.py": 4,
    "tools/ds_waveclear_build.py": 6,
    "tools/ds_wiki_staleness_check.py": 10,
    "tools/ds_windup_offset_compare.py": 5,
    "tools/ds_zonecontrol_build.py": 6,
    "tools/freeze_witness.py": 5,
    "tools/game_data_pipeline.py": 5,
    "tools/gated_b29_window_parity.py": 1,
    "tools/gated_bench_swap_probe.py": 4,
    "tools/gated_ds_flag_eyeball.py": 13,
    "tools/gated_g101_cs_cards.py": 8,
    "tools/gated_g103_cc_pressure.py": 8,
    "tools/gated_g232_layout_diff.py": 8,
    "tools/gated_g236_loadout_push.py": 4,
    "tools/gated_g237_lband_shadow.py": 5,
    "tools/gated_g238_top_pick_flip.py": 7,
    "tools/gated_g239_wave_clock.py": 7,
    "tools/gated_g240_ratio_spot.py": 5,
    "tools/gated_g241_ocr_native.py": 1,
    "tools/gated_g242_zoi_check.py": 3,
    "tools/gated_g245_spawn_stream.py": 4,
    "tools/gated_g246_killer_readers.py": 3,
    "tools/gated_g303_variant_reach.py": 2,
    "tools/gated_g311_cc_blended_chip.py": 8,
    "tools/gated_g312_aram_debounce_lag.py": 3,
    "tools/gated_g313_mayhem_aug.py": 2,
    "tools/gated_g314_tower_input.py": 2,
    "tools/gated_g316_shadow_game_id.py": 4,
    "tools/gated_g412_capgap_chip.py": 3,
    "tools/gated_g413_pulse_ration.py": 4,
    "tools/gated_g416_counter_chips.py": 4,
    "tools/gated_g417_onhit_render.py": 4,
    "tools/gated_g418_jhin_lethality.py": 4,
    "tools/gated_g419_cache_freeze.py": 3,
    "tools/gated_g423_base_capture.py": 3,
    "tools/gated_g424_calib_ready.py": 2,
    "tools/gated_g426_pgr_edge.py": 2,
    "tools/gated_g505_mode_mods.py": 1,
    "tools/gated_g506_debounce_lag.py": 3,
    "tools/gated_g5_focus_layout.py": 1,
    "tools/gated_g601_shell_fresh.py": 4,
    "tools/gated_g704_st_census.py": 3,
    "tools/gated_g714_hp_curve.py": 3,
    "tools/gated_g715_crit_share.py": 3,
    "tools/gated_g717_arena_readback.py": 1,
    "tools/gated_g718_carry_fold.py": 7,
    "tools/gated_live_probe.py": 1,
    "tools/gated_lx01_draft_check.py": 5,
    "tools/gated_lx02_payload_check.py": 3,
    "tools/gated_lx03_session_check.py": 5,
    "tools/gated_lx04_cast_check.py": 5,
    "tools/gated_lx05_tape_check.py": 3,
    "tools/gated_lx06_events_check.py": 7,
    "tools/gated_lx07_recap_check.py": 4,
    "tools/gated_lx08_ranks_check.py": 3,
    "tools/gated_lx09_mark_check.py": 4,
    "tools/gated_lx11_minimap_check.py": 13,
    "tools/gated_rm869_vision_fields.py": 1,
    "tools/gated_rm881_duo_lobby.py": 8,
    "tools/gated_tft15_planner.py": 5,
    "tools/gated_tft_live_keys.py": 1,
    "tools/gated_tft_lt02r.py": 2,
    "tools/gated_tft_qa_summary.py": 3,
    "tools/gated_tls_2999_probe.py": 1,
    "tools/gated_vision_pillow.py": 1,
    "tools/gen_archmap.py": 3,
    "tools/gen_state_schema.py": 2,
    "tools/hotfix_kaisa_aram_ashe_sr_item263.py": 4,
    "tools/hotfix_ranged_only_melee_loadouts.py": 1,
    "tools/hotfix_sibling_pollution_item269.py": 1,
    "tools/hotfix_thin_aram_adc_item275.py": 4,
    "tools/hotfix_thin_aram_pollution_item276.py": 4,
    "tools/hotfix_zaahen_loadout_item277.py": 5,
    "tools/hz_mismatch_diagnose.py": 6,
    "tools/hz_shadow_arena_contamination.py": 8,
    "tools/hz_shadow_report.py": 13,
    "tools/ignored_prune_manifest.py": 7,
    "tools/inbox_responder_runner.py": 5,
    "tools/ladder_role_scout.py": 15,
    "tools/lane_doc_sections.py": 1,
    "tools/lane_usage_median.py": 3,
    "tools/laning_verdict_information_probe.py": 22,
    "tools/lcu_push_watcher.py": 2,
    "tools/live_benchmark_band_report.py": 2,
    "tools/live_flip_watcher.py": 5,
    "tools/live_write_tracer.py": 3,
    "tools/liveclient_shape_audit.py": 3,
    "tools/logger_leak_census.py": 1,
    "tools/macro_response_shadow_report.py": 16,
    "tools/match_monitor.py": 3,
    "tools/md_guard_selector.py": 4,
    "tools/migrate_abilities_nested_hp_s223.py": 8,
    "tools/migrate_abilities_unit_variants_s224.py": 7,
    "tools/mine_event_patterns.py": 11,
    "tools/moon_sync_poller.py": 3,
    "tools/objective_playbook_shadow_report.py": 14,
    "tools/ocr_shadow_report.py": 5,
    "tools/outbound_reciprocity_check.py": 1,
    "tools/overlay_legibility_preview.py": 31,
    "tools/overlay_live_frame_probe.py": 3,
    "tools/p3_ascii_census.py": 9,
    "tools/p3_ascii_sweep.py": 9,
    "tools/package_portable.py": 4,
    "tools/perseus_recall.py": 3,
    "tools/perseus_sync.py": 8,
    "tools/pgr_event_report.py": 8,
    "tools/precommit_gate.py": 4,
    "tools/probe_101qq_hero_rank_double.py": 7,
    "tools/progress_watch.py": 2,
    "tools/pseudo_screen_overlay.py": 5,
    "tools/ratchet_rules_union.py": 11,
    "tools/rc_facts.py": 4,
    "tools/recover_match_via_match_v5.py": 6,
    "tools/regen_arena_laning_table.py": 26,
    "tools/repair_mojibake.py": 23,
    "tools/repair_spend_ledger.py": 10,
    "tools/repin_subagent_cli.py": 1,
    "tools/replay_build_order_validate.py": 25,
    "tools/replay_chain_watch.py": 7,
    "tools/replay_laning_verdict_validate.py": 31,
    "tools/replay_matchup_validate.py": 31,
    "tools/replay_pickban_validate.py": 12,
    "tools/replay_roster_pull.py": 18,
    "tools/replay_session.py": 5,
    "tools/repo_insights.py": 3,
    "tools/rewrite_sha_citations.py": 6,
    "tools/rm_id_registry.py": 1,
    "tools/rofl_archiver.py": 31,
    "tools/rofl_dedupe.py": 7,
    "tools/run_packaged_smoke.py": 29,
    "tools/run_phase2_perf.py": 22,
    "tools/sanitize_agent6_reports.py": 10,
    "tools/session_intent.py": 6,
    "tools/session_steer.py": 5,
    "tools/shadow_archive_split.py": 3,
    "tools/sibling_sweep_ci.py": 9,
    "tools/slice_orchestrator.py": 9,
    "tools/slot_bucket_audit.py": 4,
    "tools/spec_watch.py": 2,
    "tools/strip_em_dashes.py": 13,
    "tools/strip_smart_quotes.py": 18,
    "tools/strip_u2500.py": 13,
    "tools/tft_cv_accuracy.py": 11,
    "tools/timeline_ingest.py": 11,
    "tools/truth_gate.py": 2,
    "tools/unresolved_token_scan.py": 3,
    "tools/upstream_drift_check.py": 3,
    "tools/validate_loadouts.py": 12,
    "tools/vision_atlas_validate.py": 2,
    "tools/web_ascii_sweep.py": 7,
}

# s201 landing merge: re-measured on the merged tree of the seven s144 lanes
_TOTAL = 2170
_FILES = 329
_TOP_DIRS = {
    "tools": 1489, "scripts": 321, "ops": 225, "docs": 55, "core": 29, "agents": 26, "coaches": 18, "tft": 5,
    "<root>": 2,
}
_LIBRARY_DIRS = ("core", "coaches", "agents", "tft", "<root>")
_LIBRARY_SITES = 80
_LIBRARY_FILES = 20
_SPLITS = {
    "module_level": 38, "in_function": 2132, "method": 2, "nested": 2, "main_guard": 7,
    "file_kw": 311, "flush_kw": 50, "no_args": 58, "multiline": 432,
}

# The frozen files (counted, never edited) and the cross-repo byte-pinned files (counted, never edited).
_FROZEN = {
    "main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
    "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/__init__.py", "app/_loop.py", "app/_health_monitor.py",
    "app/_remediation.py", "app/_state_authority.py", "app/_overlay_manager.py", "app/_game_lifecycle.py",
}
_BYTE_PINNED = {"ops/loop/slots.py", "ops/loop/winmutex.py"}
_LAUNCHER_ROWS = {
    "ops/launcher/service_host.py": 2, "ops/launcher/update_cycle.py": 2, "ops/launcher/updater.py": 1,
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


def _ancestors(node: ast.AST):
    node = getattr(node, "_rc_parent", None)
    while node is not None:
        yield node
        node = getattr(node, "_rc_parent", None)


def _is_main_guard(node: ast.AST) -> bool:
    """``if __name__ == ...`` with the name on the left (the only spelling in the tree)."""
    return (
        isinstance(node, ast.If)
        and isinstance(node.test, ast.Compare)
        and isinstance(node.test.left, ast.Name)
        and node.test.left.id == "__name__"
    )


def _call_at(tree: ast.Module, row: int, col0: int) -> ast.Call:
    """The one ``print(...)`` call whose callee name starts at (row, col0)."""
    hits = [
        n for n in ast.walk(tree)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "print"
        and n.func.lineno == row and n.func.col_offset == col0
    ]
    assert len(hits) == 1, f"line {row} col {col0}: expected exactly one print call, got {len(hits)}"
    return hits[0]


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _ in _prod_diagnostics())
    assert dict(actual) == _CENSUS, (
        "production census of ``print`` calls moved: a new finding is a new print (use a logger in an imported "
        f"module, or add a row here on purpose for a CLI); a missing one means the row is stale. actual={dict(actual)}"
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
    library = {rel: n for rel, n in _CENSUS.items() if _top_dir(rel) in _LIBRARY_DIRS}
    assert sum(library.values()) == _LIBRARY_SITES
    assert len(library) == _LIBRARY_FILES


def test_frozen_launcher_and_byte_pinned_rows():
    """No frozen or byte-pinned file carries a row; the launcher files are counted by name and never edited."""
    assert not sorted(rel for rel in _CENSUS if rel in _FROZEN), "a frozen file now carries a row"
    assert not sorted(rel for rel in _CENSUS if rel in _BYTE_PINNED), "a byte-pinned file now carries a row"
    assert {rel: n for rel, n in _CENSUS.items() if rel.startswith("ops/launcher/")} == _LAUNCHER_ROWS


def test_every_site_is_a_print_expression_statement():
    """Each finding is the ``print`` name of exactly one call statement; the shape splits are exact."""
    trees: dict[str, ast.Module] = {}
    splits: Counter = Counter()
    total = 0
    for rel, d in _prod_diagnostics():
        total += 1
        start, end = d["location"], d["end_location"]
        assert start["row"] == end["row"] and end["column"] - start["column"] == len("print"), (
            f"{rel}:{start['row']} the finding is not the five-character name token"
        )
        if rel not in trees:
            tree = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))
            for parent in ast.walk(tree):
                for child in ast.iter_child_nodes(parent):
                    child._rc_parent = parent
            trees[rel] = tree
        call = _call_at(trees[rel], start["row"], start["column"] - 1)
        assert isinstance(call._rc_parent, ast.Expr), f"{rel}:{start['row']} the print call is not a statement"
        fns = [a for a in _ancestors(call) if isinstance(a, (ast.FunctionDef, ast.AsyncFunctionDef))]
        keywords = {k.arg for k in call.keywords}
        splits["module_level"] += not fns
        splits["in_function"] += bool(fns)
        splits["method"] += bool(fns) and isinstance(fns[0]._rc_parent, ast.ClassDef)
        splits["nested"] += len(fns) > 1
        splits["async"] += bool(fns) and isinstance(fns[0], ast.AsyncFunctionDef)
        splits["main_guard"] += any(_is_main_guard(a) for a in _ancestors(call))
        for kw in ("file", "flush", "end", "sep"):
            splits[kw + "_kw"] += kw in keywords
        splits["no_args"] += not call.args
        splits["starred"] += any(isinstance(a, ast.Starred) for a in call.args)
        splits["multiline"] += call.end_lineno != call.lineno
    assert total == _TOTAL
    assert {k: splits.get(k, 0) for k in _SPLITS} == _SPLITS


def test_the_t201_rule_stays_unselected():
    """Pinned as a census BECAUSE ruff.toml never selects it; if it is selected, ruff itself enforces the rule."""
    cfg = tomllib.loads((REPO_ROOT / "ruff.toml").read_text(encoding="utf-8"))
    selected = cfg["lint"]["select"]
    assert not [s for s in selected if s in ("ALL", "T", "T2") or s.startswith("T20")], (
        "T201 is selected: retire this census for the rule gate"
    )


def test_census_files_report_the_same_total_directly():
    """A run over just the census files (no walk, no filter) reports the pinned total."""
    found = _ruff(sorted(_CENSUS))
    assert len(found) == _TOTAL


def test_probe_flags_print_calls_but_not_the_near_misses():
    """Positive control: the rule sees a ``print`` call, and not a logger, a method named print or a bare name."""
    src = (
        "import logging\n"
        "log = logging.getLogger('x')\n"
        "print('a')\n"  # T201
        "def f(obj):\n"
        "    print()\n"  # T201
        "    print('b', file=None)\n"  # T201
        "    obj.print('c')\n"  # clean: a method named print
        "    log.info('d')\n"  # clean
        "    return print\n"  # clean: the name without a call
    )
    found = _ruff(["--stdin-filename", "probe.py", "-"], stdin=src)
    assert sorted(d["location"]["row"] for d in found) == [3, 5, 6]
