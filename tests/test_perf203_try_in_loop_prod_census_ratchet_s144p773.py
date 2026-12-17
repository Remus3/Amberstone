"""S144-P-773 - ruff PERF203 (a try / except inside a loop body) is pinned as an exact production census.

Measured 2026-11-11 with ``ruff --isolated --target-version py39 --select PERF203`` over every tracked ``.py`` that is
not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 113 sites
in 94 files (re-pinned at the s180 repo landing; 112 in 93 once S144-T-2287 dropped core/item_wpa.py's per-row
participant try), and the rule had no ratchet. Ruff anchors a finding on the FIRST ``except`` handler of the try. Every site
is a ``try`` that is a direct statement of a loop body (105 ``for``, 7 ``while``; never in an ``else`` clause of the
loop) with no ``finally`` clause: 104 have one handler, 7 have two and 1 has three, and one has an ``else`` clause.
The usual shape is a per-item guard (skip the one bad file, row or process and keep going), where the handler is the
point: hoisting the try out of the loop would abort the batch on the first failure. Several sit in frozen modules, so
the sites are counted, not rewritten.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row. A NEW try / except in a loop is a new finding: hoist it, or
  add a row here on purpose.
- ``test_every_site_is_a_per_iteration_try`` reads each finding's handler node and pins the shape (the handler is the
  first of its try, the try is a direct statement of a ``for`` / ``while`` body, no ``finally``) and the loop-kind and
  handler-count splits, so a site cannot change kind under a count that happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``).

Re-pinned at the s197 true-audit landing to the merged tree: 110 findings in 91 files (counts quoted above are
earlier measurements; the pinned constants below are authoritative).
"""
from __future__ import annotations

import ast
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

_RULE = "PERF203"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/_supervisor_ephemeral.py": 1,
    "agents/agent1_lead/scheduler.py": 1,
    "agents/agent2_backend/backfill_kda.py": 1,
    "agents/agent2_backend/db_migrate_kda.py": 1,
    "agents/agent2_backend/file_ingest.py": 1,
    "agents/agent2_backend/pipeline/orchestrator.py": 1,
    "agents/agent4_coach_mentor/analyzer.py": 1,
    "agents/agent4_coach_mentor/ui_applier.py": 1,
    "agents/daemon_slayer/fight_report.py": 1,
    "agents/daemon_slayer/mana_sim.py": 1,
    "agents/daemon_slayer/server.py": 1,
    "agents/daemon_slayer/spike_markers.py": 1,
    "agents/supervisor.py": 1,
    "app/_game_lifecycle.py": 3,
    "coach_integration/_coach.py": 1,
    "coaches/loadout_resolver.py": 1,
    "core/aram_item_interaction.py": 1,
    "core/damage_mix.py": 1,
    "core/death_recap.py": 1,
    "core/decision_detector.py": 1,
    "core/ds_capability_gap.py": 4,
    # S144-P-1106: 1 -> 2 on purpose. With the dead ai_bar try gone, the
    # per-coach _last_vision reset try is the loop's last statement, which is
    # the shape ruff flags; it stays per coach so one slotted coach cannot
    # cost the others their forced scan (S144-T-1297).
    "core/hotkeys.py": 2,
    "core/laning_scenario_precompute.py": 1,
    "core/live_game_gate.py": 1,
    "core/liveclient_cache.py": 1,
    "core/log_setup.py": 1,
    "core/metrics_cache.py": 2,
    "core/obs_recorder.py": 1,
    "core/patch_impact.py": 1,
    "core/polled_json.py": 1,
    "core/replay_seek.py": 1,
    "core/resource_manager.py": 1,
    "core/riot_api_cache.py": 1,
    "core/sr_aram_worker.py": 1,
    "core/vision_fusion.py": 1,
    "core/vision_tesseract.py": 1,
    "dashboard/_context.py": 1,
    "dashboard/_deterministic_coaching.py": 1,
    "dashboard/routes_draft_elo.py": 2,
    "dashboard/routes_ds_statcheck.py": 1,
    "dashboard/routes_last_match.py": 1,
    "dashboard/routes_pickban.py": 1,
    "dashboard/routes_state.py": 1,
    "dashboard/routes_tft.py": 1,
    "game_reader/poller.py": 1,
    "lcu/lcu_rune_writer.py": 1,
    "lib/game_data/fetch.py": 1,
    "mc/server.py": 1,
    "ops/audit/ds_perm_swarm/run_consolidate.py": 1,
    "ops/launcher/service_host.py": 3,
    "ops/launcher/updater.py": 1,
    "ops/loop/drain_waves_2_3.py": 2,
    "ops/loop/lane_launcher.py": 1,
    "ops/loop/slots.py": 1,
    "ops/migrate/e_move_helpers.py": 1,
    "ops/rc_dev_runtime.py": 2,
    "ops/rc_self_monitor.py": 1,
    "ops/rc_supervisor.py": 3,
    "ops/rc_transactional_deploy.py": 1,
    "oss/win32_atomic_io/src/win32_atomic_io/_atomic.py": 1,
    "scripts/rewind_scraper.py": 1,
    "tft/rounds/store.py": 1,
    "tft/setdata_infer.py": 1,
    "tft/tft_vision_reader.py": 1,
    "tools/aram_item_interaction_precompute.py": 1,
    "tools/bytecode_hygiene.py": 2,
    "tools/daemon_slayer_cdragon_ratio_extract.py": 1,
    "tools/daemon_slayer_cdragon_spell_extract.py": 1,
    "tools/daemon_slayer_extract.py": 1,
    "tools/daemon_slayer_wiki_stats_extract.py": 1,
    "tools/ddragon_mirror_refresh.py": 1,
    "tools/ds_cross_eval/aggregate.py": 1,
    "tools/ds_cross_eval/run_all.py": 2,
    "tools/edit_lint_check.py": 1,
    "tools/gated_b29_window_parity.py": 1,
    "tools/gated_bench_swap_probe.py": 1,
    "tools/gated_g242_zoi_check.py": 1,
    "tools/gated_g245_spawn_stream.py": 1,
    "tools/gated_g506_debounce_lag.py": 1,
    "tools/gated_rm881_duo_lobby.py": 1,
    "tools/ignored_prune_manifest.py": 1,
    "tools/keybind_listener.py": 1,
    "tools/moon_sync_poller.py": 1,
    "tools/phase_watcher.py": 2,
    "tools/run_packaged_smoke.py": 1,
    "tools/run_phase2_perf.py": 1,
    "tools/screen_agent.py": 1,
    "tools/stop_claim_gate.py": 3,
    "tools/strip_em_dashes.py": 1,
    "tools/upstream_drift_check.py": 1,
    "vision_server/_reap.py": 2,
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


