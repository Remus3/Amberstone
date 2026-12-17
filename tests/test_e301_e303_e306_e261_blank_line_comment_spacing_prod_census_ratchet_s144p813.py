"""S144-P-813 - ruff E301 / E303 / E306 / E261 (blank-line and inline-comment spacing, preview rules) are pinned as exact production censuses.

Measured 2026-11-12 with ``ruff --isolated --preview --target-version py39`` over every tracked ``.py`` that is not test
code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: E301 (method with no
blank line before it) 27 findings in 3 files, E303 (too many blank lines) 10 in 7 files, E306 (nested def with no blank
line before it) 13 in 11 files, E261 (fewer than two spaces before an inline comment) 12 in 4 files, 62 in total, and
none of the four ids was named by any test. All four are preview-only: the stable rule set reports nothing over the same
files, so this is the only place the sites are watched.

The sites are counted, not rewritten. Some rows sit in frozen files (``lcu/lcu_client.py``, ``ops/rc_supervisor.py``,
``core/log_setup.py``): a drive-by whitespace edit there needs operator approval and buys nothing, so the census names
them in ``_FROZEN_ROWS`` on purpose and a frozen file gaining a row is a visible edit to that set.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- The per-site test reads each finding by AST and tokenize and checks the rule's own shape: E301 / E306 the first line of
  a def (or its first decorator) with a non-blank line directly above, directly in a class body / not in a class body;
  E303 a line preceded by more blank lines than its indent allows (two at column zero, one when indented); E261 an
  inline comment with exactly one space before it. A stray shape (a finding the rule no longer means) fails it.

A NEW finding is either a whitespace slip to fix or another deliberate layout (add a row here on purpose). Test code is
not pinned. The run uses NO config (``--isolated``).

Re-pinned at the s181 merge to the merged tree (E261 12, E301 27, E303 9, E306 14); counts quoted above are the original measurement, the pinned constants below are authoritative.

Re-pinned at the s197 true-audit landing to the merged tree: 63 findings in 4 files (counts quoted above are
earlier measurements; the pinned constants below are authoritative).
"""
from __future__ import annotations

import ast
import importlib.util
import io
import json
import subprocess
import sys
import tokenize
from collections import Counter
from pathlib import Path

import pytest

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("ruff") is None,
    reason="ruff is not importable by this interpreter",
)

_RULES = "E301,E303,E306,E261"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# rule -> repo-relative file -> exact production finding count.
_CENSUS = {
    "E261": {
        "agents/daemon_slayer/_effects_types.py": 1,
        "core/queue_modes.py": 9,
        "modes/shared_vision.py": 1,
        "scripts/validate_build_data.py": 1,
    },
    "E301": {
        "tft/tft_live_analysis.py": 18,
        "tft/tft_state_reader.py": 5,
        "tools/run_phase2_perf.py": 4,
    },
    "E303": {"agents/agent2_backend/win_reconcile.py": 1, "agents/daemon_slayer/ability_dps.py": 2, "lcu/lcu_client.py": 2, "lcu/lcu_rune_writer.py": 1, "ops/loop/lanes.py": 1, "ops/rc_self_monitor.py": 1, "ops/rc_supervisor.py": 2},
    "E306": {
        "agents/_supervisor_http.py": 1,
        "agents/agent4_coach_mentor/analyzer.py": 1,
        "coaches/aram_coach.py": 1,
        "core/log_setup.py": 1,
        "core/replay_history.py": 1,
        "dashboard/routes_loadout.py": 1,
        "scripts/build_champion_benchmarks.py": 1,
        "scripts/rewind_scraper.py": 1,
        "tft/tft_live_analysis.py": 1,
        "tools/drift_guard.py": 1,
        "tools/gated_lx11_minimap_check.py": 1,
        "tools/run_phase2_perf.py": 3,
    },
}

# Census rows that sit in a frozen file (CLAUDE.md frozen list): counted, never edited from a lane.
_FROZEN_ROWS = {
    ("E303", "lcu/lcu_client.py"),
    ("E303", "ops/rc_supervisor.py"),
    ("E306", "core/log_setup.py"),
}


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


