"""S144-P-889 - ruff DOC501 (a raised exception missing from the docstring; a preview rule) is pinned as an exact production census.

Measured 2026-11-13 with ``ruff --isolated --preview --target-version py39 --select DOC501`` (ruff 0.17.3, the CI
pin) over every tracked ``.py`` that is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored
``ops/fleet_kit`` and the agent3 suite: 579 findings in 239 files, one message shape ("Raised exception ``X`` missing
from docstring"). ``ruff.toml`` does not select the rule and the stable rule set reports nothing for it, so no test
named it. Found by running ``--select ALL --preview`` over production and subtracting every rule code any test
mentions (S144-P-883 listed the unnamed codes). Ruff anchors one finding per (function, exception) on the function's
DOCSTRING statement, so a function that raises two undocumented exceptions is reported twice at the same span. The
shapes, read from the AST:

- every finding span is the docstring ``Expr`` / ``Constant`` of exactly one ``def`` (576 ``FunctionDef`` and 3
  ``AsyncFunctionDef``) - 534 distinct functions, 494 reported once and 40 reported two to four times; the span is
  one line in 137 sites and several lines in 442.
- the named exception is raised by that function's own body (nested defs excluded) in 548 sites as ``raise X`` /
  ``raise X(...)``, and in the other 31 by a bare ``raise`` inside an ``except X:`` handler that catches it.
- a docstring that already carries a ``Raises:`` section is still reported when it omits one exception (3 sites).
- 43 findings sit in frozen, byte-pinned or packaged-app modules (``core/log_setup.py`` 1, ``lcu/lcu_client.py`` 1,
  ``ops/rc_supervisor.py`` 2, ``ops/loop/slots.py`` 1, ``ops/loop/winmutex.py`` 1 and four ``ops/launcher`` files 37):
  counted, never edited, pinned by name.

The sites are counted, not rewritten: a ``Raises:`` section is prose, and 579 docstring edits would touch frozen,
byte-pinned and packaging files for no behaviour gain. A NEW undocumented raise is a new finding: document it in a
``Raises:`` section, or add or bump a row here on purpose.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_finding_is_a_docstring_of_a_function_that_raises_the_exception`` parses each file, matches the span
  to a function docstring and checks the named exception against the function's own ``raise`` statements.
- The rule is preview-only: ``test_rule_is_preview_only`` fails if a stable ruff starts reporting it, so a promoted
  rule is re-measured instead of silently double-counted.

Test code is not pinned. The run uses NO config (``--isolated``). Run it under the CI ruff (0.17.3); a different ruff
may count differently (S144-P-874 measured the same trap for E272).

Re-pinned at the s180 repo landing to the merged tree: 709 findings in 285 files (counts quoted above are the original measurement; the pinned constants below are authoritative).

Re-pinned at the s197 true-audit landing to the merged tree: 732 findings in 292 files (counts quoted above are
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

_RULES = "DOC501"
_MESSAGE_RE = re.compile(r"^Raised exception `([^`]+)` missing from docstring$")
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")
_RESERVED = ("ops/launcher/", "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/", "lcu/lcu_client.py",
             "main.py", "core/log_setup.py", "core/moon_proxy.py", "core/game_snapshot.py",
             "ops/loop/slots.py", "ops/loop/winmutex.py")
_RAISES_SECTION = re.compile(r"^\s*Raises\s*:|^\s*Raises\s*\n\s*-{3,}", re.MULTILINE)

# repo-relative file -> exact production finding count.
_CENSUS = {
    'agents/_minimap_bbox.py': 4,
    'agents/_supervisor_common.py': 1,
    'agents/_supervisor_ephemeral.py': 5,
    'agents/_supervisor_http.py': 3,
    'agents/agent2_backend/backfill_kda.py': 1,
    'agents/agent2_backend/db_migrate_kda.py': 2,
    'agents/agent2_backend/db_schema.py': 1,
    'agents/agent2_backend/file_ingest.py': 1,
    'agents/agent2_backend/game_ingest.py': 1,
    'agents/agent2_backend/pipeline/orchestrator.py': 6,
    'agents/agent2_backend/ws_server.py': 2,
    'agents/agent4_coach_mentor/ui_applier.py': 5,
    'agents/agent7_context/input_parser.py': 2,
    'agents/agent7_context/warm_session.py': 2,
    'agents/daemon_slayer/_ability_base_overrides.py': 1,
    'agents/daemon_slayer/_rank_mage.py': 1,
    'agents/daemon_slayer/_registries.py': 5,
    'agents/daemon_slayer/abilities.py': 5,
    'agents/daemon_slayer/ability_dps.py': 3,
    'agents/daemon_slayer/ability_hps.py': 1,
    'agents/daemon_slayer/beam.py': 1,
    'agents/daemon_slayer/boot_utility.py': 3,
    'agents/daemon_slayer/burst.py': 6,
    'agents/daemon_slayer/cc_conditional.py': 2,
    'agents/daemon_slayer/data_loader.py': 1,
    'agents/daemon_slayer/dps.py': 2,
    'agents/daemon_slayer/dps_sweep.py': 2,
    'agents/daemon_slayer/ehp.py': 2,
    'agents/daemon_slayer/fight_report.py': 1,
    'agents/daemon_slayer/hps.py': 2,
    'agents/daemon_slayer/hybrid.py': 1,
    'agents/daemon_slayer/onhit_dps.py': 1,
    'agents/daemon_slayer/rank.py': 1,
    'agents/daemon_slayer/scenario_matrix.py': 1,
    'agents/daemon_slayer/server.py': 43,
    'agents/daemon_slayer/ult_rates.py': 1,
    'agents/supervisor.py': 2,
    'coaches/_arena_item_advisor.py': 1,
    'coaches/adaptation_hint_cli.py': 1,
    'coaches/rune_pages.py': 1,
    'coaches/sr_draft_profile.py': 2,
    'coaches/sr_user_builds.py': 6,
    'core/anthropic_client.py': 3,
    'core/aram_comp_verdict.py': 2,
    'core/aram_item_interaction.py': 2,
    'core/archetype_picks.py': 3,
    'core/augment_external_source.py': 6,
    'core/auto_accept_pref.py': 2,
    'core/build_order_precompute.py': 1,
    'core/build_planner/planner.py': 3,
    'core/build_planner/relax.py': 6,
    'core/build_planner/replan.py': 1,
    'core/build_planner_legality.py': 1,
    'core/claude_project.py': 1,
    'core/coaching_timestamps.py': 1,
    'core/cohort_baseline.py': 2,
    'core/comp_coverage.py': 2,
    'core/daemon_slayer_client.py': 3,
    'core/damage_mix.py': 4,
    'core/data_retention.py': 1,
    'core/draft_elo.py': 1,
    'core/draft_elo_db.py': 4,
    'core/ds_calibration.py': 1,
    'core/ds_onhit_ap_roster.py': 1,
    'core/ds_support_route_overrides.py': 1,
    'core/edge_watcher.py': 1,
    'core/event_patterns.py': 1,
    'core/failed_load_gate.py': 2,
    'core/highlight_reel.py': 1,
    'core/hot_reload.py': 1,
    'core/hud_settings.py': 1,
    'core/item_wpa.py': 1,
    'core/lcu_events.py': 3,
    'core/lcu_mastery.py': 2,
    'core/league_settings.py': 1,
    'core/live_event_hub.py': 1,
    'core/live_item_tape_store.py': 1,
    'core/live_metrics.py': 1,
    'core/live_session_recorder.py': 2,
    'core/log_retention.py': 4,
    'core/log_rotation.py': 1,
    'core/log_setup.py': 1,
    'core/match_metrics.py': 3,
    'core/math_core.py': 5,
    'core/mayhem_augment_source.py': 4,
    'core/minimap_identity.py': 1,
    'core/moment_marks.py': 3,
    'core/obj_participation.py': 1,
    'core/operator_notify.py': 1,
    'core/polled_json.py': 1,
    'core/port_handoff.py': 2,
    'core/ports.py': 2,
    'core/post_game_score.py': 2,
    'core/pro_match_index.py': 5,
    'core/rank_tier_source.py': 5,
    'core/raw_documents.py': 3,
    'core/replay_analysis.py': 4,
    'core/replay_camera.py': 6,
    'core/replay_history.py': 2,
    'core/replay_roster.py': 2,
    'core/replay_seek.py': 3,
    'core/resolved_wr.py': 1,
    'core/riot_api.py': 1,
    'core/riot_retry.py': 5,
    'core/rofl_archive.py': 2,
    'core/rofl_stats_backfill.py': 2,
    'core/rune_wpa.py': 1,
    'core/screen_grab.py': 1,
    'core/sgp_client.py': 1,
    'core/shaper.py': 4,
    'core/skill_wpa.py': 1,
    'core/sr_schedule.py': 1,
    'core/summoner_spell_wpa.py': 1,
    'core/synergy_external_source.py': 6,
    'core/tft_stage_gate.py': 1,
    'core/vision_profiles.py': 1,
    'core/vision_template_match.py': 1,
    'core/vision_token.py': 1,
    'dashboard/_deterministic_coaching.py': 4,
    'dashboard/_handler.py': 1,
    'dashboard/_idempotency.py': 3,
    'dashboard/_writers.py': 3,
    'dashboard/builders_home.py': 1,
    'dashboard/routes_cc_blended_ehp_threat.py': 1,
    'dashboard/routes_cc_conditional_pressure.py': 1,
    'dashboard/routes_dictionary.py': 1,
    'dashboard/routes_ds_knobs.py': 1,
    'dashboard/routes_ds_profile.py': 1,
    'dashboard/routes_ds_relscore.py': 1,
    'dashboard/routes_duo_synergy.py': 2,
    'dashboard/routes_events.py': 1,
    'dashboard/routes_loop_control.py': 1,
    'dashboard/routes_ops_panels.py': 1,
    'dashboard/routes_scouting.py': 3,
    'dashboard/routes_snowball_elasticity.py': 1,
    'dashboard/routes_spike_curve.py': 4,
    'dashboard/routes_vision_calibrator.py': 1,
    'dashboard/server.py': 1,
    'docs/_overlap/tally_overlap.py': 2,
    'docs/_rsc_score/tally_ab.py': 1,
    'game_reader/snapshot_normalizer.py': 1,
    'item_advisor.py': 1,
    'lcu/lcu_client.py': 1,
    'lcu/lcu_rune_writer.py': 1,
    'lib/ddragon/fetch.py': 1,
    'lib/game_data/build.py': 3,
    'lib/game_data/fetch.py': 1,
    'lib/game_data/lua_text.py': 2,
    'lib/game_data/sources.py': 3,
    'lib/http/client.py': 3,
    'lib/modes.py': 1,
    'lib/scrapers/_base.py': 3,
    'lib/wiki_consent.py': 1,
    'mc/handler.py': 1,
    'ops/audit/ds_perm_swarm/build_aram_archetype_override.py': 1,
    'ops/audit/ds_perm_swarm/build_kit_axis_item_credit.py': 1,
    'ops/audit/ds_perm_swarm/build_marksman_offclass_exempt.py': 1,
    'ops/audit/ds_perm_swarm/consolidate.py': 1,
    'ops/audit/ds_perm_swarm/credit_table_check.py': 2,
    'ops/audit/ds_perm_swarm/run_consolidate.py': 2,
    'ops/audit/item_ah_drift_check.py': 2,
    'ops/audit/item_pen_drift_check.py': 2,
    'ops/audit/item_prose_drift_check.py': 5,
    'ops/audit/p6g4_regen.py': 2,
    'ops/audit/p7_arena_boots_regen.py': 2,
    'ops/launcher/first_run.py': 6,
    'ops/launcher/service_host.py': 7,
    'ops/launcher/update_cycle.py': 2,
    'ops/launcher/updater.py': 23,
    'ops/loop/drain_waves_2_3.py': 3,
    'ops/loop/executor.py': 3,
    'ops/loop/fleet_route.py': 8,
    'ops/loop/headless_env.py': 1,
    'ops/loop/inbox_tick.py': 2,
    'ops/loop/intents.py': 3,
    'ops/loop/interrupt.py': 1,
    'ops/loop/lane_backoff.py': 1,
    'ops/loop/lane_launcher.py': 5,
    'ops/loop/lane_model_log.py': 1,
    'ops/loop/lane_run_ledger.py': 1,
    'ops/loop/lane_status_landdue.py': 1,
    'ops/loop/lanes.py': 6,
    'ops/loop/proc_tree.py': 1,
    'ops/loop/repo_review.py': 1,
    'ops/loop/slots.py': 1,
    'ops/loop/steer.py': 2,
    'ops/loop/winmutex.py': 1,
    'ops/phase3_setup.py': 1,
    'ops/rc_supervisor.py': 2,
    'ops/rc_transactional_deploy.py': 9,
    'oss/win32_atomic_io/src/win32_atomic_io/_atomic.py': 1,
    'scripts/build_spell_cast_rates.py': 1,
    'scripts/cache_ddragon_assets.py': 1,
    'scripts/champion_drift_alerts.py': 3,
    'scripts/discover_champion_codes.py': 5,
    'scripts/fetch_cdragon_tft.py': 4,
    'scripts/fetch_external_tft_meta.py': 3,
    'scripts/fetch_tft_icons.py': 1,
    'scripts/patch_champion.py': 3,
    'scripts/precommit_pycompile.py': 3,
    'scripts/probe_missing_codes.py': 1,
    'scripts/repair_tft_match_rows.py': 4,
    'scripts/rewind_catchup.py': 5,
    'scripts/tft_patch_delta.py': 2,
    'scripts/validate_build_data.py': 2,
    'tft/assets/icon_cache.py': 3,
    'tft/compbook_files.py': 1,
    'tft/cv/ocr_fields.py': 2,
    'tft/cv/profile.py': 4,
    'tft/rounds/schema.py': 1,
    'tft/rounds/store.py': 4,
    'tft/sources/tft_log.py': 2,
    'tft/tft_ocr_reader.py': 1,
    'tft/tft_placement.py': 1,
    'tft/tft_roll_odds.py': 8,
    'tools/ascii_escape_py.py': 2,
    'tools/atlas_fonts.py': 3,
    'tools/backfill_match_ingest_misattribution.py': 2,
    'tools/backup_irreplaceable.py': 7,
    'tools/build_icons.py': 1,
    'tools/build_order_coverage.py': 4,
    'tools/build_portable.py': 6,
    'tools/build_python_embed.py': 5,
    'tools/build_third_party_notices.py': 1,
    'tools/bytecode_hygiene.py': 1,
    'tools/capture_amberstone_demo_shots.py': 2,
    'tools/champion_loadout_collapse_to_paths.py': 1,
    'tools/champion_loadout_sweep_item_s8.py': 4,
    'tools/ci_watchdog.py': 1,
    'tools/cost_health_watchdog.py': 1,
    'tools/credential_history_scan.py': 1,
    'tools/daemon_slayer_build_orders_generate.py': 1,
    'tools/daemon_slayer_cdragon_ratio_extract.py': 7,
    'tools/daemon_slayer_cdragon_spell_extract.py': 4,
    'tools/daemon_slayer_extract.py': 13,
    'tools/daemon_slayer_wiki_ability_extract.py': 3,
    'tools/daemon_slayer_wiki_stats_extract.py': 9,
    'tools/ddragon_mirror_refresh.py': 4,
    'tools/desktop_e2e/backend.py': 3,
    'tools/desktop_e2e/harness.py': 6,
    'tools/desktop_e2e/rails.py': 5,
    'tools/ds_cross_eval/probe_champion.py': 2,
    'tools/ds_feed_watch.py': 1,
    'tools/ds_patch_diff.py': 2,
    'tools/ds_wiki_staleness_check.py': 2,
    'tools/gated_ds_flag_eyeball.py': 1,
    'tools/gated_g101_cs_cards.py': 1,
    'tools/gated_g237_lband_shadow.py': 1,
    'tools/gated_g238_top_pick_flip.py': 3,
    'tools/gated_g239_wave_clock.py': 3,
    'tools/gated_g240_ratio_spot.py': 10,
    'tools/gated_g241_ocr_native.py': 1,
    'tools/gated_g245_spawn_stream.py': 1,
    'tools/gated_g412_capgap_chip.py': 1,
    'tools/gated_g419_cache_freeze.py': 1,
    'tools/gated_g424_calib_ready.py': 2,
    'tools/gated_live_probe.py': 2,
    'tools/gated_lx05_tape_check.py': 1,
    'tools/gated_lx11_minimap_check.py': 1,
    'tools/gated_tft15_planner.py': 1,
    'tools/gated_tft_lt02r.py': 1,
    'tools/gen_state_schema.py': 1,
    'tools/inbox_responder_export.py': 2,
    'tools/inbox_responder_prompt.py': 3,
    'tools/inbox_responder_runner.py': 2,
    'tools/landing_sampler.py': 1,
    'tools/lane_doc_sections.py': 1,
    'tools/lane_usage_median.py': 1,
    'tools/lcu_push_watcher.py': 1,
    'tools/md_guard_selector.py': 1,
    'tools/moon_sync_poller.py': 3,
    'tools/perf/release_qa.py': 3,
    'tools/perf/sampler.py': 1,
    'tools/perf/soak.py': 1,
    'tools/perseus_recall.py': 1,
    'tools/phase_watcher.py': 1,
    'tools/precommit_gate.py': 4,
    'tools/progress_watch.py': 4,
    'tools/ratchet_rules_union.py': 1,
    'tools/rc_facts.py': 2,
    'tools/rc_lane_cost.py': 1,
    'tools/regen_ranged_marksman_builds_item213.py': 4,
    'tools/repin_subagent_cli.py': 4,
    'tools/replay_session.py': 1,
    'tools/rm_id_registry.py': 2,
    'tools/rofl_tracked_backfill.py': 1,
    'tools/screen_agent.py': 3,
    'tools/session_checklist.py': 3,
    'tools/shadow_archive_split.py': 2,
    'tools/sibling_name_sweep.py': 4,
    'tools/slot_bucket_audit.py': 1,
    'tools/spec_watch.py': 1,
    'tools/stamp_version.py': 2,
    'tools/stop_claim_gate.py': 2,
    'tools/upstream_drift_check.py': 4,
    'vision_server/_config.py': 1,
    'vision_server/_http.py': 3,
    'vision_server/_inference.py': 2,
    'vision_server/_pool.py': 2,
    'vision_server/_stats.py': 3,
}

# +1 at s144 repo cycle 1136: ops/loop/executor.py permission_mode raises
# ValueError on a junk config value (S144-P-1265); its one-line docstring
# names the raise without a Raises section.
# s185 C49: +2 in tools/build_portable.py. s144 lane/repo: +1 each in _read_prior_report
# (S144-P-1349) and _parse_json (S144-P-1350); both docstrings name the raise in prose.
# s201 landing merge: re-measured on the merged tree of the seven s144 lanes
_DIRECT_RAISES = 709   # RM-2249: 710 -> 709; s185 C49: +2 in tools/build_portable.py
_BARE_RERAISES = 42
_DISTINCT_FUNCTIONS = 690
_ASYNC_FUNCTIONS = 4
# +1 at s144 true-audit cycle 560: coaches/sr_user_builds.py
# _read_cached_locked documents the OSError it re-raises (S144-T-2218); its
# ValueError finding stays undocumented on purpose - that raise is caught by
# the function's own corrupt-store handler and never escapes.
_SECTION_DOCSTRINGS = 7

# The reserved (frozen, byte-pinned or packaged-app) rows, pinned by name so such a file gaining a finding is visible.
_RESERVED_ROWS = {
    "core/log_setup.py": 1,
    "lcu/lcu_client.py": 1,
    "ops/launcher/first_run.py": 6,
    "ops/launcher/service_host.py": 7,
    "ops/launcher/update_cycle.py": 2,
    "ops/launcher/updater.py": 23,
    "ops/loop/slots.py": 1,
    "ops/loop/winmutex.py": 1,
    "ops/rc_supervisor.py": 2,
}

_FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)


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


def _prod_findings() -> list[tuple[str, int, int, int, int, str]]:
    """(file, row, col, end_row, end_col, message), columns 0-based character offsets, sorted."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"], d["location"]["column"] - 1, d["end_location"]["row"],
                        d["end_location"]["column"] - 1, d["message"]))
    return sorted(out)


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, *_ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production DOC501 census moved: a new undocumented raise is a new finding "
        "(document it in a Raises section, or add a row here on purpose), "
        f"a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    assert sum(_CENSUS.values()) == 751
    assert len(_CENSUS) == 300
    assert _DIRECT_RAISES + _BARE_RERAISES == 751
    reserved = {rel: n for rel, n in _CENSUS.items() if rel.startswith(_RESERVED)}
    assert reserved == _RESERVED_ROWS
    assert sum(reserved.values()) == 44


