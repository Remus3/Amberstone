"""S144-P-859 - ruff COM812 (a missing trailing comma) is pinned as an exact production census.

ruff.toml selects only E, F, I, UP, B and BLE, so the flake8-commas rule COM812 never runs and no test named it.
Measured 2026-11-13 with ``ruff --isolated --target-version py39 --select COM812`` over every tracked ``.py`` that is
not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 1462
findings in 371 files (re-pinned at the s180 repo landing). It is a STABLE rule.

What the sites are, so a reader does not have to re-derive them:

- Ruff anchors one ZERO-WIDTH finding on the character just after the last element of a multi-line bracketed list,
  on the same row as that element (all 1462 are single-row and zero-width). The ``_container_kinds`` helper re-reads
  each position against the AST: the position is the end of the last argument or keyword value of a ``Call``, the last
  parameter or default of a def, the last element of a ``List`` / ``Tuple`` / ``Dict``, or the subscript slice.
  Exactly one site is a parenthesised value, whose element ends before the closing ``)``
  (``tools/strip_u2500.py``).
- By top-level directory: agents 595, tools 415, core 197, ops 76, coaches 48, docs 28, dashboard 25, scripts 21,
  lib 17, lcu 14, tft 10, game_reader 7, app 2, modes 2, vision_server 2, coach_integration 1, modules 1, repo root 1.
- Seven frozen files carry rows (``ops/rc_supervisor.py`` 9, ``ops/rc_dev_runtime.py`` 6, ``core/log_setup.py`` 2,
  ``app/_game_lifecycle.py`` 1, ``app/_loop.py`` 1, ``core/moon_proxy.py`` 1, ``lcu/lcu_client.py`` 1). Neither
  cross-repo byte-pinned file (``ops/loop/slots.py``, ``ops/loop/winmutex.py``) and no packaging-owned
  ``ops/launcher`` file carries one. Counted, never edited, pinned by name.

The sites are counted, not rewritten, on purpose: a trailing comma changes no behaviour, a mass edit of 371 files
(seven of them frozen) is pure churn, and an unselected style rule is not a defect. A NEW finding is a new multi-line
bracket without a trailing comma: add the comma, or add a row here on purpose.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_sits_on_the_end_of_a_last_element`` re-reads each finding against the AST and pins the container
  split, so a site cannot change shape under a count that happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``), so the ruff.toml select list cannot hide a finding.

Re-pinned at the s197 true-audit landing to the merged tree: 1456 findings in 368 files (counts quoted above are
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

_RULE = "COM812"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/_supervisor_common.py": 6,
    "agents/_supervisor_ephemeral.py": 9,
    "agents/_supervisor_http.py": 2,
    "agents/agent0_gatekeeper/evaluator.py": 2,
    "agents/agent2_backend/migration_rewind.py": 1,
    "agents/agent2_backend/ws_server.py": 2,
    "agents/agent4_coach_mentor/analyzer.py": 3,
    "agents/agent4_coach_mentor/ui_applier.py": 12,
    "agents/agent5_ui/champion_fallback.py": 1,
    "agents/agent7_context/ui_feedback.py": 2,
    "agents/agent7_context/warm_session.py": 4,
    "agents/daemon_slayer/_ability_amp_overrides.py": 1,
    "agents/daemon_slayer/_ability_base_overrides.py": 4,
    "agents/daemon_slayer/_ability_wiki_damage_registry.py": 10,
    "agents/daemon_slayer/_ally_detonation_overrides.py": 3,
    "agents/daemon_slayer/_champion_ally_reach.py": 2,
    "agents/daemon_slayer/_champion_cc_mitigation_overrides.py": 1,
    "agents/daemon_slayer/_champion_spell_shield_overrides.py": 1,
    "agents/daemon_slayer/_crit_chance_overrides.py": 5,
    "agents/daemon_slayer/_crit_conversion_overrides.py": 1,
    "agents/daemon_slayer/_effects_data.py": 3,
    "agents/daemon_slayer/_effects_types.py": 10,
    "agents/daemon_slayer/_item_bonus_hp_amp.py": 1,
    "agents/daemon_slayer/_item_caster_hp_proc.py": 2,
    "agents/daemon_slayer/_item_health_stack.py": 1,
    "agents/daemon_slayer/_item_resist_grants.py": 1,
    "agents/daemon_slayer/_item_revive.py": 1,
    "agents/daemon_slayer/_item_survival_window.py": 1,
    "agents/daemon_slayer/_passive_ally_grant_overrides.py": 2,
    "agents/daemon_slayer/_passive_damage_overrides.py": 1,
    "agents/daemon_slayer/_passive_flat_mitigation_overrides.py": 3,
    "agents/daemon_slayer/_passive_heal_overrides.py": 1,
    "agents/daemon_slayer/_passive_health_overrides.py": 2,
    "agents/daemon_slayer/_passive_reflect_overrides.py": 3,
    "agents/daemon_slayer/_passive_revive_overrides.py": 4,
    "agents/daemon_slayer/_rank_mage.py": 13,
    "agents/daemon_slayer/_registries.py": 14,
    "agents/daemon_slayer/_rune_flat_mitigation.py": 1,
    "agents/daemon_slayer/_rune_health_grants.py": 1,
    "agents/daemon_slayer/_rune_offense_grants.py": 3,
    "agents/daemon_slayer/_rune_self_heal.py": 3,
    "agents/daemon_slayer/_rune_shield_grants.py": 3,
    "agents/daemon_slayer/_scaling_hsp.py": 2,
    "agents/daemon_slayer/abilities.py": 17,
    "agents/daemon_slayer/ability_dps.py": 24,
    "agents/daemon_slayer/ability_hps.py": 9,
    "agents/daemon_slayer/allyamp.py": 2,
    "agents/daemon_slayer/antitank.py": 2,
    "agents/daemon_slayer/augment_formula_eval.py": 5,
    "agents/daemon_slayer/augments.py": 4,
    "agents/daemon_slayer/beam.py": 9,
    "agents/daemon_slayer/boot_utility.py": 3,
    "agents/daemon_slayer/burst.py": 64,
    "agents/daemon_slayer/cc_conditional.py": 13,
    "agents/daemon_slayer/cc_output.py": 3,
    "agents/daemon_slayer/cc_pairing.py": 4,
    "agents/daemon_slayer/cc_pressure.py": 7,
    "agents/daemon_slayer/combo.py": 1,
    "agents/daemon_slayer/data_loader.py": 8,
    "agents/daemon_slayer/dps.py": 41,
    "agents/daemon_slayer/dps_sweep.py": 2,
    "agents/daemon_slayer/effects.py": 3,
    "agents/daemon_slayer/ehp.py": 76,
    "agents/daemon_slayer/enemy_runes.py": 2,
    "agents/daemon_slayer/engine.py": 2,
    "agents/daemon_slayer/extendedduel.py": 2,
    "agents/daemon_slayer/focus_board.py": 8,
    "agents/daemon_slayer/hps.py": 32,
    "agents/daemon_slayer/hybrid.py": 22,
    "agents/daemon_slayer/kit_conversion.py": 3,
    "agents/daemon_slayer/mana_sim.py": 6,
    "agents/daemon_slayer/matchup.py": 4,
    "agents/daemon_slayer/mobility.py": 3,
    "agents/daemon_slayer/mode_variants.py": 1,
    "agents/daemon_slayer/objdamage.py": 2,
    "agents/daemon_slayer/onhit_dps.py": 9,
    "agents/daemon_slayer/rank.py": 13,
    "agents/daemon_slayer/rune_procs.py": 2,
    "agents/daemon_slayer/scaling.py": 2,
    "agents/daemon_slayer/scenario_matrix.py": 1,
    "agents/daemon_slayer/self_shred.py": 2,
    "agents/daemon_slayer/server.py": 20,
    "agents/daemon_slayer/spike_markers.py": 1,
    "agents/daemon_slayer/summoners.py": 1,
    "agents/daemon_slayer/survivability_credit.py": 2,
    "agents/daemon_slayer/sustain.py": 4,
    "agents/daemon_slayer/threatrange.py": 2,
    "agents/daemon_slayer/waveclear.py": 2,
    "agents/daemon_slayer/zonecontrol.py": 3,
    "agents/supervisor.py": 2,
    "app/_game_lifecycle.py": 1,
    "app/_loop.py": 1,
    "coach_integration/_sr_prompt.py": 1,
    "coaches/_base_coach.py": 11,  # S144-P-1105: the dead :2999 reader def (-1 Call)
    "coaches/adaptation_hint_aggregates.py": 1,
    "coaches/adaptation_hint_champion.py": 1,
    "coaches/adaptation_hint_cli.py": 22,
    "coaches/aram_coach.py": 3,
    "coaches/arena_coach.py": 2,
    "coaches/brawl_coach.py": 1,
    "coaches/champ_pool_recommender.py": 1,
    "coaches/experimental_builder.py": 1,
    "coaches/loadout_resolver.py": 1,
    "coaches/replay_coach.py": 3,
    "core/anvil_shadow.py": 1,
    "core/aram_balance_context.py": 1,
    "core/aram_deterministic_coach.py": 3,
    "core/aram_fight_risk.py": 1,
    "core/aram_item_interaction.py": 2,
    "core/aram_item_interaction_context.py": 1,
    "core/aram_tenacity_context.py": 1,
    "core/archetype_picks.py": 3,
    "core/arena_augment_playline.py": 1,
    "core/arena_deterministic_coach.py": 1,
    "core/arena_target_rule.py": 1,
    "core/augment_external_source.py": 2,
    "core/augment_recommender.py": 4,
    "core/build_order.py": 10,
    "core/build_order_precompute.py": 3,
    "core/build_order_variants.py": 2,
    "core/build_planner_legality.py": 1,
    "core/cc_conditional_impact_context.py": 1,
    "core/coach_choices.py": 2,
    "core/config_validator.py": 11,
    "core/daemon_slayer_client.py": 7,
    "core/damage_mix.py": 3,
    "core/data_retention.py": 6,
    "core/decision_detector.py": 6,
    "core/district_fusion.py": 1,
    "core/draft_elo_db.py": 4,
    "core/ds_archetype_hp_pct.py": 1,
    "core/ds_calibration_agreement.py": 1,
    "core/ds_support_route_overrides.py": 1,
    "core/edge_watcher.py": 3,
    "core/enemy_aware_stats.py": 1,
    "core/failed_load_gate.py": 2,
    "core/focus_board_live.py": 2,
    "core/hot_reload.py": 1,
    "core/hz_choice_shadow.py": 1,
    "core/item_wpa.py": 3,
    "core/laning_scenario_precompute.py": 7,
    "core/laning_verdicts.py": 1,
    "core/lcu_events.py": 1,
    "core/lcu_pool.py": 1,
    "core/lead_projection.py": 3,
    "core/live_benchmark_band.py": 1,
    "core/live_session_recorder.py": 1,
    "core/log_retention.py": 6,
    "core/log_rotation.py": 2,
    "core/log_setup.py": 2,
    "core/macro_decision_tree.py": 1,
    "core/match_db.py": 1,
    "core/match_metrics.py": 1,
    "core/mayhem_augment_source.py": 1,
    "core/meta_crawl.py": 1,
    "core/metrics_cache.py": 9,
    "core/minimap_districts.py": 3,
    "core/minimap_presence.py": 1,
    "core/moon_proxy.py": 1,
    "core/next_buy_fallback.py": 1,
    "core/obs_publisher.py": 2,
    "core/operator_notify.py": 1,
    "core/patch_impact.py": 1,
    "core/personal_build_wr.py": 1,
    "core/polled_json.py": 1,
    "core/post_game_rubric.py": 6,
    "core/post_game_score.py": 4,
    "core/precomputed_laning_coach.py": 1,
    "core/precomputed_replay_narrative.py": 5,
    "core/pro_match_index.py": 3,
    "core/prom_metrics.py": 2,
    "core/raw_documents.py": 1,
    "core/riot_api_cache.py": 2,
    "core/riot_retry.py": 4,
    "core/rofl_archive.py": 3,
    "core/rofl_stats_backfill.py": 3,
    "core/rune_wpa.py": 3,
    "core/self_cast_log.py": 3,
    "core/shaper.py": 2,
    "core/skill_wpa.py": 2,
    "core/summoner_spell_wpa.py": 3,
    "core/synergy_external_source.py": 1,
    "core/vision_token.py": 1,
    "dashboard/_liveclient.py": 1,
    "dashboard/_state_builder.py": 2,
    "dashboard/builders.py": 1,
    "dashboard/builders_home.py": 4,
    "dashboard/builders_last_match.py": 2,
    "dashboard/routes_ban_suggest.py": 1,
    "dashboard/routes_diag.py": 1,
    "dashboard/routes_draft_elo.py": 1,
    "dashboard/routes_ds_combo.py": 1,
    "dashboard/routes_last_match.py": 1,
    "dashboard/routes_lobby_aux.py": 1,
    "dashboard/routes_loop_status.py": 1,
    "dashboard/routes_moon_sync.py": 1,
    "dashboard/routes_patch_impact.py": 1,
    "dashboard/routes_personal_vs.py": 1,
    "dashboard/routes_pickban.py": 1,
    "dashboard/routes_post_game_wpa.py": 1,
    "dashboard/routes_replay_events.py": 1,
    "dashboard/routes_spike_curve.py": 1,
    "docs/_overlap/tally_overlap.py": 12,
    "docs/_rescore/tally.py": 6,
    "docs/_rsc_score/calibrate.py": 4,
    "docs/_rsc_score/calibrate_rep.py": 2,
    "docs/_rsc_score/tally_ab.py": 2,
    "docs/_rsc_score/tally_cal.py": 2,
    "game_reader/poller.py": 6,
    "game_reader/snapshot_normalizer.py": 1,
    "lcu/champ_select_shape.py": 1,
    "lcu/lcu_client.py": 1,
    "lcu/lcu_postgame_collector.py": 6,
    "lcu/lcu_pregame.py": 1,
    "lcu/lcu_rune_writer.py": 3,
    "lcu/snapshot_shape.py": 2,
    "lib/game_data/build.py": 2,
    "lib/game_data/fetch.py": 3,
    "lib/http/client.py": 8,
    "lib/icons/downloader.py": 1,
    "lib/modes.py": 2,
    "lib/wiki_consent.py": 1,
    "modes/shared_vision.py": 2,
    "modules/cache_engine.py": 1,
    "ops/audit/ds_perm_swarm/build_aram_archetype_override.py": 3,
    "ops/audit/ds_perm_swarm/build_kit_axis_item_credit.py": 5,
    "ops/audit/ds_perm_swarm/build_marksman_offclass_exempt.py": 3,
    "ops/audit/ds_perm_swarm/consolidate.py": 2,
    "ops/audit/ds_perm_swarm/dsp10_pass2_verify.py": 4,
    "ops/audit/ds_perm_swarm/rf4_verify.py": 5,
    "ops/audit/ds_perm_swarm/run_consolidate.py": 7,
    "ops/audit/ds_perm_swarm/run_harness.py": 3,
    "ops/audit/ds_perm_swarm/win_anchor.py": 1,
    "ops/audit/item_ah_drift_check.py": 1,
    "ops/audit/item_pen_drift_check.py": 2,
    "ops/audit/item_prose_drift_check.py": 3,
    "ops/audit/lolmath_ds_sweep/g5_pool_probe.py": 1,
    "ops/audit/p0_inventory.py": 2,
    "ops/audit/p3c23_token_equiv.py": 1,
    "ops/audit/p6g4_regen.py": 2,
    "ops/loop/adjudicator.py": 1,
    "ops/loop/claude_stub.py": 1,
    "ops/loop/done_sentinel.py": 1,
    "ops/loop/intents.py": 2,
    "ops/phase3_file_audit.py": 2,
    "ops/phase3_setup.py": 1,
    "ops/rc_dev_runtime.py": 6,
    "ops/rc_incident_log.py": 2,
    "ops/rc_self_monitor.py": 2,
    "ops/rc_supervisor.py": 9,
    "ops/rc_transactional_deploy.py": 4,
    "role_profiles.py": 1,
    "scripts/audit_ddragon_items.py": 1,
    "scripts/build_champ_kda.py": 1,
    "scripts/build_champion_benchmarks.py": 1,
    "scripts/build_spell_cast_rates.py": 1,
    "scripts/data_pipeline.py": 1,
    "scripts/fetch_external_tft_meta.py": 4,
    "scripts/install_hooks.py": 1,
    "scripts/patch_champion.py": 2,
    "scripts/postmortem_analyze.py": 1,
    "scripts/repair_match_db_column_types.py": 1,
    "scripts/rewind_catchup.py": 3,
    "scripts/rewind_dedup_children.py": 1,
    "scripts/rewind_timeline_backfill.py": 2,
    "scripts/wakeup_prune.py": 1,
    "tft/cv/ocr_fields.py": 1,
    "tft/tft_roll_odds.py": 8,
    "tft/tft_vision_reader.py": 1,
    "tools/aram_item_interaction_precompute.py": 2,
    "tools/aram_shadow_report.py": 1,
    "tools/arena_shadow_report.py": 2,
    "tools/backfill_home_items_from_rewind.py": 2,
    "tools/build_order_coverage.py": 2,
    "tools/build_third_party_notices.py": 2,
    "tools/calibrate_vision.py": 1,
    "tools/champion_loadout_cleanup_pollution_item213.py": 14,
    "tools/champion_loadout_collapse_to_paths.py": 2,
    "tools/champion_loadout_sweep_item_s8.py": 10,
    "tools/champion_loadout_validate_meta.py": 2,
    "tools/citation_audit.py": 7,
    "tools/claude_quota_watch.py": 1,
    "tools/credential_patterns.py": 5,
    "tools/daemon_slayer_abilities_extract.py": 1,
    "tools/daemon_slayer_build_orders_generate.py": 1,
    "tools/daemon_slayer_cdragon_ratio_extract.py": 6,
    "tools/daemon_slayer_cdragon_spell_extract.py": 5,
    "tools/daemon_slayer_extract.py": 13,
    "tools/daemon_slayer_wiki_ability_extract.py": 5,
    "tools/daemon_slayer_wiki_stats_extract.py": 7,
    "tools/ddragon_mirror_refresh.py": 2,
    "tools/det_coach_shadow_report.py": 9,
    "tools/drift_guard.py": 8,
    "tools/ds_allyamp_build.py": 2,
    "tools/ds_antitank_build.py": 2,
    "tools/ds_block_scanner.py": 1,
    "tools/ds_calibration_report.py": 1,
    "tools/ds_cc_conditional_to_json.py": 2,
    "tools/ds_cc_output_build.py": 3,
    "tools/ds_cdragon_drift_audit.py": 7,
    "tools/ds_cond_inspect.py": 1,
    "tools/ds_cond_pair_prefilter.py": 2,
    "tools/ds_cross_eval/probe_champion.py": 3,
    "tools/ds_execute_prefilter.py": 2,
    "tools/ds_extendedduel_build.py": 2,
    "tools/ds_feed_index.py": 1,
    "tools/ds_form_index_prefilter.py": 1,
    "tools/ds_max_priority_prefilter.py": 1,
    "tools/ds_mobility_build.py": 2,
    "tools/ds_objdamage_build.py": 2,
    "tools/ds_onhit_ap_prefilter.py": 2,
    "tools/ds_patch_diff.py": 7,
    "tools/ds_scaling_build.py": 5,
    "tools/ds_sustain_build.py": 2,
    "tools/ds_threatrange_build.py": 2,
    "tools/ds_unmapped_key_prefilter.py": 1,
    "tools/ds_waveclear_build.py": 5,
    "tools/ds_wiki_staleness_check.py": 16,
    "tools/ds_windup_offset_compare.py": 4,
    "tools/ds_zonecontrol_build.py": 2,
    "tools/edit_lint_check.py": 2,
    "tools/gated_live_probe.py": 2,
    "tools/gated_tft_qa_summary.py": 1,
    "tools/hotfix_ranged_only_melee_loadouts.py": 3,
    "tools/hotfix_thin_aram_pollution_item276.py": 1,
    "tools/hotkey_listener.py": 5,
    "tools/hz_mismatch_diagnose.py": 12,
    "tools/hz_shadow_report.py": 2,
    "tools/ignored_prune_manifest.py": 1,
    "tools/inbox_responder.py": 1,
    "tools/inbox_responder_exec.py": 1,
    "tools/inbox_responder_prompt.py": 1,
    "tools/inbox_responder_runner.py": 4,
    "tools/inbox_responder_spawn.py": 1,
    "tools/keybind_listener.py": 1,
    "tools/landing_sampler.py": 1,
    "tools/laning_verdict_information_probe.py": 1,
    "tools/live_write_tracer.py": 2,
    "tools/macro_response_shadow_report.py": 6,
    "tools/migrate_abilities_nested_hp_s223.py": 1,
    "tools/moon_sync_poller.py": 9,
    "tools/objective_playbook_shadow_report.py": 6,
    "tools/outbound_reciprocity_check.py": 1,
    "tools/p3_ascii_sweep.py": 1,
    "tools/perseus_sync.py": 5,
    "tools/phase_watcher.py": 1,
    "tools/precommit_gate.py": 8,
    "tools/probe_101qq_hero_rank_double.py": 1,
    "tools/rc_facts.py": 20,
    "tools/recover_match_via_match_v5.py": 1,
    "tools/regen_ranged_marksman_builds_item213.py": 2,
    "tools/replay_build_order_validate.py": 12,
    "tools/replay_laning_verdict_validate.py": 5,
    "tools/replay_matchup_validate.py": 7,
    "tools/repo_insights.py": 8,
    "tools/rm_id_registry.py": 14,
    "tools/rofl_archiver.py": 2,
    "tools/rofl_tracked_backfill.py": 2,
    "tools/run_phase2_perf.py": 2,
    "tools/shadow_archive_split.py": 2,
    "tools/sibling_name_sweep.py": 37,
    "tools/sibling_sweep_ci.py": 10,
    "tools/slice_orchestrator.py": 2,
    "tools/strip_u2500.py": 2,
    "tools/text_first_guard.py": 1,
    "tools/unresolved_token_scan.py": 5,  # S144-P-1104: a dead generator def (-1 FunctionDef, -1 Call)
    "tools/web_ascii_sweep.py": 1,
    "vision_server/_relay.py": 2,
}

# The frozen files that carry a row (CLAUDE.md "Frozen files"): counted, never edited.
_FROZEN_ROWS = {
    "app/_game_lifecycle.py": 1,
    "app/_loop.py": 1,
    "core/log_setup.py": 2,
    "core/moon_proxy.py": 1,
    "lcu/lcu_client.py": 1,
    "ops/rc_dev_runtime.py": 6,
    "ops/rc_supervisor.py": 9,
}

_FROZEN = {
    "main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
    "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/__init__.py", "app/_loop.py", "app/_health_monitor.py",
    "app/_remediation.py", "app/_state_authority.py", "app/_overlay_manager.py", "app/_game_lifecycle.py",
}

_PINNED = {"ops/loop/slots.py", "ops/loop/winmutex.py"}

_DIRECTORY_FINDINGS = {
    "agents": 598, "tools": 407, "core": 195, "ops": 76, "coaches": 47, "docs": 28, "dashboard": 24, "scripts": 21,
    "lib": 17, "lcu": 14, "tft": 10, "game_reader": 7, "app": 2, "modes": 2, "vision_server": 2,
    "coach_integration": 1, "modules": 1, "<root>": 1,
}

# container kinds a finding position matches (sorted tuple of AST node names) -> count.
_KIND_SPLIT = {
    ("Call",): 1262,
    ("FunctionDef",): 137,
    ("List",): 36,
    ("Dict",): 9,
    ("Tuple",): 7,
    ("Subscript", "Tuple"): 2,
}
_PARENTHESISED_SITES = 1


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


def _prod_findings() -> list[tuple[str, int, int, int, int]]:
    """(file, row, end row, char column, end char column) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"], d["end_location"]["row"], d["location"]["column"] - 1,
                        d["end_location"]["column"] - 1))
    return sorted(out)


