"""S144-P-765 - ruff SIM105 (try / except / pass that contextlib.suppress would say) is pinned as an exact production census.

Measured 2026-11-11 with ``ruff --isolated --target-version py39 --select SIM105`` over every tracked ``.py`` that is not
test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 255 sites in
155 files, and the rule had no ratchet (S110, the silent broad catch, was pinned by S144-P-764 and S112 by S144-P-759;
the two overlap on the ``except Exception: pass`` sites, SIM105 also reaches the narrow ones). Every site is the same
shape: a ``try`` with ONE handler whose whole body is ``pass``, no ``else`` and no ``finally`` (measured: 255 of 255).
The handler types are 110 ``Exception``, 70 ``OSError``, 30 tuples, 18 ``sqlite3.Error`` and a tail of single narrow
types; none is a bare ``except:`` or a ``BaseException``. Rewriting 255 sites to ``with contextlib.suppress(...)`` is a
style pass that touches frozen modules (``app/``, ``core/log_setup.py``, ``lcu/lcu_client.py``, ``ops/rc_dev_runtime.py``,
``ops/rc_supervisor.py``) for no behaviour, so the sites are counted, not rewritten.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row. A NEW try / pass in production code is a new finding: say it
  with ``contextlib.suppress``, log it, or add a row here on purpose.
- ``test_every_site_is_a_single_pass_handler`` reads each finding's ``try`` node and pins the shape, and refuses a bare
  ``except:`` or a ``BaseException`` swallow (which would also eat KeyboardInterrupt and SystemExit), so neither can hide
  in a count that happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``).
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

_RULE = "SIM105"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/_supervisor_common.py": 1,
    "agents/agent2_backend/file_ingest.py": 2,
    "agents/agent2_backend/ws_server.py": 1,
    "agents/agent4_coach_mentor/analyzer.py": 1,
    "agents/daemon_slayer/server.py": 3,
    "app/__init__.py": 1,
    "app/_game_lifecycle.py": 8,
    "app/_loop.py": 1,
    "coaches/aram_coach.py": 5,
    "coaches/champ_pool_recommender.py": 1,
    "coaches/experimental_builder.py": 1,
    "coaches/loadout_resolver.py": 1,
    "core/aram_item_interaction_context.py": 1,
    "core/augment_recommender.py": 2,
    "core/build_planner/replan.py": 2,
    "core/damage_mix.py": 1,
    "core/decision_detector.py": 1,
    "core/disk_guard.py": 1,
    "core/draft_score.py": 1,
    "core/duration_winrate.py": 1,
    "core/feature_policy.py": 2,
    "core/highlight_reel.py": 3,
    "core/hot_reload.py": 3,
    "core/hotkeys.py": 1,
    "core/http_head_deadline.py": 1,
    "core/http_host_gate.py": 2,
    "core/lcu_events.py": 1,
    "core/lcu_pool.py": 1,
    "core/live_session_recorder.py": 3,
    "core/liveclient_cache.py": 2,
    "core/log_retention.py": 1,
    "core/log_rotation.py": 2,
    "core/log_setup.py": 3,
    "core/metrics_cache.py": 1,
    "core/obs_publisher.py": 3,
    "core/obs_recorder.py": 6,
    "core/op_score_curve.py": 1,
    "core/operator_push.py": 1,
    "core/patch_impact.py": 1,
    "core/perf_curve.py": 1,
    "core/player_gpi.py": 2,
    "core/playstyle_labels.py": 1,
    "core/polled_json.py": 1,
    "core/port_handoff.py": 1,
    "core/precomputed_laning_coach.py": 1,
    "core/replay_history.py": 3,
    "core/riot_api_cache.py": 3,
    "core/session_hygiene.py": 1,
    "core/snowball_elasticity.py": 1,
    "core/sr_aram_worker.py": 2,
    "core/tft_worker.py": 2,
    "core/vision_profiles.py": 1,
    "core/vision_tracker.py": 1,
    "dashboard/_context.py": 1,
    "dashboard/_handler.py": 3,
    "dashboard/_screen_read.py": 1,
    "dashboard/_vision_watchdog.py": 1,
    "dashboard/routes_bench_rank_tier.py": 1,
    "dashboard/routes_bench_role_bracket.py": 1,
    "dashboard/routes_build_plan.py": 1,
    "dashboard/routes_cc_blended_ehp_threat.py": 1,
    "dashboard/routes_cc_conditional_pressure.py": 1,
    "dashboard/routes_cc_pairing.py": 1,
    "dashboard/routes_champ_benchmarks.py": 1,
    "dashboard/routes_damage_mix.py": 1,
    "dashboard/routes_draft_elo.py": 2,
    "dashboard/routes_ds_combo.py": 1,
    "dashboard/routes_ds_knobs.py": 1,
    "dashboard/routes_ds_matchup.py": 1,
    "dashboard/routes_ds_profile.py": 1,
    "dashboard/routes_ds_relscore.py": 1,
    "dashboard/routes_ds_skill_order.py": 1,
    "dashboard/routes_ds_statcheck.py": 2,
    "dashboard/routes_ds_sweep.py": 1,
    "dashboard/routes_duo_synergy.py": 1,
    "dashboard/routes_duration_winrate.py": 1,
    "dashboard/routes_events.py": 1,
    "dashboard/routes_loadout.py": 1,
    "dashboard/routes_loop_control.py": 2,
    "dashboard/routes_loop_monitor.py": 2,
    "dashboard/routes_loop_status.py": 1,
    "dashboard/routes_moon_sync.py": 1,
    "dashboard/routes_op_score.py": 1,
    "dashboard/routes_patch_impact.py": 1,
    "dashboard/routes_peel_priority.py": 1,
    "dashboard/routes_perf_curve.py": 1,
    "dashboard/routes_player_profile.py": 2,
    "dashboard/routes_playstyle_labels.py": 1,
    "dashboard/routes_post_game_rubric.py": 1,
    "dashboard/routes_recordings.py": 2,
    "dashboard/routes_scouting.py": 1,
    "dashboard/routes_snowball_elasticity.py": 1,
    "dashboard/routes_spike_curve.py": 1,
    "dashboard/routes_spike_markers.py": 1,
    "dashboard/routes_state.py": 5,
    "dashboard/routes_tft.py": 1,
    "dashboard/routes_ward_heat.py": 1,
    "dashboard/server.py": 1,
    "game_reader/poller.py": 1,
    "lcu/lcu_client.py": 1,
    "lcu/lcu_postgame_collector.py": 1,
    "lcu/lcu_rune_writer.py": 1,
    "lib/rewind_live_writer.py": 4,
    "mc/handler.py": 2,
    "ops/launcher/first_run.py": 3,
    "ops/launcher/service_host.py": 7,
    "ops/launcher/update_cycle.py": 1,
    "ops/launcher/updater.py": 2,
    "ops/loop/drain_waves_2_3.py": 1,
    "ops/loop/fleet_route.py": 1,
    "ops/loop/headless_env.py": 1,
    "ops/loop/inbox_tick.py": 2,
    "ops/loop/lane_launcher.py": 1,
    "ops/loop/loop_controller.py": 1,
    "ops/loop/queue_loop.py": 1,
    "ops/loop/repo_review.py": 1,
    "ops/loop/slots.py": 1,
    "ops/loop/winmutex.py": 2,
    "ops/rc_dev_runtime.py": 3,
    "ops/rc_self_monitor.py": 2,
    "ops/rc_supervisor.py": 11,
    "ops/rc_transactional_deploy.py": 4,
    "oss/win32_atomic_io/src/win32_atomic_io/_atomic.py": 1,
    "scripts/data_pipeline.py": 1,
    "scripts/db_size_monitor.py": 1,
    "tools/bytecode_hygiene.py": 1,
    "tools/caveman_default.py": 1,
    "tools/ci_watchdog.py": 1,
    "tools/daemon_slayer_extract.py": 1,
    "tools/ds_matchdb_mcp_server.py": 1,
    "tools/gated_b29_window_parity.py": 1,
    "tools/gated_bench_swap_probe.py": 1,
    "tools/gated_lx06_events_check.py": 1,
    "tools/gated_tls_2999_probe.py": 1,
    "tools/ignored_prune_manifest.py": 1,
    "tools/inbox_responder_procs.py": 4,
    "tools/lcu_agent.py": 2,
    "tools/lcu_push_watcher.py": 5,
    "tools/live_flip_watcher.py": 1,
    "tools/liveclient_relay.py": 2,
    "tools/moon_sync_poller.py": 2,
    "tools/phase_watcher.py": 3,
    "tools/precommit_gate.py": 2,
    "tools/progress_watch.py": 1,
    "tools/rc_facts.py": 1,
    "tools/rofl_dedupe.py": 1,
    "tools/run_packaged_smoke.py": 1,
    "tools/screen_agent.py": 1,
    "tools/session_checklist.py": 1,
    "tools/shadow_archive_split.py": 1,
    "tools/sibling_name_sweep.py": 1,
    "tools/stop_claim_gate.py": 2,
    "vision_server/_game_window.py": 2,
    "vision_server/_http.py": 1,
    "vision_server/_pool.py": 1,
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
    if rel.startswith("tests/") or "/tests/" in rel or rel.startswith(_OUT_OF_SCOPE):
        return False
    return True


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


def _try_at(rel: str, row: int, col: int) -> ast.Try:
    tree = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))
    found = [n for n in ast.walk(tree) if isinstance(n, ast.Try) and (n.lineno, n.col_offset) == (row, col)]
    assert len(found) == 1, f"{rel}:{row} expected exactly one try at the finding position, got {len(found)}"
    return found[0]


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production SIM105 census moved: a new try / pass is a real finding (use contextlib.suppress, log it, or "
        f"add a row here on purpose), a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == 255
    assert len(_CENSUS) == 155


def test_every_site_is_a_single_pass_handler():
    """Each finding is a try with one `pass`-only handler, no else / finally, and never a bare or BaseException catch."""
    checked = 0
    broad = 0
    for rel, row, col in _prod_findings():
        node = _try_at(rel, row, col)
        assert len(node.handlers) == 1, f"{rel}:{row} the try has {len(node.handlers)} handlers"
        assert not node.orelse and not node.finalbody, f"{rel}:{row} the try carries an else or finally"
        h = node.handlers[0]
        assert len(h.body) == 1 and isinstance(h.body[0], ast.Pass), f"{rel}:{row} the handler body is not `pass`"
        assert h.type is not None, f"{rel}:{row} a bare `except:` swallows KeyboardInterrupt / SystemExit"
        assert "BaseException" not in ast.unparse(h.type), f"{rel}:{row} a BaseException swallow"
        if isinstance(h.type, ast.Name) and h.type.id == "Exception":
            broad += 1
        checked += 1
    assert checked == 255
    assert broad == 110, f"the broad `except Exception: pass` share moved: {broad}"


def test_probe_is_live():
    """The isolated run reports a try / pass and not a handler that does something or a try with a finally."""
    nl = chr(10)
    silent = nl.join(("try:", "    x()", "except OSError:", "    pass", ""))
    assert [d["code"] for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=silent)] == ["SIM105"]
    acts = nl.join(("try:", "    x()", "except OSError:", "    y = 1", ""))
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=acts) == []
    cleanup = nl.join(("try:", "    x()", "except OSError:", "    pass", "finally:", "    z()", ""))
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=cleanup) == []