def _prod_findings() -> list[tuple[str, int, int]]:
    """(file, 1-based row, 0-based column) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"], d["location"]["column"] - 1))
    return sorted(out)


def _handler_try_loop(rel: str, row: int, col: int) -> tuple[ast.ExceptHandler, ast.Try, ast.AST]:
    """The except handler at the finding position, its try, and the try's parent node."""
    tree = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))
    parent = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    found = [n for n in ast.walk(tree) if isinstance(n, ast.ExceptHandler) and (n.lineno, n.col_offset) == (row, col)]
    assert len(found) == 1, f"{rel}:{row} expected exactly one except handler at the finding position, got {len(found)}"
    tr = parent[found[0]]
    assert isinstance(tr, ast.Try), f"{rel}:{row} the handler's parent is not a try"
    return found[0], tr, parent[tr]


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production PERF203 census moved: a new try / except in a loop body is a real finding (hoist it, or add "
        f"a row here on purpose), a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == 111
    assert len(_CENSUS) == 91


def test_every_site_is_a_per_iteration_try():
    """Each finding is the first handler of a try that is a direct statement of a for / while body, no finally."""
    loops: Counter = Counter()
    handlers: Counter = Counter()
    with_else = 0
    seen = set()
    checked = 0
    for rel, row, col in _prod_findings():
        handler, tr, up = _handler_try_loop(rel, row, col)
        assert tr.handlers[0] is handler, f"{rel}:{row} the finding is not the first handler of its try"
        assert (rel, tr.lineno) not in seen, f"{rel}:{tr.lineno} two findings share one try"
        seen.add((rel, tr.lineno))
        assert isinstance(up, (ast.For, ast.While)), f"{rel}:{row} the try's parent is {type(up).__name__}"
        assert tr in up.body, f"{rel}:{row} the try is not in the loop body (else clause)"
        assert not tr.finalbody, f"{rel}:{row} the try has a finally clause"
        loops[type(up).__name__] += 1
        handlers[len(tr.handlers)] += 1
        with_else += bool(tr.orelse)
        checked += 1
    assert checked == 111
    assert dict(loops) == {"For": 104, "While": 7}, f"the loop-kind split moved: {dict(loops)}"
    assert dict(handlers) == {1: 103, 2: 7, 3: 1}, f"the handler-count split moved: {dict(handlers)}"
    assert with_else == 1, f"the try-with-else count moved: {with_else}"


def test_probe_is_live():
    """The isolated run reports a try / except in a loop body, not one outside a loop or around a whole loop."""
    nl = chr(10)
    inside = nl.join(("def f(xs):", "    for x in xs:", "        try:", "            int(x)",
                      "        except ValueError:", "            continue", ""))
    assert [d["code"] for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=inside)] == ["PERF203"]
    around = nl.join(("def f(xs):", "    try:", "        for x in xs:", "            int(x)",
                      "    except ValueError:", "        return 0", ""))
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=around) == []
    plain = nl.join(("def f(x):", "    try:", "        return int(x)", "    except ValueError:", "        return 0", ""))
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=plain) == []
