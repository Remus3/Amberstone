"""S144-P-785 - ruff D101 (a public class with no docstring) is pinned as an exact production census.

Measured 2026-11-12 with ``ruff --isolated --target-version py39 --select D101`` over every tracked ``.py`` that is
not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 236
findings in 126 files (re-pinned at the s180 repo landing), and the rule had no ratchet. Every finding is the name of a module-level ``class`` statement
whose body has no docstring (ruff's D106 owns nested classes, so none is nested). The shapes, read from the AST:

- 152 are dataclasses, 14 subclass an exception, 14 are NamedTuple / TypedDict / Protocol classes and 56 are other
  plain classes (checked in that order, each class counted once).
- 28 findings are in frozen or packaged-app modules (``app/__init__.py``, ``lcu/lcu_client.py``,
  ``ops/rc_supervisor.py`` and four files under ``ops/launcher/``), so a tree-wide docstring pass would reach them;
  the sites are counted, not rewritten.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row. A NEW undocumented public production class is a new finding:
  give it a one-line docstring, or add a row here on purpose.
- ``test_every_finding_is_an_undocumented_top_level_class_and_shape_split_holds`` reads the AST at each finding
  position, so a site cannot change kind under a count that happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``).

Re-pinned at the s197 true-audit landing to the merged tree: 234 findings in 125 files (counts quoted above are
earlier measurements; the pinned constants below are authoritative).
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

_RULE = "D101"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/agent0_gatekeeper/evaluator.py": 3,
    "agents/agent1_lead/scheduler.py": 3,
    "agents/agent2_backend/file_ingest.py": 1,
    "agents/agent2_backend/pipeline/orchestrator.py": 1,
    "agents/agent2_backend/ws_server.py": 1,
    "agents/agent4_coach_mentor/analyzer.py": 1,
    "agents/agent7_context/input_parser.py": 1,
    "agents/agent7_context/ui_feedback.py": 1,
    "agents/daemon_slayer/augments.py": 1,
    "agents/daemon_slayer/beam.py": 2,
    "agents/daemon_slayer/data_loader.py": 1,
    "agents/daemon_slayer/dps.py": 1,
    "agents/daemon_slayer/ehp.py": 3,
    "agents/daemon_slayer/engine.py": 1,
    "agents/daemon_slayer/hps.py": 2,
    "agents/daemon_slayer/hybrid.py": 3,
    "agents/daemon_slayer/onhit_dps.py": 2,
    "agents/daemon_slayer/rank.py": 2,
    "agents/daemon_slayer/server.py": 1,
    "agents/daemon_slayer/stats.py": 1,
    "agents/supervisor.py": 1,
    "app/__init__.py": 1,
    "coaches/arena_coach.py": 1,
    "coaches/brawl_coach.py": 1,
    "core/augment_recommender.py": 2,
    "core/build_order.py": 1,
    "core/build_planner/relax.py": 1,
    "core/build_planner/replan.py": 3,
    "core/build_planner/scoring.py": 1,
    "core/build_planner/situational.py": 5,
    "core/coaching_payload.py": 4,
    "core/config_validator.py": 1,
    "core/corpus_hygiene.py": 1,
    "core/cost_tracker.py": 1,
    "core/daemon_slayer_client.py": 1,
    "core/data_retention.py": 1,
    "core/highlight_reel.py": 3,
    "core/league_settings.py": 1,
    "core/live_item_tape.py": 1,
    "core/match_db.py": 1,
    "core/math_core.py": 1,
    "core/meta_crawl.py": 1,
    "core/operator_notify.py": 1,
    "core/port_handoff.py": 1,
    "core/prom_metrics.py": 3,
    "core/recycle_bin.py": 1,
    "core/replay_analysis.py": 3,
    "core/replay_camera.py": 2,
    "core/replay_seek.py": 2,
    "core/resource_manager.py": 1,
    "core/self_cast_log.py": 1,
    "core/skill_point_tracker.py": 1,
    "core/sr_aram_worker.py": 2,
    "core/sr_schedule.py": 1,
    "core/tft_stage_gate.py": 2,
    "core/vod_alignment.py": 1,
    "core/vod_retention.py": 3,
    "dashboard/api_schema.py": 9,
    "docs/_rescore/tally.py": 1,
    "docs/_rsc_score/tally_ab.py": 1,
    "docs/_rsc_score/tally_cal.py": 1,
    "lcu/lcu_client.py": 1,
    "lib/game_data/build.py": 2,
    "lib/game_data/fetch.py": 1,
    "lib/game_data/replay.py": 1,
    "lib/game_data/sources.py": 1,
    "lib/http/client.py": 2,
    "lib/icons/downloader.py": 1,
    "lib/scrapers/site_b.py": 1,
    "lib/scrapers/site_d.py": 1,
    "mc/handler.py": 1,
    "modules/cache_engine.py": 1,
    "ops/audit/ds_perm_swarm/consolidate.py": 1,
    "ops/audit/ds_perm_swarm/cross_eval_loader.py": 4,
    "ops/audit/ds_perm_swarm/perm_score.py": 3,
    "ops/audit/ds_perm_swarm/win_anchor.py": 2,
    "ops/audit/item_ah_drift_check.py": 1,
    "ops/audit/item_pen_drift_check.py": 2,
    "ops/audit/item_prose_drift_check.py": 1,
    "ops/launcher/first_run.py": 2,
    "ops/launcher/service_host.py": 5,
    "ops/launcher/update_cycle.py": 1,
    "ops/launcher/updater.py": 17,
    "ops/loop/drain_waves_2_3.py": 1,
    "ops/loop/lane_backoff.py": 1,
    "ops/loop/lane_sync.py": 1,
    "ops/loop/repo_review.py": 2,
    "ops/rc_self_monitor.py": 1,
    "ops/rc_supervisor.py": 1,
    "scripts/postmortem_analyze.py": 1,
    "tft/assets/icon_cache.py": 2,
    "tft/cv/layout.py": 1,
    "tft/cv/ocr_fields.py": 4,
    "tft/cv/profile.py": 2,
    "tft/engine/comps.py": 3,
    "tft/sources/eog_file.py": 4,
    "tft/sources/tft_log.py": 1,
    "tft/tft_coach_engine.py": 1,
    "tft/tft_live_analysis.py": 1,
    "tft/tft_scouting.py": 1,
    "tft/tft_state_reader.py": 2,
    "tft/tft_vision_reader.py": 1,
    "tools/ascii_escape_py.py": 1,
    "tools/backfill_match_ingest_misattribution.py": 2,
    "tools/build_portable.py": 2,
    "tools/build_third_party_notices.py": 2,
    "tools/bytecode_hygiene.py": 2,
    "tools/champion_loadout_cleanup_pollution_item213.py": 1,
    "tools/champion_loadout_sweep_item_s8.py": 1,
    "tools/ci_impact_selector.py": 1,
    "tools/citation_audit.py": 1,
    "tools/console_flash_attribute.py": 7,
    "tools/credential_history_scan.py": 1,
    "tools/daemon_slayer_extract.py": 3,
    "tools/ddragon_mirror_refresh.py": 2,
    "tools/ignored_prune_manifest.py": 1,
    "tools/outbound_reciprocity_check.py": 1,
    "tools/ratchet_rules_union.py": 1,
    "tools/repin_subagent_cli.py": 2,
    "tools/replay_pickban_validate.py": 2,
    "tools/rm_id_registry.py": 1,
    "tools/sibling_name_sweep.py": 8,
    "tools/sibling_sweep_ci.py": 1,
    "tools/upstream_drift_check.py": 1,
    "tools/web_ascii_sweep.py": 4,
}


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39", "--no-fix",
         "--no-cache", "--output-format", "json", "--select", _RULE, *args],
        cwd=REPO_ROOT, capture_output=True, text=True, timeout=300, input=stdin, check=False, **kwargs,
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


def _prod_findings() -> list[tuple[str, int, int, str]]:
    """(file, 1-based row, 0-based column, message) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"], d["location"]["column"] - 1, d["message"]))
    return sorted(out)


