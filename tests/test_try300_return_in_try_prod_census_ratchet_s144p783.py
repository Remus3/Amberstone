"""S144-P-783 - ruff TRY300 (a ``return`` that ends a ``try`` body, better placed in an ``else`` block) is pinned as an exact production census.

Measured 2026-11-12 with ``ruff --isolated --target-version py39 --select TRY300`` over every tracked ``.py`` that is
not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 198
sites in 136 files, and the rule had no ratchet. Every site is a ``return`` statement that is the LAST statement of a
multi-statement ``try`` body whose ``try`` has no ``else`` clause and at least one ``except`` handler; ruff's one advice
is "Consider moving this statement to an `else` block". The shapes:

- 185 return a value and 13 are a bare ``return``.
- 193 have no ``finally`` and 5 have one.
- 180 ``try`` statements have one handler, 17 have two and 1 has three.

A 136-file pass would touch 15 sites in frozen files (``core/game_snapshot.py``, ``core/moon_proxy.py``,
``lcu/lcu_client.py``, ``ops/rc_dev_runtime.py``, ``ops/rc_supervisor.py``), 6 in the packaged-app launcher
(``ops/launcher/``) and 2 in the byte-pinned ``ops/loop/slots.py``, and moving a return into ``else`` changes which
handler can see an exception raised by the returned expression, so the sites are counted, not rewritten.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row. A NEW production try-body return is a new finding: move it to
  an ``else`` block, or add a row here on purpose.
- ``test_every_site_is_the_last_return_of_a_try_body_and_shape_split_holds`` reads the AST at each finding position and
  pins the shape and the three splits above, so a site cannot change kind under a count that happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``).

Re-pinned at the s180 repo landing to the merged tree: 198 findings in 136 files (counts quoted above are the original measurement; the pinned constants below are authoritative).

Re-pinned at the s197 true-audit landing to the merged tree: 195 findings in 135 files (counts quoted above are
earlier measurements; the pinned constants below are authoritative).

RM-2017 (s144 queue lane): 193 findings in 133 files - the two DS patch pointer reads in core/archetype_picks.py
and core/build_planner/kit_synergy.py no longer return inside the try body.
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

_RULE = "TRY300"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")
_MESSAGE = "Consider moving this statement to an `else` block"

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/_supervisor_common.py": 1,
    "agents/agent1_lead/scheduler.py": 1,
    "agents/agent2_backend/ws_server.py": 1,
    "agents/daemon_slayer/_rune_hsp_amp.py": 1,
    "agents/daemon_slayer/_rune_self_heal.py": 1,
    "agents/daemon_slayer/geometry.py": 3,
    "agents/daemon_slayer/missile.py": 3,
    "agents/supervisor.py": 2,
    "coach_integration/_coach.py": 1,
    "coaches/_base_coach.py": 1,
    "coaches/aram_coach.py": 1,
    "coaches/experimental_builder.py": 1,
    "coaches/loadout_resolver.py": 1,
    "coaches/voice_coach.py": 2,
    "core/aftergame_summary.py": 1,
    "core/anvil_shadow.py": 1,
    "core/aram_deterministic_coach.py": 1,
    "core/aram_fight_risk.py": 1,
    "core/aram_item_interaction_context.py": 1,
    "core/arena_coach_shadow.py": 1,
    "core/augment_shadow.py": 1,
    "core/build_planner/fed_threat.py": 2,
    "core/champ_select_shadow.py": 1,
    "core/champion_movespeed.py": 2,
    "core/daemon_slayer_client.py": 1,
    "core/death_recap.py": 2,
    "core/decision_detector.py": 1,
    "core/det_coach_shadow.py": 1,
    "core/district_fusion.py": 1,
    "core/ds_coach_shadow.py": 1,
    "core/feature_policy.py": 1,
    "core/game_snapshot.py": 4,
    "core/hz_choice_shadow.py": 1,
    "core/lcu_pool.py": 1,
    "core/live_benchmark_band_shadow.py": 1,
    "core/macro_decision_tree.py": 1,
    "core/macro_response.py": 1,
    "core/macro_response_shadow.py": 1,
    "core/minimap_blob_detect.py": 1,
    "core/minimap_districts.py": 3,
    "core/minimap_identity.py": 2,
    "core/minimap_presence.py": 1,
    "core/mode_capabilities.py": 1,
    "core/moon_proxy.py": 3,
    "core/next_buy_fallback.py": 3,
    "core/objective_playbook.py": 1,
    "core/objective_playbook_shadow.py": 1,
    "core/obs_frame_source.py": 1,
    "core/obs_publisher.py": 3,
    "core/opening_tendency.py": 1,
    "core/patch_impact.py": 1,
    "core/playstyle_labels.py": 1,
    "core/polled_json.py": 1,
    "core/port_handoff.py": 1,
    "core/precomputed_build_coach.py": 1,
    "core/precomputed_replay_narrative.py": 1,
    "core/replay_history.py": 1,
    "core/replay_narrative_shadow.py": 1,
    "core/screen_grab.py": 1,
    "core/session_hygiene.py": 1,
    "core/smoothed_rates_101qq.py": 1,
    "core/sr_aram_worker.py": 1,
    "core/tft_worker.py": 2,
    "core/vision_atlas_precompute.py": 2,
    "core/vision_fusion.py": 1,
    "core/vision_profiles.py": 2,
    "core/vision_region_atlas.py": 1,
    "core/vision_routing.py": 1,
    "core/vision_template_match.py": 3,
    "core/vision_tesseract.py": 1,
    "core/ward_producer.py": 1,
    "dashboard/_champ_select_deterministic.py": 1,
    "dashboard/_handler.py": 1,
    "dashboard/_lcu_inprocess.py": 1,
    "dashboard/_vision_watchdog.py": 3,
    "dashboard/builders_home.py": 1,
    "dashboard/builders_last_match.py": 1,
    "dashboard/routes_build_plan.py": 1,
    "dashboard/routes_draft_score.py": 2,
    "dashboard/routes_moon_sync.py": 1,
    "dashboard/routes_peel_priority.py": 1,
    "dashboard/routes_state.py": 1,
    "dashboard/routes_static.py": 1,
    "game_reader/snapshot_normalizer.py": 5,
    "lcu/lcu_client.py": 2,
    "lcu/lcu_rune_writer.py": 3,
    "lib/ingest_receipt.py": 1,
    "modes/shared_vision.py": 1,
    "ops/launcher/first_run.py": 1,
    "ops/launcher/service_host.py": 2,
    "ops/launcher/update_cycle.py": 2,
    "ops/launcher/updater.py": 1,
    "ops/loop/adjudicator.py": 1,
    "ops/loop/executor.py": 1,
    "ops/loop/fleet_route.py": 2,
    "ops/loop/interrupt.py": 1,
    "ops/loop/loop_controller.py": 1,
    "ops/loop/slots.py": 2,
    "ops/rc_dev_runtime.py": 1,
    "ops/rc_state_validator.py": 1,
    "ops/rc_supervisor.py": 5,
    "ops/rc_transactional_deploy.py": 3,
    "oss/win32_atomic_io/src/win32_atomic_io/_atomic.py": 1,
    "scripts/audit_ddragon_items.py": 1,
    "scripts/build_spell_cast_rates.py": 1,
    "scripts/data_pipeline.py": 1,
    "tft/rounds/store.py": 1,
    "tft/tft_final_board.py": 1,
    "tft/tft_ocr_reader.py": 2,
    "tft/tft_vision_reader.py": 1,
    "tools/ci_watchdog.py": 2,
    "tools/credential_history_scan.py": 1,
    "tools/gated_lx01_draft_check.py": 1,
    "tools/gated_y01_chain_report.py": 1,
    "tools/hotkey_listener.py": 1,
    "tools/inbox_responder_runner.py": 1,
    "tools/lcu_agent.py": 2,
    "tools/lcu_push_watcher.py": 1,
    "tools/logger_leak_census.py": 1,
    "tools/moon_sync_poller.py": 3,
    "tools/phase_watcher.py": 1,
    "tools/precommit_gate.py": 1,
    "tools/rc_facts.py": 3,
    "tools/repo_insights.py": 1,
    "tools/screen_agent.py": 1,
    "tools/slot_bucket_audit.py": 1,
    "tools/start_daemon_slayer.py": 1,
    "tools/start_ds_matchdb_mcp.py": 1,
    "tools/stop_claim_gate.py": 2,
    "tools/truth_gate.py": 1,
    "tools/upstream_drift_check.py": 5,
    "vision_server/_inference.py": 3,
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


def _try_return_at(tree: ast.Module, row: int, col: int) -> tuple[bool, bool, bool, int] | None:
    """(has a value, has a ``finally``, has an ``else``, handler count) when the ``return`` at (row, col) is the
    last statement of a multi-statement ``try`` body with handlers; None when it is anything else."""
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    hits = [n for n in ast.walk(tree) if isinstance(n, ast.Return) and n.lineno == row and n.col_offset == col]
    assert len(hits) == 1, f"no single return at {row}:{col}"
    ret = hits[0]
    parent = parents[ret]
    if not isinstance(parent, ast.Try) or parent.body[-1] is not ret or len(parent.body) < 2 or not parent.handlers:
        return None
    return ret.value is not None, bool(parent.finalbody), bool(parent.orelse), len(parent.handlers)


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _, _, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production TRY300 census moved: a new try-body return is a real finding "
        f"(move it to an else block, or add a row here on purpose), a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == 193
    assert len(_CENSUS) == 133


def test_every_site_is_the_last_return_of_a_try_body_and_shape_split_holds():
    """Each finding is the last statement of a multi-statement try body with handlers and no else; the splits hold."""
    trees: dict[str, ast.Module] = {}
    valued: Counter = Counter()
    finally_: Counter = Counter()
    handlers: Counter = Counter()
    for rel, row, col, message in _prod_findings():
        if rel not in trees:
            trees[rel] = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))
        shape = _try_return_at(trees[rel], row, col)
        assert shape is not None, f"{rel}:{row}:{col} is not the last return of a multi-statement try body"
        has_value, has_finally, has_else, n_handlers = shape
        assert not has_else, f"{rel}:{row}:{col} sits in a try that already has an else block"
        assert message == _MESSAGE, message
        valued[has_value] += 1
        finally_[has_finally] += 1
        handlers[n_handlers] += 1
    assert valued == {True: 180, False: 13}
    assert finally_ == {False: 187, True: 6}
    assert handlers == {1: 176, 2: 16, 3: 1}


def test_probe_is_live():
    """The isolated run reports a try-body return and nothing once it lives in the else block."""
    nl = chr(10)
    bad = nl.join((
        "def f(x):", "    try:", "        y = int(x)", "        return y", "    except ValueError:",
        "        return 0", "",
    ))
    assert [d["code"] for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=bad)] == ["TRY300"]
    good = nl.join((
        "def f(x):", "    try:", "        y = int(x)", "    except ValueError:", "        return 0", "    else:",
        "        return y", "",
    ))
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=good) == []
