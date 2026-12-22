"""S144-P-849 - ruff ANN201 (a public function with no return type annotation) is pinned as an exact production census.

Measured 2026-11-12 with ``ruff --isolated --target-version py39 --select ANN201`` over every tracked ``.py`` that is
not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite:
466 findings in 133 files (re-pinned at the s180 repo landing; one rule, so one row per file). ``ruff.toml`` selects only E, F, I, UP, B and BLE, so the
flake8-annotations family never runs for this rule; its siblings ANN002 / ANN003 (S144-P-801), ANN204 (S144-P-774) and
ANN205 / ANN206 (S144-P-760) each have a census, ANN201 had none. It is a stable rule (no preview flag is needed).

What the sites are, so a reader does not have to re-derive them:

- Ruff anchors one finding on the NAME token of a ``def`` (or ``async def``) that has no ``->`` annotation, on the
  ``def`` line. 464 are plain ``def`` and 2 are ``async def``; 413 are module-level functions and 53 are methods.
- 413 contain a ``return <value>`` of their own and 53 never return a value; 10 hold a ``yield`` in their own body (9 of
  them are in the 53, a generator and not a missing ``-> None``; 1 also returns a value); 7 are decorated.
- Three FROZEN files carry rows (``lcu/lcu_client.py`` 11, ``app/__init__.py`` 2, ``main.py`` 1): counted, never
  edited, pinned by name. Two cross-repo byte-pinned files carry one row each (``ops/loop/slots.py``,
  ``ops/loop/winmutex.py``): counted, never edited. No row sits in the packaging-owned ``ops/launcher`` tree.
- ``ops/loop/loop_controller.py`` (43), ``tools/stop_claim_gate.py`` (21), ``docs/_rescore/aggregation_sweep.py`` (15)
  and ``tools/truth_gate.py`` (13, tied with the two ``docs/_rsc_score`` calibrators) carry the most.

The sites are counted, not annotated, on purpose: a return annotation is a signature change that has to be exactly
right at each of 466 functions (many return a dict shaped by a data file), the repo does not run a type checker over
production code, and a wrong annotation is worse than none. A NEW finding is a new unannotated public function:
annotate it, or add a row here on purpose.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_is_the_pinned_def_shape`` re-reads every finding against the parsed source (the span is the
  function name, the function has no ``returns`` and a public name) and pins the sync / async, method / function,
  generator, decorated and returns-a-value splits, so a site cannot change shape under a count that happens to stay
  level.

Test code is not pinned. The run uses NO config (``--isolated``).
"""
from __future__ import annotations

import ast
import importlib.util
import json
import subprocess
import sys
import tomllib
from collections import Counter, defaultdict
from collections.abc import Iterator
from functools import lru_cache
from itertools import groupby
from operator import attrgetter
from pathlib import Path
from typing import NamedTuple

import pytest

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("ruff") is None,
    reason="ruff is not importable by this interpreter",
)

