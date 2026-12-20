"""S144-P-860 - ruff D102 (a public method with no docstring) is pinned as an exact production census.

Measured 2026-11-13 with ``ruff --isolated --target-version py39 --select D102`` over every tracked ``.py`` that is
not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite:
540 findings in 168 files (one rule, so one row per file). ``ruff.toml`` selects only E, F, I, UP, B and BLE, so no
pydocstyle rule runs for D102; its siblings D101 (S144-P-785), D103 (S144-P-856), D105 (S144-P-651), D107 (S144-P-804)
and D212 (S144-P-842) each have a census or a zero pin, D102 had none. It is a stable rule on the pinned ruff
(``--preview`` reports the same 540).

What the sites are, so a reader does not have to re-derive them:

- Ruff anchors one finding on the name token of the ``def`` (all 540: the span is exactly the method name).
- Every one is a method directly in a class body (a module-level function is D103). 9 are async, 95 are decorated:
  72 of those are ``@property`` or its ``setter`` / ``getter`` / ``deleter``, 23 are ``@staticmethod`` or
  ``@classmethod``. 494 carry a return annotation (the signature already says what they return), none holds a
  ``yield``, and 2 are ``__call__`` (``core/vod_retention.py``, ``tools/inbox_responder_runner.py``).
- By top-level directory: core 159, agents 122, ops 81, tft 60, tools 60, lib 22, lcu 16, app 8, modules 3, coaches 2,
  mc 2, modes 2, scripts 2, docs 1.
- Seven frozen files carry rows (``app/__init__.py`` 8, ``core/game_snapshot.py`` 5, ``core/log_setup.py`` 1,
  ``core/moon_proxy.py`` 2, ``lcu/lcu_client.py`` 11, ``ops/rc_dev_runtime.py`` 2, ``ops/rc_supervisor.py`` 10):
  counted, never edited. No cross-repo byte-pinned file carries a row. Four packaging-owned ``ops/launcher`` files
  carry 35 sites: counted only.

The sites are counted, not documented, on purpose: a docstring written to silence the rule restates the method name,
and a wrong docstring is worse than none. A NEW finding is a new undocumented public method: document it, or add a
row here on purpose.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_is_a_method_name_token`` re-reads every finding against the parsed source (the span is exactly
  one method name on its ``def`` line) and pins the async, decorated, property, static / class, dunder, yield and
  return-annotation splits, so a site cannot change shape under a count that happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``).

Re-pinned at the s180 repo landing to the merged tree: 538 findings in 168 files (counts quoted above are the original measurement; the pinned constants below are authoritative).
"""
from __future__ import annotations

import ast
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

