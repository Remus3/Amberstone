"""S144-P-890 - ruff PLW0717 (too many statements in a try clause; a preview rule) is pinned as an exact production census.

Measured 2026-11-13 with ``ruff --isolated --preview --target-version py39 --select PLW0717`` (ruff 0.17.3, the CI
pin) over every tracked ``.py`` that is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored
``ops/fleet_kit`` and the agent3 suite: 702 findings in 329 files (re-pinned at the s180 repo landing), one message shape ("Try clause contains too many
statements (N > 5)"). ``ruff.toml`` does not select the rule and the stable rule set reports nothing for it, so no
test named it. Found by running ``--select ALL --preview`` over production and subtracting every rule code any test
mentions (S144-P-883 listed the unnamed codes; S144-P-889 left DOC201 and this one). The shapes, read from the AST:

- every finding span is the three-character ``try`` keyword of exactly one ``ast.Try`` statement (no ``try*``, no
  statement that is not a ``try``), one finding per statement, 702 distinct statements.
- the number in the message is reproduced EXACTLY by a pylint-style statement count over the ``try`` body that this
  file implements (``_count``): every simple statement is 1, an ``if`` is 1 plus its body and 1 plus the body of each
  ``elif`` / ``else`` clause, a ``for`` adds only its body and ``else``, a ``while`` is 1 plus both, ``with`` / ``def``
  are 1 plus the body, a ``class`` adds only its body, a ``return`` adds nothing, a nested ``try`` is 1 plus its body,
  +1 plus the ``else``, +2 plus the ``finally``, +1 when it has several handlers and +1 plus the body per handler. A
  ``return`` is free and a ``for`` header is free, so a count is not the number of lines.
- 46 of the statements have several ``except`` handlers, 28 a ``finally`` clause and 2 an ``else`` clause.
- 45 findings sit in frozen, byte-pinned or packaged-app modules (``app/__init__.py`` 2, ``app/_game_lifecycle.py`` 8,
  ``app/_remediation.py`` 1, ``core/log_setup.py`` 2, ``core/moon_proxy.py`` 3, ``lcu/lcu_client.py`` 4, ``main.py`` 5,
  ``ops/rc_dev_runtime.py`` 2, ``ops/rc_supervisor.py`` 10 and three ``ops/launcher`` files 8): counted, never
  edited, pinned by name.

The sites are counted, not rewritten: a try clause is narrowed by moving statements out of it, which changes which
exceptions are caught, and 702 such edits would touch frozen, byte-pinned and packaging files for no behaviour gain.
A NEW wide try clause is a new finding: narrow it (or extract a helper), or add or bump a row here on purpose.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_finding_is_a_try_keyword_and_the_message_count_is_reproduced`` parses each file, matches the span to
  an ``ast.Try`` and recomputes the statement count from the body.
- The rule is preview-only: ``test_rule_is_preview_only`` fails if a stable ruff starts reporting it, so a promoted
  rule is re-measured instead of silently double-counted.

Test code is not pinned. The run uses NO config (``--isolated``). Run it under the CI ruff (0.17.3); a different ruff
may count differently (S144-P-874 measured the same trap for E272).

Re-pinned at the s197 true-audit landing to the merged tree: 692 findings in 332 files (counts quoted above are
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

_RULES = "PLW0717"
_MESSAGE_RE = re.compile(r"^Try clause contains too many statements \((\d+) > 5\)$")
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")
_RESERVED = ("ops/launcher/", "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/", "lcu/lcu_client.py",
             "main.py", "core/log_setup.py", "core/moon_proxy.py", "core/game_snapshot.py",
             "ops/loop/slots.py", "ops/loop/winmutex.py")

# repo-relative file -> exact production finding count.
_CENSUS = {
    'agents/_supervisor_common.py': 3,
    'agents/_supervisor_ephemeral.py': 1,
    'agents/_supervisor_http.py': 2,
    'agents/agent1_lead/scheduler.py': 3,
    'agents/agent2_backend/migration_rewind.py': 1,
    'agents/agent2_backend/win_reconcile.py': 1,
    'agents/agent2_backend/ws_server.py': 2,
    "agents/agent4_coach_mentor/advisory_sweeper.py": 1,
    "agents/agent5_ui/champion_fallback.py": 1,
    'agents/daemon_slayer/_rune_hsp_amp.py': 1,
    'agents/daemon_slayer/_rune_self_heal.py': 1,
    'agents/daemon_slayer/_scaling_hsp.py': 1,
    'agents/daemon_slayer/fight_report.py': 5,
    'agents/daemon_slayer/focus_board.py': 2,
    'agents/daemon_slayer/geometry.py': 1,
    'agents/daemon_slayer/hybrid.py': 1,
    'agents/daemon_slayer/kit_axis_credit.py': 1,
    'agents/daemon_slayer/missile.py': 1,
    'agents/daemon_slayer/recharge_ledger.py': 1,
    'agents/daemon_slayer/scenario_matrix.py': 1,
    'agents/daemon_slayer/server.py': 2,
    'agents/supervisor.py': 5,
    'app/__init__.py': 2,
    'app/_game_lifecycle.py': 8,
    'app/_remediation.py': 1,
    'coach_integration/_coach.py': 6,
    'coach_integration/archetype_dispatch.py': 1,
    'coaches/_base_coach.py': 5,
    'coaches/adaptation_hint_aggregates.py': 1,
    'coaches/adaptation_hint_champion.py': 1,
    'coaches/aram_coach.py': 7,
    'coaches/aram_team_analyzer.py': 1,
    'coaches/arena_coach.py': 8,
    'coaches/brawl_coach.py': 3,
    'coaches/champ_select_coach.py': 1,
    'coaches/experimental_builder.py': 1,
    'coaches/loadout_resolver.py': 4,
    'coaches/replay_coach.py': 2,
    'core/aftergame_summary.py': 1,
    'core/anthropic_client.py': 1,
    'core/anvil_shadow.py': 3,
    'core/aram_coach_shadow.py': 2,
    'core/aram_comp_verdict.py': 2,
    'core/aram_deterministic_coach.py': 2,
    'core/aram_fight_risk.py': 1,
    'core/aram_item_interaction_context.py': 1,
    'core/archetype_picks.py': 5,
    'core/arena_augment_playline.py': 1,
    'core/arena_coach_shadow.py': 2,
    'core/arena_deterministic_coach.py': 1,
    'core/arena_target_rule.py': 1,
    'core/augment_external_source.py': 1,
    'core/augment_recommender.py': 1,
    'core/augment_shadow.py': 3,
    'core/build_planner/fed_threat.py': 3,
    'core/champ_select_advisor_deterministic.py': 2,
    'core/champ_select_shadow.py': 1,
    'core/champion_movespeed.py': 3,
    'core/coach_trace.py': 2,
    'core/cost_tracker.py': 3,
    'core/daemon_slayer_client.py': 2,
    'core/data_retention.py': 1,
    'core/death_recap.py': 4,
    'core/decision_detector.py': 1,
    'core/det_coach_shadow.py': 1,
    'core/disk_guard.py': 1,
    'core/district_fusion.py': 2,
    'core/ds_calibration.py': 1,
    'core/ds_calibration_agreement.py': 2,
    'core/ds_coach_shadow.py': 1,
    'core/duration_winrate.py': 1,
    'core/feature_policy.py': 3,
    'core/game_window.py': 1,
    'core/highlight_reel.py': 1,
    'core/hot_reload.py': 2,
    'core/hotkeys.py': 1,
    'core/http_host_gate.py': 2,
    'core/hz_build_shadow.py': 2,
    'core/hz_choice_shadow.py': 2,
    'core/item_wpa.py': 1,
    'core/laning_cv_overrides.py': 1,
    'core/laning_scenario_precompute.py': 1,
    'core/lcu_events.py': 1,
    'core/lcu_pool.py': 1,
    'core/live_benchmark_band_shadow.py': 1,
    'core/live_event_hub.py': 1,
    'core/live_item_tape_store.py': 1,
    'core/live_metrics.py': 2,
    'core/live_session_recorder.py': 1,
    'core/log_rotation.py': 1,
    'core/log_setup.py': 2,
    'core/macro_context.py': 1,
    'core/macro_decision_tree.py': 2,
    'core/macro_response.py': 1,
    'core/macro_response_shadow.py': 2,
    'core/match_db.py': 1,
    'core/match_metrics.py': 1,
    'core/metrics_cache.py': 2,
    'core/mia_reachability.py': 1,
    'core/minimap_blob_detect.py': 4,
    'core/minimap_districts.py': 4,
    'core/minimap_identity.py': 5,
    'core/minimap_presence.py': 2,
    'core/mode_capabilities.py': 1,
    'core/moon_proxy.py': 3,
    'core/next_buy_fallback.py': 4,
    'core/obj_participation.py': 1,
    'core/objective_playbook.py': 1,
    'core/objective_playbook_shadow.py': 2,
    'core/obs_frame_source.py': 2,
    'core/obs_publisher.py': 3,
    'core/obs_recorder.py': 1,
    'core/op_score_curve.py': 1,
    'core/opening_tendency.py': 1,
    'core/ops_panels.py': 1,
    'core/patch_impact.py': 1,
    'core/perf_curve.py': 1,
    'core/polled_json.py': 1,
    'core/precomputed_build_coach.py': 1,
    'core/precomputed_replay_narrative.py': 1,
    'core/rank_tier_source.py': 1,
    'core/recycle_bin.py': 2,
    'core/replay_history.py': 1,
    'core/replay_narrative_shadow.py': 2,
    'core/resource_manager.py': 2,
    'core/riot_api_cache.py': 9,
    'core/rofl_archive.py': 1,
    'core/role_bracket_bench.py': 1,
    'core/rune_wpa.py': 1,
    'core/screen_grab.py': 1,
    'core/self_cast_log.py': 1,
    'core/skill_wpa.py': 1,
    'core/skins.py': 2,
    'core/smoothed_rates_101qq.py': 1,
    'core/sr_aram_worker.py': 2,
    'core/summoner_spell_wpa.py': 1,
    'core/synergy_external_source.py': 1,
    'core/tft_worker.py': 3,
    'core/vision_atlas_precompute.py': 5,
    'core/vision_fusion.py': 3,
    'core/vision_profiles.py': 5,
    'core/vision_region_atlas.py': 1,
    'core/vision_routing.py': 2,
    'core/vision_template_match.py': 5,
    'core/vision_tesseract.py': 3,
    'core/vision_tracker.py': 2,
    'core/vod_retention.py': 1,
    'dashboard/_champ_select_deterministic.py': 2,
    'dashboard/_deterministic_coaching.py': 16,
    'dashboard/_handler.py': 3,
    'dashboard/_lcu_inprocess.py': 2,
    'dashboard/_liveclient.py': 6,
    'dashboard/_state_builder.py': 5,
    'dashboard/builders.py': 2,
    'dashboard/builders_home.py': 3,
    'dashboard/builders_last_match.py': 2,
    'dashboard/builders_lcu_enrich.py': 2,
    'dashboard/routes_adaptive_summoners.py': 2,
    'dashboard/routes_aram_balance.py': 1,
    'dashboard/routes_ban_suggest.py': 1,
    'dashboard/routes_ban_suggestions.py': 1,
    'dashboard/routes_bench_rank_tier.py': 1,
    'dashboard/routes_bench_role_bracket.py': 1,
    'dashboard/routes_build_plan.py': 2,
    'dashboard/routes_champ_benchmarks.py': 1,
    'dashboard/routes_coach.py': 4,
    'dashboard/routes_damage_mix.py': 1,
    'dashboard/routes_diag.py': 4,
    'dashboard/routes_dictionary.py': 2,
    'dashboard/routes_draft_elo.py': 1,
    'dashboard/routes_draft_score.py': 2,
    'dashboard/routes_ds_combo.py': 1,
    'dashboard/routes_ds_knobs.py': 1,
    'dashboard/routes_ds_matchup.py': 2,
    'dashboard/routes_ds_profile.py': 2,
    'dashboard/routes_ds_relscore.py': 1,
    'dashboard/routes_ds_shape.py': 1,
    'dashboard/routes_ds_skill_order.py': 1,
    'dashboard/routes_ds_statcheck.py': 1,
    'dashboard/routes_ds_sweep.py': 1,
    'dashboard/routes_duo_synergy.py': 2,
    'dashboard/routes_history.py': 1,
    'dashboard/routes_item_wpa.py': 2,
    'dashboard/routes_loadout.py': 5,
    'dashboard/routes_lobby_aux.py': 2,
    'dashboard/routes_loop_control.py': 1,
    'dashboard/routes_loop_monitor.py': 1,
    'dashboard/routes_loop_status.py': 1,
    'dashboard/routes_moon_sync.py': 1,
    'dashboard/routes_patch_impact.py': 1,
    'dashboard/routes_peel_priority.py': 1,
    'dashboard/routes_personal_context.py': 1,
    'dashboard/routes_pickban.py': 6,
    'dashboard/routes_player_profile.py': 1,
    'dashboard/routes_playstyle_labels.py': 1,
    'dashboard/routes_post_game_wpa.py': 2,
    'dashboard/routes_recordings.py': 1,
    'dashboard/routes_replay_events.py': 2,
    'dashboard/routes_rune_wpa.py': 2,
    'dashboard/routes_scouting.py': 1,
    'dashboard/routes_session_hygiene.py': 1,
    'dashboard/routes_skill_wpa.py': 2,
    'dashboard/routes_spike_curve.py': 3,
    'dashboard/routes_sr_draft.py': 1,
    'dashboard/routes_sr_user_builds.py': 2,
    'dashboard/routes_state.py': 14,
    'dashboard/routes_static.py': 2,
    'dashboard/routes_summspell_wpa.py': 2,
    'dashboard/routes_tft.py': 1,
    'dashboard/routes_vision_calibrator.py': 4,
    'dashboard/routes_ward_heat.py': 1,
    'dashboard/server.py': 1,
    'game_reader/poller.py': 6,
    'game_reader/snapshot_normalizer.py': 6,
    'lcu/draft_log.py': 2,
    'lcu/lcu_client.py': 4,
    'lcu/lcu_postgame_collector.py': 8,
    'lcu/lcu_pregame.py': 2,
    'lcu/lcu_rune_writer.py': 10,
    'lib/http/client.py': 1,
    'lib/ingest_receipt.py': 1,
    'lib/rewind_live_writer.py': 1,
    'lib/scrapers/_base.py': 1,
    'main.py': 5,
    'mc/handler.py': 1,
    'mc/server.py': 1,
    'modes/shared_vision.py': 4,
    'modules/cache_engine.py': 1,
    'ops/launcher/first_run.py': 2,
    'ops/launcher/service_host.py': 5,
    'ops/launcher/updater.py': 1,
    'ops/loop/drain_waves_2_3.py': 2,
    'ops/loop/executor.py': 1,
    'ops/loop/fleet_route.py': 1,
    'ops/loop/headless_env.py': 1,
    'ops/loop/lane_backoff.py': 1,
    'ops/loop/lane_launcher.py': 2,
    'ops/loop/lane_run_ledger.py': 1,
    'ops/loop/lanes.py': 1,
    'ops/loop/loop_controller.py': 2,  # S144-P-1264: meter's per-file try holds only the read now
    'ops/loop/proc_tree.py': 1,
    'ops/loop/repo_review.py': 1,
    'ops/loop/usage_cause.py': 1,
    'ops/rc_dev_runtime.py': 2,
    'ops/rc_incident_log.py': 1,
    'ops/rc_self_monitor.py': 1,
    'ops/rc_supervisor.py': 10,
    'ops/rc_transactional_deploy.py': 5,
    'performance_tracker.py': 4,
    'scripts/audit_ddragon_items.py': 1,
    'scripts/build_spell_cast_rates.py': 1,
    'scripts/data_pipeline.py': 1,
    'scripts/download_aram_icons.py': 1,
    'scripts/fetch_cdragon_pbe.py': 2,
    'scripts/probe_missing_codes.py': 1,
    'scripts/repair_tft_match_rows.py': 1,
    'scripts/retrofill_match_metrics.py': 1,
    'scripts/rewind_catchup.py': 2,
    'scripts/rewind_dedup_children.py': 2,
    'scripts/rewind_timeline_backfill.py': 2,
    'scripts/tft_patch_delta.py': 2,
    'tft/rounds/store.py': 3,
    'tft/tft_coach_engine.py': 2,
    'tft/tft_final_board.py': 1,
    'tft/tft_live_analysis.py': 8,
    'tft/tft_ocr_reader.py': 2,
    'tft/tft_scouting.py': 1,
    'tft/tft_standalone.py': 2,
    'tft/tft_state_reader.py': 4,
    'tft/tft_vision_reader.py': 1,
    'tools/backfill_match_ingest_misattribution.py': 1,
    'tools/backup_irreplaceable.py': 1,
    'tools/bootstrap_env_check.py': 2,
    'tools/build_python_embed.py': 1,
    'tools/build_shell.py': 1,
    'tools/bytecode_hygiene.py': 1,
    'tools/ci_watchdog.py': 1,
    'tools/console_flash_detector.py': 1,
    'tools/cost_health_watchdog.py': 1,
    'tools/credential_history_scan.py': 1,
    'tools/daemon_slayer_cdragon_ratio_extract.py': 1,
    'tools/daemon_slayer_wiki_stats_extract.py': 1,
    'tools/desktop_e2e/harness.py': 1,
    'tools/ds_block_scanner.py': 1,
    'tools/ds_feed_watch.py': 2,
    'tools/ds_form_index_prefilter.py': 1,
    'tools/ds_wiki_staleness_check.py': 2,
    'tools/gated_b29_window_parity.py': 1,
    'tools/gated_frame_readback.py': 1,
    'tools/gated_g232_layout_diff.py': 1,
    'tools/gated_g236_loadout_push.py': 1,
    'tools/gated_g239_wave_clock.py': 1,
    'tools/gated_g242_zoi_check.py': 1,
    'tools/gated_g312_aram_debounce_lag.py': 1,
    'tools/gated_g506_debounce_lag.py': 1,
    "tools/gated_g718_carry_fold.py": 1,
    'tools/gated_lx01_draft_check.py': 1,
    'tools/gated_lx04_cast_check.py': 1,
    'tools/gated_lx05_tape_check.py': 1,
    'tools/gated_lx06_events_check.py': 2,
    'tools/gated_lx11_minimap_check.py': 1,
    'tools/gated_tls_2999_probe.py': 1,
    'tools/hotkey_listener.py': 2,
    'tools/hz_mismatch_diagnose.py': 1,
    'tools/inbox_responder_runner.py': 7,
    'tools/landing_sampler.py': 1,
    'tools/lcu_agent.py': 5,
    'tools/lcu_push_watcher.py': 1,
    'tools/live_write_tracer.py': 1,
    'tools/mine_event_patterns.py': 1,
    'tools/moon_sync_poller.py': 7,
    'tools/overlay_legibility_preview.py': 1,
    'tools/package_portable.py': 1,
    'tools/perf/sampler.py': 1,
    'tools/phase_watcher.py': 1,
    'tools/probe_101qq_hero_rank_double.py': 1,
    'tools/ratchet_rules_union.py': 1,
    'tools/rc_facts.py': 9,  # S144-P-1199: a dead stdin reader def dropped
    'tools/regen_ranged_marksman_builds_item213.py': 1,
    'tools/replay_build_order_validate.py': 1,
    'tools/run_phase2_perf.py': 1,
    'tools/screen_agent.py': 4,
    'tools/session_checklist.py': 1,
    'tools/shadow_archive_split.py': 1,
    'tools/sibling_name_sweep.py': 4,
    'tools/stop_claim_gate.py': 4,
    'tools/truth_gate.py': 1,
    'tools/upstream_drift_check.py': 5,
    'vision_server/_frame.py': 3,
    'vision_server/_http.py': 3,
    'vision_server/_inference.py': 4,
    'vision_server/_reap.py': 2,
}

_SEVERAL_HANDLERS = 44
_WITH_FINALLY = 28
_WITH_ELSE = 2

# The reserved (frozen, byte-pinned or packaged-app) rows, pinned by name so such a file gaining a finding is visible.
_RESERVED_ROWS = {
    "app/__init__.py": 2,
    "app/_game_lifecycle.py": 8,
    "app/_remediation.py": 1,
    "core/log_setup.py": 2,
    "core/moon_proxy.py": 3,
    "lcu/lcu_client.py": 4,
    "main.py": 5,
    "ops/launcher/first_run.py": 2,
    "ops/launcher/service_host.py": 5,
    "ops/launcher/updater.py": 1,
    "ops/rc_dev_runtime.py": 2,
    "ops/rc_supervisor.py": 10,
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
        "production PLW0717 census moved: a new wide try clause is a new finding "
        "(narrow it, or add a row here on purpose), a missing one means the row is stale. "
        f"actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    assert sum(_CENSUS.values()) == 689
    assert len(_CENSUS) == 332
    reserved = {rel: n for rel, n in _CENSUS.items() if rel.startswith(_RESERVED)}
    assert reserved == _RESERVED_ROWS
    assert sum(reserved.values()) == 45


def _count(stmts: list, lines: list[str]) -> int:
    """Pylint-style statement count of a block, as ruff's PLW0717 reads it (verified on all 702 production sites)."""
    n = 0
    for s in stmts:
        if isinstance(s, ast.If):
            n += 1 + _count(s.body, lines)
            rest = s.orelse
            while rest:
                head = rest[0]
                text = lines[head.lineno - 1]
                is_elif = (len(rest) == 1 and isinstance(head, ast.If) and text.lstrip().startswith("elif")
                           and head.col_offset == len(text) - len(text.lstrip()))
                if is_elif:
                    n += 1 + _count(head.body, lines)
                    rest = head.orelse
                else:
                    n += 1 + _count(rest, lines)
                    break
        elif isinstance(s, (ast.For, ast.AsyncFor)):
            n += _count(s.body, lines) + _count(s.orelse, lines)
        elif isinstance(s, ast.While):
            n += 1 + _count(s.body, lines) + _count(s.orelse, lines)
        elif isinstance(s, ast.Match):
            n += 1 + sum(_count(c.body, lines) for c in s.cases)
        elif isinstance(s, ast.Try):
            n += 1 + _count(s.body, lines)
            if s.orelse:
                n += 1 + _count(s.orelse, lines)
            if s.finalbody:
                n += 2 + _count(s.finalbody, lines)
            if len(s.handlers) > 1:
                n += 1
            for handler in s.handlers:
                n += 1 + _count(handler.body, lines)
        elif isinstance(s, (*_FUNCS, ast.With, ast.AsyncWith)):
            n += 1 + _count(s.body, lines)
        elif isinstance(s, ast.ClassDef):
            n += _count(s.body, lines)
        elif isinstance(s, ast.Return):
            continue
        else:
            n += 1
    return n


