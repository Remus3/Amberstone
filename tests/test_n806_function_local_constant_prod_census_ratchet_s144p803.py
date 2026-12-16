"""S144-P-803 - ruff N806 (a non-lowercase variable assigned inside a function) is pinned as an exact production census.

Measured 2026-11-12 with ``ruff --isolated --target-version py39 --select N806`` over every tracked ``.py`` that is not
test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 85 findings in
43 files (re-pinned at the s180 repo landing), and the rule had no ratchet. Ruff anchors a finding on the ``Name`` store target. All 85 sit in a plain
``def`` (none in an async def): 72 are a simple ``NAME = value`` assignment and 13 a name inside a tuple-unpack target.
81 of the 85 are ALL_CAPS names (a function-local constant table such as a frozenset of modes or an exception tuple:
``ENGINE_VERSION`` 11, ``_ARAM_MODES`` 3) and 4 are mixed case; 22 are underscore-private. 15 sit in 6 files under
``tools/``; three sit in two frozen files (``lcu/lcu_client.py``, ``ops/rc_supervisor.py``). The sites are counted, not
rewritten: hoisting a function-local constant to module level changes scope and import-time cost in hot modules for no
behaviour gain.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row. A NEW non-lowercase local is a new finding: lowercase it, hoist
  it to module level, or add a row here on purpose.
- ``test_every_site_is_a_function_local_store`` reads each finding's ``Name`` node by position, requires it to be a Store
  inside a function and pins the target-shape, case and privacy splits, so a site cannot change kind under a count that
  happens to stay level.

S144-P-1244: ``core/config_validator.py`` hoisted its three feature_flags tables (``_KNOWN_MODES``,
``_KNOWN_FEATURES``, ``_VALID_DECISIONS``; private all-caps simple assignments) to module level, so the census is
82 findings in 42 files.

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

_RULES = "N806"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/daemon_slayer/engine.py": 1,
    "agents/supervisor.py": 1,
    "coaches/aram_coach.py": 1,
    "core/anvil_shadow.py": 1,
    "core/augment_shadow.py": 1,
    "core/champ_select_shadow.py": 1,
    "core/det_coach_shadow.py": 1,
    "core/ds_coach_shadow.py": 1,
    "core/hz_build_shadow.py": 1,
    "core/hz_choice_shadow.py": 1,
    "core/live_benchmark_band_shadow.py": 1,
    "core/macro_response_shadow.py": 1,
    "core/metrics_cache.py": 1,
    "core/minimap_blob_detect.py": 11,
    "core/minimap_identity.py": 2,
    "core/objective_playbook_shadow.py": 1,
    "core/operator_notify.py": 4,
    "core/post_game_score.py": 2,
    "core/replay_narrative_shadow.py": 1,
    "core/zoi_capability.py": 2,
    "core/zoi_influence.py": 4,
    "dashboard/builders_lcu_enrich.py": 1,
    "dashboard/routes_diag.py": 1,
    "dashboard/routes_moon_sync.py": 3,
    "dashboard/routes_pickban.py": 1,
    "game_reader/snapshot_normalizer.py": 2,
    "lcu/lcu_client.py": 1,
    "lcu/lcu_rune_writer.py": 1,
    "ops/loop/loop_controller.py": 3,
    "ops/loop/slots.py": 2,
    "ops/rc_supervisor.py": 2,
    "scripts/data_pipeline.py": 2,
    "scripts/validate_build_data.py": 1,
    "tft/tft_coach_engine.py": 3,
    "tft/tft_scouting.py": 2,
    "tools/daemon_slayer_abilities_extract.py": 1,
    "tools/ds_cdragon_drift_audit.py": 1,
    "tools/lcu_agent.py": 1,
    "tools/lcu_push_watcher.py": 6,
    "tools/rc_facts.py": 5,
    "tools/screen_agent.py": 1,
    "vision_server/_inference.py": 2,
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


def _prod_findings() -> list[tuple[str, int, int, str]]:
    """(file, 1-based row, 0-based column, variable name) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            name = d["message"].split("`")[1]
            out.append((rel, d["location"]["row"], d["location"]["column"] - 1, name))
    return sorted(out)


