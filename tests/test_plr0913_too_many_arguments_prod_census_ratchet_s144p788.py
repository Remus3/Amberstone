"""S144-P-788 - ruff PLR0913 (too many arguments in a function definition) is pinned as an exact production census.

Measured 2026-11-12 with ``ruff --isolated --target-version py39 --select PLR0913`` over every tracked ``.py`` that
is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite:
421 findings in 254 files (re-pinned at the s182 Comp Book merge), and the rule had no ratchet (its sibling PLR0917, which counts positional parameters
only, was pinned in S144-P-787). Every finding is a ``def`` with more than five parameters (the default
``max-args``). The shapes, read from the AST:

- ruff counts positional-only, positional-or-keyword and keyword-only parameters, leaves out ``*args`` / ``**kwargs``
  and any parameter whose name is a dummy variable (``_`` or a leading-underscore name), and leaves out ``self`` /
  ``cls`` of a method (a ``@staticmethod`` keeps all of them). The test recomputes that count per finding and
  compares it with the number in ruff's own message, so the count cannot drift from what ruff reports.
- 368 are module-level functions and 53 are methods; none is an ``async def``.
- 329 have at least one defaulted parameter and 92 have none; 220 take at least one keyword-only parameter and 201
  take none. The largest signature has 64 parameters.
- 14 findings are in frozen or packaged-app modules (``ops/launcher/``, ``ops/rc_dev_runtime.py`` and
  ``ops/rc_supervisor.py``), so a tree-wide pass would reach them; the sites are counted, not rewritten.

The idiom is a signature that a caller or a base class fixes: 19 are ``__init__`` methods, 10 are named ``add`` and
6 are the stdlib ``redirect_request`` handler override; the rest include the Daemon Slayer client (17 in
``core/daemon_slayer_client.py``), scorer and engine entry points that their call sites fill by name or by position,
the ``tools/`` report and grade helpers (97 findings under ``tools/``) and the dashboard route handlers. Folding the
arguments into a parameter object changes every call site and every test that passes one, so the sites are counted,
not rewritten.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row. A NEW wide signature is a new finding: group the tail into
  a parameter object or make it keyword-only, or add a row here on purpose.
- ``test_every_finding_is_a_wide_def_and_shape_split_holds`` reads the AST at each finding position and pins the
  function / method split, the default and keyword-only splits and the per-size histogram.

Test code is not pinned. The run uses NO config (``--isolated``).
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

_RULES = "PLR0913"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")
_RESERVED = ("ops/launcher/", "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/", "lcu/lcu_client.py",
             "main.py", "core/log_setup.py", "core/moon_proxy.py", "core/game_snapshot.py")

# repo-relative file -> exact production finding count.
_CENSUS = {
    'agents/_supervisor_ephemeral.py': 1,
    'agents/agent1_lead/scheduler.py': 1,
    'agents/daemon_slayer/_ad_axis_ability.py': 1,
    'agents/daemon_slayer/_effects_types.py': 1,
    'agents/daemon_slayer/_item_proc_heal.py': 1,
    'agents/daemon_slayer/_item_resist_grants.py': 1,
    'agents/daemon_slayer/_kit_penetration.py': 1,
    'agents/daemon_slayer/_passive_ally_grant_overrides.py': 1,
    'agents/daemon_slayer/_passive_resist_overrides.py': 1,
    'agents/daemon_slayer/_rank_mage.py': 1,
    'agents/daemon_slayer/_rune_offense_grants.py': 2,
    'agents/daemon_slayer/_rune_resist_grants.py': 1,
    'agents/daemon_slayer/abilities.py': 2,
    'agents/daemon_slayer/ability_dps.py': 3,
    'agents/daemon_slayer/ability_hps.py': 4,
    'agents/daemon_slayer/allyamp.py': 1,
    'agents/daemon_slayer/antitank.py': 2,
    'agents/daemon_slayer/augments.py': 1,
    'agents/daemon_slayer/beam.py': 1,
    'agents/daemon_slayer/burst.py': 3,
    'agents/daemon_slayer/combo.py': 1,
    'agents/daemon_slayer/dps.py': 8,
    'agents/daemon_slayer/dps_sweep.py': 2,
    'agents/daemon_slayer/dsp_live_consumers.py': 1,
    'agents/daemon_slayer/effects.py': 1,
    'agents/daemon_slayer/ehp.py': 6,
    'agents/daemon_slayer/engine.py': 1,
    'agents/daemon_slayer/extendedduel.py': 1,
    'agents/daemon_slayer/fight_report.py': 1,
    'agents/daemon_slayer/focus_board.py': 2,
    'agents/daemon_slayer/hps.py': 3,
    'agents/daemon_slayer/hybrid.py': 4,
    'agents/daemon_slayer/mana_sim.py': 3,
    'agents/daemon_slayer/matchup.py': 4,
    'agents/daemon_slayer/mobility.py': 1,
    'agents/daemon_slayer/objdamage.py': 1,
    'agents/daemon_slayer/onhit_dps.py': 2,
    'agents/daemon_slayer/rank.py': 3,
    'agents/daemon_slayer/recharge_ledger.py': 1,
    'agents/daemon_slayer/rune_procs.py': 2,
    'agents/daemon_slayer/scaling.py': 1,
    'agents/daemon_slayer/scenario_matrix.py': 3,
    'agents/daemon_slayer/self_shred.py': 1,
    'agents/daemon_slayer/spike_markers.py': 1,
    'agents/daemon_slayer/sustain.py': 1,
    'agents/daemon_slayer/threatrange.py': 1,
    'agents/daemon_slayer/waveclear.py': 1,
    'agents/daemon_slayer/zonecontrol.py': 1,
    'coach_integration/archetype_dispatch.py': 1,
    'coach_integration/enemy_stats.py': 1,
    'coaches/_base_coach.py': 1,
    'coaches/rune_pages.py': 1,
    'coaches/sr_draft_profile.py': 2,
    'composition_advisor.py': 3,
    'core/aram_coach_shadow.py': 1,
    'core/aram_comp_verdict.py': 2,
    'core/aram_deterministic_coach.py': 1,
    'core/aram_item_interaction.py': 2,
    'core/arena_coach_shadow.py': 1,
    'core/arena_deterministic_coach.py': 1,
    'core/augment_recommender.py': 1,
    'core/build_order.py': 2,
    'core/build_order_precompute.py': 1,
    'core/build_order_variants.py': 1,
    'core/build_planner/fed_threat.py': 2,
    'core/build_planner/planner.py': 1,
    'core/build_planner/relax.py': 1,
    'core/build_planner/replan.py': 3,
    'core/build_planner/scoring.py': 1,
    'core/build_planner/situational.py': 1,
    'core/coach_trace.py': 2,
    'core/config_validator.py': 1,
    'core/cost_tracker.py': 1,
    'core/daemon_slayer_client.py': 17,
    'core/damage_mix.py': 2,
    'core/data_retention.py': 1,
    'core/death_recap.py': 1,
    'core/decision_detector.py': 1,
    'core/defensive_picks.py': 1,
    'core/det_coach_shadow.py': 1,
    'core/disk_guard.py': 1,
    'core/draft_elo.py': 2,
    'core/draft_score.py': 1,
    'core/ds_calibration.py': 1,
    'core/ds_calibration_agreement.py': 1,
    'core/ds_coach_shadow.py': 1,
    'core/event_callouts.py': 1,
    'core/focus_board_live.py': 1,
    'core/highlight_reel.py': 1,
    'core/hot_reload.py': 1,
    'core/hz_build_shadow.py': 1,
    'core/hz_choice_shadow.py': 1,
    'core/item_wpa.py': 1,
    'core/laning_cv_overrides.py': 1,
    'core/laning_scenario_precompute.py': 7,
    'core/lcu_pool.py': 2,
    'core/live_benchmark_band.py': 1,
    'core/live_benchmark_band_shadow.py': 1,
    'core/live_item_tape.py': 1,
    'core/log_rotation.py': 1,
    'core/macro_context.py': 2,
    'core/macro_response_shadow.py': 1,
    'core/match_metrics.py': 2,
    'core/math_core.py': 1,
    'core/meta_crawl.py': 1,
    'core/objective_playbook_shadow.py': 1,
    'core/obs_recorder.py': 1,
    'core/operator_notify.py': 1,
    'core/patch_impact.py': 2,
    'core/pickban_targets.py': 1,
    'core/playstyle_labels.py': 1,
    'core/port_handoff.py': 2,
    'core/post_game_score.py': 1,
    'core/precomputed_anvil_advisor.py': 1,
    'core/precomputed_build_coach.py': 1,
    'core/precomputed_laning_coach.py': 5,
    'core/replay_camera.py': 1,
    'core/riot_api.py': 1,
    'core/rofl_stats_backfill.py': 1,
    'core/rune_wpa.py': 1,
    'core/session_hygiene.py': 2,
    'core/sgp_client.py': 1,
    'core/sr_aram_worker.py': 1,
    'core/summoner_spell_wpa.py': 1,
    'core/vision_fusion.py': 1,
    'core/zoi_influence.py': 1,
    'dashboard/_errors.py': 1,
    'dashboard/_vision_watchdog.py': 1,
    'dashboard/routes_ban_suggest.py': 1,
    'dashboard/routes_build_plan.py': 1,
    'dashboard/routes_draft_score.py': 1,
    'dashboard/routes_ds_combo.py': 2,
    'dashboard/routes_ds_knobs.py': 2,
    'dashboard/routes_ds_sweep.py': 2,
    'dashboard/routes_duo_synergy.py': 1,
    'dashboard/routes_moon_sync.py': 1,
    'dashboard/routes_pickban.py': 6,
    'dashboard/routes_spike_curve.py': 1,
    'dashboard/routes_spike_markers.py': 2,
    'dashboard/routes_vision_calibrator.py': 1,
    'game_reader/mode_router.py': 1,
    'item_advisor.py': 1,
    'lcu/lcu_postgame_collector.py': 1,
    'lcu/lcu_rune_writer.py': 1,
    'lib/game_data/fetch.py': 1,
    'lib/http/client.py': 2,
    'lib/rewind_live_writer.py': 2,
    'lib/wiki_consent.py': 1,
    'ops/audit/ds_perm_swarm/credit_table_check.py': 1,
    'ops/audit/ds_perm_swarm/dsp10_pass2_verify.py': 1,
    'ops/audit/ds_perm_swarm/rf4_verify.py': 1,
    'ops/launcher/first_run.py': 1,
    'ops/launcher/service_host.py': 2,
    'ops/launcher/update_cycle.py': 6,
    'ops/launcher/updater.py': 4,
    'ops/loop/drain_waves_2_3.py': 1,
    'ops/loop/executor.py': 3,
    'ops/loop/fleet_route.py': 1,
    'ops/loop/inbox_tick.py': 5,
    'ops/loop/lane_backoff.py': 1,
    'ops/loop/lane_launcher.py': 2,
    'ops/loop/lane_model_log.py': 1,
    'ops/loop/lane_progress.py': 1,
    'ops/loop/lane_run_ledger.py': 1,
    'ops/loop/lane_status_landdue.py': 2,
    'ops/loop/loop_controller.py': 2,
    'ops/loop/queue_loop.py': 4,
    'ops/loop/repo_review.py': 1,
    'ops/loop/slots.py': 1,
    'ops/rc_dev_runtime.py': 1,
    'ops/rc_incident_log.py': 1,
    'ops/rc_self_monitor.py': 1,
    'ops/rc_supervisor.py': 1,
    'performance_tracker.py': 1,
    'scripts/discover_champion_codes.py': 1,
    'scripts/repair_tft_match_rows.py': 2,
    'scripts/rewind_catchup.py': 1,
    'scripts/team_planner_sync.py': 1,
    'scripts/tft_patch_delta.py': 1,
    'tft/assets/icon_cache.py': 2,
    'tft/cv/ocr_fields.py': 3,
    'tft/engine/compbook.py': 1,
    'tft/engine/recommend.py': 2,
    'tft/hud/publish.py': 1,
    'tft/rounds/accuracy.py': 1,
    'tft/rounds/store.py': 9,
    'tft/setdata_cache.py': 1,
    'tft/sources/tft_log.py': 1,
    'tft/tft_roll_odds.py': 3,
    'tft/tft_scouting.py': 4,
    'tft/tft_state_reader.py': 1,
    'tools/bot_merge_check.py': 1,
    'tools/build_portable.py': 1,
    'tools/build_python_embed.py': 1,
    'tools/champion_loadout_invariants.py': 1,
    'tools/ci_watchdog.py': 1,
    'tools/daemon_slayer_cdragon_ratio_extract.py': 1,
    'tools/daemon_slayer_extract.py': 2,
    'tools/daemon_slayer_wiki_stats_extract.py': 2,
    'tools/ddragon_mirror_refresh.py': 1,
    'tools/desktop_e2e/harness.py': 1,
    'tools/ds_cross_eval/probe_champion.py': 1,
    'tools/ds_matchdb_mcp_server.py': 2,
    'tools/ds_patch_diff.py': 1,
    'tools/ds_wiki_staleness_check.py': 1,
    'tools/gated_ds_flag_eyeball.py': 1,
    'tools/gated_g101_cs_cards.py': 1,
    'tools/gated_g232_layout_diff.py': 1,
    'tools/gated_g236_loadout_push.py': 1,
    'tools/gated_g238_top_pick_flip.py': 1,
    'tools/gated_g240_ratio_spot.py': 2,
    'tools/gated_g241_ocr_native.py': 1,
    'tools/gated_g312_aram_debounce_lag.py': 1,
    'tools/gated_g314_tower_input.py': 1,
    'tools/gated_g417_onhit_render.py': 1,
    'tools/gated_g418_jhin_lethality.py': 1,
    'tools/gated_g505_mode_mods.py': 1,
    'tools/gated_g506_debounce_lag.py': 1,
    'tools/gated_g5_focus_layout.py': 1,
    'tools/gated_lx01_draft_check.py': 1,
    'tools/gated_lx04_cast_check.py': 1,
    'tools/gated_lx05_tape_check.py': 1,
    'tools/gated_lx06_events_check.py': 1,
    'tools/gated_lx09_mark_check.py': 2,
    'tools/gated_tft_live_keys.py': 1,
    'tools/gated_tls_2999_probe.py': 2,
    'tools/gated_y01_chain_report.py': 2,
    'tools/hotfix_kaisa_aram_ashe_sr_item263.py': 1,
    'tools/hotfix_zaahen_loadout_item277.py': 1,
    'tools/hz_mismatch_diagnose.py': 3,
    'tools/inbox_responder_exec.py': 2,
    'tools/inbox_responder_export.py': 1,
    'tools/inbox_responder_procs.py': 1,
    'tools/inbox_responder_prompt.py': 1,
    'tools/inbox_responder_runner.py': 6,
    'tools/landing_sampler.py': 3,
    'tools/laning_verdict_information_probe.py': 2,
    'tools/moon_sync_poller.py': 2,
    'tools/overlay_legibility_preview.py': 1,
    'tools/package_portable.py': 1,
    'tools/perf/process_inventory.py': 1,
    'tools/perf/sampler.py': 2,
    'tools/perf/soak.py': 1,
    'tools/perseus_sync.py': 1,
    'tools/phase_watcher.py': 1,
    'tools/progress_watch.py': 2,
    'tools/ratchet_rules_union.py': 1,
    'tools/rc_facts.py': 2,
    'tools/replay_laning_verdict_validate.py': 2,
    'tools/replay_matchup_validate.py': 4,
    'tools/replay_pickban_validate.py': 1,
    'tools/replay_roster_pull.py': 1,
    'tools/repo_insights.py': 1,
    'tools/screen_agent.py': 1,
    'tools/session_checklist.py': 1,
    'tools/sibling_name_sweep.py': 2,
    'tools/spec_watch.py': 1,
    'tools/start_daemon_slayer.py': 1,
    'tools/start_ds_matchdb_mcp.py': 1,
    'tools/stop_claim_gate.py': 8,
    'vision_server/_pool.py': 1,
}

# number of counted parameters (ruff's own count) -> number of findings.
# REL-4 s185 C39: no new site; three existing update_cycle.py defs widened
# (_run 6->7 pin, resume_cycle 18->19 rollback, run_cycle 20->22 pin pair).
# WA9 s185 C45a: one new site, first_run.provision at 7; ServiceHost.__init__
# widened 17->18 (state_root).
# WA9 s185 C49: no new site; four update_cycle.py defs widened by state_root
# (_make_ctx 15->16, _ctx_kw 17->18, resume_cycle 19->20, run_cycle 22->23).
# s144 S144-Q-430: tools/stop_claim_gate.py `_raw_words_bypass` gained a
# keyword-only argument (6 -> 7), on purpose.
# s201 landing merge: re-measured on the merged tree of the seven s144 lanes
_SIZES = {
    6: 150, 7: 95, 8: 43, 9: 33, 10: 24, 11: 12, 12: 14, 13: 7, 14: 7, 15: 1, 16: 2, 17: 4, 18: 7, 19: 2, 20: 3,
    21: 3, 22: 1, 23: 2, 24: 1, 27: 2, 29: 2, 30: 1, 31: 1, 33: 1, 34: 1, 36: 1, 40: 1, 47: 2, 48: 1, 52: 2, 57: 2,
    64: 1,
}

_FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)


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
    """Return the one def whose name sits at row / col, and whether its parent is a class."""
    parents = {id(c): p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
    hits = [n for n in ast.walk(tree) if isinstance(n, _FUNCS) and n.lineno == row]
    assert len(hits) == 1, f"no single def at line {row}"
    func = hits[0]
    assert func.col_offset + len("async def " if isinstance(func, ast.AsyncFunctionDef) else "def ") == col, (
        f"finding at {row}:{col} is not the name of the def at that line"
    )
    return func, isinstance(parents.get(id(func)), ast.ClassDef)


_DUMMY = re.compile(r"^_+$|^_+[a-zA-Z0-9_]*[a-zA-Z0-9]+?$")


def _counted_params(func: ast.AST, in_class: bool) -> int:
    """ruff's PLR0913 count: every non-variadic parameter that is not a dummy name, less self / cls."""
    args = func.args
    names = [a.arg for a in (*args.posonlyargs, *args.args, *args.kwonlyargs) if not _DUMMY.match(a.arg)]
    static = any(isinstance(d, ast.Name) and d.id == "staticmethod" for d in func.decorator_list)
    if in_class and not static and names and names[0] in ("self", "cls"):
        return len(names) - 1
    return len(names)


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _, _, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production PLR0913 census moved: a new wide signature is a real finding "
        "(group the tail into a parameter object or make it keyword-only, or add a row here on purpose), "
        f"a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    assert sum(_CENSUS.values()) == 429
    assert len(_CENSUS) == 261
    assert sum(_SIZES.values()) == 429


