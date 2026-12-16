"""S144-P-761 - ruff PT011 (pytest.raises(<broad exception>) without match=) is pinned as an exact per-file census.

Measured 2026-11-11 with ``ruff --isolated --target-version py39 --select PT011`` over every tracked ``.py`` minus the
vendored ``ops/fleet_kit`` and the agent3 suite: 245 findings in 117 files, ALL of them test code (the five that sit
outside ``tests/`` are in ``agents/daemon_slayer/tests`` and ``oss/win32_atomic_io/tests``). PT011 had no ratchet and
no row named it. Production code carries zero, and that is asserted separately so it can never be diluted by the
test census.

The sites are counted, not rewritten: 217 are ``pytest.raises(ValueError)``, 27 ``OSError`` and 1 ``Exception``, each
pinning the exception CLASS a guarded function raises. Adding ``match=`` to 245 sites would couple each test to a
message string it does not otherwise assert (a wording change would redden 117 files for no behavioural reason). A NEW
broad ``pytest.raises`` should say what it expects via ``match=``; one without it cannot enter unless this census is
edited on purpose.

Each row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the census,
so the table never carries a dead or stale row (the baseline only shrinks). The run uses NO config (``--isolated``).

Re-pinned 2026-11-13 (S144-P-874), measured on ruff 0.17.3 (the CI pin): 252 findings in 121 files. Seven sites in four
test files landed on main after the first pin and were never rows: ``tests/fu01_minimap/test_http_override.py`` 2,
``tests/phase8_smoke/test_sr_user_builds.py`` 3, ``tests/snapshot_regressions/test_snapshot_authority.py`` 1 and
``tests/test_web_js_esm_parse.py`` 1 (RM-2101). All four are ``pytest.raises(ValueError)``-class sites in test code;
production still carries zero.

Re-pinned at the s180 repo landing: 336 findings in 148 files (test code only; production still zero).

Re-pinned at the s197 true-audit landing to the merged tree: 337 findings in 149 files (counts quoted above are
earlier measurements; the pinned constants below are authoritative).
"""
from __future__ import annotations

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

