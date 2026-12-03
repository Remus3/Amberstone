"""S144-P-804 - ruff D107 (an undocumented public ``__init__``) is pinned as an exact production census.

Measured 2026-11-12 with ``ruff --isolated --target-version py39 --select D107`` over every tracked ``.py`` that is not
test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 171 findings in
122 files (re-pinned at the s180 repo landing), and the rule had no ratchet. Ruff anchors a finding on the ``__init__`` name (column 9 on every one, after the indented ``def``).
All 171 are a plain ``def __init__`` that is a direct member of a top-level, public class (none in a private or nested
class, none async): 142 take arguments beyond ``self`` and 29 take none; 134 of the classes carry a class docstring that
already describes construction and 37 carry none. 26 sit in 20 files under ``tools/``; 13 sit in seven reserved files
(``app/__init__.py``, ``core/game_snapshot.py``, ``core/log_setup.py``, ``core/moon_proxy.py``, ``lcu/lcu_client.py``,
``ops/rc_dev_runtime.py``, ``ops/rc_supervisor.py``). The sites are counted, not rewritten: a one-line "Initialise the
object" docstring on 171 constructors adds no information, and a frozen file takes no drive-by edit.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row. A NEW undocumented public ``__init__`` is a new finding:
  document it, or add a row here on purpose.
- ``test_every_site_is_a_public_class_init`` reads each finding's ``def`` by position, requires it to be a docstring-less
  ``__init__`` directly inside a top-level public class and pins the argument and class-docstring splits, so a site
  cannot change kind under a count that happens to stay level.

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

_RULES = "D107"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")
_RESERVED = frozenset({
    "app/__init__.py",
    "core/game_snapshot.py",
    "core/log_setup.py",
    "core/moon_proxy.py",
    "lcu/lcu_client.py",
    "ops/rc_dev_runtime.py",
    "ops/rc_supervisor.py",
})

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/agent0_gatekeeper/evaluator.py": 1,
    "agents/agent1_lead/scheduler.py": 1,
    "agents/agent2_backend/db_migrate_kda.py": 1,
    "agents/agent2_backend/pipeline/orchestrator.py": 1,
    "agents/agent2_backend/ws_server.py": 1,
    "agents/agent4_coach_mentor/analyzer.py": 1,
    "agents/agent7_context/input_parser.py": 1,
    "agents/agent7_context/ui_feedback.py": 1,
    "agents/agent7_context/warm_session.py": 1,
    "agents/supervisor.py": 1,
    "app/__init__.py": 1,
    "coaches/arena_coach.py": 1,
    "coaches/brawl_coach.py": 1,
    "coaches/sr_user_builds.py": 1,
    "coaches/tft_coach.py": 1,
    "core/base_worker.py": 1,
    "core/build_planner/replan.py": 2,
    "core/cost_tracker.py": 1,
    "core/daemon_slayer_client.py": 1,
    "core/death_recap.py": 1,
    "core/decision_detector.py": 2,
    "core/disk_guard.py": 2,
    "core/edge_watcher.py": 1,
    "core/failed_load_gate.py": 1,
    "core/game_snapshot.py": 5,
    "core/hot_reload.py": 2,
    "core/lcu_events.py": 2,
    "core/lcu_pool.py": 2,
    "core/live_event_hub.py": 2,
    "core/live_item_tape.py": 2,
    "core/live_session_recorder.py": 1,
    "core/log_rotation.py": 1,
    "core/log_setup.py": 1,
    "core/match_db.py": 1,
    "core/match_metrics.py": 1,
    "core/metric_streamer.py": 1,
    "core/metrics_cache.py": 2,
    "core/minimap_presence.py": 1,
    "core/moon_proxy.py": 1,
    "core/obs_publisher.py": 1,
    "core/obs_recorder.py": 1,
    "core/operator_notify.py": 3,
    "core/operator_push.py": 1,
    "core/prom_metrics.py": 3,
    "core/provider_cascade.py": 2,
    "core/replay_camera.py": 1,
    "core/replay_seek.py": 1,
    "core/resource_manager.py": 1,
    "core/riot_api.py": 2,
    "core/riot_api_cache.py": 1,
    "core/self_cast_log.py": 1,
    "core/sgp_client.py": 1,
    "core/sr_aram_worker.py": 2,
    "core/tft_stage_gate.py": 1,
    "core/tft_worker.py": 2,
    "core/vision_tracker.py": 1,
    "core/vod_alignment.py": 1,
    "core/vod_retention.py": 1,
    "docs/_rescore/tally.py": 1,
    "docs/_rsc_score/tally_ab.py": 1,
    "game_reader/__init__.py": 1,
    "lcu/draft_log.py": 1,
    "lcu/lcu_client.py": 1,
    "lcu/lcu_postgame_collector.py": 1,
    "lcu/lcu_rune_writer.py": 1,
    "lcu/lockfile_notice.py": 1,
    "lib/ddragon/fetch.py": 1,
    "lib/game_data/replay.py": 1,
    "lib/http/client.py": 2,
    "lib/icons/downloader.py": 1,
    "modes/shared_vision.py": 1,
    "modules/cache_engine.py": 1,
    "ops/audit/p6g4_regen.py": 1,
    "ops/launcher/first_run.py": 2,
    "ops/launcher/service_host.py": 6,
    "ops/launcher/updater.py": 3,
    "ops/loop/adjudicator.py": 2,
    "ops/loop/executor.py": 2,
    "ops/loop/fleet_route.py": 1,
    "ops/loop/headless_env.py": 1,
    "ops/loop/lane_progress.py": 1,
    "ops/loop/proc_tree.py": 1,
    "ops/loop/repo_review.py": 2,
    "ops/migrate/e_move_helpers.py": 1,
    "ops/rc_dev_runtime.py": 1,
    "ops/rc_incident_log.py": 1,
    "ops/rc_self_monitor.py": 2,
    "ops/rc_state_validator.py": 1,
    "ops/rc_supervisor.py": 3,
    "scripts/discover_champion_codes.py": 1,
    "scripts/rewind_catchup.py": 2,
    "tft/assets/icon_cache.py": 2,
    "tft/cv/ocr_fields.py": 1,
    "tft/rounds/store.py": 2,
    "tft/sources/eog_file.py": 1,
    "tft/sources/tft_log.py": 2,
    "tft/tft_coach_engine.py": 1,
    "tft/tft_live_analysis.py": 1,
    "tft/tft_ocr_reader.py": 1,
    "tft/tft_scouting.py": 3,
    "tft/tft_state_reader.py": 2,
    "tft/tft_vision_reader.py": 1,
    "tools/champion_loadout_cleanup_pollution_item213.py": 1,
    "tools/champion_loadout_sweep_item_s8.py": 1,
    "tools/daemon_slayer_wiki_stats_extract.py": 1,
    "tools/ds_keepalive.py": 1,
    "tools/gated_lx06_events_check.py": 1,
    "tools/hotkey_listener.py": 2,
    "tools/inbox_responder_export.py": 1,
    "tools/inbox_responder_procs.py": 1,
    "tools/inbox_responder_runner.py": 2,
    "tools/landing_sampler.py": 2,
    "tools/lcu_push_watcher.py": 3,
    "tools/perseus_sync.py": 1,
    "tools/phase_watcher.py": 1,
    "tools/precommit_gate.py": 2,
    "tools/rc_facts.py": 1,
    "tools/replay_session.py": 1,
    "tools/rewrite_sha_citations.py": 1,
    "tools/rofl_archiver.py": 1,
    "tools/screen_agent.py": 1,
    "tools/shadow_archive_split.py": 1,
}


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


def _prod_findings() -> list[tuple[str, int]]:
    """(file, 1-based row) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"]))
    return sorted(out)