def _site(rel: str, row: int, col: int, name: str) -> tuple[ast.Name, ast.AST, ast.AST]:
    """The Name node at a finding position, its parent, and the function that owns it."""
    tree = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))
    parent = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parent[child] = node
    found = [n for n in ast.walk(tree)
             if isinstance(n, ast.Name) and n.id == name and n.lineno == row and n.col_offset == col]
    assert len(found) == 1, f"{rel}:{row} expected exactly one name {name!r} at the finding, got {len(found)}"
    node = found[0]
    owner = node
    while owner in parent and not isinstance(owner, (ast.FunctionDef, ast.AsyncFunctionDef)):
        owner = parent[owner]
    return node, parent[node], owner


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _, _, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production N806 census moved: a new non-lowercase local is a real finding (lowercase it, hoist it, or add a "
        f"row here on purpose), a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == 82  # S144-P-1244: -3 core/config_validator.py
    assert len(_CENSUS) == 42
    assert _CENSUS["core/minimap_blob_detect.py"] == 11
    tools = {rel: n for rel, n in _CENSUS.items() if rel.startswith("tools/")}
    assert (len(tools), sum(tools.values())) == (6, 15)
    reserved = {"lcu/lcu_client.py", "ops/rc_supervisor.py"}
    assert sum(n for rel, n in _CENSUS.items() if rel in reserved) == 3


def test_every_site_is_a_function_local_store():
    """Each finding is a Store name inside a plain def; the target-shape, case and privacy splits are exact."""
    shapes: Counter = Counter()
    case: Counter = Counter()
    private: Counter = Counter()
    owners: Counter = Counter()
    names: Counter = Counter()
    checked = 0
    for rel, row, col, name in _prod_findings():
        node, par, owner = _site(rel, row, col, name)
        assert isinstance(node.ctx, ast.Store), f"{rel}:{row} {name} is not a store"
        assert isinstance(owner, (ast.FunctionDef, ast.AsyncFunctionDef)), f"{rel}:{row} {name} is not in a function"
        assert name != name.lower(), f"{rel}:{row} {name} is already lowercase"
        shapes["tuple_unpack" if isinstance(par, ast.Tuple) else type(par).__name__] += 1
        case["all_caps" if name.lstrip("_").isupper() else "mixed"] += 1
        private[name.startswith("_")] += 1
        owners[type(owner).__name__] += 1
        names[name] += 1
        checked += 1
    assert checked == 82
    assert dict(shapes) == {"Assign": 69, "tuple_unpack": 13}, f"the target-shape split moved: {dict(shapes)}"
    assert dict(case) == {"all_caps": 78, "mixed": 4}, f"the case split moved: {dict(case)}"
    assert dict(private) == {False: 63, True: 19}, f"the privacy split moved: {dict(private)}"
    assert dict(owners) == {"FunctionDef": 82}, f"a finding left a plain def: {dict(owners)}"
    assert names["ENGINE_VERSION"] == 11
    assert names["_ARAM_MODES"] == 3


def test_probe_is_live():
    """The isolated run reports a capitalised local, not a lowercase local, a module constant or a class attribute."""
    nl = chr(10)
    local = nl.join(("def f():", "    LIMIT = 3", "    a, B = 1, 2", "    return LIMIT, a, B", ""))
    assert sorted(d["code"] for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=local)) == [
        "N806", "N806",
    ]
    lower = nl.join(("def f():", "    limit = 3", "    return limit", ""))
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=lower) == []
    outer = nl.join(("LIMIT = 3", "", "", "class C:", "    ATTR = 1", ""))
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=outer) == []