def _last_name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Call):
        node = node.func
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _own_nodes(fn: ast.AST):
    """The nodes of a function body, without descending into nested defs, classes or lambdas."""
    stack = list(fn.body)
    while stack:
        node = stack.pop()
        if isinstance(node, (*_FUNCS, ast.ClassDef, ast.Lambda)):
            continue
        yield node
        stack.extend(ast.iter_child_nodes(node))


def _raised_names(fn: ast.AST) -> tuple[set, set]:
    """(names raised directly, names caught by an except handler that re-raises bare)."""
    direct: set = set()
    reraised: set = set()
    for node in _own_nodes(fn):
        if isinstance(node, ast.Raise) and node.exc is not None:
            direct.add(_last_name(node.exc))
        elif (
            isinstance(node, ast.ExceptHandler)
            and node.type is not None
            and any(isinstance(n, ast.Raise) and n.exc is None for n in ast.walk(node))
        ):
            types = node.type.elts if isinstance(node.type, ast.Tuple) else [node.type]
            reraised.update(_last_name(t) for t in types)
    return direct, reraised


def test_every_finding_is_a_docstring_of_a_function_that_raises_the_exception():
    direct_sites = 0
    reraise_sites = 0
    section_docstrings = 0
    async_sites = 0
    functions: set = set()
    parsed: dict[str, tuple[list[str], dict[tuple[int, int, int, int], ast.AST]]] = {}
    for rel, row, col, end_row, end_col, message in _prod_findings():
        match = _MESSAGE_RE.match(message)
        assert match, message
        exc = match.group(1).split(".")[-1]
        if rel not in parsed:
            source = (REPO_ROOT / rel).read_text(encoding="utf-8")
            index = {}
            for fn in ast.walk(ast.parse(source)):
                if not isinstance(fn, _FUNCS):
                    continue
                first = fn.body[0]
                if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                    index[(first.lineno, first.col_offset, first.end_lineno, first.end_col_offset)] = fn
            parsed[rel] = (source.splitlines(), index)
        lines, index = parsed[rel]
        # ast offsets are UTF-8 byte offsets, ruff's are characters: convert on the source lines.
        key = (row, len(lines[row - 1][:col].encode("utf-8")), end_row,
               len(lines[end_row - 1][:end_col].encode("utf-8")))
        assert key in index, f"{rel}:{row} the finding span is not the docstring statement of a def"
        fn = index[key]
        functions.add((rel, fn.lineno))
        async_sites += isinstance(fn, ast.AsyncFunctionDef)
        direct, reraised = _raised_names(fn)
        if exc in direct:
            direct_sites += 1
        else:
            assert exc in reraised, f"{rel}:{row} {fn.name} does not raise {exc} directly or by bare re-raise"
            reraise_sites += 1
        section_docstrings += bool(_RAISES_SECTION.search(ast.get_docstring(fn, clean=False) or ""))
    assert direct_sites == _DIRECT_RAISES
    assert reraise_sites == _BARE_RERAISES
    assert len(functions) == _DISTINCT_FUNCTIONS
    assert async_sites == _ASYNC_FUNCTIONS
    assert section_docstrings == _SECTION_DOCSTRINGS


