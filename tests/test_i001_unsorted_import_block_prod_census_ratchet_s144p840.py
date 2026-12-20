"""S144-P-840 - ruff I001 (an unsorted import block) is pinned as an exact production census.

ruff.toml selects the isort family (``I``) and then ignores ``I001`` with the reason "defer to a dedicated cleanup
pass", so no ruff run watches import order and no test named the rule. Measured 2026-11-12 with
``ruff --isolated --target-version py39 --select I001`` over every tracked ``.py`` that is not test code (a ``tests/``
or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 280 findings in 186 files (re-pinned at the s180 repo landing).
It is a STABLE rule (no ``--preview`` needed). 178 findings start at column 0 (a module import block) and 102 are
indented (the lazy-import idiom inside a function, or a ``try:`` import guard). Every span holds import statements,
plus 12 flag assignments and one call that a ``try:`` /
``except ImportError`` guard keeps next to its imports (app/__init__.py, app/_game_lifecycle.py,
coach_integration/_coach.py, performance_tracker.py). Seven of the files are frozen (app/__init__.py 8,
app/_game_lifecycle.py 6, main.py 4, core/moon_proxy.py 3, lcu/lcu_client.py 2, core/log_setup.py 1,
ops/rc_supervisor.py 1; 25 rows): counted, never edited, pinned by name.

The sites are counted, not rewritten, on purpose: sorting a lazy import inside a function can change which import runs
first (a cycle-breaking or side-effecting order is deliberate in this tree), 7 of the files are frozen, and a 186-file
reorder collides with every other lane. A NEW finding is a new unsorted block: either sort it
(``ruff check --isolated --select I001 --fix <file>``), or add a row here on purpose.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_is_an_import_block`` re-reads each finding's source span and pins the module-level / nested split
  and, by file, every statement in a span that is not an import.

How many imports or source rows the flagged blocks hold is NOT pinned (RM-2194). Those totals rose when an import
joined a block that was already flagged, which is no new finding: of the 26 times this file was re-pinned, they moved
with no site moving in 17. What they caught by accident and nothing here does: one block sorted while another at the
same nesting level of the same file goes unsorted, which leaves the debt where it was.

Test code is not pinned. The run uses NO config (``--isolated``), so the ruff.toml ignore cannot hide a finding.

Re-pinned at the s197 true-audit landing to the merged tree: 276 findings in 185 files (counts quoted above are
earlier measurements; the pinned constants below are authoritative).
"""
from __future__ import annotations

import ast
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

