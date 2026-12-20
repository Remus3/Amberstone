"""S144-P-870 - ruff UP045 (``Optional[X]`` where ``X | None`` reads) is an exact production census.

``ruff.toml`` ignores UP045 ("Optional[X] -> X | None - requires py310, project targets py39") and no test named the
rule, so a new ``Optional[...]`` annotation in production code is invisible. Measured 2026-11-13 with ``ruff
--isolated --target-version py39 --line-length 120 --select UP045`` over every tracked ``.py`` that is not test code (a
``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 2812 findings in 300 files (re-pinned at the s180 repo landing),
one message ("Use `X | None` for type annotations"), every finding on one physical line (none spans rows) and anchored
on the whole ``Optional[...]`` subscript, whose head is the name ``Optional``. The rule only fires in a module that
carries ``from __future__ import annotations`` (under a py39 target the annotation is otherwise evaluated at runtime
and ``X | None`` would be a TypeError), so the census is also a count of modules that could take the new spelling
today. By directory: core 1136, tools 676, agents 330, ops 292, tft 173, dashboard 99, coaches 43, lcu 36,
coach_integration 19, lib 7, oss 1. Three rows are frozen files (core/game_snapshot.py 7,
ops/rc_dev_runtime.py 6, ops/rc_supervisor.py 30) and four are packaging-owned ops/launcher modules (202 sites):
counted, never edited, pinned by name so a frozen or launcher file gaining or losing a row is a visible edit.

The sites are counted, not rewritten, on purpose: the rule is cosmetic, ``Optional[X]`` is valid on every supported
interpreter, and rewriting 2812 annotations across 300 files would touch frozen and packaging files for no behaviour
gain. A NEW finding is a new ``Optional`` annotation: write ``X | None`` (valid in an annotation under the future
import), or add a row here on purpose.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_is_the_optional_name`` re-reads each finding's source and pins that the flagged span opens with the
  name ``Optional`` (bare or ``typing.``-qualified), so a site cannot change shape under a count that stays level.
- ``test_rule_is_ignored_in_ruff_toml`` pins that the rule stays unselected, so this is the only place it is watched.

Test code is not pinned. The run uses NO config (``--isolated``).

Re-pinned at the s197 true-audit landing to the merged tree: 2813 findings in 300 files (counts quoted above are
earlier measurements; the pinned constants below are authoritative).
"""
from __future__ import annotations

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

