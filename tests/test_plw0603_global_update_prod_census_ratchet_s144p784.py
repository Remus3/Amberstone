"""S144-P-784 - ruff PLW0603 (the ``global`` statement used to update a module name) is pinned as an exact production census.

Measured 2026-11-12 with ``ruff --isolated --target-version py39 --select PLW0603`` over every tracked ``.py`` that is
not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 547
findings in 149 files (494 distinct positions on 324 ``global`` statements; re-pinned at the s180 repo landing), and the rule had no ratchet. Every
finding sits on a ``global`` statement and its message names one of the names that statement declares. The shapes:

- 544 findings are in a plain function and 3 are in a method of a class; none is at module level or in a lambda.
- 5 findings are in frozen or packaged-app modules (``app/_loop.py``, ``core/log_setup.py`` and three under
  ``ops/launcher/``), so a tree-wide pass would reach them; the sites are counted, not rewritten.

The idiom is the module-level lazy cache / latch / singleton (``global _CACHE`` then ``_CACHE = ...``). Replacing it
with a holder object or a ``functools.cache`` changes the reset and test-monkeypatch surface of 143 modules (tests
assign these names directly), so the sites are counted, not rewritten.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row. A NEW production ``global`` update is a new finding: hold the
  state in a holder or class, or add a row here on purpose.
- ``test_every_finding_sits_on_a_global_statement_naming_it_and_shape_split_holds`` reads the AST at each finding
  position and pins the function-scope split and the distinct-site counts, so a site cannot change kind under a count
  that happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``).

Re-pinned at the s197 true-audit landing to the merged tree: 545 findings in 147 files (counts quoted above are
earlier measurements; the pinned constants below are authoritative). S144-Q-236 (queue cycle 535) added two on
purpose: dashboard/routes_ds_knobs.py declares ``_SNAPSHOT_BUILT`` beside ``_SNAPSHOT`` in its two existing
``global`` statements, the routes_ds_relscore patch-flip shape (547 findings, 492 positions, 320 statements).
S144-Q-236 (queue cycle 536) added two more the same way in dashboard/routes_cc_blended_ehp_threat.py
(549 findings, 494 positions, 320 statements).
S144-Q-236 (queue cycle 537) added four in core/arena_augment_playline.py: ``_ROWS_BUILT`` and
``_INDEX_BUILT`` join the existing ``global`` statements of reset_cache, _rows and _load_index
(553 findings, 498 positions, 320 statements).
S144-Q-236 (queue cycle 538) added two in core/archetype_picks.py: ``_AXIS_BUILT`` joins the existing
``global`` statements of _load_damage_axes and _invalidate_axis_cache (555 findings, 500 positions,
320 statements).
S144-Q-236 (queue cycle 540) added two in core/aram_comp_verdict.py: ``_INDEX_BUILT`` joins the existing
``global`` statements of _reset_cache and _load_index (557 findings, 502 positions, 320 statements).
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

_RULE = "PLW0603"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/_supervisor_common.py": 7,
    "agents/agent0_gatekeeper/evaluator.py": 1,
    "agents/daemon_slayer/_registries.py": 6,
    "agents/daemon_slayer/abilities.py": 2,
    "agents/daemon_slayer/burst.py": 2,
    "agents/daemon_slayer/hps.py": 2,
    "agents/daemon_slayer/hybrid.py": 1,
    "agents/daemon_slayer/kit_axis_credit.py": 2,
    "agents/daemon_slayer/rank.py": 1,
    "agents/daemon_slayer/survivability_credit.py": 6,
    "agents/daemon_slayer/ult_rates.py": 6,
    "app/_loop.py": 1,
    "coaches/_arena_item_advisor.py": 3,
    "coaches/arena_coach.py": 1,
    "coaches/champ_pool_recommender.py": 5,
    "coaches/loadout_resolver.py": 5,
    "coaches/rune_pages.py": 2,
    "coaches/sr_draft_profile.py": 8,
    "coaches/sr_user_builds.py": 7,
    "coaches/voice_coach.py": 2,
    "core/anthropic_key.py": 1,
    "core/aram_balance_context.py": 2,
    "core/aram_comp_verdict.py": 6,
    "core/aram_item_interaction.py": 2,
    "core/aram_item_interaction_context.py": 1,
    "core/aram_tenacity_context.py": 2,
    "core/archetype_picks.py": 14,
    "core/arena_augment_playline.py": 10,
    "core/augment_external_source.py": 7,
    "core/auto_accept_pref.py": 7,
    "core/build_planner/champ_kit_data.py": 10,
    "core/build_planner/fed_threat.py": 1,
    "core/build_planner/kit_synergy.py": 8,
    "core/build_planner/replan.py": 1,
    "core/build_planner/situational.py": 1,
    "core/champion_fallback.py": 1,
    "core/champion_movespeed.py": 4,
    "core/coaching_data_lock.py": 17,
    "core/coaching_payload.py": 2,
    "core/comp_coverage.py": 4,
    "core/cost_tracker.py": 10,
    "core/daemon_slayer_client.py": 7,
    "core/daemon_slayer_resolver.py": 13,
    "core/death_recap.py": 6,
    "core/decision_detector.py": 1,
    "core/defensive_picks.py": 1,
    "core/ds_onhit_ap_roster.py": 1,
    "core/ds_support_route_overrides.py": 2,
    "core/enemy_aware_stats.py": 2,
    "core/feature_policy.py": 1,
    "core/focus_board_live.py": 19,
    "core/game_window.py": 1,
    "core/http_host_gate.py": 1,
    "core/lcu_pool.py": 1,
    "core/lcu_ranked.py": 2,
    "core/league_settings.py": 2,
    "core/live_event_deriver.py": 3,
    "core/live_event_hub.py": 6,
    "core/live_game_gate.py": 2,
    "core/live_item_tape.py": 3,
    "core/live_metrics.py": 9,
    "core/live_session_recorder.py": 5,
    "core/liveclient_cache.py": 14,
    "core/log_retention.py": 6,
    "core/log_setup.py": 1,
    "core/minimap_blob_detect.py": 2,
    "core/minimap_identity.py": 4,
    "core/obs_frame_source.py": 2,
    "core/obs_publisher.py": 1,
    "core/obs_recorder.py": 3,
    "core/personal_build_wr.py": 2,
    "core/rank_tier_bench.py": 10,
    "core/riot_api.py": 11,
    "core/riot_api_cache.py": 2,
    "core/self_cast_log.py": 8,
    "core/smoothed_rates_101qq.py": 29,
    "core/vision_tesseract.py": 8,
    "core/vision_tracker.py": 1,
    "core/ward_producer.py": 5,
    "dashboard/_adaptation_latch.py": 13,
    "dashboard/_champ_select_deterministic.py": 2,
    "dashboard/_deterministic_coaching.py": 1,
    "dashboard/_dispatch.py": 2,
    "dashboard/_lcu_inprocess.py": 2,
    "dashboard/_party_mains.py": 2,
    "dashboard/_screen_read.py": 4,
    "dashboard/_state_builder.py": 1,
    "dashboard/_vision_watchdog.py": 3,
    "dashboard/routes_adaptive_summoners.py": 2,
    "dashboard/routes_aram_balance.py": 3,
    "dashboard/routes_ban_suggestions.py": 1,
    "dashboard/routes_cc_blended_ehp_threat.py": 4,
    "dashboard/routes_champions.py": 1,
    "dashboard/routes_coach.py": 2,
    "dashboard/routes_coach_choice.py": 1,
    "dashboard/routes_damage_mix.py": 4,
    "dashboard/routes_dictionary.py": 1,
    "dashboard/routes_ds_knobs.py": 4,
    "dashboard/routes_ds_matchup.py": 1,
    "dashboard/routes_ds_profile.py": 4,
    "dashboard/routes_ds_relscore.py": 4,
    "dashboard/routes_ds_statcheck.py": 6,
    "dashboard/routes_ds_sweep.py": 6,
    "dashboard/routes_duo_synergy.py": 2,
    "dashboard/routes_events.py": 2,
    "dashboard/routes_last_match.py": 2,
    "dashboard/routes_pickban.py": 4,
    "dashboard/routes_spike_curve.py": 6,
    "dashboard/routes_state.py": 10,
    "dashboard/routes_team_context.py": 15,
    "item_advisor.py": 2,
    "lcu/lcu_postgame_collector.py": 3,
    "lcu/lcu_rune_writer.py": 2,
    "lib/http/client.py": 1,
    "modes/shared_vision.py": 3,
    "ops/launcher/first_run.py": 1,
    "ops/launcher/service_host.py": 1,
    "ops/launcher/updater.py": 1,
    "ops/loop/loop_controller.py": 2,
    "ops/loop/proc_tree.py": 1,
    "performance_tracker.py": 2,
    "scripts/champion_drift_alerts.py": 2,
    "tft/tft_scouting.py": 1,
    "tft/tft_state_reader.py": 2,
    "tools/build_rank_baselines.py": 1,
    "tools/champion_loadout_align.py": 1,
    "tools/champion_loadout_autogen.py": 1,
    "tools/champion_loadout_invariants.py": 2,
    "tools/daemon_slayer_wiki_stats_extract.py": 1,
    "tools/ds_matchdb_mcp_server.py": 1,
    "tools/keybind_listener.py": 1,
    "tools/ladder_role_scout.py": 1,
    "tools/lcu_agent.py": 1,
    "tools/live_write_tracer.py": 2,
    "tools/liveclient_relay.py": 2,
    "tools/match_monitor.py": 2,
    "tools/moon_sync_poller.py": 1,
    "tools/precommit_gate.py": 1,
    "tools/progress_watch.py": 1,
    "tools/replay_roster_pull.py": 1,
    "tools/screen_agent.py": 2,
    "tools/stop_claim_gate.py": 3,
    "tools/timeline_ingest.py": 1,
    "vision_server/_config.py": 2,
    "vision_server/_frame.py": 4,
    "vision_server/_relay.py": 3,
    "vision_server/_stats.py": 1,
}


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39", "--no-fix",
         "--no-cache", "--output-format", "json", "--select", _RULE, *args],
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
    """(file, 1-based row, 0-based column, message) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"], d["location"]["column"] - 1, d["message"]))
    return sorted(out)