_RULES = "I001"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/_supervisor_common.py": 1,
    "agents/_supervisor_ephemeral.py": 1,
    "agents/_supervisor_http.py": 24,
    "agents/agent2_backend/file_ingest.py": 1,
    "agents/agent2_backend/pipeline/__init__.py": 1,
    "agents/agent2_backend/pipeline/orchestrator.py": 1,
    "agents/agent4_coach_mentor/__init__.py": 1,
    "agents/agent4_coach_mentor/analyzer.py": 1,
    "agents/daemon_slayer/_effects_data.py": 1,
    "agents/daemon_slayer/_effects_types.py": 1,
    "agents/daemon_slayer/_item_ability_haste.py": 1,
    "agents/daemon_slayer/_item_bonus_hp_amp.py": 1,
    "agents/daemon_slayer/_item_general_dr.py": 1,
    "agents/daemon_slayer/_item_lowhp_magic_crit.py": 1,
    "agents/daemon_slayer/_item_mana_health.py": 1,
    "agents/daemon_slayer/_item_omnivamp.py": 1,
    "agents/daemon_slayer/_item_proc_heal.py": 1,
    "agents/daemon_slayer/_item_revive.py": 1,
    "agents/daemon_slayer/_item_spell_shield_overrides.py": 1,
    "agents/daemon_slayer/_item_survival_window.py": 1,
    "agents/daemon_slayer/_item_tenacity.py": 1,
    "agents/daemon_slayer/_per_spell_cc.py": 1,
    "agents/daemon_slayer/ability_dps.py": 1,
    "agents/daemon_slayer/burst.py": 1,
    "agents/daemon_slayer/cc_conditional.py": 1,
    "agents/daemon_slayer/cli.py": 2,
    "agents/daemon_slayer/dps.py": 1,
    "agents/daemon_slayer/effects.py": 1,
    "agents/daemon_slayer/ehp.py": 2,
    "agents/daemon_slayer/fight_report.py": 1,
    "agents/daemon_slayer/hybrid.py": 1,
    "agents/daemon_slayer/server.py": 1,
    "agents/supervisor.py": 4,
    "app/__init__.py": 8,
    "app/_game_lifecycle.py": 6,
    "coach_integration/__init__.py": 1,
    "coach_integration/_coach.py": 4,
    "coach_integration/_profiles.py": 1,
    "coach_integration/_sr_prompt.py": 2,
    "coach_integration/archetype_dispatch.py": 1,
    "coaches/adaptation_hint.py": 1,
    "coaches/adaptation_hint_cli.py": 1,
    "coaches/aram_coach.py": 4,
    "coaches/arena_coach.py": 7,
    "coaches/brawl_coach.py": 4,
    "coaches/rune_pages.py": 1,
    "coaches/sr_coach.py": 1,
    "conftest.py": 1,
    "core/aram_item_interaction_context.py": 1,
    "core/archetype_picks.py": 1,
    "core/build_order_precompute.py": 3,
    "core/build_order_variants.py": 1,
    "core/coach_choices.py": 1,
    "core/config_validator.py": 1,
    "core/daemon_slayer_client.py": 1,
    "core/decision_detector.py": 1,
    "core/draft_elo.py": 1,
    "core/draft_elo_db.py": 1,
    "core/ds_coach_shadow.py": 1,
    "core/laning_scenario_precompute.py": 3,
    "core/live_session_recorder.py": 1,
    "core/log_setup.py": 1,
    "core/match_db.py": 1,
    "core/match_metrics.py": 1,
    "core/metrics_cache.py": 1,
    "core/mode_capabilities.py": 1,
    "core/moon_proxy.py": 3,
    "core/precomputed_build_coach.py": 1,
    "core/resource_manager.py": 1,
    "core/tft_worker.py": 2,
    "core/vision_atlas_precompute.py": 1,
    "core/vision_tesseract.py": 1,
    "core/vod_retention.py": 1,
    "dashboard/_deterministic_coaching.py": 1,
    "dashboard/_dispatch.py": 3,
    "dashboard/_handler.py": 2,
    "dashboard/_liveclient.py": 1,
    "dashboard/_state_builder.py": 2,
    "dashboard/builders.py": 3,
    "dashboard/builders_home.py": 1,
    "dashboard/builders_last_match.py": 1,
    "dashboard/routes_archetype.py": 1,
    "dashboard/routes_build_plan.py": 1,
    "dashboard/routes_diag.py": 2,
    "dashboard/routes_draft_score.py": 1,
    "dashboard/routes_ds_combo.py": 1,
    "dashboard/routes_history.py": 1,
    "dashboard/routes_last_match.py": 2,
    "dashboard/routes_loadout.py": 3,
    "dashboard/routes_lobby_aux.py": 1,
    "dashboard/routes_loop_status.py": 1,
    "dashboard/routes_metrics.py": 1,
    "dashboard/routes_ops_panels.py": 1,
    "dashboard/routes_peel_priority.py": 1,
    "dashboard/routes_spike_curve.py": 1,
    "dashboard/routes_state.py": 4,
    "game_reader/__init__.py": 1,
    "game_reader/snapshot_normalizer.py": 1,
    "lcu/lcu_client.py": 2,
    "lcu/lcu_pregame.py": 1,
    "lcu/lcu_rune_writer.py": 1,
    "lcu/snapshot_shape.py": 1,
    "lib/game_data/fetch.py": 1,
    "lib/icons/downloader.py": 1,
    "main.py": 4,
    "modes/shared_vision.py": 2,
    "ops/audit/ds_latency_probe.py": 1,
    "ops/audit/ds_perm_swarm/__init__.py": 1,
    "ops/audit/ds_perm_swarm/dsp10_pass2_verify.py": 1,
    "ops/audit/ds_perm_swarm/run_consolidate.py": 1,
    "ops/audit/ds_perm_swarm/run_harness.py": 1,
    "ops/loop/drain_waves_2_3.py": 1,
    "ops/rc_incident_log.py": 1,
    "ops/rc_self_monitor.py": 1,
    "ops/rc_supervisor.py": 1,
    "ops/rc_transactional_deploy.py": 1,
    "oss/win32_atomic_io/src/win32_atomic_io/__init__.py": 1,
    "performance_tracker.py": 2,
    "scripts/audit_ddragon_items.py": 2,
    "scripts/cache_ddragon_assets.py": 1,
    "scripts/data_pipeline.py": 2,
    "scripts/download_aram_icons.py": 1,
    "scripts/retrofill_match_metrics.py": 1,
    "tft/assets/icon_cache.py": 1,
    "tft/engine/compare.py": 1,
    "tft/engine/recommend.py": 1,
    "tft/rounds/ground_truth.py": 1,
    "tft/rounds/schema.py": 1,
    "tft/tft_ocr_reader.py": 1,
    "tft/tft_state_reader.py": 1,
    "tools/bootstrap_env_check.py": 1,
    "tools/build_cohort_baseline.py": 1,
    "tools/build_order_coverage.py": 1,
    "tools/build_rank_baselines.py": 1,
    "tools/champion_loadout_autogen.py": 1,
    "tools/champion_loadout_sweep_item_s8.py": 1,
    "tools/credential_history_scan.py": 1,
    "tools/daemon_slayer_build_orders_generate.py": 1,
    "tools/daemon_slayer_wiki_stats_extract.py": 1,
    "tools/dev_cli.py": 1,
    "tools/ds_cc_conditional_to_json.py": 1,
    "tools/ds_feed_watch.py": 1,
    "tools/ds_matchdb_mcp_server.py": 1,
    "tools/ds_wiki_staleness_check.py": 1,
    "tools/edit_lint_check.py": 1,
    "tools/gated_frame_readback.py": 1,
    "tools/gated_g240_ratio_spot.py": 1,
    "tools/gated_g241_ocr_native.py": 1,
    "tools/gated_g303_variant_reach.py": 1,
    "tools/gated_g426_pgr_edge.py": 1,
    "tools/gated_lx05_tape_check.py": 1,
    "tools/gated_lx07_recap_check.py": 1,
    "tools/gated_lx08_ranks_check.py": 1,
    "tools/gated_lx09_mark_check.py": 1,
    "tools/gen_state_schema.py": 1,
    "tools/inbox_responder_runner.py": 1,
    "tools/inbox_responder_spawn.py": 1,
    "tools/ladder_role_scout.py": 1,
    "tools/lcu_agent.py": 2,
    "tools/lcu_push_watcher.py": 1,
    "tools/liveclient_relay.py": 1,
    "tools/logger_leak_census.py": 1,
    "tools/migrate_abilities_nested_hp_s223.py": 1,
    "tools/mine_event_patterns.py": 1,
    "tools/p3_ascii_census.py": 1,
    "tools/pgr_event_report.py": 1,
    "tools/recover_match_via_match_v5.py": 1,
    "tools/replay_chain_watch.py": 1,
    "tools/replay_roster_pull.py": 1,
    "tools/rofl_archiver.py": 1,
    "tools/rofl_tracked_backfill.py": 1,
    "tools/run_phase2_perf.py": 3,
    "tools/screen_agent.py": 1,
    "tools/stop_claim_gate.py": 1,
    "tools/timeline_ingest.py": 1,
    "tools/validate_loadouts.py": 2,
    "vision_server/__init__.py": 1,
    "vision_server/_config.py": 1,
    "vision_server/_http.py": 1,
    "vision_server/_stats.py": 1,
    "web_dashboard.py": 1,
}