_RULES = "UP045"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")
_MESSAGE = "Use `X | None` for type annotations"

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/_minimap_bbox.py": 2,
    "agents/agent4_coach_mentor/cold_streak_detector.py": 5,
    "agents/agent4_coach_mentor/insight_detector.py": 4,
    "agents/daemon_slayer/_burst_off_axis.py": 5,
    "agents/daemon_slayer/_champion_ally_reach.py": 4,
    "agents/daemon_slayer/_crit_chance_overrides.py": 5,
    "agents/daemon_slayer/_crit_conversion_overrides.py": 2,
    "agents/daemon_slayer/_hsp_amp.py": 2,
    "agents/daemon_slayer/_item_ally_grant.py": 3,
    "agents/daemon_slayer/_kit_penetration.py": 4,
    "agents/daemon_slayer/_rank_mage.py": 10,
    "agents/daemon_slayer/_registries.py": 6,
    "agents/daemon_slayer/_rune_hsp_amp.py": 1,
    "agents/daemon_slayer/_rune_offense_grants.py": 12,
    "agents/daemon_slayer/_rune_resist_grants.py": 1,
    "agents/daemon_slayer/_rune_self_heal.py": 3,
    "agents/daemon_slayer/_rune_shield_grants.py": 1,
    "agents/daemon_slayer/_scaling_hsp.py": 5,
    "agents/daemon_slayer/ability_dps.py": 9,
    "agents/daemon_slayer/ability_hps.py": 10,
    "agents/daemon_slayer/beam.py": 6,
    "agents/daemon_slayer/burst.py": 29,
    "agents/daemon_slayer/cast_propensity.py": 4,
    "agents/daemon_slayer/cc_conditional.py": 2,
    "agents/daemon_slayer/combo.py": 6,
    "agents/daemon_slayer/dps.py": 7,
    "agents/daemon_slayer/dps_sweep.py": 2,
    "agents/daemon_slayer/dsp_live_consumers.py": 3,
    "agents/daemon_slayer/ehp.py": 12,
    "agents/daemon_slayer/enemy_runes.py": 2,
    "agents/daemon_slayer/engine.py": 4,
    "agents/daemon_slayer/fight_report.py": 6,
    "agents/daemon_slayer/focus_board.py": 4,
    "agents/daemon_slayer/hps.py": 16,
    "agents/daemon_slayer/hybrid.py": 18,
    "agents/daemon_slayer/kit_axis_credit.py": 4,
    "agents/daemon_slayer/mana_sim.py": 10,
    "agents/daemon_slayer/matchup.py": 8,
    "agents/daemon_slayer/onhit_dps.py": 11,
    "agents/daemon_slayer/rank.py": 23,
    "agents/daemon_slayer/rune_procs.py": 3,
    "agents/daemon_slayer/scenario_matrix.py": 10,
    "agents/daemon_slayer/self_shred.py": 7,
    "agents/daemon_slayer/server.py": 28,
    "agents/daemon_slayer/spike_markers.py": 5,
    "agents/daemon_slayer/summoners.py": 1,
    "agents/daemon_slayer/survivability_credit.py": 6,
    "agents/daemon_slayer/sustain.py": 1,
    "coach_integration/archetype_dispatch.py": 9,
    "coach_integration/enemy_stats.py": 10,
    "coaches/champ_pool_recommender.py": 7,
    "coaches/feedback.py": 2,
    "coaches/rune_pages.py": 6,
    "coaches/sr_draft_profile.py": 23,
    "coaches/sr_user_builds.py": 5,
    "core/aram_comp_verdict.py": 8,
    "core/aram_item_interaction.py": 15,
    "core/aram_item_interaction_context.py": 4,
    "core/archetype_mismatch.py": 5,
    "core/archetype_picks.py": 10,
    "core/augment_external_source.py": 13,
    "core/augment_recommender.py": 9,
    "core/auto_accept_pref.py": 3,
    "core/base_worker.py": 2,
    "core/build_order.py": 13,
    "core/build_order_precompute.py": 10,
    "core/build_order_variants.py": 10,
    "core/build_planner/champ_kit_data.py": 5,
    "core/build_planner/coherence.py": 5,
    "core/build_planner/fed_threat.py": 3,
    "core/build_planner/kit_synergy.py": 14,
    "core/build_planner/planner.py": 3,
    "core/build_planner/relax.py": 4,
    "core/build_planner/replan.py": 5,
    "core/build_planner/scoring.py": 2,
    "core/build_planner_legality.py": 2,
    "core/claude_project.py": 3,
    "core/coach_trace.py": 3,
    "core/coaching_payload.py": 8,
    "core/coaching_timestamps.py": 2,
    "core/comp_coverage.py": 7,
    "core/config_validator.py": 2,
    "core/cost_tracker.py": 8,
    "core/daemon_slayer_client.py": 120,
    "core/daemon_slayer_resolver.py": 11,
    "core/damage_mix.py": 3,
    "core/data_retention.py": 8,
    "core/death_recap.py": 22,
    "core/decision_detector.py": 21,
    "core/disk_guard.py": 12,
    "core/draft_elo_db.py": 7,
    "core/draft_meta_freshness.py": 8,
    "core/draft_score.py": 15,
    "core/ds_calibration.py": 5,
    "core/ds_calibration_agreement.py": 4,
    "core/ds_champion_fight_length.py": 1,
    "core/ds_onhit_ap_roster.py": 2,
    "core/ds_patch_resolver.py": 6,
    "core/ds_snapshot_cache.py": 1,
    "core/ds_support_route_overrides.py": 1,
    "core/duration_winrate.py": 7,
    "core/edge_watcher.py": 5,
    "core/event_callouts.py": 16,
    "core/failed_load_gate.py": 1,
    "core/feature_policy.py": 5,
    "core/focus_board_live.py": 19,
    "core/game_snapshot.py": 7,
    "core/game_window.py": 7,
    "core/heal_threat.py": 1,
    "core/highlight_reel.py": 17,
    "core/hot_reload.py": 17,
    "core/laning_cv_overrides.py": 8,
    "core/laning_scenario_precompute.py": 12,
    "core/laning_verdicts.py": 9,
    "core/lcu_pool.py": 10,
    "core/lcu_ranked.py": 8,
    "core/lead_projection.py": 2,
    "core/league_settings.py": 11,
    "core/live_benchmark_band.py": 7,
    "core/live_event_deriver.py": 14,
    "core/live_event_hub.py": 5,
    "core/live_item_tape.py": 9,
    "core/live_item_tape_store.py": 4,
    "core/live_session_recorder.py": 18,
    "core/liveclient_cache.py": 4,
    "core/log_retention.py": 3,
    "core/log_rotation.py": 4,
    "core/macro_context.py": 8,
    "core/macro_decision_tree.py": 4,
    "core/macro_response.py": 6,
    "core/match_metrics.py": 14,
    "core/math_core.py": 4,
    "core/mayhem_augment_source.py": 9,
    "core/metric_streamer.py": 8,
    "core/metrics_cache.py": 33,
    "core/minimap_blob_detect.py": 6,
    "core/minimap_districts.py": 2,
    "core/minimap_geometry.py": 2,
    "core/moment_marks.py": 12,
    "core/objective_playbook.py": 3,
    "core/obs_recorder.py": 39,
    "core/op_score_curve.py": 9,
    "core/op_score_shape.py": 4,
    "core/opening_tendency.py": 3,
    "core/patch_impact.py": 15,
    "core/perf_curve.py": 8,
    "core/personal_build_wr.py": 8,
    "core/pickban_targets.py": 6,
    "core/player_gpi.py": 11,
    "core/playstyle_labels.py": 7,
    "core/polled_json.py": 2,
    "core/port_handoff.py": 3,
    "core/precomputed_build_coach.py": 12,
    "core/precomputed_laning_coach.py": 34,
    "core/pro_match_index.py": 5,
    "core/queue_modes.py": 2,
    "core/rank_tier_source.py": 4,
    "core/recycle_bin.py": 8,
    "core/replay_history.py": 7,
    "core/riot_api.py": 25,
    "core/riot_api_cache.py": 9,
    "core/riot_retry.py": 1,
    "core/self_cast_log.py": 20,
    "core/session_hygiene.py": 9,
    "core/snowball_elasticity.py": 7,
    "core/sr_aram_worker.py": 3,
    "core/sr_schedule.py": 6,
    "core/synergy_external_source.py": 2,
    "core/tft_stage_gate.py": 19,
    "core/tft_worker.py": 6,
    "core/vision_routing.py": 6,
    "core/vision_tracker.py": 10,
    "core/vod_alignment.py": 7,
    "core/vod_retention.py": 24,
    "core/ward_events.py": 6,
    "core/ward_producer.py": 12,
    "dashboard/_arm_confirm.py": 6,
    "dashboard/_cs_retention.py": 3,
    "dashboard/_idempotency.py": 3,
    "dashboard/_vision_watchdog.py": 7,
    "dashboard/api_schema.py": 12,
    "dashboard/routes_build_plan.py": 1,
    "dashboard/routes_events.py": 4,
    "dashboard/routes_scouting.py": 3,
    "dashboard/routes_team_context.py": 15,
    "dashboard/routes_tft.py": 34,
    "dashboard/view_router_state.py": 10,
    "lcu/lcu_pregame.py": 10,
    "lcu/lcu_rune_writer.py": 24,
    "lcu/local_cell.py": 2,
    "lib/game_data/fetch.py": 1,
    "lib/wiki_consent.py": 6,
    "ops/audit/item_prose_drift_check.py": 12,
    "ops/launcher/first_run.py": 36,
    "ops/launcher/service_host.py": 55,
    "ops/launcher/update_cycle.py": 64,
    "ops/launcher/updater.py": 47,
    "ops/loop/fleet_route.py": 8,
    "ops/loop/headless_env.py": 5,
    "ops/rc_dev_runtime.py": 6,
    "ops/rc_incident_log.py": 3,
    "ops/rc_self_monitor.py": 11,
    "ops/rc_state_validator.py": 7,
    "ops/rc_supervisor.py": 30,
    "ops/rc_transactional_deploy.py": 6,
    "oss/win32_atomic_io/src/win32_atomic_io/_atomic.py": 1,
    "tft/engine/compare.py": 2,
    "tft/engine/comps.py": 27,
    "tft/engine/milestones.py": 7,
    "tft/engine/recommend.py": 15,
    "tft/local_player.py": 5,
    "tft/rounds/accuracy.py": 5,
    "tft/rounds/ground_truth.py": 7,
    "tft/rounds/store.py": 9,
    "tft/sources/eog_file.py": 36,
    "tft/sources/tft_log.py": 3,
    "tft/tft_final_board.py": 11,
    "tft/tft_placement.py": 25,
    "tft/tft_scouting.py": 24,
    "tools/aram_shadow_report.py": 4,
    "tools/arena_shadow_report.py": 5,
    "tools/build_installer.py": 5,
    "tools/build_portable.py": 23,
    "tools/build_python_embed.py": 14,
    "tools/build_third_party_notices.py": 22,
    "tools/champ_select_shadow_report.py": 2,
    "tools/champion_loadout_autogen.py": 1,
    "tools/ci_impact_selector.py": 9,
    "tools/console_flash_attribute.py": 10,
    "tools/console_flash_control.py": 1,
    "tools/console_flash_detector.py": 1,
    "tools/daemon_slayer_build_orders_generate.py": 1,
    "tools/daemon_slayer_cdragon_ratio_extract.py": 20,
    "tools/daemon_slayer_cdragon_spell_extract.py": 15,
    "tools/daemon_slayer_pickban_targets_generate.py": 2,
    "tools/daemon_slayer_wiki_ability_extract.py": 15,
    "tools/daemon_slayer_wiki_stats_extract.py": 30,
    "tools/det_coach_shadow_report.py": 7,
    "tools/ds_feed_watch.py": 13,
    "tools/ds_keepalive.py": 4,
    "tools/ds_patch_diff.py": 5,
    "tools/ds_wiki_staleness_check.py": 21,
    "tools/gated_ds_flag_eyeball.py": 13,
    "tools/gated_g236_loadout_push.py": 1,
    "tools/gated_g237_lband_shadow.py": 7,
    "tools/gated_g238_top_pick_flip.py": 11,
    "tools/gated_g239_wave_clock.py": 2,
    "tools/gated_g240_ratio_spot.py": 6,
    "tools/gated_g242_zoi_check.py": 1,
    "tools/gated_g245_spawn_stream.py": 7,
    "tools/gated_g246_killer_readers.py": 1,
    "tools/gated_g303_variant_reach.py": 5,
    "tools/gated_g316_shadow_game_id.py": 3,
    "tools/gated_g412_capgap_chip.py": 2,
    "tools/gated_g413_pulse_ration.py": 1,
    "tools/gated_g416_counter_chips.py": 4,
    "tools/gated_g417_onhit_render.py": 9,
    "tools/gated_g418_jhin_lethality.py": 7,
    "tools/gated_g419_cache_freeze.py": 5,
    "tools/gated_g423_base_capture.py": 7,
    "tools/gated_g424_calib_ready.py": 6,
    "tools/gated_g426_pgr_edge.py": 6,
    "tools/gated_lx01_draft_check.py": 23,
    "tools/gated_lx02_payload_check.py": 4,
    "tools/gated_lx03_session_check.py": 4,
    "tools/gated_lx04_cast_check.py": 8,
    "tools/gated_lx05_tape_check.py": 8,
    "tools/gated_lx06_events_check.py": 14,
    "tools/gated_lx07_recap_check.py": 9,
    "tools/gated_lx08_ranks_check.py": 3,
    "tools/gated_lx09_mark_check.py": 12,
    "tools/hz_mismatch_diagnose.py": 8,
    "tools/hz_shadow_arena_contamination.py": 7,
    "tools/hz_shadow_report.py": 9,
    "tools/inbox_responder_exec.py": 8,
    "tools/inbox_responder_procs.py": 6,
    "tools/inbox_responder_runner.py": 52,
    "tools/inbox_responder_spawn.py": 9,
    "tools/landing_sampler.py": 24,
    "tools/laning_verdict_information_probe.py": 1,
    "tools/live_benchmark_band_report.py": 1,
    "tools/macro_response_shadow_report.py": 2,
    "tools/objective_playbook_shadow_report.py": 3,
    "tools/ocr_shadow_report.py": 1,
    "tools/outbound_reciprocity_check.py": 12,
    "tools/package_portable.py": 5,
    "tools/regen_arena_laning_table.py": 1,
    "tools/replay_build_order_validate.py": 16,
    "tools/replay_laning_verdict_validate.py": 13,
    "tools/replay_matchup_validate.py": 6,
    "tools/replay_pickban_validate.py": 9,
    "tools/replay_session.py": 12,
    "tools/shadow_archive_split.py": 3,
    "tools/sibling_name_sweep.py": 35,
    "tools/sibling_sweep_ci.py": 1,
    "tools/spec_watch.py": 5,
    "tools/start_daemon_slayer.py": 2,
    "tools/start_ds_matchdb_mcp.py": 2,
    "tools/web_ascii_sweep.py": 3,
}