_RULE = "ANN201"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "app/__init__.py": 2,
    "core/build_order_precompute.py": 1,
    "core/build_planner/coherence.py": 1,
    "core/carry_benchmarks.py": 1,
    "core/carry_share.py": 2,
    "core/champion_info_overrides.py": 1,
    "core/cohort_baseline.py": 1,
    "core/corpus_hygiene.py": 1,
    "core/district_fusion.py": 1,
    "core/game_host.py": 1,
    "core/game_window.py": 1,
    "core/lcu_pool.py": 1,
    "core/match_db.py": 1,
    "core/math_core.py": 1,
    "core/mia_reachability.py": 1,
    "core/minimap_blob_detect.py": 1,
    "core/minimap_districts.py": 5,
    "core/minimap_identity.py": 1,
    "core/minimap_presence.py": 4,
    "core/mode_capabilities.py": 1,
    "core/obs_publisher.py": 2,
    "core/opening_tendency.py": 1,
    "core/provider_cascade.py": 1,
    "core/recycle_bin.py": 1,
    "core/replay_analysis.py": 1,
    "core/replay_camera.py": 6,
    "core/replay_roster.py": 1,
    "core/replay_seek.py": 1,
    "core/resolved_wr.py": 1,
    "core/riot_api.py": 2,
    "core/rofl_archive.py": 9,
    "core/safe_coach_output.py": 1,
    "core/vision_atlas_precompute.py": 9,
    "core/vision_profiles.py": 1,
    "core/vision_region_atlas.py": 8,
    "core/vision_template_match.py": 4,
    "core/zoi_field.py": 1,
    "core/zoi_influence.py": 2,
    "dashboard/routes_loadout.py": 1,
    "dashboard/routes_recordings.py": 2,
    "dashboard/routes_vision_calibrator.py": 2,
    "docs/_rescore/aggregation_sweep.py": 15,
    "docs/_rescore/band_recompute.py": 9,
    "docs/_rescore/tally.py": 7,
    "docs/_rsc_score/calibrate.py": 13,
    "docs/_rsc_score/calibrate_rep.py": 13,
    "game_reader/mode_router.py": 1,
    "item_advisor.py": 7,
    "lcu/lcu_client.py": 11,
    "lib/wiki_consent.py": 2,
    "main.py": 1,
    "mc/handler.py": 1,
    "modules/cache_engine.py": 11,
    "ops/audit/ds_latency_probe.py": 1,
    "ops/audit/ds_perm_swarm/dsv5_lean_probe.py": 2,
    "ops/audit/lolmath_ds_sweep/g2_remeasure_probe.py": 7,
    "ops/audit/lolmath_ds_sweep/gen_md.py": 8,
    "ops/audit/opponent_prior_gonogo.py": 1,
    "ops/audit/p0_inventory.py": 1,
    "ops/audit/p3c23_token_equiv.py": 3,
    "ops/audit/p3c24_token_equiv.py": 1,
    "ops/loop/adjudicator.py": 8,
    "ops/loop/claude_stub.py": 2,
    "ops/loop/done_sentinel.py": 2,
    "ops/loop/executor.py": 3,
    "ops/loop/fleet_route.py": 2,
    "ops/loop/lane_backoff.py": 1,
    "ops/loop/lane_model_log.py": 4,
    "ops/loop/lane_progress.py": 3,
    "ops/loop/lane_run_ledger.py": 2,
    "ops/loop/loop_controller.py": 43,
    "ops/loop/proc_tree.py": 1,
    "ops/loop/queue_loop.py": 1,
    "ops/loop/slots.py": 1,
    "ops/loop/usage_cause.py": 7,
    "ops/loop/winmutex.py": 1,
    "ops/migrate/e_move_helpers.py": 6,
    "performance_tracker.py": 11,
    "scripts/audit_ddragon_items.py": 1,
    "scripts/data_pipeline.py": 5,
    "scripts/discover_champion_codes.py": 2,
    "scripts/download_aram_icons.py": 1,
    "scripts/fetch_cdragon_pbe.py": 6,
    "scripts/fetch_tft_icons.py": 1,
    "scripts/repair_tft_match_rows.py": 1,
    "scripts/rewind_catchup.py": 1,
    "scripts/rewind_scraper.py": 2,
    "scripts/team_planner_sync.py": 5,
    "tft/assets/icon_cache.py": 6,
    "tft/cv/ocr_fields.py": 6,
    "tft/engine/comps.py": 1,
    "tft/rounds/schema.py": 1,
    "tft/tft_data.py": 2,
    "tft/tft_placement.py": 1,
    "tft/tft_standalone.py": 5,
    "tft/tft_state_reader.py": 1,
    "tools/aram_raw_replay.py": 1,
    "tools/bot_merge_check.py": 6,
    "tools/ds_feed_index.py": 1,
    "tools/ds_feed_watch.py": 3,
    "tools/gated_b29_window_parity.py": 1,
    "tools/gated_lx11_minimap_check.py": 3,
    "tools/hotfix_kaisa_aram_ashe_sr_item263.py": 1,
    "tools/hotfix_sibling_pollution_item269.py": 2,
    "tools/inbox_responder_runner.py": 2,
    "tools/lcu_agent.py": 1,
    "tools/live_write_tracer.py": 6,
    "tools/logger_leak_census.py": 1,
    "tools/md_guard_selector.py": 1,
    "tools/mine_event_patterns.py": 3,
    "tools/overlay_legibility_preview.py": 3,
    "tools/overlay_live_frame_probe.py": 2,
    "tools/p3_ascii_census.py": 4,
    "tools/p3_ascii_sweep.py": 4,
    "tools/perseus_sync.py": 2,
    "tools/pseudo_screen_overlay.py": 2,
    "tools/recover_match_via_match_v5.py": 2,
    "tools/repin_subagent_cli.py": 3,
    "tools/rofl_archiver.py": 3,
    "tools/session_checklist.py": 1,
    "tools/sibling_name_sweep.py": 5,
    "tools/sibling_sweep_ci.py": 1,
    "tools/stop_claim_gate.py": 21,
    "tools/tft_cv_accuracy.py": 4,
    "tools/truth_gate.py": 13,
    "tools/vision_atlas_validate.py": 4,
}

