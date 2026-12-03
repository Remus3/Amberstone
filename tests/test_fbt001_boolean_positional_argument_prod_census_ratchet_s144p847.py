"""S144-P-847 - ruff FBT001 (a boolean-typed positional argument in a function definition) is pinned as an exact census.

ruff.toml selects only E, F, I, UP, B and BLE, so the flake8-boolean-trap family (``FBT``) is never run and only the
call-site sibling FBT003 had a test (S144-P-802). Measured 2026-11-12 with
``ruff --isolated --target-version py39 --select FBT001`` over every tracked ``.py`` that is not test code (a
``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 557 findings in 184 files.
It is a STABLE rule (a ``--preview`` run reports the same 557). Ruff anchors one finding on the parameter NAME, and
every site is an ordinary positional-or-keyword parameter of a ``def`` (556) or ``async def`` (1) whose annotation is a
boolean: 544 plain ``bool``, 8 ``Optional[bool]`` and 5 ``bool | None``. 410 carry a default and 147 do not; 488 belong
to a module-level function and 69 to a method. No site is a positional-only parameter. Four files carry most of it by
one idiom each: ``agents/daemon_slayer/ehp.py`` 89 and ``hybrid.py`` 61 (optional feature flags threaded through the
scorers), then ``burst.py`` 23 and ``dps.py`` 22. Three frozen files carry a row (app/_overlay_manager.py,
core/log_setup.py, ops/rc_dev_runtime.py, one each): counted, never edited, pinned by name. Three ops/launcher files
(first_run.py, service_host.py, updater.py, one each) are packaging-owned: counted only.

The sites are counted, not rewritten, on purpose: making a parameter keyword-only changes the signature, so every
positional caller (and every test that passes the flag positionally) would have to be found and moved across 184 files,
three frozen, with no behaviour gain. A NEW finding is a new boolean positional parameter: put a bare ``*`` before it
(keyword-only), or add a row here on purpose.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_is_a_boolean_positional_parameter`` re-reads each finding's source position, finds the one
  ``ast.arg`` there, and pins the annotation split, the default split and the method / function split, so a site cannot
  change kind under a count that happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``), so the ruff.toml select list cannot hide a finding.

Re-pinned at the s180 repo landing to the merged tree: 565 findings in 188 files (counts quoted above are the original measurement; the pinned constants below are authoritative).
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

_RULES = "FBT001"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/agent1_lead/scheduler.py": 1,
    "agents/agent2_backend/backfill_kda.py": 2,
    "agents/agent2_backend/migration_rewind.py": 2,
    "agents/agent4_coach_mentor/analyzer.py": 1,
    "agents/agent5_ui/champion_fallback.py": 1,
    "agents/daemon_slayer/_ad_axis_ability.py": 2,
    "agents/daemon_slayer/_champion_cc_mitigation_overrides.py": 1,
    "agents/daemon_slayer/_champion_spell_shield_overrides.py": 1,
    "agents/daemon_slayer/_effects_types.py": 2,
    "agents/daemon_slayer/_item_general_dr.py": 2,
    "agents/daemon_slayer/_item_lowhp_magic_crit.py": 1,
    "agents/daemon_slayer/_item_omnivamp.py": 1,
    "agents/daemon_slayer/_item_resist_grants.py": 1,
    "agents/daemon_slayer/_lifeline_target_shield.py": 1,
    "agents/daemon_slayer/_passive_ally_grant_overrides.py": 3,
    "agents/daemon_slayer/_passive_flat_mitigation_overrides.py": 2,
    "agents/daemon_slayer/_passive_health_overrides.py": 2,
    "agents/daemon_slayer/_passive_mitigation_overrides.py": 2,
    "agents/daemon_slayer/_passive_reflect_overrides.py": 1,
    "agents/daemon_slayer/_passive_resist_overrides.py": 2,
    "agents/daemon_slayer/_passive_revive_overrides.py": 3,
    "agents/daemon_slayer/_passive_survival_window_overrides.py": 1,
    "agents/daemon_slayer/_rank_mage.py": 5,
    "agents/daemon_slayer/_rune_flat_mitigation.py": 1,
    "agents/daemon_slayer/_rune_health_grants.py": 2,
    "agents/daemon_slayer/abilities.py": 11,
    "agents/daemon_slayer/ability_dps.py": 8,
    "agents/daemon_slayer/ability_hps.py": 4,
    "agents/daemon_slayer/antitank.py": 1,
    "agents/daemon_slayer/beam.py": 3,
    "agents/daemon_slayer/burst.py": 23,
    "agents/daemon_slayer/cc_output.py": 1,
    "agents/daemon_slayer/cc_pressure.py": 1,
    "agents/daemon_slayer/combo.py": 1,
    "agents/daemon_slayer/dps.py": 22,
    "agents/daemon_slayer/effects.py": 2,
    "agents/daemon_slayer/ehp.py": 89,
    "agents/daemon_slayer/enemy_runes.py": 4,
    "agents/daemon_slayer/engine.py": 1,
    "agents/daemon_slayer/fight_report.py": 3,
    "agents/daemon_slayer/focus_board.py": 6,
    "agents/daemon_slayer/hps.py": 9,
    "agents/daemon_slayer/hybrid.py": 61,
    "agents/daemon_slayer/mana_sim.py": 2,
    "agents/daemon_slayer/matchup.py": 4,
    "agents/daemon_slayer/onhit_dps.py": 6,
    "agents/daemon_slayer/rank.py": 14,
    "agents/daemon_slayer/server.py": 3,
    "agents/daemon_slayer/spike_markers.py": 3,
    "agents/daemon_slayer/sustain.py": 2,
    "agents/daemon_slayer/ult_rates.py": 3,
    "app/_overlay_manager.py": 1,
    "coach_integration/_coach.py": 3,
    "coach_integration/enemy_stats.py": 1,
    "coaches/_base_coach.py": 1,
    "coaches/adaptation_hint_session.py": 2,
    "coaches/aram_coach.py": 1,
    "coaches/loadout_resolver.py": 2,
    "coaches/rune_pages.py": 1,
    "coaches/tft_coach.py": 1,
    "core/archetype_picks.py": 1,
    "core/arena_deterministic_coach.py": 1,
    "core/auto_accept_pref.py": 1,
    "core/build_order.py": 1,
    "core/build_planner/coherence.py": 1,
    "core/build_planner/kit_synergy.py": 1,
    "core/build_planner/replan.py": 1,
    "core/config_validator.py": 1,
    "core/cost_tracker.py": 1,
    "core/disk_guard.py": 3,
    "core/ds_calibration.py": 1,
    "core/edge_watcher.py": 2,
    "core/focus_board_live.py": 4,
    "core/laning_scenario_precompute.py": 2,
    "core/lcu_events.py": 4,
    "core/lcu_ranked.py": 1,
    "core/live_game_gate.py": 1,
    "core/live_item_tape_store.py": 1,
    "core/log_rotation.py": 1,
    "core/log_setup.py": 1,
    "core/minimap_blob_detect.py": 1,
    "core/obs_recorder.py": 1,
    "core/operator_notify.py": 1,
    "core/operator_push.py": 1,
    "core/post_game_rubric.py": 2,
    "core/precomputed_laning_coach.py": 1,
    "core/pro_match_index.py": 1,
    "core/provider_cascade.py": 1,
    "core/self_cast_log.py": 1,
    "core/sr_aram_worker.py": 2,
    "core/tft_worker.py": 2,
    "core/vision_profiles.py": 3,
    "core/vision_routing.py": 1,
    "core/vision_tesseract.py": 1,
    "dashboard/_json_flags.py": 1,
    "dashboard/_state_builder.py": 4,
    "dashboard/routes_spike_markers.py": 2,
    "dashboard/routes_team_context.py": 2,
    "dashboard/routes_tft.py": 1,
    "lcu/lcu_postgame_collector.py": 1,
    "lcu/lcu_pregame.py": 1,
    "lcu/lcu_rune_writer.py": 2,
    "lib/ddragon/fetch.py": 4,
    "lib/http/client.py": 1,
    "lib/icons/downloader.py": 8,
    "ops/audit/ds_perm_swarm/perm_score.py": 1,
    "ops/launcher/first_run.py": 1,
    "ops/launcher/service_host.py": 1,
    "ops/launcher/updater.py": 1,
    "ops/loop/executor.py": 1,
    "ops/loop/inbox_tick.py": 1,
    "ops/loop/proc_tree.py": 1,
    "ops/migrate/e_move_helpers.py": 5,
    "ops/rc_dev_runtime.py": 1,
    "ops/rc_self_monitor.py": 1,
    "ops/rc_state_validator.py": 1,
    "ops/rc_transactional_deploy.py": 1,
    "scripts/audit_ddragon_items.py": 1,
    "scripts/data_pipeline.py": 8,
    "scripts/discover_champion_codes.py": 1,
    "scripts/merge_refresh_builds.py": 3,
    "scripts/patch_champion.py": 1,
    "scripts/prune_synthetic_matches.py": 2,
    "scripts/repair_match_db_column_types.py": 1,
    "scripts/rewind_catchup.py": 1,
    "tft/cv/ocr_fields.py": 1,
    "tft/rounds/store.py": 1,
    "tft/tft_coach_engine.py": 2,
    "tft/tft_ocr_reader.py": 1,
    "tft/tft_standalone.py": 2,
    "tft/tft_vision_reader.py": 1,
    "tools/backfill_home_items_from_rewind.py": 1,
    "tools/build_installer.py": 1,
    "tools/champion_loadout_cleanup_pollution_item213.py": 1,
    "tools/champion_loadout_collapse_to_paths.py": 1,
    "tools/ci_watchdog.py": 1,
    "tools/citation_audit.py": 1,
    "tools/console_flash_attribute.py": 1,
    "tools/daemon_slayer_cdragon_ratio_extract.py": 2,
    "tools/daemon_slayer_cdragon_spell_extract.py": 2,
    "tools/daemon_slayer_wiki_ability_extract.py": 2,
    "tools/daemon_slayer_wiki_stats_extract.py": 4,
    "tools/ds_parity_run.py": 1,
    "tools/gated_g101_cs_cards.py": 6,
    "tools/gated_g245_spawn_stream.py": 1,
    "tools/gated_g246_killer_readers.py": 1,
    "tools/gated_g312_aram_debounce_lag.py": 2,
    "tools/gated_g416_counter_chips.py": 1,
    "tools/gated_g423_base_capture.py": 1,
    "tools/gated_g426_pgr_edge.py": 1,
    "tools/gated_g505_mode_mods.py": 3,
    "tools/gated_g506_debounce_lag.py": 2,
    "tools/gated_g718_carry_fold.py": 1,
    "tools/gated_lx03_session_check.py": 1,
    "tools/gated_lx05_tape_check.py": 3,
    "tools/gated_tft15_planner.py": 2,
    "tools/gated_tls_2999_probe.py": 2,
    "tools/gated_y01_chain_report.py": 2,
    "tools/gen_archmap.py": 1,
    "tools/hotfix_thin_aram_adc_item275.py": 1,
    "tools/hotfix_thin_aram_pollution_item276.py": 1,
    "tools/hotfix_zaahen_loadout_item277.py": 2,
    "tools/hotkey_listener.py": 2,
    "tools/inbox_responder_runner.py": 4,
    "tools/keybind_listener.py": 1,
    "tools/lcu_agent.py": 1,
    "tools/lcu_push_watcher.py": 1,
    "tools/md_guard_selector.py": 1,
    "tools/moon_sync_poller.py": 2,
    "tools/outbound_reciprocity_check.py": 4,
    "tools/p3_ascii_sweep.py": 3,
    "tools/package_portable.py": 2,
    "tools/pgr_event_report.py": 1,
    "tools/precommit_gate.py": 1,
    "tools/progress_watch.py": 1,
    "tools/regen_ranged_marksman_builds_item213.py": 2,
    "tools/repair_spend_ledger.py": 3,
    "tools/replay_build_order_validate.py": 1,
    "tools/replay_laning_verdict_validate.py": 4,
    "tools/replay_matchup_validate.py": 1,
    "tools/replay_pickban_validate.py": 2,
    "tools/replay_roster_pull.py": 1,
    "tools/run_packaged_smoke.py": 1,
    "tools/screen_agent.py": 5,
    "tools/sibling_name_sweep.py": 5,
    "tools/strip_u2500.py": 1,
    "tools/timeline_ingest.py": 1,
    "vision_server/_stats.py": 1,
}

_FROZEN_ROWS = {"app/_overlay_manager.py": 1, "core/log_setup.py": 1, "ops/rc_dev_runtime.py": 1}
_LAUNCHER_ROWS = {"ops/launcher/first_run.py": 1, "ops/launcher/service_host.py": 1, "ops/launcher/updater.py": 1}
_ANNOTATION_SPLIT = {"bool": 552, "Optional[bool]": 8, "bool | None": 5}
_DEFAULT_SPLIT = {"default": 411, "nodefault": 154}
_OWNER_SPLIT = {"method": 72, "function": 493}
_ASYNC_DEFS = 1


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


def _prod_findings() -> list[tuple[str, int, int]]:
    """(file, 1-based row, 0-based character column of the parameter name) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"], d["location"]["column"] - 1))
    return sorted(out)


