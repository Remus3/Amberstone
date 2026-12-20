"""S144-P-855 - ruff PLC0415 (an ``import`` that is not at the top level of the file) is pinned as an exact production census.

Measured 2026-11-13 with ``ruff --isolated --target-version py39 --select PLC0415`` over every tracked ``.py`` that is
not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite:
1264 findings in 320 files (one rule, so one row per file). ``ruff.toml`` selects only E, F, I, UP, B and BLE, so the
pylint ``import-outside-top-level`` rule never runs. The census counts the findings ruff reports with noqa honored: 82
production lines in 35 files already carry ``# noqa: PLC0415`` (a grep count, measured the same day) and are NOT in it.
It is a stable rule on the pinned ruff (no preview flag is needed).

What the sites are, so a reader does not have to re-derive them:

- Ruff anchors one finding on the whole ``import`` / ``from ... import`` statement (all 1264: the span is exactly the
  statement node, start and end).
- Every site is inside a function body: none at module level inside an ``if`` / ``try``, none in a class body. 284 are
  in a method, 5 in a function nested in another function, 15 in an ``async def``; 631 sit under a ``try`` and 210
  under an ``if``; none is under an ``if __name__`` guard.
- 253 are ``import x``, 1011 are ``from x import y`` (62 of them relative); none is a star import; 38 statements
  span more than one line.
- By top-level directory: dashboard 279, core 240, tools 196, agents 117, coaches 102, ops 93, tft 92, coach_integration
  27, vision_server 21, root 20, lcu 18, app 17, scripts 15, modes 10, game_reader 9 and lib 8.
- They are the lazy imports this codebase uses: to break import cycles, to keep optional or heavy dependencies off
  the start-up path, and to let a ``try`` degrade when a module is absent. ``agents/_supervisor_http.py`` (34),
  ``dashboard/_deterministic_coaching.py`` (29), ``dashboard/routes_state.py`` and ``dashboard/routes_tft.py`` (27
  each) carry the most.
- Eight frozen files carry rows (``main.py`` 5, ``app/_game_lifecycle.py`` 11, ``app/_state_authority.py`` 4,
  ``app/__init__.py`` 2, ``core/log_setup.py`` 2, ``core/moon_proxy.py`` 3, ``lcu/lcu_client.py`` 3,
  ``ops/rc_supervisor.py`` 10) and both cross-repo byte-pinned files (``ops/loop/slots.py`` 1, ``ops/loop/winmutex.py``
  2): counted, never edited. Three packaging-owned ``ops/launcher`` files carry 28 sites: counted only.

The sites are counted, not hoisted, on purpose: moving a lazy import to module level changes import order and can
re-create the cycle or start-up cost the lazy form avoids, and a hoist that "works" in a test can fail in a frozen
start-up path. A NEW finding is a new function-local import: keep it only if one of the reasons above holds, and add
a row here on purpose.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_is_an_import_statement_inside_a_function`` re-reads every finding against the parsed source (the
  span is exactly one ``import`` statement and it sits inside a function) and pins the kind, relative, method, nested,
  async, try, if and multi-line splits, so a site cannot change shape under a count that happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``).

Re-pinned at the s180 repo landing to the merged tree: 1271 findings in 323 files (counts quoted above are the original measurement; the pinned constants below are authoritative).
Re-pinned at the s182 Comp Book merge: ``dashboard/routes_tft.py`` 27 -> 26 (the planner route no longer imports ``recommend`` under its live-lobby ``if``, ruling R7), 1270 findings.

Re-pinned at the s197 true-audit landing to the merged tree: 1266 findings in 325 files (counts quoted above are
earlier measurements; the pinned constants below are authoritative).
S144-Q-236 (queue cycle 535): the ``under_if`` split 203 -> 202. ``dashboard/routes_ds_knobs.py`` ``_get_snapshot`` now
imports ``DataSnapshot`` past its patch-flip check instead of under ``if _SNAPSHOT is None``; the file's count is unchanged.
S144-Q-488 (queue cycle 546): +1, 1267 findings. ``tools/replay_pickban_validate.py`` ``_current_patch`` imports
``is_patch_name`` in the function for the reason its ``_write_report`` gives (a script run has tools/ on sys.path);
``from`` 1019 -> 1020, ``in_function`` 1266 -> 1267, ``tools`` 202 -> 203.
RM-2090: +1, 1269 findings in 326 files. ``tools/precommit_gate.py`` ``_blocks_bare_py`` imports ``bare_py_command``
only on a Claude Bash call that names a .py file, so a git hook never depends on it.
S144-R-92: -1, 1267 findings. ``tft/tft_vision_reader.py`` ``_extract`` no longer imports ``moon_proxy``.
S144-R-93: +1, 1268 findings. ``tft/tft_live_analysis.py`` ``_reader_table`` imports the reader in the function, as
``_reader_pace`` beside it does: an absent reader leaves the gate unrated.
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

_RULE = "PLC0415"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    'agents/_supervisor_common.py': 3,
    'agents/_supervisor_ephemeral.py': 1,
    'agents/_supervisor_http.py': 34,
    'agents/agent1_lead/scheduler.py': 1,
    'agents/agent2_backend/ws_server.py': 2,
    'agents/agent7_context/input_parser.py': 1,
    'agents/agent7_context/warm_session.py': 2,
    'agents/daemon_slayer/_hsp_amp.py': 2,
    'agents/daemon_slayer/_item_ally_grant.py': 1,
    'agents/daemon_slayer/_passive_damage_overrides.py': 1,
    'agents/daemon_slayer/_passive_heal_overrides.py': 1,
    'agents/daemon_slayer/_passive_resist_overrides.py': 1,
    'agents/daemon_slayer/_passive_shield_overrides.py': 1,
    'agents/daemon_slayer/_rank_mage.py': 1,
    'agents/daemon_slayer/ability_dps.py': 2,
    'agents/daemon_slayer/antitank.py': 1,
    'agents/daemon_slayer/augments.py': 1,
    'agents/daemon_slayer/boot_utility.py': 1,
    'agents/daemon_slayer/burst.py': 4,
    'agents/daemon_slayer/dps.py': 15,
    'agents/daemon_slayer/ehp.py': 20,
    'agents/daemon_slayer/hps.py': 1,
    'agents/daemon_slayer/onhit_dps.py': 1,
    'agents/daemon_slayer/rank.py': 2,
    'agents/daemon_slayer/server.py': 2,
    'agents/daemon_slayer/spike_markers.py': 2,
    'agents/daemon_slayer/ult_rates.py': 1,
    'agents/supervisor.py': 11,
    'app/__init__.py': 2,
    'app/_game_lifecycle.py': 11,
    'app/_state_authority.py': 4,
    'coach_integration/_coach.py': 21,
    'coach_integration/_sr_prompt.py': 1,
    'coach_integration/archetype_dispatch.py': 3,
    'coach_integration/enemy_stats.py': 2,
    'coaches/_adaptation_common.py': 1,
    'coaches/_base_coach.py': 15,
    'coaches/adaptation_hint_cli.py': 7,
    'coaches/aram_coach.py': 23,
    'coaches/aram_team_analyzer.py': 4,
    'coaches/arena_coach.py': 26,
    'coaches/brawl_coach.py': 13,
    'coaches/champ_select_coach.py': 3,
    'coaches/experimental_builder.py': 3,
    'coaches/feedback.py': 2,
    'coaches/replay_coach.py': 2,
    'coaches/sr_user_builds.py': 1,
    'coaches/tft_coach.py': 1,
    'core/aftergame_summary.py': 1,
    'core/anthropic_client.py': 2,
    'core/archetype_mismatch.py': 2,
    'core/arena_coach_shadow.py': 2,
    'core/build_order.py': 3,
    'core/build_order_precompute.py': 4,
    'core/build_order_variants.py': 2,
    'core/build_planner/fed_threat.py': 2,
    'core/build_planner/scoring.py': 1,
    'core/build_planner/situational.py': 2,
    'core/cc_blended_ehp_context.py': 1,
    'core/cc_conditional_impact_context.py': 1,
    'core/champ_select_advisor_deterministic.py': 3,
    'core/champion_fallback.py': 2,
    'core/daemon_slayer_client.py': 10,
    'core/data_retention.py': 4,
    'core/death_recap.py': 4,
    'core/decision_detector.py': 1,
    'core/defensive_picks.py': 2,
    'core/disk_guard.py': 1,
    'core/draft_score.py': 4,
    'core/ds_antitank_hint.py': 2,
    'core/ds_capability_gap.py': 6,
    'core/enemy_cc_threat_context.py': 1,
    'core/event_patterns.py': 1,
    'core/feature_policy.py': 1,
    'core/focus_board_live.py': 3,
    'core/highlight_reel.py': 2,
    'core/hot_reload.py': 2,
    'core/hotkeys.py': 1,
    'core/laning_scenario_precompute.py': 1,
    'core/laning_verdicts.py': 1,
    'core/lcu_events.py': 1,
    'core/live_event_deriver.py': 1,
    'core/live_event_hub.py': 1,
    'core/live_item_tape.py': 2,
    'core/live_item_tape_store.py': 1,
    'core/live_metrics.py': 1,
    'core/live_session_recorder.py': 5,
    'core/liveclient_cache.py': 7,
    'core/log_retention.py': 1,
    'core/log_setup.py': 2,
    'core/match_db.py': 1,
    'core/metrics_cache.py': 2,
    'core/minimap_blob_detect.py': 13,
    'core/minimap_identity.py': 4,
    'core/moment_marks.py': 1,
    'core/moon_proxy.py': 3,
    'core/obs_frame_source.py': 4,
    'core/obs_publisher.py': 2,
    'core/obs_recorder.py': 12,
    'core/ops_panels.py': 7,
    'core/recycle_bin.py': 6,
    'core/resource_manager.py': 4,
    'core/rofl_archive.py': 1,
    'core/rofl_stats_backfill.py': 5,
    'core/screen_grab.py': 3,
    'core/self_cast_log.py': 2,
    'core/smoothed_rates_101qq.py': 2,
    'core/sr_aram_worker.py': 5,
    'core/tft_worker.py': 9,
    'core/vision_atlas_precompute.py': 4,
    'core/vision_fusion.py': 1,
    'core/vision_profiles.py': 8,
    'core/vision_routing.py': 8,
    'core/vision_template_match.py': 6,
    'core/vision_tesseract.py': 20,
    'core/vision_tracker.py': 2,
    'core/vod_retention.py': 4,
    'core/ward_producer.py': 1,
    'core/zoi_influence.py': 4,
    'dashboard/_champ_select_deterministic.py': 3,
    'dashboard/_deterministic_coaching.py': 29,
    'dashboard/_dispatch.py': 2,
    'dashboard/_handler.py': 4,
    'dashboard/_lcu_inprocess.py': 2,
    'dashboard/_liveclient.py': 3,
    'dashboard/_party_mains.py': 3,
    'dashboard/_phase3_local.py': 1,
    'dashboard/_screen_read.py': 2,
    'dashboard/_state_builder.py': 17,
    'dashboard/_vision_watchdog.py': 2,
    'dashboard/_writers.py': 2,
    'dashboard/builders.py': 6,
    'dashboard/builders_home.py': 6,
    'dashboard/builders_last_match.py': 2,
    'dashboard/builders_lcu_enrich.py': 2,
    'dashboard/routes_adaptive_summoners.py': 1,
    'dashboard/routes_aram_balance.py': 1,
    'dashboard/routes_build_plan.py': 10,
    'dashboard/routes_cc_blended_ehp_threat.py': 2,
    'dashboard/routes_cc_conditional_pressure.py': 1,
    'dashboard/routes_cc_pairing.py': 1,
    'dashboard/routes_coach.py': 16,
    'dashboard/routes_damage_mix.py': 2,
    'dashboard/routes_diag.py': 9,
    'dashboard/routes_draft_score.py': 5,
    'dashboard/routes_ds_combo.py': 2,
    'dashboard/routes_ds_knobs.py': 5,
    'dashboard/routes_ds_matchup.py': 1,
    'dashboard/routes_ds_profile.py': 8,
    'dashboard/routes_ds_relscore.py': 4,
    'dashboard/routes_ds_shape.py': 3,
    'dashboard/routes_ds_statcheck.py': 3,
    'dashboard/routes_ds_sweep.py': 3,
    'dashboard/routes_last_match.py': 2,
    'dashboard/routes_loadout.py': 10,
    'dashboard/routes_lobby_aux.py': 1,
    'dashboard/routes_metrics.py': 2,
    'dashboard/routes_moon_sync.py': 1,
    'dashboard/routes_peel_priority.py': 3,
    'dashboard/routes_pickban.py': 4,
    'dashboard/routes_post_game_wpa.py': 1,
    'dashboard/routes_recordings.py': 1,
    'dashboard/routes_replay_events.py': 1,
    'dashboard/routes_spike_curve.py': 3,
    'dashboard/routes_spike_markers.py': 2,
    'dashboard/routes_sr_draft.py': 2,
    'dashboard/routes_sr_user_builds.py': 3,
    'dashboard/routes_state.py': 28,
    'dashboard/routes_team_context.py': 6,
    'dashboard/routes_tft.py': 25,
    'dashboard/routes_vision_calibrator.py': 1,
    'dashboard/server.py': 10,
    'game_reader/poller.py': 3,
    'game_reader/snapshot_normalizer.py': 6,
    'item_advisor.py': 1,
    'lcu/lcu_client.py': 3,
    'lcu/lcu_postgame_collector.py': 9,
    'lcu/lcu_pregame.py': 3,
    'lcu/lcu_rune_writer.py': 5,
    'lib/rewind_live_writer.py': 8,
    'main.py': 5,
    'mission_control.py': 2,
    'modes/shared_vision.py': 10,
    'ops/audit/ds_perm_swarm/build_aram_archetype_override.py': 1,
    'ops/audit/ds_perm_swarm/build_marksman_offclass_exempt.py': 1,
    'ops/audit/ds_perm_swarm/dsp10_pass2_verify.py': 8,
    'ops/audit/ds_perm_swarm/live_flip_eyeball.py': 8,
    'ops/audit/ds_perm_swarm/rf4_verify.py': 10,
    'ops/audit/item_ah_drift_check.py': 1,
    'ops/audit/item_pen_drift_check.py': 2,
    'ops/audit/item_prose_drift_check.py': 1,
    'ops/audit/lolmath_ds_sweep/g5_live_rank_probe.py': 1,
    'ops/launcher/first_run.py': 5,
    'ops/launcher/service_host.py': 19,
    'ops/launcher/updater.py': 4,
    'ops/loop/adjudicator.py': 1,
    'ops/loop/executor.py': 6,
    'ops/loop/interrupt.py': 1,
    'ops/loop/lane_run_ledger.py': 1,
    'ops/loop/proc_tree.py': 10,
    'ops/loop/slots.py': 1,
    'ops/loop/winmutex.py': 2,
    'ops/rc_self_monitor.py': 2,
    'ops/rc_state_validator.py': 1,
    'ops/rc_supervisor.py': 10,
    'performance_tracker.py': 11,
    'role_profiles.py': 1,
    'scripts/build_carry_benchmarks.py': 1,
    'scripts/build_champ_kda.py': 1,
    'scripts/extract_champion_profiles.py': 1,
    'scripts/fetch_cdragon_pbe.py': 1,
    'scripts/fetch_tft_icons.py': 1,
    'scripts/postmortem_analyze.py': 1,
    'scripts/repair_tft_match_rows.py': 4,
    'scripts/rewind_catchup.py': 1,
    'scripts/rewind_scraper.py': 1,
    'tft/assets/icon_cache.py': 2,
    'tft/cv/layout.py': 1,
    'tft/cv/ocr_fields.py': 11,
    'tft/rounds/ground_truth.py': 1,
    'tft/tft_coach_engine.py': 12,
    'tft/tft_data.py': 3,
    'tft/tft_final_board.py': 6,
    'tft/tft_live_analysis.py': 17,
    'tft/tft_ocr_reader.py': 9,
    'tft/tft_placement.py': 2,
    'tft/tft_roll_odds.py': 2,
    'tft/tft_scouting.py': 5,
    'tft/tft_standalone.py': 5,
    'tft/tft_state_reader.py': 11,
    'tft/tft_vision_reader.py': 5,
    'tools/backfill_home_items_from_rewind.py': 1,
    'tools/backup_irreplaceable.py': 1,
    'tools/bootstrap_env_check.py': 2,
    'tools/build_installer_license.py': 1,
    'tools/build_python_embed.py': 2,
    'tools/calibrate_vision.py': 1,
    'tools/champion_loadout_align.py': 2,
    'tools/champion_loadout_autogen.py': 1,
    'tools/champion_loadout_cleanup_pollution_item213.py': 1,
    'tools/champion_loadout_collapse_to_paths.py': 1,
    'tools/champion_loadout_invariants.py': 1,
    'tools/champion_loadout_validate_meta.py': 2,
    'tools/ci_watchdog.py': 3,
    'tools/compare_101qq_vs_ddragon.py': 1,
    'tools/desktop_e2e/harness.py': 1,
    'tools/desktop_e2e/rails.py': 1,
    'tools/ds_block_scanner.py': 2,
    'tools/ds_feed_index.py': 2,
    'tools/ds_feed_watch.py': 3,
    'tools/ds_matchdb_mcp_server.py': 1,
    'tools/ds_wiki_staleness_check.py': 3,
    'tools/freeze_witness.py': 1,
    'tools/gated_b29_window_parity.py': 9,
    'tools/gated_ds_flag_eyeball.py': 3,
    'tools/gated_frame_readback.py': 1,
    'tools/gated_g238_top_pick_flip.py': 7,
    'tools/gated_g240_ratio_spot.py': 3,
    'tools/gated_g303_variant_reach.py': 4,
    'tools/gated_g313_mayhem_aug.py': 3,
    'tools/gated_g412_capgap_chip.py': 2,
    'tools/gated_g416_counter_chips.py': 7,
    'tools/gated_g417_onhit_render.py': 2,
    'tools/gated_g418_jhin_lethality.py': 2,
    'tools/gated_g419_cache_freeze.py': 2,
    'tools/gated_g423_base_capture.py': 4,
    'tools/gated_g424_calib_ready.py': 4,
    'tools/gated_g426_pgr_edge.py': 1,
    'tools/gated_g704_st_census.py': 1,
    'tools/gated_live_probe.py': 2,
    'tools/gated_lx03_session_check.py': 1,
    'tools/gated_lx04_cast_check.py': 1,
    'tools/gated_lx05_tape_check.py': 2,
    'tools/gated_lx06_events_check.py': 1,
    'tools/gated_lx11_minimap_check.py': 1,
    'tools/gated_tft_lt02r.py': 2,
    'tools/gated_y01_chain_report.py': 1,
    'tools/gen_archmap.py': 1,
    'tools/hz_mismatch_diagnose.py': 1,
    'tools/inbox_responder_runner.py': 1,
    'tools/keybind_listener.py': 1,
    'tools/landing_sampler.py': 2,
    'tools/laning_verdict_information_probe.py': 1,
    'tools/lcu_agent.py': 1,
    'tools/live_flip_watcher.py': 3,
    'tools/live_write_tracer.py': 1,
    'tools/moon_sync_poller.py': 1,
    'tools/outbound_reciprocity_check.py': 2,
    'tools/phase_watcher.py': 6,
    'tools/precommit_gate.py': 1,
    'tools/progress_watch.py': 3,
    'tools/rc_facts.py': 10,
    'tools/recover_match_via_match_v5.py': 1,
    'tools/regen_ranged_marksman_builds_item213.py': 5,
    'tools/repair_spend_ledger.py': 3,
    'tools/replay_build_order_validate.py': 4,
    'tools/replay_laning_verdict_validate.py': 5,
    'tools/replay_matchup_validate.py': 3,
    'tools/replay_pickban_validate.py': 2,
    'tools/replay_roster_pull.py': 1,
    'tools/rofl_archiver.py': 1,
    'tools/run_packaged_smoke.py': 1,
    'tools/run_phase2_perf.py': 15,
    'tools/run_phase2_smoke.py': 1,
    'tools/screen_agent.py': 4,
    'tools/session_checklist.py': 1,
    'tools/shadow_archive_split.py': 1,
    'tools/sibling_name_sweep.py': 1,
    'tools/slice_orchestrator.py': 1,
    'tools/slot_bucket_audit.py': 2,
    'tools/spec_watch.py': 1,
    'tools/tft_cv_accuracy.py': 2,
    'tools/timeline_ingest.py': 1,
    'tools/truth_gate.py': 1,
    'tools/unresolved_token_scan.py': 1,
    'tools/upstream_drift_check.py': 7,
    'tools/vision_atlas_validate.py': 3,
    'vision_server/__init__.py': 1,
    'vision_server/_config.py': 1,
    'vision_server/_frame.py': 8,
    'vision_server/_inference.py': 6,
    'vision_server/_reap.py': 3,
    'vision_server/_stats.py': 1,
    'web_dashboard.py': 1,
}

# s201 landing merge: re-measured on the merged tree of the seven s144 lanes
_TOTAL = 1262  # S144-T-2862: -1 tools/cost_health_watchdog.py percentile; s185 C48: -1 dashboard/builders.py; s185 C55 merge: +2 from C56 (dashboard/server.py tls_pair_paths, dashboard/_phase3_local.py kda_trends)
_FILES = 324
_TOP_DIRS = {
    '<root>': 21,
    'agents': 116,
    'app': 17,
    'coach_integration': 27,
    'coaches': 101,
    'core': 241,
    'dashboard': 269,
    'game_reader': 9,
    'lcu': 20,
    'lib': 8,
    'modes': 10,
    'ops': 96,
    'scripts': 12,
    'tft': 92,
    'tools': 203,
    'vision_server': 20,
}
# s144 S144-Q-544: under_if 202 -> 205 (three coaches import the stamp writer once the write landed).
_SPLITS = {
    "import": 245, "from": 1017, "relative": 60, "in_function": 1262, "method": 288, "nested": 5,
    "async": 15, "under_try": 621, "under_if": 197, "multiline": 40,
}

# The frozen files (counted, never edited) and the cross-repo byte-pinned files (counted, never edited).
_FROZEN_ROWS = {
    "app/__init__.py": 2, "app/_game_lifecycle.py": 11, "app/_state_authority.py": 4, "core/log_setup.py": 2,
    "core/moon_proxy.py": 3, "lcu/lcu_client.py": 3, "main.py": 5, "ops/rc_supervisor.py": 10,
}
_FROZEN = {
    "main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
    "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/__init__.py", "app/_loop.py", "app/_health_monitor.py",
    "app/_remediation.py", "app/_state_authority.py", "app/_overlay_manager.py", "app/_game_lifecycle.py",
}
_BYTE_PINNED_ROWS = {"ops/loop/slots.py": 1, "ops/loop/winmutex.py": 2}
_LAUNCHER_ROWS = {"ops/launcher/first_run.py": 5, "ops/launcher/service_host.py": 19, "ops/launcher/updater.py": 4}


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


def _import_at(tree: ast.Module, row: int, col0: int) -> ast.stmt:
    """The one import statement that starts at (row, col0)."""
    hits = [
        n for n in ast.walk(tree)
        if isinstance(n, (ast.Import, ast.ImportFrom)) and n.lineno == row and n.col_offset == col0
    ]
    assert len(hits) == 1, f"line {row} col {col0}: expected exactly one import statement, got {len(hits)}"
    return hits[0]


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _ in _prod_diagnostics())
    assert dict(actual) == _CENSUS, (
        "production census of function-local imports moved: a new finding is a new lazy import (keep it only for a "
        "cycle, an optional dependency or start-up cost, and add a row here); a missing one means the row is stale. "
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
    """Frozen, byte-pinned and launcher rows are counted by name and never edited."""
    assert {rel: n for rel, n in _CENSUS.items() if rel in _FROZEN} == _FROZEN_ROWS
    assert {rel: n for rel, n in _CENSUS.items() if rel in _BYTE_PINNED_ROWS} == _BYTE_PINNED_ROWS
    assert {rel: n for rel, n in _CENSUS.items() if rel.startswith("ops/launcher/")} == _LAUNCHER_ROWS


def test_every_site_is_an_import_statement_inside_a_function():
    """Each finding is exactly one import statement inside a function; the shape splits are exact."""
    trees: dict[str, ast.Module] = {}
    splits: Counter = Counter()
    total = 0
    for rel, d in _prod_diagnostics():
        total += 1
        start, end = d["location"], d["end_location"]
        if rel not in trees:
            tree = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))
            for parent in ast.walk(tree):
                for child in ast.iter_child_nodes(parent):
                    child._rc_parent = parent
            trees[rel] = tree
        node = _import_at(trees[rel], start["row"], start["column"] - 1)
        assert (node.end_lineno, node.end_col_offset) == (end["row"], end["column"] - 1), (
            f"{rel}:{start['row']} the finding does not span exactly the import statement"
        )
        ancestors = list(_ancestors(node))
        fns = [a for a in ancestors if isinstance(a, (ast.FunctionDef, ast.AsyncFunctionDef))]
        splits["import"] += isinstance(node, ast.Import)
        splits["from"] += isinstance(node, ast.ImportFrom)
        splits["relative"] += isinstance(node, ast.ImportFrom) and node.level > 0
        splits["star"] += isinstance(node, ast.ImportFrom) and any(a.name == "*" for a in node.names)
        splits["in_function"] += bool(fns)
        splits["method"] += bool(fns) and isinstance(fns[0]._rc_parent, ast.ClassDef)
        splits["nested"] += len(fns) > 1
        splits["async"] += bool(fns) and isinstance(fns[0], ast.AsyncFunctionDef)
        splits["under_try"] += any(isinstance(a, ast.Try) for a in ancestors)
        splits["under_if"] += any(isinstance(a, ast.If) for a in ancestors)
        splits["main_guard"] += any(_is_main_guard(a) for a in ancestors)
        splits["multiline"] += node.end_lineno != node.lineno
    assert total == _TOTAL
    assert {k: splits.get(k, 0) for k in _SPLITS} == _SPLITS


def test_the_plc0415_rule_stays_unselected():
    """Pinned as a census BECAUSE ruff.toml never selects it; if it is selected, ruff itself enforces the rule."""
    cfg = tomllib.loads((REPO_ROOT / "ruff.toml").read_text(encoding="utf-8"))
    selected = cfg["lint"]["select"]
    assert not [s for s in selected if s in ("ALL", "PL", "PLC") or s.startswith("PLC04")], (
        "PLC0415 is selected: retire this census for the rule gate"
    )


def test_census_files_report_the_same_total_directly():
    """A run over just the census files (no walk, no filter) reports the pinned total."""
    found = _ruff(sorted(_CENSUS))
    assert len(found) == _TOTAL


def test_probe_flags_function_local_imports_but_not_the_near_misses():
    """Positive control: the rule sees an import inside a function or method, and not a top-level one."""
    src = (
        "from __future__ import annotations\n"
        "import os\n"  # clean: top level
        "def f():\n"
        "    import json\n"  # PLC0415
        "    from pathlib import Path\n"  # PLC0415
        "    return json, Path, os\n"
        "class C:\n"
        "    def m(self):\n"
        "        import re\n"  # PLC0415
        "        return re\n"
    )
    found = _ruff(["--stdin-filename", "probe.py", "-"], stdin=src)
    assert sorted(d["location"]["row"] for d in found) == [4, 5, 9]
