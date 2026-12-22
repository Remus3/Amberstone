"""S144-P-851 - ruff ANN202 (a private function with no return type annotation) is pinned as an exact production census.

Measured 2026-11-12 with ``ruff --isolated --target-version py39 --select ANN202`` over every tracked ``.py`` that is
not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite:
1543 findings in 348 files, re-pinned at the s180 repo landing (one rule, so one row per file). ``ruff.toml`` selects only E, F, I, UP, B and BLE, so the
flake8-annotations family never runs for this rule; its siblings ANN201 (S144-P-849), ANN204 (S144-P-774), ANN205 /
ANN206 (S144-P-760) and ANN002 / ANN003 (S144-P-801) each have a census, ANN202 had none. It is a stable rule (no
preview flag is needed).

What the sites are, so a reader does not have to re-derive them:

- Ruff anchors one finding on the NAME token of a ``def`` (or ``async def``) that has no ``->`` annotation, on the
  ``def`` line. 1540 are plain ``def`` and 3 are ``async def``; 180 are methods and 174 are nested functions
  (a closure or callback anywhere inside another function, 3 of them methods of a class defined in a function: ruff
  treats those as private whatever the name).
- 1366 carry a leading-underscore name and 177 carry a public name (159 are a method or a nested
  function, 18 are module-level functions that ruff still sees as private: every function of a private module such as
  ``_ability_base_overrides.py``, or a name a literal ``__all__`` leaves out); 25 are decorated.
- 1317 contain a ``return <value>`` of their own and 226 never return a value; 37 hold a ``yield`` in their own body.
- Frozen files carry rows (``app/__init__.py`` 19, ``main.py`` 4, ``lcu/lcu_client.py`` 4, ``core/log_setup.py`` 2,
  ``app/_overlay_manager.py`` 1, ``app/_remediation.py`` 1, ``core/moon_proxy.py`` 1, ``ops/rc_supervisor.py`` 1):
  counted, never edited, pinned by name. The two cross-repo byte-pinned files carry no row. The packaging-owned
  ``ops/launcher`` tree carries four rows (``service_host.py`` 2, ``updater.py`` 2): counted only.
- ``tools/stop_claim_gate.py`` (375), ``tft/rounds/store.py`` (70), ``tools/run_phase2_perf.py`` (25),
  ``tft/tft_live_analysis.py`` (24) and ``core/minimap_districts.py`` (21) carry the most.

The sites are counted, not annotated, on purpose: a return annotation is a signature claim that has to be exactly
right at each of 1543 helpers (many return a dict shaped by a data file), the repo does not run a type checker over
production code, and a wrong annotation is worse than none. A NEW finding is a new unannotated private function:
annotate it, or add a row here on purpose.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_is_the_pinned_def_shape`` re-reads every finding against the parsed source (the span is the
  function name, the function has no ``returns`` and is private by name, nesting or both) and pins the sync / async,
  method / nested, name, generator, decorated and returns-a-value splits, so a site cannot change shape under a count
  that happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``).

Re-pinned at the s197 true-audit landing to the merged tree: 1539 findings in 348 files (counts quoted above are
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

_RULE = "ANN202"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/_supervisor_common.py": 1,
    "agents/_supervisor_http.py": 1,
    "agents/agent1_lead/scheduler.py": 2,
    "agents/daemon_slayer/_ability_base_overrides.py": 1,
    "agents/daemon_slayer/_passive_damage_overrides.py": 3,
    "agents/daemon_slayer/_passive_heal_overrides.py": 1,
    "agents/daemon_slayer/_passive_shield_overrides.py": 1,
    "agents/daemon_slayer/abilities.py": 1,
    "agents/daemon_slayer/dps_sweep.py": 1,
    "agents/daemon_slayer/matchup.py": 1,
    "app/__init__.py": 19,
    "app/_overlay_manager.py": 1,
    "app/_remediation.py": 1,
    "coach_integration/_sr_prompt.py": 1,
    "coaches/adaptation_hint_aggregates.py": 3,
    "coaches/adaptation_hint_champion.py": 1,
    "coaches/adaptation_hint_digest.py": 2,
    "coaches/adaptation_hint_session.py": 2,
    "coaches/aram_coach.py": 2,
    "coaches/aram_team_analyzer.py": 1,
    "coaches/arena_coach.py": 1,
    "coaches/rune_pages.py": 1,
    "coaches/tft_coach.py": 3,
    "core/aram_action_rule.py": 1,
    "core/aram_comp_verdict.py": 2,
    "core/aram_deterministic_coach.py": 1,
    "core/aram_fight_risk.py": 7,
    "core/arena_action_rule.py": 1,
    "core/arena_deterministic_coach.py": 1,
    "core/augment_external_source.py": 2,
    "core/branch_review.py": 2,
    "core/build_order_precompute.py": 1,
    "core/build_planner/champ_kit_data.py": 1,
    "core/build_planner/coherence.py": 1,
    "core/build_planner/kit_synergy.py": 2,
    "core/build_planner/replan.py": 3,
    "core/build_planner/situational.py": 1,
    "core/carry_benchmarks.py": 1,
    "core/carry_share.py": 3,
    "core/cc_blended_ehp_context.py": 1,
    "core/cc_conditional_impact_context.py": 1,
    "core/champ_select_advisor_deterministic.py": 1,
    "core/champion_movespeed.py": 2,
    "core/comp_coverage.py": 2,
    "core/cost_tracker.py": 1,
    "core/det_coach_shadow.py": 1,
    "core/district_fusion.py": 15,
    "core/ds_calibration.py": 2,
    "core/ds_capability_gap.py": 1,
    "core/enemy_cc_threat_context.py": 1,
    "core/event_patterns.py": 6,
    "core/feature_policy.py": 1,
    "core/game_host.py": 1,
    "core/game_window.py": 3,
    "core/hotkeys.py": 1,
    "core/http_head_deadline.py": 1,
    "core/hud_settings.py": 6,
    "core/hz_choice_shadow.py": 1,
    "core/laning_scenario_precompute.py": 2,
    "core/lcu_pool.py": 2,
    "core/live_benchmark_band.py": 1,
    "core/live_metrics.py": 2,
    "core/live_session_recorder.py": 1,
    "core/liveclient_coerce.py": 1,
    "core/log_rotation.py": 3,
    "core/log_setup.py": 2,
    "core/mayhem_augment_source.py": 2,
    "core/mia_reachability.py": 3,
    "core/minimap_blob_detect.py": 5,
    "core/minimap_districts.py": 21,
    "core/minimap_identity.py": 5,
    "core/minimap_presence.py": 16,
    "core/mode_capabilities.py": 2,
    "core/moon_proxy.py": 1,
    "core/obs_publisher.py": 2,
    "core/obs_recorder.py": 1,
    "core/opening_tendency.py": 10,
    "core/operator_identity.py": 2,
    "core/patch_impact.py": 1,
    "core/pgr_event_report.py": 1,
    "core/pickban_targets.py": 1,
    "core/recycle_bin.py": 1,
    "core/replay_analysis.py": 5,
    "core/replay_camera.py": 3,
    "core/replay_narrative_shadow.py": 1,
    "core/replay_roster.py": 1,
    "core/resource_manager.py": 2,
    "core/rofl_archive.py": 1,
    "core/rofl_stats_backfill.py": 5,
    "core/safe_coach_output.py": 3,
    "core/screen_grab.py": 1,
    "core/session_hygiene.py": 3,
    "core/sgp_client.py": 2,
    "core/skill_point_tracker.py": 3,
    "core/skins.py": 1,
    "core/synergy_external_source.py": 1,
    "core/tft_worker.py": 1,
    "core/vision_atlas_precompute.py": 2,
    "core/vision_fusion.py": 6,
    "core/vision_profiles.py": 4,
    "core/vision_region_atlas.py": 2,
    "core/vision_routing.py": 3,
    "core/vision_template_match.py": 14,
    "core/vision_tesseract.py": 9,
    "core/vod_retention.py": 1,
    "core/zoi_capability.py": 2,
    "core/zoi_field.py": 9,
    "core/zoi_influence.py": 10,
    "dashboard/_cs_retention.py": 1,
    "dashboard/_deterministic_coaching.py": 1,
    "dashboard/_diagnostics.py": 1,
    "dashboard/_handler.py": 3,
    "dashboard/_idempotency.py": 1,
    "dashboard/_json_flags.py": 1,
    "dashboard/_lcu_inprocess.py": 4,
    "dashboard/_liveclient.py": 1,
    "dashboard/_party_mains.py": 1,
    "dashboard/_state_builder.py": 5,
    "dashboard/_writers.py": 1,
    "dashboard/builders_home.py": 1,
    "dashboard/builders_last_match.py": 1,
    "dashboard/builders_lcu_enrich.py": 4,
    "dashboard/routes_adaptive_summoners.py": 1,
    "dashboard/routes_aram_balance.py": 1,
    "dashboard/routes_archetype.py": 3,
    "dashboard/routes_auto_accept.py": 1,
    "dashboard/routes_ban_suggestions.py": 1,
    "dashboard/routes_bench_rank_tier.py": 1,
    "dashboard/routes_build_plan.py": 7,
    "dashboard/routes_cc_blended_ehp_threat.py": 1,
    "dashboard/routes_champions.py": 1,
    "dashboard/routes_damage_mix.py": 1,
    "dashboard/routes_diag.py": 1,
    "dashboard/routes_dictionary.py": 3,
    "dashboard/routes_draft_score.py": 7,
    "dashboard/routes_ds_knobs.py": 6,
    "dashboard/routes_ds_matchup.py": 1,
    "dashboard/routes_ds_profile.py": 1,
    "dashboard/routes_ds_relscore.py": 1,
    "dashboard/routes_ds_sweep.py": 1,
    "dashboard/routes_duo_synergy.py": 1,
    "dashboard/routes_events.py": 1,
    "dashboard/routes_history.py": 1,
    "dashboard/routes_item_wpa.py": 1,
    "dashboard/routes_last_match.py": 7,
    "dashboard/routes_loadout.py": 3,
    "dashboard/routes_loop_control.py": 3,
    "dashboard/routes_loop_monitor.py": 2,
    "dashboard/routes_loop_status.py": 4,
    "dashboard/routes_patch_impact.py": 1,
    "dashboard/routes_personal_context.py": 1,
    "dashboard/routes_personal_vs.py": 1,
    "dashboard/routes_pickban.py": 3,
    "dashboard/routes_player_profile.py": 1,
    "dashboard/routes_player_snapshot.py": 3,
    "dashboard/routes_playstyle_labels.py": 3,
    "dashboard/routes_post_game_rubric.py": 2,
    "dashboard/routes_post_game_wpa.py": 1,
    "dashboard/routes_recordings.py": 2,
    "dashboard/routes_rune_wpa.py": 1,
    "dashboard/routes_skill_wpa.py": 1,
    "dashboard/routes_spike_curve.py": 4,
    "dashboard/routes_spike_markers.py": 2,
    "dashboard/routes_sr_draft.py": 6,
    "dashboard/routes_state.py": 3,
    "dashboard/routes_summspell_wpa.py": 1,
    "dashboard/routes_tft.py": 9,
    "dashboard/routes_vision_calibrator.py": 8,
    "dashboard/server.py": 4,
    "docs/_rescore/tally.py": 2,
    "docs/_rsc_score/calibrate.py": 1,
    "docs/_rsc_score/calibrate_rep.py": 1,
    "game_reader/poller.py": 11,
    "game_reader/snapshot_normalizer.py": 6,
    "item_advisor.py": 7,
    "lcu/draft_log.py": 1,
    "lcu/lcu_client.py": 4,
    "lcu/lcu_postgame_collector.py": 3,
    "lcu/snapshot_shape.py": 1,
    "lib/ddragon/fetch.py": 1,
    "lib/http/client.py": 1,
    "main.py": 4,
    "modules/cache_engine.py": 6,
    "ops/audit/ds_latency_probe.py": 2,
    "ops/audit/lolmath_ds_sweep/g2_remeasure_probe.py": 1,
    "ops/audit/lolmath_ds_sweep/g5_live_rank_probe.py": 2,
    "ops/audit/lolmath_ds_sweep/g5_pool_probe.py": 4,
    "ops/audit/lolmath_ds_sweep/g7_comp_harness.py": 1,
    "ops/audit/lolmath_ds_sweep/gen_md.py": 1,
    "ops/audit/opponent_prior_gonogo.py": 2,
    "ops/audit/p3c23_token_equiv.py": 1,
    "ops/audit/p6g4_regen.py": 1,
    "ops/audit/p7_arena_boots_regen.py": 2,
    "ops/launcher/service_host.py": 2,
    "ops/launcher/updater.py": 2,
    "ops/loop/adjudicator.py": 9,
    "ops/loop/drain_waves_2_3.py": 5,
    "ops/loop/executor.py": 3,
    "ops/loop/fleet_route.py": 7,
    "ops/loop/inbox_tick.py": 10,
    "ops/loop/interrupt.py": 1,
    "ops/loop/lane_backoff.py": 2,
    "ops/loop/lane_launcher.py": 6,
    "ops/loop/lane_progress.py": 4,
    "ops/loop/lane_status_landdue.py": 1,
    "ops/loop/lanes.py": 6,
    "ops/loop/loop_controller.py": 19,
    "ops/loop/proc_tree.py": 3,
    "ops/loop/queue_loop.py": 16,
    "ops/loop/repo_review.py": 5,
    "ops/loop/scratch_root.py": 1,
    "ops/loop/steer.py": 2,
    "ops/loop/usage_cause.py": 3,
    "ops/migrate/e_move_helpers.py": 4,
    "ops/rc_supervisor.py": 1,
    "performance_tracker.py": 19,
    "role_profiles.py": 1,
    "scripts/data_pipeline.py": 1,
    "scripts/discover_champion_codes.py": 3,
    "scripts/fetch_cdragon_pbe.py": 1,
    "scripts/fetch_cdragon_tft.py": 7,
    "scripts/fetch_external_tft_meta.py": 2,
    "scripts/fetch_tft_icons.py": 1,
    "scripts/patch_champion.py": 1,
    "scripts/probe_missing_codes.py": 3,
    "scripts/repair_tft_match_rows.py": 7,
    "scripts/rewind_scraper.py": 2,
    "scripts/team_planner_sync.py": 3,
    "scripts/tft_patch_delta.py": 4,
    "tft/assets/icon_cache.py": 6,
    "tft/cv/ocr_fields.py": 4,
    "tft/cv/profile.py": 1,
    "tft/engine/comps.py": 2,
    "tft/engine/milestones.py": 3,
    "tft/engine/recommend.py": 2,
    "tft/placement_aggregator.py": 1,
    "tft/rounds/accuracy.py": 1,
    "tft/rounds/schema.py": 3,
    "tft/rounds/store.py": 70,
    "tft/sources/eog_file.py": 2,
    "tft/sources/tft_log.py": 3,
    "tft/tft_coach_engine.py": 10,
    "tft/tft_data.py": 1,
    "tft/tft_final_board.py": 1,
    "tft/tft_live_analysis.py": 24,
    "tft/tft_ocr_reader.py": 5,
    "tft/tft_pbe_data.py": 1,
    "tft/tft_prompt.py": 3,
    "tft/tft_scouting.py": 3,
    "tft/tft_standalone.py": 8,
    "tft/tft_state_reader.py": 9,
    "tft/tft_vision_reader.py": 3,
    "tools/aram_shadow_report.py": 1,
    "tools/ascii_escape_py.py": 1,
    "tools/bot_merge_check.py": 8,
    "tools/build_rank_baselines.py": 2,
    "tools/champ_select_shadow_report.py": 2,
    "tools/champion_loadout_align.py": 1,
    "tools/champion_loadout_autogen.py": 1,
    "tools/ci_impact_selector.py": 1,
    "tools/ci_watchdog.py": 5,
    "tools/console_flash_detector.py": 2,
    "tools/cost_health_watchdog.py": 2,
    "tools/daemon_slayer_extract.py": 1,
    "tools/det_coach_shadow_report.py": 1,
    "tools/dev_cli.py": 5,
    "tools/drift_guard.py": 1,
    "tools/ds_cond_pair_prefilter.py": 3,
    "tools/ds_execute_prefilter.py": 4,
    "tools/ds_feed_watch.py": 2,
    "tools/ds_form_index_prefilter.py": 1,
    "tools/ds_matchdb_mcp_server.py": 2,
    "tools/ds_max_priority_prefilter.py": 1,
    "tools/ds_parity_map.py": 1,
    "tools/ds_parity_run.py": 1,
    "tools/ds_unmapped_key_prefilter.py": 1,
    "tools/ds_wiki_staleness_check.py": 5,
    "tools/freeze_witness.py": 1,
    "tools/gated_b29_window_parity.py": 2,
    "tools/gated_frame_readback.py": 1,
    "tools/gated_g101_cs_cards.py": 2,
    "tools/gated_g103_cc_pressure.py": 4,
    "tools/gated_g237_lband_shadow.py": 1,
    "tools/gated_g238_top_pick_flip.py": 3,
    "tools/gated_g241_ocr_native.py": 1,
    "tools/gated_g311_cc_blended_chip.py": 4,
    "tools/gated_g424_calib_ready.py": 1,
    "tools/gated_g505_mode_mods.py": 1,
    "tools/gated_lx06_events_check.py": 1,
    "tools/gated_lx11_minimap_check.py": 5,
    "tools/hotfix_sibling_pollution_item269.py": 2,
    "tools/hotkey_listener.py": 1,
    "tools/inbox_responder_exec.py": 2,
    "tools/inbox_responder_export.py": 1,
    "tools/inbox_responder_runner.py": 6,
    "tools/keybind_listener.py": 2,
    "tools/ladder_role_scout.py": 3,
    "tools/landing_sampler.py": 2,
    "tools/lcu_agent.py": 7,
    "tools/lcu_push_watcher.py": 2,
    "tools/live_write_tracer.py": 17,
    "tools/liveclient_relay.py": 1,
    "tools/liveclient_shape_audit.py": 1,
    "tools/logger_leak_census.py": 6,
    "tools/md_guard_selector.py": 8,
    "tools/moon_sync_poller.py": 2,
    "tools/overlay_legibility_preview.py": 9,
    "tools/overlay_live_frame_probe.py": 3,
    "tools/p3_ascii_sweep.py": 8,
    "tools/perseus_recall.py": 1,
    "tools/perseus_sync.py": 1,
    "tools/pgr_event_report.py": 1,
    "tools/phase_watcher.py": 1,
    "tools/precommit_gate.py": 1,
    "tools/progress_watch.py": 6,
    "tools/pseudo_screen_overlay.py": 3,
    "tools/rc_facts.py": 4,
    "tools/regen_ranged_marksman_builds_item213.py": 3,
    "tools/repair_spend_ledger.py": 1,
    "tools/repin_subagent_cli.py": 8,
    "tools/replay_laning_verdict_validate.py": 1,
    "tools/replay_matchup_validate.py": 1,
    "tools/replay_roster_pull.py": 4,
    "tools/replay_session.py": 2,
    "tools/rofl_archiver.py": 3,
    "tools/run_packaged_smoke.py": 3,
    "tools/run_phase2_perf.py": 25,
    "tools/screen_agent.py": 3,
    "tools/session_checklist.py": 1,
    "tools/session_steer.py": 1,
    "tools/sibling_name_sweep.py": 7,
    "tools/sibling_sweep_ci.py": 1,
    "tools/slot_bucket_audit.py": 1,
    "tools/stop_claim_gate.py": 375,
    "tools/tft_cv_accuracy.py": 15,
    "tools/timeline_ingest.py": 1,
    "tools/truth_gate.py": 7,
    "tools/upstream_drift_check.py": 2,
    "tools/vision_atlas_validate.py": 3,
    "vision_server/_config.py": 1,
    "vision_server/_frame.py": 5,
    "vision_server/_inference.py": 1,
    "vision_server/_pool.py": 8,
    "vision_server/_reap.py": 4,
    "vision_server/_relay.py": 2,
}

# Exact shape splits over the 1543 sites.
_ASYNC = 3
_METHODS = 178
_NESTED = 169
_PRIVATE_NAME = 1356
_PUBLIC_NAME = 172
_PUBLIC_MODULE_LEVEL_PRIVATE = 18
_RETURNS_VALUE = 1307
_GENERATORS = 37
_DECORATED = 25

# The frozen rows (counted, never edited) and the cross-repo byte-pinned rows (counted, never edited).
_FROZEN = {
    "main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
    "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/__init__.py", "app/_loop.py", "app/_health_monitor.py",
    "app/_remediation.py", "app/_state_authority.py", "app/_overlay_manager.py", "app/_game_lifecycle.py",
}
_FROZEN_ROWS = {
    "app/__init__.py": 19, "main.py": 4, "lcu/lcu_client.py": 4, "core/log_setup.py": 2, "app/_overlay_manager.py": 1,
    "app/_remediation.py": 1, "core/moon_proxy.py": 1, "ops/rc_supervisor.py": 1,
}
_BYTE_PINNED = {"ops/loop/slots.py", "ops/loop/winmutex.py"}
_LAUNCHER_ROWS = {"ops/launcher/service_host.py": 2, "ops/launcher/updater.py": 2}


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


def _own_nodes(fn: ast.AST):
    """Every node of ``fn``'s own body, not descending into a nested function, lambda or class."""
    stack = list(fn.body)
    while stack:
        node = stack.pop()
        yield node
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            continue
        stack.extend(ast.iter_child_nodes(node))