def _prod_findings() -> list[tuple[str, str, int]]:
    """(rule, file, 1-based row) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((d["code"], rel, d["location"]["row"]))
    return sorted(out)


def test_production_census_matches_exactly():
    actual: dict[str, dict[str, int]] = {}
    for rule, rel, _ in _prod_findings():
        actual.setdefault(rule, {}).setdefault(rel, 0)
        actual[rule][rel] += 1
    assert actual == _CENSUS, (
        "production E301 / E303 / E306 / E261 census moved: a new finding is a whitespace slip to fix or another "
        f"deliberate layout (add a row here on purpose), a missing one means the row is stale. actual={actual}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted({rel for rows in _CENSUS.values() for rel in rows if rel not in held})
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sorted(_CENSUS) == ["E261", "E301", "E303", "E306"]
    assert [sum(rows.values()) for _, rows in sorted(_CENSUS.items())] == [12, 27, 10, 14]
    assert [len(rows) for _, rows in sorted(_CENSUS.items())] == [4, 3, 7, 12]


def test_frozen_rows_are_exactly_the_named_ones():
    """A frozen file gaining (or losing) a census row is a visible edit here, not a silent one."""
    frozen = ("main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
              "ops/rc_dev_runtime.py", "ops/rc_supervisor.py")
    rows = {(rule, rel) for rule, files in _CENSUS.items() for rel in files
            if rel in frozen or rel.startswith("app/")}
    assert rows == _FROZEN_ROWS


def _blank_run_before(lines: list[str], row: int) -> int:
    n, i = 0, row - 2  # 0-based index of the line above the 1-based row
    while i >= 0 and not lines[i].strip():
        n += 1
        i -= 1
    return n


def _def_rows_by_parent(tree: ast.AST) -> tuple[dict[int, bool], int]:
    """first-line row of every def (decorator row when decorated) -> True if its direct parent is a class body."""
    rows: dict[int, bool] = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                first = min([child.lineno] + [d.lineno for d in child.decorator_list])
                rows[first] = isinstance(parent, ast.ClassDef)
    return rows, len(rows)


def _inline_comment_one_space_rows(text: str) -> set[int]:
    """Rows holding code with an inline comment that has exactly one space before it."""
    lines = text.splitlines()
    out = set()
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        if tok.type != tokenize.COMMENT:
            continue
        row, col = tok.start
        before = lines[row - 1][:col]
        if before.strip() and before.endswith(" ") and not before.endswith("  "):
            out.add(row)
    return out


def test_every_site_has_its_rules_own_shape():
    by_file: dict[str, list[tuple[str, int]]] = {}
    for rule, rel, row in _prod_findings():
        by_file.setdefault(rel, []).append((rule, row))
    assert by_file, "no findings at all: the census would pass an empty enumeration"
    bad = []
    for rel, sites in sorted(by_file.items()):
        text = (REPO_ROOT / rel).read_text(encoding="utf-8")
        lines = text.splitlines()
        tree = ast.parse(text)
        defs, _ = _def_rows_by_parent(tree)
        one_space = _inline_comment_one_space_rows(text)
        for rule, row in sites:
            line = lines[row - 1]
            above = lines[row - 2] if row >= 2 else ""
            if rule in ("E301", "E306"):
                if row not in defs:
                    bad.append((rule, rel, row, "not the first line of a def"))
                elif not above.strip():
                    bad.append((rule, rel, row, "a blank line sits above"))
                elif not line.startswith(" "):
                    bad.append((rule, rel, row, "not indented"))
                elif (rule == "E301") != defs[row]:
                    bad.append((rule, rel, row, "parent kind does not match the rule"))
            elif rule == "E303":
                limit = 2 if not line.startswith((" ", "\t")) else 1
                if _blank_run_before(lines, row) <= limit:
                    bad.append((rule, rel, row, "blank run is within the limit"))
            elif rule == "E261" and row not in one_space:
                bad.append((rule, rel, row, "inline comment does not have exactly one space before it"))
    assert not bad, f"sites that do not have their rule's shape: {bad}"


def test_rules_are_preview_only():
    """The stable rule set reports nothing over the same files, so a preview-off run would see no site."""
    files = sorted({rel for rows in _CENSUS.values() for rel in rows})
    assert _ruff(files, preview=False) == []


def test_probe_flags_each_shape_but_not_the_near_misses():
    """Positive control: all four rules see their shapes, and skip the clean ones."""
    src = (
        "class A:\n"
        "    x = 1\n"
        "    def a(self):\n"  # E301 (row 3)
        "        y = 1\n"
        "        def inner():\n"  # E306 (row 5)
        "            return y\n"
        "\n"
        "        def clean():\n"
        "            return y\n"
        "        return inner\n"
        "\n"
        "\n"
        "    def b(self):\n"  # E303: two blanks inside a class (row 13)
        "        z = 2 # one space\n"  # E261 (row 14)
        "        w = 3  # two spaces, clean\n"
        "        return z, w\n"
        "\n"
        "\n"
        "\n"
        "def top():\n"  # E303: three blanks at column zero (row 20)
        "    return 1\n"
    )
    found = sorted((d["code"], d["location"]["row"]) for d in _ruff(["--stdin-filename", "probe.py", "-"], stdin=src))
    assert found == [("E261", 14), ("E301", 3), ("E303", 13), ("E303", 20), ("E306", 5)]
    assert Counter(code for code, _ in found) == Counter({"E261": 1, "E301": 1, "E303": 2, "E306": 1})
