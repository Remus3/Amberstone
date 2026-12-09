"""S144-P-817 - ruff RUF067 (code in an ``__init__.py`` other than a docstring and re-exports, preview rule) is pinned as an exact production census.

Measured 2026-11-12 with ``ruff --isolated --preview --target-version py39 --select RUF067`` over every tracked ``.py``
that is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite:
34 findings in 10 package ``__init__.py`` files, and no test named the rule. The rule is preview-only: the stable rule
set reports nothing, so this is the only place the sites are watched. Ruff anchors a finding on the first column of a
module-level statement that is not a docstring or an import. The 34 statements are 14 ``Assign``, 7 ``Try``, 5 ``Expr``,
5 ``FunctionDef``, 2 ``ClassDef`` and 1 ``If``. ``app/__init__.py`` (14 of them) is a frozen file: counted, never edited,
and pinned by name so a frozen file gaining a row is a visible edit.

The sites are counted, not moved, on purpose: these packages are imported by name (``import app``, ``from vision_server
import ...``), and each ``__init__`` body is the package's public surface (version constants, logger-name tuples, a
handoff helper). Moving the code to a submodule and re-exporting it changes import-time ordering and the identity of
module globals that other modules and tests patch, for no behaviour gain. A NEW finding is code that belongs in a
submodule (move it) or a deliberate package-level definition (add a row here on purpose).

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_is_a_non_reexport_module_statement`` reads each finding's row against the parsed module body and
  pins the statement kind per file (an ``Assign`` also by target name), so a site cannot change shape under a count
  that happens to stay level.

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

_RULES = "RUF067"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/daemon_slayer/__init__.py": 1,
    "app/__init__.py": 14,
    "coach_integration/__init__.py": 2,  # +1 REL-3 s185 C43: install_root_redaction()
    "dashboard/__init__.py": 4,  # +1 REL-3 s185 C43: install_root_redaction()
    "game_reader/__init__.py": 1,
    "lcu/__init__.py": 1,
    "mc/__init__.py": 2,
    "tft/cv/__init__.py": 1,
    "tft/engine/__init__.py": 3,
    "vision_server/__init__.py": 6,
}

# repo-relative file -> statement kinds at the finding rows ("Assign:<target>" for an assignment).
_KINDS = {
    "agents/daemon_slayer/__init__.py": {"Assign:ENGINE_VERSION": 1},
    "app/__init__.py": {
        "Assign:_log": 1, "Assign:SCRIPT_DIR": 1, "Assign:ROOT_PATH": 1, "Assign:DATA_FILE": 1,
        "Assign:POLL_DATA_MS": 1, "Assign:POLL_GAME_MS": 1, "Try": 7, "ClassDef": 1,
    },
    "coach_integration/__init__.py": {"Expr": 2},
    "dashboard/__init__.py": {"Assign:LOGGER_NAMES": 1, "Expr": 3},
    "game_reader/__init__.py": {"ClassDef": 1},
    "lcu/__init__.py": {"Expr": 1},
    "mc/__init__.py": {"Assign:LOGGER_NAMES": 1, "Expr": 1},
    "tft/cv/__init__.py": {"Assign:EXTRACTOR_VERSION": 1},
    "tft/engine/__init__.py": {"Assign:ENGINE_NAME": 1, "Assign:ENGINE_SCHEMA": 1, "FunctionDef": 1},
    "vision_server/__init__.py": {
        "FunctionDef": 3, "Assign:_HANDOFF_WINDOW_S": 1, "Assign:_HANDOFF_POLL_S": 1, "If": 1,
    },
}

# Frozen files that carry a row: counted, never edited.
_FROZEN_ROWS = {"app/__init__.py"}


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


def _prod_findings() -> list[tuple[str, int]]:
    """(file, 1-based row) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"]))
    return sorted(out)


def _kind(source: str, row: int) -> str:
    """Statement kind of the module-level statement that starts on a finding row."""
    found = [n for n in ast.parse(source).body if n.lineno == row]
    assert len(found) == 1, f"row {row}: expected exactly one module-level statement, got {len(found)}"
    node = found[0]
    assert not isinstance(node, (ast.Import, ast.ImportFrom)), f"row {row}: an import is a re-export, not a finding"
    is_docstring = (
        isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
        and row == 1
    )
    assert not is_docstring, f"row {row}: the module docstring is not a finding"
    name = type(node).__name__
    if isinstance(node, ast.Assign):
        name += ":" + ",".join(t.id if isinstance(t, ast.Name) else "?" for t in node.targets)
    return name


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production RUF067 census moved: a new finding is code that belongs in a submodule (move it) or a deliberate "
        "package-level definition (add a row here on purpose); a missing one means the row is stale. "
        f"actual={dict(actual)}"
    )


def test_census_files_are_tracked_init_modules():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"
    assert all(rel.endswith("/__init__.py") for rel in _CENSUS), "RUF067 only ever fires inside an __init__.py"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == 35
    assert len(_CENSUS) == 10
    assert set(_KINDS) == set(_CENSUS)
    assert all(sum(kinds.values()) == _CENSUS[rel] for rel, kinds in _KINDS.items())
    totals: Counter = Counter()
    for kinds in _KINDS.values():
        for key, n in kinds.items():
            totals[key.split(":")[0]] += n
    assert dict(totals) == {"Assign": 14, "Try": 7, "Expr": 7, "FunctionDef": 4, "ClassDef": 2, "If": 1}
    frozen = {"main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
              "ops/rc_dev_runtime.py", "ops/rc_supervisor.py"}
    carried = {rel for rel in _CENSUS if rel in frozen or rel.startswith("app/")}
    assert carried == _FROZEN_ROWS, f"the set of frozen files carrying a row changed: {sorted(carried)}"
    assert not [rel for rel in _CENSUS if rel.startswith("ops/fleet_kit/")], "the vendored kit carries a row"


def test_every_site_is_a_non_reexport_module_statement():
    """Each finding is a module-level statement that is neither an import nor the docstring, split per file by kind."""
    kinds: dict[str, Counter] = {}
    checked = 0
    for rel, row in _prod_findings():
        kind = _kind((REPO_ROOT / rel).read_text(encoding="utf-8"), row)
        kinds.setdefault(rel, Counter())[kind] += 1
        checked += 1
    assert checked == 35
    assert {rel: dict(c) for rel, c in kinds.items()} == _KINDS


def test_probe_flags_code_in_an_init_module_but_not_docstring_imports_or_all():
    """Positive control: the rule sees an assignment and a def, skips the docstring, imports and ``__all__``."""
    src = (
        '"""Doc."""\n'
        "from os import path\n"
        "import sys\n"
        '__all__ = ["path"]\n'
        "VERSION = 1\n"
        "\n"
        "\n"
        "def helper():\n"
        "    return sys\n"
    )
    found = [d["location"]["row"] for d in _ruff(["--stdin-filename", "probe/__init__.py", "-"], stdin=src)]
    assert found == [5, 8]
    assert [_kind(src, row) for row in found] == ["Assign:VERSION", "FunctionDef"]