# Exact shape splits over the 465 sites.
# s201 landing merge: re-measured on the merged tree of the seven s144 lanes
_ASYNC = 2
_METHODS = 53
_RETURNS_VALUE = 402
_GENERATORS = 9
_DECORATED = 7

# The frozen rows (counted, never edited) and the cross-repo byte-pinned rows (counted, never edited).
_FROZEN = {
    "main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
    "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/__init__.py", "app/_loop.py", "app/_health_monitor.py",
    "app/_remediation.py", "app/_state_authority.py", "app/_overlay_manager.py", "app/_game_lifecycle.py",
}
_FROZEN_ROWS = {"lcu/lcu_client.py": 11, "app/__init__.py": 2, "main.py": 1}
_BYTE_PINNED_ROWS = {"ops/loop/slots.py": 1, "ops/loop/winmutex.py": 1}


def _ruff(args: list[str], stdin: str | None = None, root: Path | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    cmd = [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39", "--no-fix",
           "--no-cache", "--output-format", "json", "--select", _RULE, *args]
    proc = subprocess.run(
        cmd, cwd=root or REPO_ROOT, capture_output=True, text=True, timeout=300, input=stdin, check=False, **kwargs,
    )
    # ruff exits 1 when it reports anything; 2 is a real failure.
    assert proc.returncode in (0, 1), proc.stderr[-400:]
    return json.loads(proc.stdout)


def _is_prod(rel: str) -> bool:
    return not (rel.startswith("tests/") or "/tests/" in rel or rel.startswith(_OUT_OF_SCOPE))


@lru_cache(maxsize=1)
def _held(root: Path) -> frozenset[str]:
    """Tracked production files under ``root``, listed once and shared by this file's tests (S144-R-219)."""
    tracked = {relative_posix(p, root) for p in repo_files(root, ("*.py",))}
    held = frozenset(t for t in tracked if _is_prod(t))
    assert len(held) > 300, "the tracked-file walk returned almost nothing for production code"
    return held


class _Finding(NamedTuple):
    """The span of one ruff finding: 1-based rows and columns, as ruff reports them."""

    rel: str
    row: int
    col: int
    end_row: int
    end_col: int


@lru_cache(maxsize=1)
def _prod_findings(root: Path) -> tuple[_Finding, ...]:
    """Every production finding under ``root``, sorted by file and position.

    One ruff run serves every test of this file (S144-R-219). The result is immutable and holds positions only, and
    ``root`` is the cache key, so a scan of another tree never reads this tree's findings.
    """
    held = _held(root)
    found = _ruff(["."], root=root)
    rel_of = {name: relative_posix(Path(name), root) for name in {d["filename"] for d in found}}
    return tuple(sorted(
        _Finding(
            rel_of[d["filename"]], d["location"]["row"], d["location"]["column"],
            d["end_location"]["row"], d["end_location"]["column"],
        )
        for d in found if rel_of[d["filename"]] in held
    ))


def _own_nodes(fn: ast.AST):
    """Every node of ``fn``'s own body, not descending into a nested function, lambda or class."""
    stack = list(fn.body)
    while stack:
        node = stack.pop()
        yield node
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            continue
        stack.extend(ast.iter_child_nodes(node))


def _functions(tree: ast.Module) -> Iterator[tuple[ast.FunctionDef | ast.AsyncFunctionDef, bool, bool]]:
    """Every function of a file in one pass, with (its direct parent is a class, some ancestor is a function)."""
    stack: list[tuple[ast.AST, bool, bool]] = [(tree, False, False)]
    while stack:
        node, in_class, nested = stack.pop()
        is_function = isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        if is_function:
            yield node, in_class, nested
        below_class = isinstance(node, ast.ClassDef)
        stack.extend((child, below_class, nested or is_function) for child in ast.iter_child_nodes(node))


def _defs_by_line(tree: ast.Module) -> dict[int, list[tuple[ast.FunctionDef | ast.AsyncFunctionDef, bool, bool]]]:
    """``def`` line -> the functions on it, as ``_functions`` yields them: one pass over the file."""
    out: dict[int, list[tuple[ast.FunctionDef | ast.AsyncFunctionDef, bool, bool]]] = defaultdict(list)
    for entry in _functions(tree):
        out[entry[0].lineno].append(entry)
    return out


def test_production_census_matches_exactly():
    actual = Counter(f.rel for f in _prod_findings(REPO_ROOT))
    assert dict(actual) == _CENSUS, (
        "production census of unannotated public functions moved: a new finding is a new public function with no "
        f"return annotation (annotate it, or add a row here on purpose); a missing one means the row is stale. "
        f"actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held(REPO_ROOT)
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == 453  # s201 landing merge: re-measured on the merged tree of the seven s144 lanes
    assert len(_CENSUS) == 126
    assert not [rel for rel in _CENSUS if rel.startswith("ops/fleet_kit/")], "the vendored kit carries a row"
    assert all(n >= 1 for n in _CENSUS.values())


def test_frozen_launcher_and_byte_pinned_rows():
    """Frozen and byte-pinned files are counted by name and never edited; the launcher tree carries no row."""
    assert {rel: n for rel, n in _CENSUS.items() if rel in _FROZEN} == _FROZEN_ROWS
    assert {rel: n for rel, n in _CENSUS.items() if rel in _BYTE_PINNED_ROWS} == _BYTE_PINNED_ROWS
    assert not sorted(rel for rel in _CENSUS if rel.startswith("ops/launcher/"))


def test_every_site_is_the_pinned_def_shape():
    """Each finding is the name token of an unannotated ``def`` on its own line; the shape splits are exact."""
    n_async = n_method = n_returns = n_gen = n_deco = 0
    total = 0
    for rel, findings in groupby(_prod_findings(REPO_ROOT), key=attrgetter("rel")):
        # One parse and one index per file; both go out of use with the file (S144-R-219).
        text = (REPO_ROOT / rel).read_text(encoding="utf-8")
        lines = text.splitlines()
        defs = _defs_by_line(ast.parse(text))
        for f in findings:
            total += 1
            assert f.row == f.end_row, f"{rel}:{f.row} the finding spans lines"
            span = lines[f.row - 1][f.col - 1:f.end_col - 1]
            fns = defs.get(f.row, [])
            assert len(fns) == 1, f"{rel}:{f.row} expected exactly one def on the finding line"
            fn, in_class, _nested = fns[0]
            assert span == fn.name, f"{rel}:{f.row} the span {span!r} is not the function name {fn.name!r}"
            assert fn.returns is None, f"{rel}:{f.row} {fn.name} already carries a return annotation"
            assert not fn.name.startswith("_"), f"{rel}:{f.row} {fn.name} is not a public name"
            n_async += isinstance(fn, ast.AsyncFunctionDef)
            n_method += in_class
            n_deco += bool(fn.decorator_list)
            own = list(_own_nodes(fn))
            n_returns += any(isinstance(n, ast.Return) and n.value is not None for n in own)
            n_gen += any(isinstance(n, (ast.Yield, ast.YieldFrom)) for n in own)
    assert total == 453
    assert n_async == _ASYNC
    assert n_method == _METHODS
    assert n_returns == _RETURNS_VALUE
    assert n_gen == _GENERATORS
    assert n_deco == _DECORATED


def test_the_ann201_rule_stays_unselected():
    """Pinned as a census BECAUSE ruff.toml never selects it; if it is selected, ruff itself enforces the rule."""
    cfg = tomllib.loads((REPO_ROOT / "ruff.toml").read_text(encoding="utf-8"))
    selected = cfg["lint"]["select"]
    assert not [s for s in selected if s == "ANN" or s.startswith("ANN2")], (
        "ANN201 is selected: retire this census for the rule gate"
    )


def test_census_files_report_the_same_total_directly():
    """A run over just the census files (no walk, no filter) reports the pinned total."""
    found = _ruff(sorted(_CENSUS))
    assert len(found) == 453


def test_probe_flags_the_unannotated_public_def_but_not_the_near_misses():
    """Positive control: the rule sees the missing return annotation, not the annotated or private spellings."""
    src = (
        "def a(x):\n"  # ANN201
        "    return x\n"
        "async def b(x):\n"  # ANN201
        "    return x\n"
        "class C:\n"
        "    def m(self):\n"  # ANN201
        "        return 1\n"
        "def d(x) -> int:\n"  # clean: annotated
        "    return x\n"
        "def _e(x):\n"  # clean: private
        "    return x\n"
        "class _F:\n"
        "    def __init__(self):\n"  # clean: ANN204 covers special methods
        "        pass\n"
    )
    found = _ruff(["--stdin-filename", "probe.py", "-"], stdin=src)
    assert sorted(d["location"]["row"] for d in found) == [1, 3, 6]