def _global_at(tree: ast.Module, row: int) -> tuple[ast.Global, bool]:
    """(the single ``global`` statement on ``row``, whether its function is a method of a class)."""
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    hits = [n for n in ast.walk(tree) if isinstance(n, ast.Global) and n.lineno == row]
    assert len(hits) == 1, f"no single global statement on row {row}"
    node = parents[hits[0]]
    while not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        assert not isinstance(node, ast.Module), f"global statement on row {row} is not inside a function"
        node = parents[node]
    return hits[0], isinstance(parents.get(node), ast.ClassDef)


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _, _, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production PLW0603 census moved: a new global update is a real finding "
        f"(hold the state in a holder or class, or add a row here on purpose), a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    # s201 landing merge: re-measured on the merged tree of the seven s144 lanes
    assert sum(_CENSUS.values()) == 553
    assert len(_CENSUS) == 147


def test_every_finding_sits_on_a_global_statement_naming_it_and_shape_split_holds():
    """Each finding is on a ``global`` statement inside a function and names a declared name; the splits hold."""
    trees: dict[str, ast.Module] = {}
    scope: Counter = Counter()
    positions = set()
    statements = set()
    for rel, row, col, message in _prod_findings():
        if rel not in trees:
            trees[rel] = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))
        node, in_class = _global_at(trees[rel], row)
        match = re.fullmatch(r"Using the global statement to update `(\w+)` is discouraged", message)
        assert match, message
        assert match.group(1) in node.names, f"{rel}:{row}:{col} names {match.group(1)}, statement has {node.names}"
        scope["method" if in_class else "function"] += 1
        positions.add((rel, row, col))
        statements.add((rel, row))
    assert scope == {"function": 550, "method": 3}
    assert len(positions) == 505
    assert len(statements) == 321


def test_probe_is_live():
    """The isolated run reports a global update and nothing once the state lives in a holder."""
    nl = chr(10)
    bad = nl.join(("_CACHE = None", "", "def f():", "    global _CACHE", "    _CACHE = 1", ""))
    assert [d["code"] for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=bad)] == ["PLW0603"]
    good = nl.join(("_CACHE = {}", "", "def f():", "    _CACHE['k'] = 1", ""))
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=good) == []
