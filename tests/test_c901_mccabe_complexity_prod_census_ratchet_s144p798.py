"""S144-P-798 - ruff C901 (mccabe complexity above 10) is pinned as an exact production census.

Measured 2026-11-12 with ``ruff --isolated --target-version py39 --select C901`` (a stable rule, no ``--preview``)
over every tracked ``.py`` that is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored
``ops/fleet_kit`` and the agent3 suite: 698 findings in 424 files, and the rule had no ratchet (the size family
PLR0904 / PLR0911 / PLR0912 / PLR0913 / PLR0914 / PLR0915 / PLR0916 / PLR0917 / PLR1702 was pinned in S144-P-787 to
S144-P-797). Every finding is a ``def`` whose McCabe score is above the default ``max-complexity`` of 10, and the
message names the score: ``<name> is too complex (N > 10)``. The shapes, read from the AST:

- ruff's score is one for the function plus one per ``if`` / ``elif``, ``for``, ``while``, ``except`` handler and
  ``match`` case (a bare wildcard ``case _`` adds nothing), one for a ``try`` that has an ``else`` clause and one for
  each nested ``def``; ``with`` bodies, boolean operators, comprehensions, ``finally`` and the ``else`` of an ``if``
  add nothing. ``cc_of`` below recomputes it from the
  AST and agrees with ruff on all 698 findings, so the test pins the score EXACTLY per site, not a loose bound.
- 595 are module-level functions, 95 are methods of a class, 6 are ``async`` methods and 2 are module-level ``async``
  functions. 68 are a function named ``main``.
- 11 to 151: 131 sites sit at 11, 229 at 12 or below and 30 at 30 or more (6 at 50 or more). The largest are
  ``tools/lcu_agent.py execute_command`` (151, a command dispatcher), the Daemon Slayer calculators
  (``compute_dps`` 98, ``compute_burst_damage`` 78) and ``rank_items_by_ehp`` (64).
- 30 findings are in frozen or packaged-app modules (``ops/launcher/``, ``ops/rc_dev_runtime.py``,
  ``ops/rc_supervisor.py``, ``app/``, ``lcu/lcu_client.py``, ``main.py`` and the frozen ``core/`` modules) and 252 are
  in ``tools/`` (the largest file is ``tools/stop_claim_gate.py`` at 18), so a tree-wide pass would reach them.

The idiom is a dispatcher, a scorer with one branch per input shape, or a CLI ``main`` that parses, loads, computes
and prints. Splitting one threads local state through new parameters (new PLR0913 findings) and moves each branch
away from the others it is read against, so the sites are counted, not rewritten.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row. A NEW function above the limit is a new finding: split it, or
  add a row here on purpose.
- ``test_every_finding_is_a_def_with_the_exact_score`` reads the AST at each finding position, recomputes the score
  and pins the function / method / async split, the per-score histogram, the ``main`` count and the reserved /
  ``tools/`` splits.

Test code is not pinned. The run uses NO config (``--isolated``).

Re-pinned at the s180 repo landing to the merged tree: 744 findings in 438 files (counts quoted above are the original measurement; the pinned constants below are authoritative).
Re-pinned at the s182 merge: ``agents/supervisor.py`` 4 -> 3 (86da0f3c82 retired the cmdkey SMB probe, so the async
``start`` method dropped to complexity 10; the row went stale on main before the s182 merge), 740 findings.

Re-pinned at the s197 true-audit landing to the merged tree: 737 findings in 436 files (counts quoted above are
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

_RULES = "C901"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")
_RESERVED = ("ops/launcher/", "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/", "lcu/lcu_client.py",
             "main.py", "core/log_setup.py", "core/moon_proxy.py", "core/game_snapshot.py")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/_supervisor_ephemeral.py": 1,
    "agents/_supervisor_http.py": 3,
    "agents/agent0_gatekeeper/evaluator.py": 1,
    "agents/agent1_lead/scheduler.py": 3,
    "agents/agent2_backend/file_ingest.py": 1,
    "agents/agent2_backend/game_ingest.py": 2,
    "agents/agent2_backend/migration_rewind.py": 1,
    "agents/agent2_backend/win_reconcile.py": 2,
    "agents/agent2_backend/ws_server.py": 1,
    "agents/agent4_coach_mentor/advisory_sweeper.py": 1,
    "agents/agent4_coach_mentor/analyzer.py": 1,
    "agents/agent4_coach_mentor/cold_streak_detector.py": 1,
    "agents/agent4_coach_mentor/insight_detector.py": 1,
    "agents/agent4_coach_mentor/ui_applier.py": 1,
    "agents/agent7_context/input_parser.py": 1,
    "agents/daemon_slayer/_champion_ally_reach.py": 1,
    "agents/daemon_slayer/_passive_damage_overrides.py": 1,
    "agents/daemon_slayer/_passive_mitigation_overrides.py": 1,
    "agents/daemon_slayer/_rank_mage.py": 1,
    "agents/daemon_slayer/_registries.py": 1,
    "agents/daemon_slayer/_rune_flat_mitigation.py": 1,
    "agents/daemon_slayer/_rune_offense_grants.py": 1,
    "agents/daemon_slayer/_scaling_hsp.py": 1,
    "agents/daemon_slayer/abilities.py": 2,
    "agents/daemon_slayer/ability_dps.py": 3,
    "agents/daemon_slayer/ability_hps.py": 1,
    "agents/daemon_slayer/beam.py": 1,
    "agents/daemon_slayer/burst.py": 2,
    "agents/daemon_slayer/cc_conditional.py": 1,
    "agents/daemon_slayer/cc_pressure.py": 1,
    "agents/daemon_slayer/combo.py": 1,
    "agents/daemon_slayer/data_loader.py": 1,
    "agents/daemon_slayer/dps.py": 1,
    "agents/daemon_slayer/effects.py": 1,
    "agents/daemon_slayer/ehp.py": 3,
    "agents/daemon_slayer/enemy_runes.py": 1,
    "agents/daemon_slayer/engine.py": 1,
    "agents/daemon_slayer/fight_report.py": 1,
    "agents/daemon_slayer/focus_board.py": 1,
    "agents/daemon_slayer/hps.py": 2,
    "agents/daemon_slayer/hybrid.py": 1,
    "agents/daemon_slayer/mana_sim.py": 2,
    "agents/daemon_slayer/onhit_dps.py": 1,
    "agents/daemon_slayer/rank.py": 3,
    "agents/daemon_slayer/recharge_ledger.py": 1,
    "agents/daemon_slayer/rune_procs.py": 1,
    "agents/daemon_slayer/scenario_matrix.py": 1,
    "agents/daemon_slayer/self_shred.py": 2,
    "agents/daemon_slayer/server.py": 1,
    "agents/daemon_slayer/spike_markers.py": 1,
    "agents/supervisor.py": 2,
    "app/_game_lifecycle.py": 5,
    "coach_integration/_coach.py": 3,
    "coach_integration/_sr_prompt.py": 2,
    "coach_integration/archetype_dispatch.py": 1,
    "coaches/_base_coach.py": 1,
    "coaches/adaptation_hint_champion.py": 3,
    "coaches/adaptation_hint_cli.py": 1,
    "coaches/adaptation_hint_digest.py": 1,
    "coaches/adaptation_hint_session.py": 1,
    "coaches/aram_coach.py": 2,
    "coaches/aram_team_analyzer.py": 1,
    "coaches/arena_coach.py": 1,
    "coaches/brawl_coach.py": 1,
    "coaches/experimental_builder.py": 1,
    "coaches/feedback.py": 1,
    "coaches/replay_coach.py": 1,
    "coaches/rune_pages.py": 1,
    "coaches/tft_coach.py": 1,
    "composition_advisor.py": 2,
    "core/aftergame_summary.py": 2,
    "core/aram_coach_shadow.py": 1,
    "core/aram_comp_verdict.py": 1,
    "core/aram_item_interaction.py": 2,
    "core/aram_item_interaction_context.py": 2,
    "core/archetype_mismatch.py": 1,
    "core/archetype_picks.py": 4,
    "core/arena_augment_playline.py": 1,
    "core/arena_coach_shadow.py": 1,
    "core/augment_external_source.py": 3,
    "core/augment_recommender.py": 1,
    "core/build_order.py": 1,
    "core/build_planner/champ_kit_data.py": 2,
    "core/build_planner/kit_synergy.py": 1,
    "core/build_planner/planner.py": 1,
    "core/build_planner/relax.py": 1,
    "core/build_planner/replan.py": 1,
    "core/build_planner/situational.py": 2,
    "core/cc_blended_ehp_context.py": 1,
    "core/cc_conditional_impact_context.py": 1,
    "core/champion_fallback.py": 1,
    "core/champion_movespeed.py": 1,
    "core/comp_coverage.py": 1,
    "core/config_validator.py": 2,
    "core/daemon_slayer_client.py": 8,
    "core/daemon_slayer_resolver.py": 1,
    "core/damage_mix.py": 1,
    "core/decision_detector.py": 3,
    "core/defensive_picks.py": 3,
    "core/district_fusion.py": 1,
    "core/draft_score.py": 1,
    "core/ds_calibration_agreement.py": 1,
    "core/duration_winrate.py": 1,
    "core/enemy_aware_stats.py": 3,
    "core/enemy_cc_threat_context.py": 1,
    "core/event_callouts.py": 2,
    "core/event_patterns.py": 1,
    "core/focus_board_live.py": 1,
    "core/highlight_reel.py": 1,
    "core/hot_reload.py": 1,
    "core/http_host_gate.py": 2,
    "core/item_wpa.py": 1,
    "core/laning_scenario_precompute.py": 1,
    "core/laning_verdicts.py": 1,
    "core/lcu_events.py": 1,
    "core/lcu_pool.py": 2,
    "core/lcu_ranked.py": 1,
    "core/live_benchmark_band.py": 1,
    "core/live_event_deriver.py": 1,
    "core/live_item_tape.py": 2,
    "core/live_session_recorder.py": 1,
    "core/log_retention.py": 1,
    "core/log_rotation.py": 1,
    "core/log_setup.py": 1,
    "core/meta_crawl.py": 1,
    "core/metric_streamer.py": 1,
    "core/mia_reachability.py": 1,
    "core/minimap_districts.py": 1,
    "core/minimap_identity.py": 2,
    "core/obj_participation.py": 1,
    "core/obs_publisher.py": 2,
    "core/obs_recorder.py": 2,
    "core/op_score_curve.py": 1,
    "core/opening_tendency.py": 1,
    "core/ops_panels.py": 2,
    "core/patch_impact.py": 2,
    "core/perf_curve.py": 1,
    "core/personal_build_wr.py": 1,
    "core/pickban_targets.py": 1,
    "core/post_game_score.py": 2,
    "core/precomputed_replay_narrative.py": 4,
    "core/pro_match_index.py": 1,
    "core/rank_tier_bench.py": 1,
    "core/rank_tier_source.py": 1,
    "core/recycle_bin.py": 1,
    "core/replay_history.py": 3,
    "core/riot_api.py": 2,
    "core/rofl_archive.py": 1,
    "core/rofl_stats_backfill.py": 1,
    "core/rune_wpa.py": 1,
    "core/session_hygiene.py": 1,
    "core/sgp_client.py": 1,
    "core/skill_wpa.py": 1,
    "core/snowball_elasticity.py": 1,
    "core/sr_aram_worker.py": 1,
    "core/summoner_spell_wpa.py": 1,
    "core/synergy_external_source.py": 1,
    "core/tft_stage_gate.py": 2,
    "core/tft_worker.py": 1,
    "core/vision_routing.py": 1,
    "core/vision_server_argv.py": 1,
    "core/vision_template_match.py": 2,
    "core/vision_tesseract.py": 3,
    "core/vision_tracker.py": 2,
    "core/vod_retention.py": 1,
    "core/ward_producer.py": 2,
    "core/zoi_field.py": 1,
    "core/zoi_influence.py": 1,
    "dashboard/_adaptation_latch.py": 1,
    "dashboard/_arm_confirm.py": 1,
    "dashboard/_champ_select_deterministic.py": 1,
    "dashboard/_deterministic_coaching.py": 6,
    "dashboard/_handler.py": 2,
    "dashboard/_liveclient.py": 1,
    "dashboard/_state_builder.py": 2,
    "dashboard/_vision_watchdog.py": 1,
    "dashboard/builders_last_match.py": 2,
    "dashboard/builders_lcu_enrich.py": 2,
    "dashboard/routes_archetype.py": 1,
    "dashboard/routes_ban_suggestions.py": 1,
    "dashboard/routes_build_plan.py": 1,
    "dashboard/routes_diag.py": 1,
    "dashboard/routes_draft_score.py": 1,
    "dashboard/routes_ds_combo.py": 1,
    "dashboard/routes_ds_knobs.py": 1,
    "dashboard/routes_ds_matchup.py": 1,
    "dashboard/routes_ds_skill_order.py": 1,
    "dashboard/routes_ds_statcheck.py": 1,
    "dashboard/routes_events.py": 1,
    "dashboard/routes_last_match.py": 2,
    "dashboard/routes_loadout.py": 1,
    "dashboard/routes_lobby_aux.py": 1,
    "dashboard/routes_loop_control.py": 2,
    "dashboard/routes_loop_monitor.py": 1,
    "dashboard/routes_moon_sync.py": 1,
    "dashboard/routes_pickban.py": 2,
    "dashboard/routes_recordings.py": 1,
    "dashboard/routes_sr_user_builds.py": 1,
    "dashboard/routes_state.py": 4,
    "dashboard/routes_team_context.py": 2,
    "dashboard/routes_tft.py": 1,
    "dashboard/view_router_state.py": 1,
    "docs/_overlap/tally_overlap.py": 2,
    "docs/_rescore/aggregation_sweep.py": 2,
    "docs/_rescore/tally.py": 2,
    "docs/_rsc_score/calibrate.py": 2,
    "docs/_rsc_score/calibrate_rep.py": 2,
    "docs/_rsc_score/tally_ab.py": 2,
    "docs/_rsc_score/tally_cal.py": 2,
    "game_reader/poller.py": 1,
    "game_reader/snapshot_normalizer.py": 6,
    "item_advisor.py": 2,
    "lcu/lcu_client.py": 3,
    "lcu/lcu_postgame_collector.py": 5,
    "lcu/lcu_rune_writer.py": 4,
    "lcu/snapshot_shape.py": 1,
    "lib/game_data/fetch.py": 1,
    "lib/http/client.py": 1,
    "lib/rewind_live_writer.py": 2,
    "lib/wiki_consent.py": 1,
    "main.py": 1,
    "mc/handler.py": 1,
    "modes/shared_vision.py": 1,
    "ops/audit/ds_perm_swarm/build_kit_axis_item_credit.py": 1,
    "ops/audit/ds_perm_swarm/rf4_verify.py": 1,
    "ops/audit/item_ah_drift_check.py": 1,
    "ops/audit/item_pen_drift_check.py": 1,
    "ops/audit/item_prose_drift_check.py": 1,
    "ops/audit/lolmath_ds_sweep/g7_comp_harness.py": 1,
    "ops/launcher/first_run.py": 1,
    "ops/launcher/service_host.py": 6,
    "ops/launcher/updater.py": 6,
    "ops/loop/drain_waves_2_3.py": 1,
    "ops/loop/executor.py": 2,
    "ops/loop/fleet_route.py": 1,
    "ops/loop/inbox_tick.py": 3,
    "ops/loop/lane_launcher.py": 2,
    "ops/loop/loop_controller.py": 1,
    "ops/loop/queue_loop.py": 4,
    "ops/loop/repo_review.py": 5,
    "ops/loop/winmutex.py": 1,
    "ops/migrate/e_move_helpers.py": 2,
    "ops/phase3_setup.py": 1,
    "ops/rc_dev_runtime.py": 1,
    "ops/rc_self_monitor.py": 3,
    "ops/rc_state_validator.py": 1,
    "ops/rc_supervisor.py": 6,
    "ops/rc_transactional_deploy.py": 1,
    "performance_tracker.py": 2,
    "scripts/audit_ddragon_items.py": 1,
    "scripts/build_carry_benchmarks.py": 1,
    "scripts/build_spell_cast_rates.py": 1,
    "scripts/cache_ddragon_assets.py": 1,
    "scripts/champion_drift_alerts.py": 2,
    "scripts/data_pipeline.py": 2,
    "scripts/discover_champion_codes.py": 2,
    "scripts/patch_champion.py": 1,
    "scripts/probe_missing_codes.py": 1,
    "scripts/repair_tft_match_rows.py": 2,
    "scripts/retrofill_match_metrics.py": 1,
    "scripts/rewind_catchup.py": 2,
    "scripts/rewind_scraper.py": 1,
    "scripts/team_planner_sync.py": 1,
    "tft/assets/icon_cache.py": 2,
    "tft/cv/ocr_fields.py": 1,
    "tft/cv/profile.py": 2,
    "tft/engine/comps.py": 3,
    "tft/engine/recommend.py": 1,
    "tft/local_player.py": 1,
    "tft/rounds/ground_truth.py": 1,
    "tft/rounds/store.py": 4,
    "tft/sources/eog_file.py": 1,
    "tft/sources/tft_log.py": 1,
    "tft/tft_coach_engine.py": 3,
    "tft/tft_live_analysis.py": 2,
    "tft/tft_placement.py": 1,
    "tft/tft_scouting.py": 3,
    "tft/tft_standalone.py": 1,
    "tft/tft_state_reader.py": 1,
    "tft/tft_vision_reader.py": 1,
    "tools/aram_shadow_report.py": 2,
    "tools/arena_shadow_report.py": 1,
    "tools/ascii_escape_py.py": 1,
    "tools/atlas_fonts.py": 1,
    "tools/backfill_home_items_from_rewind.py": 1,
    "tools/backfill_match_ingest_misattribution.py": 1,
    "tools/bootstrap_env_check.py": 1,
    "tools/build_installer.py": 1,
    "tools/build_portable.py": 4,
    "tools/build_python_embed.py": 1,
    "tools/build_rank_baselines.py": 1,
    "tools/build_third_party_notices.py": 7,
    "tools/bytecode_hygiene.py": 1,
    "tools/champion_loadout_autogen.py": 1,
    "tools/champion_loadout_cleanup_pollution_item213.py": 2,
    "tools/champion_loadout_collapse_to_paths.py": 2,
    "tools/champion_loadout_invariants.py": 1,
    "tools/champion_loadout_sweep_item_s8.py": 2,
    "tools/ci_impact_selector.py": 1,
    "tools/ci_watchdog.py": 2,
    "tools/citation_audit.py": 2,
    "tools/console_flash_attribute.py": 3,
    "tools/console_flash_detector.py": 1,
    "tools/credential_history_scan.py": 1,
    "tools/credential_patterns.py": 1,
    "tools/daemon_slayer_abilities_extract.py": 1,
    "tools/daemon_slayer_cdragon_ratio_extract.py": 4,
    "tools/daemon_slayer_extract.py": 7,
    "tools/daemon_slayer_wiki_ability_extract.py": 2,
    "tools/daemon_slayer_wiki_stats_extract.py": 4,
    "tools/ddragon_mirror_refresh.py": 3,
    "tools/dev_cli.py": 1,
    "tools/drift_guard.py": 1,
    "tools/ds_allyamp_build.py": 1,
    "tools/ds_antitank_build.py": 1,
    "tools/ds_block_scanner.py": 1,
    "tools/ds_cc_output_build.py": 1,
    "tools/ds_cond_pair_prefilter.py": 1,
    "tools/ds_execute_prefilter.py": 1,
    "tools/ds_extendedduel_build.py": 1,
    "tools/ds_feed_index.py": 1,
    "tools/ds_feed_watch.py": 2,
    "tools/ds_form_index_prefilter.py": 1,
    "tools/ds_matchdb_mcp_server.py": 1,
    "tools/ds_mobility_build.py": 1,
    "tools/ds_objdamage_build.py": 1,
    "tools/ds_parity_map.py": 2,
    "tools/ds_patch_diff.py": 3,
    "tools/ds_scaling_build.py": 2,
    "tools/ds_sustain_build.py": 1,
    "tools/ds_threatrange_build.py": 1,
    "tools/ds_unmapped_key_prefilter.py": 1,
    "tools/ds_waveclear_build.py": 2,
    "tools/ds_wiki_staleness_check.py": 4,
    "tools/ds_zonecontrol_build.py": 1,
    "tools/edit_lint_check.py": 1,
    "tools/gated_bench_swap_probe.py": 1,
    "tools/gated_g101_cs_cards.py": 1,
    "tools/gated_g103_cc_pressure.py": 1,
    "tools/gated_g232_layout_diff.py": 1,
    "tools/gated_g237_lband_shadow.py": 2,
    "tools/gated_g238_top_pick_flip.py": 1,
    "tools/gated_g239_wave_clock.py": 1,
    "tools/gated_g240_ratio_spot.py": 1,
    "tools/gated_g241_ocr_native.py": 1,
    "tools/gated_g242_zoi_check.py": 3,
    "tools/gated_g246_killer_readers.py": 1,
    "tools/gated_g311_cc_blended_chip.py": 1,
    "tools/gated_g312_aram_debounce_lag.py": 1,
    "tools/gated_g313_mayhem_aug.py": 1,
    "tools/gated_g314_tower_input.py": 1,
    "tools/gated_g316_shadow_game_id.py": 1,
    "tools/gated_g412_capgap_chip.py": 1,
    "tools/gated_g413_pulse_ration.py": 1,
    "tools/gated_g416_counter_chips.py": 1,
    "tools/gated_g417_onhit_render.py": 1,
    "tools/gated_g418_jhin_lethality.py": 1,
    "tools/gated_g419_cache_freeze.py": 1,
    "tools/gated_g423_base_capture.py": 1,
    "tools/gated_g505_mode_mods.py": 1,
    "tools/gated_g506_debounce_lag.py": 1,
    "tools/gated_g601_shell_fresh.py": 2,
    "tools/gated_g715_crit_share.py": 1,
    "tools/gated_g718_carry_fold.py": 1,
    "tools/gated_lx02_payload_check.py": 1,
    "tools/gated_lx04_cast_check.py": 1,
    "tools/gated_lx06_events_check.py": 3,
    "tools/gated_lx07_recap_check.py": 3,
    "tools/gated_lx08_ranks_check.py": 1,
    "tools/gated_lx09_mark_check.py": 1,
    "tools/gated_lx11_minimap_check.py": 3,
    "tools/gated_rm881_duo_lobby.py": 1,
    "tools/gated_tft_live_keys.py": 1,
    "tools/gated_tft_qa_summary.py": 1,
    "tools/gated_y01_chain_report.py": 3,
    "tools/hotfix_sibling_pollution_item269.py": 1,
    "tools/hz_shadow_report.py": 3,
    "tools/ignored_prune_manifest.py": 1,
    "tools/inbox_responder_exec.py": 3,
    "tools/inbox_responder_procs.py": 1,
    "tools/inbox_responder_runner.py": 6,
    "tools/inbox_responder_spawn.py": 1,
    "tools/ladder_role_scout.py": 1,
    "tools/landing_sampler.py": 2,
    "tools/lcu_agent.py": 4,
    "tools/lcu_push_watcher.py": 1,
    "tools/live_benchmark_band_report.py": 1,
    "tools/live_write_tracer.py": 1,
    "tools/macro_response_shadow_report.py": 1,
    "tools/md_guard_selector.py": 3,
    "tools/migrate_abilities_nested_hp_s223.py": 1,
    "tools/migrate_abilities_unit_variants_s224.py": 1,
    "tools/mine_event_patterns.py": 1,
    "tools/moon_sync_poller.py": 2,
    "tools/outbound_reciprocity_check.py": 2,
    "tools/overlay_legibility_preview.py": 2,
    "tools/p3_ascii_census.py": 1,
    "tools/p3_ascii_sweep.py": 1,
    "tools/perseus_sync.py": 1,
    "tools/precommit_gate.py": 1,
    "tools/probe_101qq_hero_rank_double.py": 2,
    "tools/progress_watch.py": 2,
    "tools/ratchet_rules_union.py": 4,
    "tools/rc_facts.py": 7,
    "tools/regen_arena_laning_table.py": 1,
    "tools/regen_ranged_marksman_builds_item213.py": 1,
    "tools/repair_mojibake.py": 1,
    "tools/repair_spend_ledger.py": 1,
    "tools/repin_subagent_cli.py": 2,
    "tools/replay_laning_verdict_validate.py": 1,
    "tools/replay_matchup_validate.py": 1,
    "tools/replay_pickban_validate.py": 1,
    "tools/replay_roster_pull.py": 1,
    "tools/replay_session.py": 1,
    "tools/rewrite_sha_citations.py": 1,
    "tools/rofl_archiver.py": 1,
    "tools/run_packaged_smoke.py": 1,
    "tools/run_phase2_perf.py": 1,
    "tools/shadow_archive_split.py": 1,
    "tools/sibling_name_sweep.py": 5,
    "tools/spec_watch.py": 1,
    "tools/stop_claim_gate.py": 38,
    "tools/strip_em_dashes.py": 1,
    "tools/strip_smart_quotes.py": 1,
    "tools/tft_cv_accuracy.py": 8,
    "tools/timeline_ingest.py": 1,
    "tools/truth_gate.py": 1,
    "tools/upstream_drift_check.py": 1,
    "tools/validate_loadouts.py": 1,
    "tools/web_ascii_sweep.py": 1,
    "vision_server/_frame.py": 1,
    "vision_server/_http.py": 1,
    "vision_server/_inference.py": 1,
}

# ruff's reported score -> number of findings.
# s185 C45a: tools/run_packaged_smoke.py check_launcher_from_unpacked 16 -> 15 (WA9 file checks moved to a helper).
# s185 C49: tools/build_portable.py build 25 -> 24 (the copy loops moved to _write_bundle_files).
# s185 C48 (re-derived at the C8b merge): ops/rc_supervisor.py _Phase3Watcher.check 15 -> 16 (task-route-off branch).
# S144-P-1106: coaches/aram_coach.py Coach._run_vision 19 -> 15 and Coach._run_coach 29 -> 25 (the dead ai_bar /
# coach_bar reads went, each an if plus an except handler).
# S144-P-1257: core/obs_publisher.py OBSPublisher._async_loop 14 -> 13 (two try / except config reads went to
# core.obs_frame_source.loop_settings; one if settings is None came in).
# S144-T-3211: the same loop 13 -> 14 (it leaves a connection that is gone).
# s144 S144-Q-430: lane/queue gate growth moved two tools/stop_claim_gate.py
# scores (buckets 17 and 32 down one each, 19 and 37 up one each), on purpose.
# s144 S144-Q-473: the group reading moved two tools/stop_claim_gate.py
# scores (_has_bypass_walk 19 -> 20, _placed_reading 37 -> 40), on purpose.
# S144-R-99: tft/tft_coach_engine.py (the level clamp moved out of _parse_response, the round sanitiser removed): 37 -> 24.
# S144-R-94: tft/tft_coach_engine.py _build_prompt 49 -> 48 (the roll-odds block moved to _roll_odds_lines).
# S144-R-97: tft/engine/comps.py _summarise 14 -> 12 (the carry copy comes from board_carry, not a nested loop).
# S144-R-101: core/tft_worker.py _run 18 -> 17 (the empty-result branch went).
# s144 S144-Q-544: aram / arena / brawl coach _run_coach 25 -> 26, 20 -> 21, 18 -> 19 (the stamp waits for the write).
# S144-R-240: tools/ladder_role_scout.py main 21 -> 22 (an empty ladder leaves the stored list alone).
# S144-Q-547: tools/mine_event_patterns.py main 16 -> 17 (a corpus with no usable game leaves the stored rates alone).
# S144-Q-548: tools/build_rank_baselines.py main 19 -> 16 (two helpers took the match-list loop and the skip rule).
# S144-Q-551: tools/ladder_role_scout.py main 22 -> 23 (a thin run leaves a larger stored list alone).
# S144-P-1363: agents/supervisor.py Supervisor._file_post_game_summary 20 -> 19 (two try / except reads went).
# S144-P-1390: scripts/data_pipeline.py cmd_runes left the census at 13 (one loop for tree and rune icons).
# s201 landing merge: re-measured on the merged tree of the seven s144 lanes
# s202 C9: ops/rc_supervisor.py _Phase3Watcher.check 16 -> 18 (a held kill is reported, not run).
# RM-2249: agents/supervisor.py Supervisor._auto_analyze_after_idle left the list (13), under the limit (its steps moved out);
#   agents/_supervisor_ephemeral.py spawn_ephemeral_llm 21 -> 20 (the time limit moved to _spawn_timeout).
_SIZES = {
    11: 143, 12: 105, 13: 92, 14: 64, 15: 52, 16: 40, 17: 49, 18: 23, 19: 18, 20: 22, 21: 15, 22: 14, 23: 13, 24:
    12, 25: 10, 26: 9, 27: 2, 28: 6, 29: 5, 30: 1, 31: 2, 32: 3, 33: 2, 35: 2, 36: 3, 37: 2, 38: 2, 39: 2, 40: 3,
    41: 1, 42: 1, 48: 1, 50: 1, 51: 1, 64: 1, 78: 1, 98: 1, 152: 1,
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


def _block(stmts: list[ast.stmt]) -> int:
    """ruff's ``get_complexity_number`` over a statement list (everything but the function's own +1)."""
    total = 0
    for stmt in stmts:
        if isinstance(stmt, ast.If):
            total += 1 + _block(stmt.body)
            rest = stmt.orelse
            while len(rest) == 1 and isinstance(rest[0], ast.If):  # an elif is a nested If in the else slot
                total += 1 + _block(rest[0].body)
                rest = rest[0].orelse
            total += _block(rest)
        elif isinstance(stmt, (ast.For, ast.AsyncFor, ast.While)):
            total += 1 + _block(stmt.body) + _block(stmt.orelse)
        elif isinstance(stmt, (ast.With, ast.AsyncWith)):
            total += _block(stmt.body)
        elif isinstance(stmt, ast.Try):
            total += _block(stmt.body) + _block(stmt.orelse) + _block(stmt.finalbody)
            total += 1 if stmt.orelse else 0
            for handler in stmt.handlers:
                total += 1 + _block(handler.body)
        elif isinstance(stmt, _FUNCS):
            total += 1 + _block(stmt.body)
        elif isinstance(stmt, ast.ClassDef):
            total += _block(stmt.body)
        elif sys.version_info >= (3, 10) and isinstance(stmt, ast.Match):
            for case in stmt.cases:
                wildcard = isinstance(case.pattern, ast.MatchAs) and case.pattern.pattern is None and case.guard is None
                total += (0 if wildcard else 1) + _block(case.body)  # a bare ``case _`` adds nothing
    return total


def cc_of(func: ast.AST) -> int:
    """The McCabe score ruff reports for ``func``."""
    assert isinstance(func, _FUNCS)
    return 1 + _block(func.body)


def _def_at(tree: ast.Module, row: int) -> tuple[ast.AST, bool]:
    parents = {id(c): p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
    hits = [n for n in ast.walk(tree) if isinstance(n, _FUNCS) and n.lineno == row]
    assert len(hits) == 1, f"no single def at line {row}"
    return hits[0], isinstance(parents.get(id(hits[0])), ast.ClassDef)


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _, _, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production C901 census moved: a new function above the complexity limit is a real finding "
        "(split it, or add a row here on purpose), "
        f"a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    assert sum(_CENSUS.values()) == 725
    assert len(_CENSUS) == 433
    assert sum(_SIZES.values()) == 725


def test_every_finding_is_a_def_with_the_exact_score():
    trees: dict[str, ast.Module] = {}
    kinds: Counter = Counter()
    sizes: Counter = Counter()
    mains = 0
    for rel, row, _col, message in _prod_findings():
        if rel not in trees:
            trees[rel] = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))
        func, in_class = _def_at(trees[rel], row)
        match = re.fullmatch(r"`(.+)` is too complex \((\d+) > 10\)", message)
        assert match, message
        assert match.group(1) == func.name, f"{rel}:{row} ruff names {match.group(1)}, the AST has {func.name}"
        counted = int(match.group(2))
        assert counted > 10
        assert cc_of(func) == counted, f"{rel}:{row} ruff reports {counted}, the AST recount is {cc_of(func)}"
        kind = ("async " if isinstance(func, ast.AsyncFunctionDef) else "") + ("method" if in_class else "function")
        kinds[kind] += 1
        sizes[counted] += 1
        mains += func.name == "main"
    assert kinds == {"function": 626, "method": 94, "async method": 3, "async function": 2}
    assert dict(sizes) == _SIZES
    assert min(sizes) == 11
    assert max(sizes) == 152
    assert sizes[11] == 143
    assert sum(n for s, n in sizes.items() if s <= 12) == 248
    assert sum(n for s, n in sizes.items() if s >= 30) == 31
    assert sum(n for s, n in sizes.items() if s >= 50) == 6
    assert mains == 69
    assert sum(n for rel, n in _CENSUS.items() if rel.startswith(_RESERVED)) == 30
    assert sum(n for rel, n in _CENSUS.items() if rel.startswith("tools/")) == 281


def test_probe_is_live():
    nl = chr(10)

    def branches(count: int) -> str:
        lines = ["def f(x):"] + [f"    if x == {i}:{nl}        x += 1" for i in range(count)] + ["    return x"]
        return nl.join(lines) + nl

    # ten ifs score 11: over the limit of 10.
    over = branches(10)
    got = _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=over)
    assert [(d["code"], d["location"]["row"], d["location"]["column"]) for d in got] == [("C901", 1, 5)], got
    assert got[0]["message"] == "`f` is too complex (11 > 10)"
    assert cc_of(ast.parse(over).body[0]) == 11
    # nine ifs score 10: at the limit, not over it.
    at = branches(9)
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=at) == []
    assert cc_of(ast.parse(at).body[0]) == 10
    # what the score does NOT count: boolean operators, comprehensions, with and an if's else.
    quiet = nl.join(["def g(x, y):",
                     "    ok = x and y or (x and not y) or [i for i in x if i] or {j for j in y if j}",
                     "    with open(x) as fh:",
                     "        data = fh.read()"]
                    + [f"    if x == {i}:{nl}        x += 1{nl}    else:{nl}        x -= 1" for i in range(9)]
                    + ["    return ok, data", ""])
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=quiet) == []
    assert cc_of(ast.parse(quiet).body[0]) == 10
    # what it does count: an elif, a loop, an except handler, a try-else and a nested def.
    loud = nl.join(["def h(x):",
                    "    if x == 1:", "        x += 1",
                    "    elif x == 2:", "        x += 2",
                    "    for i in x:", "        x += i",
                    "    try:", "        x += 1",
                    "    except OSError:", "        x -= 1",
                    "    else:", "        x += 3",
                    "    def inner():", "        return 1",
                    "    return x", ""])
    # the function (1) + if (1) + elif (1) + for (1) + except (1) + try-else (1) + nested def (1) = 7.
    assert cc_of(ast.parse(loud).body[0]) == 7
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=loud) == []
    wide = loud.replace("    return x", "".join(f"    if x == {i}:{nl}        x += 1{nl}" for i in range(4)) + "    return x")
    if sys.version_info >= (3, 10):  # a bare wildcard case adds nothing (measured with ruff, verifier round 1)
        arms = nl.join(["def m(x):", "    match x:", "        case 1:", "            return 1", "        case _:",
                        "            return 2", ""])
        assert cc_of(ast.parse(arms).body[0]) == 2
    flagged = _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=wide)
    assert [d["message"] for d in flagged] == [f"`h` is too complex ({cc_of(ast.parse(wide).body[0])} > 10)"]
