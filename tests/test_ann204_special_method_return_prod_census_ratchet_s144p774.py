"""S144-P-774 - ruff ANN204 (a missing return annotation on a special method) is pinned as an exact production census.

Measured 2026-11-11 with ``ruff --isolated --target-version py39 --select ANN204`` over every tracked ``.py`` that is
not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 97 sites
in 57 files, and the rule had no ratchet (ANN205 / ANN206, the static and class method siblings, are pinned in
S144-P-760). Ruff anchors a finding on the method name. Every site is a plain ``def`` directly in a class body with no
return annotation: 78 ``__init__`` (41 with no annotated parameter, 37 with one to six annotated parameters: the rule
here does not use the mypy-init-return relaxation) and 19 other special methods (7 ``__getattr__``, 3 ``__call__``,
2 each of ``__post_init__``, ``__enter__`` and ``__exit__``, one each of ``__str__``, ``__iter__`` and ``__next__``).
Annotating them is a typing pass over 57 modules, not a defect, and several sit in frozen modules (``app/__init__.py``,
``core/log_setup.py``, ``core/moon_proxy.py``, ``lcu/lcu_client.py``), so the sites are counted, not annotated.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row. A NEW special method without a return annotation is a new
  finding: annotate it, or add a row here on purpose.
- ``test_every_site_is_a_class_level_special_method`` reads each finding's function node and pins the shape (a sync
  ``def`` directly under a class, a dunder name, no ``returns``) and the name split, so a site cannot change kind under a
  count that happens to stay level.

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

_RULE = "ANN204"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/agent2_backend/db_migrate_kda.py": 1,
    "agents/daemon_slayer/server.py": 1,
    "app/__init__.py": 1,
    "coach_integration/_coach.py": 1,
    "coach_integration/_sr_prompt.py": 1,
    "coaches/_base_coach.py": 1,
    "coaches/arena_coach.py": 1,
    "coaches/brawl_coach.py": 1,
    "coaches/sr_user_builds.py": 1,
    "coaches/tft_coach.py": 1,
    "core/build_planner/replan.py": 3,
    "core/death_recap.py": 1,
    "core/lcu_events.py": 1,
    "core/log_setup.py": 1,
    "core/minimap_presence.py": 1,
    "core/moon_proxy.py": 1,
    "core/operator_notify.py": 3,
    "core/operator_push.py": 1,
    "core/provider_cascade.py": 1,
    "core/replay_camera.py": 2,
    "core/replay_seek.py": 1,
    "core/vod_retention.py": 1,
    "dashboard/routes_draft_score.py": 2,
    "dashboard/routes_tft.py": 1,
    "docs/_rescore/tally.py": 2,
    "game_reader/__init__.py": 1,
    "lcu/lcu_client.py": 1,
    "lcu/lcu_postgame_collector.py": 1,
    "modes/shared_vision.py": 1,
    "modules/cache_engine.py": 1,
    "ops/loop/adjudicator.py": 2,
    "ops/loop/executor.py": 2,
    "ops/loop/fleet_route.py": 1,
    "ops/loop/headless_env.py": 1,
    "ops/loop/lane_progress.py": 2,
    "ops/loop/proc_tree.py": 1,
    "ops/loop/repo_review.py": 2,
    "ops/migrate/e_move_helpers.py": 1,
    "scripts/discover_champion_codes.py": 1,
    "scripts/rewind_catchup.py": 2,
    "tft/assets/icon_cache.py": 3,
    "tft/cv/ocr_fields.py": 1,
    "tft/rounds/store.py": 4,
    "tft/sources/eog_file.py": 3,
    "tft/sources/tft_log.py": 2,
    "tools/inbox_responder_runner.py": 1,
    "tools/laning_verdict_information_probe.py": 1,
    "tools/live_write_tracer.py": 7,
    "tools/logger_leak_census.py": 1,
    "tools/md_guard_selector.py": 1,
    "tools/phase_watcher.py": 1,
    "tools/precommit_gate.py": 2,
    "tools/rofl_archiver.py": 1,
    "tools/run_phase2_perf.py": 2,
    "tools/screen_agent.py": 1,
    "tools/stop_claim_gate.py": 12,
    "vision_server/_game_window.py": 2,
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


def _function_at(rel: str, row: int, col: int) -> tuple[ast.AST, ast.AST]:
    """The function node whose name sits at the finding position, and its parent node."""
    src = (REPO_ROOT / rel).read_text(encoding="utf-8")
    tree = ast.parse(src)
    parent = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    line = src.splitlines()[row - 1]
    found = [
        n for n in ast.walk(tree)
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.lineno == row and line[col:].startswith(n.name)
    ]
    assert len(found) == 1, f"{rel}:{row} expected exactly one function at the finding position, got {len(found)}"
    return found[0], parent[found[0]]


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production ANN204 census moved: a new special method with no return annotation is a real finding (annotate "
        f"it, or add a row here on purpose), a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == 97
    assert len(_CENSUS) == 57


def test_every_site_is_a_class_level_special_method():
    """Each finding is a sync dunder ``def`` directly in a class body with no return annotation."""
    names: Counter = Counter()
    seen = set()
    checked = 0
    for rel, row, col in _prod_findings():
        fn, up = _function_at(rel, row, col)
        assert type(fn) is ast.FunctionDef, f"{rel}:{row} is {type(fn).__name__}, not a plain def"
        assert isinstance(up, ast.ClassDef), f"{rel}:{row} the def's parent is {type(up).__name__}, not a class"
        assert fn in up.body, f"{rel}:{row} the def is not a direct class-body statement"
        assert fn.name.startswith("__") and fn.name.endswith("__"), f"{rel}:{row} {fn.name} is not a special method"
        assert fn.returns is None, f"{rel}:{row} the method already has a return annotation"
        assert (rel, fn.lineno) not in seen, f"{rel}:{fn.lineno} two findings share one def"
        seen.add((rel, fn.lineno))
        names[fn.name] += 1
        checked += 1
    assert checked == 97
    assert dict(names) == {
        "__init__": 78, "__getattr__": 7, "__call__": 3, "__post_init__": 2, "__enter__": 2, "__exit__": 2,
        "__str__": 1, "__iter__": 1, "__next__": 1,
    }, f"the special-method name split moved: {dict(names)}"


def test_probe_is_live():
    """The isolated run reports a special method with no return annotation, not an annotated one or a plain method."""
    nl = chr(10)
    bare = nl.join(("class A:", "    def __enter__(self):", "        return self", ""))
    assert [d["code"] for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=bare)] == ["ANN204"]
    annotated = nl.join(("class A:", "    def __enter__(self) -> 'A':", "        return self", ""))
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=annotated) == []
    plain = nl.join(("class A:", "    def run(self):", "        return 1", ""))
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=plain) == []
