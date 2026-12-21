"""S144-P-793 - ruff PLR0912 (too many branches) is pinned as an exact production census.

Measured 2026-11-12 with ``ruff --isolated --target-version py39 --select PLR0912`` over every tracked ``.py`` that
is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite:
435 findings in 294 files (re-pinned at the s180 repo landing), and the rule had no ratchet (its siblings PLR0911 returns, PLR0915 statements and
PLR0913 / PLR0917 parameters were pinned in S144-P-790, S144-P-792, S144-P-788 and S144-P-787). Every finding is a
``def`` whose body ruff counts at more than 12 branches (the default ``max-branches``). The shapes, read from the AST:

- ruff's branch count is its pylint-style tally and the test recomputes it exactly from the AST, matching ruff's own
  message on every site: an ``if`` is 1 plus its body, each ``elif`` / ``else`` clause is 1 plus its body, a ``for`` /
  ``while`` is 1 plus its body (and 1 plus its ``else``), a ``try`` adds 1 per ``except`` clause plus 1 each for a
  non-empty ``else`` / ``finally`` (the ``try`` itself adds none), ``with`` adds none, and a nested ``def`` /
  ``class`` is not entered. No flagged function holds a ``match`` or a ``try`` / ``except*``, so ``branches`` counts a
  ``match`` as 1 per case on an assumption no site exercises (a trailing wildcard case may differ in ruff).
- 380 are module-level functions, 53 are methods of a class and 2 are ``async`` methods; no module-level
  ``async def`` is flagged.
- 13 to 152 branches; 146 sites sit at 13 or 14, six hold 50 or more (the largest is the ``execute_command``
  dispatcher in ``tools/lcu_agent.py`` at 152, then the Daemon Slayer ``compute_dps`` at 103 and
  ``compute_burst_damage`` at 78).
- 51 of the 435 are a function named ``main``.
- 18 findings are in frozen or packaged-app modules (``ops/launcher/``, ``ops/rc_dev_runtime.py``,
  ``ops/rc_supervisor.py``, ``main.py``, ``core/log_setup.py`` and the frozen ``app/`` modules), so a tree-wide pass
  would reach them; the sites are counted, not rewritten.

The idiom is a dispatcher, a flag-by-flag CLI ``main`` or a guard ladder over optional input. Splitting it means
inventing helper boundaries and threading local state through arguments (which would add PLR0913 findings), so the
sites are counted, not rewritten.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row. A NEW branchy function is a new finding: split it, or add a
  row here on purpose.
- ``test_every_finding_is_a_branchy_def_and_shape_split_holds`` reads the AST at each finding position, recomputes
  ruff's count from the AST and pins the function / method / async split and the per-size histogram.

Test code is not pinned. The run uses NO config (``--isolated``).

Re-pinned at the s197 true-audit landing to the merged tree: 430 findings in 292 files (counts quoted above are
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

_RULES = "PLR0912"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")
_RESERVED = ("ops/launcher/", "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/", "lcu/lcu_client.py",
             "main.py", "core/log_setup.py", "core/moon_proxy.py", "core/game_snapshot.py")

# repo-relative file -> exact production finding count.
_CENSUS = {
    'agents/_supervisor_ephemeral.py': 1,
    'agents/_supervisor_http.py': 1,
    'agents/agent1_lead/scheduler.py': 1,
    'agents/agent2_backend/file_ingest.py': 1,
    'agents/agent2_backend/game_ingest.py': 1,
    'agents/agent2_backend/migration_rewind.py': 1,
    'agents/agent4_coach_mentor/analyzer.py': 1,
    'agents/agent4_coach_mentor/cold_streak_detector.py': 1,
    'agents/agent4_coach_mentor/ui_applier.py': 1,
    'agents/daemon_slayer/_passive_mitigation_overrides.py': 1,
    'agents/daemon_slayer/_rank_mage.py': 1,
    'agents/daemon_slayer/_rune_offense_grants.py': 1,
    'agents/daemon_slayer/abilities.py': 1,
    'agents/daemon_slayer/ability_dps.py': 2,
    'agents/daemon_slayer/ability_hps.py': 1,
    'agents/daemon_slayer/beam.py': 1,
    'agents/daemon_slayer/burst.py': 2,
    'agents/daemon_slayer/cc_pressure.py': 1,
    'agents/daemon_slayer/combo.py': 1,
    'agents/daemon_slayer/dps.py': 1,
    'agents/daemon_slayer/ehp.py': 3,
    'agents/daemon_slayer/engine.py': 1,
    'agents/daemon_slayer/fight_report.py': 1,
    'agents/daemon_slayer/focus_board.py': 1,
    'agents/daemon_slayer/hps.py': 1,
    'agents/daemon_slayer/hybrid.py': 1,
    'agents/daemon_slayer/mana_sim.py': 2,
    'agents/daemon_slayer/onhit_dps.py': 1,
    'agents/daemon_slayer/rank.py': 3,
    'agents/daemon_slayer/recharge_ledger.py': 1,
    'agents/daemon_slayer/self_shred.py': 2,
    'agents/daemon_slayer/spike_markers.py': 1,
    'agents/supervisor.py': 1,
    'app/_game_lifecycle.py': 5,
    'coach_integration/_coach.py': 3,
    'coach_integration/_sr_prompt.py': 1,
    'coach_integration/archetype_dispatch.py': 1,
    'coaches/adaptation_hint_champion.py': 2,
    'coaches/adaptation_hint_cli.py': 1,
    'coaches/adaptation_hint_digest.py': 1,
    'coaches/aram_coach.py': 2,
    'coaches/aram_team_analyzer.py': 1,
    'coaches/arena_coach.py': 1,
    'coaches/brawl_coach.py': 1,
    'coaches/feedback.py': 1,
    'coaches/tft_coach.py': 1,
    'composition_advisor.py': 1,
    'core/aftergame_summary.py': 2,
    'core/aram_comp_verdict.py': 1,
    'core/aram_item_interaction.py': 1,
    'core/archetype_mismatch.py': 1,
    'core/archetype_picks.py': 1,
    'core/arena_augment_playline.py': 1,
    'core/build_order.py': 1,
    'core/build_planner/champ_kit_data.py': 1,
    'core/build_planner/planner.py': 1,
    'core/build_planner/replan.py': 1,
    'core/comp_coverage.py': 1,
    'core/config_validator.py': 1,
    'core/daemon_slayer_client.py': 7,
    'core/daemon_slayer_resolver.py': 1,
    'core/defensive_picks.py': 2,
    'core/district_fusion.py': 1,
    'core/draft_score.py': 1,
    'core/ds_calibration_agreement.py': 1,
    'core/duration_winrate.py': 1,
    'core/enemy_aware_stats.py': 2,
    'core/enemy_cc_threat_context.py': 1,
    'core/highlight_reel.py': 1,
    'core/hot_reload.py': 1,
    'core/item_wpa.py': 1,
    'core/live_benchmark_band.py': 1,
    'core/live_event_deriver.py': 1,
    'core/live_item_tape.py': 2,
    'core/log_retention.py': 1,
    'core/metric_streamer.py': 1,
    'core/mia_reachability.py': 1,
    'core/minimap_identity.py': 2,
    'core/obj_participation.py': 1,
    'core/op_score_curve.py': 1,
    'core/opening_tendency.py': 1,
    'core/ops_panels.py': 2,
    'core/patch_impact.py': 2,
    'core/perf_curve.py': 1,
    'core/personal_build_wr.py': 1,
    'core/post_game_score.py': 2,
    'core/precomputed_replay_narrative.py': 3,
    'core/rank_tier_source.py': 1,
    'core/replay_history.py': 1,
    'core/rofl_archive.py': 1,
    'core/rofl_stats_backfill.py': 1,
    'core/rune_wpa.py': 1,
    'core/session_hygiene.py': 1,
    'core/skill_wpa.py': 1,
    'core/sr_aram_worker.py': 1,
    'core/summoner_spell_wpa.py': 1,
    'core/tft_stage_gate.py': 1,
    'core/tft_worker.py': 1,
    'core/vision_routing.py': 1,
    'core/vision_server_argv.py': 1,
    'core/vision_tesseract.py': 2,
    'core/vision_tracker.py': 1,
    'core/vod_retention.py': 1,
    'core/ward_producer.py': 1,
    'core/zoi_influence.py': 1,
    'dashboard/_deterministic_coaching.py': 5,
    'dashboard/_liveclient.py': 1,
    'dashboard/_state_builder.py': 1,
    'dashboard/_vision_watchdog.py': 1,
    'dashboard/builders_last_match.py': 2,
    'dashboard/builders_lcu_enrich.py': 1,
    'dashboard/routes_archetype.py': 1,
    'dashboard/routes_events.py': 1,
    'dashboard/routes_last_match.py': 1,
    'dashboard/routes_loop_control.py': 1,
    'dashboard/routes_loop_monitor.py': 1,
    'dashboard/routes_moon_sync.py': 1,
    'dashboard/routes_pickban.py': 1,
    'dashboard/routes_sr_user_builds.py': 1,
    'dashboard/routes_state.py': 4,
    'docs/_overlap/tally_overlap.py': 2,
    'docs/_rescore/aggregation_sweep.py': 2,
    'docs/_rescore/tally.py': 2,
    'docs/_rsc_score/calibrate.py': 2,
    'docs/_rsc_score/calibrate_rep.py': 2,
    'docs/_rsc_score/tally_ab.py': 2,
    'docs/_rsc_score/tally_cal.py': 1,
    'game_reader/poller.py': 1,
    'game_reader/snapshot_normalizer.py': 3,
    'lcu/lcu_postgame_collector.py': 2,
    'lcu/lcu_rune_writer.py': 2,
    'lcu/snapshot_shape.py': 1,
    'lib/game_data/fetch.py': 1,
    'lib/http/client.py': 1,
    'lib/rewind_live_writer.py': 2,
    'main.py': 1,
    'mc/handler.py': 1,
    'ops/audit/ds_perm_swarm/rf4_verify.py': 1,
    'ops/audit/item_pen_drift_check.py': 1,
    'ops/audit/item_prose_drift_check.py': 1,
    'ops/launcher/first_run.py': 1,
    'ops/launcher/service_host.py': 2,
    'ops/launcher/updater.py': 5,
    'ops/loop/drain_waves_2_3.py': 1,
    'ops/loop/inbox_tick.py': 2,
    'ops/loop/lane_launcher.py': 1,
    'ops/loop/loop_controller.py': 1,
    'ops/loop/queue_loop.py': 2,
    'ops/loop/repo_review.py': 3,
    'ops/loop/winmutex.py': 1,
    'ops/migrate/e_move_helpers.py': 2,
    'ops/phase3_setup.py': 1,
    'ops/rc_dev_runtime.py': 1,
    'ops/rc_self_monitor.py': 2,
    'ops/rc_state_validator.py': 1,
    'ops/rc_supervisor.py': 3,
    'ops/rc_transactional_deploy.py': 1,
    'performance_tracker.py': 1,
    'scripts/audit_ddragon_items.py': 1,
    'scripts/build_carry_benchmarks.py': 1,
    'scripts/data_pipeline.py': 1,
    'scripts/discover_champion_codes.py': 1,
    'scripts/patch_champion.py': 1,
    'scripts/repair_tft_match_rows.py': 1,
    'scripts/rewind_catchup.py': 2,
    'scripts/rewind_scraper.py': 1,
    'scripts/team_planner_sync.py': 1,
    'tft/assets/icon_cache.py': 2,
    'tft/cv/ocr_fields.py': 1,
    'tft/cv/profile.py': 1,
    'tft/engine/comps.py': 2,
    'tft/rounds/ground_truth.py': 1,
    'tft/tft_coach_engine.py': 3,
    'tft/tft_live_analysis.py': 1,
    'tft/tft_placement.py': 1,
    'tft/tft_scouting.py': 2,
    'tft/tft_state_reader.py': 1,
    'tools/aram_shadow_report.py': 1,
    'tools/ascii_escape_py.py': 1,
    'tools/backfill_home_items_from_rewind.py': 1,
    'tools/backfill_match_ingest_misattribution.py': 1,
    'tools/bootstrap_env_check.py': 1,
    'tools/build_portable.py': 3,
    'tools/build_rank_baselines.py': 1,
    'tools/build_third_party_notices.py': 4,
    'tools/champion_loadout_cleanup_pollution_item213.py': 1,
    'tools/champion_loadout_collapse_to_paths.py': 1,
    'tools/champion_loadout_invariants.py': 1,
    'tools/champion_loadout_sweep_item_s8.py': 1,
    'tools/ci_impact_selector.py': 1,
    'tools/ci_watchdog.py': 1,
    'tools/console_flash_attribute.py': 3,
    'tools/credential_history_scan.py': 1,
    'tools/daemon_slayer_abilities_extract.py': 1,
    'tools/daemon_slayer_cdragon_ratio_extract.py': 1,
    'tools/daemon_slayer_extract.py': 4,
    'tools/daemon_slayer_wiki_ability_extract.py': 2,
    'tools/daemon_slayer_wiki_stats_extract.py': 2,
    'tools/ddragon_mirror_refresh.py': 3,
    'tools/dev_cli.py': 1,
    'tools/drift_guard.py': 1,
    'tools/ds_allyamp_build.py': 1,
    'tools/ds_antitank_build.py': 1,
    'tools/ds_cc_output_build.py': 1,
    'tools/ds_cond_pair_prefilter.py': 1,
    'tools/ds_execute_prefilter.py': 1,
    'tools/ds_extendedduel_build.py': 1,
    'tools/ds_feed_index.py': 1,
    'tools/ds_feed_watch.py': 1,
    'tools/ds_matchdb_mcp_server.py': 1,
    'tools/ds_mobility_build.py': 1,
    'tools/ds_objdamage_build.py': 1,
    'tools/ds_patch_diff.py': 2,
    'tools/ds_sustain_build.py': 1,
    'tools/ds_threatrange_build.py': 1,
    'tools/ds_wiki_staleness_check.py': 1,
    'tools/ds_zonecontrol_build.py': 1,
    'tools/gated_bench_swap_probe.py': 1,
    'tools/gated_g101_cs_cards.py': 1,
    'tools/gated_g103_cc_pressure.py': 1,
    'tools/gated_g237_lband_shadow.py': 2,
    'tools/gated_g238_top_pick_flip.py': 1,
    'tools/gated_g239_wave_clock.py': 1,
    'tools/gated_g240_ratio_spot.py': 1,
    'tools/gated_g241_ocr_native.py': 1,
    'tools/gated_g242_zoi_check.py': 2,
    'tools/gated_g246_killer_readers.py': 1,
    'tools/gated_g311_cc_blended_chip.py': 1,
    'tools/gated_g313_mayhem_aug.py': 1,
    'tools/gated_g314_tower_input.py': 1,
    'tools/gated_g316_shadow_game_id.py': 1,
    'tools/gated_g413_pulse_ration.py': 1,
    'tools/gated_g416_counter_chips.py': 1,
    'tools/gated_g417_onhit_render.py': 1,
    'tools/gated_g418_jhin_lethality.py': 1,
    'tools/gated_g423_base_capture.py': 1,
    'tools/gated_g505_mode_mods.py': 1,
    'tools/gated_g718_carry_fold.py': 1,
    'tools/gated_lx02_payload_check.py': 1,
    'tools/gated_lx04_cast_check.py': 1,
    'tools/gated_lx06_events_check.py': 3,
    'tools/gated_lx07_recap_check.py': 1,
    'tools/gated_lx08_ranks_check.py': 1,
    'tools/gated_lx09_mark_check.py': 1,
    'tools/gated_lx11_minimap_check.py': 2,
    'tools/gated_tft_qa_summary.py': 1,
    'tools/hz_shadow_report.py': 1,
    'tools/inbox_responder_exec.py': 2,
    'tools/inbox_responder_procs.py': 1,
    'tools/inbox_responder_runner.py': 6,
    'tools/ladder_role_scout.py': 1,
    'tools/landing_sampler.py': 1,
    'tools/lcu_agent.py': 2,
    'tools/lcu_push_watcher.py': 1,
    'tools/md_guard_selector.py': 3,
    'tools/mine_event_patterns.py': 1,
    'tools/moon_sync_poller.py': 2,
    'tools/outbound_reciprocity_check.py': 2,
    'tools/p3_ascii_census.py': 1,
    'tools/perseus_sync.py': 1,
    'tools/precommit_gate.py': 1,
    'tools/probe_101qq_hero_rank_double.py': 1,
    'tools/progress_watch.py': 2,
    'tools/ratchet_rules_union.py': 1,
    'tools/rc_facts.py': 4,
    'tools/regen_arena_laning_table.py': 1,
    'tools/regen_ranged_marksman_builds_item213.py': 1,
    'tools/repair_mojibake.py': 1,
    'tools/repin_subagent_cli.py': 2,
    'tools/replay_matchup_validate.py': 1,
    'tools/rofl_archiver.py': 1,
    'tools/run_packaged_smoke.py': 1,
    'tools/run_phase2_perf.py': 1,
    'tools/shadow_archive_split.py': 1,
    'tools/sibling_name_sweep.py': 2,
    'tools/stop_claim_gate.py': 22,
    'tools/strip_em_dashes.py': 1,
    'tools/strip_smart_quotes.py': 1,
    'tools/tft_cv_accuracy.py': 4,
    'tools/truth_gate.py': 1,
    'tools/upstream_drift_check.py': 1,
    'tools/validate_loadouts.py': 1,
    'vision_server/_frame.py': 1,
    'vision_server/_http.py': 1,
    'vision_server/_inference.py': 1,
}

# number of branches (ruff's own count) -> number of findings.
# s185 C45a: tools/run_packaged_smoke.py check_launcher_from_unpacked 18 -> 16 (WA9 file checks moved to a helper).
# s185 C49: tools/build_portable.py build 25 -> 24 (the copy loops moved to _write_bundle_files).
# s185 C48 (re-derived at the C8b merge): ops/rc_supervisor.py _Phase3Watcher.check 15 -> 16 (task-route-off branch).
# s144 S144-P-1109: lane/repo 5c42a9201f (S144-P-1106) dropped the dead overlay status-bar reads from
# coaches/aram_coach.py, so Coach._run_vision 18 -> 14 and Coach._run_coach 29 -> 25.
# s144 S144-Q-430: lane/queue gate growth moved two tools/stop_claim_gate.py
# branch counts (buckets 16 and 33 down one each, 18 and 38 up one each), on purpose.
# s144 S144-Q-473: the group reading moved _has_bypass_walk 18 -> 19 and
# _placed_reading 38 -> 41 (tools/stop_claim_gate.py), on purpose.
# S144-R-99: tft/tft_coach_engine.py (the level clamp moved out of _parse_response, the round sanitiser removed): 36 -> 23.
# s144 S144-Q-544: aram / arena / brawl coach _run_coach 25 -> 26, 19 -> 20, 18 -> 19 (the stamp waits for the write).
# S144-R-240: tools/ladder_role_scout.py main 22 -> 23 (an empty ladder leaves the stored list alone).
# S144-Q-547: tools/mine_event_patterns.py main 15 -> 16 (a corpus with no usable game leaves the stored rates alone).
# S144-Q-548: tools/build_rank_baselines.py main 18 -> 15 (two helpers took the match-list loop and the skip rule).
# S144-Q-551: tools/ladder_role_scout.py main 23 -> 25 (a thin run leaves a larger stored list alone).
# S144-P-1363: agents/supervisor.py Supervisor._file_post_game_summary 19 -> 18 (two try / except reads went).
# S144-P-1390: scripts/data_pipeline.py cmd_runes (15) and cmd_icons (13) left the census.
# s201 landing merge: re-measured on the merged tree of the seven s144 lanes
# s202 C9: ops/rc_supervisor.py _Phase3Watcher.check 16 -> 18 (a held kill is reported, not run).
# RM-2249: agents/supervisor.py Supervisor._auto_analyze_after_idle left the list (13), under the limit (its steps moved out);
#   agents/_supervisor_ephemeral.py spawn_ephemeral_llm 20 -> 19 (the time limit moved to _spawn_timeout).
_SIZES = {
    13: 76, 14: 57, 15: 47, 16: 42, 17: 36, 18: 17, 19: 24, 20: 16, 21: 12, 22: 13, 23: 9, 24: 13, 25: 5, 26: 7, 27:
    4, 28: 6, 29: 2, 30: 4, 31: 3, 32: 2, 34: 2, 36: 2, 37: 3, 38: 2, 39: 1, 40: 2, 41: 1, 42: 1, 49: 2, 50: 1,
    51: 1, 55: 1, 78: 1, 103: 1, 152: 1,
}

_FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)
_LOOPS = (ast.For, ast.AsyncFor, ast.While)
_WITHS = (ast.With, ast.AsyncWith)


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39", "--no-fix",
         "--no-cache", "--output-format", "json", "--select", _RULES, *args],
        cwd=REPO_ROOT, capture_output=True, text=True, timeout=300, input=stdin, check=False, **kwargs,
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


def _prod_findings() -> list[tuple[str, int, int, str]]:
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"], d["location"]["column"] - 1, d["message"]))
    return sorted(out)


def _def_at(tree: ast.Module, row: int, col: int) -> tuple[ast.AST, bool]:
    parents = {id(c): p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
    hits = [n for n in ast.walk(tree) if isinstance(n, _FUNCS) and n.lineno == row]
    assert len(hits) == 1, f"no single def at line {row}"
    func = hits[0]
    assert func.col_offset + len("async def " if isinstance(func, ast.AsyncFunctionDef) else "def ") == col, (
        f"finding at {row}:{col} is not the name of the def at that line"
    )
    return func, isinstance(parents.get(id(func)), ast.ClassDef)


def _is_elif(node: ast.If, lines: list[str]) -> bool:
    """True when ``node`` (the lone statement of an ``orelse``) was written as ``elif``, not ``else: if``."""
    return lines[node.lineno - 1][node.col_offset:].startswith("elif")


def branches(stmts: list[ast.stmt], lines: list[str]) -> int:
    """ruff's PLR0912 tally for a statement list, recomputed from the AST (a nested def or class adds none)."""
    total = 0
    for s in stmts:
        if isinstance(s, ast.If):
            total += 1 + branches(s.body, lines)
            cur = s
            while cur.orelse:
                if len(cur.orelse) == 1 and isinstance(cur.orelse[0], ast.If) and _is_elif(cur.orelse[0], lines):
                    cur = cur.orelse[0]
                    total += 1 + branches(cur.body, lines)
                else:
                    total += 1 + branches(cur.orelse, lines)
                    break
        elif isinstance(s, _LOOPS):
            total += 1 + branches(s.body, lines) + ((1 + branches(s.orelse, lines)) if s.orelse else 0)
        elif isinstance(s, ast.Try):
            total += branches(s.body, lines)
            total += (1 + branches(s.orelse, lines)) if s.orelse else 0
            total += (1 + branches(s.finalbody, lines)) if s.finalbody else 0
            total += sum(1 + branches(h.body, lines) for h in s.handlers)
        elif isinstance(s, _WITHS):
            total += branches(s.body, lines)
        elif isinstance(s, ast.Match):
            total += sum(1 + branches(c.body, lines) for c in s.cases)
    return total


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _, _, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production PLR0912 census moved: a new branchy function is a real finding "
        "(split it, or add a row here on purpose), "
        f"a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    assert sum(_CENSUS.values()) == 417
    assert len(_CENSUS) == 285
    assert sum(_SIZES.values()) == 417


