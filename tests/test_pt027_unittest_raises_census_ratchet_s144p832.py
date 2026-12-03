"""S144-P-832 - ruff PT027 (unittest-style ``assertRaises`` in a pytest suite) is pinned as an exact per-file census.

Measured 2026-11-12 with ``ruff --isolated --target-version py39 --select PT027`` over every tracked ``.py`` minus the
vendored ``ops/fleet_kit`` and the agent3 suite: 466 findings in 146 files (re-pinned at the s180 repo landing), ALL of them test code, after this slice
converted the six sites of three modules (``tests/fu01_minimap/test_http_override.py`` 2,
``tests/phase8_smoke/test_sr_user_builds.py`` 3, ``tests/snapshot_regressions/test_snapshot_authority.py`` 1) from
``self.assertRaises(X)`` to ``pytest.raises(X)``; the conversion is one-for-one in context-manager form (same
exception type, same body), so no assertion changes meaning. Production code carries zero (asserted separately). PT027
had no ratchet and no row named it.

The remaining sites are counted, not rewritten: a bulk ``--unsafe-fixes`` rewrite is a 146-file edit to test modules
other lanes are changing, and the call form ``self.assertRaises(X, fn, *args)`` or a ``with ... as cm`` that reads
``cm.exception`` needs a per-site rewrite (``excinfo.value``). A NEW unittest-style raise check cannot enter unless this
census is edited on purpose, and the three converted modules are held at zero because they are absent from the table.

Each row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the census, so
the table never carries a dead or stale row (the baseline only shrinks). The run uses NO config (``--isolated``).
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

_CONVERTED = (
    "tests/fu01_minimap/test_http_override.py",
    "tests/phase8_smoke/test_sr_user_builds.py",
    "tests/snapshot_regressions/test_snapshot_authority.py",
)

# test file -> exact PT027 finding count.
_CENSUS = {
    "agents/daemon_slayer/tests/test_abilities.py": 6,
    "agents/daemon_slayer/tests/test_ability_dps.py": 6,
    "agents/daemon_slayer/tests/test_ability_hps_2026_05_30.py": 1,
    "agents/daemon_slayer/tests/test_ad_axis_carry_rm36.py": 2,
    "agents/daemon_slayer/tests/test_ad_axis_dual_scaling_split_rm36.py": 1,
    "agents/daemon_slayer/tests/test_akshan_passive_carry_rm42.py": 2,
    "agents/daemon_slayer/tests/test_arena_augment_name_alias_rm331.py": 2,
    "agents/daemon_slayer/tests/test_augments.py": 1,
    "agents/daemon_slayer/tests/test_beam.py": 4,
    "agents/daemon_slayer/tests/test_block_index_overrides.py": 1,
    "agents/daemon_slayer/tests/test_bruiser_cc_blended_item237.py": 2,
    "agents/daemon_slayer/tests/test_burst.py": 10,
    "agents/daemon_slayer/tests/test_burst_squishy_target_dsv3.py": 2,
    "agents/daemon_slayer/tests/test_burst_target_preset_dsp8.py": 4,
    "agents/daemon_slayer/tests/test_cast_rate_canonical_keys.py": 1,
    "agents/daemon_slayer/tests/test_cast_rates.py": 2,
    "agents/daemon_slayer/tests/test_cc_blended_ranking_item236.py": 2,
    "agents/daemon_slayer/tests/test_cc_conditional.py": 9,
    "agents/daemon_slayer/tests/test_cc_conditional_durations_floor.py": 2,
    "agents/daemon_slayer/tests/test_cc_conditional_wave7_tags.py": 1,
    "agents/daemon_slayer/tests/test_cc_pressure.py": 2,
    "agents/daemon_slayer/tests/test_combo_2026_05_30.py": 1,
    "agents/daemon_slayer/tests/test_combo_overrides.py": 2,
    "agents/daemon_slayer/tests/test_conditional_block_index_s228.py": 7,
    "agents/daemon_slayer/tests/test_conditional_block_index_s229.py": 1,
    "agents/daemon_slayer/tests/test_conditional_block_index_s230.py": 1,
    "agents/daemon_slayer/tests/test_crit_chance_overrides_r212.py": 1,
    "agents/daemon_slayer/tests/test_data_loader.py": 2,
    "agents/daemon_slayer/tests/test_data_loader_p1l19.py": 6,
    "agents/daemon_slayer/tests/test_dps.py": 4,
    "agents/daemon_slayer/tests/test_effects.py": 3,
    "agents/daemon_slayer/tests/test_ehp.py": 7,
    "agents/daemon_slayer/tests/test_ehp_heal_phase6.py": 2,
    "agents/daemon_slayer/tests/test_ehp_shield_phase15.py": 4,
    "agents/daemon_slayer/tests/test_enchanter_hsp_magnitude_drift_r197.py": 6,
    "agents/daemon_slayer/tests/test_engine.py": 3,
    "agents/daemon_slayer/tests/test_engine_concurrency_p1l15.py": 2,
    "agents/daemon_slayer/tests/test_engine_robustness_p1l12.py": 19,
    "agents/daemon_slayer/tests/test_extra_shot_procs_rm42.py": 2,
    "agents/daemon_slayer/tests/test_fight_report_level_bound_s144d07.py": 1,
    "agents/daemon_slayer/tests/test_health_damage_coupling_rm91.py": 1,
    "agents/daemon_slayer/tests/test_hps.py": 3,
    "agents/daemon_slayer/tests/test_hybrid.py": 3,
    "agents/daemon_slayer/tests/test_item_caster_hp_proc_rm91_t2.py": 1,
    "agents/daemon_slayer/tests/test_item_lanes_bare_id_s144d142.py": 1,
    "agents/daemon_slayer/tests/test_item_lanes_bare_id_s144d148.py": 1,
    "agents/daemon_slayer/tests/test_kit_magic_pen_catalog_r190.py": 1,
    "agents/daemon_slayer/tests/test_mana_coupling_transport_rm118.py": 1,
    "agents/daemon_slayer/tests/test_mana_damage_coupling_rm118.py": 1,
    "agents/daemon_slayer/tests/test_mana_sim.py": 1,
    "agents/daemon_slayer/tests/test_max_priority_overrides.py": 2,
    "agents/daemon_slayer/tests/test_only_phase_hot01.py": 2,
    "agents/daemon_slayer/tests/test_passive_flat_mitigation_overrides_r9.py": 1,
    "agents/daemon_slayer/tests/test_passive_health_overrides_r46.py": 1,
    "agents/daemon_slayer/tests/test_per_spell_cc_phase65.py": 2,
    "agents/daemon_slayer/tests/test_r194_sustain_ranker_seam.py": 2,
    "agents/daemon_slayer/tests/test_rank.py": 3,
    "agents/daemon_slayer/tests/test_rank_assassin.py": 4,
    "agents/daemon_slayer/tests/test_rank_enchanter.py": 2,
    "agents/daemon_slayer/tests/test_rank_mage.py": 4,
    "agents/daemon_slayer/tests/test_rank_tank.py": 4,
    "agents/daemon_slayer/tests/test_recharge_ledger_item232.py": 1,
    "agents/daemon_slayer/tests/test_roster_key_id_only_contract_rm330.py": 1,
    "agents/daemon_slayer/tests/test_rune_grant_lanes_bare_id_s144d138.py": 1,
    "agents/daemon_slayer/tests/test_rune_shield_grants_r142.py": 2,
    "agents/daemon_slayer/tests/test_scenario_matrix.py": 1,
    "agents/daemon_slayer/tests/test_scenario_matrix_mana_rune_metrics.py": 1,
    "agents/daemon_slayer/tests/test_server_routes_p1l8.py": 1,
    "agents/daemon_slayer/tests/test_stack_ramp_schema_126.py": 2,
    "agents/daemon_slayer/tests/test_stats.py": 3,
    "agents/daemon_slayer/tests/test_stats_augment_stacks_transport_rm479.py": 1,
    "agents/daemon_slayer/tests/test_sum_of_blocks.py": 5,
    "agents/daemon_slayer/tests/test_team_blended_ally_grant.py": 1,
    "agents/daemon_slayer/tests/test_vamp_lane_route_seams_rm118.py": 1,
    "agents/daemon_slayer/tests/test_wireable_sims_p1l3.py": 3,
    "tests/test_aram_coach_choices_emit.py": 1,
    "tests/test_archetype_picks.py": 11,
    "tests/test_arena_coach_choices_emit.py": 1,
    "tests/test_augment_external_source.py": 4,
    "tests/test_augment_external_source_hardening.py": 5,
    "tests/test_brawl_coach_choices_emit.py": 1,
    "tests/test_build_order_precompute.py": 8,
    "tests/test_build_order_producer_fail_loud.py": 6,
    "tests/test_build_order_score_by_plumb.py": 1,
    "tests/test_build_order_variants.py": 1,
    "tests/test_build_orders_generate_score_by.py": 1,
    "tests/test_build_planner_legality_true_audit_s144t420.py": 2,
    "tests/test_champion_loadout_collapse_aram_arena.py": 3,
    "tests/test_coach_choices.py": 1,
    "tests/test_coaching_data_lock.py": 5,
    "tests/test_config_validator.py": 1,
    "tests/test_cost_tracker_response_helper.py": 1,
    "tests/test_damage_mix_true_audit_s144t701.py": 9,
    "tests/test_dashboard_writers_replace_retry.py": 2,
    "tests/test_dps_sweep.py": 2,
    "tests/test_draft_elo.py": 1,
    "tests/test_drift_guard.py": 2,
    "tests/test_ds_live_route_gate.py": 3,
    "tests/test_enemy_stats.py": 1,
    "tests/test_http_client_breaker_contract_lane8_cycle27.py": 10,
    "tests/test_http_client_mutation_gaps_lane8_cycle27.py": 5,
    "tests/test_http_client_response_size_cap.py": 7,
    "tests/test_incident_log_retention_guard.py": 2,
    "tests/test_lcu_lockfile_notice_dedupe.py": 1,
    "tests/test_macro_context.py": 1,
    "tests/test_match_db_backfill.py": 1,
    "tests/test_p2w1_dash_b.py": 2,
    "tests/test_performance_tracker_lane8_cycle23.py": 3,
    "tests/test_ports.py": 2,
    "tests/test_post_game_rubric.py": 1,
    "tests/test_post_game_rubric_overrides.py": 1,
    "tests/test_post_game_score.py": 3,
    "tests/test_probe_101qq_script.py": 3,
    "tests/test_rc_dev_runtime_atomic_write_retry.py": 3,
    "tests/test_rc_transactional_deploy.py": 15,
    "tests/test_relax_recommender_p210.py": 7,
    "tests/test_relax_true_audit_s144t478.py": 30,
    "tests/test_replan_hysteresis.py": 1,
    "tests/test_replay_history.py": 2,
    "tests/test_resolved_wr_true_audit_s144t155.py": 1,
    "tests/test_rewind_timeline_429_retry.py": 1,
    "tests/test_rm750_ds_keepalive.py": 2,
    "tests/test_rm_id_registry_drift.py": 1,
    "tests/test_routes_damage_mix.py": 9,
    "tests/test_routes_dictionary_hardening_s144t593.py": 4,
    "tests/test_routes_duo_synergy.py": 1,
    "tests/test_routes_personal_context_hardening_s144t216.py": 1,
    "tests/test_routes_pickban_id_cap.py": 1,
    "tests/test_routes_recordings_hardening_s144.py": 1,
    "tests/test_scrapers_bot_wall_rm354.py": 12,
    "tests/test_sr_coach_choices_emit.py": 1,
    "tests/test_sr_schedule_s156.py": 1,
    "tests/test_sr_schedule_true_audit_s144.py": 13,
    "tests/test_sr_user_builds_lane8_cycle22.py": 6,
    "tests/test_state_builder_inprocess_degrade.py": 2,
    "tests/test_subtest_channel_guard.py": 1,
    "tests/test_synergy_external_source_budget.py": 7,
    "tests/test_vision_profile_derive.py": 2,
    "tests/test_vision_server_http_hardening.py": 2,
    "tests/test_vision_server_inference_hardening.py": 1,
    "tests/test_vision_server_pool_read_cap_rm1150.py": 3,
    "tests/test_vision_server_pool_rm735.py": 3,
    "tests/test_vision_server_pool_true_audit_s144.py": 2,
    "tests/test_warm_session_history_contract.py": 4,
    "tests/test_warm_session_lock_scope_rm294a.py": 1,
    "tests/test_warm_session_true_audit_s144t719.py": 8,
}


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39", "--no-fix",
         "--no-cache", "--output-format", "json", "--select", "PT027", *args],
        cwd=REPO_ROOT, capture_output=True, text=True, timeout=300, input=stdin, check=False, **kwargs,
    )
    # ruff exits 1 when it reports anything; 2 is a real failure.
    assert proc.returncode in (0, 1), proc.stderr[-400:]
    return json.loads(proc.stdout)


def _held() -> set[str]:
    tracked = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    held = {t for t in tracked if not t.startswith(_OUT_OF_SCOPE)}
    assert len(held) > 500, "the tracked-file walk returned almost nothing"
    return held


def _raw() -> list[tuple[str, dict]]:
    held = _held()
    return [
        (rel, d)
        for d in _ruff(["."])
        if (rel := relative_posix(Path(d["filename"]).resolve())) in held
    ]


def _findings() -> list[str]:
    return sorted(rel for rel, _ in _raw())


def _is_test_code(rel: str) -> bool:
    return rel.startswith("tests/") or "/tests/" in rel or rel.rsplit("/", 1)[-1].startswith("test_")


def test_census_is_exact():
    got = dict(Counter(_findings()))
    assert got == _CENSUS, (
        "PT027 census moved (use pytest.raises, not self.assertRaises): "
        f"new or changed {sorted(set(got.items()) ^ set(_CENSUS.items()))}"
    )


def test_production_code_has_zero_pt027():
    assert [rel for rel in _findings() if not _is_test_code(rel)] == []


def test_census_files_are_tracked_test_code():
    held = _held()
    gone = sorted(rel for rel in _CENSUS if rel not in held)
    assert not gone, f"census rows name files that are no longer tracked: {gone}"
    assert [rel for rel in _CENSUS if not _is_test_code(rel)] == []


def test_census_total_is_pinned():
    assert sum(_CENSUS.values()) == 466
    assert len(_CENSUS) == 146


@pytest.mark.parametrize("rel", _CONVERTED)
def test_converted_module_is_clean_ascii_and_lf(rel):
    """The converted modules are held at zero: not in the census, no ``assertRaises`` left, ASCII, LF."""
    assert rel not in _CENSUS
    raw = (REPO_ROOT / rel).read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw
    tree = ast.parse(raw.decode("ascii"))
    left = [
        n.lineno for n in ast.walk(tree)
        if isinstance(n, ast.Attribute) and n.attr in ("assertRaises", "assertRaisesRegex")
    ]
    assert left == []
    assert any(isinstance(n, ast.Import) and any(a.name == "pytest" for a in n.names) for n in ast.walk(tree))


def test_every_site_is_an_assert_raises_call():
    """Each finding sits on a ``self.assertRaises`` / ``self.assertRaisesRegex`` attribute call."""
    bad = []
    trees: dict[str, ast.Module] = {}
    for rel, d in _raw():
        tree = trees.setdefault(rel, ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8")))
        row, col = d["location"]["row"], d["location"]["column"] - 1
        ok = any(
            isinstance(n, ast.Call)
            and isinstance(n.func, ast.Attribute)
            and n.func.attr in ("assertRaises", "assertRaisesRegex")
            and (n.func.lineno, n.func.col_offset) == (row, col)
            for n in ast.walk(tree)
        )
        if not ok:
            bad.append((rel, row))
    assert bad == []


def test_probe_is_live():
    """The isolated run reports the shape the ratchet is about, so an empty result is a real scan."""
    source = (
        "import unittest" + chr(10)
        + "class T(unittest.TestCase):" + chr(10)
        + "    def test_x(self):" + chr(10)
        + "        with self.assertRaises(ValueError):" + chr(10)
        + "            int('x')" + chr(10)
    )
    found = _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=source)
    assert [d["code"] for d in found] == ["PT027"]
