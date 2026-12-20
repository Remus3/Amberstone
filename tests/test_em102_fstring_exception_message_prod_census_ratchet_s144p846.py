"""S144-P-846 - ruff EM102 (an f-string passed straight to an exception) is pinned as an exact production census.

ruff.toml selects only E, F, I, UP, B and BLE, so the flake8-errmsg family (``EM``) is never run and no test named
EM102 (its sibling EM101 is pinned by S144-P-845). Measured 2026-11-12 with
``ruff --isolated --target-version py39 --select EM102`` over every tracked ``.py`` that is not test code (a
``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 1175 findings in 262 files (re-pinned at the s180 repo landing).
It is a STABLE rule (a ``--preview`` run reports the same 1175). Ruff anchors one finding on the f-string itself. Every
site is the FIRST argument of the call in a ``raise Name(...)`` statement (1159 name a bare class, 16 an attribute such as
``mod.Error``), 983 on one line and 192 an f-string that spans lines. The f-strings carry 1 to 5 replacement fields
(1: 719, 2: 358, 3: 76, 4: 21, 5: 1). 117 distinct exception names carry them, ValueError 440 the largest, then
RuntimeError 58, TypeError 38, SystemExit 37, ParseError 34 and Refused 30. Four frozen files carry a row
(ops/rc_supervisor.py 3, core/game_snapshot.py 1, core/log_setup.py 1, lcu/lcu_client.py 1): counted, never edited,
pinned by name. Three ops/launcher files (98 findings: updater.py 73, service_host.py 24, update_cycle.py 1) are
packaging-owned: counted only.

The sites are counted, not rewritten, on purpose: ``raise E(f"... {x}")`` and ``msg = f"... {x}"; raise E(msg)``
build the same exception and the same traceback text; the rule only keeps a traceback from echoing the source line
twice, which buys no behaviour here and would touch 262 files, four frozen. A NEW finding is a new f-string raise:
either assign the message to a variable first, or add a row here on purpose.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_is_the_first_argument_of_a_raise_call`` re-reads each finding's source span, finds the enclosing
  ``raise Name(...)`` by position and pins the exception-name split, the line-span split, the callee shape and the
  replacement-field split, so a site cannot change shape under a count that happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``), so the ruff.toml select list cannot hide a finding.

Re-pinned at the s197 true-audit landing to the merged tree: 1169 findings in 261 files (counts quoted above are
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

_RULES = "EM102"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/_minimap_bbox.py": 9,
    "agents/_supervisor_common.py": 6,
    "agents/_supervisor_ephemeral.py": 11,
    "agents/_supervisor_http.py": 2,
    "agents/agent2_backend/backfill_kda.py": 1,
    "agents/agent2_backend/db_schema.py": 1,
    "agents/agent2_backend/file_ingest.py": 1,
    "agents/agent2_backend/game_ingest.py": 1,
    "agents/agent2_backend/migration_rewind.py": 2,
    "agents/agent2_backend/pipeline/orchestrator.py": 2,
    "agents/agent2_backend/ws_server.py": 2,
    "agents/agent4_coach_mentor/analyzer.py": 2,
    "agents/agent4_coach_mentor/ui_applier.py": 19,
    "agents/agent7_context/input_parser.py": 3,
    "agents/agent7_context/warm_session.py": 5,
    "agents/daemon_slayer/_ability_base_overrides.py": 5,
    "agents/daemon_slayer/_effects_types.py": 8,
    "agents/daemon_slayer/_rank_mage.py": 2,
    "agents/daemon_slayer/_registries.py": 11,
    "agents/daemon_slayer/abilities.py": 8,
    "agents/daemon_slayer/ability_dps.py": 4,
    "agents/daemon_slayer/ability_hps.py": 1,
    "agents/daemon_slayer/beam.py": 3,
    "agents/daemon_slayer/boot_utility.py": 3,
    "agents/daemon_slayer/burst.py": 7,
    "agents/daemon_slayer/cc_conditional.py": 7,
    "agents/daemon_slayer/data_loader.py": 8,
    "agents/daemon_slayer/dps.py": 5,
    "agents/daemon_slayer/dps_sweep.py": 1,
    "agents/daemon_slayer/ehp.py": 10,
    "agents/daemon_slayer/hps.py": 9,
    "agents/daemon_slayer/hybrid.py": 3,
    "agents/daemon_slayer/mode_variants.py": 1,
    "agents/daemon_slayer/onhit_dps.py": 2,
    "agents/daemon_slayer/rank.py": 2,
    "agents/daemon_slayer/scenario_matrix.py": 1,
    "agents/daemon_slayer/stats.py": 2,
    "agents/daemon_slayer/ult_rates.py": 1,
    "agents/supervisor.py": 5,
    "coaches/_arena_item_advisor.py": 1,
    "coaches/sr_draft_profile.py": 1,
    "coaches/sr_user_builds.py": 3,
    "core/aram_item_interaction.py": 1,
    "core/archetype_picks.py": 7,
    "core/augment_external_source.py": 8,
    "core/build_order_precompute.py": 2,
    "core/build_planner/planner.py": 4,
    "core/build_planner/relax.py": 27,
    "core/build_planner_legality.py": 1,
    "core/cohort_baseline.py": 6,
    "core/daemon_slayer_client.py": 3,
    "core/damage_mix.py": 8,
    "core/draft_elo.py": 1,
    "core/draft_elo_db.py": 4,
    "core/ds_onhit_ap_roster.py": 1,
    "core/ds_support_route_overrides.py": 1,
    "core/edge_watcher.py": 4,
    "core/event_patterns.py": 1,
    "core/failed_load_gate.py": 2,
    "core/game_snapshot.py": 1,
    "core/hud_settings.py": 1,
    "core/lcu_events.py": 1,
    "core/live_event_hub.py": 2,
    "core/live_session_recorder.py": 4,
    "core/log_retention.py": 6,
    "core/log_rotation.py": 3,
    "core/log_setup.py": 1,
    "core/match_metrics.py": 2,
    "core/mayhem_augment_source.py": 6,
    "core/minimap_identity.py": 1,
    "core/moment_marks.py": 8,
    "core/operator_notify.py": 1,
    "core/port_handoff.py": 3,
    "core/ports.py": 3,
    "core/post_game_score.py": 2,
    "core/pro_match_index.py": 10,
    "core/prom_metrics.py": 8,
    "core/provider_cascade.py": 6,
    "core/rank_tier_source.py": 9,
    "core/raw_documents.py": 4,
    "core/replay_analysis.py": 5,
    "core/replay_camera.py": 18,
    "core/replay_history.py": 3,
    "core/replay_roster.py": 7,
    "core/replay_seek.py": 12,
    "core/resolved_wr.py": 1,
    "core/riot_api.py": 1,
    "core/riot_api_cache.py": 1,
    "core/riot_retry.py": 7,
    "core/rofl_archive.py": 2,
    "core/rofl_stats_backfill.py": 11,
    "core/screen_grab.py": 1,
    "core/sgp_client.py": 1,
    "core/shaper.py": 2,
    "core/sr_aram_worker.py": 1,
    "core/sr_schedule.py": 9,
    "core/synergy_external_source.py": 11,
    "core/tft_stage_gate.py": 1,
    "core/vision_template_match.py": 2,
    "core/vision_token.py": 3,
    "core/vod_retention.py": 2,
    "dashboard/_deterministic_coaching.py": 2,
    "dashboard/_writers.py": 3,
    "dashboard/routes_cc_blended_ehp_threat.py": 2,
    "dashboard/routes_cc_conditional_pressure.py": 1,
    "dashboard/routes_dictionary.py": 1,
    "dashboard/routes_duo_synergy.py": 1,
    "dashboard/routes_ops_panels.py": 1,
    "dashboard/routes_snowball_elasticity.py": 1,
    "dashboard/routes_vision_calibrator.py": 1,
    "docs/_overlap/tally_overlap.py": 4,
    "docs/_rescore/aggregation_sweep.py": 1,
    "docs/_rescore/band_recompute.py": 1,
    "docs/_rsc_score/calibrate.py": 11,
    "docs/_rsc_score/calibrate_rep.py": 11,
    "docs/_rsc_score/tally_cal.py": 12,
    "game_reader/snapshot_normalizer.py": 1,
    "item_advisor.py": 1,
    "lcu/lcu_client.py": 1,
    "lcu/lockfile_notice.py": 2,
    "lib/ddragon/fetch.py": 6,
    "lib/game_data/build.py": 7,
    "lib/game_data/fetch.py": 10,
    "lib/game_data/replay.py": 1,
    "lib/game_data/sources.py": 12,
    "lib/http/client.py": 11,
    "lib/modes.py": 6,
    "lib/scrapers/_base.py": 5,
    "lib/wiki_consent.py": 1,
    "ops/audit/ds_perm_swarm/build_aram_archetype_override.py": 1,
    "ops/audit/ds_perm_swarm/build_kit_axis_item_credit.py": 1,
    "ops/audit/ds_perm_swarm/build_marksman_offclass_exempt.py": 1,
    "ops/audit/ds_perm_swarm/consolidate.py": 1,
    "ops/audit/ds_perm_swarm/credit_table_check.py": 3,
    "ops/audit/item_ah_drift_check.py": 4,
    "ops/audit/item_pen_drift_check.py": 4,
    "ops/audit/item_prose_drift_check.py": 9,
    "ops/launcher/service_host.py": 24,
    "ops/launcher/update_cycle.py": 1,
    "ops/launcher/updater.py": 73,
    "ops/loop/drain_waves_2_3.py": 5,
    "ops/loop/executor.py": 2,
    "ops/loop/fleet_route.py": 6,
    "ops/loop/inbox_tick.py": 4,
    "ops/loop/intents.py": 1,
    "ops/loop/lane_backoff.py": 1,
    "ops/loop/lane_launcher.py": 7,
    "ops/loop/lane_model_log.py": 1,
    "ops/loop/lane_run_ledger.py": 1,
    "ops/loop/lane_status_landdue.py": 1,
    "ops/loop/lanes.py": 7,
    "ops/loop/proc_tree.py": 2,
    "ops/loop/repo_review.py": 1,
    "ops/loop/scratch_root.py": 7,
    "ops/loop/slots.py": 1,
    "ops/loop/steer.py": 1,
    "ops/loop/winmutex.py": 1,
    "ops/migrate/e_move_helpers.py": 4,
    "ops/phase3_setup.py": 4,
    "ops/rc_incident_log.py": 2,
    "ops/rc_supervisor.py": 3,
    "ops/rc_transactional_deploy.py": 16,
    "scripts/cache_ddragon_assets.py": 2,
    "scripts/champion_drift_alerts.py": 7,
    "scripts/discover_champion_codes.py": 11,
    "scripts/fetch_cdragon_tft.py": 4,
    "scripts/fetch_external_tft_meta.py": 2,
    "scripts/fetch_tft_icons.py": 2,
    "scripts/patch_champion.py": 13,
    "scripts/precommit_pycompile.py": 3,
    "scripts/probe_missing_codes.py": 3,
    "scripts/repair_tft_match_rows.py": 11,
    "scripts/rewind_catchup.py": 3,
    "scripts/tft_patch_delta.py": 5,
    "scripts/validate_build_data.py": 5,
    "tft/assets/icon_cache.py": 6,
    "tft/cv/ocr_fields.py": 2,
    "tft/cv/profile.py": 28,
    "tft/rounds/schema.py": 4,
    "tft/rounds/store.py": 4,
    "tft/sources/tft_log.py": 2,
    "tft/tft_ocr_reader.py": 3,
    "tft/tft_roll_odds.py": 2,
    "tools/ascii_escape_py.py": 4,
    "tools/ascii_rule.py": 1,
    "tools/atlas_fonts.py": 8,
    "tools/backfill_home_items_from_rewind.py": 4,
    "tools/backfill_match_ingest_misattribution.py": 5,
    "tools/backup_irreplaceable.py": 9,
    "tools/build_order_coverage.py": 4,
    "tools/build_portable.py": 8,
    "tools/build_python_embed.py": 13,
    "tools/build_third_party_notices.py": 5,
    "tools/bytecode_hygiene.py": 1,
    "tools/champion_loadout_collapse_to_paths.py": 1,
    "tools/champion_loadout_sweep_item_s8.py": 4,
    "tools/ci_watchdog.py": 1,
    "tools/credential_history_scan.py": 3,
    "tools/daemon_slayer_abilities_extract.py": 1,
    "tools/daemon_slayer_build_orders_generate.py": 1,
    "tools/daemon_slayer_cdragon_ratio_extract.py": 10,
    "tools/daemon_slayer_cdragon_spell_extract.py": 4,
    "tools/daemon_slayer_extract.py": 10,
    "tools/daemon_slayer_wiki_ability_extract.py": 4,
    "tools/daemon_slayer_wiki_stats_extract.py": 9,
    "tools/ddragon_mirror_refresh.py": 6,
    "tools/ds_cross_eval/probe_champion.py": 3,
    "tools/ds_feed_watch.py": 1,
    "tools/ds_parity_run.py": 1,
    "tools/ds_patch_diff.py": 6,
    "tools/ds_scaling_build.py": 2,
    "tools/ds_waveclear_build.py": 2,
    "tools/ds_wiki_staleness_check.py": 1,
    "tools/ds_windup_offset_compare.py": 2,
    "tools/gated_g101_cs_cards.py": 3,
    "tools/gated_g103_cc_pressure.py": 2,
    "tools/gated_g232_layout_diff.py": 3,
    "tools/gated_g237_lband_shadow.py": 1,
    "tools/gated_g239_wave_clock.py": 2,
    "tools/gated_g240_ratio_spot.py": 30,
    "tools/gated_g241_ocr_native.py": 1,
    "tools/gated_g311_cc_blended_chip.py": 2,
    "tools/gated_g412_capgap_chip.py": 3,
    "tools/gated_g416_counter_chips.py": 1,
    "tools/gated_g417_onhit_render.py": 1,
    "tools/gated_g424_calib_ready.py": 2,
    "tools/gated_g426_pgr_edge.py": 1,
    "tools/gated_g506_debounce_lag.py": 1,
    "tools/gated_live_probe.py": 2,
    "tools/gated_lx06_events_check.py": 2,
    "tools/gated_lx11_minimap_check.py": 11,
    "tools/gated_tft15_planner.py": 1,
    "tools/gated_tft_lt02r.py": 3,
    "tools/gen_state_schema.py": 1,
    "tools/hotfix_ranged_only_melee_loadouts.py": 1,
    "tools/hotkey_listener.py": 1,
    "tools/ignored_prune_manifest.py": 1,
    "tools/inbox_responder_export.py": 3,
    "tools/inbox_responder_prompt.py": 7,
    "tools/lane_doc_sections.py": 6,
    "tools/lane_usage_median.py": 1,
    "tools/moon_sync_poller.py": 1,
    "tools/perseus_recall.py": 1,
    "tools/phase_watcher.py": 2,
    "tools/precommit_gate.py": 3,
    "tools/progress_watch.py": 3,
    "tools/ratchet_rules_union.py": 3,
    "tools/rc_facts.py": 1,
    "tools/regen_arena_laning_table.py": 3,
    "tools/regen_ranged_marksman_builds_item213.py": 6,
    "tools/repin_subagent_cli.py": 7,
    "tools/replay_session.py": 1,
    "tools/rewrite_sha_citations.py": 1,
    "tools/run_phase2_perf.py": 1,
    "tools/session_checklist.py": 6,
    "tools/sibling_name_sweep.py": 6,
    "tools/spec_watch.py": 6,
    "tools/strip_em_dashes.py": 1,
    "tools/tft_cv_accuracy.py": 2,
    "tools/upstream_drift_check.py": 2,
    "tools/web_ascii_sweep.py": 1,
    "vision_server/_inference.py": 3,
    "vision_server/_pool.py": 2,
    "vision_server/_stats.py": 3,
}

# The frozen files that carry a row (CLAUDE.md "Frozen files"): counted, never edited.
_FROZEN_ROWS = {
    "core/game_snapshot.py": 1,
    "core/log_setup.py": 1,
    "lcu/lcu_client.py": 1,
    "ops/rc_supervisor.py": 3,
}

# Packaging-owned files (ops/launcher/**): counted only.
_LAUNCHER_ROWS = {
    "ops/launcher/service_host.py": 24,
    "ops/launcher/update_cycle.py": 1,
    "ops/launcher/updater.py": 73,
}

# s201 landing merge: re-measured on the merged tree of the seven s144 lanes
_TOP_EXCEPTIONS = {"ValueError": 443, "RuntimeError": 61, "TypeError": 38, "SystemExit": 37, "ParseError": 34, "Refused": 30}
_DISTINCT_EXCEPTIONS = 118   # REL-4 s185 C39: updater.ShellTooOldError (2 sites moved off ManifestError)
_MULTI_LINE_FSTRINGS = 193
_ATTRIBUTE_CALLEES = 16
_FIELD_SPLIT = {1: 716, 2: 364, 3: 74, 4: 21, 5: 1}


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
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"], d["end_location"]["row"], d["location"]["column"] - 1))
    return sorted(out)


def _raise_for_span(tree: ast.AST, lines: list[str], row: int, col: int) -> ast.Raise:
    """The ``raise Name(f"...")`` whose first argument starts at the (row, char column) of a finding."""
    byte_col = len(lines[row - 1][:col].encode("utf-8"))
    hits = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call) and node.exc.args:
            arg = node.exc.args[0]
            if isinstance(arg, ast.JoinedStr) and arg.lineno == row and arg.col_offset == byte_col:
                hits.append(node)
    assert len(hits) == 1, f"row {row}: {len(hits)} raise calls start an f-string there"
    return hits[0]


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, *_ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production EM102 census moved: a new finding is a new f-string raise (assign the message to a "
        f"variable first, or add a row here on purpose); a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    assert sum(_CENSUS.values()) == 1176
    assert len(_CENSUS) == 264
    assert sum(1 for n in _CENSUS.values() if n == 1) == 86
    assert max(_CENSUS.values()) == 73
    assert sum(1 for rel in _CENSUS if rel.startswith("tools/")) == 78
    assert sum(n for rel, n in _CENSUS.items() if rel.startswith("tools/")) == 284
    assert sum(1 for rel in _CENSUS if rel.startswith("core/")) == 59
    assert sum(n for rel, n in _CENSUS.items() if rel.startswith("core/")) == 264
    assert sum(n for rel, n in _CENSUS.items() if rel.startswith("ops/")) == 200
    assert not [rel for rel in _CENSUS if rel.startswith("ops/fleet_kit/")], "the vendored kit carries a row"


def test_frozen_and_packaging_rows_are_exactly_the_named_files():
    frozen = {
        "main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
        "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/__init__.py", "app/_loop.py", "app/_health_monitor.py",
        "app/_remediation.py", "app/_state_authority.py", "app/_overlay_manager.py", "app/_game_lifecycle.py",
    }
    assert {rel: n for rel, n in _CENSUS.items() if rel in frozen} == _FROZEN_ROWS
    assert {rel: n for rel, n in _CENSUS.items() if rel.startswith("ops/launcher/")} == _LAUNCHER_ROWS
    assert sum(_LAUNCHER_ROWS.values()) == 98


def test_every_site_is_the_first_argument_of_a_raise_call():
    parsed: dict[str, tuple[ast.AST, list[str]]] = {}
    names: Counter = Counter()
    fields: Counter = Counter()
    multi = attribute = 0
    for rel, first, last, col in _prod_findings():
        if rel not in parsed:
            source = (REPO_ROOT / rel).read_text(encoding="utf-8")
            parsed[rel] = (ast.parse(source), source.splitlines())
        tree, lines = parsed[rel]
        node = _raise_for_span(tree, lines, first, col)
        func = node.exc.func
        assert isinstance(func, (ast.Name, ast.Attribute)), f"{rel}:{first}: unexpected callee {type(func).__name__}"
        if isinstance(func, ast.Attribute):
            attribute += 1
            names[func.attr] += 1
        else:
            names[func.id] += 1
        fields[sum(isinstance(v, ast.FormattedValue) for v in node.exc.args[0].values)] += 1
        if last > first:
            multi += 1
    assert sum(names.values()) == 1176
    assert len(names) == _DISTINCT_EXCEPTIONS
    assert {k: names[k] for k in _TOP_EXCEPTIONS} == _TOP_EXCEPTIONS
    assert [n for _, n in names.most_common(6)] == sorted(_TOP_EXCEPTIONS.values(), reverse=True)
    assert dict(fields) == _FIELD_SPLIT
    assert multi == _MULTI_LINE_FSTRINGS
    assert attribute == _ATTRIBUTE_CALLEES


def test_ruff_toml_never_selects_the_errmsg_family():
    text = (REPO_ROOT / "ruff.toml").read_text(encoding="utf-8")
    assert re.search(r'^\s*"E"\s*,', text, re.M), "ruff.toml no longer selects the pycodestyle family"
    assert not re.search(r'^\s*"(EM|EM102|ALL)"\s*,', text, re.M), (
        "ruff.toml now selects EM102: ruff watches the rule itself, retire this census"
    )


def test_probe_flags_an_fstring_message_but_not_a_variable_or_a_plain_literal():
    src = (
        'x = 1\n'
        'raise ValueError(f"bad {x}")\n'  # row 2: flagged
        'raise mod.Error(f"bad {x}")\n'  # row 3: flagged, attribute callee
        'msg = f"bad {x}"\n'
        'raise ValueError(msg)\n'  # variable: not flagged
        'raise ValueError(f"a {x}"\n'  # rows 6-7: the f-string spans two lines
        '    f"b {x}")\n'
        'raise ValueError("bad")\n'  # plain literal is EM101, not EM102
    )
    found = sorted((d["location"]["row"], d["end_location"]["row"])
                   for d in _ruff(["--stdin-filename", "probe.py", "-"], stdin=src))
    assert found == [(2, 2), (3, 3), (6, 7)]
    tree = ast.parse(src)
    lines = src.splitlines()
    assert _raise_for_span(tree, lines, 2, 17).exc.func.id == "ValueError"
    assert _raise_for_span(tree, lines, 3, 16).exc.func.attr == "Error"
