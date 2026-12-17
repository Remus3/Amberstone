"""S144-P-843 - ruff E231 (missing whitespace after ``,`` ``:`` or ``;``, a preview rule) is pinned as an exact production census.

No test named E231. Measured 2026-11-12 with ``ruff --isolated --preview --target-version py39 --select E231`` over
every tracked ``.py`` that is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit``
and the agent3 suite: 1252 findings on 356 source lines in 35 files. It is preview-only: the stable rule set reports
nothing, so this is the only place the sites are watched. Ruff anchors one finding on the single punctuation
character that lacks a space after it: ``,`` (945), ``:`` (240) or ``;`` (67). The character that follows is a double
quote (730), a letter (347), a digit (104), a single quote (22), ``(`` (17), ``_`` (13), ``[`` (11) or ``{`` (8).
Three compact modules carry 979 of the sites (performance_tracker.py 372, tft/tft_live_analysis.py 490 and
tft/tft_state_reader.py 117); the other 32 files carry 273. Two files are frozen (app/_game_lifecycle.py 9 and
lcu/lcu_client.py 3; 12 rows): counted, never edited, pinned by name.

The sites are counted, not rewritten, on purpose: ``f(a,b)`` and ``f(a, b)`` parse identically, so the rewrite
gains no behaviour and is churn over 35 files, two of them frozen and three of them compact one-line-per-statement
modules that other lanes also touch. A NEW finding is a new unspaced punctuation character: either add the space,
or add a row here on purpose.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_is_an_unspaced_punctuation_character`` re-reads each finding's source span and pins the
  character split and the following-character split, so a site cannot change shape under a count that stays level.

Test code is not pinned. The run uses NO config (``--isolated``).

Re-pinned at the s197 true-audit landing to the merged tree: 1248 findings in 33 files (counts quoted above are
earlier measurements; the pinned constants below are authoritative).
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

_RULES = "E231"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count (one per unspaced punctuation character).
_CENSUS = {
    "agents/daemon_slayer/stats.py": 1,
    "app/_game_lifecycle.py": 9,
    "coach_integration/_profiles.py": 1,
    "coaches/adaptation_hint_champion.py": 1,
    "coaches/aram_coach.py": 3,
    "coaches/arena_coach.py": 4,
    "coaches/brawl_coach.py": 10,
    "coaches/sr_draft_profile.py": 1,
    "coaches/tft_coach.py": 49,
    "core/aftergame_summary.py": 8,
    "core/match_metrics.py": 6,
    "core/metric_streamer.py": 1,
    "dashboard/builders_last_match.py": 2,
    "dashboard/routes_static.py": 1,
    "game_reader/mode_router.py": 1,
    "game_reader/snapshot_normalizer.py": 62,
    "lcu/lcu_client.py": 3,
    "lcu/lcu_postgame_collector.py": 1,
    "ops/audit/item_ah_drift_check.py": 5,
    "ops/audit/lolmath_ds_sweep/g2_remeasure_probe.py": 26,
    "ops/audit/lolmath_ds_sweep/gen_md.py": 34,
    "ops/loop/loop_controller.py": 2,
    "ops/rc_incident_log.py": 2,
    "performance_tracker.py": 365,
    "scripts/fetch_cdragon_pbe.py": 5,
    "scripts/probe_missing_codes.py": 1,
    "scripts/rewind_scraper.py": 20,
    "tft/tft_coach_engine.py": 1,
    "tft/tft_live_analysis.py": 490,
    "tft/tft_state_reader.py": 117,
    "tools/ds_cross_eval/aggregate.py": 4,
    "tools/match_monitor.py": 4,
    "tools/validate_loadouts.py": 1,
}

_CHARACTERS = {",": 935, ":": 239, ";": 67}
# The character right after the unspaced punctuation, bucketed: letters and digits collapse to a class name.
_FOLLOWERS = {'"': 726, "alpha": 344, "digit": 104, "'": 18, "(": 17, "_": 13, "[": 11, "{": 8}
_FROZEN = {
    "main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
    "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/__init__.py", "app/_loop.py", "app/_health_monitor.py",
    "app/_remediation.py", "app/_state_authority.py", "app/_overlay_manager.py", "app/_game_lifecycle.py",
}
_COMPACT = {"performance_tracker.py", "tft/tft_live_analysis.py", "tft/tft_state_reader.py"}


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


def _follower(ch: str) -> str:
    return "alpha" if ch.isalpha() else "digit" if ch.isdigit() else ch


def _shape(line: str, start: int, end: int) -> tuple[str, str]:
    """(punctuation, bucketed following character); asserts the span is one punctuation char with no space after."""
    assert end == start + 1, f"the finding span is not one character in {line!r}"
    punct = line[start:end]
    assert punct in _CHARACTERS, f"the finding span {punct!r} is not one of the pinned characters in {line!r}"
    assert end < len(line) and line[end] != " ", f"the {punct!r} is followed by a space or the line end in {line!r}"
    return punct, _follower(line[end])


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, *_ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production E231 census moved: a new finding is a new unspaced punctuation character (add the space, or "
        f"add a row here on purpose); a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    # Three compact modules carry 979 of the 1252; the other 32 files carry 273.
    # S144-T-2624 (cycle 642): coaches/experimental_builder.py went clean (-2, two ",'" sites).
    assert sum(_CENSUS.values()) == 1241
    assert len(_CENSUS) == 33
    assert sum(_CHARACTERS.values()) == 1241
    assert sum(_FOLLOWERS.values()) == 1241
    assert max(_CENSUS.values()) == _CENSUS["tft/tft_live_analysis.py"] == 490
    # Three compact modules carry 979 of the 1248; the other 30 files carry 269.
    assert sum(n for rel, n in _CENSUS.items() if rel in _COMPACT) == 972
    assert sum(n for rel, n in _CENSUS.items() if rel not in _COMPACT) == 269
    assert not [rel for rel in _CENSUS if rel.startswith("ops/fleet_kit/")], "the vendored kit carries a row"


def test_frozen_rows_are_counted_and_pinned_by_name():
    """Counted, never edited: exactly two frozen files carry rows (12 findings), so nothing here needs an approval."""
    assert {rel: n for rel, n in _CENSUS.items() if rel in _FROZEN} == {"app/_game_lifecycle.py": 9, "lcu/lcu_client.py": 3}


def test_every_site_is_an_unspaced_punctuation_character():
    """Each finding is one `,` `:` or `;` with no space after it: the character, follower and line splits."""
    sources: dict[str, list[str]] = {}
    chars: Counter = Counter()
    followers: Counter = Counter()
    lines: set[tuple[str, int]] = set()
    for rel, row, start, end in _prod_findings():
        src = sources.setdefault(rel, (REPO_ROOT / rel).read_text(encoding="utf-8").splitlines())
        punct, follower = _shape(src[row - 1], start, end)
        chars[punct] += 1
        followers[follower] += 1
        lines.add((rel, row))
    assert dict(chars) == _CHARACTERS
    assert dict(followers) == _FOLLOWERS
    assert len(lines) == 350, "the sites no longer sit on 354 source lines"


def test_rule_is_preview_only():
    """The stable rule set reports nothing over the same files, so a preview-off run would see no site."""
    assert _ruff(sorted(_CENSUS), preview=False) == []


def test_probe_flags_unspaced_punctuation_but_not_the_near_misses():
    """Positive control: the rule sees an unspaced comma, colon or semicolon, not a spaced one or a slice."""
    src = (
        "a = f(1,2)\n"  # row 1: unspaced comma, flagged
        "b = f(1, 2)\n"  # spaced: not flagged
        'c = {"k":1}\n'  # row 3: unspaced dict colon, flagged
        "d = [1, 2, 3][1:2]\n"  # a slice colon: not flagged
        "e = 1;f = 2\n"  # row 5: unspaced semicolon, flagged
    )
    found = [(d["location"]["row"], d["location"]["column"] - 1, d["end_location"]["column"] - 1)
             for d in _ruff(["--stdin-filename", "probe.py", "-"], stdin=src)]
    lines = src.splitlines()
    assert [f[0] for f in found] == [1, 3, 5]
    assert [_shape(lines[f[0] - 1], f[1], f[2]) for f in found] == [(",", "digit"), (":", "digit"), (";", "alpha")]
    with pytest.raises(AssertionError):
        _shape("f(1, 2)", 3, 4)  # a spaced comma is not a finding shape
