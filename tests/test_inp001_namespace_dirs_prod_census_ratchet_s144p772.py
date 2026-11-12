"""S144-P-772 - ruff INP001 (a .py file in a directory with no __init__.py) is pinned as an exact directory set.

Measured 2026-11-11 with ``ruff --isolated --target-version py39 --select INP001`` over every tracked ``.py`` that is
not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 276 files
in 11 directories, and the rule had no ratchet. Every finding is a file at row 1 whose directory holds no
``__init__.py``: the directory is a folder of scripts (``tools/``, ``scripts/``, the audit and rescore one-offs) that
tests and sibling modules reach as an implicit namespace package (``from tools import x``), not a regular package.

The census pins the DIRECTORY SET, not a per-file count: ``tools/`` gains modules every cycle, so a per-file row would
go stale on each landing. What is pinned is the thing that can silently change shape:

- ``test_directory_set_matches_exactly``: a NEW directory of production modules with no ``__init__.py`` is a real
  finding (give it an ``__init__.py``, or add a row here on purpose), and a row whose directory gained an
  ``__init__.py`` or went empty is stale and fails until it is dropped.
- ``test_every_module_in_a_row_directory_is_flagged``: each pinned directory is wholly namespace style, so the count
  ruff reports for it equals the number of tracked production ``.py`` files directly inside it that do not open with a
  ``#!`` line (the rule exempts a script that carries a shebang: measured 55 such files in ``tools/``, ``ops/loop`` and
  ``ops/audit/lolmath_ds_sweep``). A directory that is half package and half scripts cannot hide under a row.
- ``test_row_directories_have_no_tracked_init``: ground truth read from the git index, not from the disk ruff walks.

Test code is not pinned. The run uses NO config (``--isolated``).
"""
from __future__ import annotations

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

_RULE = "INP001"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# Directories of production modules with no __init__.py. Only shrinks or grows on purpose.
_NAMESPACE_DIRS = frozenset({
    "agents/agent5_ui",
    "agents/agent6_auditor",
    "docs/_overlap",
    "docs/_rescore",
    "docs/_rsc_score",
    "ops/audit/lolmath_ds_sweep",
    "ops/loop",
    "ops/migrate",
    "scripts",
    "tools",
    "tools/ds_cross_eval",
})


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


def _parent(rel: str) -> str:
    return rel.rsplit("/", 1)[0] if "/" in rel else ""


def _has_shebang(rel: str) -> bool:
    with (REPO_ROOT / rel).open("rb") as fh:
        return fh.readline().startswith(b"#!")


def _prod_findings() -> list[str]:
    """Repo-relative path of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        assert d["location"]["row"] == 1, d
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append(rel)
    return sorted(out)


def test_directory_set_matches_exactly():
    actual = {_parent(rel) for rel in _prod_findings()}
    assert actual == set(_NAMESPACE_DIRS), (
        "production INP001 directory set moved: a new directory of modules with no __init__.py is a real finding "
        "(give it an __init__.py, or add a row here on purpose), a missing one means the row is stale. "
        f"new={sorted(actual - _NAMESPACE_DIRS)} stale={sorted(_NAMESPACE_DIRS - actual)}"
    )


def test_every_module_in_a_row_directory_is_flagged():
    flagged = Counter(_parent(rel) for rel in _prod_findings())
    direct = Counter(
        _parent(rel) for rel in _held()
        if _parent(rel) in _NAMESPACE_DIRS and not _has_shebang(rel)
    )
    assert flagged == direct, (
        "a pinned namespace directory holds a module ruff does not flag (a half-package directory, or a shebang "
        f"rule change). flagged={dict(flagged)} direct={dict(direct)}"
    )
    assert sum(flagged.values()) > 200


def test_shebang_exemption_is_live():
    """The exemption the test above subtracts is real: a shebang line silences the finding, its absence does not."""
    plain = "x = 1" + chr(10)
    shebang = "#!/usr/bin/env python3" + chr(10) + plain
    assert [d["code"] for d in _ruff(["--stdin-filename", "probe_nopkg_dir/a.py", "-"], stdin=plain)] == ["INP001"]
    assert _ruff(["--stdin-filename", "probe_nopkg_dir/a.py", "-"], stdin=shebang) == []
    assert any(_has_shebang(rel) for rel in _held() if _parent(rel) == "tools")


def test_row_directories_have_no_tracked_init():
    """Ground truth from the git index: no pinned directory tracks an __init__.py."""
    tracked = {relative_posix(p) for p in repo_files(REPO_ROOT, ("__init__.py",))}
    assert len(tracked) > 20, "the tracked-file walk returned almost nothing for packages"
    clash = sorted(d for d in _NAMESPACE_DIRS if f"{d}/__init__.py" in tracked)
    assert not clash, f"a pinned directory now tracks an __init__.py, drop its row: {clash}"


def test_row_directories_are_tracked_directories():
    held = _held()
    missing = sorted(d for d in _NAMESPACE_DIRS if not any(_parent(rel) == d for rel in held))
    assert not missing, f"rows name directories that hold no tracked production module: {missing}"


def test_probe_is_live():
    """A module in a directory with no __init__.py is reported; a package module and a repo-root script are not."""
    src = "x = 1" + chr(10)
    flagged = _ruff(["--stdin-filename", "probe_nopkg_dir/probe_mod.py", "-"], stdin=src)
    assert [d["code"] for d in flagged] == ["INP001"]
    assert _ruff(["--stdin-filename", "core/probe_mod.py", "-"], stdin=src) == []
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=src) == []