def _class_at(tree: ast.Module, row: int) -> ast.ClassDef:
    """The single module-level ``class`` statement that starts on ``row``."""
    hits = [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.lineno == row]
    assert len(hits) == 1, f"no single class statement on row {row}"
    assert hits[0] in tree.body, f"class statement on row {row} is not module level"
    return hits[0]


def _kind(node: ast.ClassDef) -> str:
    bases = [ast.unparse(b) for b in node.bases]
    if any(b.endswith(("Error", "Exception")) for b in bases):
        return "exception"
    if any("Enum" in b for b in bases):
        return "enum"
    if any("dataclass" in ast.unparse(d) for d in node.decorator_list):
        return "dataclass"
    if any(b.endswith(("NamedTuple", "TypedDict", "Protocol")) for b in bases):
        return "typed"
    return "other"


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _, _, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production D101 census moved: a new undocumented public class is a real finding "
        f"(give it a one-line docstring, or add a row here on purpose), a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == 234
    assert len(_CENSUS) == 125


def test_every_finding_is_an_undocumented_top_level_class_and_shape_split_holds():
    """Each finding is a docstring-less module-level class; the kind split and the frozen / packaged count hold."""
    trees: dict[str, ast.Module] = {}
    kinds: Counter = Counter()
    positions = set()
    for rel, row, col, message in _prod_findings():
        if rel not in trees:
            trees[rel] = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))
        node = _class_at(trees[rel], row)
        assert message == "Missing docstring in public class", message
        assert ast.get_docstring(node) is None, f"{rel}:{row} has a docstring"
        assert col == node.col_offset + len("class "), f"{rel}:{row}:{col} is not on the class name"
        kinds[_kind(node)] += 1
        positions.add((rel, row))
    assert kinds == {"dataclass": 152, "other": 56, "exception": 14, "typed": 12}
    assert len(positions) == 234
    reserved = ("app/", "lcu/lcu_client.py", "ops/rc_supervisor.py", "ops/launcher/")
    assert sum(n for rel, n in _CENSUS.items() if rel.startswith(reserved)) == 28


def test_probe_is_live():
    """The isolated run reports an undocumented public class and nothing once it has a docstring."""
    nl = chr(10)
    bad = nl.join(("class Plain:", "    x = 1", ""))
    assert [d["code"] for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=bad)] == ["D101"]
    good = nl.join(("class Plain:", '    "One line."', "    x = 1", ""))
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=good) == []
