"""S144-P-790 - ruff PLR0911 (too many return statements) is pinned as an exact production census.

Measured 2026-11-12 with ``ruff --isolated --target-version py39 --select PLR0911`` over every tracked ``.py`` that
is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite:
322 findings in 243 files (re-pinned at the s181 merge), and the rule had no ratchet (its siblings PLR0913 and PLR0917, which count parameters,
were pinned in S144-P-788 and S144-P-787). Every finding is a ``def`` with more than six ``return`` statements (the
default ``max-returns``). The shapes, read from the AST:

- ruff counts every ``return`` in the function body, including a bare ``return`` and ``return None``, and leaves out
  the returns of a nested ``def``, ``class`` or ``lambda``. The test recomputes that count per finding and compares it
  with the number in ruff's own message, so the count cannot drift from what ruff reports.
- 278 are module-level functions and 43 are methods; none is an ``async def``.
- 301 have at least one value-carrying return and 20 return only bare or ``None``; the largest function has 107
  returns (``execute_command`` in ``tools/lcu_agent.py``, a command dispatcher).
- 15 findings are in frozen or packaged-app modules (``ops/launcher/``, ``ops/rc_dev_runtime.py``,
  ``ops/rc_supervisor.py`` and the frozen ``app/`` modules), so a tree-wide pass would reach them; the sites are
  counted, not rewritten.

The idiom is an early-return guard ladder or a dispatcher: a validator that returns on the first bad field, a
classifier that returns a label per branch, a route handler that returns per status. Collapsing them into a
single-exit shape trades flat guard clauses for nested conditionals and rewrites every branch, so the sites are
counted, not rewritten.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row. A NEW many-return function is a new finding: split it, table-
  drive it, or add a row here on purpose.
- ``test_every_finding_is_a_many_return_def_and_shape_split_holds`` reads the AST at each finding position and pins
  the function / method split, the value-return split and the per-size histogram.

Test code is not pinned. The run uses NO config (``--isolated``).

Re-pinned at the s197 true-audit landing to the merged tree: 320 findings in 244 files (counts quoted above are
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

_RULES = "PLR0911"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")
_RESERVED = ("ops/launcher/", "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/", "lcu/lcu_client.py",
             "main.py", "core/log_setup.py", "core/moon_proxy.py", "core/game_snapshot.py")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/_supervisor_http.py": 3,
    "agents/agent0_gatekeeper/evaluator.py": 1,
    "agents/agent1_lead/scheduler.py": 1,
    "agents/agent2_backend/game_ingest.py": 3,
    "agents/agent2_backend/win_reconcile.py": 1,
    "agents/agent2_backend/ws_server.py": 1,
    "agents/agent4_coach_mentor/ui_applier.py": 1,
    "agents/agent7_context/input_parser.py": 1,
    "agents/agent7_context/ui_feedback.py": 1,
    "agents/daemon_slayer/_burst_off_axis.py": 1,
    "agents/daemon_slayer/_passive_resist_overrides.py": 1,
    "agents/daemon_slayer/abilities.py": 1,
    "agents/daemon_slayer/enemy_runes.py": 1,
    "agents/daemon_slayer/focus_board.py": 1,
    "agents/daemon_slayer/rank.py": 1,
    "agents/daemon_slayer/recharge_ledger.py": 1,
    "agents/daemon_slayer/rune_procs.py": 2,
    "agents/daemon_slayer/scenario_matrix.py": 1,
    "agents/daemon_slayer/self_shred.py": 1,
    "agents/daemon_slayer/spike_markers.py": 1,
    "agents/daemon_slayer/summoners.py": 1,
    "coach_integration/_coach.py": 1,
    "coach_integration/_sr_prompt.py": 1,
    "coaches/adaptation_hint_aggregates.py": 1,
    "coaches/adaptation_hint_cli.py": 1,
    "coaches/aram_team_analyzer.py": 1,
    "coaches/feedback.py": 1,
    "coaches/rune_pages.py": 1,
    "coaches/sr_draft_profile.py": 2,
    "composition_advisor.py": 1,
    "core/anthropic_key.py": 1,
    "core/anvil_shadow.py": 1,
    "core/aram_balance_context.py": 1,
    "core/aram_coach_shadow.py": 2,
    "core/aram_comp_verdict.py": 2,
    "core/aram_deterministic_coach.py": 1,
    "core/aram_fight_risk.py": 1,
    "core/aram_item_interaction.py": 1,
    "core/aram_tenacity_context.py": 1,
    "core/archetype_mismatch.py": 1,
    "core/arena_coach_shadow.py": 1,
    "core/augment_recommender.py": 1,
    "core/benchmarks.py": 1,
    "core/build_planner/champ_kit_data.py": 2,
    "core/carry_share.py": 1,
    "core/champion_fallback.py": 1,
    "core/champion_movespeed.py": 1,
    "core/coach_output.py": 1,
    "core/daemon_slayer_client.py": 2,
    "core/daemon_slayer_resolver.py": 1,
    "core/decision_detector.py": 1,
    "core/duration_winrate.py": 1,
    "core/event_callouts.py": 1,
    "core/feature_policy.py": 2,
    "core/game_host.py": 1,
    "core/game_snapshot.py": 1,
    "core/highlight_reel.py": 1,
    "core/http_host_gate.py": 1,
    "core/hz_build_shadow.py": 1,
    "core/item_wpa.py": 1,
    "core/laning_verdicts.py": 1,
    "core/lcu_events.py": 1,
    "core/lcu_pool.py": 2,
    "core/lcu_ranked.py": 2,
    "core/lead_projection.py": 1,
    "core/league_settings.py": 1,
    "core/live_item_tape.py": 1,
    "core/live_item_tape_store.py": 1,
    "core/liveclient_cache.py": 1,
    "core/macro_response.py": 1,
    "core/macro_response_shadow.py": 1,
    "core/mia_reachability.py": 1,
    "core/minimap_districts.py": 2,
    "core/minimap_identity.py": 2,
    "core/mode_capabilities.py": 1,
    "core/next_buy_fallback.py": 1,
    "core/obj_participation.py": 1,
    "core/objective_playbook_shadow.py": 1,
    "core/obs_recorder.py": 1,
    "core/op_score_curve.py": 1,
    "core/opening_tendency.py": 1,
    "core/perf_curve.py": 1,
    "core/post_game_rubric.py": 1,
    "core/precomputed_laning_coach.py": 1,
    "core/precomputed_replay_narrative.py": 1,
    "core/prompt_sanitize.py": 1,
    "core/recycle_bin.py": 2,
    "core/replay_narrative_shadow.py": 1,
    "core/resource_manager.py": 1,
    "core/riot_api.py": 1,
    "core/safe_coach_output.py": 1,
    "core/session_hygiene.py": 1,
    "core/sgp_client.py": 1,
    "core/skins.py": 1,
    "core/tft_stage_gate.py": 2,
    "core/vision_fusion.py": 1,
    "core/vision_profiles.py": 1,
    "core/vision_server_argv.py": 1,
    "core/vision_template_match.py": 1,
    "core/vision_tesseract.py": 2,
    "core/vision_tracker.py": 1,
    "core/vod_retention.py": 1,
    "core/zoi_influence.py": 1,
    "dashboard/_adaptation_latch.py": 1,
    "dashboard/_arm_confirm.py": 1,
    "dashboard/_champ_select_deterministic.py": 1,
    "dashboard/_cs_retention.py": 1,
    "dashboard/_handler.py": 3,
    "dashboard/_json_flags.py": 1,
    "dashboard/_phase3_local.py": 1,
    "dashboard/_state_builder.py": 1,
    "dashboard/routes_archetype.py": 1,
    "dashboard/routes_cc_blended_ehp_threat.py": 1,
    "dashboard/routes_cc_conditional_pressure.py": 1,
    "dashboard/routes_cc_pairing.py": 1,
    "dashboard/routes_coach_choice.py": 1,
    "dashboard/routes_damage_mix.py": 1,
    "dashboard/routes_diag.py": 1,
    "dashboard/routes_ds_combo.py": 1,
    "dashboard/routes_ds_knobs.py": 1,
    "dashboard/routes_ds_statcheck.py": 1,
    "dashboard/routes_ds_sweep.py": 1,
    "dashboard/routes_last_match.py": 1,
    "dashboard/routes_loadout.py": 1,
    "dashboard/routes_loop_control.py": 2,
    "dashboard/routes_moon_sync.py": 2,
    "dashboard/routes_peel_priority.py": 1,
    "dashboard/routes_personal_build.py": 1,
    "dashboard/routes_post_game_rubric.py": 1,
    "dashboard/routes_recordings.py": 1,
    "dashboard/routes_spike_markers.py": 1,
    "dashboard/routes_sr_user_builds.py": 1,
    "dashboard/routes_tft.py": 2,
    "dashboard/routes_vision_calibrator.py": 1,
    "dashboard/view_router_state.py": 2,
    "game_reader/poller.py": 1,
    "game_reader/snapshot_normalizer.py": 1,
    "item_advisor.py": 2,
    "lcu/lcu_client.py": 2,
    "lcu/lcu_postgame_collector.py": 2,
    "lcu/lcu_rune_writer.py": 3,
    "lib/icons/downloader.py": 2,
    "lib/rewind_live_writer.py": 4,
    "lib/wiki_consent.py": 1,
    "mc/auth.py": 1,
    "mc/handler.py": 1,
    "modules/cache_engine.py": 1,
    "ops/audit/ds_perm_swarm/credit_table_check.py": 1,
    "ops/launcher/first_run.py": 2,
    "ops/launcher/service_host.py": 2,
    "ops/launcher/update_cycle.py": 2,
    "ops/launcher/updater.py": 4,
    "ops/loop/drain_waves_2_3.py": 1,
    "ops/loop/executor.py": 2,
    "ops/loop/inbox_tick.py": 2,
    "ops/loop/queue_loop.py": 1,
    "ops/loop/repo_review.py": 2,
    "ops/loop/slots.py": 1,
    "ops/migrate/e_move_helpers.py": 1,
    "ops/rc_self_monitor.py": 2,
    "ops/rc_supervisor.py": 2,
    "ops/rc_transactional_deploy.py": 1,
    "scripts/cache_ddragon_assets.py": 1,
    "scripts/discover_champion_codes.py": 2,
    "scripts/fetch_tft_icons.py": 1,
    "scripts/rewind_catchup.py": 1,
    "tft/compbook_files.py": 1,
    "tft/local_player.py": 1,
    "tft/setdata_cache.py": 1,
    "tft/tft_scouting.py": 2,
    "tft/tft_vision_reader.py": 1,
    "tools/backup_irreplaceable.py": 1,
    "tools/bot_merge_check.py": 1,
    "tools/build_installer.py": 1,
    "tools/build_portable.py": 2,
    "tools/build_third_party_notices.py": 1,
    "tools/champion_loadout_cleanup_pollution_item213.py": 1,
    "tools/champion_loadout_collapse_to_paths.py": 1,
    "tools/ci_watchdog.py": 1,
    "tools/daemon_slayer_abilities_extract.py": 2,
    "tools/daemon_slayer_cdragon_ratio_extract.py": 1,
    "tools/daemon_slayer_extract.py": 1,
    "tools/ddragon_mirror_refresh.py": 1,
    "tools/det_coach_shadow_report.py": 1,
    "tools/dev_cli.py": 1,
    "tools/ds_cond_pair_prefilter.py": 1,
    "tools/ds_matchdb_mcp_server.py": 1,
    "tools/ds_scaling_build.py": 1,
    "tools/ds_waveclear_build.py": 1,
    "tools/ds_wiki_staleness_check.py": 1,
    "tools/gated_bench_swap_probe.py": 1,
    "tools/gated_ds_flag_eyeball.py": 1,
    "tools/gated_g101_cs_cards.py": 4,
    "tools/gated_g103_cc_pressure.py": 1,
    "tools/gated_g241_ocr_native.py": 1,
    "tools/gated_g311_cc_blended_chip.py": 1,
    "tools/gated_g314_tower_input.py": 1,
    "tools/gated_g316_shadow_game_id.py": 1,
    "tools/gated_g412_capgap_chip.py": 1,
    "tools/gated_g413_pulse_ration.py": 1,
    "tools/gated_g416_counter_chips.py": 1,
    "tools/gated_g417_onhit_render.py": 1,
    "tools/gated_g418_jhin_lethality.py": 1,
    "tools/gated_g423_base_capture.py": 1,
    "tools/gated_g601_shell_fresh.py": 1,
    "tools/gated_g704_st_census.py": 1,
    "tools/gated_g718_carry_fold.py": 1,
    "tools/gated_lx04_cast_check.py": 1,
    "tools/gated_lx06_events_check.py": 1,
    "tools/gated_rm881_duo_lobby.py": 2,
    "tools/gated_tft15_planner.py": 1,
    "tools/gated_y01_chain_report.py": 2,
    "tools/hz_mismatch_diagnose.py": 1,
    "tools/inbox_responder.py": 2,
    "tools/inbox_responder_exec.py": 2,
    "tools/inbox_responder_runner.py": 2,
    "tools/inbox_responder_spawn.py": 1,
    "tools/landing_sampler.py": 1,
    "tools/lcu_agent.py": 3,
    "tools/lcu_push_watcher.py": 1,
    "tools/live_flip_watcher.py": 1,
    "tools/live_write_tracer.py": 1,
    "tools/liveclient_shape_audit.py": 2,
    "tools/md_guard_selector.py": 1,
    "tools/moon_sync_poller.py": 2,
    "tools/probe_101qq_hero_rank_double.py": 1,
    "tools/ratchet_rules_union.py": 1,
    "tools/rc_facts.py": 5,
    "tools/regen_arena_laning_table.py": 1,
    "tools/regen_ranged_marksman_builds_item213.py": 1,
    "tools/repin_subagent_cli.py": 1,
    "tools/replay_matchup_validate.py": 2,
    "tools/replay_roster_pull.py": 1,
    "tools/run_packaged_smoke.py": 1,
    "tools/session_checklist.py": 1,
    "tools/sibling_name_sweep.py": 1,
    "tools/spec_watch.py": 1,
    "tools/stop_claim_gate.py": 11,
    "tools/strip_u2500.py": 1,
    "tools/tft_cv_accuracy.py": 1,
    "vision_server/_frame.py": 2,
    "vision_server/_http.py": 1,
    "vision_server/_inference.py": 1,
}

# number of return statements (ruff's own count) -> number of findings.
_SIZES = {
    7: 126, 8: 76, 9: 44, 10: 23, 11: 12, 12: 8, 13: 8, 14: 2, 15: 6, 16: 3, 17: 1, 18: 4, 19: 1, 22: 1, 25: 2,
    27: 1, 107: 1,
}

_FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)
_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)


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


def _returns(func: ast.AST) -> list[ast.Return]:
    """Every return of ``func`` itself, leaving out nested defs, classes and lambdas."""
    found: list[ast.Return] = []
    stack = list(func.body)
    while stack:
        node = stack.pop()
        if isinstance(node, _SCOPES):
            continue
        if isinstance(node, ast.Return):
            found.append(node)
        stack.extend(ast.iter_child_nodes(node))
    return found


def _carries_value(ret: ast.Return) -> bool:
    return ret.value is not None and not (isinstance(ret.value, ast.Constant) and ret.value.value is None)


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _, _, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production PLR0911 census moved: a new many-return function is a real finding "
        "(split it, table-drive it, or add a row here on purpose), "
        f"a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    # s144 S144-Q-430: +1 tools/stop_claim_gate.py `_call_word_piece` (8 returns, a
    # bash word scanner's per-shape exits), moved on purpose.
    # s201 landing merge: re-measured on the merged tree of the seven s144 lanes
    assert sum(_CENSUS.values()) == 319
    assert len(_CENSUS) == 243
    assert sum(_SIZES.values()) == 319


def test_every_finding_is_a_many_return_def_and_shape_split_holds():
    trees: dict[str, ast.Module] = {}
    kinds: Counter = Counter()
    sizes: Counter = Counter()
    values: Counter = Counter()
    positions = set()
    for rel, row, col, message in _prod_findings():
        if rel not in trees:
            trees[rel] = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))
        func, in_class = _def_at(trees[rel], row, col)
        assert isinstance(func, ast.FunctionDef), f"{rel}:{row} is an async def"
        match = re.fullmatch(r"Too many return statements \((\d+) > 6\)", message)
        assert match, message
        rets = _returns(func)
        assert len(rets) == int(match.group(1)), f"{rel}:{row} ruff says {match.group(1)}, AST says {len(rets)}"
        kinds["method" if in_class else "function"] += 1
        sizes[len(rets)] += 1
        values["has_value_return" if any(_carries_value(r) for r in rets) else "only_bare_or_none"] += 1
        positions.add((rel, row, col))
    assert kinds == {"function": 276, "method": 43}
    assert dict(sizes) == _SIZES
    assert values == {"has_value_return": 301, "only_bare_or_none": 18}
    assert len(positions) == 319
    assert sum(n for rel, n in _CENSUS.items() if rel.startswith(_RESERVED)) == 15


def test_probe_is_live():
    nl = chr(10)
    many = nl.join(f"    if a == {i}:{nl}        return {i}" for i in range(7))
    bad = nl.join(("def f(a):", many, "    return None", ""))
    found = [d["code"] for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=bad)]
    assert found == ["PLR0911"]
    few = nl.join(f"    if a == {i}:{nl}        return {i}" for i in range(5))
    nested = nl.join(("def g(a):", few, "    def inner(b):", "        return 1", "        return 2", "        return 3",
                      "        return 4", "    return inner", ""))
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=nested) == []