def _last_elements(node: ast.AST) -> list[ast.AST]:
    """The elements whose end could carry the trailing comma of ``node``'s bracket."""
    if isinstance(node, ast.Call):
        return list(node.args) + [k.value for k in node.keywords]
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return list(node.elts)
    if isinstance(node, ast.Dict):
        return list(node.values)
    if isinstance(node, ast.Subscript):
        return [node.slice]
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
        a = node.args
        found = list(a.posonlyargs) + list(a.args) + list(a.kwonlyargs) + list(a.defaults)
        found += [k for k in a.kw_defaults if k is not None]
        found += [x for x in (a.vararg, a.kwarg) if x is not None]
        return found
    if isinstance(node, ast.ClassDef):
        return list(node.bases) + [k.value for k in node.keywords]
    if isinstance(node, ast.ImportFrom):
        return list(node.names)
    return []


def _container_kinds(tree: ast.AST, lines: list[str], row: int, col: int) -> tuple[tuple[str, ...], bool]:
    """(sorted container node names whose last element ends at the finding, parenthesised-fallback used)."""
    byte_col = len(lines[row - 1][:col].encode("utf-8"))
    exact: set[str] = set()
    loose: set[str] = set()
    for node in ast.walk(tree):
        for el in _last_elements(node):
            end_row = getattr(el, "end_lineno", None)
            if end_row is None or end_row > row:
                continue
            if end_row == row and el.end_col_offset == byte_col:
                exact.add(type(node).__name__)
                continue
            # a parenthesised value: only closing parentheses and blanks lie between its end and the finding
            first = lines[end_row - 1].encode("utf-8")[el.end_col_offset:].decode("utf-8")
            if end_row == row:
                first = lines[row - 1].encode("utf-8")[el.end_col_offset:byte_col].decode("utf-8")
                gap = first
            else:
                gap = first + "".join(lines[end_row:row - 1]) + lines[row - 1][:col]
            if ")" in gap and not gap.strip(" )"):
                loose.add(type(node).__name__)
    if exact:
        return tuple(sorted(exact)), False
    return tuple(sorted(loose)), True


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, *_ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production COM812 census moved: a new finding is a new multi-line bracket without a trailing comma "
        f"(add the comma, or add a row here on purpose); a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    assert sum(_CENSUS.values()) == 1453
    assert len(_CENSUS) == 368
    assert sum(1 for n in _CENSUS.values() if n == 1) == 141
    assert max(_CENSUS.values()) == 76
    assert _CENSUS["agents/daemon_slayer/ehp.py"] == 76
    by_dir: Counter = Counter()
    for rel, n in _CENSUS.items():
        by_dir[rel.split("/")[0] if "/" in rel else "<root>"] += n
    assert dict(by_dir) == _DIRECTORY_FINDINGS
    assert not [rel for rel in _CENSUS if rel.startswith("ops/fleet_kit/")], "the vendored kit carries a row"


