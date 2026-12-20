"""S144-P-831 - ruff E225 (missing whitespace around an operator, a preview rule) is pinned as an exact production census.

Measured 2026-11-12 with ``ruff --isolated --preview --target-version py39 --select E225`` over every tracked ``.py``
that is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 330
findings on 204 source lines in 8 files, and no test named the rule. It is preview-only: the stable rule set reports
nothing, so this is the only place the sites are watched. Ruff anchors one finding on the operator token. Every site is
one of eight operators written with no space on at least one side: ``=`` (222), ``>=`` (38), ``+=`` (34), ``<=`` (14),
``==`` (9), ``<`` (7), ``>`` (4) and ``!=`` (2). 325 sites have no space on EITHER side (``a=1``, ``x>=2``), 4 lack the
space on the right only and 1 on the left only. Three files carry almost all of it, compact one-line-per-statement code:
performance_tracker.py 167, tft/tft_live_analysis.py 118 and tft/tft_state_reader.py 40; core/hot_reload.py,
core/recycle_bin.py, dashboard/routes_ban_suggestions.py, ops/loop/lane_launcher.py and tft/tft_coach_engine.py carry one
each. No frozen file carries a row.

The sites are counted, not rewritten, on purpose: ``a=1`` and ``a = 1`` parse identically, so the rewrite gains no
behaviour and is churn over 8 files (a 300-site reformat of two compact modules). A NEW finding is a new unspaced
operator: either add the spaces, or add a row here on purpose.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_is_an_unspaced_operator`` re-reads each finding's source span and pins the operator split and the
  spacing split, so a site cannot change shape under a count that happens to stay level.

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

_RULES = "E225"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count (one per unspaced operator token).
_CENSUS = {
    "core/hot_reload.py": 1,
    "core/recycle_bin.py": 1,
    "dashboard/routes_ban_suggestions.py": 1,
    "ops/loop/lane_launcher.py": 1,
    "performance_tracker.py": 164,
    "tft/tft_coach_engine.py": 1,
    "tft/tft_live_analysis.py": 116,
    "tft/tft_state_reader.py": 40,
}

# s201 landing merge: re-measured on the merged tree of the seven s144 lanes
_OPERATORS = {"=": 217, ">=": 38, "+=": 34, "<=": 14, "==": 9, "<": 7, ">": 4, "!=": 2}
# (space before the operator, space after it) -> sites.
_SPACING = {(False, False): 320, (True, False): 4, (False, True): 1}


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
    return not (rel.startswith("tests/") or "/tests/" in rel or rel.startswith(_OUT_OF_SCOPE))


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


def _shape(line: str, start: int, end: int) -> tuple[str, bool, bool]:
    """(operator, space before, space after); asserts the span is an operator with a missing space on a side."""
    op = line[start:end]
    assert op in _OPERATORS, f"the finding span {op!r} is not one of the pinned operators in {line!r}"
    before = start > 0 and line[start - 1] == " "
    after = end < len(line) and line[end] == " "
    assert not (before and after), f"the operator {op!r} is spaced on both sides in {line!r}"
    return op, before, after


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, *_ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production E225 census moved: a new finding is a new unspaced operator (add the spaces, or add a row "
        f"here on purpose); a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == 325
    assert len(_CENSUS) == 8
    assert sum(_OPERATORS.values()) == 325
    assert sum(_SPACING.values()) == 325
    assert max(_CENSUS.values()) == _CENSUS["performance_tracker.py"] == 164
    # Three compact modules carry 325 of the 330; the other five carry one site each.
    big = {"performance_tracker.py", "tft/tft_live_analysis.py", "tft/tft_state_reader.py"}
    assert sum(n for rel, n in _CENSUS.items() if rel in big) == 320
    assert sorted(n for rel, n in _CENSUS.items() if rel not in big) == [1, 1, 1, 1, 1]
    assert not [rel for rel in _CENSUS if rel.startswith("ops/fleet_kit/")], "the vendored kit carries a row"


def test_no_frozen_file_carries_a_row():
    """Counted, never edited: none of the frozen files appears in the census, so nothing here needs an approval."""
    frozen = {
        "main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
        "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/__init__.py", "app/_loop.py", "app/_health_monitor.py",
        "app/_remediation.py", "app/_state_authority.py", "app/_overlay_manager.py", "app/_game_lifecycle.py",
    }
    assert not frozen.intersection(_CENSUS)


def test_every_site_is_an_unspaced_operator():
    """Each finding is one of the 8 operators with no space on at least one side: the operator and spacing splits."""
    sources: dict[str, list[str]] = {}
    ops: Counter = Counter()
    spacing: Counter = Counter()
    lines: set[tuple[str, int]] = set()
    for rel, row, start, end in _prod_findings():
        src = sources.setdefault(rel, (REPO_ROOT / rel).read_text(encoding="utf-8").splitlines())
        op, before, after = _shape(src[row - 1], start, end)
        ops[op] += 1
        spacing[(before, after)] += 1
        lines.add((rel, row))
    assert dict(ops) == _OPERATORS
    assert dict(spacing) == _SPACING
    assert len(lines) == 199, "the sites no longer sit on 199 source lines"


def test_rule_is_preview_only():
    """The stable rule set reports nothing over the same files, so a preview-off run would see no site."""
    assert _ruff(sorted(_CENSUS), preview=False) == []


def test_probe_flags_unspaced_operators_but_not_the_near_misses():
    """Positive control: the rule sees an unspaced operator, not a spaced one, a keyword equals or a star-arg."""
    src = (
        "a=1\n"  # row 1: unspaced assignment, flagged
        "b = 2\n"  # spaced: not flagged
        "c = a>=b\n"  # row 3: unspaced comparison, flagged
        "d = f(x=1)\n"  # keyword argument equals: not flagged
        "e = (a<b)\n"  # row 5: unspaced comparison, flagged
        "a+=1\n"  # row 6: unspaced augmented assignment, flagged
        "def g(*args, **kw):\n"
        "    return args\n"
    )
    found = [(d["location"]["row"], d["location"]["column"] - 1, d["end_location"]["column"] - 1)
             for d in _ruff(["--stdin-filename", "probe.py", "-"], stdin=src)]
    lines = src.splitlines()
    assert [f[0] for f in found] == [1, 3, 5, 6]
    assert [_shape(lines[f[0] - 1], f[1], f[2])[0] for f in found] == ["=", ">=", "<", "+="]
    with pytest.raises(AssertionError):
        _shape("a = 1", 2, 3)  # a spaced operator is not a finding shape
