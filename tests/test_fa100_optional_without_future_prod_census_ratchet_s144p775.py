"""S144-P-775 - ruff FA100 (typing.Optional in a module with no ``from __future__ import annotations``) is pinned as an exact production census.

Measured 2026-11-11 with ``ruff --isolated --target-version py39 --select FA100`` over every tracked ``.py`` that is
not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 77 sites
in 13 files (re-pinned at the s180 repo landing), and the rule had no ratchet. Every site is the name ``Optional`` used as ``Optional[X]`` in an annotation
(77 of 77 are ``typing.Optional``; the sibling ``typing.List`` / ``Union`` forms report zero here) inside a module that
has no ``from __future__ import annotations``, so on the py39 target ``X | None`` would be a runtime error and the
rule asks for the future import first. Adding the import changes how every annotation in the module evaluates
(``typing.get_type_hints``, dataclass and route-signature introspection), and five of the 13 files are frozen
(``app/__init__.py``, ``app/_loop.py``, ``core/moon_proxy.py``, ``lcu/lcu_client.py``) or owned by the packaged-app
work (``tools/run_packaged_smoke.py``), so the sites are counted, not rewritten.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row. A NEW ``Optional[...]`` in a module with no future import is a
  new finding: add the future import (after checking its annotation consumers), or add a row here on purpose.
- ``test_every_site_is_an_optional_subscript_in_a_future_less_module`` reads the source at each finding position and
  the module's AST, and pins the shape (the text there is ``Optional[``, the module imports it from ``typing`` and
  has no ``from __future__ import annotations``), so a site cannot change kind under a count that happens to stay level.

Re-pinned in s144 (true-audit): core/vision_tesseract.py 17 to 24, 84 sites in 13 files.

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

_RULE = "FA100"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "app/__init__.py": 2,
    "app/_loop.py": 3,
    "core/moon_proxy.py": 4,
    "core/vision_tesseract.py": 24,
    "dashboard/routes_metrics.py": 2,
    "lcu/lcu_client.py": 2,
    "lcu/lcu_postgame_collector.py": 10,
    "modes/shared_vision.py": 9,
    "tft/tft_live_analysis.py": 1,
    "tft/tft_ocr_reader.py": 6,
    "tft/tft_state_reader.py": 4,
    "tft/tft_vision_reader.py": 7,
    "tools/run_packaged_smoke.py": 10,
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
    """(file, 1-based row, 0-based column) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"], d["location"]["column"] - 1))
    return sorted(out)


def _has_future_annotations(tree: ast.Module) -> bool:
    return any(
        isinstance(n, ast.ImportFrom) and n.module == "__future__" and any(a.name == "annotations" for a in n.names)
        for n in tree.body
    )


def _imports_optional_from_typing(tree: ast.Module) -> bool:
    return any(
        isinstance(n, ast.ImportFrom) and n.module == "typing" and any(a.name == "Optional" for a in n.names)
        for n in ast.walk(tree)
    )


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production FA100 census moved: a new Optional[...] in a module with no future import is a real finding "
        f"(add the future import, or add a row here on purpose), a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == 84
    assert len(_CENSUS) == 13


def test_every_site_is_an_optional_subscript_in_a_future_less_module():
    """Each finding sits on ``Optional[`` text in a module that imports it from typing and has no future import."""
    trees: dict[str, ast.Module] = {}
    lines: dict[str, list[str]] = {}
    checked = 0
    for rel, row, col in _prod_findings():
        if rel not in trees:
            src = (REPO_ROOT / rel).read_text(encoding="utf-8")
            trees[rel] = ast.parse(src)
            lines[rel] = src.splitlines()
            assert not _has_future_annotations(trees[rel]), f"{rel} has the future import, so FA100 would not fire"
            assert _imports_optional_from_typing(trees[rel]), f"{rel} does not import Optional from typing"
        assert lines[rel][row - 1][col:].startswith("Optional["), f"{rel}:{row} is not an Optional[ subscript"
        checked += 1
    assert checked == 84


def test_probe_is_live():
    """The isolated run reports Optional without the future import, not Optional with it or a bare ``X | None``."""
    nl = chr(10)
    bare = nl.join(("from typing import Optional", "x: Optional[int] = None", ""))
    assert [d["code"] for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=bare)] == ["FA100"]
    future = nl.join(("from __future__ import annotations", "from typing import Optional", "x: Optional[int] = None", ""))
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=future) == []
    union = nl.join(("x: int | None = None", ""))
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=union) == []
