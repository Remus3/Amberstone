"""S144-P-864 - ruff D203 (no blank line before a class docstring) is pinned as an exact production census.

Measured 2026-11-13 with ``ruff --isolated --target-version py39 --select D203`` over every tracked ``.py`` that is
not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite:
609 findings in 356 files (re-pinned at the s180 repo landing) (one rule, so one row per file). ``ruff.toml`` selects only E, F, I, UP, B and BLE, so no
pydocstyle rule runs for D203; its siblings D101 (S144-P-785), D102 (S144-P-860), D103 (S144-P-856), D107
(S144-P-804), D204 (S144-P-658), D205 (S144-P-861), D209 (S144-P-863), D212 (S144-P-842), D401 (S144-P-862), D301
and D400 / D415 (S144-P-664) each have a census, a ratchet or a zero pin, D203 had none. It is a stable rule on the
pinned ruff. Every finding carries the one message ``1 blank line required before class docstring``.

What the sites are, so a reader does not have to re-derive them:

- Ruff anchors one finding on the whole docstring literal of a class: all 608 span exactly the first statement of a
  class body (the AST ``Constant`` node, row and column of both ends).
- 360 of the docstrings are multi-line, 28 open the literal on their own line (the D212 shape), 3 are raw-prefixed,
  231 classes are decorated and 2 classes are nested inside another class or function.
- By top-level directory: core 160, agents 157, tools 119, ops 55, dashboard 30, tft 22, lib 19, scripts 10, coaches 7,
  app 5, lcu 5, vision_server 5, game_reader 4, coach_integration 3, docs 3, mc 3, modes 1.
- Ten frozen files carry 16 rows (``app/_game_lifecycle.py`` 1, ``app/_health_monitor.py`` 1,
  ``app/_overlay_manager.py`` 1, ``app/_remediation.py`` 1, ``app/_state_authority.py`` 1, ``core/game_snapshot.py`` 5,
  ``core/log_setup.py`` 1, ``core/moon_proxy.py`` 1, ``ops/rc_dev_runtime.py`` 1, ``ops/rc_supervisor.py`` 3):
  counted, never edited. Both cross-repo byte-pinned files carry one row each (``ops/loop/slots.py`` and
  ``ops/loop/winmutex.py``): counted, never edited. Three packaging-owned ``ops/launcher`` files carry 15 sites:
  counted only.

The sites are counted, not rewritten, on purpose: a mass edit that inserts a blank line above 608 class docstrings
across 355 files, a dozen of them frozen or byte-pinned, is churn that changes no behaviour (and D203 contradicts D211,
which the repo style follows). A NEW finding is a new class whose docstring follows the class line directly: that is
the repo style, so a new row here is expected and made on purpose.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_is_a_class_docstring_node`` re-reads every finding against the parsed source (the span is exactly
  one class docstring literal) and pins the multi-line, own-line-opener, raw-prefix, decorated and nested splits, so a
  site cannot change shape under a count that happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``).

Re-pinned at the s197 true-audit landing to the merged tree: 634 findings in 370 files (counts quoted above are
earlier measurements; the pinned constants below are authoritative).
S144-R-250: the new ``scripts/repair_rewind_tracked_seat.py`` adds two ``@dataclass`` class docstrings: 662
findings in 388 files (the lane base measured 660 in 387).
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

from tests._prod_census import held as _held
from tests._repo_walk import REPO_ROOT, relative_posix

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("ruff") is None,
    reason="ruff is not importable by this interpreter",
)

_RULE = "D203"

# repo-relative file -> exact production finding count.
_CENSUS = {
    'agents/_supervisor_ephemeral.py': 3,
    'agents/_supervisor_http.py': 5,
    'agents/agent0_gatekeeper/evaluator.py': 2,
    'agents/agent2_backend/db_migrate_kda.py': 1,
    'agents/agent2_backend/file_ingest.py': 1,
    'agents/agent2_backend/game_ingest.py': 1,
    'agents/agent4_coach_mentor/ui_applier.py': 1,
    'agents/agent7_context/input_parser.py': 4,
    'agents/agent7_context/ui_feedback.py': 3,
    'agents/agent7_context/warm_session.py': 2,
    'agents/daemon_slayer/_ability_amp_overrides.py': 2,
    'agents/daemon_slayer/_ability_base_overrides.py': 1,
    'agents/daemon_slayer/_ability_wiki_form_damage.py': 1,
    'agents/daemon_slayer/_ally_detonation_overrides.py': 1,
    'agents/daemon_slayer/_champion_cc_mitigation_overrides.py': 1,
    'agents/daemon_slayer/_champion_spell_shield_overrides.py': 1,
    'agents/daemon_slayer/_crit_chance_overrides.py': 1,
    'agents/daemon_slayer/_crit_conversion_overrides.py': 1,
    'agents/daemon_slayer/_effects_types.py': 4,
    'agents/daemon_slayer/_extra_shot_overrides.py': 1,
    'agents/daemon_slayer/_health_damage_coupling.py': 1,
    'agents/daemon_slayer/_item_caster_hp_proc.py': 1,
    'agents/daemon_slayer/_item_resist_grants.py': 1,
    'agents/daemon_slayer/_kit_penetration.py': 2,
    'agents/daemon_slayer/_mana_damage_coupling.py': 1,
    'agents/daemon_slayer/_passive_ally_grant_overrides.py': 1,
    'agents/daemon_slayer/_passive_as_lock_overrides.py': 1,
    'agents/daemon_slayer/_passive_as_overrides.py': 1,
    'agents/daemon_slayer/_passive_damage_overrides.py': 2,
    'agents/daemon_slayer/_passive_flat_mitigation_overrides.py': 1,
    'agents/daemon_slayer/_passive_heal_overrides.py': 1,
    'agents/daemon_slayer/_passive_health_overrides.py': 1,
    'agents/daemon_slayer/_passive_mitigation_overrides.py': 1,
    'agents/daemon_slayer/_passive_reflect_overrides.py': 1,
    'agents/daemon_slayer/_passive_resist_overrides.py': 1,
    'agents/daemon_slayer/_passive_revive_overrides.py': 1,
    'agents/daemon_slayer/_passive_shield_overrides.py': 1,
    'agents/daemon_slayer/_passive_survival_window_overrides.py': 1,
    'agents/daemon_slayer/_rank_mage.py': 2,
    'agents/daemon_slayer/_resist_damage_coupling.py': 1,
    'agents/daemon_slayer/_rune_flat_mitigation.py': 1,
    'agents/daemon_slayer/_rune_health_grants.py': 1,
    'agents/daemon_slayer/_rune_offense_grants.py': 1,
    'agents/daemon_slayer/_rune_resist_grants.py': 1,
    'agents/daemon_slayer/_rune_self_heal.py': 1,
    'agents/daemon_slayer/_rune_shield_grants.py': 1,
    'agents/daemon_slayer/_target_vulnerability_overrides.py': 1,
    'agents/daemon_slayer/abilities.py': 4,
    'agents/daemon_slayer/ability_dps.py': 3,
    'agents/daemon_slayer/ability_hps.py': 2,
    'agents/daemon_slayer/allyamp.py': 3,
    'agents/daemon_slayer/antitank.py': 3,
    'agents/daemon_slayer/augment_formula_eval.py': 1,
    'agents/daemon_slayer/burst.py': 4,
    'agents/daemon_slayer/cc_conditional.py': 1,
    'agents/daemon_slayer/cc_output.py': 3,
    'agents/daemon_slayer/cc_pairing.py': 2,
    'agents/daemon_slayer/cc_pressure.py': 2,
    'agents/daemon_slayer/combo.py': 2,
    'agents/daemon_slayer/data_loader.py': 1,
    'agents/daemon_slayer/dps.py': 1,
    'agents/daemon_slayer/dps_sweep.py': 2,
    'agents/daemon_slayer/dsp_live_consumers.py': 2,
    'agents/daemon_slayer/enemy_runes.py': 1,
    'agents/daemon_slayer/extendedduel.py': 3,
    'agents/daemon_slayer/fight_report.py': 1,
    'agents/daemon_slayer/focus_board.py': 4,
    'agents/daemon_slayer/hps.py': 5,
    'agents/daemon_slayer/kit_conversion.py': 1,
    'agents/daemon_slayer/mana_sim.py': 2,
    'agents/daemon_slayer/matchup.py': 1,
    'agents/daemon_slayer/mobility.py': 3,
    'agents/daemon_slayer/modifier_blocks.py': 1,
    'agents/daemon_slayer/objdamage.py': 3,
    'agents/daemon_slayer/onhit_dps.py': 1,
    'agents/daemon_slayer/recharge_ledger.py': 1,
    'agents/daemon_slayer/rune_procs.py': 1,
    'agents/daemon_slayer/scaling.py': 3,
    'agents/daemon_slayer/scenario_matrix.py': 2,
    'agents/daemon_slayer/self_shred.py': 1,
    'agents/daemon_slayer/server.py': 5,
    'agents/daemon_slayer/spike_markers.py': 2,
    'agents/daemon_slayer/summoners.py': 1,
    'agents/daemon_slayer/sustain.py': 3,
    'agents/daemon_slayer/threatrange.py': 3,
    'agents/daemon_slayer/waveclear.py': 3,
    'agents/daemon_slayer/zonecontrol.py': 3,
    'app/_game_lifecycle.py': 1,
    'app/_health_monitor.py': 1,
    'app/_overlay_manager.py': 1,
    'app/_remediation.py': 1,
    'app/_state_authority.py': 1,
    'coach_integration/_sr_prompt.py': 1,
    'coach_integration/archetype_dispatch.py': 1,
    'coach_integration/enemy_stats.py': 1,
    'coaches/_base_coach.py': 1,
    'coaches/aram_coach.py': 1,
    'coaches/arena_coach.py': 1,
    'coaches/brawl_coach.py': 1,
    'coaches/sr_coach.py': 1,
    'coaches/sr_user_builds.py': 1,
    'coaches/tft_coach.py': 1,
    'core/aram_item_interaction.py': 1,
    'core/archetype_mismatch.py': 1,
    'core/archetype_picks.py': 2,
    'core/augment_external_source.py': 3,
    'core/augment_recommender.py': 1,
    'core/auto_accept_pref.py': 2,
    'core/base_worker.py': 1,
    'core/benchmarks.py': 1,
    'core/build_order.py': 1,
    'core/build_order_precompute.py': 1,
    'core/build_planner/planner.py': 3,
    'core/build_planner/relax.py': 2,
    'core/build_planner/replan.py': 2,
    'core/build_planner/scoring.py': 1,
    'core/carry_benchmarks.py': 1,
    'core/coach_choices.py': 1,
    'core/coach_output.py': 1,
    'core/coaching_data_lock.py': 1,
    'core/coaching_payload.py': 3,
    'core/config_validator.py': 1,
    'core/daemon_slayer_client.py': 7,
    'core/damage_mix.py': 1,
    'core/data_retention.py': 2,
    'core/death_recap.py': 1,
    'core/decision_detector.py': 4,
    'core/disk_guard.py': 2,
    'core/draft_elo.py': 2,
    'core/edge_watcher.py': 2,
    'core/event_patterns.py': 1,
    'core/failed_load_gate.py': 1,
    'core/feature_policy.py': 1,
    'core/focus_board_live.py': 1,
    'core/game_snapshot.py': 5,
    'core/game_window.py': 1,
    'core/hot_reload.py': 2,
    'core/http_head_deadline.py': 2,
    'core/http_host_gate.py': 2,
    'core/laning_scenario_precompute.py': 1,
    'core/lcu_events.py': 2,
    'core/lcu_pool.py': 3,
    'core/live_event_hub.py': 3,
    'core/live_item_tape.py': 2,
    'core/live_session_recorder.py': 3,
    'core/liveclient_cache.py': 1,
    'core/log_rotation.py': 3,
    'core/log_scrub.py': 1,
    'core/log_setup.py': 1,
    'core/macro_context.py': 2,
    'core/macro_decision_tree.py': 1,
    'core/match_metrics.py': 1,
    'core/mayhem_augment_source.py': 1,
    'core/meta_crawl.py': 1,
    'core/metric_streamer.py': 1,
    'core/metrics_cache.py': 2,
    'core/minimap_blob_detect.py': 1,
    'core/minimap_districts.py': 2,
    'core/minimap_geometry.py': 1,
    'core/minimap_presence.py': 1,
    'core/moment_marks.py': 1,
    'core/moon_proxy.py': 1,
    'core/obs_frame_source.py': 1,
    'core/obs_publisher.py': 1,
    'core/obs_recorder.py': 2,
    'core/operator_notify.py': 4,
    'core/operator_rows.py': 1,  # S144-R-246: new file, class OperatorRows
    'core/post_game_rubric.py': 1,
    'core/post_game_score.py': 2,
    'core/provider_cascade.py': 4,
    'core/rank_tier_source.py': 2,
    'core/ranked_seasons.py': 1,
    'core/raw_documents.py': 1,
    'core/recycle_bin.py': 1,
    'core/replay_analysis.py': 3,
    'core/replay_camera.py': 4,
    'core/replay_roster.py': 3,
    'core/replay_seek.py': 2,
    'core/riot_api.py': 3,
    'core/riot_api_cache.py': 1,
    'core/rofl_archive.py': 5,
    'core/self_cast_log.py': 1,
    'core/sgp_client.py': 3,
    'core/shaper.py': 1,
    'core/skill_point_tracker.py': 2,
    'core/smoothed_rates_101qq.py': 2,
    'core/synergy_external_source.py': 2,
    'core/tft_stage_gate.py': 1,
    'core/tft_worker.py': 2,
    'core/theme.py': 1,
    'core/vision_tracker.py': 1,
    'core/vod_alignment.py': 1,
    'core/vod_retention.py': 2,
    'dashboard/_arm_confirm.py': 1,
    'dashboard/_context.py': 1,
    'dashboard/_lcu_inprocess.py': 1,
    'dashboard/_screen_read.py': 1,
    'dashboard/_state_builder.py': 1,
    'dashboard/api_schema.py': 6,
    'dashboard/routes_build_plan.py': 1,
    'dashboard/routes_cc_blended_ehp_threat.py': 1,
    'dashboard/routes_cc_conditional_pressure.py': 1,
    'dashboard/routes_cc_pairing.py': 1,
    'dashboard/routes_draft_elo.py': 1,
    'dashboard/routes_draft_score.py': 1,
    'dashboard/routes_ds_knobs.py': 1,
    'dashboard/routes_ds_profile.py': 1,
    'dashboard/routes_ds_relscore.py': 1,
    'dashboard/routes_ds_sweep.py': 1,
    'dashboard/routes_duo_synergy.py': 1,
    'dashboard/routes_events.py': 1,
    'dashboard/routes_peel_priority.py': 1,
    'dashboard/routes_scouting.py': 1,
    'dashboard/routes_spike_curve.py': 1,
    'dashboard/routes_tft.py': 1,
    'dashboard/routes_vision_calibrator.py': 1,
    'dashboard/server.py': 5,
    'dashboard/view_router_state.py': 2,  # RM-2238: +1, class TftViewMemo
    'docs/_overlap/tally_overlap.py': 1,
    'docs/_rsc_score/calibrate.py': 1,
    'docs/_rsc_score/calibrate_rep.py': 1,
    'game_reader/__init__.py': 1,
    'game_reader/poller.py': 1,
    'game_reader/snapshot_normalizer.py': 2,
    'lcu/draft_log.py': 1,
    'lcu/lcu_postgame_collector.py': 1,
    'lcu/lcu_pregame.py': 1,
    'lcu/lcu_rune_writer.py': 1,
    'lcu/lockfile_notice.py': 1,
    'lib/ddragon/fetch.py': 2,
    'lib/game_data/build.py': 2,
    'lib/game_data/fetch.py': 1,
    'lib/game_data/lua_text.py': 1,
    'lib/game_data/replay.py': 1,
    'lib/game_data/sources.py': 1,
    'lib/http/client.py': 6,
    'lib/modes.py': 1,
    'lib/scrapers/_base.py': 2,
    'lib/wiki_consent.py': 2,
    'mc/server.py': 3,
    'modes/shared_vision.py': 1,
    'ops/audit/ds_perm_swarm/consolidate.py': 2,
    'ops/audit/ds_perm_swarm/run_consolidate.py': 1,
    'ops/audit/item_ah_drift_check.py': 1,
    'ops/audit/item_pen_drift_check.py': 1,
    'ops/audit/item_prose_drift_check.py': 1,
    'ops/audit/p6g4_regen.py': 1,
    'ops/launcher/first_run.py': 3,
    'ops/launcher/service_host.py': 8,
    'ops/launcher/updater.py': 5,
    'ops/loop/adjudicator.py': 2,
    'ops/loop/executor.py': 5,
    'ops/loop/fleet_route.py': 2,
    'ops/loop/headless_env.py': 2,
    'ops/loop/inbox_tick.py': 1,
    'ops/loop/intents.py': 1,
    'ops/loop/interrupt.py': 1,
    'ops/loop/lane_launcher.py': 1,
    'ops/loop/lane_progress.py': 2,
    'ops/loop/proc_tree.py': 1,
    'ops/loop/slots.py': 1,
    'ops/loop/winmutex.py': 1,
    'ops/migrate/e_move_helpers.py': 2,
    'ops/phase3_setup.py': 1,
    'ops/rc_dev_runtime.py': 1,
    'ops/rc_incident_log.py': 1,
    'ops/rc_self_monitor.py': 1,
    'ops/rc_state_validator.py': 1,
    'ops/rc_supervisor.py': 3,
    'ops/rc_transactional_deploy.py': 3,
    'scripts/champion_drift_alerts.py': 1,
    'scripts/discover_champion_codes.py': 1,
    'scripts/fetch_external_tft_meta.py': 1,
    'scripts/fetch_tft_icons.py': 1,
    'scripts/patch_champion.py': 1,
    'scripts/precommit_pycompile.py': 1,
    'scripts/probe_missing_codes.py': 1,
    'scripts/repair_rewind_tracked_seat.py': 2,
    'scripts/retrofill_match_metrics.py': 1,
    'scripts/rewind_catchup.py': 3,
    'scripts/validate_build_data.py': 1,
    'scripts/wakeup_prune.py': 1,
    'tft/assets/icon_cache.py': 3,
    'tft/cv/ocr_fields.py': 2,
    'tft/cv/ocr_memory.py': 1,  # RM-2244: new file, class OcrMemory
    'tft/cv/profile.py': 1,
    'tft/engine/comps.py': 1,
    'tft/hud/publish.py': 2,  # TFT-2 s205: +1, class ScreenRead
    'tft/rounds/store.py': 5,
    'tft/setdata_infer.py': 1,
    'tft/sources/eog_file.py': 2,
    'tft/sources/recorder.py': 1,  # RM-2241: +1, class RoundRecorder
    'tft/sources/round_facts.py': 1,  # TFT-2 s205: new file, class RoundFacts
    'tft/sources/tft_log.py': 2,
    'tft/tft_ocr_reader.py': 1,
    'tft/tft_prompt.py': 1,
    'tft/tft_roll_odds.py': 1,
    'tft/tft_scouting.py': 3,
    'tft/tft_state_reader.py': 2,
    'tools/aram_raw_replay.py': 2,
    'tools/atlas_fonts.py': 2,
    'tools/backfill_match_ingest_misattribution.py': 1,
    'tools/build_icons.py': 1,
    'tools/build_installer_license.py': 2,
    'tools/build_portable.py': 1,
    'tools/build_python_embed.py': 3,
    'tools/build_shell.py': 2,
    'tools/champion_loadout_invariants.py': 2,
    'tools/champion_loadout_sweep_item_s8.py': 1,
    'tools/citation_audit.py': 1,
    'tools/console_flash_attribute.py': 1,
    'tools/console_flash_detector.py': 2,
    'tools/credential_history_scan.py': 1,
    'tools/credential_patterns.py': 1,
    'tools/daemon_slayer_cdragon_ratio_extract.py': 1,
    'tools/daemon_slayer_extract.py': 3,
    'tools/daemon_slayer_pickban_targets_generate.py': 1,
    'tools/daemon_slayer_wiki_stats_extract.py': 3,
    'tools/ddragon_mirror_refresh.py': 1,
    'tools/dependabot_lock_check.py': 2,
    'tools/desktop_e2e/backend.py': 1,
    'tools/desktop_e2e/harness.py': 1,
    'tools/desktop_e2e/rails.py': 6,
    'tools/drift_guard.py': 1,
    'tools/ds_cross_eval/probe_champion.py': 1,
    'tools/ds_feed_watch.py': 1,
    'tools/ds_keepalive.py': 1,
    'tools/ds_matchdb_mcp_server.py': 3,
    'tools/ds_patch_diff.py': 1,
    'tools/ds_wiki_staleness_check.py': 1,
    'tools/gated_frame_readback.py': 1,
    'tools/gated_g101_cs_cards.py': 1,
    'tools/gated_g103_cc_pressure.py': 1,
    'tools/gated_g232_layout_diff.py': 1,
    'tools/gated_g240_ratio_spot.py': 1,
    'tools/gated_g242_zoi_check.py': 1,
    'tools/gated_g311_cc_blended_chip.py': 1,
    'tools/gated_g314_tower_input.py': 1,
    'tools/gated_live_probe.py': 1,
    'tools/gated_lx06_events_check.py': 1,
    'tools/gated_lx11_minimap_check.py': 1,
    'tools/gated_tft_live_keys.py': 2,
    'tools/hotkey_listener.py': 2,
    'tools/ignored_prune_manifest.py': 1,
    'tools/inbox_responder.py': 2,
    'tools/inbox_responder_exec.py': 1,
    'tools/inbox_responder_export.py': 1,
    'tools/inbox_responder_procs.py': 2,
    'tools/inbox_responder_prompt.py': 2,
    'tools/inbox_responder_runner.py': 6,
    'tools/inbox_responder_spawn.py': 3,
    'tools/landing_sampler.py': 2,
    'tools/lane_doc_sections.py': 1,
    'tools/laning_verdict_information_probe.py': 1,
    'tools/lcu_push_watcher.py': 3,
    'tools/live_write_tracer.py': 2,
    'tools/liveclient_relay.py': 1,
    'tools/md_guard_selector.py': 1,
    'tools/outbound_reciprocity_check.py': 1,
    'tools/perf/release_qa.py': 1,
    'tools/perf/sampler.py': 1,
    'tools/perseus_sync.py': 1,
    'tools/phase_watcher.py': 2,
    'tools/precommit_gate.py': 3,
    'tools/ratchet_rules_union.py': 3,
    'tools/rc_facts.py': 1,
    'tools/regen_ranged_marksman_builds_item213.py': 3,
    'tools/repin_subagent_cli.py': 1,
    'tools/replay_build_order_validate.py': 2,
    'tools/replay_laning_verdict_validate.py': 2,
    'tools/replay_matchup_validate.py': 2,
    'tools/replay_roster_pull.py': 1,
    'tools/replay_session.py': 4,
    'tools/rewrite_sha_citations.py': 2,
    'tools/rm_id_registry.py': 5,
    'tools/rofl_archiver.py': 1,
    'tools/rofl_dedupe.py': 2,
    'tools/screen_agent.py': 2,
    'tools/shadow_archive_split.py': 1,
    'tools/sibling_name_sweep.py': 3,
    'tools/slice_orchestrator.py': 2,
    'tools/spec_watch.py': 1,
    'tools/stop_claim_gate.py': 8,
    'tools/unresolved_token_scan.py': 1,
    'tools/upstream_drift_check.py': 1,
    'vision_server/_config.py': 1,
    'vision_server/_http.py': 1,
    'vision_server/_inference.py': 1,
    'vision_server/_pool.py': 2,
}

# s205 landing (S144-R-250 plus the TFT-2 slice): re-measured on the merged tree
_TOTAL = 664
_FILES = 389
_TOP_DIRS = {
    'agents': 157,
    'app': 5,
    'coach_integration': 3,
    'coaches': 7,
    'core': 164,
    'dashboard': 35,
    'docs': 3,
    'game_reader': 4,
    'lcu': 5,
    'lib': 19,
    'mc': 3,
    'modes': 1,
    'ops': 56,
    'scripts': 15,
    'tft': 30,
    'tools': 152,
    'vision_server': 5,
}
_SPLITS = {
    "class_docstring": 664, "multi_line": 365, "opens_on_own_line": 28, "raw_prefix": 3, "decorated": 241,
    "nested": 2,
}

# The frozen files (counted, never edited), the cross-repo byte-pinned files and the launcher.
_FROZEN_ROWS = {
    "app/_game_lifecycle.py": 1, "app/_health_monitor.py": 1, "app/_overlay_manager.py": 1,
    "app/_remediation.py": 1, "app/_state_authority.py": 1, "core/game_snapshot.py": 5, "core/log_setup.py": 1,
    "core/moon_proxy.py": 1, "ops/rc_dev_runtime.py": 1, "ops/rc_supervisor.py": 3,
}
_FROZEN = {
    "main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
    "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/__init__.py", "app/_loop.py", "app/_health_monitor.py",
    "app/_remediation.py", "app/_state_authority.py", "app/_overlay_manager.py", "app/_game_lifecycle.py",
}
_BYTE_PINNED = {"ops/loop/slots.py", "ops/loop/winmutex.py"}
_BYTE_PINNED_ROWS = {"ops/loop/slots.py": 1, "ops/loop/winmutex.py": 1}
_LAUNCHER_ROWS = {
    "ops/launcher/first_run.py": 3, "ops/launcher/service_host.py": 8, "ops/launcher/updater.py": 5,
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


def _prod_diagnostics() -> list[tuple[str, dict]]:
    """(file, raw ruff diagnostic) of every production finding, sorted by file and position."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]))
        if rel in held:
            out.append((rel, d))
    return sorted(out, key=lambda t: (t[0], t[1]["location"]["row"], t[1]["location"]["column"]))


