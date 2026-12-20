"""S144-P-858 - ruff TRY003 (a long message built outside the exception class) is pinned as an exact production census.

ruff.toml selects only E, F, I, UP, B and BLE, so the tryceratops family (``TRY``) is never run for TRY003; its
siblings TRY004 (S144-P-768), TRY300 (S144-P-783), TRY301 (S144-P-769) and TRY400 (S144-P-767) each have a census,
and so do the message-shape pair EM101 (S144-P-845) and EM102 (S144-P-846); TRY003 had none. Measured 2026-11-13 with ``ruff --isolated --target-version py39
--select TRY003`` over every tracked ``.py`` that is not test code (a ``tests/`` or ``*/tests/`` path), minus the
vendored ``ops/fleet_kit`` and the agent3 suite: 1632 findings in 326 files (re-pinned at the s180 repo landing). It is a STABLE rule (a ``--preview`` run
reported the same count when first measured).

What the sites are, so a reader does not have to re-derive them:

- Ruff anchors one finding on the WHOLE exception expression of a ``raise``: the span is exactly the ``Name(...)`` call
  (every one of the 1632), not the message inside it. 403 span more than one line.
- 1631 pass one positional argument and 1 passes two; none passes a keyword. 1163 start with an f-string and 469 with a
  plain string literal. 1610 name a bare class and 22 an attribute such as ``mod.Error``.
- 123 distinct exception names carry them: ValueError 605, SystemExit 84, RuntimeError 79, TypeError 55, InputError
  45, ParseError 36, Refused 35 and ConfigError 30 are the eight largest.
- By top-level directory: tools 447, core 360, ops 282, agents 201, lib 76, tft 68, docs 46, scripts 86, dashboard 30,
  coaches 16, vision_server 10, lcu 7, game_reader 1, <root> 1, mc 1.
- Four frozen files carry rows (``core/game_snapshot.py`` 1, ``core/log_setup.py`` 1, ``lcu/lcu_client.py`` 2,
  ``ops/rc_supervisor.py`` 3), both cross-repo byte-pinned files carry one row each (``ops/loop/slots.py``,
  ``ops/loop/winmutex.py``) and four packaging-owned ``ops/launcher`` files carry 142 sites: counted, never edited,
  pinned by name.

The sites are counted, not rewritten, on purpose: the rule asks for the message to move into a custom exception
subclass, and a message that already names its operands in an f-string reads the same in the traceback. Moving 1632
messages into 326 files (six of them frozen or byte-pinned) buys no behaviour here. A NEW finding is a new long-message
raise: either give the message a home in the exception class, or add a row here on purpose.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_is_a_whole_raise_call`` re-reads each finding's source span, finds the ``raise Name(...)`` whose
  call spans exactly it and pins the exception-name, argument-shape, line-span and callee splits, so a site cannot
  change shape under a count that happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``), so the ruff.toml select list cannot hide a finding.

Re-pinned at the s197 true-audit landing to the merged tree: 1626 findings in 325 files (counts quoted above are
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

_RULE = "TRY003"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/_minimap_bbox.py": 10,
    "agents/_supervisor_common.py": 6,
    "agents/_supervisor_ephemeral.py": 11,
    "agents/_supervisor_http.py": 4,
    "agents/agent2_backend/backfill_kda.py": 1,
    "agents/agent2_backend/db_schema.py": 1,
    "agents/agent2_backend/file_ingest.py": 1,
    "agents/agent2_backend/game_ingest.py": 1,
    "agents/agent2_backend/migration_rewind.py": 2,
    "agents/agent2_backend/pipeline/orchestrator.py": 9,
    "agents/agent2_backend/ws_server.py": 2,
    "agents/agent4_coach_mentor/analyzer.py": 2,
    "agents/agent4_coach_mentor/ui_applier.py": 19,
    "agents/agent7_context/input_parser.py": 9,
    "agents/agent7_context/ui_feedback.py": 1,
    "agents/agent7_context/warm_session.py": 8,
    "agents/daemon_slayer/_ability_base_overrides.py": 5,
    "agents/daemon_slayer/_effects_types.py": 10,
    "agents/daemon_slayer/_rank_mage.py": 2,
    "agents/daemon_slayer/_registries.py": 11,
    "agents/daemon_slayer/abilities.py": 8,
    "agents/daemon_slayer/ability_dps.py": 4,
    "agents/daemon_slayer/ability_hps.py": 1,
    "agents/daemon_slayer/beam.py": 3,
    "agents/daemon_slayer/boot_utility.py": 3,
    "agents/daemon_slayer/burst.py": 9,
    "agents/daemon_slayer/cc_conditional.py": 8,
    "agents/daemon_slayer/data_loader.py": 8,
    "agents/daemon_slayer/dps.py": 5,
    "agents/daemon_slayer/dps_sweep.py": 1,
    "agents/daemon_slayer/ehp.py": 10,
    "agents/daemon_slayer/fight_report.py": 1,
    "agents/daemon_slayer/hps.py": 10,
    "agents/daemon_slayer/hybrid.py": 3,
    "agents/daemon_slayer/mode_variants.py": 1,
    "agents/daemon_slayer/onhit_dps.py": 2,
    "agents/daemon_slayer/rank.py": 2,
    "agents/daemon_slayer/scenario_matrix.py": 1,
    "agents/daemon_slayer/server.py": 1,
    "agents/daemon_slayer/stats.py": 2,
    "agents/daemon_slayer/ult_rates.py": 1,
    "agents/supervisor.py": 6,
    "coaches/_arena_item_advisor.py": 1,
    "coaches/rune_pages.py": 4,
    "coaches/sr_draft_profile.py": 3,
    "coaches/sr_user_builds.py": 8,
    "core/aram_comp_verdict.py": 3,
    "core/aram_item_interaction.py": 4,
    "core/archetype_picks.py": 7,
    "core/augment_external_source.py": 11,
    "core/auto_accept_pref.py": 1,
    "core/build_order_precompute.py": 2,
    "core/build_planner/planner.py": 5,
    "core/build_planner/relax.py": 36,
    "core/build_planner/replan.py": 1,
    "core/build_planner_legality.py": 1,
    "core/claude_project.py": 1,
    "core/coaching_timestamps.py": 1,
    "core/cohort_baseline.py": 6,
    "core/comp_coverage.py": 2,
    "core/daemon_slayer_client.py": 3,
    "core/damage_mix.py": 10,
    "core/disk_guard.py": 1,
    "core/draft_elo.py": 1,
    "core/draft_elo_db.py": 7,
    "core/ds_calibration.py": 1,
    "core/ds_onhit_ap_roster.py": 2,
    "core/ds_support_route_overrides.py": 2,
    "core/edge_watcher.py": 4,
    "core/event_patterns.py": 1,
    "core/failed_load_gate.py": 3,
    "core/game_snapshot.py": 1,
    "core/hot_reload.py": 1,
    "core/http_head_deadline.py": 1,
    "core/hud_settings.py": 2,
    "core/item_wpa.py": 1,
    "core/lcu_events.py": 3,
    "core/lcu_mastery.py": 2,
    "core/lcu_pool.py": 2,
    "core/league_settings.py": 1,
    "core/live_event_hub.py": 2,
    "core/live_metrics.py": 2,
    "core/live_session_recorder.py": 6,
    "core/log_retention.py": 6,
    "core/log_rotation.py": 3,
    "core/log_setup.py": 1,
    "core/match_metrics.py": 2,
    "core/math_core.py": 5,
    "core/mayhem_augment_source.py": 6,
    "core/minimap_identity.py": 1,
    "core/moment_marks.py": 9,
    "core/operator_notify.py": 1,
    "core/port_handoff.py": 3,
    "core/ports.py": 3,
    "core/post_game_score.py": 4,
    "core/pro_match_index.py": 11,
    "core/prom_metrics.py": 8,
    "core/provider_cascade.py": 8,
    "core/rank_tier_source.py": 11,
    "core/raw_documents.py": 9,
    "core/replay_analysis.py": 7,
    "core/replay_camera.py": 24,
    "core/replay_history.py": 5,
    "core/replay_roster.py": 7,
    "core/replay_seek.py": 12,
    "core/resolved_wr.py": 1,
    "core/riot_api.py": 1,
    "core/riot_api_cache.py": 1,
    "core/riot_retry.py": 9,
    "core/rofl_archive.py": 2,
    "core/rofl_stats_backfill.py": 12,
    "core/rune_wpa.py": 1,
    "core/screen_grab.py": 1,
    "core/sgp_client.py": 2,
    "core/shaper.py": 2,
    "core/skill_wpa.py": 1,
    "core/sr_aram_worker.py": 1,
    "core/sr_schedule.py": 9,
    "core/summoner_spell_wpa.py": 1,
    "core/synergy_external_source.py": 13,
    "core/tft_stage_gate.py": 1,
    "core/vision_template_match.py": 2,
    "core/vision_token.py": 3,
    "core/vod_retention.py": 2,
    "dashboard/_deterministic_coaching.py": 5,
    "dashboard/_handler.py": 1,
    "dashboard/_idempotency.py": 3,
    "dashboard/_writers.py": 4,
    "dashboard/routes_cc_blended_ehp_threat.py": 2,
    "dashboard/routes_cc_conditional_pressure.py": 2,
    "dashboard/routes_dictionary.py": 6,
    "dashboard/routes_ds_profile.py": 1,
    "dashboard/routes_ds_relscore.py": 2,
    "dashboard/routes_ops_panels.py": 1,
    "dashboard/routes_snowball_elasticity.py": 1,
    "dashboard/routes_vision_calibrator.py": 1,
    "dashboard/server.py": 1,
    "docs/_overlap/tally_overlap.py": 4,
    "docs/_rescore/aggregation_sweep.py": 3,
    "docs/_rescore/band_recompute.py": 3,
    "docs/_rsc_score/calibrate.py": 12,
    "docs/_rsc_score/calibrate_rep.py": 12,
    "docs/_rsc_score/tally_cal.py": 12,
    "game_reader/snapshot_normalizer.py": 1,
    "item_advisor.py": 1,
    "lcu/lcu_client.py": 2,
    "lcu/lcu_rune_writer.py": 3,
    "lcu/lockfile_notice.py": 2,
    "lib/ddragon/fetch.py": 7,
    "lib/game_data/build.py": 8,
    "lib/game_data/fetch.py": 10,
    "lib/game_data/lua_text.py": 2,
    "lib/game_data/replay.py": 1,
    "lib/game_data/sources.py": 16,
    "lib/http/client.py": 11,
    "lib/modes.py": 10,
    "lib/scrapers/_base.py": 10,
    "lib/wiki_consent.py": 1,
    "mc/handler.py": 1,
    "ops/audit/ds_perm_swarm/build_aram_archetype_override.py": 1,
    "ops/audit/ds_perm_swarm/build_kit_axis_item_credit.py": 1,
    "ops/audit/ds_perm_swarm/build_marksman_offclass_exempt.py": 1,
    "ops/audit/ds_perm_swarm/consolidate.py": 1,
    "ops/audit/ds_perm_swarm/credit_table_check.py": 3,
    "ops/audit/item_ah_drift_check.py": 4,
    "ops/audit/item_pen_drift_check.py": 4,
    "ops/audit/item_prose_drift_check.py": 9,
    "ops/launcher/first_run.py": 1,
    "ops/launcher/service_host.py": 36,
    "ops/launcher/update_cycle.py": 3,
    "ops/launcher/updater.py": 102,
    "ops/loop/adjudicator.py": 1,
    "ops/loop/claude_stub.py": 1,
    "ops/loop/done_sentinel.py": 1,
    "ops/loop/drain_waves_2_3.py": 6,
    "ops/loop/executor.py": 2,
    "ops/loop/fleet_route.py": 13,
    "ops/loop/inbox_tick.py": 4,
    "ops/loop/intents.py": 4,
    "ops/loop/interrupt.py": 1,
    "ops/loop/lane_backoff.py": 1,
    "ops/loop/lane_launcher.py": 11,
    "ops/loop/lane_model_log.py": 1,
    "ops/loop/lane_run_ledger.py": 1,
    "ops/loop/lane_status_landdue.py": 1,
    "ops/loop/lanes.py": 9,
    "ops/loop/proc_tree.py": 2,
    "ops/loop/repo_review.py": 1,
    "ops/loop/scratch_root.py": 8,
    "ops/loop/slots.py": 1,
    "ops/loop/steer.py": 3,
    "ops/loop/winmutex.py": 1,
    "ops/migrate/e_move_helpers.py": 4,
    "ops/phase3_setup.py": 6,
    "ops/rc_incident_log.py": 2,
    "ops/rc_supervisor.py": 3,
    "ops/rc_transactional_deploy.py": 28,
    "scripts/build_spell_cast_rates.py": 2,
    "scripts/cache_ddragon_assets.py": 2,
    "scripts/champion_drift_alerts.py": 12,
    "scripts/discover_champion_codes.py": 13,
    "scripts/fetch_cdragon_tft.py": 5,
    "scripts/fetch_external_tft_meta.py": 4,
    "scripts/fetch_tft_icons.py": 2,
    "scripts/patch_champion.py": 13,
    "scripts/precommit_pycompile.py": 8,
    "scripts/probe_missing_codes.py": 3,
    "scripts/repair_tft_match_rows.py": 12,
    "scripts/rewind_catchup.py": 4,
    "scripts/tft_patch_delta.py": 6,
    "scripts/validate_build_data.py": 6,
    "tft/assets/icon_cache.py": 7,
    "tft/cv/ocr_fields.py": 2,
    "tft/cv/profile.py": 35,
    "tft/rounds/schema.py": 4,
    "tft/rounds/store.py": 10,
    "tft/sources/tft_log.py": 3,
    "tft/tft_ocr_reader.py": 3,
    "tft/tft_placement.py": 1,
    "tft/tft_roll_odds.py": 3,
    "tools/_perseus_rpc.py": 5,
    "tools/ascii_escape_py.py": 4,
    "tools/ascii_rule.py": 1,
    "tools/atlas_fonts.py": 19,
    "tools/backfill_home_items_from_rewind.py": 4,
    "tools/backfill_match_ingest_misattribution.py": 5,
    "tools/backup_irreplaceable.py": 10,
    "tools/build_order_coverage.py": 4,
    "tools/build_portable.py": 9,
    "tools/build_python_embed.py": 13,
    "tools/build_third_party_notices.py": 9,
    "tools/bytecode_hygiene.py": 4,
    "tools/champion_loadout_collapse_to_paths.py": 1,
    "tools/champion_loadout_sweep_item_s8.py": 4,
    "tools/ci_impact_selector.py": 1,
    "tools/ci_watchdog.py": 1,
    "tools/cost_health_watchdog.py": 1,
    "tools/credential_history_scan.py": 3,
    "tools/daemon_slayer_abilities_extract.py": 1,
    "tools/daemon_slayer_build_orders_generate.py": 1,
    "tools/daemon_slayer_cdragon_ratio_extract.py": 27,
    "tools/daemon_slayer_cdragon_spell_extract.py": 5,
    "tools/daemon_slayer_extract.py": 17,
    "tools/daemon_slayer_wiki_ability_extract.py": 5,
    "tools/daemon_slayer_wiki_stats_extract.py": 10,
    "tools/ddragon_mirror_refresh.py": 7,
    "tools/ds_allyamp_build.py": 3,
    "tools/ds_antitank_build.py": 3,
    "tools/ds_cc_conditional_to_json.py": 1,
    "tools/ds_cc_output_build.py": 3,
    "tools/ds_cross_eval/probe_champion.py": 4,
    "tools/ds_extendedduel_build.py": 3,
    "tools/ds_feed_watch.py": 1,
    "tools/ds_mobility_build.py": 3,
    "tools/ds_objdamage_build.py": 3,
    "tools/ds_parity_run.py": 1,
    "tools/ds_patch_diff.py": 6,
    "tools/ds_scaling_build.py": 6,
    "tools/ds_sustain_build.py": 3,
    "tools/ds_threatrange_build.py": 3,
    "tools/ds_waveclear_build.py": 6,
    "tools/ds_wiki_staleness_check.py": 1,
    "tools/ds_windup_offset_compare.py": 2,
    "tools/ds_zonecontrol_build.py": 3,
    "tools/gated_ds_flag_eyeball.py": 1,
    "tools/gated_g101_cs_cards.py": 7,
    "tools/gated_g103_cc_pressure.py": 3,
    "tools/gated_g232_layout_diff.py": 9,
    "tools/gated_g237_lband_shadow.py": 2,
    "tools/gated_g238_top_pick_flip.py": 3,
    "tools/gated_g239_wave_clock.py": 5,
    "tools/gated_g240_ratio_spot.py": 35,
    "tools/gated_g241_ocr_native.py": 1,
    "tools/gated_g245_spawn_stream.py": 1,
    "tools/gated_g311_cc_blended_chip.py": 3,
    "tools/gated_g412_capgap_chip.py": 3,
    "tools/gated_g416_counter_chips.py": 1,
    "tools/gated_g417_onhit_render.py": 1,
    "tools/gated_g419_cache_freeze.py": 5,
    "tools/gated_g423_base_capture.py": 1,
    "tools/gated_g424_calib_ready.py": 3,
    "tools/gated_g426_pgr_edge.py": 1,
    "tools/gated_g506_debounce_lag.py": 1,
    "tools/gated_live_probe.py": 2,
    "tools/gated_lx01_draft_check.py": 1,
    "tools/gated_lx05_tape_check.py": 2,
    "tools/gated_lx06_events_check.py": 2,
    "tools/gated_lx11_minimap_check.py": 22,
    "tools/gated_tft15_planner.py": 1,
    "tools/gated_tft_lt02r.py": 3,
    "tools/gen_state_schema.py": 1,
    "tools/hotfix_ranged_only_melee_loadouts.py": 1,
    "tools/hotkey_listener.py": 1,
    "tools/ignored_prune_manifest.py": 1,
    "tools/inbox_responder_runner.py": 1,
    "tools/lane_doc_sections.py": 6,
    "tools/lane_usage_median.py": 1,
    "tools/md_guard_selector.py": 1,
    "tools/moon_sync_poller.py": 3,
    "tools/overlay_live_frame_probe.py": 1,
    "tools/perseus_recall.py": 1,
    "tools/phase_watcher.py": 2,
    "tools/precommit_gate.py": 4,
    "tools/progress_watch.py": 3,
    "tools/ratchet_rules_union.py": 3,
    "tools/rc_facts.py": 2,
    "tools/regen_arena_laning_table.py": 3,
    "tools/regen_ranged_marksman_builds_item213.py": 7,
    "tools/repin_subagent_cli.py": 8,
    "tools/replay_session.py": 2,
    "tools/rewrite_sha_citations.py": 1,
    "tools/rm_id_registry.py": 1,
    "tools/rofl_tracked_backfill.py": 1,
    "tools/run_phase2_perf.py": 1,
    "tools/screen_agent.py": 2,
    "tools/session_checklist.py": 6,
    "tools/shadow_archive_split.py": 2,
    "tools/sibling_name_sweep.py": 8,
    "tools/slot_bucket_audit.py": 1,
    "tools/spec_watch.py": 7,
    "tools/stop_claim_gate.py": 8,
    "tools/strip_em_dashes.py": 1,
    "tools/tft_cv_accuracy.py": 3,
    "tools/upstream_drift_check.py": 9,
    "tools/web_ascii_sweep.py": 1,
    "vision_server/_config.py": 1,
    "vision_server/_inference.py": 3,
    "vision_server/_pool.py": 3,
    "vision_server/_stats.py": 3,
}

# The frozen files that carry a row (CLAUDE.md "Frozen files"): counted, never edited.
_FROZEN_ROWS = {
    "core/game_snapshot.py": 1,
    "core/log_setup.py": 1,
    "lcu/lcu_client.py": 2,
    "ops/rc_supervisor.py": 3,
}

# The cross-repo byte-pinned pair (SHARED_SHA256): counted, never edited.
_BYTE_PINNED_ROWS = {
    "ops/loop/slots.py": 1,
    "ops/loop/winmutex.py": 1,
}

# Packaging-owned files (ops/launcher/**): counted only.
_LAUNCHER_ROWS = {
    "ops/launcher/first_run.py": 1,
    "ops/launcher/service_host.py": 36,
    "ops/launcher/update_cycle.py": 3,
    "ops/launcher/updater.py": 102,
}

# s201 landing merge: re-measured on the merged tree of the seven s144 lanes
_TOP_EXCEPTIONS = {"ValueError": 610, "SystemExit": 84, "RuntimeError": 82, "TypeError": 55, "InputError": 45,
                   "ParseError": 36, "Refused": 35, "ConfigError": 30}
_DISTINCT_EXCEPTIONS = 124   # REL-4 s185 C39: updater.ShellTooOldError (2 sites moved off ManifestError)
_MULTI_LINE_CALLS = 408
_ATTRIBUTE_CALLEES = 22
_FSTRING_FIRST_ARG = 1164
_LITERAL_FIRST_ARG = 471
_TWO_ARG_CALLS = 1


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
    """(file, first row, last row, first char column, end char column) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"], d["end_location"]["row"], d["location"]["column"] - 1,
                        d["end_location"]["column"] - 1))
    return sorted(out)


