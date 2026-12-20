"""S144-P-827 - ruff E272 (multiple spaces before a keyword, a preview rule) is pinned as an exact production census.

Measured 2026-11-12 with ``ruff --isolated --preview --target-version py39 --select E272`` over every tracked ``.py`` that
is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 130
findings in 28 files, and no test named the rule. It is preview-only: the stable rule set reports nothing, so this is the
only place the sites are watched. Ruff anchors a finding on the run of spaces itself, all on one line. Every site is a
column-alignment run of two or more spaces directly before a keyword, with a non-space character before the run: the
keyword split is ``lambda`` (51), ``or`` (22), ``return`` (17), ``if`` (11), ``import`` (10), ``else`` (7), ``in`` (5),
``is`` (2), ``not`` (2), ``for`` (2) and ``and`` (1). They are dict values lined up on a lambda, an aligned ``from .x
import`` block, an aligned ``return`` and the like. Three of the files are frozen (app/__init__.py, app/_game_lifecycle.py
and ops/rc_supervisor.py, 10 rows): counted, never edited, pinned by name.

The sites are counted, not rewritten, on purpose: ``a  or b`` and ``a or b`` parse identically, so the rewrite gains no
behaviour, it would undo deliberate alignment in 28 files, and 3 of them are frozen. A NEW finding is a new aligned
keyword: either single-space it, or add a row here on purpose.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_is_a_space_run_before_a_keyword`` re-reads each finding's source span and pins the keyword split, so
  a site cannot change shape under a count that happens to stay level.

Ruff version (S144-P-874): this census is a fact about ruff 0.17.3, the CI pin. The global ruff 0.15.22 also counts
``True`` / ``False`` / ``None`` after an alignment run as keywords (287 findings in 58 files) and reds this file; that
is the wrong ruff, not drift, so the pin is NOT moved to it. Run it under the 0.17.3 environment.

Test code is not pinned. The run uses NO config (``--isolated``).

Re-pinned at the s197 true-audit landing to the merged tree: 128 findings in 28 files (counts quoted above are
earlier measurements; the pinned constants below are authoritative).

S144-T-3145 (coaches/loadout_resolver.py went clean): 126 findings in 27 files.
"""
from __future__ import annotations

import importlib.util
import json
import re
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

_RULES = "E272"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "app/__init__.py": 6,
    "app/_game_lifecycle.py": 1,
    "coach_integration/_sr_prompt.py": 3,
    "coaches/aram_coach.py": 17,
    "coaches/arena_coach.py": 15,
    "coaches/brawl_coach.py": 8,
    "coaches/experimental_builder.py": 3,
    "coaches/sr_user_builds.py": 2,
    "core/defensive_picks.py": 1,
    "core/metrics_cache.py": 7,
    "core/smoothed_rates_101qq.py": 1,
    "core/tft_worker.py": 2,
    "core/vision_routing.py": 8,
    "dashboard/_state_builder.py": 3,
    "dashboard/builders_last_match.py": 2,
    "dashboard/routes_replay_events.py": 2,
    "dashboard/routes_sr_draft.py": 5,
    "game_reader/snapshot_normalizer.py": 6,
    "lcu/snapshot_shape.py": 1,
    "modules/cache_engine.py": 8,
    "ops/rc_incident_log.py": 10,
    "ops/rc_supervisor.py": 3,
    "tools/ds_matchdb_mcp_server.py": 1,
    "tools/lcu_agent.py": 3,
    "tools/run_phase2_perf.py": 3,
}

# The frozen files that carry a row: counted, never edited.
_FROZEN_ROWS = {"app/__init__.py": 6, "app/_game_lifecycle.py": 1, "ops/rc_supervisor.py": 3}

