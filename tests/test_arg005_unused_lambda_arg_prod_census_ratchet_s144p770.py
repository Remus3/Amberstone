"""S144-P-770 - ruff ARG005 (an unused lambda argument) is pinned as an exact production census.

Measured 2026-11-11 with ``ruff --isolated --target-version py39 --select ARG005`` over every tracked ``.py`` that is
not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 38 sites
in 5 files, and the rule had no ratchet. Every site is a parameter of a ``lambda`` that the lambda body never reads.
They are callbacks that must accept a fixed signature, so the sites are counted, not rewritten:

- 23 are keyword-only parameters of the Daemon Slayer rune-grant lambdas (``lambda *, level, game_minute, ...``): one
  shared keyword protocol, and each rune reads only the inputs it scales with.
- 15 are positional: 12 in the ``docs/_rsc_score`` tally predicates (``lambda a, b, sym: ...``, one shape for every
  row), and one each in a no-op logger default, a log-rule mapper, and a JSON-RPC ``ping`` handler.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row. A NEW unused lambda argument is a new finding: drop the
  parameter, or add a row here on purpose.
- ``test_every_site_is_an_unused_lambda_parameter`` reads each finding's argument node and pins the shape (it is an
  ``ast.arg`` of a ``Lambda`` and its name is never loaded in the lambda body), plus the keyword-only / positional
  split, so a site cannot change kind under a count that happens to stay level.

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

_RULE = "ARG005"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/daemon_slayer/_rune_offense_grants.py": 23,
    "docs/_rsc_score/tally_ab.py": 12,
    "ops/launcher/service_host.py": 1,
    "tft/sources/tft_log.py": 1,
    "tools/ds_matchdb_mcp_server.py": 1,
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


def _arg_and_lambda(rel: str, row: int, col: int) -> tuple[ast.arg, ast.Lambda]:
    """The ``ast.arg`` at the finding position and the lambda that declares it."""
    tree = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))
    found = [(lam, a) for lam in ast.walk(tree) if isinstance(lam, ast.Lambda)
             for a in lam.args.posonlyargs + lam.args.args + lam.args.kwonlyargs
             if (a.lineno, a.col_offset) == (row, col)]
    assert len(found) == 1, f"{rel}:{row} expected exactly one lambda parameter at the finding position, got {len(found)}"
    lam, arg = found[0]
    return arg, lam


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production ARG005 census moved: a new unused lambda argument is a real finding (drop the parameter, or "
        f"add a row here on purpose), a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == 38
    assert len(_CENSUS) == 5


def test_every_site_is_an_unused_lambda_parameter():
    """Each finding is a lambda parameter whose name the lambda body never loads."""
    kinds: Counter = Counter()
    checked = 0
    for rel, row, col in _prod_findings():
        arg, lam = _arg_and_lambda(rel, row, col)
        loaded = {n.id for n in ast.walk(lam.body) if isinstance(n, ast.Name)}
        assert arg.arg not in loaded, f"{rel}:{row} lambda parameter {arg.arg!r} is read in the body"
        kinds["kwonly" if arg in lam.args.kwonlyargs else "positional"] += 1
        checked += 1
    assert checked == 38
    assert dict(kinds) == {"kwonly": 23, "positional": 15}, f"the keyword-only / positional split moved: {dict(kinds)}"


def test_probe_is_live():
    """The isolated run reports an unused lambda parameter, not a used one or an unused def parameter."""
    nl = chr(10)
    unused = nl.join(("handler = lambda a, b: a", ""))
    assert [d["code"] for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=unused)] == ["ARG005"]
    used = nl.join(("handler = lambda a, b: a + b", ""))
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=used) == []
    in_def = nl.join(("def handler(a, b):", "    return a", ""))
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=in_def) == []