# The frozen files that carry a row: counted, never edited.
_FROZEN_ROWS = {
    "app/__init__.py": 8, "app/_game_lifecycle.py": 6, "main.py": 4, "core/moon_proxy.py": 3,
    "lcu/lcu_client.py": 2, "core/log_setup.py": 1, "ops/rc_supervisor.py": 1,
}

# file -> class of every statement inside its flagged spans that is not an import: the flag a ``try:`` /
# ``except ImportError`` guard sets beside its imports.
# Class of every top-level statement inside a finding's span.
# s185 merge: ImportFrom 949 -> 950 and _SPAN_ROWS 2534 -> 2535, RM-2168 added
# `from core.distribution import blank_spike_keys` inside the already-unsorted
# module block of dashboard/_state_builder.py (same site, one statement longer).
# s185 C34 merge: Import 452 -> 453 and _SPAN_ROWS 2535 -> 2536, C31b added
# `import os` inside the already-unsorted module block of vision_server/_http.py.
# s185 C35: ImportFrom 950 -> 952, Import 453 -> 452 and _SPAN_ROWS 2536 -> 2537, `from core import local_hosts` joined the
# already-unsorted module blocks of agents/_supervisor_common.py and vision_server/__init__.py, and
# vision_server/__init__.py dropped `import os`.
# s185 C45a: ImportFrom 952 -> 958, Import 452 -> 453 and _SPAN_ROWS 2537 -> 2544, the WA9 resolver /
# log-redaction imports joined the already-unsorted module blocks of agents/daemon_slayer/server.py,
# agents/supervisor.py, tools/lcu_agent.py, tools/liveclient_relay.py and vision_server/_config.py
# (re-derived by this file's own measure; no row moved).
# s185 C48: +4 ImportFrom / +6 rows - the main.py:40 block gained the runtime_paths import
# (operator-approved frozen edit) and the dashboard/builders.py:15 block gained three.
# s185 C49: Import +1 / +1 row, `import importlib.util` joined ops/rc_transactional_deploy.py's block
# (state_key_path loads core/runtime_paths.py by path).
# s185 C8b merge: re-derived by this file's own measure on the merged C48 + C49 tree.
# s185 C55 merge: +2 ImportFrom / +2 rows - C56 added an import to the already-unsorted
# module blocks of dashboard/_handler.py (http.HTTPStatus) and tools/lcu_agent.py
# (core.dashboard_origin); re-derived by this file's own measure, no row moved.
# s190 C1b: tft/tft_live_analysis.py (2 sites) sorted in code (ruff --select I001 --fix, that file only),
# its row dropped; pins re-measured: 277 findings in 185 files, below the pre-s189 pins.
# s144 S144-P-1103: -1 `import` line (weakref) in the core/resource_manager.py top
# import block, left unused when its never-called thread registry went; its row stays 1.
# s144 S144-P-1261: ops/loop/executor.py sorted in code (ruff --select I001 --fix, that file only)
# when its top block gained math and collections.abc; its row dropped, pins re-measured:
# ImportFrom 959 -> 955, Import 446 -> 441, _SPAN_ROWS 2533 -> 2523, 276 findings in 184 files.
# s144 S144-Q-430: +1 `from` line in the tools/stop_claim_gate.py top import
# block (rows 55-70), on purpose.
# s197 token fix: +4 ImportFrom / +4 rows - already-unsorted blocks gained the core.loopback_http import.
# s144 S144-P-02: +1 row - the tools/inbox_responder_runner.py top block (its row stays 1)
# imports one more name from tools.inbox_responder.
# S144-P-1390: +2 `from` lines and one blank row, in the scripts/data_pipeline.py top block (its row stays 2).
# S144-P-1363: +1 `import` and +1 `from` line in the agents/supervisor.py top block (its row stays 4).
# S144-P-1378: +2 `from core.jsonl_append` lines, in the agents/_supervisor_common.py and
# tools/inbox_responder_runner.py top blocks (each row stays 1).
# S144-P-1378: +4 `from core.jsonl_append` lines, in the top blocks of the four --log-file tools
# (each row stays 1).
# S144-P-1392: +1 `from collections.abc` line, in the scripts/data_pipeline.py top block (its row stays 2).
_NON_IMPORT_STATEMENTS = {
    "app/__init__.py": {"Assign": 7},
    "app/_game_lifecycle.py": {"Assign": 4},
    "coach_integration/_coach.py": {"Expr": 1},
    "performance_tracker.py": {"Assign": 1},
}
_MODULE_LEVEL = 172
_NESTED = 97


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