# test file -> exact PT011 finding count.
_CENSUS = {
    "agents/daemon_slayer/tests/test_ability_base_overrides.py": 4,
    "oss/win32_atomic_io/tests/test_atomic_write.py": 1,
    "tests/fu01_minimap/test_http_override.py": 2,
    "tests/fu01_minimap/test_minimap_bbox_hardening_s144.py": 3,
    "tests/phase8_smoke/test_sr_user_builds.py": 3,
    "tests/snapshot_regressions/test_snapshot_authority.py": 1,
    "tests/test_adaptation_hint_since_count_s144r31a2.py": 1,
    "tests/test_agent_task_log_retention.py": 2,
    "tests/test_anthropic_client_hardening_s144t1759.py": 1,
    "tests/test_aram_archetype_override.py": 1,
    "tests/test_aram_item_interaction_audit_s144.py": 1,
    "tests/test_archetype_picks_hardening_s144t078.py": 4,
    "tests/test_backfill_home_items_from_rewind_true_audit_s144.py": 1,
    "tests/test_backfill_kda_true_audit_s144t363.py": 1,
    "tests/test_backup_irreplaceable_true_audit_s144t723.py": 1,
    "tests/test_cache_ddragon_assets_version_rm372.py": 1,
    "tests/test_champion_drift_alerts_true_audit_s144.py": 1,
    "tests/test_ci_watchdog_attempts_prune_rm718c.py": 1,
    "tests/test_codeql_redos_bind_fixes_rm908.py": 3,
    "tests/test_cohort_baseline.py": 2,
    "tests/test_cohort_baseline_true_audit_s144.py": 1,
    "tests/test_dashboard_server_true_audit_s144t481.py": 2,
    "tests/test_dashboard_writers_true_audit_s144.py": 3,
    "tests/test_data_pipeline_redirect_refusal_s144q68.py": 1,
    "tests/test_data_retention.py": 7,
    "tests/test_db_schema_true_audit_s144t172.py": 1,
    "tests/test_ddragon_fetch_true_audit_s144t240.py": 2,
    "tests/test_ddragon_fetch_writer_emits_lf.py": 1,
    "tests/test_ddragon_version_path_guard.py": 13,
    "tests/test_discover_champion_codes_hardening_s144t1075.py": 4,
    "tests/test_disk_guard_true_audit_s144.py": 1,
    "tests/test_draft_elo_db_hardening_s144t555.py": 6,
    "tests/test_draft_elo_hardening_s144t582.py": 2,
    "tests/test_drain_waves_2_3_worktree_setup.py": 1,
    "tests/test_ds_cross_eval_probe_champion_true_audit_s144t519.py": 1,
    "tests/test_ds_extractors_redirect_refusal_s144d82.py": 2,
    "tests/test_ds_feed_watch.py": 1,
    "tests/test_ds_feed_watch_redirect_refusal_s144d84.py": 1,
    "tests/test_ds_patch_diff.py": 1,
    "tests/test_ds_patch_diff_true_audit_s144t406.py": 1,
    "tests/test_ds_perm_consolidate_true_audit_s144t429.py": 3,
    "tests/test_ds_wiki_stats_mode_floor_s134d03.py": 1,
    "tests/test_e_move_helpers.py": 1,
    "tests/test_edge_watcher_p24.py": 1,
    "tests/test_event_patterns_audit_s144.py": 1,
    "tests/test_external_fetch_body_cap_rm371.py": 1,
    "tests/test_failed_load_gate_true_audit_s144.py": 2,
    "tests/test_fetch_cdragon_pbe_redirect_refusal_s144q68.py": 1,
    "tests/test_fetch_cdragon_tft_redirect_refusal_s144q68.py": 1,
    "tests/test_fetch_cdragon_tft_true_audit_s144t1975.py": 2,
    "tests/test_fleet_kit_v25.py": 2,
    "tests/test_gated_ds_flag_eyeball.py": 3,
    "tests/test_gated_g237_lband_shadow.py": 1,
    "tests/test_gated_g238_top_pick_flip.py": 1,
    "tests/test_gated_g239_wave_clock.py": 2,
    "tests/test_gated_g241_ocr_native.py": 1,
    "tests/test_gated_g419_cache_freeze.py": 3,
    "tests/test_gated_g423_base_capture.py": 1,
    "tests/test_gated_g426_pgr_edge_true_audit_s144.py": 1,
    "tests/test_gated_tft_lt02r.py": 1,
    "tests/test_idempotency_hardening_s144t611.py": 4,
    "tests/test_inbox_responder_runner.py": 1,
    "tests/test_interrupt_tier.py": 1,
    "tests/test_item_wpa_audit_s144.py": 1,
    "tests/test_kit_v10_spawn_routes.py": 1,
    "tests/test_lane_backoff.py": 2,
    "tests/test_lane_lock.py": 2,
    "tests/test_lane_run_ledger.py": 1,
    "tests/test_lane_status_log_mo2215_item6.py": 2,
    "tests/test_lane_usage_median_hardening.py": 1,
    "tests/test_lcu_mastery_hardening_s144.py": 5,
    "tests/test_league_settings_true_audit_s144.py": 1,
    "tests/test_log_retention.py": 3,
    "tests/test_log_retention_knob_bounds_s144t946.py": 1,
    "tests/test_log_rotation_rm718a.py": 4,
    "tests/test_log_rotation_true_audit_s144t530.py": 2,
    "tests/test_log_setup_prune_cap_rm162.py": 1,
    "tests/test_loop_concurrency.py": 1,
    "tests/test_lua_text_true_audit_s144t414.py": 2,
    "tests/test_match_metrics_true_audit_s144.py": 2,
    "tests/test_math_core_golden.py": 1,
    "tests/test_math_core_true_audit_s144.py": 5,
    "tests/test_mayhem_augment_source_hardening_s144.py": 6,
    "tests/test_mayhem_augment_source_rm866.py": 2,
    "tests/test_moment_marks.py": 2,
    "tests/test_ops_atomic_writers_rm261.py": 1,
    "tests/test_os_open_fd_lifetime_census_s144p350.py": 3,
    "tests/test_p2w1_route_symbol_cites_s144d33.py": 1,
    "tests/test_p2w4_hw2_h.py": 1,
    "tests/test_perseus_rpc_reply_shape_s144t605.py": 1,
    "tests/test_pipeline_orchestrator_true_audit_s144t1064.py": 1,
    "tests/test_planner_true_audit_s144.py": 3,
    "tests/test_polled_json_fsync_rm263.py": 1,
    "tests/test_polled_json_lane8_cycle24.py": 1,
    "tests/test_port_handoff_true_audit_s144t1030.py": 7,
    "tests/test_ports_true_audit_s144.py": 1,
    "tests/test_prom_metrics_true_audit_s144t415.py": 17,
    "tests/test_provider_cascade_true_audit_s144.py": 1,
    "tests/test_pth104_pth111_ratchet_s144p544.py": 1,
    "tests/test_pth116_ratchet_s144p542.py": 1,
    "tests/test_raw_documents_hardening_s144t839.py": 9,
    "tests/test_raw_documents_rm611.py": 2,
    "tests/test_repin_subagent_cli_rm795.py": 1,
    "tests/test_replay_analysis_audit_s144.py": 6,
    "tests/test_replay_camera_audit_s144.py": 11,
    "tests/test_replay_roster_true_audit_s144.py": 3,
    "tests/test_replay_seek_audit_s144.py": 8,
    "tests/test_replay_session.py": 2,
    "tests/test_rewrite_sha_citations.py": 1,
    "tests/test_rm2118_unique_commit_tmpfile_and_delivery.py": 2,
    "tests/test_rm447_atomic_tmp_cleanup.py": 6,
    "tests/test_rm464_scoped_path_fault.py": 1,
    "tests/test_rofl_api_pull.py": 1,
    "tests/test_rofl_stats_backfill.py": 4,
    "tests/test_rune_wpa_audit_s144.py": 1,
    "tests/test_session_checklist_item13.py": 1,
    "tests/test_session_checklist_true_audit_s144t718.py": 2,
    "tests/test_session_intents.py": 1,
    "tests/test_sgp_client_true_audit_s144.py": 1,
    "tests/test_shadow_archive_split_rm859.py": 1,
    "tests/test_shaper.py": 6,
    "tests/test_shaper_true_audit_s144t407.py": 3,
    "tests/test_skill_wpa_audit_s144.py": 1,
    "tests/test_sorted_first_min_test_code_ratchet_s144p168.py": 1,
    "tests/test_steer_channel.py": 2,
    "tests/test_summspell_wpa_audit_s144.py": 1,
    "tests/test_supervisor_web_bind_rm761.py": 1,
    "tests/test_tft_cv_ocr_fields.py": 2,
    "tests/test_tft_cv_profile_true_audit_s144t411.py": 10,
    "tests/test_tft_icon_cache.py": 4,
    "tests/test_tft_ocr_reader_true_audit_s134.py": 1,
    "tests/test_tft_patch_delta.py": 2,
    "tests/test_tft_placement_true_audit_s144.py": 1,
    "tests/test_tft_roll_odds.py": 5,
    "tests/test_tft_roll_odds_true_audit_s144t408.py": 1,
    "tests/test_tft_rounds_schema_true_audit_s134.py": 6,
    "tests/test_tft_set18_champion_codes_lt03.py": 2,
    "tests/test_tft_sources_tft_log.py": 1,
    "tests/test_tft_stage_gate_true_audit_s144.py": 1,
    "tests/test_third_party_notices_pkg.py": 1,
    "tests/test_unused_unpack_ratchet_s144p147.py": 1,
    "tests/test_vision_calibrator_true_audit_s144.py": 1,
    "tests/test_vision_capture_fail_closed_y03.py": 1,
    "tests/test_vision_capture_lane_trace_s144q46.py": 1,
    "tests/test_vision_obs_lane_trace_rm1054.py": 1,
    "tests/test_vision_token_header_safe_rm241.py": 1,
    "tests/test_vod_retention.py": 1,
    "tests/test_web_js_esm_parse.py": 1,
    "tests/test_win32_handle_lifetime_census_s144p352.py": 1,
}


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39", "--no-fix",
         "--no-cache", "--output-format", "json", "--select", "PT011", *args],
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


