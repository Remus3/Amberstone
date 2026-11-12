"""S144-P-779 - ruff Q000 (single quotes where double quotes are preferred) is held at zero in production code.

Measured 2026-11-12 with ``ruff --isolated --target-version py39 --select Q000`` over every tracked ``.py`` that is
not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 95 sites
in 13 files, and the rule had no ratchet. 91 sites in 11 modules were plain single-quoted literals and raw regex
patterns (a ``re.sub`` pattern, say) with no quote inside them, so they were rewritten with ``ruff --fix --select Q000``; the
``ast.dump`` of every rewritten module is identical before and after, and every line count is unchanged.

The other 4 sites are in two FROZEN modules, which are not edited without explicit operator approval, so they are
pinned at exact per-file rows instead:

- ``main.py`` (3 sites: the ``'json'`` and ``'utf-8-sig'`` literals of one ``__import__`` line, and the
  ``'admin_bridge_enabled'`` key of a ``.get`` call);
- ``ops/rc_supervisor.py`` (1 site: ``hasattr(self, '_incident_log')``).

- The census is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the test,
  so the table never carries a dead row. When the operator approves an edit to a frozen module, run
  ``ruff --fix --select Q000`` on it and delete its row; the production census then has to be empty.
- A NEW single-quoted literal in production code is a new finding: spell it with double quotes (a string that holds a
  double quote is exempt by ruff's own avoid-escape rule).
- ``test_every_site_opens_with_a_single_quote`` reads the source at each finding position and pins that the literal
  really starts with ``'`` (after an optional string prefix), so a site cannot change kind under a count that happens
  to stay level.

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

_RULE = "Q000"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count. Every row is a FROZEN module (CLAUDE.md "Frozen files").
_CENSUS = {
    "main.py": 3,
    "ops/rc_supervisor.py": 1,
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


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production Q000 census moved: a new single-quoted literal is a real finding "
        f"(spell it with double quotes), a missing one means a frozen row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == 4
    assert len(_CENSUS) == 2


def test_every_site_opens_with_a_single_quote():
    """Each finding position starts a string literal whose opening quote is ``'`` (after an optional prefix)."""
    lines: dict[str, list[str]] = {}
    checked = 0
    for rel, row, col in _prod_findings():
        if rel not in lines:
            lines[rel] = (REPO_ROOT / rel).read_text(encoding="utf-8").split(chr(10))
        text = lines[rel][row - 1][col:]
        head = text.lstrip("rRbBuUfF")
        assert head.startswith(chr(39)), f"{rel}:{row}:{col} does not open with a single quote: {text[:20]!r}"
        checked += 1
    assert checked == 4


def test_probe_is_live():
    """The isolated run reports a plain single-quoted literal and nothing for the double-quoted spelling."""
    nl = chr(10)
    single = nl.join(("x = " + chr(39) + "a" + chr(39), ""))
    assert [d["code"] for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=single)] == ["Q000"]
    double = nl.join(("x = " + chr(34) + "a" + chr(34), ""))
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=double) == []