def _is_unexported(tree: ast.Module, name: str) -> bool:
    """True when a literal top-level ``__all__`` leaves ``name`` out (ruff then treats it as private)."""
    for node in tree.body:
        if (
            isinstance(node, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == "__all__" for t in node.targets)
            and isinstance(node.value, (ast.List, ast.Tuple))
        ):
            listed = {e.value for e in node.value.elts if isinstance(e, ast.Constant)}
            return name not in listed
    return False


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


def _defs_by_line(tree: ast.Module) -> dict[int, list[tuple[ast.FunctionDef | ast.AsyncFunctionDef, bool, bool]]]:
    """``def`` line -> the functions on it, as ``_functions`` yields them: one pass over the file."""
    out: dict[int, list[tuple[ast.FunctionDef | ast.AsyncFunctionDef, bool, bool]]] = defaultdict(list)
    for entry in _functions(tree):
        out[entry[0].lineno].append(entry)
    return out


def test_production_census_matches_exactly():
    actual = Counter(f.rel for f in _prod_findings(REPO_ROOT))
    assert dict(actual) == _CENSUS, (
        "production census of unannotated private functions moved: a new finding is a new private function with no "
        f"return annotation (annotate it, or add a row here on purpose); a missing one means the row is stale. "
        f"actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held(REPO_ROOT)
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    # s201 landing merge: re-measured on the merged tree of the seven s144 lanes
    assert sum(_CENSUS.values()) == 1528
    assert len(_CENSUS) == 345
    assert not [rel for rel in _CENSUS if rel.startswith("ops/fleet_kit/")], "the vendored kit carries a row"
    assert all(n >= 1 for n in _CENSUS.values())


def test_frozen_launcher_and_byte_pinned_rows():
    """Frozen and launcher files are counted by name and never edited; the byte-pinned pair carries no row."""
    assert {rel: n for rel, n in _CENSUS.items() if rel in _FROZEN} == _FROZEN_ROWS
    assert not sorted(rel for rel in _CENSUS if rel in _BYTE_PINNED), "a byte-pinned file now carries a row"
    assert {rel: n for rel, n in _CENSUS.items() if rel.startswith("ops/launcher/")} == _LAUNCHER_ROWS


def test_every_site_is_the_pinned_def_shape():
    """Each finding is the name token of an unannotated private ``def`` on its own line; the shape splits are exact."""
    n_async = n_method = n_nested = n_private = n_public = n_pub_mod = n_returns = n_gen = n_deco = 0
    total = 0
    for rel, findings in groupby(_prod_findings(REPO_ROOT), key=attrgetter("rel")):
        # One parse and one index per file; both go out of use with the file (S144-R-219).
        text = (REPO_ROOT / rel).read_text(encoding="utf-8")
        lines = text.splitlines()
        tree = ast.parse(text)
        defs = _defs_by_line(tree)
        for f in findings:
            total += 1
            assert f.row == f.end_row, f"{rel}:{f.row} the finding spans lines"
            span = lines[f.row - 1][f.col - 1:f.end_col - 1]
            fns = defs.get(f.row, [])
            assert len(fns) == 1, f"{rel}:{f.row} expected exactly one def on the finding line"
            fn, in_class, nested = fns[0]
            assert span == fn.name, f"{rel}:{f.row} the span {span!r} is not the function name {fn.name!r}"
            assert fn.returns is None, f"{rel}:{f.row} {fn.name} already carries a return annotation"
            is_private_name = fn.name.startswith("_")
            private_module = any(part.startswith("_") for part in rel.split("/"))
            unexported = _is_unexported(tree, fn.name)
            assert is_private_name or nested or in_class or private_module or unexported, (
                f"{rel}:{f.row} {fn.name} is a public module-level function (ANN201, not ANN202)"
            )
            n_pub_mod += not (is_private_name or nested or in_class)
            n_nested += nested
            n_private += is_private_name
            n_public += not is_private_name
            n_async += isinstance(fn, ast.AsyncFunctionDef)
            n_method += in_class
            n_deco += bool(fn.decorator_list)
            own = list(_own_nodes(fn))
            n_returns += any(isinstance(n, ast.Return) and n.value is not None for n in own)
            n_gen += any(isinstance(n, (ast.Yield, ast.YieldFrom)) for n in own)
    assert total == 1528
    assert n_async == _ASYNC
    assert n_method == _METHODS
    assert n_nested == _NESTED
    assert n_private == _PRIVATE_NAME
    assert n_public == _PUBLIC_NAME
    assert n_pub_mod == _PUBLIC_MODULE_LEVEL_PRIVATE
    assert n_returns == _RETURNS_VALUE
    assert n_gen == _GENERATORS
    assert n_deco == _DECORATED


def test_the_ann202_rule_stays_unselected():
    """Pinned as a census BECAUSE ruff.toml never selects it; if it is selected, ruff itself enforces the rule."""
    cfg = tomllib.loads((REPO_ROOT / "ruff.toml").read_text(encoding="utf-8"))
    selected = cfg["lint"]["select"]
    assert not [s for s in selected if s == "ANN" or s.startswith("ANN2")], (
        "ANN202 is selected: retire this census for the rule gate"
    )


def test_census_files_report_the_same_total_directly():
    """A run over just the census files (no walk, no filter) reports the pinned total."""
    found = _ruff(sorted(_CENSUS))
    assert len(found) == 1528


def test_probe_flags_the_unannotated_private_def_but_not_the_near_misses():
    """Positive control: the rule sees the missing return annotation on a private or nested helper only."""
    src = (
        "def _a(x):\n"  # ANN202
        "    return x\n"
        "async def _b(x):\n"  # ANN202
        "    return x\n"
        "class C:\n"
        "    def _m(self):\n"  # ANN202
        "        return 1\n"
        "def outer() -> int:\n"
        "    def inner(y):\n"  # ANN202: a nested function is private whatever its name
        "        return y\n"
        "    return inner(1)\n"
        "def _d(x) -> int:\n"  # clean: annotated
        "    return x\n"
        "def pub(x):\n"  # clean here: ANN201 covers the public spelling
        "    return x\n"
        "class _F:\n"
        "    def __init__(self):\n"  # clean: ANN204 covers special methods
        "        pass\n"
    )
    found = _ruff(["--stdin-filename", "probe.py", "-"], stdin=src)
    assert sorted(d["location"]["row"] for d in found) == [1, 3, 6, 9]