# s201 landing merge: re-measured on the merged tree of the seven s144 lanes
_KEYWORDS = {
    "lambda": 51, "or": 14, "return": 17, "if": 10, "import": 10, "else": 7,
    "in": 5, "is": 2, "not": 2, "for": 2, "and": 1,
}
_KEYWORD_AFTER = re.compile(r"[A-Za-z_]+")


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


def _keyword(source: str, row: int, start: int, end: int) -> str:
    """The keyword after the finding span; asserts the span is 2+ spaces after a non-space character."""
    line = source.splitlines()[row - 1]
    span = line[start:end]
    assert len(span) >= 2 and span.strip(" ") == "", f"row {row}: the finding span {span!r} is not a run of 2+ spaces"
    assert start > 0 and not line[start - 1].isspace(), f"row {row}: the run is leading indentation, not an alignment run"
    found = _KEYWORD_AFTER.match(line[end:])
    assert found, f"row {row}: nothing that reads as a keyword follows the run"
    return found.group(0)


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, *_ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production E272 census moved: a new finding is a new aligned keyword (single-space it, or add a row "
        f"here on purpose); a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == 121
    assert len(_CENSUS) == 25
    assert sum(_KEYWORDS.values()) == 121
    assert max(_CENSUS.values()) == _CENSUS["coaches/aram_coach.py"] == 17
    assert sum(1 for rel in _CENSUS if rel.startswith("coaches/")) == 5
    assert sum(1 for rel in _CENSUS if rel.startswith("tools/")) == 3
    assert not [rel for rel in _CENSUS if rel.startswith("ops/fleet_kit/")], "the vendored kit carries a row"


def test_frozen_rows_are_exactly_the_named_files():
    """Counted, never edited: the frozen files that carry a row are exactly the three named here."""
    frozen = {
        "main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
        "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/__init__.py", "app/_loop.py", "app/_health_monitor.py",
        "app/_remediation.py", "app/_state_authority.py", "app/_overlay_manager.py", "app/_game_lifecycle.py",
    }
    assert {rel: n for rel, n in _CENSUS.items() if rel in frozen} == _FROZEN_ROWS
    assert sum(_FROZEN_ROWS.values()) == 10


def test_every_site_is_a_space_run_before_a_keyword():
    """Each finding is an alignment run of spaces before a keyword; the keyword split is pinned."""
    words: Counter = Counter()
    sources: dict[str, str] = {}
    for rel, row, start, end in _prod_findings():
        source = sources.setdefault(rel, (REPO_ROOT / rel).read_text(encoding="utf-8"))
        words[_keyword(source, row, start, end)] += 1
    assert dict(words) == _KEYWORDS


def test_rule_is_preview_only():
    """The stable rule set reports nothing over the same files, so a preview-off run would see no site."""
    assert _ruff(sorted(_CENSUS), preview=False) == []


def test_probe_flags_aligned_keywords_but_not_the_near_misses():
    """Positive control: the rule sees a multi-space run before a keyword, not a single space, an operator or indent."""
    src = (
        "a = 1\n"
        "x = a  if a else 2\n"  # row 2: flagged (before 'if')
        "x = a if a  else 2\n"  # row 3: flagged (before 'else')
        "x = a if a else 2\n"  # single spaces: not flagged
        "x = a  + 1\n"  # operator, not a keyword (E222): not flagged
        "if a:\n"
        "    x = lambda  y: y\n"  # row 7: flagged (the run follows 'lambda'; E271)
        "x = {1:    lambda: 1}\n"  # row 8: flagged (before 'lambda')
    )
    found = [(d["location"]["row"], d["location"]["column"] - 1, d["end_location"]["column"] - 1)
             for d in _ruff(["--stdin-filename", "probe.py", "-"], stdin=src)]
    assert [f[0] for f in found] == [2, 3, 8]
    assert [_keyword(src, *f) for f in found] == ["if", "else", "lambda"]
    with pytest.raises(AssertionError):
        _keyword("    return 1\n", 1, 0, 4)  # leading indentation would fail the shape test