# Frozen files that carry a row: counted, never edited.
_FROZEN_ROWS = {"core/game_snapshot.py", "ops/rc_dev_runtime.py", "ops/rc_supervisor.py"}

_DIR_TOTALS = {
    "core": 1125, "tools": 675, "agents": 332, "ops": 290, "tft": 176, "dashboard": 98, "coaches": 43,
    "lcu": 36, "coach_integration": 19, "lib": 7, "oss": 1,
}


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    cmd = [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39",
           "--line-length", "120", "--no-fix", "--no-cache", "--output-format", "json",
           "--select", _RULES, *args]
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


def _prod_findings() -> list[tuple[str, dict]]:
    """(file, ruff finding) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            assert d["location"]["row"] == d["end_location"]["row"], "a finding spans more than one line"
            out.append((rel, d))
    return sorted(out, key=lambda t: (t[0], t[1]["location"]["row"], t[1]["location"]["column"]))


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production UP045 census moved: a new finding is a new Optional annotation (write X | None, or add a "
        f"row here on purpose); a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    # s144 S144-T-2699: -1 core/riot_api_cache.py (RiotApiCache.get_ttl now
    # reads dict | list | None).
    # s201 landing merge: re-measured on the merged tree of the seven s144 lanes
    assert sum(_CENSUS.values()) == 2802
    assert len(_CENSUS) == 299
    totals: Counter = Counter()
    for rel, n in _CENSUS.items():
        totals[rel.split("/")[0]] += n
    assert dict(totals) == _DIR_TOTALS
    assert {rel for rel in _CENSUS if rel in _FROZEN_ROWS} == _FROZEN_ROWS
    assert sum(n for rel, n in _CENSUS.items() if rel in _FROZEN_ROWS) == 43
    assert sum(n for rel, n in _CENSUS.items() if rel.startswith("ops/launcher/")) == 202
    reserved = ("main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py",
                "app/__init__.py", "app/_loop.py", "app/_health_monitor.py", "app/_remediation.py",
                "app/_state_authority.py", "app/_overlay_manager.py", "app/_game_lifecycle.py",
                "ops/loop/slots.py", "ops/loop/winmutex.py")
    assert not [rel for rel in _CENSUS if rel in reserved], "an unpinned frozen or byte-pinned file carries a row"
    assert not [rel for rel in _CENSUS if rel.startswith("ops/fleet_kit/")], "a vendored kit row"


def test_every_site_is_the_optional_name():
    """Each finding's span opens with the name ``Optional``; the message is the one UP045 message."""
    cache: dict[str, list[str]] = {}
    for rel, d in _prod_findings():
        assert d["message"] == _MESSAGE, f"{rel}: unexpected UP045 message {d['message']!r}"
        lines = cache.setdefault(rel, (REPO_ROOT / rel).read_text(encoding="utf-8").splitlines())
        row = d["location"]["row"]
        start, end = d["location"]["column"] - 1, d["end_location"]["column"] - 1
        head = lines[row - 1][start:end].split("[", 1)[0]
        assert head == "Optional" or head.endswith(".Optional"), f"{rel}:{row} flags {head!r}, not Optional"


def test_rule_is_ignored_in_ruff_toml():
    """UP045 stays in the ignore list and the UP family stays selected, so this census is the only watch on it."""
    lint = tomllib.loads((REPO_ROOT / "ruff.toml").read_text(encoding="utf-8"))["lint"]
    assert "UP045" in lint["ignore"]
    assert "UP" in lint["select"], "the UP family is the one that would carry UP045 if the ignore were lifted"


def test_probe_flags_optional_only_under_the_future_import():
    """Positive control: Optional is flagged under the future import; a union spelling and a bare module are not."""
    with_future = "\n".join([
        "from __future__ import annotations",
        "from typing import Optional",
        "a: Optional[int] = None",
        "b: int | None = None",
        "def f(x: Optional[str]) -> int | None:",
        "    return None",
    ]) + "\n"
    found = _ruff(["--stdin-filename", "probe.py", "-"], stdin=with_future)
    assert [(d["location"]["row"], d["message"]) for d in found] == [(3, _MESSAGE), (5, _MESSAGE)]
    # Without the future import the annotation is runtime-evaluated on py39, so the rule stays silent.
    without_future = "from typing import Optional\na: Optional[int] = None\n"
    assert _ruff(["--stdin-filename", "probe.py", "-"], stdin=without_future) == []