def test_frozen_byte_pinned_and_packaging_rows_are_exactly_the_named_files():
    assert {rel: n for rel, n in _CENSUS.items() if rel in _FROZEN} == _FROZEN_ROWS
    assert not {rel for rel in _CENSUS if rel in _PINNED}, "a cross-repo byte-pinned file carries a row"
    assert not {rel for rel in _CENSUS if rel.startswith("ops/launcher/")}, "a packaging-owned file carries a row"


def test_every_site_sits_on_the_end_of_a_last_element():
    parsed: dict[str, tuple[ast.AST, list[str]]] = {}
    kinds: Counter = Counter()
    parenthesised = 0
    for rel, row, end_row, col, end_col in _prod_findings():
        assert (row, col) == (end_row, end_col), f"{rel}:{row}: a COM812 finding with a non-zero width"
        if rel not in parsed:
            source = (REPO_ROOT / rel).read_text(encoding="utf-8")
            parsed[rel] = (ast.parse(source), source.splitlines())
        tree, lines = parsed[rel]
        found, fallback = _container_kinds(tree, lines, row, col)
        assert found, f"{rel}:{row}: the finding is not the end of any last element"
        kinds[found] += 1
        parenthesised += fallback
    assert dict(kinds) == _KIND_SPLIT
    assert parenthesised == _PARENTHESISED_SITES


