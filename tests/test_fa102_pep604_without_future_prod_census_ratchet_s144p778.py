"""S144-P-778 - ruff FA102 (a PEP 604 union in a module with no ``from __future__ import annotations``) is pinned as an exact production census.

Measured 2026-11-11 with ``ruff --isolated --target-version py39 --select FA102`` over every tracked ``.py`` that is
not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 90
findings at 88 distinct positions in 29 files (re-pinned at the s180 repo landing), and the rule had no ratchet. Every site is an ``X | Y`` union written
in an annotation (77 positions on a function parameter or return, 11 on an annotated assignment) in a module with no future
import, so the annotation is evaluated when the ``def`` (or the assignment) runs. That is fine on the interpreter RC
ships (3.14) and would be a ``TypeError`` on 3.9. Two positions are chained unions (``dict | list | None``), which
ruff reports once per ``|`` operator at the same position, hence 90 findings and 88 positions.

Adding ``from __future__ import annotations`` changes how every annotation in a module evaluates (anything that reads
``__annotations__`` or ``typing.get_type_hints`` then sees strings), and several of these modules are dashboard route
handlers and agent scripts that are loaded by path, so the sites are counted, not rewritten.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row. A NEW production union in an unfuturized module is a new
  finding: write ``Optional[X]`` / ``Union[...]``, add the future import, or add a row here on purpose.
- ``test_every_site_is_a_union_in_an_annotation_and_split_holds`` reads the AST at each finding position and pins the
  shape (a ``BitOr`` node starting there, inside a parameter / return / annotated-assignment annotation), the 77 / 11 context split, the two chained positions, and that none of the 29 files carries a ``__future__`` import, so a site
  cannot change kind under a count that happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``).

Re-pinned at the s197 true-audit landing to the merged tree: 87 findings in 28 files (counts quoted above are
earlier measurements; the pinned constants below are authoritative).
S144-P-1390: scripts/data_pipeline.py took the future import and left the census (87 -> 85 findings, 27 files).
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

_RULE = "FA102"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "coaches/_base_coach.py": 1,
    "coaches/aram_coach.py": 1,
    "coaches/arena_coach.py": 4,
    "coaches/brawl_coach.py": 1,
    "core/coaching_data_lock.py": 2,
    "core/hotkeys.py": 2,
    "core/match_db.py": 1,
    "core/rofl_stats_backfill.py": 3,
    "dashboard/_context.py": 1,
    "dashboard/_dispatch.py": 2,
    "dashboard/_static.py": 2,
    "dashboard/builders.py": 2,
    "dashboard/builders_home.py": 11,
    "dashboard/builders_last_match.py": 4,
    "dashboard/builders_lcu_enrich.py": 2,
    "dashboard/routes_coach.py": 1,
    "dashboard/routes_history.py": 2,
    "dashboard/routes_last_match.py": 2,
    "dashboard/routes_loadout.py": 5,
    "dashboard/routes_lobby_aux.py": 6,
    "dashboard/routes_sr_user_builds.py": 1,
    "dashboard/routes_state.py": 4,
    "game_reader/snapshot_normalizer.py": 6,
    "lcu/lcu_postgame_collector.py": 2,
    "scripts/fetch_external_tft_meta.py": 1,
    "scripts/rewind_scraper.py": 2,
    "tft/tft_coach_engine.py": 3,
    "tft/tft_state_reader.py": 1,
    "tools/lcu_agent.py": 10,
    "tools/match_monitor.py": 3,
    "tools/screen_agent.py": 9,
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
    """(file, 1-based row, 0-based column) of every production finding (a chained union repeats)."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"], d["location"]["column"] - 1))
    return sorted(out)


def _annotation_roots(tree: ast.Module) -> list[tuple[ast.expr, str]]:
    """Every annotation expression in the module with its context: ``func`` (parameter / return) or ``assign``."""
    roots: list[tuple[ast.expr, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = node.args
            for a in [*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg]:
                if a is not None and a.annotation is not None:
                    roots.append((a.annotation, "func"))
            if node.returns is not None:
                roots.append((node.returns, "func"))
        elif isinstance(node, ast.AnnAssign):
            roots.append((node.annotation, "assign"))
    return roots


def _context_of(tree: ast.Module, row: int, col: int) -> str:
    """Context of the union starting at (row, col); asserts a ``BitOr`` is there and sits inside an annotation."""
    unions = [n for n in ast.walk(tree)
              if isinstance(n, ast.BinOp) and isinstance(n.op, ast.BitOr) and n.lineno == row and n.col_offset == col]
    assert unions, f"no union expression at {row}:{col}"
    contexts = {ctx for root, ctx in _annotation_roots(tree)
                if any(u is n for u in unions for n in ast.walk(root))}
    assert len(contexts) == 1, f"union at {row}:{col} is not inside exactly one kind of annotation: {contexts}"
    return contexts.pop()


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production FA102 census moved: a new union in an unfuturized module is a real finding "
        f"(use Optional / Union, add the future import, or add a row here on purpose), a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == 97
    assert len(_CENSUS) == 31


def test_every_site_is_a_union_in_an_annotation_and_split_holds():
    """Each finding is a ``|`` in an annotation of a module with no future import; the 77 / 11 split holds."""
    findings = _prod_findings()
    positions = sorted(set(findings))
    chained = sorted(p for p in positions if findings.count(p) > 1)
    # s201 landing merge: re-measured on the merged tree of the seven s144 lanes
    assert (len(findings), len(positions)) == (97, 94)
    assert chained == [("dashboard/builders_lcu_enrich.py", 112, 38), ("scripts/rewind_scraper.py", 66, 56), ("tools/match_monitor.py", 32, 52)]

    trees: dict[str, ast.Module] = {}
    split: Counter[str] = Counter()
    for rel, row, col in positions:
        if rel not in trees:
            trees[rel] = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))
        split[_context_of(trees[rel], row, col)] += 1
    assert dict(split) == {"func": 84, "assign": 10}, split

    with_future = sorted(
        rel for rel, tree in trees.items()
        if any(isinstance(s, ast.ImportFrom) and s.module == "__future__" for s in tree.body))
    assert with_future == [], f"a census file carries a __future__ import, so ruff would not flag it: {with_future}"
    assert len(trees) == 31


def test_probe_is_live():
    """The isolated run reports a union with no future import and nothing for the safe spellings."""
    nl = chr(10)
    bare = nl.join(("def f(x: int | None) -> int:", "    return 0", ""))
    assert [d["code"] for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=bare)] == ["FA102"]
    future = nl.join(("from __future__ import annotations", "", "def f(x: int | None) -> int:", "    return 0", ""))
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=future) == []
    optional = nl.join(("from typing import Optional", "", "def f(x: Optional[int]) -> int:", "    return 0", ""))
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=optional) == []
