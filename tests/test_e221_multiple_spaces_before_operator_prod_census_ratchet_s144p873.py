"""S144-P-873 - ruff E221 (multiple spaces before an operator, a preview rule) is pinned as an exact production census.

Measured 2026-11-13 with ``ruff --isolated --preview --target-version py39 --select E221`` over every tracked ``.py`` that
is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 1305
findings in 84 files (re-pinned at the s180 repo landing), and no test named the rule (its siblings E222, E241, E251, E272 and E226 each have a pin). It is
preview-only: the stable rule set reports nothing, so this is the only place the sites are watched. Ruff anchors a
finding on the run of spaces itself, all on one line. Every site is a column-alignment run of two or more spaces
directly before an operator, with a non-space character before the run: the operator split is ``=`` (1292), ``+=`` (6),
``*`` (4) and ``/`` (3). They are the ``NAME   = value`` blocks lined up on the equals sign. Eleven of the
files are frozen (app/__init__.py, app/_game_lifecycle.py, app/_health_monitor.py, app/_state_authority.py,
core/game_snapshot.py, core/log_setup.py, core/moon_proxy.py, lcu/lcu_client.py, main.py, ops/rc_dev_runtime.py and
ops/rc_supervisor.py, 367 rows): counted, never edited, pinned by name.
S144-P-1128 re-pinned 1310 -> 1309 (``=`` 1297 -> 1296): an aligned spell-id constant nothing read
left lcu/lcu_rune_writer.py (7 -> 6 rows; pinned gone by tests/test_dead_module_constants_s144p1101.py).
S144-P-1257 re-pinned 1309 -> 1305 (``=`` 1296 -> 1292): the four aligned config reads in core/obs_publisher.py
OBSPublisher._async_loop went when the loop moved onto core.obs_frame_source.loop_settings (6 -> 2 rows).
S144-P-1390 re-pinned 1296 -> 1294 (``=`` 1283 -> 1281): two aligned url reads left scripts/data_pipeline.py
cmd_runes (17 -> 15 rows).

The sites are counted, not rewritten, on purpose: ``a   = 1`` and ``a = 1`` parse identically, so the rewrite gains no
behaviour, it would undo deliberate alignment in 84 files, and 11 of them are frozen. A NEW finding is a new aligned
operator: either single-space it, or add a row here on purpose.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_is_a_space_run_before_an_operator`` re-reads each finding's source span and pins the operator split,
  so a site cannot change shape under a count that happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``).

Re-pinned at the s197 true-audit landing to the merged tree: 1305 findings in 84 files (counts quoted above are
earlier measurements; the pinned constants below are authoritative).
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

_RULES = "E221"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "app/__init__.py": 25,
    "app/_game_lifecycle.py": 13,
    "app/_health_monitor.py": 4,
    "app/_state_authority.py": 1,
    "champion_profiles.py": 10,
    "coach_integration/_coach.py": 13,
    "coach_integration/_sr_prompt.py": 40,
    "coach_integration/enemy_stats.py": 8,
    "coaches/_base_coach.py": 18,
    "coaches/aram_coach.py": 63,
    "coaches/arena_coach.py": 53,
    "coaches/brawl_coach.py": 28,
    "coaches/champ_pool_recommender.py": 2,
    "coaches/loadout_resolver.py": 3,
    "coaches/sr_user_builds.py": 3,
    "coaches/tft_coach.py": 4,
    "composition_advisor.py": 20,
    "core/archetype_picks.py": 4,
    "core/config_validator.py": 8,
    "core/cost_tracker.py": 31,
    "core/decision_detector.py": 12,
    "core/defensive_picks.py": 4,
    "core/enemy_aware_stats.py": 3,
    "core/feature_policy.py": 23,
    "core/game_snapshot.py": 179,
    "core/log_setup.py": 2,
    "core/metrics_cache.py": 28,
    "core/moon_proxy.py": 12,
    "core/obs_publisher.py": 2,
    "core/replay_history.py": 2,
    "core/resource_manager.py": 3,
    "core/sr_aram_worker.py": 14,
    "core/tft_worker.py": 10,
    "dashboard/_handler.py": 1,
    "dashboard/_liveclient.py": 8,
    "dashboard/builders.py": 1,
    "dashboard/builders_home.py": 2,
    "dashboard/builders_last_match.py": 10,
    "dashboard/builders_lcu_enrich.py": 15,
    "dashboard/routes_adaptive_summoners.py": 10,
    "dashboard/routes_last_match.py": 2,
    "dashboard/routes_loadout.py": 11,
    "dashboard/routes_pickban.py": 3,
    "dashboard/routes_replay_events.py": 3,
    "dashboard/routes_sr_draft.py": 4,
    "dashboard/routes_sr_user_builds.py": 1,
    "dashboard/routes_state.py": 11,
    "game_reader/mode_router.py": 5,
    "game_reader/poller.py": 1,
    "game_reader/snapshot_normalizer.py": 52,
    "lcu/lcu_client.py": 6,
    "lcu/lcu_postgame_collector.py": 44,
    "lcu/lcu_pregame.py": 1,
    "lcu/lcu_rune_writer.py": 6,
    "lcu/snapshot_shape.py": 2,
    "main.py": 5,
    "modes/shared_vision.py": 8,
    "ops/rc_dev_runtime.py": 51,
    "ops/rc_incident_log.py": 17,
    "ops/rc_self_monitor.py": 76,
    "ops/rc_state_validator.py": 15,
    "ops/rc_supervisor.py": 69,
    "ops/rc_transactional_deploy.py": 5,
    "scripts/build_champ_kda.py": 2,
    "scripts/champion_drift_alerts.py": 4,
    "scripts/data_pipeline.py": 15,
    "scripts/rewind_scraper.py": 25,
    "scripts/team_planner_sync.py": 2,
    "tft/tft_coach_engine.py": 39,
    "tft/tft_state_reader.py": 1,
    "tft/tft_vision_reader.py": 1,
    "tools/bootstrap_env_check.py": 6,
    "tools/champion_loadout_align.py": 5,
    "tools/daemon_slayer_build_orders_generate.py": 4,
    "tools/hotkey_listener.py": 16,
    "tools/lcu_agent.py": 12,
    "tools/match_monitor.py": 5,
    "tools/run_phase2_perf.py": 10,
    "tools/run_phase2_smoke.py": 4,
    "tools/run_phase3_snapshot_regressions.py": 2,
    "tools/screen_agent.py": 11,
    "vision_server/_config.py": 7,
}

# The frozen files that carry a row: counted, never edited.
_FROZEN_ROWS = {
    "app/__init__.py": 25,
    "app/_game_lifecycle.py": 13,
    "app/_health_monitor.py": 4,
    "app/_state_authority.py": 1,
    "core/game_snapshot.py": 179,
    "core/log_setup.py": 2,
    "core/moon_proxy.py": 12,
    "lcu/lcu_client.py": 6,
    "main.py": 5,
    "ops/rc_dev_runtime.py": 51,
    "ops/rc_supervisor.py": 69,
}

# s201 landing merge: re-measured on the merged tree of the seven s144 lanes
_OPERATORS = {"=": 1246, "+=": 10, "*": 2, "/": 3}
_OPERATOR_AFTER = re.compile(r"[^\sA-Za-z0-9_(\[{\"']+")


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


def _operator(source: str, row: int, start: int, end: int) -> str:
    """The operator after the finding span; asserts the span is 2+ spaces after a non-space character."""
    line = source.splitlines()[row - 1]
    span = line[start:end]
    assert len(span) >= 2 and span.strip(" ") == "", f"row {row}: the finding span {span!r} is not a run of 2+ spaces"
    assert start > 0 and not line[start - 1].isspace(), f"row {row}: the run is leading indentation, not an alignment run"
    found = _OPERATOR_AFTER.match(line[end:])
    assert found, f"row {row}: nothing that reads as an operator follows the run"
    return found.group(0)


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, *_ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production E221 census moved: a new finding is a new aligned operator (single-space it, or add a row "
        f"here on purpose); a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == 1261
    assert len(_CENSUS) == 82
    assert sum(_OPERATORS.values()) == 1261
    assert max(_CENSUS.values()) == _CENSUS["core/game_snapshot.py"] == 179
    assert sum(1 for rel in _CENSUS if rel.startswith("coaches/")) == 8
    assert sum(1 for rel in _CENSUS if rel.startswith("tools/")) == 10
    assert not [rel for rel in _CENSUS if rel.startswith("ops/fleet_kit/")], "the vendored kit carries a row"


def test_frozen_rows_are_exactly_the_named_files():
    """Counted, never edited: the frozen files that carry a row are exactly the eleven named here."""
    frozen = {
        "main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
        "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/__init__.py", "app/_loop.py", "app/_health_monitor.py",
        "app/_remediation.py", "app/_state_authority.py", "app/_overlay_manager.py", "app/_game_lifecycle.py",
    }
    assert {rel: n for rel, n in _CENSUS.items() if rel in frozen} == _FROZEN_ROWS
    assert sum(_FROZEN_ROWS.values()) == 367
    assert len(_FROZEN_ROWS) == 11


def test_every_site_is_a_space_run_before_an_operator():
    """Each finding is an alignment run of spaces before an operator; the operator split is pinned."""
    ops: Counter = Counter()
    sources: dict[str, str] = {}
    for rel, row, start, end in _prod_findings():
        source = sources.setdefault(rel, (REPO_ROOT / rel).read_text(encoding="utf-8"))
        ops[_operator(source, row, start, end)] += 1
    assert dict(ops) == _OPERATORS


def test_rule_is_preview_only():
    """The stable rule set reports nothing over the same files, so a preview-off run would see no site."""
    assert _ruff(sorted(_CENSUS), preview=False) == []


def test_probe_flags_aligned_operators_but_not_the_near_misses():
    """Positive control: the rule sees a multi-space run before an operator, not a single space, a keyword or indent."""
    src = (
        "a = 1\n"
        "bb  = 2\n"  # row 2: flagged (before '=')
        "a   += 1\n"  # row 3: flagged (before '+=')
        "c = a   * 2\n"  # row 4: flagged (before '*')
        "d = a + 1\n"  # single spaces: not flagged
        "e = a  if a else 2\n"  # keyword, not an operator (E272): not flagged
        "if a:\n"
        "    f = 3\n"  # leading indentation: not flagged
    )
    found = [(d["location"]["row"], d["location"]["column"] - 1, d["end_location"]["column"] - 1)
             for d in _ruff(["--stdin-filename", "probe.py", "-"], stdin=src)]
    assert [f[0] for f in found] == [2, 3, 4]
    assert [_operator(src, *f) for f in found] == ["=", "+=", "*"]
    with pytest.raises(AssertionError):
        _operator("    x = 1\n", 1, 0, 4)  # leading indentation would fail the shape test