def _raise_for_span(tree: ast.AST, lines: list[str], first: int, last: int, col: int, end_col: int) -> ast.Raise:
    """The ``raise`` whose exception call spans exactly the (row, char column) range of a finding."""
    byte_col = len(lines[first - 1][:col].encode("utf-8"))
    byte_end = len(lines[last - 1][:end_col].encode("utf-8"))
    hits = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
            call = node.exc
            if (call.lineno == first and call.col_offset == byte_col
                    and call.end_lineno == last and call.end_col_offset == byte_end):
                hits.append(node)
    assert len(hits) == 1, f"rows {first}-{last}: {len(hits)} raise calls span exactly that range"
    return hits[0]


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, *_ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production TRY003 census moved: a new finding is a new long-message raise (give the message a home in "
        f"the exception class, or add a row here on purpose); a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    assert sum(_CENSUS.values()) == 1635
    assert len(_CENSUS) == 329
    assert sum(1 for n in _CENSUS.values() if n == 1) == 105
    assert max(_CENSUS.values()) == 102
    assert sum(1 for rel in _CENSUS if rel.startswith("tools/")) == 105
    assert sum(n for rel, n in _CENSUS.items() if rel.startswith("tools/")) == 449
    assert sum(1 for rel in _CENSUS if rel.startswith("core/")) == 78
    assert sum(n for rel, n in _CENSUS.items() if rel.startswith("core/")) == 351
    assert sum(1 for rel in _CENSUS if rel.startswith("ops/")) == 38
    assert sum(n for rel, n in _CENSUS.items() if rel.startswith("ops/")) == 282
    assert sum(n for rel, n in _CENSUS.items() if rel.startswith("agents/")) == 205
    assert sum(n for rel, n in _CENSUS.items() if rel.startswith("lib/")) == 76
    assert sum(n for rel, n in _CENSUS.items() if rel.startswith("tft/")) == 68
    assert not [rel for rel in _CENSUS if rel.startswith("ops/fleet_kit/")], "the vendored kit carries a row"


def test_frozen_byte_pinned_and_packaging_rows_are_exactly_the_named_files():
    frozen = {
        "main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
        "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/__init__.py", "app/_loop.py", "app/_health_monitor.py",
        "app/_remediation.py", "app/_state_authority.py", "app/_overlay_manager.py", "app/_game_lifecycle.py",
    }
    assert {rel: n for rel, n in _CENSUS.items() if rel in frozen} == _FROZEN_ROWS
    pinned = {"ops/loop/slots.py", "ops/loop/winmutex.py"}
    assert {rel: n for rel, n in _CENSUS.items() if rel in pinned} == _BYTE_PINNED_ROWS
    assert {rel: n for rel, n in _CENSUS.items() if rel.startswith("ops/launcher/")} == _LAUNCHER_ROWS
    assert sum(_LAUNCHER_ROWS.values()) == 142


def test_every_site_is_a_whole_raise_call():
    parsed: dict[str, tuple[ast.AST, list[str]]] = {}
    names: Counter = Counter()
    multi = attribute = fstring = literal = two_args = 0
    for rel, first, last, col, end_col in _prod_findings():
        if rel not in parsed:
            source = (REPO_ROOT / rel).read_text(encoding="utf-8")
            parsed[rel] = (ast.parse(source), source.splitlines())
        tree, lines = parsed[rel]
        call = _raise_for_span(tree, lines, first, last, col, end_col).exc
        assert not call.keywords, f"{rel}:{first}: a keyword argument on a TRY003 call"
        assert call.args, f"{rel}:{first}: a TRY003 call with no argument"
        func = call.func
        assert isinstance(func, (ast.Name, ast.Attribute)), f"{rel}:{first}: unexpected callee {type(func).__name__}"
        if isinstance(func, ast.Attribute):
            attribute += 1
            names[func.attr] += 1
        else:
            names[func.id] += 1
        head = call.args[0]
        if isinstance(head, ast.JoinedStr):
            fstring += 1
        else:
            assert isinstance(head, ast.Constant) and isinstance(head.value, str), (
                f"{rel}:{first}: first argument is neither an f-string nor a string literal"
            )
            literal += 1
        if len(call.args) == 2:
            two_args += 1
        else:
            assert len(call.args) == 1, f"{rel}:{first}: {len(call.args)} positional arguments"
        if last > first:
            multi += 1
    assert sum(names.values()) == 1635
    assert len(names) == _DISTINCT_EXCEPTIONS
    assert {k: names[k] for k in _TOP_EXCEPTIONS} == _TOP_EXCEPTIONS
    assert [n for _, n in names.most_common(8)] == sorted(_TOP_EXCEPTIONS.values(), reverse=True)
    assert multi == _MULTI_LINE_CALLS
    assert attribute == _ATTRIBUTE_CALLEES
    assert fstring == _FSTRING_FIRST_ARG
    assert literal == _LITERAL_FIRST_ARG
    assert two_args == _TWO_ARG_CALLS


def test_ruff_toml_never_selects_the_tryceratops_family():
    text = (REPO_ROOT / "ruff.toml").read_text(encoding="utf-8")
    assert re.search(r'^\s*"E"\s*,', text, re.M), "ruff.toml no longer selects the pycodestyle family"
    assert not re.search(r'^\s*"(TRY|TRY003|ALL)"\s*,', text, re.M), (
        "ruff.toml now selects TRY003: ruff watches the rule itself, retire this census"
    )


def test_probe_flags_a_long_message_but_not_a_short_one_or_a_variable():
    src = (
        'raise ValueError("this message is long enough to trip the rule")\n'  # row 1: flagged
        'raise mod.Error("this message is long enough to trip the rule")\n'  # row 2: flagged, attribute callee
        'raise ValueError("bad")\n'  # short message: not flagged
        "msg = 'this message is long enough to trip the rule'\n"
        "raise ValueError(msg)\n"  # variable: not flagged
        'raise ValueError("this message is long enough"\n'  # rows 6-7: the call spans two lines
        '    " to trip the rule")\n'
    )
    found = sorted((d["location"]["row"], d["end_location"]["row"])
                   for d in _ruff(["--stdin-filename", "probe.py", "-"], stdin=src))
    assert found == [(1, 1), (2, 2), (6, 7)]
    tree = ast.parse(src)
    lines = src.splitlines()
    assert _raise_for_span(tree, lines, 1, 1, 6, len(lines[0])).exc.func.id == "ValueError"
    assert _raise_for_span(tree, lines, 2, 2, 6, len(lines[1])).exc.func.attr == "Error"
