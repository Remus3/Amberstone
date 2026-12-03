"""S144-P-794 - ruff PLR1702 (too many nested blocks) is pinned as an exact production census.

Measured 2026-11-12 with ``ruff --isolated --preview --target-version py39 --select PLR1702`` (the rule is preview-only,
so ``--preview`` is required) over every tracked ``.py`` that is not test code (a ``tests/`` or ``*/tests/`` path),
minus the vendored ``ops/fleet_kit`` and the agent3 suite: 62 findings at 42 distinct positions in 38 files (re-pinned at the s180 repo landing), and the
rule had no ratchet (the PLR0911 / PLR0912 / PLR0913 / PLR0915 / PLR0917 size family was pinned in S144-P-787 to
S144-P-793). ruff counts the ``if`` / ``for`` / ``while`` / ``try`` / ``with`` statements that enclose a leaf block
inside a function (an ``elif`` is not a level, and the walk goes through a nested ``def`` that sits inside blocks) and
reports the count (``> 5``, the default ``max-nested-blocks``) at the OUTERMOST block of that chain, once per leaf
chain - so one outer block can carry several findings and 20 of the 62 repeat an earlier position. The shapes, read
from the AST:

- 54 findings are 6 deep, 5 are 7 deep and 3 are 8 deep.
- every finding position is the ``lineno`` / ``col_offset`` of a block statement that sits directly in a function (no
  enclosing block between it and the ``def``); by root kind 28 are a ``for``, 14 a ``try``, 11 a ``with``, 6 a ``while``
  and 3 an ``if``.
- 50 are in module-level functions, 11 in methods and 1 in an ``async`` method; 4 are in a function named ``main``.
- 24 are in ``tools/`` and 5 are in frozen or packaged-app modules (``ops/launcher/``, ``app/``), so a tree-wide pass
  would reach them; the sites are counted, not rewritten.

The idiom is a parse loop over rows with a guard ladder inside (``for`` / ``try`` / ``if`` / ``with`` stacked), where
the fix is a helper that takes the row and returns, which threads local state through arguments (new PLR0913
findings), so the sites are counted, not rewritten.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row. A NEW deeply nested function is a new finding: flatten it
  (early ``continue`` / ``return``, a helper), or add a row here on purpose.
- ruff's per-chain tally is not recomputed exactly (an exact recount from the AST disagreed with ruff on 14 files of
  the whole tree; at least one cause is measured in ``test_probe_is_live``: ruff's chain walks through a nested
  ``def``). Instead
  ``test_every_finding_is_a_root_block_at_least_as_deep_as_reported`` reads the AST at each finding position and checks
  the root-block position plus a lower bound (the deepest block chain under that statement is at least the reported
  count), and pins the size, function / method / async, root-kind, ``main``, ``tools/`` and reserved splits.

Test code is not pinned. The run uses NO config (``--isolated``).
"""
from __future__ import annotations

import ast
import importlib.util
import json
import re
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

_RULES = "PLR1702"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")
_RESERVED = ("ops/launcher/", "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/", "lcu/lcu_client.py",
             "main.py", "core/log_setup.py", "core/moon_proxy.py", "core/game_snapshot.py")

# repo-relative file -> exact production finding count (a position repeated per leaf chain counts each time).
_CENSUS = {
    "agents/agent1_lead/scheduler.py": 3,
    "agents/daemon_slayer/abilities.py": 1,
    "app/_game_lifecycle.py": 3,
    "coaches/adaptation_hint_temporal.py": 3,
    "core/archetype_picks.py": 1,
    "core/build_planner/champ_kit_data.py": 1,
    "core/hot_reload.py": 2,
    "core/laning_scenario_precompute.py": 1,
    "core/lcu_pool.py": 1,
    "core/obs_publisher.py": 1,
    "core/ops_panels.py": 1,
    "core/rank_tier_bench.py": 2,
    "core/tft_worker.py": 3,
    "dashboard/_liveclient.py": 1,
    "lcu/lcu_rune_writer.py": 1,
    "ops/launcher/updater.py": 2,
    "ops/loop/queue_loop.py": 1,
    "ops/migrate/e_move_helpers.py": 3,
    "scripts/probe_missing_codes.py": 1,
    "tft/cv/ocr_fields.py": 1,
    "tft/tft_coach_engine.py": 5,
    "tools/daemon_slayer_cdragon_ratio_extract.py": 1,
    "tools/ds_block_scanner.py": 1,
    "tools/ds_cond_pair_prefilter.py": 1,
    "tools/ds_cross_eval/probe_champion.py": 1,
    "tools/ds_execute_prefilter.py": 2,
    "tools/ds_parity_map.py": 1,
    "tools/ds_patch_diff.py": 2,
    "tools/gated_lx02_payload_check.py": 1,
    "tools/gated_lx06_events_check.py": 5,
    "tools/gated_tft_live_keys.py": 2,
    "tools/inbox_responder_runner.py": 1,
    "tools/md_guard_selector.py": 1,
    "tools/probe_101qq_hero_rank_double.py": 1,
    "tools/regen_ranged_marksman_builds_item213.py": 1,
    "tools/replay_build_order_validate.py": 1,
    "tools/sibling_name_sweep.py": 1,
    "tools/stop_claim_gate.py": 1,
}

# reported nesting depth -> number of findings.
_SIZES = {6: 54, 7: 5, 8: 3}

_FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)
_BLOCKS = (ast.If, ast.While, ast.For, ast.AsyncFor, ast.Try, ast.With, ast.AsyncWith)
_NESTED_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)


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


def _prod_findings() -> list[tuple[str, int, int, str]]:
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"], d["location"]["column"] - 1, d["message"]))
    return sorted(out)


