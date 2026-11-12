"""S144-P-828 - ruff E251 (unexpected spaces around a keyword / parameter equals, a preview rule) is pinned as an exact production census.

Measured 2026-11-12 with ``ruff --isolated --preview --target-version py39 --select E251`` over every tracked ``.py``
that is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 214
findings in 9 files, and no test named the rule. It is preview-only: the stable rule set reports nothing, so this is the
only place the sites are watched. Ruff anchors one finding on each run of spaces beside the ``=``, all on one line, so a
keyword argument or parameter default written ``name = value`` yields TWO findings, one before the ``=`` and one after.
That is the shape pinned here: 107 sites (one per source line), each with exactly one run before the ``=`` and one run
after it (107 + 107). The files are the two aligned coach prompt builders (coaches/aram_coach.py 74, coaches/arena_coach.py
52), modes/shared_vision.py 8, ops/rc_state_validator.py 12, ops/rc_transactional_deploy.py 8, tft/tft_coach_engine.py 10
and tools/run_phase3_snapshot_regressions.py 6, plus two frozen files (main.py 12 and ops/rc_supervisor.py 32): counted,
never edited, pinned by name.

The sites are counted, not rewritten, on purpose: ``f(a = 1)`` and ``f(a=1)`` parse identically, so the rewrite gains no
behaviour, it would undo deliberate column alignment, and 2 of the 9 files are frozen. A NEW finding is a new spaced
keyword equals: either close the spaces, or add a row here on purpose.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_is_one_before_and_one_after_run`` re-reads each finding's source span and pins the before / after
  pairing per line, so a site cannot change shape under a count that happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``).
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

import pytest

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("ruff") is None,
    reason="ruff is not importable by this interpreter",
)

_RULES = "E251"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count (two per spaced keyword equals).
_CENSUS = {
    "coaches/aram_coach.py": 74,
    "coaches/arena_coach.py": 52,
    "main.py": 12,
    "modes/shared_vision.py": 8,
    "ops/rc_state_validator.py": 12,
    "ops/rc_supervisor.py": 32,
    "ops/rc_transactional_deploy.py": 8,
    "tft/tft_coach_engine.py": 10,
    "tools/run_phase3_snapshot_regressions.py": 6,
}

# The frozen files that carry a row: counted, never edited.
_FROZEN_ROWS = {"main.py": 12, "ops/rc_supervisor.py": 32}


def _ruff(args: list[str], stdin: str | None = None, preview: bool = True) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    cmd = [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39", "--no-fix",
           "--no-cache", "--output-format", "json", "--select", _RULES, *args]
    if preview:
        cmd.insert(5, "--preview")
    proc = subprocess.run(
        cmd, cwd=REPO_ROOT, capture_output=True, text=True, timeout=300, input=stdin, check=False, **kwargs,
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


def _prod_findings() -> list[tuple[str, int, int, int]]:
    """(file, 1-based row, 0-based start column, 0-based end column) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            assert d["location"]["row"] == d["end_location"]["row"], "a finding spans more than one line"
            out.append((rel, d["location"]["row"], d["location"]["column"] - 1, d["end_location"]["column"] - 1))
    return sorted(out)


def _side(line: str, start: int, end: int) -> str:
    """'before' or 'after' the equals sign; asserts the span is a run of spaces touching exactly one ``=``."""
    span = line[start:end]
    assert span and span.strip(" ") == "", f"the finding span {span!r} is not a run of spaces"
    before_eq = line[end:end + 1] == "="
    after_eq = start > 0 and line[start - 1] == "="
    assert before_eq != after_eq, f"the run {span!r} does not touch exactly one '=' in {line!r}"
    return "before" if before_eq else "after"


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, *_ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production E251 census moved: a new finding is a new spaced keyword equals (close the spaces, or add a "
        f"row here on purpose); a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == 214
    assert len(_CENSUS) == 9
    assert all(n % 2 == 0 for n in _CENSUS.values()), "every spaced equals gives a before and an after finding"
    assert max(_CENSUS.values()) == _CENSUS["coaches/aram_coach.py"] == 74
    assert sum(1 for rel in _CENSUS if rel.startswith("coaches/")) == 2
    assert not [rel for rel in _CENSUS if rel.startswith("ops/fleet_kit/")], "the vendored kit carries a row"


def test_frozen_rows_are_exactly_the_named_files():
    """Counted, never edited: the frozen files that carry a row are exactly the two named here."""
    frozen = {
        "main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
        "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/__init__.py", "app/_loop.py", "app/_health_monitor.py",
        "app/_remediation.py", "app/_state_authority.py", "app/_overlay_manager.py", "app/_game_lifecycle.py",
    }
    assert {rel: n for rel, n in _CENSUS.items() if rel in frozen} == _FROZEN_ROWS
    assert sum(_FROZEN_ROWS.values()) == 44


def test_every_site_is_one_before_and_one_after_run():
    """Each source line carries exactly one run before and one run after a single ``=``: 107 + 107."""
    per_line: dict[tuple[str, int], list[str]] = defaultdict(list)
    sources: dict[str, list[str]] = {}
    for rel, row, start, end in _prod_findings():
        lines = sources.setdefault(rel, (REPO_ROOT / rel).read_text(encoding="utf-8").splitlines())
        per_line[(rel, row)].append(_side(lines[row - 1], start, end))
    assert len(per_line) == 107
    assert all(sorted(sides) == ["after", "before"] for sides in per_line.values())
    assert sum(len(sides) for sides in per_line.values()) == 214


def test_rule_is_preview_only():
    """The stable rule set reports nothing over the same files, so a preview-off run would see no site."""
    assert _ruff(sorted(_CENSUS), preview=False) == []


def test_probe_flags_spaced_keyword_equals_but_not_the_near_misses():
    """Positive control: the rule sees spaces around a keyword equals, not an ordinary assignment or a closed one."""
    src = (
        "def f(a, b = 1):\n"  # row 1: two findings (before and after the '=')
        "    return a + b\n"
        "x = f(1, b = 2)\n"  # row 3: two findings
        "y = f(1, b=2)\n"  # closed: not flagged
        "z = 1\n"  # plain assignment: not flagged
        "w = (z == 1)\n"  # comparison: not flagged
    )
    found = [(d["location"]["row"], d["location"]["column"] - 1, d["end_location"]["column"] - 1)
             for d in _ruff(["--stdin-filename", "probe.py", "-"], stdin=src)]
    lines = src.splitlines()
    assert [f[0] for f in found] == [1, 1, 3, 3]
    assert [_side(lines[f[0] - 1], f[1], f[2]) for f in found] == ["before", "after", "before", "after"]
    with pytest.raises(AssertionError):
        _side("a  b", 1, 3)  # a space run that touches no '=' is not a keyword equals shape
