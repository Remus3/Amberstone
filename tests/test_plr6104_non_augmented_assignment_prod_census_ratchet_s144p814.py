"""S144-P-814 - ruff PLR6104 (``x = x OP y`` that could be ``x OP= y``, preview rule) is pinned as an exact production census.

Measured 2026-11-12 with ``ruff --isolated --preview --target-version py39 --select PLR6104`` over every tracked ``.py``
that is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite:
25 findings in 15 files, and the rule had no ratchet. The rule is preview-only: the stable rule set reports nothing, so
this is the only place the sites are watched. Ruff anchors a finding on the assignment statement itself. Every site is a
single ``target = target OP value`` assignment whose left operand is the target (a plain name, or a subscript in
``dashboard/routes_tft.py`` and ``core/build_planner/kit_synergy.py``); the operators are ``+``, ``-``, ``*``, ``/`` and ``|``.

The sites are counted, not rewritten, on purpose: the rewrite is NOT behaviour-neutral for a mutable left operand.
``notes = notes + [...]`` builds a new list while ``notes += [...]`` extends the list in place, so an alias of ``notes``
would start to see the change. Several sites rebind a ``list`` / ``tuple`` / ``set`` / ``frozenset`` that way
(``core/focus_board_live.py``, ``dashboard/routes_tft.py``, ``agents/daemon_slayer/_passive_heal_overrides.py``,
``agents/daemon_slayer/rank.py``, ``tft/tft_live_analysis.py``, ``tools/stop_claim_gate.py``), and the daemon_slayer rows
sit in the DS engine, whose edits are a DS-lane batch. A NEW finding is either a spot where the in-place form is safe
(rewrite it) or another deliberate rebinding (add a row here on purpose).

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_is_a_self_assignment`` reads each finding's statement by position and pins its shape (one target, a
  ``BinOp`` whose left operand is that same target) and the per-file operator multiset, so a site cannot change kind under
  a count that happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``).

Re-pinned at the s180 repo landing to the merged tree: 26 findings in 16 files (counts quoted above are the original measurement; the pinned constants below are authoritative).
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

_RULES = "PLR6104"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/daemon_slayer/_passive_heal_overrides.py": 1,
    "agents/daemon_slayer/augment_formula_eval.py": 1,
    "agents/daemon_slayer/effects.py": 6,
    "agents/daemon_slayer/ehp.py": 2,
    "agents/daemon_slayer/rank.py": 2,
    "core/build_planner/kit_synergy.py": 1,
    "core/focus_board_live.py": 1,
    "core/minimap_identity.py": 2,
    "core/vision_template_match.py": 2,
    "core/zoi_field.py": 1,
    "core/zoi_influence.py": 1,
    "dashboard/routes_tft.py": 1,
    "tft/tft_live_analysis.py": 1,
    "tools/ignored_prune_manifest.py": 1,
    "tools/sibling_name_sweep.py": 1,
    "tools/stop_claim_gate.py": 2,
}

# repo-relative file -> exact operator multiset of its sites (ast BinOp operator class names).
_OPS = {
    "agents/daemon_slayer/_passive_heal_overrides.py": {"Add": 1},
    "agents/daemon_slayer/augment_formula_eval.py": {"Mult": 1},
    "agents/daemon_slayer/effects.py": {"Mult": 4, "Sub": 2}, "agents/daemon_slayer/ehp.py": {"Mult": 1, "Sub": 1},
    "agents/daemon_slayer/rank.py": {"Sub": 2}, "core/build_planner/kit_synergy.py": {"Mult": 1},
    "core/focus_board_live.py": {"Add": 1}, "core/minimap_identity.py": {"Sub": 2},
    "core/vision_template_match.py": {"Sub": 2}, "core/zoi_field.py": {"Div": 1},
    "core/zoi_influence.py": {"Mult": 1}, "dashboard/routes_tft.py": {"Add": 1},
    "tft/tft_live_analysis.py": {"BitOr": 1}, "tools/ignored_prune_manifest.py": {"Div": 1},
    "tools/sibling_name_sweep.py": {"Add": 1}, "tools/stop_claim_gate.py": {"BitOr": 1, "Add": 1},
}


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
    """(file, 1-based row, 0-based column) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"], d["location"]["column"] - 1))
    return sorted(out)


def _shape(node: ast.expr) -> str:
    return ast.dump(node).replace("ctx=Store()", "ctx=Load()")


def _site(source: str, row: int, col: int) -> str:
    """Operator class name of the ``target = target OP value`` statement at a finding position."""
    tree = ast.parse(source)
    found = [n for n in ast.walk(tree) if isinstance(n, ast.Assign) and (n.lineno, n.col_offset) == (row, col)]
    assert len(found) == 1, f"row {row}: expected exactly one assignment at the finding, got {len(found)}"
    node = found[0]
    assert len(node.targets) == 1, f"row {row}: more than one assignment target"
    value = node.value
    assert isinstance(value, ast.BinOp), f"row {row}: the value is not a binary operation"
    # The target is a Store-context node and the operand a Load-context one: compare them with the context left out.
    assert _shape(value.left) == _shape(node.targets[0]), f"row {row}: the left operand is not the target"
    return type(value.op).__name__


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production PLR6104 census moved: a new finding is a spot where the augmented form is safe (rewrite it) or "
        f"another deliberate rebinding (add a row here on purpose), a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == 26
    assert len(_CENSUS) == 16
    assert sorted(set(_CENSUS.values())) == [1, 2, 6]
    assert set(_OPS) == set(_CENSUS)
    assert all(sum(ops.values()) == _CENSUS[rel] for rel, ops in _OPS.items())
    reserved = ("main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
                "ops/rc_dev_runtime.py", "ops/rc_supervisor.py")
    assert not [rel for rel in _CENSUS if rel in reserved or rel.startswith("app/")], "a frozen file carries a row"


def test_every_site_is_a_self_assignment():
    """Each finding is a one-target ``t = t OP v`` statement, and each file's operator multiset is the pinned one."""
    ops: dict[str, Counter] = {}
    checked = 0
    for rel, row, col in _prod_findings():
        op = _site((REPO_ROOT / rel).read_text(encoding="utf-8"), row, col)
        ops.setdefault(rel, Counter())[op] += 1
        checked += 1
    assert checked == 26
    assert {rel: dict(c) for rel, c in ops.items()} == _OPS


def test_probe_flags_a_self_assignment_but_not_the_augmented_or_a_foreign_left_operand():
    """Positive control: the rule sees ``x = x + 1`` and skips ``x += 1`` and ``y = x + 1``."""
    src = (
        "def f(x, y):\n"
        "    x = x + 1\n"
        "    x += 1\n"
        "    y = x + 1\n"
        "    return x, y\n"
    )
    found = [(d["location"]["row"], d["location"]["column"] - 1)
             for d in _ruff(["--stdin-filename", "probe.py", "-"], stdin=src)]
    assert [row for row, _ in found] == [2]
    assert _site(src, *found[0]) == "Add"