def _site(rel: str, row: int) -> tuple[ast.AST, ast.AST]:
    """The ``__init__`` def at a finding row and its parent node."""
    tree = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))
    parent = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parent[child] = node
    found = [n for n in ast.walk(tree)
             if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == "__init__" and n.lineno == row]
    assert len(found) == 1, f"{rel}:{row} expected exactly one __init__ def at the finding, got {len(found)}"
    cls = parent[found[0]]
    assert isinstance(parent.get(cls), ast.Module), f"{rel}:{row} the owning class is not top-level"
    return found[0], cls


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production D107 census moved: a new undocumented public __init__ is a real finding (document it, or add a "
        f"row here on purpose), a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == 171
    assert len(_CENSUS) == 122
    assert max(_CENSUS.values()) == 6
    assert _CENSUS["ops/launcher/service_host.py"] == 6
    tools = {rel: n for rel, n in _CENSUS.items() if rel.startswith("tools/")}
    assert (len(tools), sum(tools.values())) == (20, 26)
    assert sum(n for rel, n in _CENSUS.items() if rel in _RESERVED) == 13


def test_every_site_is_a_public_class_init():
    """Each finding is a docstring-less sync __init__ in a top-level public class; the splits are exact."""
    arguments: Counter = Counter()
    class_doc: Counter = Counter()
    checked = 0
    for rel, row in _prod_findings():
        func, par = _site(rel, row)
        assert isinstance(func, ast.FunctionDef), f"{rel}:{row} is an async def"
        assert ast.get_docstring(func) is None, f"{rel}:{row} already has a docstring"
        assert isinstance(par, ast.ClassDef), f"{rel}:{row} is not a direct class member"
        assert not par.name.startswith("_"), f"{rel}:{row} sits in the private class {par.name}"
        a = func.args
        extra = len(a.posonlyargs) + len(a.args) - 1 + len(a.kwonlyargs) + bool(a.vararg) + bool(a.kwarg)
        arguments["with_args" if extra else "self_only"] += 1
        class_doc["documented" if ast.get_docstring(par) else "undocumented"] += 1
        checked += 1
    assert checked == 171
    assert dict(arguments) == {"with_args": 142, "self_only": 29}, f"the argument split moved: {dict(arguments)}"
    assert dict(class_doc) == {"documented": 134, "undocumented": 37}, f"the class split moved: {dict(class_doc)}"


def test_probe_is_live():
    """The isolated run reports a docstring-less public __init__, not a documented one or a private class."""
    nl = chr(10)
    bare = nl.join(("class Widget:", "    def __init__(self):", "        self.x = 1", ""))
    assert [d["code"] for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=bare)] == ["D107"]
    documented = nl.join(("class Widget:", "    def __init__(self):", '        """Build it."""', "        self.x = 1", ""))
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=documented) == []
    private = nl.join(("class _Widget:", "    def __init__(self):", "        self.x = 1", ""))
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=private) == []
