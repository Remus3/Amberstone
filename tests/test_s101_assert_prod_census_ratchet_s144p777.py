"""S144-P-777 - ruff S101 (a bare ``assert`` statement) is pinned as an exact production census.

Measured 2026-11-11 with ``ruff --isolated --target-version py39 --select S101`` over every tracked ``.py`` that is
not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 11 sites
in 7 files, and the rule had no ratchet. ``assert`` is stripped under ``python -O``, so production code must not lean
on it for input validation; every current site is an internal invariant instead, and they fall in three groups:

- 5 type-narrowing asserts inside a function (``best is not None``, ``self._scheduler is not None``,
  ``c.units_per_cost is not None``, ``proc.stdin`` and ``proc.stdout`` truthy) that tell a type checker what the code
  above already guarantees; stripping them changes no behaviour.
- 4 import-time table-consistency asserts at module level (``len(FEATURE_NAMES) == WPA_FEATURE_COUNT``,
  ``len(FEATURE_SCALES) == WPA_FEATURE_COUNT`` and the two set-algebra checks in a docs scoring script) that
  fail loudly when a constants table drifts.
- 2 span-coverage asserts inside a function, each carrying a message (``tools/web_ascii_sweep.py``).

Converting them to explicit ``raise`` statements would change what a drifted table does at import (an
``AssertionError`` that tests may match) for no behavioural gain, so the sites are counted, not rewritten.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row. A NEW production ``assert`` is a new finding: use an explicit
  ``raise`` (an assert is stripped under ``-O``), or add a row here on purpose with its group.
- ``test_every_site_is_an_assert_statement_and_group_split_holds`` reads the AST at each finding position and pins the
  shape (the node there is an ``ast.Assert`` starting at that row and column) and the 5 / 4 / 2 group split, so a site
  cannot change kind under a count that happens to stay level.

Test code is not pinned (pytest asserts are the point there). The run uses NO config (``--isolated``).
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

_RULE = "S101"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/daemon_slayer/self_shred.py": 1,
    "agents/supervisor.py": 1,
    "core/post_game_score.py": 2,
    "docs/_rsc_score/tally_ab.py": 2,
    "tft/tft_roll_odds.py": 1,
    "tools/credential_history_scan.py": 2,
    "tools/web_ascii_sweep.py": 2,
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


def _assert_at(tree: ast.Module, row: int, col: int) -> tuple[ast.Assert, bool]:
    """The ``ast.Assert`` starting at (row, col) and whether it is a direct statement of the module body."""
    hits = [n for n in ast.walk(tree) if isinstance(n, ast.Assert) and n.lineno == row and n.col_offset == col]
    assert len(hits) == 1, f"no single assert statement at {row}:{col}"
    return hits[0], hits[0] in tree.body


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production S101 census moved: a new assert statement is a real finding "
        f"(use an explicit raise, or add a row here on purpose), a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == 11
    assert len(_CENSUS) == 7


def test_every_site_is_an_assert_statement_and_group_split_holds():
    """Each finding is an ``ast.Assert`` at its position; module-level / narrowing / message-carrying counts hold."""
    trees: dict[str, ast.Module] = {}
    module_level = 0
    with_message = 0
    narrowing = 0
    checked = 0
    for rel, row, col in _prod_findings():
        if rel not in trees:
            trees[rel] = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))
        node, at_module = _assert_at(trees[rel], row, col)
        checked += 1
        if at_module:
            module_level += 1
        elif node.msg is not None:
            with_message += 1
        else:
            narrowing += 1
    assert checked == 11
    assert (narrowing, module_level, with_message) == (5, 4, 2)


def test_probe_is_live():
    """The isolated run reports a bare assert and nothing for an explicit raise."""
    nl = chr(10)
    bare = nl.join(("def f(x):", "    assert x is not None", "    return x", ""))
    assert [d["code"] for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=bare)] == ["S101"]
    explicit = nl.join(("def f(x):", "    if x is None:", "        raise ValueError(x)", "    return x", ""))
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=explicit) == []