_RULE = "D102"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    'agents/agent0_gatekeeper/evaluator.py': 1,
    'agents/agent1_lead/scheduler.py': 7,
    'agents/agent2_backend/file_ingest.py': 2,
    'agents/agent2_backend/pipeline/orchestrator.py': 2,
    'agents/agent2_backend/ws_server.py': 5,
    'agents/agent4_coach_mentor/analyzer.py': 1,
    'agents/agent7_context/input_parser.py': 1,
    'agents/agent7_context/ui_feedback.py': 1,
    'agents/agent7_context/warm_session.py': 2,
    'agents/daemon_slayer/abilities.py': 3,
    'agents/daemon_slayer/ability_dps.py': 3,
    'agents/daemon_slayer/ability_hps.py': 3,
    'agents/daemon_slayer/allyamp.py': 2,
    'agents/daemon_slayer/antitank.py': 2,
    'agents/daemon_slayer/augments.py': 2,
    'agents/daemon_slayer/beam.py': 3,
    'agents/daemon_slayer/burst.py': 6,
    'agents/daemon_slayer/cc_output.py': 2,
    'agents/daemon_slayer/data_loader.py': 4,
    'agents/daemon_slayer/dps.py': 3,
    'agents/daemon_slayer/dps_sweep.py': 3,
    'agents/daemon_slayer/ehp.py': 5,
    'agents/daemon_slayer/engine.py': 3,
    'agents/daemon_slayer/extendedduel.py': 2,
    'agents/daemon_slayer/fight_report.py': 1,
    'agents/daemon_slayer/focus_board.py': 2,
    'agents/daemon_slayer/hps.py': 10,
    'agents/daemon_slayer/hybrid.py': 5,
    'agents/daemon_slayer/matchup.py': 1,
    'agents/daemon_slayer/mobility.py': 2,
    'agents/daemon_slayer/modifier_blocks.py': 1,
    'agents/daemon_slayer/objdamage.py': 2,
    'agents/daemon_slayer/onhit_dps.py': 5,
    'agents/daemon_slayer/rank.py': 3,
    'agents/daemon_slayer/scaling.py': 2,
    'agents/daemon_slayer/self_shred.py': 1,
    'agents/daemon_slayer/server.py': 3,
    'agents/daemon_slayer/spike_markers.py': 2,
    'agents/daemon_slayer/sustain.py': 2,
    'agents/daemon_slayer/threatrange.py': 2,
    'agents/daemon_slayer/waveclear.py': 2,
    'agents/daemon_slayer/zonecontrol.py': 2,
    'agents/supervisor.py': 6,
    'app/__init__.py': 8,
    'coaches/arena_coach.py': 1,
    'coaches/brawl_coach.py': 1,
    'core/archetype_mismatch.py': 1,
    'core/augment_external_source.py': 8,
    'core/augment_recommender.py': 3,
    'core/base_worker.py': 1,
    'core/build_order.py': 2,
    'core/build_planner/planner.py': 2,
    'core/build_planner/relax.py': 1,
    'core/build_planner/replan.py': 7,
    'core/build_planner/scoring.py': 1,
    'core/coach_choices.py': 1,
    'core/cost_tracker.py': 6,
    'core/daemon_slayer_client.py': 9,
    'core/damage_mix.py': 1,
    'core/data_retention.py': 3,
    'core/death_recap.py': 1,
    'core/decision_detector.py': 4,
    'core/disk_guard.py': 6,
    'core/draft_elo.py': 1,
    'core/edge_watcher.py': 1,
    'core/failed_load_gate.py': 1,
    'core/game_snapshot.py': 5,
    'core/highlight_reel.py': 1,
    'core/hot_reload.py': 3,
    'core/http_head_deadline.py': 3,
    'core/http_host_gate.py': 4,
    'core/lcu_events.py': 4,
    'core/lcu_pool.py': 2,
    'core/live_event_hub.py': 6,
    'core/live_item_tape.py': 10,
    'core/live_session_recorder.py': 2,
    'core/log_rotation.py': 2,
    'core/log_scrub.py': 1,
    'core/log_setup.py': 1,
    'core/match_metrics.py': 1,
    'core/moon_proxy.py': 2,
    'core/obs_publisher.py': 1,
    'core/obs_recorder.py': 9,
    'core/operator_notify.py': 2,
    'core/post_game_score.py': 3,
    'core/prom_metrics.py': 6,
    'core/recycle_bin.py': 6,
    'core/replay_camera.py': 1,
    'core/replay_roster.py': 2,
    'core/replay_seek.py': 1,
    'core/riot_api.py': 2,
    'core/riot_api_cache.py': 4,
    'core/self_cast_log.py': 2,
    'core/tft_stage_gate.py': 5,
    'core/vision_tracker.py': 2,
    'core/vod_alignment.py': 1,
    'core/vod_retention.py': 3,
    'docs/_rescore/tally.py': 1,
    'lcu/draft_log.py': 2,
    'lcu/lcu_client.py': 11,
    'lcu/lcu_rune_writer.py': 2,
    'lcu/lockfile_notice.py': 1,
    'lib/ddragon/fetch.py': 7,
    'lib/game_data/replay.py': 1,
    'lib/http/client.py': 6,
    'lib/icons/downloader.py': 5,
    'lib/scrapers/site_b.py': 1,
    'lib/scrapers/site_d.py': 1,
    'lib/wiki_consent.py': 1,
    'mc/handler.py': 2,
    'modes/shared_vision.py': 2,
    'modules/cache_engine.py': 3,
    'ops/audit/ds_perm_swarm/win_anchor.py': 1,
    'ops/audit/item_pen_drift_check.py': 1,
    'ops/audit/item_prose_drift_check.py': 2,
    'ops/launcher/first_run.py': 3,
    'ops/launcher/service_host.py': 12,
    'ops/launcher/update_cycle.py': 3,
    'ops/launcher/updater.py': 17,
    'ops/loop/adjudicator.py': 5,
    'ops/loop/executor.py': 3,
    'ops/loop/lane_progress.py': 5,
    'ops/loop/proc_tree.py': 1,
    'ops/loop/repo_review.py': 4,
    'ops/migrate/e_move_helpers.py': 5,
    'ops/rc_dev_runtime.py': 2,
    'ops/rc_self_monitor.py': 7,
    'ops/rc_supervisor.py': 10,
    'scripts/discover_champion_codes.py': 1,
    'tft/assets/icon_cache.py': 7,
    'tft/cv/layout.py': 1,
    'tft/cv/ocr_fields.py': 7,
    'tft/cv/profile.py': 4,
    'tft/engine/comps.py': 6,
    'tft/rounds/store.py': 4,
    'tft/sources/eog_file.py': 3,
    'tft/sources/tft_log.py': 1,
    'tft/tft_coach_engine.py': 2,
    'tft/tft_live_analysis.py': 5,
    'tft/tft_ocr_reader.py': 1,
    'tft/tft_prompt.py': 1,
    'tft/tft_scouting.py': 9,
    'tft/tft_state_reader.py': 5,
    'tft/tft_vision_reader.py': 2,
    'tools/aram_raw_replay.py': 2,
    'tools/build_python_embed.py': 3,
    'tools/champion_loadout_cleanup_pollution_item213.py': 2,
    'tools/champion_loadout_sweep_item_s8.py': 2,
    'tools/ddragon_mirror_refresh.py': 1,
    'tools/ds_feed_watch.py': 2,
    'tools/ds_keepalive.py': 2,
    'tools/gated_lx06_events_check.py': 1,
    'tools/hotkey_listener.py': 3,
    'tools/ignored_prune_manifest.py': 1,
    'tools/inbox_responder_procs.py': 2,
    'tools/inbox_responder_runner.py': 5,
    'tools/landing_sampler.py': 2,
    'tools/lcu_push_watcher.py': 5,
    'tools/outbound_reciprocity_check.py': 7,
    'tools/perseus_sync.py': 4,
    'tools/phase_watcher.py': 2,
    'tools/replay_matchup_validate.py': 3,
    'tools/replay_pickban_validate.py': 3,
    'tools/replay_session.py': 3,
    'tools/rofl_archiver.py': 3,
    'tools/sibling_name_sweep.py': 1,
}

