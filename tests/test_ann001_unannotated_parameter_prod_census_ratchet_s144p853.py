"""S144-P-853 - ruff ANN001 (a function parameter with no type annotation) is pinned as an exact production census.

Measured 2026-11-13 with ``ruff --isolated --target-version py39 --select ANN001`` over every tracked ``.py`` that is
not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite:
6059 findings in 532 files (re-pinned at the s180 repo landing) (one rule, so one row per file). ``ruff.toml`` selects only E, F, I, UP, B and BLE, so the
flake8-annotations family never runs for this rule; its siblings ANN201 (S144-P-849), ANN202 (S144-P-851), ANN204
(S144-P-774), ANN205 / ANN206 (S144-P-760), ANN002 / ANN003 (S144-P-801) and ANN401 (S144-P-852) each have a census,
ANN001 had none. It is a stable rule (no preview flag is needed).

What the sites are, so a reader does not have to re-derive them:

- Ruff anchors one finding on the NAME token of an unannotated parameter (the receiver of an instance method or a
  classmethod is never reported; a staticmethod's first parameter and a plain function's ``cls`` are;
  ``*args`` / ``**kwargs`` belong to ANN002 / ANN003), on one line: 5507 positional-or-keyword parameters and 552
  keyword-only ones. No site is positional-only.
- 13 sit in an ``async def``, 619 in a method, 258 in a nested function and 53 in a decorated function; 3775 sit in a
  function with a leading-underscore name.
- Frozen files carry rows (``app/__init__.py`` 11, ``app/_game_lifecycle.py`` 10, ``app/_loop.py`` 2,
  ``app/_state_authority.py`` 1, ``core/log_setup.py`` 5, ``lcu/lcu_client.py`` 14, ``main.py`` 2,
  ``ops/rc_supervisor.py`` 4): counted, never edited, pinned by name. The cross-repo byte-pinned pair carries rows too
  (``ops/loop/slots.py`` 3, ``ops/loop/winmutex.py`` 1): counted only, never edited from this tree. The
  packaging-owned ``ops/launcher`` tree carries three files (``service_host.py`` 4, ``update_cycle.py`` 32,
  ``updater.py`` 6): counted only.
- ``tools/stop_claim_gate.py`` (833), ``tft/rounds/store.py`` (208), ``ops/loop/loop_controller.py`` (117),
  ``ops/loop/queue_loop.py`` (88), ``tools/inbox_responder_runner.py`` (86) and ``tft/assets/icon_cache.py`` (76)
  carry the most; ``tools/`` holds 1848 of the sites, ``core/`` 1275 and ``tft/`` 764.

The sites are counted, not annotated, on purpose: a parameter annotation is a signature claim that has to be exactly
right at each of 6059 places, the repo does not run a type checker over production code, and a wrong annotation is
worse than none (it misleads a reader and a future checker alike). A NEW finding is a new unannotated parameter:
annotate it, or add a row here on purpose.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_is_the_pinned_parameter_shape`` re-reads every finding against the parsed source (the span is the
  name of exactly one unannotated positional-or-keyword or keyword-only parameter of one function) and pins the
  parameter-kind, async, method, nested, private-name and decorated splits, so a site cannot change shape under a
  count that happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``).

Re-pinned at the s197 true-audit landing to the merged tree: 6049 findings in 530 files (counts quoted above are
earlier measurements; the pinned constants below are authoritative).
"""
from __future__ import annotations

import ast
import importlib.util
import json
import subprocess
import sys
import tomllib
from collections import Counter, defaultdict
from collections.abc import Iterator
from functools import lru_cache
from itertools import groupby
from operator import attrgetter
from pathlib import Path
from typing import NamedTuple

import pytest

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("ruff") is None,
    reason="ruff is not importable by this interpreter",
)