def _prod_findings() -> list[tuple[str, int, int, int]]:
    """(file, first 1-based row, last 1-based row, 0-based start column) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"], d["end_location"]["row"], d["location"]["column"] - 1))
    return sorted(out)


def _span_statements(source: str, first: int, last: int, col: int) -> list[str]:
    """Class names of the top-level statements in a finding's span, dedented by the block's own indent."""
    lines = source.splitlines()
    seg = [lines[first - 1][col:]]
    for line in lines[first:last]:
        seg.append(line[col:] if not line[:col].strip() else line)
    return [type(s).__name__ for s in ast.parse("\n".join(seg)).body]


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, *_ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production I001 census moved: a new finding is a new unsorted import block (sort it, or add a row "
        f"here on purpose); a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    # s201 landing merge: re-measured on the merged tree of the seven s144 lanes
    assert sum(_CENSUS.values()) == 269
    assert len(_CENSUS) == 181
    assert _MODULE_LEVEL + _NESTED == 269
    assert max(_CENSUS.values()) == _CENSUS["agents/_supervisor_http.py"] == 24
    assert sum(1 for rel in _CENSUS if rel.startswith("tools/")) == 46
    assert sum(1 for rel in _CENSUS if rel.startswith("dashboard/")) == 23
    assert not [rel for rel in _CENSUS if rel.startswith("ops/fleet_kit/")], "the vendored kit carries a row"


def test_frozen_rows_are_exactly_the_named_files():
    """Counted, never edited: the frozen files that carry a row are exactly the seven named here."""
    frozen = {
        "main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
        "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/__init__.py", "app/_loop.py", "app/_health_monitor.py",
        "app/_remediation.py", "app/_state_authority.py", "app/_overlay_manager.py", "app/_game_lifecycle.py",
    }
    assert {rel: n for rel, n in _CENSUS.items() if rel in frozen} == _FROZEN_ROWS
    assert sum(_FROZEN_ROWS.values()) == 25


def _shape(findings, read) -> tuple[dict[str, dict[str, int]], int, int]:
    """What the site test pins about the findings; ``read`` maps a file to its source.

    Nothing here may grow when an import joins a flagged block (RM-2194).
    """
    others: dict[str, Counter] = {}
    module_level = nested = 0
    for rel, first, last, col in findings:
        names = _span_statements(read(rel), first, last, col)
        extra = [n for n in names if n not in ("Import", "ImportFrom")]
        assert len(extra) < len(names), f"{rel}:{first}: the span holds no import"
        if extra:
            others.setdefault(rel, Counter()).update(extra)
        if col == 0:
            module_level += 1
        else:
            nested += 1
    return {rel: dict(c) for rel, c in others.items()}, module_level, nested


def test_every_site_is_an_import_block():
    """Each finding spans import statements; the nesting split and the statements that are not imports are pinned."""
    others, module_level, nested = _shape(_prod_findings(), _read_source)
    assert others == _NON_IMPORT_STATEMENTS
    assert (module_level, nested) == (_MODULE_LEVEL, _NESTED)


def _read_source(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _probe_shape(src: str) -> tuple[int, tuple]:
    """(finding count, pinned shape) of one source text."""
    found = [("probe.py", d["location"]["row"], d["end_location"]["row"], d["location"]["column"] - 1)
             for d in _ruff(["--stdin-filename", "probe.py", "-"], stdin=src)]
    return len(found), _shape(found, lambda _rel: src)


def test_an_import_joining_a_flagged_block_moves_no_pin():
    """RM-2194: one more import in a block that is already a finding adds no finding, so no pin may move."""
    before = "import sys\nimport os\n"
    for joined in ("import abc\n", "from json import loads\n", "from json import (\n    dumps,\n    loads,\n)\n"):
        assert _probe_shape(before + joined) == _probe_shape(before), joined


def test_a_changed_site_still_moves_a_pin():
    """The other side of RM-2194: a new block, and a non-import statement inside a flagged one, are both seen."""
    before = "import sys\nimport os\n"
    count, shape = _probe_shape(before)
    nested = before + "\n\ndef f():\n    import json\n    import abc\n    return abc, json\n"
    assert _probe_shape(nested)[0] == count + 1
    assert _probe_shape(nested)[1] != shape
    flagged = [("probe.py", 1, 3, 0)]
    assert _shape(flagged, lambda _rel: "import sys\nFLAG = 1\nimport os\n") != shape


def test_ruff_toml_ignores_the_rule_so_nothing_else_watches_it():
    """Why this census exists: the project config selects ``I`` and ignores ``I001``."""
    text = (REPO_ROOT / "ruff.toml").read_text(encoding="utf-8")
    assert re.search(r'^\s*"I"\s*,', text, re.M), "ruff.toml no longer selects the isort family"
    assert re.search(r'^\s*"I001"\s*,', text, re.M), "ruff.toml no longer ignores I001: retire this census"


def test_probe_flags_an_unsorted_block_but_not_a_sorted_one():
    """Positive control: a module-level block and a nested block are seen, a sorted block is not."""
    src = (
        "import sys\n"  # rows 1-2: unsorted
        "import os\n"
        "\n"
        "\n"
        "def f():\n"
        "    import json\n"  # rows 6-7: unsorted and nested
        "    import abc\n"
        "    return abc, json\n"
        "\n"
        "\n"
        "def g():\n"
        "    import abc\n"  # sorted: not flagged
        "    import json\n"
        "    return abc, json\n"
    )
    found = [(d["location"]["row"], d["end_location"]["row"], d["location"]["column"] - 1)
             for d in _ruff(["--stdin-filename", "probe.py", "-"], stdin=src)]
    assert found == [(1, 2, 0), (6, 7, 4)]
    assert _span_statements(src, 6, 7, 4) == ["Import", "Import"]
