"""S144-P-664 - ruff D400 (first docstring line does not end in a period) is held at a shrink-only baseline.

D400 is not selected by ruff.toml. Measured 2026-11-10 with ``ruff check --isolated --line-length 120`` (target py39)
over the tracked Python: 210 findings in 180 files (D415 reports the same sites, so only D400 is counted). Ten
production modules (22 sites: agents/_supervisor_http.py, dashboard/routes_ops_panels.py and the one-line
``GET /api/...`` route docstrings of routes_item_wpa, routes_rune_wpa, routes_skill_wpa, routes_summspell_wpa,
routes_post_game_wpa, routes_post_game_rubric, routes_personal_context, routes_replay_events) got the closing period
ruff asks for - text inside a docstring only, no token outside a string changes, so behaviour is unchanged.

Not touched, and named in ``_BASELINE`` with their counts (now 167 sites in 150 files), so it drains in later slices:
a docstring whose summary opens on its own line or wraps over several lines needs the sentence rewritten, not a
period appended; ``agents/daemon_slayer/`` belongs to the ds lane and ``ops/launcher/`` is PKG-owned; files other
lane branches changed and have not landed stay in the baseline until they land.

Second slice (S144-P-665): ten tests/snapshot_panels modules (build_insights_view, focus_ring_token_sites,
history_view, home_review_r30, home_view, item_value_diff, lobby_view, overlay_fix_coach_radial,
overlay_phase_surfaces, overlay_stats_role) gained a one-line summary ending in a period (four ``Hard rule:
ASCII-only`` test docstrings and six module docstrings that opened on a path line), 10 sites, so the baseline is
now 178 sites in 160 files.

Third slice (S144-P-666): ten more modules (tests/snapshot_panels test_render_dedup_reshow, test_replay_view,
test_session_view, test_settings_view, test_spike_curve, test_user_builds_view, test_xss_escaping,
test_ui_mock_active_match_map_stall, tests/snapshot_regressions/test_app_authority, tests/test_two_tier_tokens_oq5)
gained a one-line summary ending in a period, 11 sites, so the baseline is now 167 sites in 150 files.

Fourth slice (S144-P-667): ten tests/ modules (test_overlay_css_typography_tokens, test_overlay_launcher_hit_targets,
test_view_section_btn_selector_removed, test_web_element_id_resolution_rm339, test_web_view_registry_rm340,
test_web_css_split_plan_rm726, test_web_js_split_plan_rm726, test_motion_reduce_sweep_oq4,
test_dark_values_ratchet_oq6, test_oq3_objective_gauge_mocks) gained a one-line summary above their path line,
10 sites, so the baseline is now 157 sites in 140 files.

Fifth slice (S144-P-669): ten tests/ modules (test_gated_b29_window_parity, test_gated_frame_readback,
test_gated_live_probe_relay_auth, test_gated_tls_2999_probe, test_gated_vision_pillow, test_history_session_wl_oq8,
test_overlay_slider_hit_target, test_rc_skel_removed, test_live_item_tape_wiring, test_loop_controller_code_reload)
gained a one-line summary above their path line (or a summary line ahead of the wrapped opening), 10 sites, so the
baseline is now 147 sites in 130 files.

Sixth slice (S144-P-670): ten more tests/ modules (test_historical_pgr_dom, test_home_last20,
test_loop_control_contention, test_loop_director_context_caps, test_md_guard_selector_bound_argv_s144q40b,
test_metrics_cache_coaching_ts_instant_rm298b, test_no_console_flash_scheduled_tools,
test_overlay_callouts_ui_audit, test_post_game_rubric, test_replay_analysis) gained a one-line summary ending in a
period (a summary line above a wrapped or path-led opening, or a question reworded as a statement), 10 sites, so
the baseline is now 137 sites in 120 files.

Seventh slice (S144-P-671): ten more tests/ modules (test_aram_coach_shadow_choices_native_emit,
test_base_coach_structured_field_limit, test_coach_choices_alt_hotkey, test_coach_output_p2_2,
test_css_var_definitions_rm209, test_dashboard_post_trust_boundary, test_data_viz_tier_y07,
test_decision_detector_lane8_cycle12, test_ds_perm_swarm, test_mission_control_server) gained a one-line summary
ending in a period (a summary line above a path-led or wrapped opening, or a question reworded as a statement),
10 sites, so the baseline is now 127 sites in 110 files. The three tests/snapshot_panels modules still in the
baseline are the uiux lane's (changed on lane/uiux and not yet landed).

Eighth slice (S144-P-672): ten more tests/ modules (test_resource_manager_ceiling_rm146,
test_resource_manager_hardening_s144, test_resource_manager_mem_remediation, test_routes_personal_vs,
test_skip_condition_hygiene, test_snowball_elasticity, test_state_builder_latency_rc2,
test_tft_local_player_reconcile_s135, test_view_router_registry_rm341, test_vision_seed_reachability_rm26) gained a
one-line summary ending in a period (a summary line above a path-led or wrapped opening, or a question reworded as a
statement), 11 sites, so the baseline is now 116 sites in 100 files. test_tft_stage_gate_rm615 (lane/true-audit) and
test_stale_fade_gentle_t12 / test_panel_visibility_permode (lane/uiux) stay in the baseline until those lanes land.

Ninth slice (S144-P-674): ten more modules (tests test_inbox_responder_runner, test_last_match_tabs_reframe_dom,
test_metrics_cache_lane8_cycle40, test_no_environ_in_assert_operands,
test_rm172_mode_modifier_seam_characterization and tools det_coach_shadow_report, ds_patch_diff,
mine_event_patterns, rm_id_registry, vision_atlas_validate) gained a one-line summary ending in a period (a question
reworded as a statement, or a summary line above a path-led or wrapped opening), 15 sites, so the baseline is now
101 sites in 90 files.

Tenth slice (S144-P-675): ten more modules (scripts audit_api_surface, patch_champion, rewind_catchup,
rewind_dedup_children, rewind_scraper, rewind_timeline_backfill, team_planner_sync and tools
champion_loadout_cleanup_pollution_item213, champion_loadout_invariants, champion_loadout_sweep_item_s8) gained a
one-line summary ending in a period above their path-led opening, 10 sites, so the baseline is now 91 sites in 80
files.

Eleventh slice (S144-P-676): ten more tools modules (champion_loadout_collapse_to_paths, gated_g303_variant_reach,
gated_g314_tower_input, gated_g5_focus_layout, gated_rm869_vision_fields, gated_rm881_duo_lobby,
gated_tft_live_keys, gated_tls_2999_probe, gated_y01_chain_report, probe_101qq_hero_rank_double) gained a first line
ending in a period (a question reworded as a "report whether ..." statement, or a colon-ended summary split from its
list), 10 sites, so the baseline is now 81 sites in 70 files. The eight gated_* tools read ``__doc__.splitlines()[0]``
as their argparse description, so their ``--help`` line is the reworded summary.

Twelfth slice (S144-P-677): ten more modules (core corpus_hygiene, hot_reload, replay_analysis, rofl_archive,
skill_point_tracker and dashboard _idempotency, _screen_read, builders, routes_coach_choice, routes_diag) gained a
first line ending in a period (a question reworded as a statement, a colon-ended summary or a wrapped opening split
from the text that followed it, or a route line given its period), 10 sites, so the baseline is now 71 sites in 60
files.

Thirteenth slice (S144-P-678): ten more modules (coaches _base_coach, aram_coach, arena_coach, brawl_coach,
dashboard routes_moon_sync, item_advisor, modes shared_vision, ops rc_self_monitor, rc_state_validator and tft
tft_coach_engine) gained a first line ending in a period (a summary line above a path-led opening, one BaseCoach and
one _check_health method docstring that opened on a blank line, or a question reworded as a statement), 12 sites, so
the baseline is now 59 sites in 50 files.

Fourteenth slice (S144-P-679): ten more modules (agents/agent2_backend file_ingest, core daemon_slayer_client,
draft_elo, math_core, post_game_score, vision_fusion, vision_profiles, game_reader poller, lcu lcu_pregame and
scripts wakeup_prune) gained a first line ending in a period (a question reworded as a "report whether ..."
statement, a parenthetical moved inside the period, two LCU method docstrings that opened on a blank line, or a
wrapped opening split from the text that followed it), 12 sites, so the baseline is now 47 sites in 40 files.

Fifteenth slice (S144-P-680): ten more modules (agents supervisor, core decision_detector, dashboard _handler,
routes_ds_matchup, view_router_state, lcu lcu_postgame_collector, lib rewind_live_writer, ops rc_incident_log,
scripts prune_synthetic_matches and tft tft_ocr_reader) gained a first line ending in a period (a summary line above a
path-led opening, a question reworded as a "report whether ..." statement, or a colon-ended summary split from its
list), 10 sites, so the baseline is now 37 sites in 30 files. ``scripts/prune_synthetic_matches.py`` passes its
``__doc__`` as the argparse description, so its ``--help`` now opens on the new summary line.

Sixteenth slice (S144-P-681): three more modules (agents/agent3_testing/suite test_round12, docs/_rescore
aggregation_sweep, ops/audit/ds_perm_swarm perm_score) gained a first line ending in a period (a summary sentence split
from the text that followed it, a question reworded as a "report whether ..." statement, and a question reworded as a
"measures whether ..." clause), 3 sites, so the baseline is now 34 sites in 27 files. tft_vision_reader,
p3c24_token_equiv and tools/package_portable are still in the baseline: another branch changed them.

Seventeenth slice (S144-P-682): ten more modules (dashboard routes_adaptive_summoners, routes_personal_vs, ops/audit
p3c24_token_equiv, tft tft_vision_reader and tests test_overlay_hotkey_hints, test_overlay_launcher_menu,
test_stale_fade_view_t12, test_panel_visibility_permode, test_stale_fade_gentle_t12, test_tft_stage_gate_rm615)
gained a first line ending in a period (a summary line above a path-led opening, a wrapped opening split from the
text that followed it, or two route lines given their period), 10 sites, so the baseline is now 24 sites in 17
files. The five modules the uiux and true-audit lanes had changed are free again: neither lane's branch touches them
now. tools/package_portable is left (packaging-adjacent), as are agents/daemon_slayer (ds lane), the frozen app/,
lcu_client, rc_dev_runtime and rc_supervisor files, and the PKG-owned test_run_packaged_smoke_updater_pkg6b.

Eighteenth slice (S144-P-683): five agents/daemon_slayer/tests modules (test_ability_base_overrides,
test_ability_item_proc_p1l22, test_block_index_overrides, test_engine_math_correctness_pipeline_c,
test_hps_hybrid_burst_p1l17) gained a one-line summary ending in a period above their wrapped or colon-ended opening,
9 sites, so the baseline is now 15 sites in 12 files. Test docstrings only, no engine file touched (no lane branch
changes any of the five). What is left is all frozen (app/, lcu_client, rc_dev_runtime, rc_supervisor), the ds
lane's engine file agents/daemon_slayer/matchup.py, and the packaging-adjacent tools/package_portable.py and
tests/test_run_packaged_smoke_updater_pkg6b.py.

Nineteenth slice (S144-P-685): tools/package_portable.py (``archive_name``, whose one-line docstring was a bare
"e.g." example) gained a leading summary ending in a period, 1 site, so the baseline is now 14 sites in 11 files. Not
excluded (it is not on the PKG path list; this lane already converted its writers under RM-258), the docstring is read
by nothing, and no lane branch changes it. What is left is all frozen (app/, lcu_client, rc_dev_runtime,
rc_supervisor), the ds lane's agents/daemon_slayer/matchup.py, and the PKG-owned
tests/test_run_packaged_smoke_updater_pkg6b.py.

Twentieth slice (S144-P-688): agents/daemon_slayer/matchup.py ``_can_full_combo`` (its summary was a question)
reads "report whether ..." and its return annotation, a stale ``tuple[bool, int]`` over a three-tuple, is corrected
(tests/test_matchup_can_full_combo_annotation_s144p688.py), 1 site, so the baseline is now 13 sites in 10 files.
Annotation and docstring text only; no lane branch changes the file. What is left is all frozen (app/, lcu_client,
rc_dev_runtime, rc_supervisor) or PKG-owned (tests/test_run_packaged_smoke_updater_pkg6b.py).

``ops/fleet_kit/`` is vendored byte-for-byte and pinned by its MANIFEST, so it is not scanned. The run uses NO
config (``--isolated``) so a per-file-ignore cannot hide a finding. The baseline only shrinks.
"""
from __future__ import annotations

