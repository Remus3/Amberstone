"""S144-P-865 - ruff D213 (a multi-line docstring whose summary is on the first line) is pinned as an exact production census.

No test named D213. Measured 2026-11-13 with ``ruff --isolated --target-version py39 --select D213`` over every
tracked ``.py`` that is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and
the agent3 suite: 7302 findings in 1006 files (re-pinned at the s180 repo landing; s182 Comp Book merge: 7330 in 1009). It is a STABLE rule (no ``--preview`` needed), the inverse of
D212 (S144-P-842) and one message for all. Ruff anchors a finding on the whole docstring literal. Every site is the
FIRST statement of a module (907), a function (6040), an async function (23) or a class
(332), a string spanning more than one line whose text does not begin with a newline, so the summary sits on
the first line (the D212 style, the repo style); 7221 use plain triple quotes and 81 a raw ``r`` prefix.
907 findings sit at column 1 (module docstrings), 5966 at column 5 and 429 at column 9 (methods, nested
functions and nested classes). By directory: agents 1091, app 8, coach_integration 28, coaches 181, <root> 34, core 2094, dashboard 836, docs 15, game_reader 31, lcu 94, lib 76, mc 24, modes 6, modules 2, ops 536, oss 8, scripts 151, tft 280, tools 1750, vision_server 57. Eight frozen files carry 23 rows
(app/__init__.py 1, app/_game_lifecycle.py 5, app/_loop.py 2, core/game_snapshot.py 1, core/log_setup.py 2, lcu/lcu_client.py 3, ops/rc_dev_runtime.py 2, ops/rc_supervisor.py 7), both ops/loop byte-pinned files carry rows (slots.py 5, winmutex.py 2) and five packaging-owned
ops/launcher files carry 124 sites: counted, never edited, pinned by name.

The sites are counted, not rewritten, on purpose: moving the summary down one line is the opposite of the repo
style (D212), it changes the docstring text (``__doc__`` and any test or tool that quotes it) and the rewrite
touches 1006 files, frozen and byte-pinned ones among them. A NEW finding is a new docstring in a style the repo
does not use: either start the summary on the first line without a following multi-line break, or add a row here on
purpose.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_is_a_first_line_summary_docstring`` re-reads each finding's span against the parsed source and
  pins the owner kind, the quote prefix and the first-statement position, so a site cannot change shape under a count
  that happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``), so no ruff.toml ignore can hide a finding.

Re-pinned at the s197 true-audit landing to the merged tree: 7492 findings in 1032 files (counts quoted above are
earlier measurements; the pinned constants below are authoritative).
S144-R-250: ``scripts/rewind_scraper.py`` gained ``find_tracked_player`` (2 to 3) and the new
``scripts/repair_rewind_tracked_seat.py`` has 3: 7864 findings in 1044 files (the lane base measured 7860 in 1043).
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

from tests._prod_census import held as _held
from tests._repo_walk import REPO_ROOT, relative_posix

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("ruff") is None,
    reason="ruff is not importable by this interpreter",
)

_RULES = "D213"

# repo-relative file -> exact production finding count.
_CENSUS = {
    'agents/_minimap_bbox.py': 5,
    'agents/_supervisor_common.py': 21,
    'agents/_supervisor_ephemeral.py': 13,
    'agents/_supervisor_http.py': 28,
    'agents/agent0_gatekeeper/evaluator.py': 10,
    'agents/agent1_lead/scheduler.py': 18,
    'agents/agent2_backend/backfill_kda.py': 5,
    'agents/agent2_backend/db_migrate_kda.py': 4,
    'agents/agent2_backend/db_schema.py': 5,
    'agents/agent2_backend/file_ingest.py': 4,
    'agents/agent2_backend/game_ingest.py': 11,
    'agents/agent2_backend/migration_rewind.py': 1,
    'agents/agent2_backend/pipeline/orchestrator.py': 11,
    'agents/agent2_backend/win_reconcile.py': 5,
    'agents/agent2_backend/ws_server.py': 10,
    'agents/agent4_coach_mentor/advisory_sweeper.py': 4,
    'agents/agent4_coach_mentor/analyzer.py': 6,
    'agents/agent4_coach_mentor/cold_streak_detector.py': 6,
    'agents/agent4_coach_mentor/insight_detector.py': 6,
    'agents/agent4_coach_mentor/ui_applier.py': 5,
    'agents/agent7_context/input_parser.py': 11,
    'agents/agent7_context/ui_feedback.py': 5,
    'agents/agent7_context/warm_session.py': 14,
    'agents/daemon_slayer/__init__.py': 1,
    'agents/daemon_slayer/_ability_amp_overrides.py': 8,
    'agents/daemon_slayer/_ability_base_overrides.py': 4,
    'agents/daemon_slayer/_ability_overrides.py': 1,
    'agents/daemon_slayer/_ability_wiki_damage_registry.py': 5,
    'agents/daemon_slayer/_ability_wiki_form_damage.py': 2,
    'agents/daemon_slayer/_ad_axis_ability.py': 3,
    'agents/daemon_slayer/_ally_detonation_overrides.py': 7,
    'agents/daemon_slayer/_burst_off_axis.py': 5,
    'agents/daemon_slayer/_champion_ally_reach.py': 7,
    'agents/daemon_slayer/_champion_cc_mitigation_overrides.py': 3,
    'agents/daemon_slayer/_champion_spell_shield_overrides.py': 3,
    'agents/daemon_slayer/_crit_chance_overrides.py': 7,
    'agents/daemon_slayer/_crit_conversion_overrides.py': 4,
    'agents/daemon_slayer/_effects_data.py': 1,
    'agents/daemon_slayer/_effects_types.py': 8,
    'agents/daemon_slayer/_extra_shot_overrides.py': 4,
    'agents/daemon_slayer/_health_damage_coupling.py': 4,
    'agents/daemon_slayer/_hsp_amp.py': 2,
    'agents/daemon_slayer/_item_ability_haste.py': 3,
    'agents/daemon_slayer/_item_ally_grant.py': 6,
    'agents/daemon_slayer/_item_bonus_hp_amp.py': 2,
    'agents/daemon_slayer/_item_caster_hp_proc.py': 6,
    'agents/daemon_slayer/_item_general_dr.py': 2,
    'agents/daemon_slayer/_item_health_stack.py': 5,
    'agents/daemon_slayer/_item_lowhp_magic_crit.py': 2,
    'agents/daemon_slayer/_item_mana_health.py': 2,
    'agents/daemon_slayer/_item_omnivamp.py': 2,
    'agents/daemon_slayer/_item_proc_heal.py': 3,
    'agents/daemon_slayer/_item_resist_grants.py': 9,
    'agents/daemon_slayer/_item_revive.py': 2,
    'agents/daemon_slayer/_item_spell_shield_overrides.py': 2,
    'agents/daemon_slayer/_item_survival_window.py': 2,
    'agents/daemon_slayer/_item_tenacity.py': 2,
    'agents/daemon_slayer/_item_variants.py': 1,
    'agents/daemon_slayer/_kit_penetration.py': 6,
    'agents/daemon_slayer/_lifeline_target_shield.py': 5,
    'agents/daemon_slayer/_log_names.py': 1,
    'agents/daemon_slayer/_mana_damage_coupling.py': 4,
    'agents/daemon_slayer/_melee_ranged.py': 2,
    'agents/daemon_slayer/_passive_ally_grant_overrides.py': 5,
    'agents/daemon_slayer/_passive_as_lock_overrides.py': 4,
    'agents/daemon_slayer/_passive_as_overrides.py': 6,
    'agents/daemon_slayer/_passive_damage_overrides.py': 12,
    'agents/daemon_slayer/_passive_flat_mitigation_overrides.py': 4,
    'agents/daemon_slayer/_passive_heal_overrides.py': 3,
    'agents/daemon_slayer/_passive_health_overrides.py': 5,
    'agents/daemon_slayer/_passive_mitigation_overrides.py': 5,
    'agents/daemon_slayer/_passive_reflect_overrides.py': 6,
    'agents/daemon_slayer/_passive_resist_overrides.py': 4,
    'agents/daemon_slayer/_passive_revive_overrides.py': 6,
    'agents/daemon_slayer/_passive_shield_overrides.py': 3,
    'agents/daemon_slayer/_passive_survival_window_overrides.py': 3,
    'agents/daemon_slayer/_per_spell_cc.py': 6,
    'agents/daemon_slayer/_rank_mage.py': 4,
    'agents/daemon_slayer/_registries.py': 11,
    'agents/daemon_slayer/_resist_damage_coupling.py': 4,
    'agents/daemon_slayer/_rune_flat_mitigation.py': 6,
    'agents/daemon_slayer/_rune_health_grants.py': 11,
    'agents/daemon_slayer/_rune_hsp_amp.py': 2,
    'agents/daemon_slayer/_rune_offense_grants.py': 13,
    'agents/daemon_slayer/_rune_resist_grants.py': 9,
    'agents/daemon_slayer/_rune_self_heal.py': 6,
    'agents/daemon_slayer/_rune_shield_grants.py': 11,
    'agents/daemon_slayer/_scaling_hsp.py': 4,
    'agents/daemon_slayer/_target_vulnerability_overrides.py': 3,
    'agents/daemon_slayer/abilities.py': 28,
    'agents/daemon_slayer/ability_dps.py': 20,
    'agents/daemon_slayer/ability_hps.py': 11,
    'agents/daemon_slayer/allyamp.py': 6,
    'agents/daemon_slayer/antitank.py': 12,
    'agents/daemon_slayer/augment_formula_eval.py': 10,
    'agents/daemon_slayer/augments.py': 6,
    'agents/daemon_slayer/beam.py': 3,
    'agents/daemon_slayer/boot_utility.py': 6,
    'agents/daemon_slayer/burst.py': 14,
    'agents/daemon_slayer/cast_propensity.py': 5,
    'agents/daemon_slayer/cc_conditional.py': 11,
    'agents/daemon_slayer/cc_output.py': 6,
    'agents/daemon_slayer/cc_pairing.py': 8,
    'agents/daemon_slayer/cc_pressure.py': 7,
    'agents/daemon_slayer/cli.py': 1,
    'agents/daemon_slayer/combo.py': 10,
    'agents/daemon_slayer/data_loader.py': 18,
    'agents/daemon_slayer/dps.py': 13,
    'agents/daemon_slayer/dps_sweep.py': 6,
    'agents/daemon_slayer/dsp_live_consumers.py': 8,
    'agents/daemon_slayer/effects.py': 25,
    'agents/daemon_slayer/ehp.py': 25,
    'agents/daemon_slayer/enemy_runes.py': 15,
    'agents/daemon_slayer/engine.py': 7,
    'agents/daemon_slayer/extendedduel.py': 6,
    'agents/daemon_slayer/fight_report.py': 8,
    'agents/daemon_slayer/focus_board.py': 11,
    'agents/daemon_slayer/geometry.py': 9,
    'agents/daemon_slayer/hps.py': 8,
    'agents/daemon_slayer/hybrid.py': 11,
    'agents/daemon_slayer/kit_axis_credit.py': 2,
    'agents/daemon_slayer/kit_conversion.py': 5,
    'agents/daemon_slayer/mana_sim.py': 13,
    'agents/daemon_slayer/matchup.py': 7,
    'agents/daemon_slayer/missile.py': 6,
    'agents/daemon_slayer/mobility.py': 7,
    'agents/daemon_slayer/mode_variants.py': 6,
    'agents/daemon_slayer/modifier_blocks.py': 3,
    'agents/daemon_slayer/objdamage.py': 6,
    'agents/daemon_slayer/onhit_dps.py': 5,
    'agents/daemon_slayer/rank.py': 15,
    'agents/daemon_slayer/recharge_ledger.py': 4,
    'agents/daemon_slayer/rune_procs.py': 11,
    'agents/daemon_slayer/scaling.py': 6,
    'agents/daemon_slayer/scenario_matrix.py': 11,
    'agents/daemon_slayer/self_shred.py': 12,
    'agents/daemon_slayer/server.py': 58,
    'agents/daemon_slayer/spike_markers.py': 8,
    'agents/daemon_slayer/stats.py': 5,
    'agents/daemon_slayer/summoners.py': 9,
    'agents/daemon_slayer/survivability_credit.py': 5,
    'agents/daemon_slayer/sustain.py': 7,
    'agents/daemon_slayer/threatrange.py': 6,
    'agents/daemon_slayer/ult_rates.py': 5,
    'agents/daemon_slayer/waveclear.py': 6,
    'agents/daemon_slayer/zonecontrol.py': 6,
    'agents/supervisor.py': 11,
    'app/__init__.py': 1,
    'app/_game_lifecycle.py': 5,
    'app/_loop.py': 2,
    'coach_integration/_coach.py': 5,
    'coach_integration/_profiles.py': 1,
    'coach_integration/_sr_prompt.py': 3,
    'coach_integration/archetype_dispatch.py': 11,
    'coach_integration/enemy_stats.py': 12,
    'coaches/_adaptation_common.py': 2,
    'coaches/_arena_item_advisor.py': 16,
    'coaches/_base_coach.py': 14,
    'coaches/_live_client_fields.py': 2,
    'coaches/adaptation_hint.py': 1,
    'coaches/adaptation_hint_aggregates.py': 10,
    'coaches/adaptation_hint_champion.py': 8,
    'coaches/adaptation_hint_cli.py': 2,
    'coaches/adaptation_hint_digest.py': 3,
    'coaches/adaptation_hint_session.py': 5,
    'coaches/adaptation_hint_temporal.py': 11,
    'coaches/aram_coach.py': 14,
    'coaches/aram_team_analyzer.py': 1,
    'coaches/arena_coach.py': 10,
    'coaches/brawl_coach.py': 3,
    'coaches/champ_pool_recommender.py': 11,
    'coaches/champ_select_coach.py': 12,
    'coaches/experimental_builder.py': 14,
    'coaches/feedback.py': 3,
    'coaches/loadout_resolver.py': 14,
    'coaches/replay_coach.py': 7,
    'coaches/rune_pages.py': 6,
    'coaches/sr_coach.py': 1,
    'coaches/sr_draft_profile.py': 13,
    'coaches/sr_user_builds.py': 14,
    'coaches/tft_coach.py': 3,
    'coaches/voice_coach.py': 1,
    'conftest.py': 1,
    'core/aftergame_summary.py': 8,
    'core/anthropic_client.py': 3,
    'core/anthropic_key.py': 3,
    'core/anvil_shadow.py': 10,
    'core/aram_action_rule.py': 3,
    'core/aram_balance_context.py': 15,
    'core/aram_coach_shadow.py': 8,
    'core/aram_comp_verdict.py': 10,
    'core/aram_deterministic_coach.py': 13,
    'core/aram_fight_risk.py': 6,
    'core/aram_item_interaction.py': 13,
    'core/aram_item_interaction_context.py': 9,
    'core/aram_tenacity_context.py': 15,
    'core/archetype_mismatch.py': 16,
    'core/archetype_picks.py': 22,
    'core/arena_action_rule.py': 3,
    'core/arena_augment_playline.py': 6,
    'core/arena_coach_shadow.py': 9,
    'core/arena_deterministic_coach.py': 10,
    'core/arena_target_rule.py': 2,
    'core/augment_external_source.py': 18,
    'core/augment_recommender.py': 10,
    'core/augment_shadow.py': 9,
    'core/auto_accept_pref.py': 4,
    'core/base_worker.py': 8,
    'core/benchmarks.py': 8,
    'core/branch_review.py': 10,
    'core/build_order.py': 7,
    'core/build_order_precompute.py': 24,
    'core/build_order_variants.py': 11,
    'core/build_planner/__init__.py': 1,
    'core/build_planner/champ_kit_data.py': 13,
    'core/build_planner/coherence.py': 6,
    'core/build_planner/fed_threat.py': 9,
    'core/build_planner/kit_synergy.py': 16,
    'core/build_planner/planner.py': 10,
    'core/build_planner/relax.py': 7,
    'core/build_planner/replan.py': 18,
    'core/build_planner/scoring.py': 15,
    'core/build_planner/situational.py': 11,
    'core/build_planner_legality.py': 5,
    'core/carry_benchmarks.py': 9,
    'core/carry_share.py': 4,
    'core/cc_blended_ehp_context.py': 3,
    'core/cc_conditional_impact_context.py': 3,
    'core/cc_threat.py': 4,
    'core/champ_select_advisor_deterministic.py': 9,
    'core/champ_select_shadow.py': 4,
    'core/champion_fallback.py': 9,
    'core/champion_info_overrides.py': 3,
    'core/champion_movespeed.py': 9,
    'core/claude_project.py': 3,
    'core/coach_choices.py': 7,
    'core/coach_output.py': 4,
    'core/coach_registry.py': 1,
    'core/coach_trace.py': 9,
    'core/coaching_data_lock.py': 7,
    'core/coaching_payload.py': 6,
    'core/coaching_timestamps.py': 2,
    'core/cohort_baseline.py': 7,
    'core/comp_coverage.py': 7,
    'core/config_validator.py': 6,
    'core/corpus_hygiene.py': 6,
    'core/cost_tracker.py': 17,
    'core/daemon_slayer_client.py': 46,
    'core/daemon_slayer_resolver.py': 10,
    'core/damage_mix.py': 8,
    'core/dashboard_origin.py': 1,
    'core/data_retention.py': 10,
    'core/death_patterns_loader.py': 8,
    'core/death_recap.py': 9,
    'core/decision_detector.py': 34,
    'core/defensive_picks.py': 11,
    'core/det_coach_shadow.py': 3,
    'core/disk_guard.py': 8,
    'core/distribution.py': 2,
    'core/district_fusion.py': 12,
    'core/draft_elo.py': 10,
    'core/draft_elo_db.py': 8,
    'core/draft_meta_freshness.py': 4,
    'core/draft_score.py': 11,
    'core/ds_antitank_hint.py': 2,
    'core/ds_archetype_hp_pct.py': 2,
    'core/ds_burst_target.py': 2,
    'core/ds_calibration.py': 9,
    'core/ds_calibration_agreement.py': 6,
    'core/ds_capability_gap.py': 10,
    'core/ds_champion_fight_length.py': 3,
    'core/ds_coach_shadow.py': 4,
    'core/ds_onhit_ap_roster.py': 5,
    'core/ds_patch_resolver.py': 5,
    'core/ds_scaling_hint.py': 4,
    'core/ds_snapshot_cache.py': 2,
    'core/ds_support_route_overrides.py': 4,
    'core/duration_winrate.py': 4,
    'core/edge_watcher.py': 4,
    'core/enemy_aware_stats.py': 12,
    'core/enemy_cc_threat_context.py': 4,
    'core/event_callouts.py': 26,
    'core/event_patterns.py': 14,
    'core/external_sources.py': 3,
    'core/failed_load_gate.py': 3,
    'core/feature_policy.py': 3,
    'core/focus_board_live.py': 15,
    'core/game_host.py': 2,
    'core/game_snapshot.py': 1,
    'core/game_window.py': 10,
    'core/heal_threat.py': 9,
    'core/highlight_reel.py': 6,
    'core/hot_reload.py': 10,
    'core/http_head_deadline.py': 3,
    'core/http_host_gate.py': 12,
    'core/hud_settings.py': 7,
    'core/hz_build_shadow.py': 6,
    'core/hz_choice_shadow.py': 6,
    'core/item_wpa.py': 10,
    'core/laning_cv_overrides.py': 7,
    'core/laning_scenario_precompute.py': 29,
    'core/laning_verdicts.py': 11,
    'core/lcu_events.py': 9,
    'core/lcu_mastery.py': 6,
    'core/lcu_pool.py': 14,
    'core/lcu_ranked.py': 7,
    'core/lead_projection.py': 19,
    'core/league_settings.py': 8,
    'core/live_benchmark_band.py': 8,
    'core/live_benchmark_band_shadow.py': 3,
    'core/live_event_deriver.py': 1,
    'core/live_event_hub.py': 2,
    'core/live_game_gate.py': 4,
    'core/live_item_tape.py': 11,
    'core/live_item_tape_store.py': 12,
    'core/live_metrics.py': 10,
    'core/live_session_recorder.py': 5,
    'core/liveclient_cache.py': 14,
    'core/liveclient_coerce.py': 1,
    'core/log_retention.py': 9,
    'core/log_rotation.py': 13,
    'core/log_scrub.py': 7,
    'core/log_setup.py': 2,
    'core/loopback_http.py': 5,
    'core/macro_context.py': 9,
    'core/macro_decision_tree.py': 11,
    'core/macro_response.py': 7,
    'core/macro_response_shadow.py': 6,
    'core/match_db.py': 11,
    'core/match_metrics.py': 11,
    'core/math_core.py': 10,
    'core/mayhem_augment_source.py': 9,
    'core/mayhem_detect.py': 3,
    'core/measured_enemy_stats.py': 1,
    'core/meta_crawl.py': 9,
    'core/metric_streamer.py': 5,
    'core/metrics_cache.py': 11,
    'core/mia_reachability.py': 5,
    'core/minimap_blob_detect.py': 15,
    'core/minimap_districts.py': 14,
    'core/minimap_geometry.py': 3,
    'core/minimap_identity.py': 9,
    'core/minimap_presence.py': 7,
    'core/mode_capabilities.py': 5,
    'core/moment_marks.py': 10,
    'core/next_buy_fallback.py': 9,
    'core/obj_participation.py': 4,
    'core/objective_playbook.py': 8,
    'core/objective_playbook_shadow.py': 6,
    'core/obs_frame_source.py': 10,
    'core/obs_publisher.py': 18,
    'core/obs_recorder.py': 10,
    'core/op_score_curve.py': 7,
    'core/op_score_shape.py': 4,
    'core/opening_tendency.py': 9,
    'core/operator_identity.py': 7,
    'core/operator_notify.py': 6,
    'core/operator_rows.py': 4,  # S144-R-246: new file
    'core/ops_panels.py': 11,
    'core/patch_impact.py': 7,
    'core/perf_curve.py': 7,
    'core/personal_build_wr.py': 6,
    'core/pgr_event_report.py': 5,
    'core/pickban_targets.py': 6,
    'core/player_gpi.py': 12,
    'core/playstyle_labels.py': 6,
    'core/polled_json.py': 8,
    'core/port_handoff.py': 7,
    'core/ports.py': 3,
    'core/post_game_rubric.py': 9,
    'core/post_game_score.py': 17,
    'core/precomputed_anvil_advisor.py': 5,
    'core/precomputed_build_coach.py': 9,
    'core/precomputed_laning_coach.py': 19,
    'core/precomputed_replay_narrative.py': 10,
    'core/pro_match_index.py': 6,
    'core/prom_metrics.py': 3,
    'core/prompt_sanitize.py': 5,
    'core/provider_cascade.py': 5,
    'core/queue_modes.py': 4,
    'core/rank_tier_bench.py': 14,
    'core/rank_tier_source.py': 16,
    'core/ranked_seasons.py': 2,
    'core/raw_documents.py': 6,
    'core/recycle_bin.py': 5,
    'core/relay_age.py': 3,
    'core/replay_analysis.py': 8,
    'core/replay_camera.py': 17,
    'core/replay_history.py': 9,
    'core/replay_narrative_shadow.py': 4,
    'core/replay_roster.py': 8,
    'core/replay_seek.py': 10,
    'core/resolved_wr.py': 5,
    'core/resource_manager.py': 3,
    'core/riot_api.py': 30,
    'core/riot_api_cache.py': 13,
    'core/riot_retry.py': 2,
    'core/rofl_archive.py': 31,
    'core/rofl_stats_backfill.py': 10,
    'core/role_bracket_bench.py': 7,
    'core/rune_wpa.py': 10,
    'core/runtime_paths.py': 4,
    'core/safe_coach_output.py': 2,
    'core/screen_grab.py': 5,
    'core/self_cast_log.py': 16,
    'core/session_hygiene.py': 11,
    'core/sgp_client.py': 9,
    'core/shaper.py': 2,
    'core/skill_point_tracker.py': 12,
    'core/skill_wpa.py': 7,
    'core/skins.py': 4,
    'core/smoothed_rates.py': 4,
    'core/smoothed_rates_101qq.py': 25,
    'core/snowball_elasticity.py': 8,
    'core/sr_aram_worker.py': 3,
    'core/sr_schedule.py': 4,
    'core/summoner_spell_wpa.py': 9,
    'core/synergy_external_source.py': 13,
    'core/tft_stage_gate.py': 7,
    'core/tft_worker.py': 5,
    'core/theme.py': 1,
    'core/tls_policy.py': 3,
    'core/version.py': 3,
    'core/vision_atlas_precompute.py': 17,
    'core/vision_fusion.py': 6,
    'core/vision_profiles.py': 23,
    'core/vision_region_atlas.py': 4,
    'core/vision_routing.py': 12,
    'core/vision_server_argv.py': 2,
    'core/vision_template_match.py': 15,
    'core/vision_tesseract.py': 20,
    'core/vision_token.py': 4,
    'core/vision_tracker.py': 5,
    'core/vod_alignment.py': 3,
    'core/vod_retention.py': 9,
    'core/ward_cue.py': 3,
    'core/ward_events.py': 9,
    'core/ward_producer.py': 11,
    'core/zoi_capability.py': 5,
    'core/zoi_field.py': 6,
    'core/zoi_influence.py': 11,
    'dashboard/__init__.py': 1,
    'dashboard/_adaptation_latch.py': 5,
    'dashboard/_arm_confirm.py': 9,
    'dashboard/_champ_select.py': 2,
    'dashboard/_champ_select_deterministic.py': 7,
    'dashboard/_context.py': 6,
    'dashboard/_cs_retention.py': 3,
    'dashboard/_deterministic_coaching.py': 42,
    'dashboard/_diagnostics.py': 2,
    'dashboard/_dispatch.py': 4,
    'dashboard/_errors.py': 6,
    'dashboard/_get_caps.py': 1,
    'dashboard/_handler.py': 11,
    'dashboard/_idempotency.py': 11,
    'dashboard/_json_flags.py': 3,
    'dashboard/_lcu_inprocess.py': 10,
    'dashboard/_liveclient.py': 12,
    'dashboard/_matchers.py': 1,
    'dashboard/_party_mains.py': 10,
    'dashboard/_phase3_local.py': 1,
    'dashboard/_screen_read.py': 7,
    'dashboard/_state_builder.py': 18,
    'dashboard/_static.py': 5,
    'dashboard/_vision_watchdog.py': 8,
    'dashboard/_wave_timing.py': 4,
    'dashboard/_writers.py': 5,
    'dashboard/api_schema.py': 3,
    'dashboard/builders.py': 8,
    'dashboard/builders_home.py': 13,
    'dashboard/builders_last_match.py': 11,
    'dashboard/builders_lcu_enrich.py': 11,
    'dashboard/routes_adaptive_summoners.py': 11,
    'dashboard/routes_aram_balance.py': 3,
    'dashboard/routes_archetype.py': 7,
    'dashboard/routes_auto_accept.py': 1,
    'dashboard/routes_ban_suggest.py': 4,
    'dashboard/routes_ban_suggestions.py': 6,
    'dashboard/routes_bench_rank_tier.py': 6,
    'dashboard/routes_bench_role_bracket.py': 3,
    'dashboard/routes_build_plan.py': 15,
    'dashboard/routes_cc_blended_ehp_threat.py': 10,
    'dashboard/routes_cc_conditional_pressure.py': 9,
    'dashboard/routes_cc_pairing.py': 5,
    'dashboard/routes_champ_benchmarks.py': 5,
    'dashboard/routes_champions.py': 2,
    'dashboard/routes_coach.py': 6,
    'dashboard/routes_coach_choice.py': 3,
    'dashboard/routes_damage_mix.py': 4,
    'dashboard/routes_diag.py': 8,
    'dashboard/routes_dictionary.py': 8,
    'dashboard/routes_draft_elo.py': 3,
    'dashboard/routes_draft_score.py': 9,
    'dashboard/routes_ds_combo.py': 7,
    'dashboard/routes_ds_knobs.py': 11,
    'dashboard/routes_ds_matchup.py': 6,
    'dashboard/routes_ds_profile.py': 13,
    'dashboard/routes_ds_relscore.py': 13,
    'dashboard/routes_ds_shape.py': 3,
    'dashboard/routes_ds_skill_order.py': 14,
    'dashboard/routes_ds_statcheck.py': 10,
    'dashboard/routes_ds_sweep.py': 15,
    'dashboard/routes_duo_synergy.py': 15,
    'dashboard/routes_duration_winrate.py': 3,
    'dashboard/routes_events.py': 4,
    'dashboard/routes_history.py': 5,
    'dashboard/routes_item_wpa.py': 6,
    'dashboard/routes_last_match.py': 12,
    'dashboard/routes_loadout.py': 11,
    'dashboard/routes_lobby_aux.py': 17,
    'dashboard/routes_loop_control.py': 14,
    'dashboard/routes_loop_monitor.py': 11,
    'dashboard/routes_loop_status.py': 14,
    'dashboard/routes_metrics.py': 3,
    'dashboard/routes_moon_sync.py': 11,
    'dashboard/routes_op_score.py': 3,
    'dashboard/routes_ops_panels.py': 2,
    'dashboard/routes_patch_impact.py': 3,
    'dashboard/routes_peel_priority.py': 8,
    'dashboard/routes_perf_curve.py': 3,
    'dashboard/routes_personal_build.py': 1,
    'dashboard/routes_personal_context.py': 3,
    'dashboard/routes_personal_vs.py': 8,
    'dashboard/routes_pickban.py': 34,
    'dashboard/routes_player_profile.py': 2,
    'dashboard/routes_player_snapshot.py': 3,
    'dashboard/routes_playstyle_labels.py': 2,
    'dashboard/routes_post_game_rubric.py': 8,
    'dashboard/routes_post_game_wpa.py': 7,
    'dashboard/routes_recordings.py': 7,
    'dashboard/routes_replay_events.py': 15,
    'dashboard/routes_rune_wpa.py': 6,
    'dashboard/routes_scouting.py': 10,
    'dashboard/routes_session_hygiene.py': 3,
    'dashboard/routes_skill_wpa.py': 6,
    'dashboard/routes_skins.py': 1,
    'dashboard/routes_snowball_elasticity.py': 2,
    'dashboard/routes_spike_curve.py': 14,
    'dashboard/routes_spike_markers.py': 8,
    'dashboard/routes_sr_draft.py': 5,
    'dashboard/routes_sr_user_builds.py': 4,
    'dashboard/routes_state.py': 21,
    'dashboard/routes_static.py': 2,
    'dashboard/routes_summspell_wpa.py': 6,
    'dashboard/routes_team_context.py': 21,
    'dashboard/routes_tft.py': 22,
    'dashboard/routes_tft_scouting.py': 1,
    'dashboard/routes_vision_calibrator.py': 19,
    'dashboard/routes_ward_heat.py': 3,
    'dashboard/server.py': 17,
    'dashboard/view_router_state.py': 7,
    'docs/_overlap/tally_overlap.py': 1,
    'docs/_rescore/aggregation_sweep.py': 3,
    'docs/_rescore/band_recompute.py': 3,
    'docs/_rescore/tally.py': 2,
    'docs/_rsc_score/calibrate.py': 2,
    'docs/_rsc_score/calibrate_rep.py': 1,
    'docs/_rsc_score/tally_ab.py': 2,
    'docs/_rsc_score/tally_cal.py': 1,
    'game_reader/__init__.py': 2,
    'game_reader/mode_router.py': 5,
    'game_reader/poller.py': 11,
    'game_reader/snapshot_normalizer.py': 20,
    'item_advisor.py': 6,
    'lcu/__init__.py': 1,
    'lcu/champ_select_shape.py': 13,
    'lcu/draft_log.py': 8,
    'lcu/lcu_client.py': 3,
    'lcu/lcu_postgame_collector.py': 25,
    'lcu/lcu_pregame.py': 12,
    'lcu/lcu_rune_writer.py': 19,
    'lcu/local_cell.py': 1,
    'lcu/lockfile_notice.py': 4,
    'lcu/snapshot_shape.py': 8,
    'lib/ddragon/fetch.py': 3,
    'lib/game_data/__init__.py': 1,
    'lib/game_data/build.py': 3,
    'lib/game_data/fetch.py': 2,
    'lib/game_data/lua_text.py': 6,
    'lib/game_data/replay.py': 1,
    'lib/game_data/sources.py': 4,
    'lib/http/__init__.py': 1,
    'lib/http/client.py': 15,
    'lib/icons/__init__.py': 1,
    'lib/icons/downloader.py': 5,
    'lib/ingest_receipt.py': 2,
    'lib/modes.py': 2,
    'lib/rewind_live_writer.py': 14,
    'lib/scrapers/__init__.py': 1,
    'lib/scrapers/_base.py': 5,
    'lib/scrapers/site_b.py': 2,
    'lib/scrapers/site_d.py': 2,
    'lib/wiki_consent.py': 6,
    'mc/__init__.py': 1,
    'mc/auth.py': 2,
    'mc/handler.py': 9,
    'mc/routes.py': 1,
    'mc/server.py': 11,
    'mission_control.py': 1,
    'modes/shared_vision.py': 6,
    'modules/cache_engine.py': 3,
    'moon_vision_server.py': 1,
    'ops/audit/boot_utility_preview_diff.py': 1,
    'ops/audit/ds_latency_probe.py': 1,
    'ops/audit/ds_perm_swarm/__init__.py': 1,
    'ops/audit/ds_perm_swarm/build_aram_archetype_override.py': 2,
    'ops/audit/ds_perm_swarm/build_kit_axis_item_credit.py': 4,
    'ops/audit/ds_perm_swarm/build_marksman_offclass_exempt.py': 2,
    'ops/audit/ds_perm_swarm/build_survivability_item_credit.py': 1,
    'ops/audit/ds_perm_swarm/build_survivability_item_credit_enchanter.py': 1,
    'ops/audit/ds_perm_swarm/build_survivability_item_credit_tank.py': 1,
    'ops/audit/ds_perm_swarm/consolidate.py': 2,
    'ops/audit/ds_perm_swarm/credit_table_check.py': 5,
    'ops/audit/ds_perm_swarm/cross_eval_loader.py': 1,
    'ops/audit/ds_perm_swarm/dsp10_pass2_verify.py': 3,
    'ops/audit/ds_perm_swarm/dsv5_lean_probe.py': 1,
    'ops/audit/ds_perm_swarm/live_flip_eyeball.py': 1,
    'ops/audit/ds_perm_swarm/perm_score.py': 2,
    'ops/audit/ds_perm_swarm/rf4_verify.py': 3,
    'ops/audit/ds_perm_swarm/run_consolidate.py': 2,
    'ops/audit/ds_perm_swarm/run_harness.py': 1,
    'ops/audit/ds_perm_swarm/win_anchor.py': 1,
    'ops/audit/item_ah_drift_check.py': 3,
    'ops/audit/item_pen_drift_check.py': 6,
    'ops/audit/item_prose_drift_check.py': 4,
    'ops/audit/lolmath_ds_sweep/g2_remeasure_probe.py': 1,
    'ops/audit/lolmath_ds_sweep/g5_live_rank_probe.py': 1,
    'ops/audit/lolmath_ds_sweep/g5_pool_probe.py': 1,
    'ops/audit/lolmath_ds_sweep/g7_comp_harness.py': 3,
    'ops/audit/opponent_prior_gonogo.py': 1,
    'ops/audit/p0_inventory.py': 1,
    'ops/audit/p2w5_sweep_sliceA.py': 1,
    'ops/audit/p2w5h2_partition.py': 1,
    'ops/audit/p3c23_token_equiv.py': 1,
    'ops/audit/p3c24_b1b_sweep.py': 1,
    'ops/audit/p3c24_token_equiv.py': 1,
    'ops/audit/p6g4_regen.py': 3,
    'ops/audit/p7_arena_boots_regen.py': 4,
    'ops/launcher/__init__.py': 1,
    'ops/launcher/first_run.py': 30,
    'ops/launcher/service_host.py': 37,
    'ops/launcher/update_cycle.py': 24,
    'ops/launcher/updater.py': 36,
    'ops/loop/adjudicator.py': 12,
    'ops/loop/claude_stub.py': 1,
    'ops/loop/done_sentinel.py': 1,
    'ops/loop/drain_waves_2_3.py': 10,
    'ops/loop/executor.py': 35,
    'ops/loop/fleet_route.py': 15,
    'ops/loop/headless_env.py': 5,
    'ops/loop/inbox_tick.py': 17,
    'ops/loop/intents.py': 11,
    'ops/loop/interrupt.py': 8,
    'ops/loop/lane_backoff.py': 8,
    'ops/loop/lane_launcher.py': 12,
    'ops/loop/lane_model_log.py': 6,
    'ops/loop/lane_progress.py': 4,
    'ops/loop/lane_run_ledger.py': 16,
    'ops/loop/lane_status_landdue.py': 3,
    'ops/loop/lane_sync.py': 3,
    'ops/loop/lanes.py': 19,
    'ops/loop/loop_controller.py': 33,
    'ops/loop/proc_tree.py': 7,
    'ops/loop/queue_loop.py': 28,
    'ops/loop/repo_review.py': 9,
    'ops/loop/scratch_root.py': 1,
    'ops/loop/slots.py': 5,
    'ops/loop/steer.py': 8,
    'ops/loop/subagent_cli.py': 1,
    'ops/loop/usage_cause.py': 7,
    'ops/loop/winmutex.py': 2,
    'ops/migrate/e_move_helpers.py': 5,
    'ops/phase3_file_audit.py': 6,
    'ops/phase3_setup.py': 3,
    'ops/rc_dev_runtime.py': 2,
    'ops/rc_incident_log.py': 10,
    'ops/rc_self_monitor.py': 3,
    'ops/rc_state_validator.py': 8,
    'ops/rc_supervisor.py': 7,
    'ops/rc_transactional_deploy.py': 16,
    'oss/win32_atomic_io/src/win32_atomic_io/__init__.py': 1,
    'oss/win32_atomic_io/src/win32_atomic_io/_atomic.py': 7,
    'performance_tracker.py': 21,
    'role_profiles.py': 2,
    'scripts/audit_api_surface.py': 3,
    'scripts/audit_ddragon_items.py': 3,
    'scripts/build_carry_benchmarks.py': 1,
    'scripts/build_champ_kda.py': 1,
    'scripts/build_champion_benchmarks.py': 2,
    'scripts/build_spell_cast_rates.py': 2,
    'scripts/cache_ddragon_assets.py': 5,
    'scripts/champion_drift_alerts.py': 5,
    'scripts/data_commit_prefix.py': 1,
    'scripts/data_pipeline.py': 8,
    'scripts/db_size_monitor.py': 2,
    'scripts/discover_champion_codes.py': 7,
    'scripts/download_aram_icons.py': 1,
    'scripts/fetch_cdragon_pbe.py': 1,
    'scripts/fetch_cdragon_tft.py': 9,
    'scripts/fetch_tft_icons.py': 4,
    'scripts/install_hooks.py': 1,
    'scripts/merge_refresh_builds.py': 4,
    'scripts/patch_champion.py': 4,
    'scripts/postmortem_analyze.py': 6,
    'scripts/precommit_msg_check.py': 1,
    'scripts/precommit_pycompile.py': 3,
    'scripts/probe_missing_codes.py': 3,
    'scripts/prune_synthetic_matches.py': 3,
    'scripts/repair_match_db_column_types.py': 1,
    'scripts/repair_rewind_tracked_seat.py': 3,
    'scripts/repair_tft_match_rows.py': 14,
    'scripts/retrofill_match_metrics.py': 9,
    'scripts/rewind_catchup.py': 21,
    'scripts/rewind_dedup_children.py': 6,
    'scripts/rewind_scraper.py': 3,
    'scripts/rewind_timeline_backfill.py': 4,
    'scripts/team_planner_sync.py': 7,
    'scripts/tft_patch_delta.py': 12,
    'scripts/validate_build_data.py': 2,
    'scripts/wakeup_prune.py': 10,
    'tft/assets/__init__.py': 1,
    'tft/assets/icon_cache.py': 6,
    'tft/compbook_files.py': 1,
    'tft/cv/__init__.py': 1,
    'tft/cv/layout.py': 1,
    'tft/cv/ocr_fields.py': 20,
    'tft/cv/profile.py': 7,
    'tft/engine/__init__.py': 1,
    'tft/engine/compare.py': 2,
    'tft/engine/compbook.py': 6,
    'tft/engine/comps.py': 5,
    'tft/engine/milestones.py': 8,
    'tft/engine/recommend.py': 6,
    'tft/engine/solver.py': 4,
    'tft/local_player.py': 9,
    'tft/placement_aggregator.py': 2,
    'tft/rounds/__init__.py': 1,
    'tft/rounds/accuracy.py': 5,
    'tft/rounds/ground_truth.py': 12,
    'tft/rounds/schema.py': 1,
    'tft/rounds/store.py': 22,
    'tft/setdata_cache.py': 3,
    'tft/setdata_infer.py': 5,
    'tft/sources/__init__.py': 1,
    'tft/sources/eog_file.py': 11,
    'tft/sources/tft_log.py': 10,
    'tft/tft_coach_engine.py': 15,
    'tft/tft_data.py': 5,
    'tft/tft_final_board.py': 12,
    'tft/tft_live_analysis.py': 17,
    'tft/tft_ocr_reader.py': 8,
    'tft/tft_placement.py': 15,
    'tft/tft_prompt.py': 4,
    'tft/tft_roll_odds.py': 5,
    'tft/tft_scouting.py': 17,
    'tft/tft_set.py': 11,
    'tft/tft_standalone.py': 26,
    'tft/tft_state_reader.py': 10,
    'tft/tft_vision_reader.py': 7,
    'tools/_perseus_rpc.py': 2,
    'tools/anvil_shadow_probe.py': 4,
    'tools/aram_item_interaction_precompute.py': 5,
    'tools/aram_raw_replay.py': 1,
    'tools/aram_shadow_report.py': 15,
    'tools/arena_shadow_report.py': 13,
    'tools/ascii_escape_py.py': 2,
    'tools/ascii_rule.py': 7,
    'tools/atlas_fonts.py': 5,
    'tools/backfill_home_items_from_rewind.py': 7,
    'tools/backfill_match_ingest_misattribution.py': 11,
    'tools/backup_irreplaceable.py': 10,
    'tools/bootstrap_env_check.py': 1,
    'tools/bot_merge_check.py': 4,
    'tools/build_amberstone_app_mock.py': 3,
    'tools/build_cohort_baseline.py': 2,
    'tools/build_icons.py': 1,
    'tools/build_installer.py': 2,
    'tools/build_installer_license.py': 10,
    'tools/build_order_coverage.py': 5,
    'tools/build_portable.py': 19,
    'tools/build_python_embed.py': 3,
    'tools/build_rank_baselines.py': 3,
    'tools/build_shell.py': 1,
    'tools/build_third_party_notices.py': 2,
    'tools/bytecode_hygiene.py': 4,
    'tools/capture_amberstone_demo_shots.py': 1,
    'tools/caveman_default.py': 1,
    'tools/census_pins_for.py': 2,
    'tools/champ_select_shadow_report.py': 19,
    'tools/champion_loadout_align.py': 7,
    'tools/champion_loadout_autogen.py': 12,
    'tools/champion_loadout_cleanup_pollution_item213.py': 6,
    'tools/champion_loadout_collapse_to_paths.py': 9,
    'tools/champion_loadout_invariants.py': 7,
    'tools/champion_loadout_sweep_item_s8.py': 3,
    'tools/champion_loadout_validate_meta.py': 4,
    'tools/ci_impact_selector.py': 4,
    'tools/ci_watchdog.py': 17,
    'tools/citation_audit.py': 7,
    'tools/claude_quota_watch.py': 1,
    'tools/compare_101qq_vs_ddragon.py': 5,
    'tools/console_flash_attribute.py': 4,
    'tools/console_flash_control.py': 3,
    'tools/console_flash_detector.py': 2,
    'tools/cost_health_watchdog.py': 10,
    'tools/credential_history_scan.py': 11,
    'tools/credential_patterns.py': 6,
    'tools/daemon_slayer_abilities_extract.py': 15,
    'tools/daemon_slayer_build_orders_generate.py': 7,
    'tools/daemon_slayer_cdragon_ratio_extract.py': 19,
    'tools/daemon_slayer_cdragon_spell_extract.py': 16,
    'tools/daemon_slayer_extract.py': 29,
    'tools/daemon_slayer_pickban_targets_generate.py': 13,
    'tools/daemon_slayer_wiki_ability_extract.py': 16,
    'tools/daemon_slayer_wiki_stats_extract.py': 22,
    'tools/ddragon_mirror_refresh.py': 13,
    'tools/desktop_e2e/__init__.py': 1,
    'tools/desktop_e2e/backend.py': 5,
    'tools/desktop_e2e/harness.py': 2,
    'tools/desktop_e2e/rails.py': 1,
    'tools/desktop_e2e/smoke.py': 1,
    'tools/det_coach_shadow_report.py': 19,
    'tools/dev_cli.py': 2,
    'tools/drift_guard.py': 6,
    'tools/ds_allyamp_build.py': 1,
    'tools/ds_antitank_build.py': 1,
    'tools/ds_block_scanner.py': 1,
    'tools/ds_calibration_report.py': 3,
    'tools/ds_cc_conditional_to_json.py': 1,
    'tools/ds_cc_output_build.py': 1,
    'tools/ds_cdragon_drift_audit.py': 5,
    'tools/ds_cond_inspect.py': 1,
    'tools/ds_cond_pair_prefilter.py': 2,
    'tools/ds_cross_eval/aggregate.py': 1,
    'tools/ds_cross_eval/probe_champion.py': 5,
    'tools/ds_cross_eval/run_all.py': 1,
    'tools/ds_execute_prefilter.py': 2,
    'tools/ds_extendedduel_build.py': 1,
    'tools/ds_feed_index.py': 5,
    'tools/ds_feed_watch.py': 7,
    'tools/ds_form_index_prefilter.py': 1,
    'tools/ds_keepalive.py': 4,
    'tools/ds_matchdb_mcp_server.py': 12,
    'tools/ds_max_priority_prefilter.py': 1,
    'tools/ds_mobility_build.py': 1,
    'tools/ds_objdamage_build.py': 1,
    'tools/ds_onhit_ap_prefilter.py': 1,
    'tools/ds_parity_map.py': 2,
    'tools/ds_parity_run.py': 2,
    'tools/ds_patch_diff.py': 8,
    'tools/ds_scaling_build.py': 2,
    'tools/ds_sustain_build.py': 1,
    'tools/ds_threatrange_build.py': 1,
    'tools/ds_unmapped_key_prefilter.py': 1,
    'tools/ds_waveclear_build.py': 2,
    'tools/ds_wiki_staleness_check.py': 25,
    'tools/ds_windup_offset_compare.py': 2,
    'tools/ds_zonecontrol_build.py': 1,
    'tools/edit_lint_check.py': 4,
    'tools/freeze_witness.py': 2,
    'tools/game_data_pipeline.py': 1,
    'tools/gated_b29_window_parity.py': 7,
    'tools/gated_bench_swap_probe.py': 3,
    'tools/gated_ds_flag_eyeball.py': 2,
    'tools/gated_frame_readback.py': 3,
    'tools/gated_g101_cs_cards.py': 2,
    'tools/gated_g103_cc_pressure.py': 2,
    'tools/gated_g232_layout_diff.py': 3,
    'tools/gated_g236_loadout_push.py': 1,
    'tools/gated_g237_lband_shadow.py': 1,
    'tools/gated_g238_top_pick_flip.py': 4,
    'tools/gated_g239_wave_clock.py': 2,
    'tools/gated_g240_ratio_spot.py': 3,
    'tools/gated_g241_ocr_native.py': 3,
    'tools/gated_g242_zoi_check.py': 1,
    'tools/gated_g245_spawn_stream.py': 1,
    'tools/gated_g246_killer_readers.py': 4,
    'tools/gated_g303_variant_reach.py': 4,
    'tools/gated_g311_cc_blended_chip.py': 2,
    'tools/gated_g312_aram_debounce_lag.py': 2,
    'tools/gated_g313_mayhem_aug.py': 1,
    'tools/gated_g314_tower_input.py': 2,
    'tools/gated_g316_shadow_game_id.py': 1,
    'tools/gated_g412_capgap_chip.py': 4,
    'tools/gated_g413_pulse_ration.py': 2,
    'tools/gated_g416_counter_chips.py': 4,
    'tools/gated_g417_onhit_render.py': 2,
    'tools/gated_g418_jhin_lethality.py': 1,
    'tools/gated_g419_cache_freeze.py': 2,
    'tools/gated_g423_base_capture.py': 2,
    'tools/gated_g424_calib_ready.py': 7,
    'tools/gated_g426_pgr_edge.py': 6,
    'tools/gated_g505_mode_mods.py': 2,
    'tools/gated_g506_debounce_lag.py': 3,
    'tools/gated_g5_focus_layout.py': 3,
    'tools/gated_g601_shell_fresh.py': 3,
    'tools/gated_g704_st_census.py': 2,
    'tools/gated_g714_hp_curve.py': 1,
    'tools/gated_g715_crit_share.py': 1,
    'tools/gated_g717_arena_readback.py': 1,
    'tools/gated_g718_carry_fold.py': 4,
    'tools/gated_live_probe.py': 7,
    'tools/gated_lx01_draft_check.py': 11,
    'tools/gated_lx02_payload_check.py': 4,
    'tools/gated_lx03_session_check.py': 3,
    'tools/gated_lx04_cast_check.py': 5,
    'tools/gated_lx05_tape_check.py': 8,
    'tools/gated_lx06_events_check.py': 3,
    'tools/gated_lx07_recap_check.py': 3,
    'tools/gated_lx08_ranks_check.py': 1,
    'tools/gated_lx09_mark_check.py': 3,
    'tools/gated_lx11_minimap_check.py': 1,
    'tools/gated_rm869_vision_fields.py': 1,
    'tools/gated_rm881_duo_lobby.py': 1,
    'tools/gated_tft15_planner.py': 5,
    'tools/gated_tft_live_keys.py': 7,
    'tools/gated_tft_lt02r.py': 1,
    'tools/gated_tft_qa_summary.py': 1,
    'tools/gated_tls_2999_probe.py': 6,
    'tools/gated_vision_pillow.py': 2,
    'tools/gated_y01_chain_report.py': 2,
    'tools/gen_archmap.py': 3,
    'tools/gen_state_schema.py': 1,
    'tools/hand_saved_text.py': 2,
    'tools/hotfix_kaisa_aram_ashe_sr_item263.py': 1,
    'tools/hotfix_ranged_only_melee_loadouts.py': 1,
    'tools/hotfix_sibling_pollution_item269.py': 1,
    'tools/hotfix_thin_aram_adc_item275.py': 2,
    'tools/hotfix_thin_aram_pollution_item276.py': 2,
    'tools/hotfix_zaahen_loadout_item277.py': 2,
    'tools/hotkey_listener.py': 15,
    'tools/hz_mismatch_diagnose.py': 19,
    'tools/hz_shadow_arena_contamination.py': 6,
    'tools/hz_shadow_report.py': 18,
    'tools/ignored_prune_manifest.py': 4,
    'tools/inbox_responder.py': 8,
    'tools/inbox_responder_exec.py': 12,
    'tools/inbox_responder_export.py': 7,
    'tools/inbox_responder_procs.py': 5,
    'tools/inbox_responder_prompt.py': 6,
    'tools/inbox_responder_runner.py': 40,
    'tools/inbox_responder_spawn.py': 9,
    'tools/keybind_listener.py': 3,
    'tools/ladder_role_scout.py': 2,
    'tools/landing_sampler.py': 11,
    'tools/lane_doc_sections.py': 2,
    'tools/lane_usage_median.py': 3,
    'tools/laning_verdict_information_probe.py': 7,
    'tools/lcu_agent.py': 28,
    'tools/lcu_push_watcher.py': 11,
    'tools/live_benchmark_band_report.py': 2,
    'tools/live_flip_watcher.py': 6,
    'tools/live_write_tracer.py': 7,
    'tools/liveclient_relay.py': 7,
    'tools/liveclient_shape_audit.py': 4,
    'tools/logger_leak_census.py': 1,
    'tools/macro_response_shadow_report.py': 12,
    'tools/md_guard_selector.py': 23,
    'tools/migrate_abilities_nested_hp_s223.py': 2,
    'tools/migrate_abilities_unit_variants_s224.py': 1,
    'tools/mine_event_patterns.py': 7,
    'tools/moon_sync_poller.py': 28,
    'tools/objective_playbook_shadow_report.py': 13,
    'tools/ocr_shadow_report.py': 12,
    'tools/outbound_reciprocity_check.py': 11,
    'tools/overlay_legibility_preview.py': 7,
    'tools/overlay_live_frame_probe.py': 1,
    'tools/p3_ascii_census.py': 1,
    'tools/p3_ascii_sweep.py': 3,
    'tools/package_portable.py': 1,
    'tools/perf/fake_game_loop.py': 2,
    'tools/perf/process_inventory.py': 5,
    'tools/perf/release_qa.py': 6,
    'tools/perf/sampler.py': 11,
    'tools/perf/soak.py': 6,
    'tools/perseus_recall.py': 3,
    'tools/perseus_sync.py': 1,
    'tools/pgr_event_report.py': 1,
    'tools/phase_watcher.py': 16,
    'tools/precommit_gate.py': 20,
    'tools/probe_101qq_hero_rank_double.py': 11,
    'tools/progress_watch.py': 18,
    'tools/pseudo_screen_overlay.py': 2,
    'tools/pytest_guard.py': 2,
    'tools/ratchet_rules_union.py': 29,
    'tools/rc_facts.py': 54,
    'tools/recover_match_via_match_v5.py': 5,
    'tools/regen_arena_laning_table.py': 4,
    'tools/regen_ranged_marksman_builds_item213.py': 4,
    'tools/repair_mojibake.py': 1,
    'tools/repair_spend_ledger.py': 9,
    'tools/repin_subagent_cli.py': 4,
    'tools/replay_build_order_validate.py': 14,
    'tools/replay_chain_watch.py': 1,
    'tools/replay_laning_verdict_validate.py': 12,
    'tools/replay_matchup_validate.py': 11,
    'tools/replay_pickban_validate.py': 4,
    'tools/replay_roster_pull.py': 3,
    'tools/replay_session.py': 1,
    'tools/repo_insights.py': 2,
    'tools/rewrite_sha_citations.py': 6,
    'tools/rm_id_registry.py': 8,
    'tools/rofl_archiver.py': 6,
    'tools/rofl_dedupe.py': 2,
    'tools/rofl_tracked_backfill.py': 3,
    'tools/run_packaged_smoke.py': 7,
    'tools/sanitize_agent6_reports.py': 2,
    'tools/scheduled_boot_verify.py': 2,
    'tools/screen_agent.py': 9,
    'tools/session_checklist.py': 8,
    'tools/session_intent.py': 1,
    'tools/session_steer.py': 2,
    'tools/shadow_archive_split.py': 7,
    'tools/shadow_jsonl.py': 3,
    'tools/sibling_name_sweep.py': 42,
    'tools/sibling_sweep_ci.py': 6,
    'tools/slice_orchestrator.py': 2,
    'tools/slot_bucket_audit.py': 5,
    'tools/spec_watch.py': 2,
    'tools/stamp_version.py': 4,
    'tools/start_daemon_slayer.py': 5,
    'tools/start_ds_matchdb_mcp.py': 4,
    'tools/stop_claim_gate.py': 522,
    'tools/strip_em_dashes.py': 4,
    'tools/strip_smart_quotes.py': 2,
    'tools/strip_u2500.py': 2,
    'tools/text_first_guard.py': 4,
    'tools/tft_cv_accuracy.py': 9,
    'tools/timeline_ingest.py': 4,
    'tools/truth_gate.py': 7,
    'tools/unresolved_token_scan.py': 5,
    'tools/upstream_drift_check.py': 15,
    'tools/vision_atlas_validate.py': 6,
    'tools/web_ascii_sweep.py': 6,
    'vision_server/__init__.py': 4,
    'vision_server/_config.py': 5,
    'vision_server/_frame.py': 14,
    'vision_server/_http.py': 9,
    'vision_server/_inference.py': 6,
    'vision_server/_pool.py': 6,
    'vision_server/_reap.py': 5,
    'vision_server/_relay.py': 5,
    'vision_server/_stats.py': 3,
    'web_dashboard.py': 2,
}

# The frozen files that carry a row (CLAUDE.md "Frozen files"): counted, never edited.
_FROZEN_ROWS = {
    "app/__init__.py": 1, "app/_game_lifecycle.py": 5, "app/_loop.py": 2, "core/game_snapshot.py": 1, "core/log_setup.py": 2, "lcu/lcu_client.py": 3, "ops/rc_dev_runtime.py": 2, "ops/rc_supervisor.py": 7,
}
# s185 C45a: +10 (WA9 resolver core/runtime_paths.py 3, service_host.py 4,
# liveclient_relay.py 2, log_scrub.py 1); merged with C45b / C46 / C47 2a in C47
# and re-derived by this file's measure on the merged tree.
# s185 C55 merge: +3 from C56 (core/dashboard_origin.py and dashboard/_phase3_local.py
# module docstrings, tools/hotkey_listener.py _dash_headers); re-derived on the merged
# C54 + C56 tree by this file's measure.
# s144 true-audit cycle 672: +1 (core/runtime_paths.py _absolute_folder, a raw
# function docstring at column 4).
# s144 S144-T-2708..2711: +7 (five tools/perf/sampler.py functions,
# core/loopback_http.py _checked_timeout, core/riot_api_cache.py _cap_bytes;
# all plain FunctionDef docstrings).
# S144-R-236: +2 core/ranked_seasons.py (module, season_window).
# S144-R-247: +1 core/riot_api.py (get_match documents want_puuid).
# s201 landing merge: re-measured on the merged tree of the seven s144 lanes
# S144-R-176 / S144-R-192: +2 modules (two new files), -3 functions at column 4.
# s204 RM-2271 squash landing: re-measured on the merged tree.
# s205 lane landing (S144-R-250, S144-P-1398): re-measured on the merged tree.
_OWNERS = {'Module': 945, 'FunctionDef': 6561, 'ClassDef': 337, 'AsyncFunctionDef': 23}
_PREFIXES = {'"""': 7777, 'r"""': 89}
# s144 S144-T-2703: +1 (tools/perf/process_inventory.py parse_ports, a plain
# FunctionDef docstring at column 4).
# S144-T-2899: +1 (tools/build_installer_license.py main gained a second
# paragraph, a plain FunctionDef docstring at column 4).
# S144-P-1398: +2 (scripts/rewind_catchup.py, two plain FunctionDef docstrings
# at column 4).
_COLUMNS = {0: 945, 4: 6471, 8: 450}


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    cmd = [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39", "--no-fix",
           "--no-cache", "--output-format", "json", "--select", _RULES, *args]
    proc = subprocess.run(
        cmd, cwd=REPO_ROOT, capture_output=True, text=True, timeout=300, input=stdin, check=False, **kwargs,
    )
    # ruff exits 1 when it reports anything; 2 is a real failure.
    assert proc.returncode in (0, 1), proc.stderr[-400:]
    return json.loads(proc.stdout)


def _prod_findings() -> list[tuple[str, int, int, int, int, str]]:
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]))
        if rel in held:
            out.append((rel, d["location"]["row"], d["location"]["column"] - 1, d["end_location"]["row"],
                        d["end_location"]["column"] - 1, d["message"]))
    return sorted(out)


def _docstring_owner(tree: ast.AST, row: int, col: int):
    """The (owner, first statement) whose docstring literal starts at (row, col), or None."""
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        first = node.body[0] if node.body else None
        if (isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str) and first.lineno == row and first.col_offset == col):
            return node, first
    return None


_BYTE_PINNED_ROWS = {"ops/loop/slots.py": 5, "ops/loop/winmutex.py": 2}
_LAUNCHER_ROWS = {'ops/launcher/__init__.py': 1, 'ops/launcher/first_run.py': 30, 'ops/launcher/service_host.py': 37, 'ops/launcher/update_cycle.py': 24, 'ops/launcher/updater.py': 36}


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, *_ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production D213 census moved: a new finding is a new multi-line docstring with its summary on the first "
        "line (the repo style is D212, so this is the NORMAL case: add or move a row on purpose); a missing one "
        f"means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    # s185 C47 merge: C45b +1 tools/build_shell.py; C46 +7 tools/perf (fake_game_loop 2,
    # release_qa 4, process_inventory +1); C47 2a +1 tools/build_installer_license.py;
    # C45a +10 (WA9); C47 2c +1 tools/build_portable.py backend_pin; re-derived on the merged tree.
    # s185 C55 merge: C56 +3 (two new module docstrings, one hotkey_listener function).
    # s194 merge: W50-RC-1 +1 scripts/data_commit_prefix.py (new module docstring, re-derived).
    # s144 lane/repo S144-P-1113: -3 ops/rc_self_monitor.py (three dead SelfMonitor methods removed).
    # s144 lane/repo S144-P-1129: +1 tools/rc_facts.py (rc_version_label, added by S144-P-1125).
    # s144 lane/repo S144-P-1197: -1 tools/ci_watchdog.py (its dead escalation payload helper removed).
    # s144 lane/repo S144-P-1216: -1 tools/regen_arena_laning_table.py (its dead shipped-roster helper removed).
    # s144 lane/true-audit S144-T-2728: +2 tools/perf/release_qa.py (new budget() docstring;
    # judge_ready's grew a Raises paragraph), re-derived.
    # s144 S144-Q-430: +201 tools/stop_claim_gate.py, the lane/queue S144-Q gate
    # rows' new function docstrings (repo style D212), moved on purpose.
    # s144 S144-Q-431: +2 tools/census_pins_for.py (module + _run docstrings).
    # s144 true-audit cycle 672: +1 core/runtime_paths.py (_absolute_folder).
    # s144 S144-Q-437: +3 tools/stop_claim_gate.py (_paren_closed_here,
    # _assigned_in_scope, _func_closed_line; repo style D212), on purpose.
    # s144 S144-Q-428: +10 tools/stop_claim_gate.py: +5 inherited from
    # S144-Q-429 (1410b3de12 moved no pin) and +5 for S144-Q-428's
    # _func_redef_record, _func_redef_view, _func_self_redef_hint,
    # _func_redef_note, _func_redef_apply (repo style D212), on purpose.
    # s144 S144-Q-427: +3 tools/stop_claim_gate.py (_func_args_glob,
    # _func_args_param_word, _func_args_param_hint; repo style D212), on
    # purpose.
    # s144 S144-Q-449: +2 tools/stop_claim_gate.py (_func_all_default_word,
    # _func_all_default_piece; repo style D212), on purpose.
    # s144 S144-Q-451: +1 tools/stop_claim_gate.py (_call_default_span;
    # repo style D212), on purpose.
    # s144 S144-Q-454: +2 tools/stop_claim_gate.py (_func_word_unknown,
    # _func_args_unread; repo style D212), on purpose.
    # s144 S144-Q-447: +4 tools/stop_claim_gate.py (_func_set_words,
    # _func_set_lost, _func_set_value, _func_set_text; repo style D212),
    # on purpose.
    # s144 S144-Q-455: +1 tools/stop_claim_gate.py (_func_set_kept; repo
    # style D212), on purpose.
    # s144 S144-Q-445: +1 tools/stop_claim_gate.py (_func_sub_redefs;
    # repo style D212), on purpose.
    # s144 S144-Q-463: +2 tools/stop_claim_gate.py (_func_redef_runner,
    # _func_redef_ran; repo style D212), on purpose.
    # s144 S144-Q-464: +2 tools/stop_claim_gate.py (_func_redef_callees,
    # _func_redef_effect; repo style D212), on purpose.
    # s144 S144-Q-465: +1 tools/stop_claim_gate.py (_func_child_piece;
    # repo style D212), on purpose.
    # s144 S144-Q-465 (a): +5 tools/stop_claim_gate.py (_func_redef_copy,
    # _func_redef_install, _func_redef_rec_now, _func_rec_bodies,
    # _func_records_swap; repo style D212), on purpose.
    # s144 S144-Q-470: +5 tools/stop_claim_gate.py (_call_close_at,
    # _call_close_words, _func_group_heads, _func_group_snap,
    # _func_group_scope; repo style D212), on purpose.
    # s144 S144-Q-473: +4 tools/stop_claim_gate.py (_group_words_hint,
    # _group_words_scan, _group_words_text, _group_tail_ok; repo style
    # D212), on purpose.
    # s197 landing: +3 from lane uiux, kept on purpose (repo style D212):
    # dashboard/builders_last_match.py 1, dashboard/builders_lcu_enrich.py 2.
    # s144 S144-T-2697..2701: +2 core/riot_api_cache.py (_finite_real,
    # RiotApiCache._decode; repo style D212), on purpose.
    # s144 S144-T-2703: +1 tools/perf/process_inventory.py (parse_ports
    # gained a Raises section for DOC501; repo style D212), on purpose.
    # s144 S144-T-2708..2711: +5 tools/perf/sampler.py (check_schedule,
    # _is_sample_row, and parse_pid / load_jsonl / main gained a second
    # paragraph or a Raises section), +1 core/loopback_http.py and +1
    # core/riot_api_cache.py (_checked_timeout and _cap_bytes gained the
    # Raises section DOC501 asked for); repo style D212, on purpose.
    # S144-T-2866..2870: +4 tools/credential_history_scan.py (load_baseline,
    # _diff_target_path, _chunks, _scan_added docstrings); D212 on purpose.
    # S144-T-2899: +1 tools/build_installer_license.py (main gained a second
    # paragraph); D212 on purpose.
    # s144 S144-Q-255: +2 tools/ratchet_rules_union.py (_attribute_rebinds,
    # _unbind; repo style D212), on purpose.
    # s144 S144-Q-479: +1 tools/ratchet_rules_union.py (_patch_call; repo
    # style D212), on purpose.
    # s144 S144-Q-236 (queue cycle 537): +1 core/arena_augment_playline.py
    # (_rows; repo style D212), on purpose.
    # RM-2222: +1 ops/loop/subagent_cli.py (its module docstring; repo
    # style D212), on purpose.
    # s144 lane/repo S144-P-1308: -3: seven report tools gave up their own JSONL reader (-8), the shared
    # tools/shadow_jsonl.py holds it (+3), two arena_shadow_report.py docstrings gained Raises sections (+2).
    # s144 lane/repo S144-P-1311: +2, the new tools/hand_saved_text.py (module and read_hand_saved docstrings).
    # s144 lane/repo S144-P-1328: -1 ops/audit/p7_arena_boots_regen.py (its own table counter gave way to p6g4's).
    # s144 lane/repo S144-P-1330: +1 tools/upstream_drift_check.py (load_alerts gained a Raises section).
    # s144 lane/repo S144-P-1331: +2 tools/upstream_drift_check.py (_read_state and load_sentinel name what they raise).
    # s144 lane/repo S144-P-1332: +1 scripts/rewind_catchup.py (load_state gained a docstring).
    # s144 lane/repo S144-P-1349: +1 tools/ds_wiki_staleness_check.py (_read_prior_report); S144-P-1350: +2
    # tools/ddragon_mirror_refresh.py (_parse_json, read_index).
    # s144 lane/repo S144-P-1351: +1 tools/build_cohort_baseline.py (_sidecar_players); S144-P-1352: +1
    # scripts/build_champ_kda.py (_champ_name_index); S144-P-1353: +2 tools/repair_spend_ledger.py
    # (_read_json, _repaired_day).
    # S144-P-1380: -5, the five core/*_shadow.py _append_line copies gave way to core/jsonl_append.py.
    # S144-P-1392: -1, scripts/data_pipeline.py cmd_all has a one-line docstring now.
    # S144-P-1395: +1, scripts/rewind_catchup.py window_start_ms.
    # S144-R-176 / S144-R-192: +2, the module docstrings of two new files (agents/daemon_slayer/_item_variants.py,
    # core/measured_enemy_stats.py; repo style D212), and -3 in _effects_data.py and core/ds_burst_target.py.
    # s204 RM-2271 squash landing: re-measured on the merged tree.
    # S144-P-1398: +2, scripts/rewind_catchup.py _refetch_parked and the longer _drain_and_report docstring.
    # s205 lane landing (S144-R-250, S144-P-1398): re-measured on the merged tree.
    assert sum(_CENSUS.values()) == 7866
    assert len(_CENSUS) == 1044
    assert sum(1 for n in _CENSUS.values() if n == 1) == 147
    assert max(_CENSUS.values()) == 522
    assert _CENSUS["tools/stop_claim_gate.py"] == 522
    assert sum(1 for rel in _CENSUS if rel.startswith("tools/")) == 275
    assert sum(n for rel, n in _CENSUS.items() if rel.startswith("tools/")) == 2126
    assert sum(1 for rel in _CENSUS if rel.startswith("core/")) == 258
    assert sum(n for rel, n in _CENSUS.items() if rel.startswith("core/")) == 2161
    assert not [rel for rel in _CENSUS if rel.startswith("ops/fleet_kit/")], "the vendored kit carries a row"


def test_frozen_rows_are_exactly_the_named_files():
    frozen = {
        "main.py",
        "core/log_setup.py",
        "core/moon_proxy.py",
        "lcu/lcu_client.py",
        "core/game_snapshot.py",
        "ops/rc_dev_runtime.py",
        "ops/rc_supervisor.py",
        "app/__init__.py",
        "app/_loop.py",
        "app/_health_monitor.py",
        "app/_remediation.py",
        "app/_state_authority.py",
        "app/_overlay_manager.py",
        "app/_game_lifecycle.py",
    }
    assert {rel: n for rel, n in _CENSUS.items() if rel in frozen} == _FROZEN_ROWS
    assert sum(_FROZEN_ROWS.values()) == 23


def test_byte_pinned_and_launcher_rows_are_exactly_the_named_files():
    assert {rel: n for rel, n in _CENSUS.items() if rel in ("ops/loop/slots.py", "ops/loop/winmutex.py")} == _BYTE_PINNED_ROWS
    assert {rel: n for rel, n in _CENSUS.items() if rel.startswith("ops/launcher/")} == _LAUNCHER_ROWS
    assert sum(_LAUNCHER_ROWS.values()) == 128


def test_every_site_is_a_first_line_summary_docstring():
    trees: dict[str, tuple[ast.AST, list[str]]] = {}
    owners: Counter = Counter()
    prefixes: Counter = Counter()
    columns: Counter = Counter()
    total = 0
    for rel, row, col, end_row, end_col, message in _prod_findings():
        assert message == "Multi-line docstring summary should start at the second line", (rel, row, message)
        if rel not in trees:
            source = (REPO_ROOT / rel).read_text(encoding="utf-8")
            trees[rel] = (ast.parse(source), source.splitlines())
        tree, lines = trees[rel]
        found = _docstring_owner(tree, row, col)
        assert found is not None, f"{rel}:{row}: no first-statement docstring starts at column {col}"
        owner, first = found
        assert (first.end_lineno, first.end_col_offset) == (end_row, end_col), f"{rel}:{row}: span is not the literal"
        assert end_row > row, f"{rel}:{row}: the docstring is a single line"
        text = first.value.value
        assert not text.lstrip(" " + chr(9)).startswith(chr(10)), f"{rel}:{row}: the summary is not on the first line"
        opening = lines[row - 1][col:]
        prefix = opening[: 4 if opening.startswith("r") else 3]
        owners[type(owner).__name__] += 1
        prefixes[prefix] += 1
        columns[col] += 1
        total += 1
    assert total == 7866
    assert dict(owners) == _OWNERS
    assert dict(prefixes) == _PREFIXES
    assert dict(columns) == _COLUMNS


def test_ruff_toml_does_not_select_d213():
    selected = (REPO_ROOT / "ruff.toml").read_text(encoding="utf-8")
    assert "D213" not in selected and '"D"' not in selected, "ruff.toml now selects D213: retire this census"


def test_probe_flags_first_line_summary_but_not_second_line_or_single_line():
    src = (
        '"""\n'  # second-line summary: not flagged
        'Module summary.\n'
        '"""\n'
        '\n'
        'def a():\n'
        '    """Summary on the first line.\n'  # rows 6-9: flagged (function)
        '\n'
        '    Body.\n'
        '    """\n'
        '\n'
        'def b():\n'
        '    """One line."""\n'  # single line: not flagged
        '\n'
        'class C:\n'
        '    r"""Summary.\n'  # rows 15-18: flagged (class, raw prefix)
        '\n'
        '    Body.\n'
        '    """\n'
        '\n'
        '    def m(self):\n'
        '        """\n'  # not flagged
        '        Summary second.\n'
        '        """\n'
    )
    found = sorted((d["location"]["row"], d["location"]["column"], d["end_location"]["row"])
                   for d in _ruff(["--stdin-filename", "probe.py", "-"], stdin=src))
    assert found == [(6, 5, 9), (15, 5, 18)], found
    tree = ast.parse(src)
    owner, _first = _docstring_owner(tree, 6, 4)
    assert isinstance(owner, ast.FunctionDef) and owner.name == "a"
    owner, _first = _docstring_owner(tree, 15, 4)
    assert isinstance(owner, ast.ClassDef) and owner.name == "C"
    assert _docstring_owner(tree, 21, 8) is not None, "a second-line-summary docstring is still a first statement"