def _parents(tree: ast.AST) -> dict[ast.AST, ast.AST]:
    return {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}


def _site(tree: ast.AST, lines: list[str], row: int, col: int) -> tuple[ast.AST, ast.arg, bool]:
    """The def, the positional-or-keyword ``ast.arg`` and its has-a-default flag at a finding position."""
    byte_col = len(lines[row - 1][:col].encode("utf-8"))
    hits = []
    for func in ast.walk(tree):
        if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        spec = func.args
        regular = spec.args
        for i, arg in enumerate(regular):
            if arg.lineno == row and arg.col_offset == byte_col:
                with_default = i >= len(spec.posonlyargs) + len(regular) - len(spec.defaults)
                hits.append((func, arg, with_default))
    assert len(hits) == 1, f"row {row}: {len(hits)} positional-or-keyword parameters start there"
    return hits[0]


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, *_ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production FBT001 census moved: a new finding is a new boolean positional parameter (make it "
        f"keyword-only with a bare *, or add a row here on purpose); a missing one means the row is stale. "
        f"actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    assert sum(_CENSUS.values()) == 565
    assert len(_CENSUS) == 188
    assert sum(1 for n in _CENSUS.values() if n == 1) == 105
    assert max(_CENSUS.values()) == 89
    assert sum(1 for rel in _CENSUS if rel.startswith("tools/")) == 56
    assert sum(n for rel, n in _CENSUS.items() if rel.startswith("tools/")) == 103
    assert sum(1 for rel in _CENSUS if rel.startswith("core/")) == 34
    assert sum(n for rel, n in _CENSUS.items() if rel.startswith("core/")) == 49
    assert sum(1 for rel in _CENSUS if rel.startswith("agents/daemon_slayer/")) == 46
    assert sum(n for rel, n in _CENSUS.items() if rel.startswith("agents/daemon_slayer/")) == 323
    assert sum(n for rel, n in _CENSUS.items() if rel.startswith("ops/")) == 16
    assert not [rel for rel in _CENSUS if rel.startswith("ops/fleet_kit/")], "the vendored kit carries a row"


def test_frozen_and_packaging_rows_are_exactly_the_named_files():
    frozen = {
        "main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
        "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/__init__.py", "app/_loop.py", "app/_health_monitor.py",
        "app/_remediation.py", "app/_state_authority.py", "app/_overlay_manager.py", "app/_game_lifecycle.py",
    }
    assert {rel: n for rel, n in _CENSUS.items() if rel in frozen} == _FROZEN_ROWS
    assert {rel: n for rel, n in _CENSUS.items() if rel.startswith("ops/launcher/")} == _LAUNCHER_ROWS


def test_every_site_is_a_boolean_positional_parameter():
    parsed: dict[str, tuple[ast.AST, list[str], dict]] = {}
    annotations: Counter = Counter()
    defaults: Counter = Counter()
    owners: Counter = Counter()
    async_defs = 0
    for rel, row, col in _prod_findings():
        if rel not in parsed:
            source = (REPO_ROOT / rel).read_text(encoding="utf-8")
            tree = ast.parse(source)
            parsed[rel] = (tree, source.splitlines(), _parents(tree))
        tree, lines, parents = parsed[rel]
        func, arg, with_default = _site(tree, lines, row, col)
        assert arg.annotation is not None, f"{rel}:{row}: the flagged parameter has no annotation"
        annotations[ast.unparse(arg.annotation)] += 1
        defaults["default" if with_default else "nodefault"] += 1
        owners["method" if isinstance(parents[func], ast.ClassDef) else "function"] += 1
        async_defs += isinstance(func, ast.AsyncFunctionDef)
    assert dict(annotations) == _ANNOTATION_SPLIT
    assert dict(defaults) == _DEFAULT_SPLIT
    assert dict(owners) == _OWNER_SPLIT
    assert async_defs == _ASYNC_DEFS


def test_ruff_toml_never_selects_the_boolean_trap_family():
    text = (REPO_ROOT / "ruff.toml").read_text(encoding="utf-8")
    assert re.search(r'^\s*"E"\s*,', text, re.M), "ruff.toml no longer selects the pycodestyle family"
    assert not re.search(r'^\s*"(FBT|FBT001|ALL)"\s*,', text, re.M), (
        "ruff.toml now selects FBT001: ruff watches the rule itself, retire this census"
    )


def test_probe_flags_a_boolean_positional_parameter_but_not_a_keyword_only_or_other_type():
    src = (
        "def a(x: bool): ...\n"  # row 1: flagged
        "def b(flag: bool = False): ...\n"  # row 2: flagged, has a default
        "def c(*, x: bool): ...\n"  # keyword-only: not flagged
        "def d(x: int): ...\n"  # not a boolean: not flagged
        "async def e(y: bool): ...\n"  # row 5: flagged, async
        "def f(z: bool | None = None): ...\n"  # row 6: flagged
        "class K:\n"
        "    def m(self, on: bool): ...\n"  # row 8: flagged, a method
    )
    found = sorted((d["location"]["row"], d["location"]["column"]) for d in _ruff(["--stdin-filename", "probe.py", "-"],
                                                                                   stdin=src))
    assert found == [(1, 7), (2, 7), (5, 13), (6, 7), (8, 17)]
    tree = ast.parse(src)
    lines = src.splitlines()
    assert _site(tree, lines, 2, 6)[2] is True
    assert _site(tree, lines, 1, 6)[2] is False
    assert isinstance(_site(tree, lines, 5, 12)[0], ast.AsyncFunctionDef)
    assert isinstance(_parents(tree)[_site(tree, lines, 8, 16)[0]], ast.ClassDef)