_RULE = "ANN001"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/_supervisor_common.py": 1,
    "agents/_supervisor_http.py": 4,
    "agents/agent0_gatekeeper/evaluator.py": 1,
    "agents/agent2_backend/file_ingest.py": 2,
    "agents/agent2_backend/pipeline/orchestrator.py": 1,
    "agents/daemon_slayer/_ability_amp_overrides.py": 1,
    "agents/daemon_slayer/_ability_base_overrides.py": 1,
    "agents/daemon_slayer/_ad_axis_ability.py": 3,
    "agents/daemon_slayer/_ally_detonation_overrides.py": 4,
    "agents/daemon_slayer/_burst_off_axis.py": 1,
    "agents/daemon_slayer/_item_caster_hp_proc.py": 1,
    "agents/daemon_slayer/_item_health_stack.py": 1,
    "agents/daemon_slayer/_item_resist_grants.py": 4,
    "agents/daemon_slayer/_kit_penetration.py": 1,
    "agents/daemon_slayer/_lifeline_target_shield.py": 2,
    "agents/daemon_slayer/_melee_ranged.py": 1,
    "agents/daemon_slayer/_passive_as_overrides.py": 3,
    "agents/daemon_slayer/_passive_damage_overrides.py": 4,
    "agents/daemon_slayer/_passive_mitigation_overrides.py": 1,
    "agents/daemon_slayer/_passive_reflect_overrides.py": 1,
    "agents/daemon_slayer/_registries.py": 1,
    "agents/daemon_slayer/_rune_offense_grants.py": 5,
    "agents/daemon_slayer/_rune_resist_grants.py": 4,
    "agents/daemon_slayer/_rune_shield_grants.py": 2,
    "agents/daemon_slayer/_target_vulnerability_overrides.py": 2,
    "agents/daemon_slayer/abilities.py": 1,
    "agents/daemon_slayer/ability_hps.py": 7,
    "agents/daemon_slayer/antitank.py": 4,
    "agents/daemon_slayer/augments.py": 6,
    "agents/daemon_slayer/combo.py": 3,
    "agents/daemon_slayer/data_loader.py": 1,
    "agents/daemon_slayer/dps_sweep.py": 1,
    "agents/daemon_slayer/enemy_runes.py": 1,
    "agents/daemon_slayer/fight_report.py": 3,
    "agents/daemon_slayer/hybrid.py": 3,
    "agents/daemon_slayer/kit_conversion.py": 1,
    "agents/daemon_slayer/mana_sim.py": 3,
    "agents/daemon_slayer/modifier_blocks.py": 1,
    "agents/daemon_slayer/recharge_ledger.py": 2,
    "agents/daemon_slayer/rune_procs.py": 42,
    "agents/daemon_slayer/scenario_matrix.py": 1,
    "agents/daemon_slayer/self_shred.py": 6,
    "agents/daemon_slayer/server.py": 7,
    "agents/daemon_slayer/summoners.py": 5,
    "agents/supervisor.py": 4,
    "app/__init__.py": 11,
    "app/_game_lifecycle.py": 10,
    "app/_loop.py": 2,
    "app/_state_authority.py": 1,
    "coach_integration/_sr_prompt.py": 3,
    "coach_integration/archetype_dispatch.py": 1,
    "coaches/_arena_item_advisor.py": 10,
    "coaches/_base_coach.py": 4,
    "coaches/adaptation_hint_aggregates.py": 12,
    "coaches/adaptation_hint_champion.py": 9,
    "coaches/adaptation_hint_digest.py": 7,
    "coaches/adaptation_hint_session.py": 9,
    "coaches/aram_coach.py": 9,
    "coaches/aram_team_analyzer.py": 1,
    "coaches/arena_coach.py": 5,
    "coaches/rune_pages.py": 6,
    "coaches/tft_coach.py": 4,
    "composition_advisor.py": 3,
    "core/anthropic_key.py": 2,
    "core/anvil_shadow.py": 6,
    "core/aram_action_rule.py": 5,
    "core/aram_comp_verdict.py": 14,
    "core/aram_deterministic_coach.py": 2,
    "core/aram_fight_risk.py": 8,
    "core/aram_item_interaction.py": 5,
    "core/archetype_picks.py": 3,
    "core/arena_action_rule.py": 5,
    "core/arena_coach_shadow.py": 1,
    "core/arena_deterministic_coach.py": 2,
    "core/arena_target_rule.py": 3,
    "core/augment_external_source.py": 6,
    "core/augment_shadow.py": 5,
    "core/benchmarks.py": 6,
    "core/branch_review.py": 5,
    "core/build_order.py": 1,
    "core/build_order_precompute.py": 3,
    "core/build_planner/champ_kit_data.py": 5,
    "core/build_planner/coherence.py": 8,
    "core/build_planner/fed_threat.py": 14,
    "core/build_planner/kit_synergy.py": 16,
    "core/build_planner/planner.py": 12,
    "core/build_planner/replan.py": 49,
    "core/build_planner/scoring.py": 22,
    "core/build_planner/situational.py": 27,
    "core/build_planner_legality.py": 5,
    "core/carry_benchmarks.py": 8,
    "core/carry_share.py": 7,
    "core/cc_threat.py": 1,
    "core/champ_select_advisor_deterministic.py": 3,
    "core/champ_select_shadow.py": 2,
    "core/champion_info_overrides.py": 3,
    "core/champion_movespeed.py": 9,
    "core/cohort_baseline.py": 8,
    "core/corpus_hygiene.py": 3,
    "core/cost_tracker.py": 1,
    "core/daemon_slayer_client.py": 11,
    "core/daemon_slayer_resolver.py": 3,
    "core/death_patterns_loader.py": 4,
    "core/det_coach_shadow.py": 9,
    "core/district_fusion.py": 30,
    "core/draft_elo.py": 3,
    "core/draft_score.py": 18,
    "core/ds_calibration.py": 5,
    "core/ds_calibration_agreement.py": 1,
    "core/ds_coach_shadow.py": 6,
    "core/ds_onhit_ap_roster.py": 2,
    "core/ds_support_route_overrides.py": 2,
    "core/duration_winrate.py": 4,
    "core/event_patterns.py": 44,
    "core/game_host.py": 3,
    "core/game_window.py": 17,
    "core/heal_threat.py": 3,
    "core/http_head_deadline.py": 4,
    "core/http_host_gate.py": 6,
    "core/hud_settings.py": 13,
    "core/hz_build_shadow.py": 1,
    "core/hz_choice_shadow.py": 10,
    "core/laning_scenario_precompute.py": 2,
    "core/lcu_pool.py": 7,
    "core/league_settings.py": 4,
    "core/live_benchmark_band.py": 7,
    "core/live_benchmark_band_shadow.py": 6,
    "core/live_item_tape.py": 2,
    "core/live_metrics.py": 4,
    "core/log_rotation.py": 1,
    "core/log_scrub.py": 4,
    "core/log_setup.py": 5,
    "core/macro_decision_tree.py": 7,
    "core/match_db.py": 5,
    "core/mayhem_augment_source.py": 3,
    "core/mia_reachability.py": 10,
    "core/minimap_blob_detect.py": 8,
    "core/minimap_districts.py": 43,
    "core/minimap_identity.py": 13,
    "core/minimap_presence.py": 33,
    "core/mode_capabilities.py": 6,
    "core/next_buy_fallback.py": 10,
    "core/obj_participation.py": 2,
    "core/obs_frame_source.py": 11,
    "core/obs_publisher.py": 18,
    "core/op_score_curve.py": 8,
    "core/op_score_shape.py": 2,
    "core/opening_tendency.py": 25,
    "core/operator_identity.py": 3,
    "core/operator_notify.py": 1,
    "core/ops_panels.py": 5,
    "core/patch_impact.py": 11,
    "core/perf_curve.py": 6,
    "core/pgr_event_report.py": 18,
    "core/player_gpi.py": 7,
    "core/ports.py": 1,
    "core/post_game_score.py": 9,
    "core/rank_tier_bench.py": 1,
    "core/rank_tier_source.py": 2,
    "core/recycle_bin.py": 11,
    "core/replay_analysis.py": 13,
    "core/replay_camera.py": 5,
    "core/replay_history.py": 3,
    "core/replay_roster.py": 13,
    "core/replay_seek.py": 7,
    "core/resource_manager.py": 2,
    "core/rofl_archive.py": 33,
    "core/rofl_stats_backfill.py": 18,
    "core/role_bracket_bench.py": 8,
    "core/safe_coach_output.py": 6,
    "core/screen_grab.py": 5,
    "core/session_hygiene.py": 25,
    "core/sgp_client.py": 6,
    "core/skill_point_tracker.py": 18,
    "core/skill_wpa.py": 2,
    "core/skins.py": 7,
    "core/smoothed_rates_101qq.py": 3,
    "core/snowball_elasticity.py": 5,
    "core/synergy_external_source.py": 5,
    "core/tft_worker.py": 3,
    "core/vision_atlas_precompute.py": 19,
    "core/vision_fusion.py": 25,
    "core/vision_profiles.py": 44,
    "core/vision_region_atlas.py": 16,
    "core/vision_routing.py": 8,
    "core/vision_server_argv.py": 1,
    "core/vision_template_match.py": 34,
    "core/vision_tesseract.py": 23,
    "core/vod_retention.py": 17,
    "core/ward_events.py": 2,
    "core/zoi_capability.py": 13,
    "core/zoi_field.py": 21,
    "core/zoi_influence.py": 41,
    "dashboard/_cs_retention.py": 2,
    "dashboard/_deterministic_coaching.py": 16,
    "dashboard/_diagnostics.py": 2,
    "dashboard/_dispatch.py": 1,
    "dashboard/_errors.py": 6,
    "dashboard/_get_caps.py": 1,
    "dashboard/_handler.py": 4,
    "dashboard/_json_flags.py": 3,
    "dashboard/_lcu_inprocess.py": 5,
    "dashboard/_liveclient.py": 15,
    "dashboard/_party_mains.py": 17,
    "dashboard/_screen_read.py": 1,
    "dashboard/_state_builder.py": 8,
    "dashboard/_vision_watchdog.py": 5,
    "dashboard/_wave_timing.py": 2,
    "dashboard/_writers.py": 3,
    "dashboard/builders.py": 1,
    "dashboard/builders_home.py": 4,
    "dashboard/builders_last_match.py": 6,
    "dashboard/builders_lcu_enrich.py": 10,
    "dashboard/routes_adaptive_summoners.py": 5,
    "dashboard/routes_aram_balance.py": 1,
    "dashboard/routes_archetype.py": 14,
    "dashboard/routes_auto_accept.py": 4,
    "dashboard/routes_ban_suggest.py": 3,
    "dashboard/routes_ban_suggestions.py": 1,
    "dashboard/routes_bench_rank_tier.py": 3,
    "dashboard/routes_bench_role_bracket.py": 5,
    "dashboard/routes_build_plan.py": 30,
    "dashboard/routes_cc_blended_ehp_threat.py": 7,
    "dashboard/routes_cc_conditional_pressure.py": 5,
    "dashboard/routes_cc_pairing.py": 5,
    "dashboard/routes_champ_benchmarks.py": 5,
    "dashboard/routes_champions.py": 3,
    "dashboard/routes_coach.py": 20,
    "dashboard/routes_coach_choice.py": 3,
    "dashboard/routes_damage_mix.py": 2,
    "dashboard/routes_diag.py": 12,
    "dashboard/routes_dictionary.py": 13,
    "dashboard/routes_draft_elo.py": 1,
    "dashboard/routes_draft_score.py": 14,
    "dashboard/routes_ds_combo.py": 2,
    "dashboard/routes_ds_knobs.py": 25,
    "dashboard/routes_ds_matchup.py": 1,
    "dashboard/routes_ds_profile.py": 5,
    "dashboard/routes_ds_relscore.py": 13,
    "dashboard/routes_ds_shape.py": 4,
    "dashboard/routes_ds_skill_order.py": 1,
    "dashboard/routes_ds_sweep.py": 2,
    "dashboard/routes_duo_synergy.py": 5,
    "dashboard/routes_duration_winrate.py": 4,
    "dashboard/routes_events.py": 7,
    "dashboard/routes_history.py": 8,
    "dashboard/routes_item_wpa.py": 2,
    "dashboard/routes_last_match.py": 8,
    "dashboard/routes_loadout.py": 18,
    "dashboard/routes_lobby_aux.py": 8,
    "dashboard/routes_loop_control.py": 2,
    "dashboard/routes_loop_monitor.py": 6,
    "dashboard/routes_loop_status.py": 7,
    "dashboard/routes_metrics.py": 2,
    "dashboard/routes_moon_sync.py": 7,
    "dashboard/routes_op_score.py": 4,
    "dashboard/routes_ops_panels.py": 5,
    "dashboard/routes_patch_impact.py": 3,
    "dashboard/routes_peel_priority.py": 4,
    "dashboard/routes_perf_curve.py": 4,
    "dashboard/routes_personal_build.py": 2,
    "dashboard/routes_personal_context.py": 4,
    "dashboard/routes_personal_vs.py": 2,
    "dashboard/routes_pickban.py": 15,
    "dashboard/routes_player_profile.py": 3,
    "dashboard/routes_player_snapshot.py": 3,
    "dashboard/routes_playstyle_labels.py": 3,
    "dashboard/routes_post_game_rubric.py": 7,
    "dashboard/routes_post_game_wpa.py": 2,
    "dashboard/routes_recordings.py": 9,
    "dashboard/routes_replay_events.py": 2,
    "dashboard/routes_rune_wpa.py": 2,
    "dashboard/routes_scouting.py": 2,
    "dashboard/routes_session_hygiene.py": 2,
    "dashboard/routes_skill_wpa.py": 2,
    "dashboard/routes_skins.py": 3,
    "dashboard/routes_snowball_elasticity.py": 3,
    "dashboard/routes_spike_curve.py": 11,
    "dashboard/routes_spike_markers.py": 7,
    "dashboard/routes_sr_draft.py": 3,
    "dashboard/routes_sr_user_builds.py": 5,
    "dashboard/routes_state.py": 25,
    "dashboard/routes_static.py": 7,
    "dashboard/routes_summspell_wpa.py": 2,
    "dashboard/routes_team_context.py": 3,
    "dashboard/routes_tft.py": 20,
    "dashboard/routes_vision_calibrator.py": 28,
    "dashboard/routes_ward_heat.py": 1,
    "dashboard/server.py": 19,
    "docs/_rescore/aggregation_sweep.py": 20,
    "docs/_rescore/band_recompute.py": 10,
    "docs/_rescore/tally.py": 17,
    "docs/_rsc_score/calibrate.py": 17,
    "docs/_rsc_score/calibrate_rep.py": 17,
    "game_reader/mode_router.py": 2,
    "game_reader/poller.py": 5,
    "game_reader/snapshot_normalizer.py": 27,
    "item_advisor.py": 32,
    "lcu/champ_select_shape.py": 11,
    "lcu/draft_log.py": 23,
    "lcu/lcu_client.py": 14,
    "lcu/lcu_postgame_collector.py": 13,
    "lcu/lcu_pregame.py": 5,
    "lcu/lcu_rune_writer.py": 4,
    "lcu/local_cell.py": 2,
    "lcu/snapshot_shape.py": 4,
    "lib/ddragon/fetch.py": 2,
    "lib/http/client.py": 6,
    "lib/wiki_consent.py": 6,
    "main.py": 2,
    "mc/handler.py": 8,
    "mc/server.py": 13,
    "modes/shared_vision.py": 1,
    "modules/cache_engine.py": 20,
    "ops/audit/ds_latency_probe.py": 4,
    "ops/audit/ds_perm_swarm/credit_table_check.py": 4,
    "ops/audit/ds_perm_swarm/dsv5_lean_probe.py": 3,
    "ops/audit/ds_perm_swarm/live_flip_eyeball.py": 1,
    "ops/audit/ds_perm_swarm/perm_score.py": 1,
    "ops/audit/ds_perm_swarm/win_anchor.py": 1,
    "ops/audit/lolmath_ds_sweep/g2_remeasure_probe.py": 8,
    "ops/audit/lolmath_ds_sweep/g5_live_rank_probe.py": 3,
    "ops/audit/lolmath_ds_sweep/g5_pool_probe.py": 6,
    "ops/audit/lolmath_ds_sweep/g7_comp_harness.py": 1,
    "ops/audit/lolmath_ds_sweep/gen_md.py": 9,
    "ops/audit/opponent_prior_gonogo.py": 3,
    "ops/audit/p3c23_token_equiv.py": 1,
    "ops/audit/p7_arena_boots_regen.py": 2,
    "ops/launcher/service_host.py": 4,
    "ops/launcher/update_cycle.py": 32,
    "ops/launcher/updater.py": 6,
    "ops/loop/adjudicator.py": 34,
    "ops/loop/drain_waves_2_3.py": 12,
    "ops/loop/executor.py": 64,
    "ops/loop/fleet_route.py": 20,
    "ops/loop/headless_env.py": 1,
    "ops/loop/inbox_tick.py": 74,
    "ops/loop/intents.py": 12,
    "ops/loop/interrupt.py": 14,
    "ops/loop/lane_backoff.py": 22,
    "ops/loop/lane_launcher.py": 15,
    "ops/loop/lane_model_log.py": 25,
    "ops/loop/lane_progress.py": 8,
    "ops/loop/lane_run_ledger.py": 48,
    "ops/loop/lane_status_landdue.py": 19,
    "ops/loop/lanes.py": 33,
    "ops/loop/loop_controller.py": 117,
    "ops/loop/proc_tree.py": 6,
    "ops/loop/queue_loop.py": 88,
    "ops/loop/repo_review.py": 4,
    "ops/loop/scratch_root.py": 1,
    "ops/loop/slots.py": 3,
    "ops/loop/steer.py": 12,
    "ops/loop/usage_cause.py": 15,
    "ops/loop/winmutex.py": 1,
    "ops/migrate/e_move_helpers.py": 12,
    "ops/rc_self_monitor.py": 2,
    "ops/rc_state_validator.py": 1,
    "ops/rc_supervisor.py": 4,
    "performance_tracker.py": 70,
    "role_profiles.py": 2,
    "scripts/cache_ddragon_assets.py": 2,
    "scripts/champion_drift_alerts.py": 5,
    "scripts/data_pipeline.py": 3,
    "scripts/discover_champion_codes.py": 8,
    "scripts/fetch_cdragon_pbe.py": 4,
    "scripts/fetch_cdragon_tft.py": 18,
    "scripts/fetch_external_tft_meta.py": 2,
    "scripts/fetch_tft_icons.py": 5,
    "scripts/patch_champion.py": 9,
    "scripts/probe_missing_codes.py": 3,
    "scripts/repair_match_db_column_types.py": 1,
    "scripts/repair_tft_match_rows.py": 14,
    "scripts/rewind_catchup.py": 5,
    "scripts/rewind_scraper.py": 4,
    "scripts/team_planner_sync.py": 16,
    "scripts/tft_patch_delta.py": 26,
    "tft/assets/icon_cache.py": 76,
    "tft/cv/layout.py": 5,
    "tft/cv/ocr_fields.py": 28,
    "tft/cv/profile.py": 17,
    "tft/engine/compare.py": 1,
    "tft/engine/comps.py": 14,
    "tft/engine/milestones.py": 12,
    "tft/engine/recommend.py": 10,
    "tft/placement_aggregator.py": 2,
    "tft/rounds/accuracy.py": 25,
    "tft/rounds/ground_truth.py": 29,
    "tft/rounds/schema.py": 6,
    "tft/rounds/store.py": 208,
    "tft/sources/eog_file.py": 30,
    "tft/sources/tft_log.py": 13,
    "tft/tft_coach_engine.py": 10,
    "tft/tft_data.py": 7,
    "tft/tft_final_board.py": 29,
    "tft/tft_live_analysis.py": 32,
    "tft/tft_ocr_reader.py": 19,
    "tft/tft_pbe_data.py": 1,
    "tft/tft_placement.py": 36,
    "tft/tft_prompt.py": 27,
    "tft/tft_scouting.py": 12,
    "tft/tft_set.py": 43,
    "tft/tft_standalone.py": 40,
    "tft/tft_state_reader.py": 29,
    "tft/tft_vision_reader.py": 5,
    "tools/_perseus_rpc.py": 7,
    "tools/aram_raw_replay.py": 3,
    "tools/aram_shadow_report.py": 6,
    "tools/arena_shadow_report.py": 4,
    "tools/ascii_rule.py": 3,
    "tools/backfill_home_items_from_rewind.py": 10,
    "tools/backup_irreplaceable.py": 2,
    "tools/bot_merge_check.py": 31,
    "tools/build_cohort_baseline.py": 1,
    "tools/build_installer.py": 1,
    "tools/build_order_coverage.py": 1,
    "tools/build_portable.py": 2,
    "tools/build_python_embed.py": 5,
    "tools/build_rank_baselines.py": 6,
    "tools/build_third_party_notices.py": 1,
    "tools/champ_select_shadow_report.py": 23,
    "tools/ci_watchdog.py": 10,
    "tools/console_flash_control.py": 1,
    "tools/console_flash_detector.py": 11,
    "tools/cost_health_watchdog.py": 4,
    "tools/credential_history_scan.py": 3,
    "tools/daemon_slayer_extract.py": 2,
    "tools/det_coach_shadow_report.py": 9,
    "tools/dev_cli.py": 7,
    "tools/drift_guard.py": 1,
    "tools/ds_cond_pair_prefilter.py": 4,
    "tools/ds_cross_eval/probe_champion.py": 2,
    "tools/ds_execute_prefilter.py": 6,
    "tools/ds_feed_index.py": 3,
    "tools/ds_feed_watch.py": 9,
    "tools/ds_form_index_prefilter.py": 5,
    "tools/ds_matchdb_mcp_server.py": 11,
    "tools/ds_max_priority_prefilter.py": 3,
    "tools/ds_parity_map.py": 2,
    "tools/ds_patch_diff.py": 1,
    "tools/ds_unmapped_key_prefilter.py": 5,
    "tools/ds_wiki_staleness_check.py": 3,
    "tools/freeze_witness.py": 1,
    "tools/game_data_pipeline.py": 2,
    "tools/gated_b29_window_parity.py": 8,
    "tools/gated_frame_readback.py": 1,
    "tools/gated_g101_cs_cards.py": 9,
    "tools/gated_g103_cc_pressure.py": 13,
    "tools/gated_g241_ocr_native.py": 16,
    "tools/gated_g242_zoi_check.py": 2,
    "tools/gated_g303_variant_reach.py": 2,
    "tools/gated_g311_cc_blended_chip.py": 15,
    "tools/gated_g419_cache_freeze.py": 2,
    "tools/gated_g426_pgr_edge.py": 2,
    "tools/gated_g601_shell_fresh.py": 6,
    "tools/gated_live_probe.py": 1,
    "tools/gated_lx11_minimap_check.py": 28,
    "tools/gated_tft15_planner.py": 1,
    "tools/gated_tls_2999_probe.py": 11,
    "tools/gated_vision_pillow.py": 5,
    "tools/hotfix_kaisa_aram_ashe_sr_item263.py": 9,
    "tools/hotfix_sibling_pollution_item269.py": 7,
    "tools/hotkey_listener.py": 6,
    "tools/hz_mismatch_diagnose.py": 24,
    "tools/hz_shadow_report.py": 3,
    "tools/inbox_responder_exec.py": 6,
    "tools/inbox_responder_export.py": 11,
    "tools/inbox_responder_procs.py": 6,
    "tools/inbox_responder_runner.py": 86,
    "tools/inbox_responder_spawn.py": 3,
    "tools/keybind_listener.py": 4,
    "tools/ladder_role_scout.py": 1,
    "tools/landing_sampler.py": 14,
    "tools/lane_usage_median.py": 2,
    "tools/laning_verdict_information_probe.py": 9,
    "tools/lcu_agent.py": 7,
    "tools/lcu_push_watcher.py": 5,
    "tools/live_benchmark_band_report.py": 1,
    "tools/live_write_tracer.py": 41,
    "tools/logger_leak_census.py": 10,
    "tools/macro_response_shadow_report.py": 2,
    "tools/md_guard_selector.py": 48,
    "tools/mine_event_patterns.py": 12,
    "tools/moon_sync_poller.py": 6,
    "tools/objective_playbook_shadow_report.py": 2,
    "tools/ocr_shadow_report.py": 2,
    "tools/overlay_legibility_preview.py": 22,
    "tools/overlay_live_frame_probe.py": 7,
    "tools/p3_ascii_census.py": 2,
    "tools/p3_ascii_sweep.py": 5,
    "tools/package_portable.py": 1,
    "tools/perseus_recall.py": 3,
    "tools/perseus_sync.py": 8,
    "tools/pgr_event_report.py": 2,
    "tools/progress_watch.py": 29,
    "tools/pseudo_screen_overlay.py": 8,
    "tools/rc_facts.py": 23,
    "tools/recover_match_via_match_v5.py": 6,
    "tools/regen_ranged_marksman_builds_item213.py": 6,
    "tools/repair_spend_ledger.py": 8,
    "tools/repin_subagent_cli.py": 39,
    "tools/replay_chain_watch.py": 1,
    "tools/replay_matchup_validate.py": 1,
    "tools/replay_roster_pull.py": 8,
    "tools/replay_session.py": 1,
    "tools/repo_insights.py": 1,
    "tools/rofl_archiver.py": 11,
    "tools/rofl_dedupe.py": 1,
    "tools/rofl_tracked_backfill.py": 4,
    "tools/run_packaged_smoke.py": 2,
    "tools/run_phase2_perf.py": 11,
    "tools/screen_agent.py": 6,
    "tools/session_checklist.py": 5,
    "tools/session_intent.py": 1,
    "tools/session_steer.py": 2,
    "tools/sibling_sweep_ci.py": 4,
    "tools/slot_bucket_audit.py": 6,
    "tools/stop_claim_gate.py": 833,
    "tools/tft_cv_accuracy.py": 66,
    "tools/timeline_ingest.py": 2,
    "tools/truth_gate.py": 26,
    "tools/upstream_drift_check.py": 10,
    "tools/vision_atlas_validate.py": 12,
    "tools/web_ascii_sweep.py": 5,
    "vision_server/__init__.py": 1,
    "vision_server/_frame.py": 6,
    "vision_server/_inference.py": 4,
    "vision_server/_pool.py": 9,
    "vision_server/_reap.py": 10,
}