# s201 landing merge: re-measured on the merged tree of the seven s144 lanes
_TOTAL = 534
_FILES = 166
_TOP_DIRS = {
    'agents': 122,
    'app': 8,
    'coaches': 2,
    'core': 157,
    'docs': 1,
    'lcu': 16,
    'lib': 22,
    'mc': 2,
    'modes': 2,
    'modules': 3,
    'ops': 81,
    'scripts': 1,
    'tft': 58,
    'tools': 59,
}
_SPLITS = {
    "name_token": 534, "method": 534, "async": 9, "decorated": 92, "property": 71, "static_or_class": 21,
    "dunder": 2, "yield": 0, "annotated_return": 489,
}

# The frozen files (counted, never edited), the cross-repo byte-pinned files (none carries a row) and the launcher.
_FROZEN_ROWS = {
    "app/__init__.py": 8, "core/game_snapshot.py": 5, "core/log_setup.py": 1, "core/moon_proxy.py": 2,
    "lcu/lcu_client.py": 11, "ops/rc_dev_runtime.py": 2, "ops/rc_supervisor.py": 10,
}
_FROZEN = {
    "main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
    "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/__init__.py", "app/_loop.py", "app/_health_monitor.py",
    "app/_remediation.py", "app/_state_authority.py", "app/_overlay_manager.py", "app/_game_lifecycle.py",
}
_BYTE_PINNED = {"ops/loop/slots.py", "ops/loop/winmutex.py"}
_LAUNCHER_ROWS = {
    "ops/launcher/first_run.py": 3, "ops/launcher/service_host.py": 12, "ops/launcher/update_cycle.py": 3,
    "ops/launcher/updater.py": 17,
}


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