def _child_lists(node: ast.stmt) -> list[list[ast.stmt]]:
    if isinstance(node, ast.If):
        # an ``elif`` is an ``If`` alone in ``orelse`` at the parent's own column (``else: if`` is deeper).
        lists, cur = [node.body], node
        while (len(cur.orelse) == 1 and isinstance(cur.orelse[0], ast.If)
               and cur.orelse[0].col_offset == node.col_offset):
            cur = cur.orelse[0]
            lists.append(cur.body)
        return [*lists, cur.orelse]
    if isinstance(node, (ast.While, ast.For, ast.AsyncFor)):
        return [node.body, node.orelse]
    if isinstance(node, (ast.With, ast.AsyncWith)):
        return [node.body]
    return [node.body, *[h.body for h in node.handlers], node.orelse, node.finalbody]


def _blocks_in(stmt: ast.stmt) -> list[ast.stmt]:
    """Block statements reachable from ``stmt`` without crossing another block or a nested scope."""
    if isinstance(stmt, _BLOCKS):
        return [stmt]
    if isinstance(stmt, _NESTED_SCOPES):
        return []
    out: list[ast.stmt] = []
    for child in ast.iter_child_nodes(stmt):
        if isinstance(child, ast.stmt):
            out += _blocks_in(child)
    return out


def depth(block: ast.stmt) -> int:
    """The longest chain of nested block statements starting at ``block`` (itself counts one)."""
    best = 0
    for stmts in _child_lists(block):
        for stmt in stmts:
            for inner in _blocks_in(stmt):
                best = max(best, depth(inner))
    return 1 + best


def _root_block_and_def(tree: ast.Module, row: int, col: int) -> tuple[ast.stmt, ast.AST, bool]:
    parents = {id(c): p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
    hits = [n for n in ast.walk(tree) if isinstance(n, _BLOCKS) and n.lineno == row and n.col_offset == col]
    assert len(hits) == 1, f"no single block statement at {row}:{col}"
    cur = parents[id(hits[0])]
    while not isinstance(cur, _FUNCS):
        assert not isinstance(cur, _BLOCKS), f"{row}:{col} is not the outermost block of its function"
        cur = parents[id(cur)]
    return hits[0], cur, isinstance(parents.get(id(cur)), ast.ClassDef)


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _, _, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production PLR1702 census moved: a new deeply nested function is a real finding "
        "(flatten it, or add a row here on purpose), "
        f"a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    assert sum(_CENSUS.values()) == 62
    assert len(_CENSUS) == 38
    assert sum(_SIZES.values()) == 62


def test_every_finding_is_a_root_block_at_least_as_deep_as_reported():
    trees: dict[str, ast.Module] = {}
    kinds: Counter = Counter()
    roots: Counter = Counter()
    sizes: Counter = Counter()
    mains = 0
    positions = set()
    for rel, row, col, message in _prod_findings():
        if rel not in trees:
            trees[rel] = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))
        block, func, in_class = _root_block_and_def(trees[rel], row, col)
        match = re.fullmatch(r"Too many nested blocks \((\d+) > 5\)", message)
        assert match, message
        counted = int(match.group(1))
        assert depth(block) >= counted, f"{rel}:{row} reports {counted} nested blocks, the AST chain is shorter"
        kind = ("async " if isinstance(func, ast.AsyncFunctionDef) else "") + ("method" if in_class else "function")
        kinds[kind] += 1
        roots[type(block).__name__] += 1
        sizes[counted] += 1
        mains += func.name == "main"
        positions.add((rel, row, col))
    assert kinds == {"function": 50, "method": 11, "async method": 1}
    assert roots == {"For": 28, "Try": 14, "With": 11, "While": 6, "If": 3}
    assert dict(sizes) == _SIZES
    assert len(positions) == 42
    assert mains == 4
    assert sum(n for rel, n in _CENSUS.items() if rel.startswith(_RESERVED)) == 5
    assert sum(n for rel, n in _CENSUS.items() if rel.startswith("tools/")) == 24


def test_probe_is_live():
    nl = chr(10)

    def nested(levels: int) -> str:
        lines = ["def f(xs):"]
        for i in range(levels):
            lines.append("    " * (i + 1) + f"for a{i} in xs:")
        lines.append("    " * (levels + 1) + "pass")
        return nl.join(lines) + nl

    six = nested(6)
    got = _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=six)
    assert [(d["code"], d["location"]["row"], d["location"]["column"]) for d in got] == [("PLR1702", 2, 5)], got
    assert got[0]["message"] == "Too many nested blocks (6 > 5)"
    assert depth(ast.parse(six).body[0].body[0]) == 6
    # five levels is not over the limit.
    five = nested(5)
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=five) == []
    assert depth(ast.parse(five).body[0].body[0]) == 5
    # an ``elif`` is not a level.
    elif_src = nl.join(("def g(x, xs):", "    if x:", "        pass", "    elif x > 1:", "        pass", ""))
    assert depth(ast.parse(elif_src).body[0].body[0]) == 1
    # ruff's chain walks THROUGH a nested def that sits inside blocks: two loops around a def holding four more are
    # one finding at the outer loop (6 > 5), although each function alone is under the limit. The AST lower bound
    # stops at the def (2 here), which is why it is a lower bound and not an exact recount.
    inner = nl.join(("def h(xs):", "    for a in xs:", "        for b in xs:", "            def k(ys):",
                     "                for c in ys:", "                    for d in ys:",
                     "                        for e in ys:", "                            for f in ys:",
                     "                                pass", "            return k", ""))
    got = _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=inner)
    assert [(d["code"], d["location"]["row"], d["location"]["column"]) for d in got] == [("PLR1702", 2, 5)], got
    assert depth(ast.parse(inner).body[0].body[0]) == 2