# s201 landing merge: re-measured on the merged tree of the seven s144 lanes
# Exact shape splits over the 6017 sites.
_KINDS = {"plain": 5466, "kwonly": 551}
_ASYNC = 13
_METHODS = 610
_NESTED = 251
_PRIVATE_NAME = 3764
_DECORATED = 59

# The frozen rows (counted, never edited) and the cross-repo byte-pinned rows (counted, never edited).
_FROZEN = {
    "main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
    "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/__init__.py", "app/_loop.py", "app/_health_monitor.py",
    "app/_remediation.py", "app/_state_authority.py", "app/_overlay_manager.py", "app/_game_lifecycle.py",
}
_FROZEN_ROWS = {
    "app/__init__.py": 11, "app/_game_lifecycle.py": 10, "app/_loop.py": 2, "app/_state_authority.py": 1,
    "core/log_setup.py": 5, "lcu/lcu_client.py": 14, "main.py": 2, "ops/rc_supervisor.py": 4,
}
_BYTE_PINNED = {"ops/loop/slots.py": 3, "ops/loop/winmutex.py": 1}
_LAUNCHER_ROWS = {"ops/launcher/service_host.py": 4, "ops/launcher/update_cycle.py": 32, "ops/launcher/updater.py": 6}


def _ruff(args: list[str], stdin: str | None = None, root: Path | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    cmd = [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39", "--no-fix",
           "--no-cache", "--output-format", "json", "--select", _RULE, *args]
    proc = subprocess.run(
        cmd, cwd=root or REPO_ROOT, capture_output=True, text=True, timeout=300, input=stdin, check=False, **kwargs,
    )
    # ruff exits 1 when it reports anything; 2 is a real failure.
    assert proc.returncode in (0, 1), proc.stderr[-400:]
    return json.loads(proc.stdout)


def _is_prod(rel: str) -> bool:
    return not (rel.startswith("tests/") or "/tests/" in rel or rel.startswith(_OUT_OF_SCOPE))


@lru_cache(maxsize=1)
def _held(root: Path) -> frozenset[str]:
    """Tracked production files under ``root``, listed once and shared by this file's tests (S144-R-219)."""
    tracked = {relative_posix(p, root) for p in repo_files(root, ("*.py",))}
    held = frozenset(t for t in tracked if _is_prod(t))
    assert len(held) > 300, "the tracked-file walk returned almost nothing for production code"
    return held


class _Finding(NamedTuple):
    """The span of one ruff finding: 1-based rows and columns, as ruff reports them."""

    rel: str
    row: int
    col: int
    end_row: int
    end_col: int


@lru_cache(maxsize=1)
def _prod_findings(root: Path) -> tuple[_Finding, ...]:
    """Every production finding under ``root``, sorted by file and position.

    One ruff run serves every test of this file (S144-R-219). The result is immutable and holds positions only, and
    ``root`` is the cache key, so a scan of another tree never reads this tree's findings.
    """
    held = _held(root)
    found = _ruff(["."], root=root)
    rel_of = {name: relative_posix(Path(name), root) for name in {d["filename"] for d in found}}
    return tuple(sorted(
        _Finding(
            rel_of[d["filename"]], d["location"]["row"], d["location"]["column"],
            d["end_location"]["row"], d["end_location"]["column"],
        )
        for d in found if rel_of[d["filename"]] in held
    ))


def _functions(tree: ast.Module) -> Iterator[tuple[ast.FunctionDef | ast.AsyncFunctionDef, bool, bool]]:
    """Every function of a file in one pass, with (its direct parent is a class, some ancestor is a function)."""
    stack: list[tuple[ast.AST, bool, bool]] = [(tree, False, False)]
    while stack:
        node, in_class, nested = stack.pop()
        is_function = isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        if is_function:
            yield node, in_class, nested
        below_class = isinstance(node, ast.ClassDef)
        stack.extend((child, below_class, nested or is_function) for child in ast.iter_child_nodes(node))


class _Param(NamedTuple):
    """One unannotated parameter and the shape of the function that owns it."""

    name: str
    kind: str
    fn: ast.FunctionDef | ast.AsyncFunctionDef
    in_class: bool
    nested: bool


def _params_by_position(tree: ast.Module) -> dict[tuple[int, int], list[_Param]]:
    """(row, 0-based column) -> the unannotated parameters that start there: one pass over the file."""
    out: dict[tuple[int, int], list[_Param]] = defaultdict(list)
    for fn, in_class, nested in _functions(tree):
        args = fn.args
        slots = (
            [(a, "posonly") for a in args.posonlyargs] + [(a, "plain") for a in args.args]
            + [(a, "kwonly") for a in args.kwonlyargs]
        )
        for a, kind in slots:
            if a.annotation is None:
                out[a.lineno, a.col_offset].append(_Param(a.arg, kind, fn, in_class, nested))
    return out


def test_production_census_matches_exactly():
    actual = Counter(f.rel for f in _prod_findings(REPO_ROOT))
    assert dict(actual) == _CENSUS, (
        "production census of unannotated parameters moved: a new finding is a new unannotated parameter "
        f"(annotate it, or add a row here on purpose); a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held(REPO_ROOT)
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == 6017
    assert len(_CENSUS) == 529
    assert not [rel for rel in _CENSUS if rel.startswith("ops/fleet_kit/")], "the vendored kit carries a row"
    assert all(n >= 1 for n in _CENSUS.values())


def test_frozen_launcher_and_byte_pinned_rows():
    """Frozen and launcher files are counted by name and never edited; the byte-pinned pair is counted by name."""
    assert {rel: n for rel, n in _CENSUS.items() if rel in _FROZEN} == _FROZEN_ROWS
    assert {rel: n for rel, n in _CENSUS.items() if rel in _BYTE_PINNED} == _BYTE_PINNED
    assert {rel: n for rel, n in _CENSUS.items() if rel.startswith("ops/launcher/")} == _LAUNCHER_ROWS


def test_every_site_is_the_pinned_parameter_shape():
    """Each finding is exactly the name token of one unannotated parameter; the shape splits are exact."""
    kinds: Counter = Counter()
    n_async = n_method = n_nested = n_private = n_deco = total = 0
    for rel, findings in groupby(_prod_findings(REPO_ROOT), key=attrgetter("rel")):
        # One parse and one index per file; both go out of use with the file (S144-R-219).
        text = (REPO_ROOT / rel).read_text(encoding="utf-8")
        lines = text.splitlines()
        params = _params_by_position(ast.parse(text))
        for f in findings:
            total += 1
            assert f.row == f.end_row, f"{rel}:{f.row} the finding spans lines"
            span = lines[f.row - 1][f.col - 1:f.end_col - 1]
            hits = params.get((f.row, f.col - 1), [])
            assert len(hits) == 1, (
                f"{rel}:{f.row} col {f.col - 1}: expected exactly one unannotated parameter, got {len(hits)}"
            )
            param = hits[0]
            assert span == param.name, f"{rel}:{f.row} the span {span!r} is not the parameter name {param.name!r}"
            kinds[param.kind] += 1
            n_async += isinstance(param.fn, ast.AsyncFunctionDef)
            n_method += param.in_class
            n_nested += param.nested
            n_private += param.fn.name.startswith("_")
            n_deco += bool(param.fn.decorator_list)
    assert total == 6017
    assert dict(kinds) == _KINDS
    assert n_async == _ASYNC
    assert n_method == _METHODS
    assert n_nested == _NESTED
    assert n_private == _PRIVATE_NAME
    assert n_deco == _DECORATED


def test_the_ann001_rule_stays_unselected():
    """Pinned as a census BECAUSE ruff.toml never selects it; if it is selected, ruff itself enforces the rule."""
    cfg = tomllib.loads((REPO_ROOT / "ruff.toml").read_text(encoding="utf-8"))
    selected = cfg["lint"]["select"]
    assert not [s for s in selected if s == "ANN" or s.startswith("ANN0")], (
        "ANN001 is selected: retire this census for the rule gate"
    )


def test_census_files_report_the_same_total_directly():
    """A run over just the census files (no walk, no filter) reports the pinned total."""
    found = _ruff(sorted(_CENSUS))
    assert len(found) == 6017


def test_probe_flags_unannotated_parameters_but_not_the_near_misses():
    """Positive control: the rule sees a bare parameter (plain or keyword-only), and nothing annotated or implicit."""
    src = (
        "def a(x) -> int:\n"  # ANN001 (plain)
        "    return 1\n"
        "def b(x: int, *, y) -> int:\n"  # ANN001 (keyword-only)
        "    return 1\n"
        "def c(x: int, y: object = None) -> int:\n"  # clean: annotated
        "    return 1\n"
        "class K:\n"
        "    def m(self, z) -> int:\n"  # ANN001 for z only: self is exempt
        "        return 1\n"
        "    @classmethod\n"
        "    def n(cls, w: int) -> int:\n"  # clean: cls is exempt
        "        return 1\n"
        "def d(*args, **kwargs) -> int:\n"  # clean here: ANN002 / ANN003 cover these
        "    return 1\n"
    )
    found = _ruff(["--stdin-filename", "probe.py", "-"], stdin=src)
    assert sorted(d["location"]["row"] for d in found) == [1, 3, 8]
