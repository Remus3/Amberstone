"""S144-P-883 - ruff PLR6201 (a membership test against a ``list`` or ``tuple`` literal, where a ``set`` literal reads; a preview rule) is pinned as an exact production census.

Measured 2026-11-13 with ``ruff --isolated --preview --target-version py39 --select PLR6201`` (ruff 0.17.3, the CI
pin) over every tracked ``.py`` that is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored
``ops/fleet_kit`` and the agent3 suite: 512 findings in 251 files (re-pinned at the s180 repo landing), one message ("Use a set literal when testing for
membership"). ``ruff.toml`` does not select the rule and the stable rule set reports nothing for it, so no test named
it. Found by running ``--select ALL --preview`` over production and subtracting every rule code any test mentions:
six codes were unnamed (RUF201 is ruff.toml itself, 44 rows in one file; DOC201, DOC501, CPY001, PLW0717 and this
one). Ruff anchors one finding on the right-hand operand of the comparison. The shapes, read from the AST:

- every finding is a comparator of an ``ast.Compare`` and a ``tuple`` literal (no ``list`` literal is left in
  production): 374 ``in`` and 138 ``not in``. The span is one source line except for 14 multi-line tuples.
- the tuple holds 2 elements in 372 sites, 3 in 79, 4 in 41, 5 in 16, 6 in 2, 7 in 1 and 22 in 1.
- 30 findings sit in frozen or packaged-app modules (``app/_game_lifecycle.py`` 5, ``core/game_snapshot.py`` 2,
  ``lcu/lcu_client.py`` 3, ``ops/rc_dev_runtime.py`` 3, ``ops/rc_supervisor.py`` 1 and three ``ops/launcher`` files
  16): counted, never edited, pinned by name.

The sites are counted, not rewritten: the speed gain of a set over a two- or three-element tuple is nil, the rule's own
fix is marked unsafe (a set needs hashable elements on both sides, so a ``Call`` or ``Name`` element that holds a list
would raise at runtime), and 512 rewrites would touch frozen and packaging files for no behaviour gain. A NEW tuple
membership test is a new finding: write it as a set literal where the elements are hashable constants, or add or bump
a row here on purpose.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_finding_is_a_tuple_literal_membership_comparator`` parses each file and matches the finding span to
  the comparator node of a ``Compare``.
- The rule is preview-only: ``test_rule_is_preview_only`` fails if a stable ruff starts reporting it, so a promoted
  rule is re-measured instead of silently double-counted.

Test code is not pinned. The run uses NO config (``--isolated``). Run it under the CI ruff (0.17.3); a different ruff
may count differently (S144-P-874 measured the same trap for E272).

Re-pinned at the s197 true-audit landing to the merged tree: 516 findings in 255 files (counts quoted above are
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

_RULES = "PLR6201"
_MESSAGE = "Use a set literal when testing for membership"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")
_RESERVED = ("ops/launcher/", "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/", "lcu/lcu_client.py",
             "main.py", "core/log_setup.py", "core/moon_proxy.py", "core/game_snapshot.py")

# repo-relative file -> exact production finding count.
_CENSUS = {
    'agents/_supervisor_common.py': 1,
    'agents/_supervisor_http.py': 2,
    'agents/agent0_gatekeeper/evaluator.py': 1,
    'agents/agent2_backend/file_ingest.py': 2,
    'agents/agent2_backend/game_ingest.py': 3,
    'agents/agent2_backend/migration_rewind.py': 1,
    'agents/agent2_backend/ws_server.py': 1,
    'agents/agent4_coach_mentor/analyzer.py': 1,
    'agents/agent4_coach_mentor/cold_streak_detector.py': 1,
    'agents/agent4_coach_mentor/insight_detector.py': 1,
    'agents/agent7_context/warm_session.py': 1,
    'agents/daemon_slayer/_burst_off_axis.py': 1,
    'agents/daemon_slayer/_passive_flat_mitigation_overrides.py': 3,
    'agents/daemon_slayer/_passive_mitigation_overrides.py': 6,
    'agents/daemon_slayer/_rune_flat_mitigation.py': 3,
    'agents/daemon_slayer/abilities.py': 1,
    'agents/daemon_slayer/antitank.py': 1,
    'agents/daemon_slayer/burst.py': 3,
    'agents/daemon_slayer/cc_conditional.py': 2,
    'agents/daemon_slayer/ehp.py': 5,
    'agents/daemon_slayer/engine.py': 1,
    'agents/daemon_slayer/focus_board.py': 1,
    'agents/daemon_slayer/geometry.py': 1,
    'agents/daemon_slayer/hps.py': 1,
    'agents/daemon_slayer/hybrid.py': 1,
    'agents/daemon_slayer/objdamage.py': 1,
    'agents/daemon_slayer/rune_procs.py': 1,
    'agents/daemon_slayer/server.py': 10,
    'agents/daemon_slayer/summoners.py': 1,
    'agents/daemon_slayer/threatrange.py': 1,
    'agents/daemon_slayer/waveclear.py': 1,
    'agents/supervisor.py': 7,
    'app/_game_lifecycle.py': 5,
    'coach_integration/_coach.py': 1,
    'coach_integration/enemy_stats.py': 4,
    'coaches/_base_coach.py': 1,
    'coaches/adaptation_hint_cli.py': 5,
    'coaches/aram_team_analyzer.py': 2,
    'coaches/arena_coach.py': 1,
    'coaches/brawl_coach.py': 1,
    'coaches/experimental_builder.py': 3,
    'coaches/loadout_resolver.py': 2,
    'coaches/sr_draft_profile.py': 1,
    'composition_advisor.py': 5,
    'core/anthropic_key.py': 1,
    'core/aram_comp_verdict.py': 1,
    'core/aram_item_interaction.py': 3,
    'core/archetype_picks.py': 1,
    'core/arena_coach_shadow.py': 1,
    'core/build_order.py': 2,
    'core/coach_choices.py': 1,
    'core/comp_coverage.py': 2,
    'core/config_validator.py': 2,
    'core/cost_tracker.py': 1,
    'core/daemon_slayer_client.py': 1,
    'core/damage_mix.py': 1,
    'core/decision_detector.py': 1,
    'core/district_fusion.py': 2,
    'core/duration_winrate.py': 1,
    'core/enemy_aware_stats.py': 1,
    'core/event_callouts.py': 1,
    'core/event_patterns.py': 1,
    'core/game_snapshot.py': 2,
    'core/highlight_reel.py': 1,
    'core/item_wpa.py': 1,
    'core/laning_scenario_precompute.py': 2,
    'core/laning_verdicts.py': 1,
    'core/lcu_events.py': 1,
    'core/lcu_mastery.py': 1,
    'core/lcu_ranked.py': 1,
    'core/league_settings.py': 1,
    'core/live_item_tape.py': 3,
    'core/match_metrics.py': 1,
    'core/meta_crawl.py': 1,
    'core/metrics_cache.py': 1,
    'core/minimap_blob_detect.py': 2,
    'core/minimap_geometry.py': 1,
    'core/next_buy_fallback.py': 1,
    'core/op_score_curve.py': 1,
    'core/opening_tendency.py': 2,
    'core/operator_identity.py': 1,
    'core/operator_notify.py': 2,
    'core/ops_panels.py': 1,
    'core/perf_curve.py': 1,
    'core/personal_build_wr.py': 1,
    'core/player_gpi.py': 2,
    'core/playstyle_labels.py': 1,
    'core/ports.py': 1,
    'core/post_game_score.py': 3,
    'core/prompt_sanitize.py': 1,
    'core/rank_tier_bench.py': 1,
    'core/replay_analysis.py': 1,
    'core/replay_camera.py': 1,
    'core/replay_history.py': 1,
    'core/replay_seek.py': 1,
    'core/rofl_archive.py': 1,
    'core/sgp_client.py': 2,
    'core/skill_wpa.py': 1,
    'core/smoothed_rates_101qq.py': 2,
    'core/sr_aram_worker.py': 1,
    'core/summoner_spell_wpa.py': 1,
    'core/vision_profiles.py': 1,
    'core/vision_tesseract.py': 3,
    'core/zoi_field.py': 1,
    'core/zoi_influence.py': 2,
    'dashboard/_adaptation_latch.py': 1,
    'dashboard/_arm_confirm.py': 1,
    'dashboard/_deterministic_coaching.py': 2,
    'dashboard/_liveclient.py': 1,
    'dashboard/_state_builder.py': 5,
    'dashboard/builders.py': 2,
    'dashboard/builders_home.py': 1,
    'dashboard/builders_last_match.py': 4,
    'dashboard/routes_adaptive_summoners.py': 1,
    'dashboard/routes_build_plan.py': 2,
    'dashboard/routes_coach_choice.py': 1,
    'dashboard/routes_dictionary.py': 1,
    'dashboard/routes_draft_elo.py': 1,
    'dashboard/routes_ds_skill_order.py': 1,
    'dashboard/routes_duo_synergy.py': 3,
    'dashboard/routes_last_match.py': 1,
    'dashboard/routes_replay_events.py': 2,
    'dashboard/routes_scouting.py': 1,
    'dashboard/routes_spike_markers.py': 1,
    'dashboard/routes_state.py': 3,
    'dashboard/routes_static.py': 1,
    'dashboard/routes_tft.py': 3,
    'dashboard/routes_vision_calibrator.py': 1,
    'dashboard/view_router_state.py': 1,
    'docs/_rsc_score/tally_ab.py': 2,
    'game_reader/snapshot_normalizer.py': 6,
    'lcu/lcu_client.py': 3,
    'lcu/lcu_postgame_collector.py': 1,
    'lcu/lcu_rune_writer.py': 1,
    'lcu/snapshot_shape.py': 5,
    'lib/icons/downloader.py': 1,
    'lib/rewind_live_writer.py': 1,
    'ops/audit/ds_perm_swarm/dsp10_pass2_verify.py': 1,
    'ops/audit/ds_perm_swarm/rf4_verify.py': 2,
    'ops/audit/lolmath_ds_sweep/g7_comp_harness.py': 1,
    'ops/audit/p3c24_token_equiv.py': 1,
    'ops/launcher/first_run.py': 1,
    'ops/launcher/update_cycle.py': 5,
    'ops/launcher/updater.py': 10,
    'ops/loop/drain_waves_2_3.py': 1,
    'ops/loop/executor.py': 5,
    'ops/loop/fleet_route.py': 1,
    'ops/loop/headless_env.py': 1,
    'ops/loop/inbox_tick.py': 1,
    'ops/loop/intents.py': 1,
    'ops/loop/repo_review.py': 2,
    'ops/loop/winmutex.py': 1,
    'ops/rc_dev_runtime.py': 3,
    'ops/rc_incident_log.py': 1,
    'ops/rc_state_validator.py': 1,
    'ops/rc_supervisor.py': 1,
    'performance_tracker.py': 1,
    'role_profiles.py': 2,
    'scripts/discover_champion_codes.py': 1,
    'scripts/fetch_cdragon_tft.py': 1,
    'scripts/fetch_tft_icons.py': 2,
    'scripts/precommit_pycompile.py': 1,
    'scripts/probe_missing_codes.py': 1,
    'scripts/repair_tft_match_rows.py': 1,
    'scripts/rewind_catchup.py': 1,
    'scripts/rewind_scraper.py': 2,
    'scripts/team_planner_sync.py': 2,
    'tft/assets/icon_cache.py': 1,
    'tft/engine/compbook.py': 1,
    'tft/engine/comps.py': 1,
    'tft/rounds/ground_truth.py': 1,
    'tft/rounds/store.py': 3,
    'tft/sources/eog_file.py': 2,
    'tft/sources/tft_log.py': 1,
    'tft/tft_coach_engine.py': 2,
    'tft/tft_live_analysis.py': 3,
    'tft/tft_placement.py': 2,
    'tft/tft_scouting.py': 5,
    'tft/tft_standalone.py': 2,
    'tft/tft_state_reader.py': 1,
    'tools/ascii_escape_py.py': 4,
    'tools/atlas_fonts.py': 3,
    'tools/backup_irreplaceable.py': 1,
    'tools/bootstrap_env_check.py': 1,
    'tools/build_order_coverage.py': 1,
    'tools/build_portable.py': 4,
    'tools/build_third_party_notices.py': 9,
    'tools/champion_loadout_cleanup_pollution_item213.py': 8,
    'tools/champion_loadout_invariants.py': 1,
    'tools/ci_watchdog.py': 1,
    'tools/citation_audit.py': 1,
    'tools/console_flash_attribute.py': 2,
    'tools/credential_patterns.py': 1,
    'tools/daemon_slayer_extract.py': 2,
    'tools/daemon_slayer_wiki_ability_extract.py': 4,
    'tools/daemon_slayer_wiki_stats_extract.py': 2,
    'tools/ddragon_mirror_refresh.py': 2,
    'tools/desktop_e2e/harness.py': 2,
    'tools/dev_cli.py': 1,
    'tools/ds_cond_pair_prefilter.py': 1,
    'tools/ds_cross_eval/probe_champion.py': 1,
    'tools/ds_feed_index.py': 1,
    'tools/ds_feed_watch.py': 3,
    'tools/ds_matchdb_mcp_server.py': 1,
    'tools/ds_patch_diff.py': 1,
    'tools/gated_bench_swap_probe.py': 1,
    'tools/gated_g101_cs_cards.py': 1,
    'tools/gated_g103_cc_pressure.py': 1,
    'tools/gated_g232_layout_diff.py': 1,
    'tools/gated_g240_ratio_spot.py': 3,
    'tools/gated_g245_spawn_stream.py': 2,
    'tools/gated_g246_killer_readers.py': 5,
    'tools/gated_g303_variant_reach.py': 1,
    'tools/gated_g311_cc_blended_chip.py': 1,
    'tools/gated_g314_tower_input.py': 1,
    'tools/gated_g505_mode_mods.py': 2,
    'tools/gated_live_probe.py': 1,
    'tools/gated_lx01_draft_check.py': 3,
    'tools/gated_lx07_recap_check.py': 1,
    'tools/gated_lx09_mark_check.py': 1,
    'tools/gated_lx11_minimap_check.py': 2,
    'tools/gated_rm869_vision_fields.py': 1,
    'tools/gated_tft15_planner.py': 1,
    'tools/gated_tft_live_keys.py': 3,
    'tools/gated_y01_chain_report.py': 2,
    'tools/hotfix_sibling_pollution_item269.py': 1,
    'tools/hotkey_listener.py': 2,
    'tools/hz_mismatch_diagnose.py': 1,
    'tools/ignored_prune_manifest.py': 2,
    'tools/inbox_responder_runner.py': 6,
    'tools/lcu_agent.py': 4,
    'tools/lcu_push_watcher.py': 1,
    'tools/liveclient_shape_audit.py': 2,
    'tools/md_guard_selector.py': 2,
    'tools/p3_ascii_census.py': 1,
    'tools/p3_ascii_sweep.py': 1,
    'tools/phase_watcher.py': 1,
    'tools/probe_101qq_hero_rank_double.py': 1,
    'tools/progress_watch.py': 1,
    'tools/ratchet_rules_union.py': 2,
    'tools/rc_facts.py': 4,
    'tools/repin_subagent_cli.py': 3,
    'tools/replay_laning_verdict_validate.py': 2,
    'tools/replay_matchup_validate.py': 3,
    'tools/replay_pickban_validate.py': 5,
    'tools/repo_insights.py': 2,
    'tools/run_packaged_smoke.py': 3,
    'tools/sibling_name_sweep.py': 3,
    'tools/stop_claim_gate.py': 28,
    'tools/strip_smart_quotes.py': 1,
    'tools/strip_u2500.py': 1,
    'tools/tft_cv_accuracy.py': 3,
    'tools/truth_gate.py': 2,
    'tools/upstream_drift_check.py': 1,
    'vision_server/_http.py': 3,
}

# s201 landing merge: re-measured on the merged tree of the seven s144 lanes
_OPERATORS = {"In": 367, "NotIn": 138}
_TUPLE_SIZES = {2: 368, 3: 76, 4: 40, 5: 16, 6: 3, 7: 1, 22: 1}
_MULTILINE_SITES = 14

# The reserved (frozen or packaged-app) rows, pinned by name so a frozen file gaining a tuple test is visible.
_RESERVED_ROWS = {
    "app/_game_lifecycle.py": 5,
    "core/game_snapshot.py": 2,
    "lcu/lcu_client.py": 3,
    "ops/launcher/first_run.py": 1,
    "ops/launcher/update_cycle.py": 5,
    "ops/launcher/updater.py": 10,
    "ops/rc_dev_runtime.py": 3,
    "ops/rc_supervisor.py": 1,
}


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
        "production PLR6201 census moved: a new tuple membership test is a new finding "
        "(use a set literal, or add a row here on purpose), "
        f"a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    assert sum(_CENSUS.values()) == 505
    assert len(_CENSUS) == 255
    assert sum(_OPERATORS.values()) == 505
    assert sum(_TUPLE_SIZES.values()) == 505
    reserved = {rel: n for rel, n in _CENSUS.items() if rel.startswith(_RESERVED)}
    assert reserved == _RESERVED_ROWS
    assert sum(reserved.values()) == 30


def _comparators(tree: ast.AST):
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            yield from zip(node.ops, node.comparators)


def test_every_finding_is_a_tuple_literal_membership_comparator():
    ops: Counter = Counter()
    sizes: Counter = Counter()
    multiline = 0
    parsed: dict[str, tuple[list[str], dict[tuple[int, int, int, int], tuple[ast.cmpop, ast.expr]]]] = {}
    for rel, row, col, end_row, end_col, message in _prod_findings():
        assert message == _MESSAGE, message
        if rel not in parsed:
            source = (REPO_ROOT / rel).read_text(encoding="utf-8")
            index = {(cm.lineno, cm.col_offset, cm.end_lineno, cm.end_col_offset): (op, cm)
                     for op, cm in _comparators(ast.parse(source))}
            parsed[rel] = (source.splitlines(), index)
        lines, index = parsed[rel]
        # ast offsets are UTF-8 byte offsets, ruff's are characters: convert on the source lines.
        key = (row, len(lines[row - 1][:col].encode("utf-8")), end_row,
               len(lines[end_row - 1][:end_col].encode("utf-8")))
        assert key in index, f"{rel}:{row} the finding span is not the comparator of a Compare"
        op, node = index[key]
        assert isinstance(op, (ast.In, ast.NotIn)), f"{rel}:{row} comparator of {type(op).__name__}"
        assert isinstance(node, ast.Tuple), f"{rel}:{row} the literal is a {type(node).__name__}, not a tuple"
        ops[type(op).__name__] += 1
        sizes[len(node.elts)] += 1
        multiline += end_row != row
    assert dict(ops) == _OPERATORS
    assert dict(sizes) == _TUPLE_SIZES
    assert multiline == _MULTILINE_SITES


def test_rule_is_preview_only():
    """A stable ruff reports nothing for PLR6201; if that changes the census must be re-measured."""
    assert _ruff(sorted(_CENSUS), preview=False) == []


def test_probe_flags_a_tuple_or_list_membership_but_not_the_near_misses():
    """``in`` / ``not in`` against a tuple or list literal is flagged; a set literal, a name, a ``==`` chain and an
    ``is`` comparison are not."""
    src = (
        "x = 1\n"
        "a = x in (1, 2)\n"  # row 2: flagged (tuple)
        "b = x not in [1, 2]\n"  # row 3: flagged (list, not-in)
        "c = x in {1, 2}\n"  # row 4: the preferred spelling, not flagged
        "t = (1, 2)\n"
        "d = x in t\n"  # row 6: a name, not a literal
        "e = x == 1 or x == 2\n"  # row 7: no membership test
        "f = x is (1, 2)\n"  # row 8: not a membership operator
    )
    found = [(d["location"]["row"], d["message"]) for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=src)]
    assert found == [(2, _MESSAGE), (3, _MESSAGE)]
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=src, preview=False) == []
