"""S144-P-842 - ruff D212 (a multi-line docstring whose summary is not on the first line) is pinned as an exact production census.

No test named D212. Measured 2026-11-12 with ``ruff --isolated --target-version py39 --select D212`` over every
tracked ``.py`` that is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and
the agent3 suite: 240 findings in 131 files. It is a STABLE rule (no ``--preview`` needed). Ruff anchors a finding on
the whole docstring literal. Every site is the FIRST statement of a module (118), a function (94) or a class (28), a
string spanning more than one line whose text begins with a newline right after the opening quotes, so the summary
sits on the second line (the D213 style); 232 use plain triple quotes and 8 a raw ``r`` prefix. 118 findings
sit at column 1 (module docstrings, the opening quotes at column 0 in source), 61 at column 5 and 61 at column 9
(methods and nested functions and classes). Fourteen files are frozen (app/__init__.py 1, app/_game_lifecycle.py 2,
app/_health_monitor.py 3, app/_loop.py 2, app/_overlay_manager.py 1, app/_remediation.py 3, app/_state_authority.py 5,
core/game_snapshot.py 12, core/log_setup.py 2, core/moon_proxy.py 2, lcu/lcu_client.py 6, main.py 1,
ops/rc_dev_runtime.py 6, ops/rc_supervisor.py 14; 60 rows): counted, never edited, pinned by name.

The sites are counted, not rewritten, on purpose: moving the summary up one line changes no behaviour, the docstring
text changes (``__doc__`` and any test or tool that quotes it), and the rewrite touches 131 files, 14 of them frozen.
A NEW finding is a new docstring in the second-line style: either start the summary on the first line
(``ruff check --isolated --target-version py39 --select D212 --fix <file>``), or add a row here on purpose.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_is_a_second_line_summary_docstring`` re-reads each finding's span against the parsed source and
  pins the owner kind, the quote prefix and the first-statement position, so a site cannot change shape under a count
  that happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``), so no ruff.toml ignore can hide a finding.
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

_RULES = "D212"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "app/__init__.py": 1,
    "app/_game_lifecycle.py": 2,
    "app/_health_monitor.py": 3,
    "app/_loop.py": 2,
    "app/_overlay_manager.py": 1,
    "app/_remediation.py": 3,
    "app/_state_authority.py": 5,
    "champion_profiles.py": 1,
    "coaches/__init__.py": 1,
    "coaches/_base_coach.py": 2,  # S144-P-1105: the dead :2999 reader docstring
    "coaches/arena_coach.py": 1,
    "coaches/champ_pool_recommender.py": 1,
    "coaches/champ_select_coach.py": 1,
    "coaches/feedback.py": 1,
    "coaches/replay_coach.py": 1,
    "coaches/sr_coach.py": 1,
    "coaches/tft_coach.py": 3,
    "coaches/voice_coach.py": 1,
    "composition_advisor.py": 5,
    "core/aftergame_summary.py": 1,
    "core/augment_external_source.py": 1,
    "core/augment_recommender.py": 1,
    "core/base_worker.py": 1,
    "core/benchmarks.py": 1,
    "core/carry_benchmarks.py": 1,
    "core/coach_trace.py": 1,
    "core/coaching_data_lock.py": 1,
    "core/coaching_timestamps.py": 2,
    "core/config_validator.py": 4,
    "core/cost_tracker.py": 1,
    "core/death_recap.py": 1,
    "core/decision_detector.py": 1,
    "core/draft_elo.py": 1,
    "core/draft_elo_db.py": 1,
    "core/feature_policy.py": 8,
    "core/game_host.py": 1,
    "core/game_snapshot.py": 12,
    "core/hotkeys.py": 2,
    "core/live_session_recorder.py": 1,
    "core/liveclient_cache.py": 1,
    "core/local_hosts.py": 1,
    "core/log_retention.py": 1,
    "core/log_rotation.py": 1,
    "core/log_setup.py": 2,
    "core/match_db.py": 1,
    "core/match_metrics.py": 1,
    "core/mayhem_augment_source.py": 1,
    "core/metric_streamer.py": 1,
    "core/metrics_cache.py": 7,
    "core/moon_proxy.py": 2,
    "core/obs_publisher.py": 1,
    "core/polled_json.py": 1,
    "core/prom_metrics.py": 1,
    "core/prompt_sanitize.py": 1,
    "core/replay_history.py": 1,
    "core/resource_manager.py": 3,
    "core/shaper.py": 2,
    "core/smoothed_rates.py": 1,
    "core/sr_aram_worker.py": 1,
    "core/tft_worker.py": 6,
    "core/theme.py": 1,
    "core/version.py": 1,
    "core/vision_routing.py": 1,
    "core/vision_tesseract.py": 1,
    "core/vision_tracker.py": 1,
    "game_reader/poller.py": 1,
    "game_reader/snapshot_normalizer.py": 4,
    "item_advisor.py": 1,
    "lcu/lcu_client.py": 6,
    "lcu/lcu_postgame_collector.py": 5,
    "lcu/lcu_pregame.py": 5,
    "lcu/lcu_rune_writer.py": 8,
    "main.py": 1,
    "modes/shared_vision.py": 1,
    "modules/cache_engine.py": 1,
    "ops/rc_dev_runtime.py": 6,
    "ops/rc_incident_log.py": 2,
    "ops/rc_self_monitor.py": 1,
    "ops/rc_state_validator.py": 1,
    "ops/rc_supervisor.py": 14,
    "ops/rc_transactional_deploy.py": 1,
    "overlay.py": 1,
    "performance_tracker.py": 1,
    "role_profiles.py": 1,
    "scripts/audit_ddragon_items.py": 1,
    "scripts/build_carry_benchmarks.py": 1,
    "scripts/build_champ_kda.py": 1,
    "scripts/build_champion_benchmarks.py": 1,
    "scripts/champion_drift_alerts.py": 1,
    "scripts/data_pipeline.py": 2,
    "scripts/db_size_monitor.py": 1,
    "scripts/discover_champion_codes.py": 1,
    "scripts/download_aram_icons.py": 1,
    "scripts/extract_champion_profiles.py": 1,
    "scripts/fetch_external_tft_meta.py": 1,
    "scripts/precommit_msg_check.py": 1,
    "scripts/precommit_pycompile.py": 1,
    "scripts/repair_match_db_column_types.py": 1,
    "scripts/repair_tft_match_rows.py": 1,
    "scripts/retrofill_match_metrics.py": 1,
    "scripts/wakeup_prune.py": 1,
    "tft/assets/icon_cache.py": 1,
    "tft/placement_aggregator.py": 4,
    "tft/tft_coach_engine.py": 1,
    "tft/tft_data.py": 1,
    "tft/tft_final_board.py": 1,
    "tft/tft_live_analysis.py": 1,
    "tft/tft_ocr_reader.py": 4,
    "tft/tft_pbe_data.py": 1,
    "tft/tft_placement.py": 1,
    "tft/tft_prompt.py": 1,
    "tft/tft_roll_odds.py": 1,
    "tft/tft_set.py": 1,
    "tft/tft_state_reader.py": 2,
    "tools/bootstrap_env_check.py": 1,
    "tools/calibrate_vision.py": 1,
    "tools/daemon_slayer_extract.py": 1,
    "tools/dev_cli.py": 3,
    "tools/keybind_listener.py": 1,
    "tools/lcu_agent.py": 1,
    "tools/liveclient_relay.py": 1,
    "tools/match_monitor.py": 1,
    "tools/overlay_legibility_preview.py": 1,
    "tools/pseudo_screen_overlay.py": 1,
    "tools/replay_session.py": 1,
    "tools/run_packaged_smoke.py": 1,
    "tools/run_phase2_perf.py": 1,
    "tools/run_phase2_smoke.py": 1,
    "tools/run_phase3_snapshot_regressions.py": 1,
    "tools/screen_agent.py": 1,
    "tools/validate_loadouts.py": 1,
}

# The frozen files that carry a row (CLAUDE.md "Frozen files"): counted, never edited.
_FROZEN_ROWS = {
    "app/__init__.py": 1, "app/_game_lifecycle.py": 2, "app/_health_monitor.py": 3, "app/_loop.py": 2,
    "app/_overlay_manager.py": 1, "app/_remediation.py": 3, "app/_state_authority.py": 5,
    "core/game_snapshot.py": 12, "core/log_setup.py": 2, "core/moon_proxy.py": 2, "lcu/lcu_client.py": 6,
    "main.py": 1, "ops/rc_dev_runtime.py": 6, "ops/rc_supervisor.py": 14,
}
_OWNERS = {"Module": 118, "FunctionDef": 93, "ClassDef": 28}
_PREFIXES = {'"""': 231, 'r"""': 8}
_COLUMNS = {0: 118, 4: 60, 8: 61}


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    cmd = [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39", "--no-fix",
           "--no-cache", "--output-format", "json", "--select", _RULES, *args]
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


def _prod_findings() -> list[tuple[str, int, int, int, int, str]]:
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"], d["location"]["column"] - 1, d["end_location"]["row"],
                        d["end_location"]["column"] - 1, d["message"]))
    return sorted(out)


def _docstring_owner(tree: ast.AST, row: int, col: int):
    """The (owner, first statement) whose docstring literal starts at (row, col), or None."""
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        first = node.body[0] if node.body else None
        if (isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str) and first.lineno == row and first.col_offset == col):
            return node, first
    return None


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, *_ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production D212 census moved: a new finding is a new second-line-summary docstring (start the summary "
        f"on the first line, or add a row here on purpose); a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    assert sum(_CENSUS.values()) == 239
    assert len(_CENSUS) == 131
    assert sum(1 for n in _CENSUS.values() if n == 1) == 99
    assert max(_CENSUS.values()) == 14
    assert sum(1 for rel in _CENSUS if rel.startswith("tools/")) == 17
    assert sum(n for rel, n in _CENSUS.items() if rel.startswith("tools/")) == 19
    assert sum(1 for rel in _CENSUS if rel.startswith("core/")) == 46
    assert sum(n for rel, n in _CENSUS.items() if rel.startswith("core/")) == 85
    assert not [rel for rel in _CENSUS if rel.startswith("ops/fleet_kit/")], "the vendored kit carries a row"


def test_frozen_rows_are_exactly_the_named_files():
    frozen = {
        "main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
        "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/__init__.py", "app/_loop.py", "app/_health_monitor.py",
        "app/_remediation.py", "app/_state_authority.py", "app/_overlay_manager.py", "app/_game_lifecycle.py",
    }
    assert {rel: n for rel, n in _CENSUS.items() if rel in frozen} == _FROZEN_ROWS
    assert sum(_FROZEN_ROWS.values()) == 60


def test_every_site_is_a_second_line_summary_docstring():
    trees: dict[str, tuple[ast.AST, list[str]]] = {}
    owners: Counter = Counter()
    prefixes: Counter = Counter()
    columns: Counter = Counter()
    total = 0
    for rel, row, col, end_row, end_col, message in _prod_findings():
        assert message == "Multi-line docstring summary should start at the first line", (rel, row, message)
        if rel not in trees:
            source = (REPO_ROOT / rel).read_text(encoding="utf-8")
            trees[rel] = (ast.parse(source), source.splitlines())
        tree, lines = trees[rel]
        found = _docstring_owner(tree, row, col)
        assert found is not None, f"{rel}:{row}: no first-statement docstring starts at column {col}"
        owner, first = found
        assert (first.end_lineno, first.end_col_offset) == (end_row, end_col), f"{rel}:{row}: span is not the literal"
        assert end_row > row, f"{rel}:{row}: the docstring is a single line"
        text = first.value.value
        assert text.lstrip(" \t").startswith("\n"), f"{rel}:{row}: the summary is not on the second line"
        opening = lines[row - 1][col:]
        prefix = opening[: 4 if opening.startswith("r") else 3]
        owners[type(owner).__name__] += 1
        prefixes[prefix] += 1
        columns[col] += 1
        total += 1
    assert total == 239
    assert dict(owners) == _OWNERS
    assert dict(prefixes) == _PREFIXES
    assert dict(columns) == _COLUMNS


def test_probe_flags_second_line_summary_but_not_first_line_or_single_line():
    src = (
        '"""Module summary.\n'  # first-line summary: not flagged
        '\n'
        'More text.\n'
        '"""\n'
        '\n'
        'def a():\n'
        '    """\n'  # rows 7-9: flagged (function, summary on the second line)
        '    Summary on the second line.\n'
        '    """\n'
        '\n'
        'def b():\n'
        '    """One line."""\n'  # single line: not flagged
        '\n'
        'class C:\n'
        '    r"""\n'  # rows 15-17: flagged (class, raw prefix)
        '    Summary.\n'
        '    """\n'
        '\n'
        '    def m(self):\n'
        '        """Summary first.\n'  # not flagged
        '\n'
        '        Body.\n'
        '        """\n'
    )
    found = sorted((d["location"]["row"], d["location"]["column"], d["end_location"]["row"])
                   for d in _ruff(["--stdin-filename", "probe.py", "-"], stdin=src))
    assert found == [(7, 5, 9), (15, 5, 17)]
    tree = ast.parse(src)
    owner, _first = _docstring_owner(tree, 7, 4)
    assert isinstance(owner, ast.FunctionDef) and owner.name == "a"
    owner, _first = _docstring_owner(tree, 15, 4)
    assert isinstance(owner, ast.ClassDef) and owner.name == "C"
    assert _docstring_owner(tree, 20, 8) is not None, "a first-line-summary docstring is still a first statement"
