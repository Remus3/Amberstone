"""S144-P-820 - ruff PLR6301 (a method that never uses ``self``, preview rule) is pinned as an exact production census.

Measured 2026-11-12 with ``ruff --isolated --preview --target-version py39 --select PLR6301`` over every tracked ``.py``
that is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite:
79 findings in 49 files (re-pinned at the s180 repo landing), and no test named the rule. The rule is preview-only: the stable rule set reports nothing, so
this is the only place the sites are watched. Ruff anchors a finding on the method NAME. Every site is an undecorated
``def`` / ``async def`` directly in a class body whose first parameter is ``self`` and whose body (nested scopes
included) never reads it: 76 sync and 3 async. 11 of the rows sit in frozen files (``app/__init__.py``,
``app/_game_lifecycle.py``, ``app/_overlay_manager.py``, ``app/_remediation.py``, ``core/moon_proxy.py``,
``lcu/lcu_client.py``, ``ops/rc_dev_runtime.py``): counted, never edited, pinned by name so a frozen file gaining a
row is a visible edit. One row is in ``ops/launcher/service_host.py`` (another owner), also only counted.

The sites are counted, not rewritten, on purpose: turning a method into a ``@staticmethod`` or a module function
changes the call shape for every caller, subclass override and test patch that reaches it through the instance, and
many of these are interface methods kept uniform on purpose, for no behaviour gain. A NEW finding is either a method
to make static / a function, or a deliberate interface method (add a row here on purpose).

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_is_an_undecorated_method_that_never_reads_self`` reads each finding's position against the parsed
  module and pins the sync / async split, so a site cannot change shape under a count that happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``).

Re-pinned at the s197 true-audit landing to the merged tree: 92 findings in 51 files (counts quoted above are
earlier measurements; the pinned constants below are authoritative).
S144-T-3210 took core/obs_publisher.py 3 -> 1 (two methods now read self): 90 findings.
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

_RULES = "PLR6301"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    'agents/agent0_gatekeeper/evaluator.py': 4,
    'agents/agent7_context/ui_feedback.py': 1,
    'agents/daemon_slayer/server.py': 1,
    'agents/supervisor.py': 2,
    'app/__init__.py': 1,
    'app/_game_lifecycle.py': 2,
    'app/_overlay_manager.py': 3,
    'app/_remediation.py': 1,
    'coach_integration/_coach.py': 3,
    'coaches/_base_coach.py': 2,
    'coaches/aram_coach.py': 3,
    'coaches/arena_coach.py': 2,
    'coaches/brawl_coach.py': 2,
    'core/build_planner/replan.py': 1,
    'core/decision_detector.py': 2,
    'core/http_head_deadline.py': 1,
    'core/log_scrub.py': 1,
    'core/metric_streamer.py': 1,
    'core/metrics_cache.py': 1,
    'core/moon_proxy.py': 1,
    'core/obs_publisher.py': 1,
    'core/recycle_bin.py': 7,
    'core/replay_camera.py': 1,
    'core/sgp_client.py': 1,
    'core/vision_tracker.py': 2,
    'dashboard/routes_draft_score.py': 1,
    'dashboard/routes_vision_calibrator.py': 1,
    'dashboard/server.py': 1,
    'game_reader/poller.py': 1,
    'game_reader/snapshot_normalizer.py': 3,
    'lcu/lcu_client.py': 2,
    'lcu/lcu_postgame_collector.py': 1,
    'lcu/lcu_pregame.py': 3,
    'lcu/lcu_rune_writer.py': 1,
    'modes/shared_vision.py': 1,
    'modules/cache_engine.py': 1,
    'ops/launcher/service_host.py': 1,
    'ops/loop/fleet_route.py': 1,
    'ops/rc_dev_runtime.py': 1,
    'tft/tft_vision_reader.py': 1,
    'tools/capture_amberstone_demo_shots.py': 1,
    'tools/champion_loadout_cleanup_pollution_item213.py': 1,
    'tools/desktop_e2e/backend.py': 11,
    'tools/ds_feed_watch.py': 1,
    'tools/gated_frame_readback.py': 1,
    "tools/gated_g314_tower_input.py": 1,
    'tools/replay_session.py': 1,
    'tools/stop_claim_gate.py': 1,
    'vision_server/_pool.py': 1,
}

_FROZEN = {"main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
           "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/__init__.py", "app/_loop.py",
           "app/_health_monitor.py", "app/_remediation.py", "app/_state_authority.py", "app/_overlay_manager.py",
           "app/_game_lifecycle.py"}


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--preview", "--target-version", "py39", "--no-fix",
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


def _prod_findings() -> list[tuple[str, int, int]]:
    """(file, 1-based row, 1-based column) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"], d["location"]["column"]))
    return sorted(out)