def _try_index(source: str) -> dict[tuple[int, int], ast.Try]:
    return {(t.lineno, t.col_offset): t for t in ast.walk(ast.parse(source)) if isinstance(t, ast.Try)}


def test_every_finding_is_a_try_keyword_and_the_message_count_is_reproduced():
    several = with_finally = with_else = 0
    seen: set = set()
    parsed: dict[str, tuple[list[str], dict[tuple[int, int], ast.Try]]] = {}
    for rel, row, col, end_row, end_col, message in _prod_findings():
        match = _MESSAGE_RE.match(message)
        assert match, message
        if rel not in parsed:
            source = (REPO_ROOT / rel).read_text(encoding="utf-8")
            parsed[rel] = (source.splitlines(), _try_index(source))
        lines, index = parsed[rel]
        assert (end_row, end_col - col) == (row, 3), f"{rel}:{row} the finding span is not the 3-char try keyword"
        # ast offsets are UTF-8 byte offsets, ruff's are characters: convert on the source line.
        key = (row, len(lines[row - 1][:col].encode("utf-8")))
        assert key in index, f"{rel}:{row} the finding span is not the start of a try statement"
        assert lines[row - 1][col:col + 3] == "try"
        assert (rel, row) not in seen, f"{rel}:{row} reported twice"
        seen.add((rel, row))
        node = index[key]
        n = int(match.group(1))
        assert n > 5
        assert _count(node.body, lines) == n, f"{rel}:{row} the statement count is not reproduced"
        several += len(node.handlers) > 1
        with_finally += bool(node.finalbody)
        with_else += bool(node.orelse)
    assert len(seen) == 689
    assert several == _SEVERAL_HANDLERS
    assert with_finally == _WITH_FINALLY
    assert with_else == _WITH_ELSE