def test_ruff_toml_never_selects_the_commas_family():
    text = (REPO_ROOT / "ruff.toml").read_text(encoding="utf-8")
    assert re.search(r'^\s*"E"\s*,', text, re.M), "ruff.toml no longer selects the pycodestyle family"
    assert not re.search(r'^\s*"(COM|COM812|ALL)"\s*,', text, re.M), (
        "ruff.toml now selects COM812: ruff watches the rule itself, retire this census"
    )


def test_probe_flags_a_missing_comma_but_not_a_present_one_or_a_single_line():
    src = (
        "f(\n"  # rows 1-4: no trailing comma -> flagged at row 3
        "    1,\n"
        "    2\n"
        ")\n"
        "g(\n"  # trailing comma present -> not flagged
        "    1,\n"
        "    2,\n"
        ")\n"
        "h(1, 2)\n"  # one line -> not flagged
        "x = [\n"  # rows 10-13: List -> flagged at row 12
        "    1,\n"
        "    2\n"
        "]\n"
    )
    found = sorted((d["location"]["row"], d["location"]["column"])
                   for d in _ruff(["--stdin-filename", "probe.py", "-"], stdin=src))
    assert found == [(3, 6), (12, 6)]
    tree = ast.parse(src)
    lines = src.splitlines()
    assert _container_kinds(tree, lines, 3, 5) == (("Call",), False)
    assert _container_kinds(tree, lines, 12, 5) == (("List",), False)