def test_every_finding_is_a_wide_def_and_shape_split_holds():
    trees: dict[str, ast.Module] = {}
    kinds: Counter = Counter()
    sizes: Counter = Counter()
    defaults: Counter = Counter()
    keyword_only: Counter = Counter()
    positions = set()
    for rel, row, col, message in _prod_findings():
        if rel not in trees:
            trees[rel] = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))
        func, in_class = _def_at(trees[rel], row, col)
        assert isinstance(func, ast.FunctionDef), f"{rel}:{row} is an async def"
        match = re.fullmatch(r"Too many arguments in function definition \((\d+) > 5\)", message)
        assert match, message
        counted = _counted_params(func, in_class)
        assert counted == int(match.group(1)), f"{rel}:{row} ruff says {match.group(1)}, AST says {counted}"
        kinds["method" if in_class else "function"] += 1
        sizes[counted] += 1
        has_default = bool(func.args.defaults) or any(d is not None for d in func.args.kw_defaults)
        defaults["has_default" if has_default else "no_default"] += 1
        keyword_only["has_kwonly" if func.args.kwonlyargs else "no_kwonly"] += 1
        positions.add((rel, row, col))
    assert kinds == {"function": 374, "method": 55}
    assert dict(sizes) == _SIZES
    # s185 C49: _make_ctx / _ctx_kw gained a defaulted state_root (no_default 91 -> 89).
    assert defaults == {"no_default": 89, "has_default": 340}
    assert keyword_only == {"no_kwonly": 200, "has_kwonly": 229}
    assert len(positions) == 429
    assert sum(n for rel, n in _CENSUS.items() if rel.startswith(_RESERVED)) == 15


def test_probe_is_live():
    nl = chr(10)
    bad = nl.join(("def f(a, b, c, d, e, f):", "    return a", "", "class C:",
                   "    def m(self, a, b, c, d, e, *, f):", "        return a", ""))
    found = sorted(d["code"] for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=bad))
    assert found == ["PLR0913", "PLR0913"]
    good = nl.join(("def f(a, b, c, d, e, *args, **kwargs):", "    return a", "", "class C:",
                    "    def m(self, a, b, c, d, e, _f):", "        return a", ""))
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=good) == []