def _prod_diagnostics() -> list[tuple[str, dict]]:
    """(file, raw ruff diagnostic) of every production finding, sorted by file and position."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d))
    return sorted(out, key=lambda t: (t[0], t[1]["location"]["row"], t[1]["location"]["column"]))


def _top_dir(rel: str) -> str:
    return rel.split("/", maxsplit=1)[0] if "/" in rel else "<root>"


def _defs_by_row(tree: ast.Module) -> dict[int, list[ast.FunctionDef | ast.AsyncFunctionDef]]:
    """Every function definition in the file, keyed by the row of its ``def`` keyword."""
    out: dict[int, list[ast.FunctionDef | ast.AsyncFunctionDef]] = {}
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out.setdefault(n.lineno, []).append(n)
    return out


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _ in _prod_diagnostics())
    assert dict(actual) == _CENSUS, (
        "production census of undocumented public methods moved: a new finding is a new public method with no "
        "docstring (document it, or add a row here on purpose); a missing one means the row is stale. "
        f"actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals_and_directory_split():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == _TOTAL
    assert len(_CENSUS) == _FILES
    assert not [rel for rel in _CENSUS if rel.startswith("ops/fleet_kit/")], "the vendored kit carries a row"
    assert all(n >= 1 for n in _CENSUS.values())
    by_dir: Counter = Counter()
    for rel, n in _CENSUS.items():
        by_dir[_top_dir(rel)] += n
    assert dict(by_dir) == _TOP_DIRS


def test_frozen_launcher_and_byte_pinned_rows():
    """Frozen and launcher rows are counted by name and never edited; the byte-pinned pair carries none."""
    assert {rel: n for rel, n in _CENSUS.items() if rel in _FROZEN} == _FROZEN_ROWS
    assert not [rel for rel in _CENSUS if rel in _BYTE_PINNED], "a cross-repo byte-pinned file carries a row"
    assert {rel: n for rel, n in _CENSUS.items() if rel.startswith("ops/launcher/")} == _LAUNCHER_ROWS


def test_every_site_is_a_method_name_token():
    """Each finding is exactly the name token of one method ``def``; the shape splits are exact."""
    trees: dict[str, tuple[dict, list[str]]] = {}
    parents: dict[int, ast.AST] = {}
    splits: Counter = Counter()
    total = 0
    for rel, d in _prod_diagnostics():
        total += 1
        start, end = d["location"], d["end_location"]
        if rel not in trees:
            text = (REPO_ROOT / rel).read_text(encoding="utf-8")
            tree = ast.parse(text)
            for parent in ast.walk(tree):
                for child in ast.iter_child_nodes(parent):
                    parents[id(child)] = parent
            trees[rel] = (_defs_by_row(tree), text.splitlines())
        defs, lines = trees[rel]
        hits = defs.get(start["row"], [])
        assert len(hits) == 1, f"{rel}:{start['row']}: expected exactly one function definition, got {len(hits)}"
        fn = hits[0]
        assert start["row"] == end["row"], f"{rel}:{start['row']} the finding spans more than one line"
        token = lines[start["row"] - 1][start["column"] - 1:end["column"] - 1]
        assert token == fn.name, f"{rel}:{start['row']} the finding spans {token!r}, not the name {fn.name!r}"
        decorators = fn.decorator_list
        splits["name_token"] += 1
        splits["method"] += isinstance(parents[id(fn)], ast.ClassDef)
        splits["async"] += isinstance(fn, ast.AsyncFunctionDef)
        splits["decorated"] += bool(decorators)
        splits["property"] += any(
            (isinstance(dec, ast.Name) and dec.id == "property")
            or (isinstance(dec, ast.Attribute) and dec.attr in ("setter", "getter", "deleter"))
            for dec in decorators
        )
        splits["static_or_class"] += any(
            isinstance(dec, ast.Name) and dec.id in ("staticmethod", "classmethod") for dec in decorators
        )
        splits["dunder"] += fn.name.startswith("__")
        splits["yield"] += any(isinstance(n, (ast.Yield, ast.YieldFrom)) for n in ast.walk(fn))
        splits["annotated_return"] += fn.returns is not None
    assert total == _TOTAL
    assert {k: splits.get(k, 0) for k in _SPLITS} == _SPLITS


def test_the_d102_rule_stays_unselected():
    """Pinned as a census BECAUSE ruff.toml never selects it; if it is selected, ruff itself enforces the rule."""
    cfg = tomllib.loads((REPO_ROOT / "ruff.toml").read_text(encoding="utf-8"))
    selected = cfg["lint"]["select"]
    assert not [s for s in selected if s in ("ALL", "D") or s.startswith("D1")], (
        "D102 is selected: retire this census for the rule gate"
    )


def test_census_files_report_the_same_total_directly():
    """A run over just the census files (no walk, no filter) reports the pinned total."""
    found = _ruff(sorted(_CENSUS))
    assert len(found) == _TOTAL


def test_probe_flags_undocumented_public_methods_but_not_the_near_misses():
    """Positive control: the rule sees a public method with no docstring, and not the near misses."""
    src = (
        "class C:\n"
        "    def undocumented(self):\n"  # D102
        "        return 1\n"
        "    def documented(self):\n"  # clean: has a docstring
        '        """Say what it does."""\n'
        "        return 2\n"
        "    def _private(self):\n"  # clean: private
        "        return 3\n"
        "    def __init__(self):\n"  # clean for D102 (an __init__ is D107)
        "        pass\n"
        "    async def undocumented_async(self):\n"  # D102
        "        return 4\n"
        "def free():\n"  # clean for D102 (a function is D103)
        "    return 5\n"
    )
    found = _ruff(["--stdin-filename", "probe.py", "-"], stdin=src)
    assert sorted(d["location"]["row"] for d in found) == [2, 11]