def _findings() -> list[str]:
    held = _held()
    return sorted(
        rel
        for d in _ruff(["."])
        if (rel := relative_posix(Path(d["filename"]).resolve())) in held
    )


def _is_test_code(rel: str) -> bool:
    return rel.startswith("tests/") or "/tests/" in rel or rel.rsplit("/", 1)[-1].startswith("test_")


def test_census_is_exact():
    got = dict(Counter(_findings()))
    assert got == _CENSUS, (
        "PT011 census moved (a new broad pytest.raises should carry match=): "
        f"new or changed {sorted(set(got.items()) ^ set(_CENSUS.items()))}"
    )


def test_production_code_has_zero_pt011():
    assert [rel for rel in _findings() if not _is_test_code(rel)] == []


def test_census_files_are_tracked_test_code():
    held = _held()
    gone = sorted(rel for rel in _CENSUS if rel not in held)
    assert not gone, f"census rows name files that are no longer tracked: {gone}"
    assert [rel for rel in _CENSUS if not _is_test_code(rel)] == []


def test_census_total_is_pinned():
    assert sum(_CENSUS.values()) == 337
    assert len(_CENSUS) == 149


def test_probe_is_live():
    """The isolated run reports the shape the ratchet is about, so an empty result is a real scan."""
    source = "import pytest" + chr(10) + "def test_x():" + chr(10) + "    with pytest.raises(ValueError):" + chr(10) + "        int('x')" + chr(10)
    found = _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=source)
    assert [d["code"] for d in found] == ["PT011"]
