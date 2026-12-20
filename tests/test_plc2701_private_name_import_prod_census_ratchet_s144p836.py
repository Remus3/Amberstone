"""S144-P-836 - ruff PLC2701 (an import of a private name, preview rule) is pinned as an exact production census.

Measured 2026-11-12 with ``ruff --isolated --preview --target-version py39 --select PLC2701`` over every tracked ``.py``
that is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite:
254 findings in 110 files, and no test named the rule; it is preview-only (the stable set reports nothing), so this is
the only place the sites are watched. Ruff reports one finding per imported name, anchored on the private segment:

- 178 sit on an imported NAME that starts with one underscore (``from agents.daemon_slayer import _per_spell_cc``,
  anchored on the alias);
- 76 sit on a private MODULE segment of the ``from`` target (``from dashboard._static import (a, b, c)`` is one
  finding per name, all anchored on ``_static``);
- 251 say "from external module" (the importer is outside the private module's package) and 3 do not: a bare
  top-level private module reached through ``sys.path`` (``from _perseus_rpc import ...`` in two tools and
  ``from _item_ability_haste import ...`` in one audit script);
- 163 distinct ``from`` statements carry them, 170 findings sit at module level and 84 inside a function body (the
  lazy-import idiom that breaks an import cycle). Dunder names (``__version__``) and a plain ``import pkg._private``
  are not flagged, and the probe below pins that.

Most of the population is the deliberate cross-module seam of one design: ``web_dashboard.py`` (33) is the facade that
re-exports the ``dashboard._*`` split modules, ``app._loop`` is imported lazily by a dozen readers, and ``tests._*``
guard modules are installed by the root ``conftest.py``. Two rows are frozen files (``lcu/lcu_client.py`` and
``main.py``, one each, both the lazy ``app._loop`` import): counted, never edited, pinned by name.

The sites are counted, not rewritten: renaming a private helper public, or adding an ``__all__`` re-export, is a
per-seam design decision across 110 files (and the facade, the DS engine and the frozen files cannot move in a lane).
A NEW finding is either a private import that should be a public API (fix it) or another deliberate seam (add a row
here on purpose).

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_is_a_private_name_or_private_module_import`` reads each finding's position against the parsed
  source (an alias that starts with one underscore, or a private segment of the ``from`` module on the statement's
  first line) and pins the 178 / 76, 251 / 3 and 170 / 84 splits and the 163 statements, so a site cannot change kind
  under a count that happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``).

Re-pinned at the s180 repo landing to the merged tree: 264 findings in 114 files (counts quoted above are the original measurement; the pinned constants below are authoritative).

Re-pinned at the s197 true-audit landing to the merged tree: 265 findings in 114 files (counts quoted above are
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

_RULES = "PLC2701"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/_supervisor_http.py": 9,
    "agents/agent2_backend/file_ingest.py": 4,
    "agents/agent2_backend/pipeline/orchestrator.py": 2,
    "coach_integration/__init__.py": 1,
    "coaches/_base_coach.py": 2,
    "coaches/champ_select_coach.py": 2,
    "coaches/loadout_resolver.py": 1,
    "coaches/rune_pages.py": 1,
    "coaches/sr_user_builds.py": 1,
    "conftest.py": 5,
    "core/build_planner_legality.py": 1,
    "core/champ_select_shadow.py": 2,
    "core/daemon_slayer_client.py": 3,
    "core/ds_calibration.py": 2,
    "core/hot_reload.py": 1,
    "core/laning_scenario_precompute.py": 1,
    "core/live_event_deriver.py": 1,
    "core/liveclient_cache.py": 1,
    "core/log_retention.py": 1,
    "core/metrics_cache.py": 1,
    "core/obs_publisher.py": 2,
    "core/obs_recorder.py": 3,
    "core/precomputed_anvil_advisor.py": 1,
    "core/rofl_stats_backfill.py": 1,
    "core/vision_tracker.py": 1,
    "dashboard/__init__.py": 1,
    "dashboard/_champ_select_deterministic.py": 1,
    "dashboard/_deterministic_coaching.py": 2,
    "dashboard/_handler.py": 2,
    "dashboard/_screen_read.py": 1,
    "dashboard/builders.py": 1,
    "dashboard/routes_coach.py": 4,
    "dashboard/routes_diag.py": 1,
    "dashboard/routes_ds_shape.py": 1,
    "dashboard/routes_loadout.py": 6,
    "dashboard/routes_pickban.py": 1,
    "dashboard/routes_post_game_rubric.py": 1,
    "dashboard/routes_skins.py": 1,
    "dashboard/routes_sr_draft.py": 1,
    "game_reader/snapshot_normalizer.py": 8,
    "item_advisor.py": 1,
    "lcu/lcu_client.py": 1,
    "lcu/lcu_postgame_collector.py": 1,
    "lcu/lcu_rune_writer.py": 2,
    "main.py": 1,
    "ops/audit/boot_utility_preview_diff.py": 1,
    "ops/audit/ds_perm_swarm/build_marksman_offclass_exempt.py": 1,
    "ops/audit/item_ah_drift_check.py": 1,
    "ops/phase3_file_audit.py": 1,
    "performance_tracker.py": 1,
    "scripts/cache_ddragon_assets.py": 2,
    "scripts/data_pipeline.py": 2,
    "scripts/probe_missing_codes.py": 4,
    "tft/assets/icon_cache.py": 2,
    "tft/cv/ocr_fields.py": 1,
    "tft/tft_ocr_reader.py": 1,
    "tft/tft_vision_reader.py": 1,
    "tools/aram_raw_replay.py": 1,
    "tools/backfill_home_items_from_rewind.py": 1,
    "tools/backfill_match_ingest_misattribution.py": 1,
    "tools/champion_loadout_align.py": 4,
    "tools/champion_loadout_cleanup_pollution_item213.py": 1,
    "tools/champion_loadout_sweep_item_s8.py": 6,
    "tools/daemon_slayer_wiki_ability_extract.py": 2,
    "tools/ds_allyamp_build.py": 2,
    "tools/ds_antitank_build.py": 2,
    "tools/ds_cc_output_build.py": 2,
    "tools/ds_extendedduel_build.py": 2,
    "tools/ds_feed_watch.py": 1,
    "tools/ds_mobility_build.py": 1,
    "tools/ds_objdamage_build.py": 2,
    "tools/ds_onhit_ap_prefilter.py": 4,
    "tools/ds_scaling_build.py": 1,
    "tools/ds_sustain_build.py": 1,
    "tools/ds_threatrange_build.py": 2,
    "tools/ds_waveclear_build.py": 2,
    "tools/ds_wiki_staleness_check.py": 4,
    "tools/ds_zonecontrol_build.py": 2,
    "tools/gated_b29_window_parity.py": 3,
    "tools/gated_ds_flag_eyeball.py": 2,
    "tools/gated_g238_top_pick_flip.py": 2,
    "tools/gated_g240_ratio_spot.py": 6,
    "tools/gated_g241_ocr_native.py": 1,
    "tools/gated_g242_zoi_check.py": 1,
    "tools/gated_g245_spawn_stream.py": 1,
    "tools/gated_g303_variant_reach.py": 2,
    "tools/gated_g312_aram_debounce_lag.py": 6,
    "tools/gated_g313_mayhem_aug.py": 1,
    "tools/gated_g413_pulse_ration.py": 2,
    "tools/gated_g418_jhin_lethality.py": 6,
    "tools/gated_g419_cache_freeze.py": 3,
    "tools/gated_g423_base_capture.py": 2,
    "tools/gated_g424_calib_ready.py": 1,
    "tools/gated_g426_pgr_edge.py": 4,
    "tools/gated_g505_mode_mods.py": 1,
    "tools/gated_g718_carry_fold.py": 3,
    "tools/gated_lx07_recap_check.py": 3,
    "tools/gated_lx08_ranks_check.py": 3,
    "tools/gated_lx09_mark_check.py": 1,
    "tools/gated_tft15_planner.py": 1,
    "tools/gated_tls_2999_probe.py": 1,
    "tools/hotfix_ranged_only_melee_loadouts.py": 2,
    "tools/hz_shadow_arena_contamination.py": 1,
    "tools/inbox_responder_runner.py": 6,
    "tools/laning_verdict_information_probe.py": 3,
    "tools/lcu_agent.py": 3,
    "tools/live_flip_watcher.py": 1,
    "tools/migrate_abilities_nested_hp_s223.py": 5,
    "tools/migrate_abilities_unit_variants_s224.py": 4,
    "tools/perseus_recall.py": 1,
    "tools/perseus_sync.py": 1,
    "tools/regen_ranged_marksman_builds_item213.py": 2,
    "tools/validate_loadouts.py": 4,
    "vision_server/_frame.py": 1,
    "web_dashboard.py": 33,
}

# The three findings whose message carries no "from external module": a bare private top-level module on sys.path.
_BARE_PRIVATE_MODULE_FILES = {"ops/audit/item_ah_drift_check.py", "tools/perseus_recall.py", "tools/perseus_sync.py"}

# Frozen files that carry a row: counted, never edited.
_FROZEN_ROWS = {"lcu/lcu_client.py": 1, "main.py": 1}


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--preview", "--target-version", "py39", "--no-fix",
         "--no-cache", "--output-format", "json", "--select", _RULES, *args],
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


def _findings(held: set[str]) -> list[tuple[str, int, int, str]]:
    """(file, 1-based row, 0-based column, message) of every production finding."""
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"], d["location"]["column"] - 1, d["message"]))
    return sorted(out)


def _private(name: str) -> bool:
    return name.startswith("_") and not (name.startswith("__") and name.endswith("__"))


def _classify(source: str, row: int, col: int) -> tuple[str, tuple[str, int], str]:
    """(kind, (module, statement row), scope) of the import a finding position sits in.

    kind is ``alias`` (the imported name is private) or ``module`` (a segment of the ``from`` target is private and the
    position is past the ``from`` keyword on the statement's first line); scope is ``module`` or ``function``.
    """
    tree = ast.parse(source)
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    for node in ast.walk(tree):
        if not isinstance(node, ast.ImportFrom):
            continue
        kind = None
        for alias in node.names:
            if (alias.lineno, alias.col_offset) == (row, col) and _private(alias.name):
                kind = "alias"
        if (kind is None and node.lineno == row and node.module and col >= node.col_offset + 5
                and any(_private(seg) for seg in node.module.split("."))):
            kind = "module"
        if kind is None:
            continue
        up = node
        while up in parents and not isinstance(up, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Module, ast.ClassDef)):
            up = parents[up]
        scope = "module" if isinstance(up, ast.Module) else "function"
        return kind, (node.module or "", node.lineno), scope
    raise AssertionError(f"row {row} col {col}: no private-name or private-module ImportFrom at the finding")


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _, _, _ in _findings(_held()))
    assert dict(actual) == _CENSUS, (
        "production PLC2701 census moved: a new finding is a private import that should be a public API (fix it) or "
        f"another deliberate seam (add a row here on purpose), a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    # s201 landing merge: re-measured on the merged tree of the seven s144 lanes
    assert sum(_CENSUS.values()) == 273
    assert len(_CENSUS) == 115
    assert max(_CENSUS.values()) == 33 and _CENSUS["web_dashboard.py"] == 33
    assert sum(1 for rel in _CENSUS if rel.startswith("tools/")) == 56
    assert sum(v for rel, v in _CENSUS.items() if rel.startswith("tools/")) == 133
    assert {rel: v for rel, v in _CENSUS.items() if rel in _FROZEN_ROWS} == _FROZEN_ROWS
    frozen_set = ("main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
                  "ops/rc_dev_runtime.py", "ops/rc_supervisor.py")
    carried = {rel for rel in _CENSUS if rel in frozen_set or rel.startswith("app/")}
    assert carried == set(_FROZEN_ROWS), f"the frozen-row set moved: {sorted(carried)}"
    assert set(_CENSUS) >= _BARE_PRIVATE_MODULE_FILES


def test_every_site_is_a_private_name_or_private_module_import():
    """Each finding is a private alias or a private ``from`` module segment; the splits are pinned."""
    kinds: Counter = Counter()
    scopes: Counter = Counter()
    external: Counter = Counter()
    statements = set()
    for rel, row, col, message in _findings(_held()):
        kind, statement, scope = _classify((REPO_ROOT / rel).read_text(encoding="utf-8"), row, col)
        kinds[kind] += 1
        scopes[scope] += 1
        is_external = "from external module" in message
        external[is_external] += 1
        statements.add((rel, statement))
        assert is_external != (rel in _BARE_PRIVATE_MODULE_FILES), f"{rel}:{row} external-module wording moved"
    assert dict(kinds) == {"alias": 195, "module": 78}
    assert dict(scopes) == {"module": 189, "function": 84}
    assert dict(external) == {True: 270, False: 3}
    assert len(statements) == 168


def test_probe_flags_a_private_name_and_module_but_not_a_dunder_or_a_plain_import():
    """Positive control: the rule sees a private module segment and a private alias, and skips a dunder and ``import``."""
    src = (
        "from pkg._mod import y\n"
        "from pkg import _z, w\n"
        "from pkg import __version__\n"
        "from pkg.pub import q\n"
        "import pkg._m2\n"
    )
    found = [(d["location"]["row"], d["location"]["column"] - 1)
             for d in _ruff(["--stdin-filename", "probe.py", "-"], stdin=src)]
    assert found == [(1, 9), (2, 16)]
    assert [_classify(src, *pos)[0] for pos in found] == ["module", "alias"]
