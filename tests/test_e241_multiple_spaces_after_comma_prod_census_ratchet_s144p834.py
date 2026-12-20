"""S144-P-834 - ruff E241 (multiple spaces after a comma, a preview rule) is pinned as an exact production census.

Measured 2026-11-12 with ``ruff --isolated --preview --target-version py39 --select E241`` over every tracked ``.py`` that
is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 634
findings in 56 files on 524 source lines (re-pinned at the s180 repo landing), and no test named the rule. It is preview-only: the stable rule set reports
nothing, so this is the only place the sites are watched. Ruff anchors a finding on the run of spaces itself, all on one
line. Every site is a column-alignment run of two or more spaces directly after a comma, with real code following it on
the same line: the character after the run is a quote (366), a name (163), a digit (98) or an opening bracket (7). They
are the columns of a table-shaped literal (a dict of short rows, a tuple of tuples, an argument list lined up under the
one above). Four of the files are frozen (app/_health_monitor.py, lcu/lcu_client.py, main.py and ops/rc_supervisor.py, 25
rows): counted, never edited, pinned by name.

The sites are counted, not rewritten, on purpose: ``(1,  2)`` and ``(1, 2)`` parse identically, so the rewrite gains no
behaviour, it would undo deliberate column alignment across 56 files, and 4 of them are frozen. A NEW finding is a new
aligned column: either single-space it, or add a row here on purpose.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_is_a_space_run_after_a_comma`` re-reads each finding's source span and pins the line total and the
  class of the character after the run, so a site cannot change shape under a count that happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``).

Re-pinned at the s197 true-audit landing to the merged tree: 632 findings in 55 files (counts quoted above are
earlier measurements; the pinned constants below are authoritative).
S144-R-92: -1, 631 findings on 521 lines. ``tft/tft_vision_reader.py`` ``_CROP_REGIONS`` lost its HP column row.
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

_RULES = "E241"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/agent2_backend/file_ingest.py": 14,
    "agents/daemon_slayer/stats.py": 37,
    "app/_health_monitor.py": 1,
    "coach_integration/_profiles.py": 5,
    "coach_integration/enemy_stats.py": 8,
    "coaches/adaptation_hint_temporal.py": 4,
    "coaches/aram_coach.py": 21,
    "coaches/arena_coach.py": 20,
    "coaches/brawl_coach.py": 14,
    "coaches/sr_draft_profile.py": 25,
    "core/coach_registry.py": 6,
    "core/config_validator.py": 3,
    "core/decision_detector.py": 3,
    "core/event_callouts.py": 11,
    "core/match_metrics.py": 100,
    "core/metric_streamer.py": 2,
    "core/metrics_cache.py": 3,
    "core/mode_capabilities.py": 1,
    "core/resource_manager.py": 1,
    "core/vision_tesseract.py": 5,
    "dashboard/_state_builder.py": 3,
    "dashboard/builders_lcu_enrich.py": 4,
    "dashboard/routes_archetype.py": 3,
    "dashboard/routes_coach.py": 10,
    "dashboard/routes_diag.py": 8,
    "dashboard/routes_dictionary.py": 3,
    "dashboard/routes_history.py": 4,
    "dashboard/routes_loadout.py": 4,
    "dashboard/routes_lobby_aux.py": 2,
    "dashboard/routes_sr_draft.py": 3,
    "dashboard/routes_state.py": 16,
    "dashboard/routes_static.py": 16,
    "dashboard/routes_team_context.py": 1,
    "game_reader/mode_router.py": 4,
    "game_reader/snapshot_normalizer.py": 19,
    "item_advisor.py": 6,
    "lcu/lcu_client.py": 21,
    "main.py": 2,
    "ops/rc_self_monitor.py": 8,
    "ops/rc_supervisor.py": 1,
    "scripts/rewind_scraper.py": 19,
    "tft/tft_coach_engine.py": 21,
    "tft/tft_data.py": 6,
    "tft/tft_state_reader.py": 20,
    "tft/tft_vision_reader.py": 4,
    "tools/bootstrap_env_check.py": 28,
    "tools/champion_loadout_align.py": 23,
    "tools/champion_loadout_autogen.py": 11,
    "tools/cost_health_watchdog.py": 11,
    "tools/dev_cli.py": 2,
    "tools/lcu_agent.py": 1,
    "tools/run_phase2_perf.py": 4,
    "tools/strip_smart_quotes.py": 14,
}

# The frozen files that carry a row: counted, never edited.
_FROZEN_ROWS = {"app/_health_monitor.py": 1, "lcu/lcu_client.py": 21, "main.py": 2, "ops/rc_supervisor.py": 1}

# Class of the character right after the run of spaces.
# s201 landing merge: re-measured on the merged tree of the seven s144 lanes
_AFTER = {"quote": 350, "name": 132, "digit": 97, "open": 7}
_SITE_LINES = 496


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


def _after_class(source: str, row: int, start: int, end: int) -> str:
    """Class of the character after the finding span; asserts the span is 2+ spaces directly after a comma."""
    line = source.splitlines()[row - 1]
    span = line[start:end]
    assert len(span) >= 2 and span.strip(" ") == "", f"row {row}: the finding span {span!r} is not a run of 2+ spaces"
    assert start > 0 and line[start - 1] == ",", f"row {row}: the run does not directly follow a comma"
    assert end < len(line) and not line[end].isspace(), f"row {row}: no code follows the run on the line"
    ch = line[end]
    if ch in "\"'":
        return "quote"
    if ch.isdigit():
        return "digit"
    if ch.isalpha() or ch == "_":
        return "name"
    if ch in "([{":
        return "open"
    return "other"


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, *_ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production E241 census moved: a new finding is a new aligned column (single-space it, or add a row "
        f"here on purpose); a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == 586
    assert len(_CENSUS) == 53
    assert sum(_AFTER.values()) == 586
    assert max(_CENSUS.values()) == _CENSUS["core/match_metrics.py"] == 100
    assert sum(1 for rel in _CENSUS if rel.startswith("tools/")) == 8
    assert sum(1 for rel in _CENSUS if rel.startswith("dashboard/")) == 13
    assert not [rel for rel in _CENSUS if rel.startswith("ops/fleet_kit/")], "the vendored kit carries a row"


def test_frozen_rows_are_exactly_the_named_files():
    """Counted, never edited: the frozen files that carry a row are exactly the four named here."""
    frozen = {
        "main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
        "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/__init__.py", "app/_loop.py", "app/_health_monitor.py",
        "app/_remediation.py", "app/_state_authority.py", "app/_overlay_manager.py", "app/_game_lifecycle.py",
    }
    assert {rel: n for rel, n in _CENSUS.items() if rel in frozen} == _FROZEN_ROWS
    assert sum(_FROZEN_ROWS.values()) == 25


def test_every_site_is_a_space_run_after_a_comma():
    """Each finding is an alignment run of spaces after a comma; the line total and the after-class split are pinned."""
    classes: Counter = Counter()
    lines: set[tuple[str, int]] = set()
    sources: dict[str, str] = {}
    for rel, row, start, end in _prod_findings():
        source = sources.setdefault(rel, (REPO_ROOT / rel).read_text(encoding="utf-8"))
        classes[_after_class(source, row, start, end)] += 1
        lines.add((rel, row))
    assert dict(classes) == _AFTER
    assert len(lines) == _SITE_LINES


def test_rule_is_preview_only():
    """The stable rule set reports nothing over the same files, so a preview-off run would see no site."""
    assert _ruff(sorted(_CENSUS), preview=False) == []


def test_probe_flags_aligned_columns_but_not_the_near_misses():
    """Positive control: the rule sees a multi-space run after a comma, not a single space, a colon or indent."""
    src = (
        "a = (1,  2)\n"  # row 1: flagged
        "b = (1, 2)\n"  # single space: not flagged
        "c = {'k':  1}\n"  # colon, not a comma (E241 is comma-only): not flagged
        "d = [1,    'x',     (3,)]\n"  # row 4: flagged twice
        "e = f(\n"
        "    1,\n"  # leading indentation after a newline: not flagged
        ")\n"
    )
    found = [(d["location"]["row"], d["location"]["column"] - 1, d["end_location"]["column"] - 1)
             for d in _ruff(["--stdin-filename", "probe.py", "-"], stdin=src)]
    assert [f[0] for f in found] == [1, 4, 4]
    assert [_after_class(src, *f) for f in found] == ["digit", "quote", "open"]
    with pytest.raises(AssertionError):
        _after_class("x = (1,)  \n", 1, 6, 8)  # a trailing run has no code after it