def test_rule_is_preview_only():
    """A stable ruff reports nothing for PLW0717; if that changes the census must be re-measured."""
    assert _ruff(sorted(_CENSUS), preview=False) == []


def test_probe_flags_a_wide_try_clause_and_the_counting_near_misses():
    """Six counted statements are flagged, five are not; a ``for`` header and a ``return`` are free, an ``elif`` chain
    counts each clause once and an ``else`` holding an ``if`` counts the nested ``if`` too."""
    src = (
        "def a(x):\n"
        "    try:\n"  # row 2: flagged (6 > 5)
        "        x1 = 1\n"
        "        x2 = 2\n"
        "        x3 = 3\n"
        "        x4 = 4\n"
        "        x5 = 5\n"
        "        x6 = 6\n"
        "    except OSError:\n"
        "        pass\n"
        "\n"
        "def b(x):\n"
        "    try:\n"  # row 13: five statements, not flagged
        "        x1 = 1\n"
        "        x2 = 2\n"
        "        x3 = 3\n"
        "        x4 = 4\n"
        "        x5 = 5\n"
        "    except OSError:\n"
        "        pass\n"
        "\n"
        "def c(x):\n"
        "    try:\n"  # row 23: a for header and a return are free, five counted, not flagged
        "        for i in x:\n"
        "            x1 = 1\n"
        "            x2 = 2\n"
        "            x3 = 3\n"
        "            x4 = 4\n"
        "            return x5\n"
        "        x5 = 5\n"
        "    except OSError:\n"
        "        pass\n"
        "\n"
        "def d(x):\n"
        "    try:\n"  # row 35: if 1 + 1, elif 1 + 1, else 1 + 1 = 6, flagged
        "        if x:\n"
        "            x1 = 1\n"
        "        elif x2:\n"
        "            x2 = 2\n"
        "        else:\n"
        "            x3 = 3\n"
        "    except OSError:\n"
        "        pass\n"
        "\n"
        "def e(x):\n"
        "    try:\n"  # row 46: else holding an if, 1 + 1 + 1 + (1 + 1) = 5, not flagged
        "        if x:\n"
        "            x1 = 1\n"
        "        else:\n"
        "            if x2:\n"
        "                x2 = 2\n"
        "    except OSError:\n"
        "        pass\n"
    )
    found = [(d["location"]["row"], d["message"]) for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=src)]
    assert found == [
        (2, "Try clause contains too many statements (6 > 5)"),
        (35, "Try clause contains too many statements (6 > 5)"),
    ]
    lines = src.splitlines()
    counts = {t.lineno: _count(t.body, lines) for t in ast.walk(ast.parse(src)) if isinstance(t, ast.Try)}
    assert counts == {2: 6, 13: 5, 23: 5, 35: 6, 46: 5}
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=src, preview=False) == []
