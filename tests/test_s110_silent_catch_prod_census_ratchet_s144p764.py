"""S144-P-764 - ruff S110 (try / except Exception / pass) is pinned as an exact production census.

Measured 2026-11-11 with ``ruff --isolated --target-version py39 --select S110`` over every tracked ``.py`` that is not
test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 257 sites in
107 files (re-pinned at the s180 repo landing), and the rule had no ratchet (S112, the ``continue`` twin, was pinned by S144-P-759; the BLE001 ratchet in
``ruff.toml`` watches the broad catch, not the silent one). S110 fires on a handler whose whole body is ``pass``; with
ruff's default ``check-typed-exception = false`` it reports only the broad catches, so every site is the same shape:
``except Exception:`` followed by ``pass`` alone (measured: 257 of 257, no bare ``except:`` and no ``BaseException``).
The sites are best-effort cleanups, probes and optional-dependency fallbacks, and rewriting 257 of them to log or to
``contextlib.suppress`` would add log noise to hot paths and touch frozen modules (``app/``, ``core/log_setup.py``,
``lcu/lcu_client.py``, ``ops/rc_supervisor.py``), so the sites are counted, not rewritten.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row. A NEW silent catch in production code is a new finding: justify
  it (a log line, a narrower exception type) or add a row here on purpose.
- ``test_every_site_is_except_exception_pass`` reads each finding's handler node and pins the shape, so a bare
  ``except:`` or a ``BaseException`` swallow (which would also eat KeyboardInterrupt and SystemExit) cannot hide in a
  count that happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``).

Re-pinned at the s197 true-audit landing to the merged tree: 250 findings in 120 files (counts quoted above are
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

_RULE = "S110"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/_supervisor_http.py": 3,
    "agents/daemon_slayer/_hsp_amp.py": 1,
    "agents/daemon_slayer/_item_ally_grant.py": 1,
    "agents/daemon_slayer/_item_health_stack.py": 1,
    "agents/daemon_slayer/_item_resist_grants.py": 1,
    "agents/daemon_slayer/_lifeline_target_shield.py": 1,
    "agents/daemon_slayer/_passive_as_lock_overrides.py": 1,
    "agents/daemon_slayer/_passive_damage_overrides.py": 1,
    "agents/daemon_slayer/_rune_flat_mitigation.py": 1,
    "agents/daemon_slayer/_rune_health_grants.py": 1,
    "agents/daemon_slayer/_rune_resist_grants.py": 1,
    "agents/daemon_slayer/_rune_shield_grants.py": 1,
    "agents/daemon_slayer/combo.py": 1,
    "agents/daemon_slayer/mana_sim.py": 1,
    "agents/daemon_slayer/rune_procs.py": 1,
    "agents/daemon_slayer/scenario_matrix.py": 1,
    "agents/daemon_slayer/spike_markers.py": 1,
    "agents/daemon_slayer/summoners.py": 1,
    "app/__init__.py": 4,
    "app/_game_lifecycle.py": 14,
    "coach_integration/_coach.py": 5,
    "coaches/_base_coach.py": 4,
    "coaches/aram_coach.py": 7,
    "coaches/aram_team_analyzer.py": 1,
    "coaches/arena_coach.py": 8,
    "coaches/brawl_coach.py": 5,
    "coaches/sr_coach.py": 2,
    "core/anvil_shadow.py": 1,
    "core/augment_shadow.py": 1,
    "core/decision_detector.py": 1,
    "core/district_fusion.py": 1,
    "core/ds_calibration.py": 1,
    "core/feature_policy.py": 2,
    "core/game_snapshot.py": 2,
    "core/game_window.py": 2,
    "core/highlight_reel.py": 1,
    "core/lcu_pool.py": 1,
    "core/live_session_recorder.py": 1,
    "core/liveclient_cache.py": 1,
    "core/log_setup.py": 4,
    "core/macro_decision_tree.py": 1,
    "core/metrics_cache.py": 1,
    "core/obs_publisher.py": 4,
    "core/obs_recorder.py": 4,
    "core/player_gpi.py": 2,
    "core/port_handoff.py": 1,
    "core/replay_narrative_shadow.py": 1,
    "core/riot_api.py": 1,
    "core/vision_fusion.py": 1,
    "core/vision_profiles.py": 1,
    "core/vision_tracker.py": 1,
    "dashboard/_deterministic_coaching.py": 4,
    "dashboard/_handler.py": 4,
    "dashboard/_lcu_inprocess.py": 1,
    "dashboard/_liveclient.py": 2,
    "dashboard/_screen_read.py": 1,
    "dashboard/_state_builder.py": 6,
    "dashboard/_vision_watchdog.py": 1,
    "dashboard/routes_bench_rank_tier.py": 1,
    "dashboard/routes_build_plan.py": 1,
    "dashboard/routes_damage_mix.py": 1,
    "dashboard/routes_ds_combo.py": 2,
    "dashboard/routes_ds_knobs.py": 1,
    "dashboard/routes_ds_matchup.py": 1,
    "dashboard/routes_ds_profile.py": 1,
    "dashboard/routes_ds_relscore.py": 1,
    "dashboard/routes_ds_skill_order.py": 1,
    "dashboard/routes_ds_statcheck.py": 1,
    "dashboard/routes_ds_sweep.py": 1,
    "dashboard/routes_duo_synergy.py": 1,
    "dashboard/routes_loop_control.py": 2,
    "dashboard/routes_loop_monitor.py": 2,
    "dashboard/routes_loop_status.py": 1,
    "dashboard/routes_moon_sync.py": 1,
    "dashboard/routes_player_profile.py": 1,
    "dashboard/routes_playstyle_labels.py": 1,
    "dashboard/routes_recordings.py": 1,
    "dashboard/routes_spike_curve.py": 1,
    "dashboard/routes_state.py": 3,
    "dashboard/routes_tft.py": 2,
    "dashboard/routes_vision_calibrator.py": 1,
    "dashboard/server.py": 1,
    "game_reader/poller.py": 3,
    "lcu/lcu_client.py": 2,
    "lcu/lcu_postgame_collector.py": 1,
    "lcu/lcu_rune_writer.py": 3,
    "mc/server.py": 2,
    "modes/shared_vision.py": 2,
    "ops/loop/fleet_route.py": 1,
    "ops/loop/inbox_tick.py": 2,
    "ops/phase3_file_audit.py": 1,
    "ops/rc_dev_runtime.py": 2,
    "ops/rc_self_monitor.py": 8,
    "ops/rc_supervisor.py": 11,
    "scripts/data_pipeline.py": 5,
    "tft/tft_coach_engine.py": 2,
    "tft/tft_live_analysis.py": 5,
    "tft/tft_state_reader.py": 1,
    "tools/caveman_default.py": 1,
    "tools/daemon_slayer_extract.py": 2,
    "tools/ds_matchdb_mcp_server.py": 2,
    "tools/lcu_agent.py": 2,
    "tools/live_write_tracer.py": 4,
    "tools/overlay_legibility_preview.py": 1,
    "tools/phase_watcher.py": 2,
    "tools/rc_facts.py": 6,
    "tools/replay_session.py": 1,
    "tools/screen_agent.py": 1,
    "tools/session_checklist.py": 1,
    "tools/sibling_name_sweep.py": 1,
    "tools/stop_claim_gate.py": 1,
    "tools/text_first_guard.py": 1,
    "vision_server/_frame.py": 1,
    "vision_server/_inference.py": 1,
    "vision_server/_pool.py": 2,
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


def _handler_at(rel: str, row: int, col: int) -> ast.ExceptHandler:
    tree = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))
    found = [n for n in ast.walk(tree) if isinstance(n, ast.ExceptHandler) and (n.lineno, n.col_offset) == (row, col)]
    assert found, f"{rel}:{row} no except handler at the finding position"
    return found[0]


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production S110 census moved: a new silent catch is a real finding (log it, narrow it, or add a row "
        f"here on purpose), a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    # S144-T-2625 (cycle 642): coaches/experimental_builder.py now logs its spend-gate catch (-1).
    # S144-Q-483: the two precompute resolve_patch catches are narrowed (-2 sites, -2 files).
    assert sum(_CENSUS.values()) == 237  # s201 landing merge: re-measured on the merged tree of the seven s144 lanes; was 242;  S144-R-99: -1 tft/tft_coach_engine.py
    assert len(_CENSUS) == 115


def test_every_site_is_except_exception_pass():
    """Each finding is `except Exception:` with `pass` alone: never a bare except or a BaseException swallow."""
    checked = 0
    for rel, row, col in _prod_findings():
        h = _handler_at(rel, row, col)
        assert isinstance(h.type, ast.Name) and h.type.id == "Exception", (
            f"{rel}:{row} the silent handler is not `except Exception:` (a bare except or BaseException swallow "
            "also eats KeyboardInterrupt / SystemExit)"
        )
        assert len(h.body) == 1 and isinstance(h.body[0], ast.Pass), f"{rel}:{row} the handler body is not `pass`"
        checked += 1
    assert checked == 237


def test_probe_is_live():
    """The isolated run reports a silent broad catch and a bare one, and not a handler that does something."""
    nl = chr(10)
    broad = nl.join(("try:", "    x()", "except Exception:", "    pass", ""))
    assert [d["code"] for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=broad)] == ["S110"]
    bare = nl.join(("try:", "    x()", "except:", "    pass", ""))
    assert [d["code"] for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=bare)] == ["S110"]
    acts = nl.join(("try:", "    x()", "except Exception:", "    y = 1", ""))
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=acts) == []