def test_rule_is_preview_only():
    """A stable ruff reports nothing for DOC501; if that changes the census must be re-measured."""
    assert _ruff(sorted(_CENSUS), preview=False) == []


def test_probe_flags_an_undocumented_raise_but_not_the_near_misses():
    """A raise missing from the docstring (direct, or a bare re-raise in an except) is flagged; a documented raise, a
    function with no docstring and a function that raises nothing are not."""
    src = (
        "def a(x):\n"
        '    """Doc."""\n'  # row 2: flagged (direct raise)
        "    raise ValueError(x)\n"
        "\n"
        "def b(x):\n"
        '    """Doc.\n'
        "\n"
        "    Raises:\n"
        "        ValueError: always.\n"
        '    """\n'  # documented, not flagged
        "    raise ValueError(x)\n"
        "\n"
        "def c(x):\n"
        "    raise ValueError(x)\n"  # no docstring, not flagged
        "\n"
        "def d(x):\n"
        '    """Doc."""\n'  # row 17: flagged (bare re-raise)
        "    try:\n"
        "        pass\n"
        "    except OSError:\n"
        "        raise\n"
        "\n"
        "def e(x):\n"
        '    """Doc."""\n'
        "    return x\n"  # raises nothing, not flagged
    )
    found = [(d["location"]["row"], d["message"]) for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=src)]
    assert found == [
        (2, "Raised exception `ValueError` missing from docstring"),
        (17, "Raised exception `OSError` missing from docstring"),
    ]
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=src, preview=False) == []