def _top_dir(rel: str) -> str:
    return rel.split("/", maxsplit=1)[0] if "/" in rel else "<root>"


def _class_docstrings(tree: ast.Module) -> dict[int, tuple[ast.ClassDef, ast.Constant, bool]]:
    """Every class docstring literal in the file, keyed by the row it starts on: (class, literal, is nested)."""
    nested: set[int] = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            nested.update(id(ch) for ch in n.body if isinstance(ch, ast.ClassDef))
    out: dict[int, tuple[ast.ClassDef, ast.Constant, bool]] = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.ClassDef) and n.body:
            first = n.body[0]
            if (
                isinstance(first, ast.Expr)
                and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)
            ):
                out[first.value.lineno] = (n, first.value, id(n) in nested)
    return out


def _char_col(line: str, byte_offset: int) -> int:
    """The 0-based character column of an AST UTF-8 byte offset (ruff reports character columns)."""
    return len(line.encode("utf-8")[:byte_offset].decode("utf-8"))


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _ in _prod_diagnostics())
    assert dict(actual) == _CENSUS, (
        "production census of class docstrings that directly follow the class line moved: a new finding is a new "
        "class whose docstring has no blank line above it (the repo style: add a row here on purpose); "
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


def test_every_site_is_a_class_docstring_node():
    """Each finding is exactly one class docstring literal (same span as the AST node); the shape splits are exact."""
    trees: dict[str, tuple[dict, list[str]]] = {}
    splits: Counter = Counter()
    total = 0
    for rel, d in _prod_diagnostics():
        total += 1
        start, end = d["location"], d["end_location"]
        if rel not in trees:
            text = (REPO_ROOT / rel).read_text(encoding="utf-8")
            trees[rel] = (_class_docstrings(ast.parse(text)), text.splitlines())
        owners, lines = trees[rel]
        hit = owners.get(start["row"])
        assert hit is not None, f"{rel}:{start['row']}: the finding does not start a class docstring literal"
        owner, const, is_nested = hit
        assert end["row"] == const.end_lineno, f"{rel}:{start['row']}: the finding ends off the docstring"
        assert start["column"] - 1 == _char_col(lines[start["row"] - 1], const.col_offset), (
            f"{rel}:{start['row']}: the finding starts off the docstring"
        )
        splits["class_docstring"] += 1
        splits["multi_line"] += const.end_lineno > const.lineno
        splits["opens_on_own_line"] += not const.value.split("\n", 1)[0].strip()
        splits["raw_prefix"] += lines[start["row"] - 1][start["column"] - 1] in ("r", "R")
        splits["decorated"] += bool(owner.decorator_list)
        splits["nested"] += is_nested
    assert total == _TOTAL
    assert {k: splits.get(k, 0) for k in _SPLITS} == _SPLITS


def test_the_d203_rule_stays_unselected():
    """Pinned as a census BECAUSE ruff.toml never selects it; if it is selected, ruff itself enforces the rule."""
    cfg = tomllib.loads((REPO_ROOT / "ruff.toml").read_text(encoding="utf-8"))
    selected = cfg["lint"]["select"]
    assert not [s for s in selected if s in ("ALL", "D") or s.startswith("D2")], (
        "D203 is selected: retire this census for the rule gate"
    )


def test_census_files_report_the_same_total_directly():
    """A run over just the census files (no walk, no filter) reports the pinned total."""
    found = _ruff(sorted(_CENSUS))
    assert len(found) == _TOTAL


def test_probe_flags_a_class_docstring_with_no_blank_line_above_but_not_the_near_misses():
    """Positive control: the rule sees a class docstring right under the class line, and not the near misses."""
    src = (
        "class Tight:\n"
        '    """Summary."""\n'  # D203: no blank line between the class line and its docstring
        "\n"
        "\n"
        "class Spaced:\n"
        "\n"
        '    """Summary."""\n'  # clean for D203: one blank line above
        "\n"
        "\n"
        "def not_a_class():\n"
        '    """Summary."""\n'  # clean: D203 reads class docstrings only
        "\n"
        "\n"
        "class NoDoc:\n"
        "    x = 1\n"  # clean: no docstring
    )
    found = _ruff(["--stdin-filename", "probe.py", "-"], stdin=src)
    assert [d["location"]["row"] for d in found] == [2]