def test_every_finding_is_a_branchy_def_and_shape_split_holds():
    trees: dict[str, tuple[ast.Module, list[str]]] = {}
    kinds: Counter = Counter()
    sizes: Counter = Counter()
    mains = 0
    positions = set()
    for rel, row, col, message in _prod_findings():
        if rel not in trees:
            src = (REPO_ROOT / rel).read_text(encoding="utf-8")
            trees[rel] = (ast.parse(src), src.split(chr(10)))
        tree, lines = trees[rel]
        func, in_class = _def_at(tree, row, col)
        match = re.fullmatch(r"Too many branches \((\d+) > 12\)", message)
        assert match, message
        counted = int(match.group(1))
        assert branches(func.body, lines) == counted, f"{rel}:{row} ruff counts {counted} branches, the AST differs"
        kind = ("async " if isinstance(func, ast.AsyncFunctionDef) else "") + ("method" if in_class else "function")
        kinds[kind] += 1
        mains += func.name == "main"
        sizes[counted] += 1
        positions.add((rel, row, col))
    assert kinds == {"function": 363, "method": 53, "async method": 1}
    assert dict(sizes) == _SIZES
    assert len(positions) == 417
    assert mains == 50
    assert sum(1 for n in sizes.elements() if n < 15) == 133
    assert sum(1 for n in sizes.elements() if n >= 50) == 6
    assert sum(n for rel, n in _CENSUS.items() if rel.startswith(_RESERVED)) == 18