import collections
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("ruff") is None,
    reason="ruff is not importable by this interpreter",
)

_RULES = ("D400",)
_VENDORED = "ops/fleet_kit/"
# file -> finding count. The baseline only shrinks: a new finding fails, and an entry that stops offending (or
# offends less) fails test_baseline_is_exact.
_BASELINE = {
    "app/__init__.py": 1,
    # s182 C5: routes_tft's post-game-fit docstring opens with a flowing multi-line
    # summary clause; the first physical line is not a period-terminated sentence.
    "dashboard/routes_tft.py": 1,
    "app/_game_lifecycle.py": 2,
    "app/_health_monitor.py": 1,
    "app/_overlay_manager.py": 1,
    "app/_remediation.py": 2,
    "app/_state_authority.py": 2,
    "lcu/lcu_client.py": 1,
    "ops/rc_dev_runtime.py": 1,
    "ops/rc_supervisor.py": 1,
    "tests/test_run_packaged_smoke_updater_pkg6b.py": 1,
}


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39",
         "--line-length", "120", "--no-fix", "--no-cache", "--output-format", "json",
         "--select", ",".join(_RULES), *args],
        cwd=REPO_ROOT, capture_output=True, text=True, timeout=300, input=stdin, check=False, **kwargs,
    )
    # ruff exits 1 when it reports anything; 2 is a real failure.
    assert proc.returncode in (0, 1), proc.stderr[-400:]
    return json.loads(proc.stdout)