def _site(source: str, row: int, col: int) -> str:
    """Node kind (``FunctionDef`` / ``AsyncFunctionDef``) of the one method whose NAME starts at the finding position.

    Also asserts the method sits directly in a class body, has no decorator, takes ``self`` first and never reads it.
    """
    lines = source.split("\n")
    tree = ast.parse(source)
    parent = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    found = [
        node for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.lineno == row
    ]
    assert len(found) == 1, f"row {row}: expected exactly one function on the row, got {len(found)}"
    node = found[0]
    assert lines[row - 1][col - 1:].startswith(node.name), f"row {row}: the finding is not on the method name"
    assert isinstance(parent[node], ast.ClassDef), f"row {row}: the function is not directly in a class body"
    assert not node.decorator_list, f"row {row}: a decorated method"
    params = node.args.posonlyargs + node.args.args
    assert params and params[0].arg == "self", f"row {row}: the first parameter is not self"
    reads = [n for n in ast.walk(node) if isinstance(n, ast.Name) and n.id == "self"]
    assert not reads, f"row {row}: the method reads self"
    return type(node).__name__


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production PLR6301 census moved: a new finding is a method to make static / a function (or a "
        "deliberate interface method: add a row here on purpose); a missing one means the row is stale. "
        f"actual={dict(actual)}"
    )


def test_census_files_are_tracked_production_code():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    # s201 landing merge: re-measured on the merged tree of the seven s144 lanes
    assert sum(_CENSUS.values()) == 86
    assert len(_CENSUS) == 49
    assert sum(n for rel, n in _CENSUS.items() if rel in _FROZEN) == 11
    assert not [rel for rel in _CENSUS if rel.startswith("ops/fleet_kit/")], "the vendored kit carries a row"


def test_every_site_is_an_undecorated_method_that_never_reads_self():
    """Each finding is a class-body method with a ``self`` it never reads, split by sync / async."""
    kinds: Counter = Counter()
    for rel, row, col in _prod_findings():
        kinds[_site((REPO_ROOT / rel).read_text(encoding="utf-8"), row, col)] += 1
    assert dict(kinds) == {"FunctionDef": 85, "AsyncFunctionDef": 1}


def test_probe_flags_only_a_method_that_never_reads_self():
    """Positive control: the rule sees an unused ``self`` (sync and async), skips every other shape."""
    src = (
        "class A:\n"
        "    def free(self, x):\n"
        "        return x\n"
        "    def uses(self, x):\n"
        "        return self.y + x\n"
        "    @staticmethod\n"
        "    def st(x):\n"
        "        return x\n"
        "    @classmethod\n"
        "    def cm(cls, x):\n"
        "        return x\n"
        "    def __repr__(self):\n"
        "        return 'A'\n"
        "    async def afree(self, x):\n"
        "        return x\n"
        "    def stub(self):\n"
        "        pass\n"
        "    def nested(self):\n"
        "        def inner():\n"
        "            return self\n"
        "        return inner\n"
        "    def other(this, x):\n"
        "        return x\n"
        "def top(self):\n"
        "    return 1\n"
    )
    found = [
        (d["location"]["row"], d["location"]["column"])
        for d in _ruff(["--stdin-filename", "probe.py", "-"], stdin=src)
    ]
    assert found == [(2, 9), (14, 15)]
    assert [_site(src, row, col) for row, col in found] == ["FunctionDef", "AsyncFunctionDef"]