def test_probe_is_live():
    nl = chr(10)
    # 13 bare ``if`` statements is one over the limit of 12.
    over = nl.join(f"    if a{i}:{nl}        pass" for i in range(13))
    src = nl.join(("def f():", over, ""))
    assert [d["code"] for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=src)] == ["PLR0912"]
    assert branches(ast.parse(src).body[0].body, src.split(nl)) == 13
    # 12 branches is not over, and a nested def's own branches do not count toward the outer function.
    twelve = nl.join(f"    if a{i}:{nl}        pass" for i in range(12))
    inner = nl.join(f"        if b{i}:{nl}            pass" for i in range(13))
    nested = nl.join(("def g():", twelve, "    def inner():", inner, "    return inner", ""))
    got = [(d["code"], d["location"]["row"]) for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=nested)]
    assert got == [("PLR0912", 26)], got
    assert branches(ast.parse(nested).body[0].body, nested.split(nl)) == 12
    # the AST recount treats ``elif`` as a clause and ``else: if`` as a clause plus a nested ``if``.
    elif_src = nl.join(("def h(x):", "    if x:", "        pass", "    elif x > 1:", "        pass", "    else:",
                        "        pass", ""))
    assert branches(ast.parse(elif_src).body[0].body, elif_src.split(nl)) == 3
    nested_if = nl.join(("def h(x):", "    if x:", "        pass", "    else:", "        if x > 1:", "            pass",
                         ""))
    assert branches(ast.parse(nested_if).body[0].body, nested_if.split(nl)) == 3