@pytest.fixture(scope="module")
def tree_counts() -> dict[str, int]:
    tracked = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    assert len(tracked) > 100, "the tracked-file walk returned almost nothing"
    counts: collections.Counter = collections.Counter()
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in tracked and not rel.startswith(_VENDORED):
            counts[rel] += 1
    return dict(counts)


def test_no_new_d400_finding(tree_counts):
    new = {rel: n for rel, n in tree_counts.items() if n > _BASELINE.get(rel, 0)}
    assert not new, f"ruff {_RULES} findings above the baseline, file: count: {new}"


def test_baseline_is_exact(tree_counts):
    """Every baseline entry still offends at its recorded count; one that shrank must be lowered or dropped."""
    stale = {rel: (n, tree_counts.get(rel, 0)) for rel, n in _BASELINE.items() if tree_counts.get(rel, 0) != n}
    assert not stale, f"baseline file: (recorded, measured): {stale}"


def test_probe_is_live():
    """D400 reports a first line without a period and stays quiet once it ends in one."""
    bad = 'def f():\n    """GET /api/x?a=1"""\n    return 1\n'
    good = 'def f():\n    """GET /api/x?a=1."""\n    return 1\n'
    found = _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=bad)
    assert {d["code"] for d in found} == set(_RULES), found
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=good) == []
