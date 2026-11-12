"""S144-P-782 - ruff E701 / E702 (several statements on one line) are pinned as exact production censuses.

Measured 2026-11-12 with ``ruff --isolated --target-version py39 --select E701`` / ``E702`` over every tracked ``.py``
that is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite:
378 E701 sites in 39 files and 239 E702 sites in 24 files, and neither rule had a ratchet (E703, a trailing semicolon,
measures zero). Every site is a hand-compacted one-liner, not a bug.

- E701 (a colon followed by a statement on the same line): the finding sits on the ``:`` and the first statement of
  the block starts on that line. 225 are the body of an ``if`` / ``elif``, 19 are an ``else:`` body, 78 are an
  ``except`` handler body, 54 are a ``try:`` body and 2 are a ``with`` body. No ``for`` / ``while`` / ``def`` /
  ``class`` one-liner exists.
- E702 (a semicolon between statements): the finding sits on the ``;`` and the statement before it ends, and the one
  after it starts, on that line as siblings of one block.

Expanding 617 lines in 49 modules (14 files carry both rules) changes no behaviour and would churn blame for nothing, and 59 E701 plus 23 E702
sites are in frozen modules (``app/__init__.py``, ``app/_game_lifecycle.py``, ``app/_state_authority.py``,
``core/log_setup.py``, ``lcu/lcu_client.py``) that no lane edits, so the sites are counted, not rewritten.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row. A NEW one-line compound statement or semicolon is a new
  finding: put it on its own lines, or add a row here on purpose.
- ``test_every_e701_site_is_a_colon_before_a_block`` and ``test_every_e702_site_is_a_semicolon_between_siblings`` read
  the source character at each finding position and the AST around it, and pin the E701 owner split and the E702
  sibling shape, so a site cannot change kind under a count that happens to stay level.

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

_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")
_BLOCK_FIELDS = ("body", "orelse", "finalbody")

# repo-relative file -> exact production finding count, per rule.
_E701 = {
    "app/__init__.py": 15,
    "app/_game_lifecycle.py": 31,
    "app/_state_authority.py": 9,
    "coach_integration/_sr_prompt.py": 9,
    "coaches/brawl_coach.py": 2,
    "coaches/experimental_builder.py": 6,
    "coaches/tft_coach.py": 3,
    "core/defensive_picks.py": 13,
    "core/liveclient_cache.py": 2,
    "core/log_setup.py": 2,
    "core/metrics_cache.py": 2,
    "core/sr_aram_worker.py": 4,
    "core/tft_worker.py": 4,
    "core/vision_tracker.py": 2,
    "dashboard/_handler.py": 2,
    "dashboard/_liveclient.py": 1,
    "dashboard/_state_builder.py": 4,
    "dashboard/routes_loadout.py": 5,
    "dashboard/routes_replay_events.py": 3,
    "game_reader/snapshot_normalizer.py": 39,
    "lcu/lcu_client.py": 2,
    "lcu/lcu_postgame_collector.py": 2,
    "lcu/lcu_rune_writer.py": 2,
    "modules/cache_engine.py": 14,
    "ops/audit/lolmath_ds_sweep/g2_remeasure_probe.py": 7,
    "ops/audit/lolmath_ds_sweep/gen_md.py": 14,
    "performance_tracker.py": 73,
    "scripts/build_champion_benchmarks.py": 1,
    "scripts/data_pipeline.py": 14,
    "scripts/db_size_monitor.py": 4,
    "scripts/patch_champion.py": 5,
    "scripts/probe_missing_codes.py": 2,
    "scripts/team_planner_sync.py": 2,
    "tft/tft_coach_engine.py": 8,
    "tft/tft_live_analysis.py": 33,
    "tft/tft_state_reader.py": 24,
    "tools/lcu_agent.py": 10,
    "tools/match_monitor.py": 1,
    "tools/run_phase2_perf.py": 2,
}

_E702 = {
    "app/__init__.py": 8,
    "app/_game_lifecycle.py": 15,
    "coach_integration/_coach.py": 1,
    "coaches/adaptation_hint_temporal.py": 6,
    "dashboard/builders.py": 5,
    "dashboard/builders_home.py": 4,
    "dashboard/routes_diag.py": 15,
    "dashboard/routes_loadout.py": 6,
    "dashboard/routes_state.py": 5,
    "dashboard/routes_static.py": 7,
    "ops/audit/lolmath_ds_sweep/g2_remeasure_probe.py": 9,
    "ops/audit/lolmath_ds_sweep/gen_md.py": 10,
    "ops/loop/claude_stub.py": 1,
    "ops/loop/loop_controller.py": 2,
    "performance_tracker.py": 56,
    "scripts/cache_ddragon_assets.py": 2,
    "scripts/data_pipeline.py": 4,
    "scripts/db_size_monitor.py": 2,
    "scripts/probe_missing_codes.py": 4,
    "scripts/team_planner_sync.py": 3,
    "tft/tft_live_analysis.py": 43,
    "tft/tft_state_reader.py": 17,
    "tools/lcu_agent.py": 1,
    "tools/run_phase2_perf.py": 13,
}

# E701 owner split: (owning node type, block field) of the statement that follows the colon.
_E701_OWNERS = {
    ("If", "body"): 225,
    ("ExceptHandler", "body"): 78,
    ("Try", "body"): 54,
    ("If", "orelse"): 19,
    ("With", "body"): 2,
}


def _ruff(rule: str, args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39", "--no-fix",
         "--no-cache", "--output-format", "json", "--select", rule, *args],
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


def _prod_findings(rule: str) -> list[tuple[str, int, int]]:
    """(file, 1-based row, 0-based column) of every production finding of ``rule``."""
    held = _held()
    out = []
    for d in _ruff(rule, ["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"], d["location"]["column"] - 1))
    return sorted(out)


def _source_char(lines: list[str], row: int, col: int) -> str:
    return lines[row - 1][col]


def _owners_after_colon(tree: ast.Module, row: int, col: int) -> list[tuple[str, str]]:
    """(owner type, field) of every block whose first statement starts on ``row`` right of ``col``."""
    found = []
    for parent in ast.walk(tree):
        for field in _BLOCK_FIELDS:
            block = getattr(parent, field, None)
            if isinstance(block, list) and block and isinstance(block[0], ast.stmt):
                first = block[0]
                if first.lineno == row and first.col_offset > col:
                    found.append((type(parent).__name__, field))
    return found


def _siblings_around(tree: ast.Module, row: int, col: int) -> int:
    """Number of adjacent statement pairs, in one block, that end and start on ``row`` either side of ``col``."""
    pairs = 0
    for parent in ast.walk(tree):
        for field in (*_BLOCK_FIELDS, "handlers"):
            block = getattr(parent, field, None)
            if not isinstance(block, list):
                continue
            for before, after in zip(block, block[1:]):
                if (isinstance(before, ast.stmt) and isinstance(after, ast.stmt)
                        and before.end_lineno == row and after.lineno == row
                        and before.end_col_offset <= col < after.col_offset):
                    pairs += 1
    return pairs


def test_production_e701_census_matches_exactly():
    actual = Counter(rel for rel, _, _ in _prod_findings("E701"))
    assert dict(actual) == _E701, (
        "production E701 census moved: a new one-line compound statement is a real finding "
        f"(put the body on its own line, or add a row here on purpose), a missing one means the row is stale. actual={dict(actual)}"
    )


def test_production_e702_census_matches_exactly():
    actual = Counter(rel for rel, _, _ in _prod_findings("E702"))
    assert dict(actual) == _E702, (
        "production E702 census moved: a new semicolon-joined statement is a real finding "
        f"(one statement per line, or add a row here on purpose), a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in {*_E701, *_E702} if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert (sum(_E701.values()), len(_E701)) == (378, 39)
    assert (sum(_E702.values()), len(_E702)) == (239, 24)
    assert sum(_E701_OWNERS.values()) == 378
    assert len({*_E701, *_E702}) == 49
    assert len(_E701.keys() & _E702.keys()) == 14


def test_every_e701_site_is_a_colon_before_a_block():
    """Each E701 finding sits on a ``:`` with exactly one block opening after it on that line; the owner split holds."""
    trees: dict[str, tuple[ast.Module, list[str]]] = {}
    split: Counter = Counter()
    for rel, row, col in _prod_findings("E701"):
        if rel not in trees:
            text = (REPO_ROOT / rel).read_text(encoding="utf-8")
            trees[rel] = (ast.parse(text), text.split(chr(10)))
        tree, lines = trees[rel]
        assert _source_char(lines, row, col) == ":", f"{rel}:{row}:{col} is not a colon"
        owners = _owners_after_colon(tree, row, col)
        assert len(owners) == 1, f"{rel}:{row}:{col} opens {len(owners)} blocks on its line: {owners}"
        split[owners[0]] += 1
    assert sum(split.values()) == 378
    assert split == _E701_OWNERS


def test_every_e702_site_is_a_semicolon_between_siblings():
    """Each E702 finding sits on a ``;`` between two sibling statements that share its line."""
    trees: dict[str, tuple[ast.Module, list[str]]] = {}
    total = 0
    for rel, row, col in _prod_findings("E702"):
        if rel not in trees:
            text = (REPO_ROOT / rel).read_text(encoding="utf-8")
            trees[rel] = (ast.parse(text), text.split(chr(10)))
        tree, lines = trees[rel]
        assert _source_char(lines, row, col) == ";", f"{rel}:{row}:{col} is not a semicolon"
        assert _siblings_around(tree, row, col) == 1, f"{rel}:{row}:{col} does not join two sibling statements"
        total += 1
    assert total == 239


def test_probe_is_live():
    """The isolated run reports each shape and nothing for the multi-line form."""
    nl = chr(10)
    colon = nl.join(("def f(x):", "    if x: return 1", "    return 2", ""))
    assert [d["code"] for d in _ruff("E701", ["--stdin-filename", "probe_mod.py", "-"], stdin=colon)] == ["E701"]
    semi = nl.join(("def f(x):", "    y = x; return y", ""))
    assert [d["code"] for d in _ruff("E702", ["--stdin-filename", "probe_mod.py", "-"], stdin=semi)] == ["E702"]
    spread = nl.join(("def f(x):", "    if x:", "        return 1", "    y = x", "    return y", ""))
    assert _ruff("E701", ["--stdin-filename", "probe_mod.py", "-"], stdin=spread) == []
    assert _ruff("E702", ["--stdin-filename", "probe_mod.py", "-"], stdin=spread) == []
