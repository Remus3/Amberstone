"""S144-P-687 - ruff D403 (first word of a docstring is not capitalized) is held at a shrink-only baseline.

D403 is not selected by ruff.toml. Measured 2026-11-10 with ``ruff check --isolated --line-length 120`` (target py39)
over the tracked Python: 194 findings, nine production modules of them reworded in this slice (17 sites:
agents/agent2_backend/file_ingest.py, core champion_movespeed, personal_build_wr, self_cast_log, vision_template_match,
death_patterns_loader, tft/engine/comps.py, tools bot_merge_check, ds_feed_watch). The finding is a docstring whose
first word is lowercase: a ``json`` hook, an ``id -> {...}`` mapping line, an identifier such as ``championName``.
ruff's autofix would title-case the word ("Json", "GameDuration"), which is wrong for an identifier, so each site is
reworded instead ("The json parse_float hook", "Map id -> ...", "Return the stdout of ...") - text inside a
docstring only, no token outside a string changes, so behaviour is unchanged.

Second slice (S144-P-691): twelve tools modules (edit_lint_check, gated_lx01_draft_check, gated_lx06_events_check,
landing_sampler, live_flip_watcher, liveclient_relay, overlay_live_frame_probe, recover_match_via_match_v5,
replay_pickban_validate, rofl_dedupe, text_first_guard, truth_gate; 15 sites) open with a verb ("Read stdin as BYTES",
"Map match id -> ...", "Return argv ...", "Mirror stageFor ...") instead of a lowercase identifier, so the baseline is
now 152 sites (ruff reports 162, 10 of them in the vendored ops/fleet_kit/ this test does not scan).

Third slice (S144-P-693): ten core modules (archetype_picks, coach_trace, coaching_data_lock, cohort_baseline,
corpus_hygiene, death_recap, disk_guard, highlight_reel, laning_scenario_precompute, live_event_deriver; 10 sites)
open with a verb or "The" ("Map champion -> ...", "The json parse_constant hook", "Create the lockfile's parent
(mkdir)", "Return the gameDuration value ...") instead of a lowercase identifier, so the baseline is now 142 sites.

Fourth slice (S144-P-694): ten more modules (coaches loadout_resolver, core live_session_recorder, minimap_identity,
obs_recorder, operator_push, screen_grab, vision_atlas_precompute, zoi_capability, dashboard
_deterministic_coaching, lcu draft_log; 10 sites) open with a verb ("Map name + slug -> ...", "Return the gameId from
...", "Convert days to the ``since`` duration ntfy takes ...") instead of a lowercase identifier, so the baseline is
now 132 sites.

Fifth slice (S144-P-695): twelve more modules (lib ddragon fetch, ops audit ds_perm_swarm cross_eval_loader and
win_anchor, ops loop executor, interrupt, lane_launcher and repo_review, ops rc_transactional_deploy, scripts
build_spell_cast_rates and download_aram_icons, tft rounds accuracy and store; 12 sites) open with a verb ("Map
path -> date ...", "Return the stdout of ...", "Kill with taskkill /F ...", "Fsync the finished scratch file ...")
instead of a lowercase identifier, so the baseline is now 120 sites.

Sixth slice (S144-P-696): thirteen more modules (tft tft_ocr_reader and tft_prompt, tools build_third_party_notices,
gated_b29_window_parity, gated_g103_cc_pressure, gated_g311_cc_blended_chip and gated_g601_shell_fresh, and six test
modules test_lane_lock, test_loop_audit_range, test_op_score_curve, test_perf_curve, test_rf4_verify and
test_tft_scouting_s134; 13 sites) open with a verb ("Return pytesseract pointed at ...", "Check an npm semver
range ...", "Split a Windows command line into argv ...", "Build a teamOne entry ...") instead of a lowercase
identifier, so the baseline is now 107 sites.

Seventh slice (S144-P-697): twelve test modules (test_adaptation_hint_facade_s144p490, test_api_key_single_lookup_env_apikey,
test_aram_vision_cadence_fastpoll, test_arena_auto_flavor_mage_rm16, test_arena_mage_mislabel_item273,
test_audit_ddragon_items_icon_write_s144p29, test_build_orders_family_a_guard, test_gated_g312_aram_debounce_lag,
test_gated_g506_debounce_lag, test_hz_shadow_live_gate, test_inbox_responder_task and
test_loadout_ranged_only_melee_gate; 12 sites) open with a verb or "The" ("Map module -> ...", "Replay n polls ...",
"Check version tracks ...", "The procs module owns ...") instead of a lowercase identifier, so the baseline is now 95
sites.

Eighth slice (S144-P-698): ten test modules (test_unused_import_ratchet_s144p108, test_unused_local_ratchet_s144p106,
test_unused_loop_variable_ratchet_s144p110, test_unused_noqa_ratchet_s144p103, test_precommit_gate_message_file,
test_precommit_pycompile_staged_blob_s144t709, test_tft_standalone_client_log_s156, test_tft_standalone_client_s134,
test_stop_claim_gate_bypass_env_escapes_s144q145 and test_stop_claim_gate_bypass_more_prefixes_s144q154; 14 sites)
open with a verb or "The" ("Map rel path -> ...", "Return ruff's JSON diagnostics ...", "The getopt parser keeps
...") instead of a lowercase identifier, so the baseline is now 81 sites.

Ninth slice (S144-P-699): ten test modules (test_loop_concurrency, test_loop_executor, test_loop_executor_git_paths_rm861,
test_op_score_curve_true_audit_s144, test_p3c23_token_equiv_git_paths_rm861, test_perf_curve_true_audit_s144,
test_personal_build_wr, test_personal_build_wr_true_audit_s144t154, test_progress_reaper_rm785 and test_queue_loop;
12 sites) open with a verb or "The" ("The winmutex module greps ...", "Build the db from games = ...", "With
quotePath off and a child outside UTF-8 mode, ...") instead of a lowercase identifier, so the baseline is now 69 sites.

Tenth slice (S144-P-700): ten test modules (_basetemp_guard, test_atomic_write_guard_rm258_rm261, test_coaching_data_lock,
test_docs_ds_route_modules_s144d70, test_ds_engine_logger_scrub_s144d58, test_ds_pick_consumption_p1l11,
test_ds_preview_e2e_p1l21, test_dsp10_pass2, test_hz_shadow_arena_contamination and test_last_match_carry_bench_dom;
10 sites) open with a verb or "The" ("Map route -> ...", "Run n full fail-then-recover episodes ...", "The conftest
autouse-patches ...") instead of a lowercase identifier, so the baseline is now 59 sites.

Eleventh slice (S144-P-701): ten test modules (test_archive_extraction_census_s144p341,
test_environ_write_census_s144p339, test_sleep_under_lock_census_s144p357, test_lcu_events,
test_lcu_ranked_true_audit_s144, test_live_write_tracer_selftest, test_log_scrub_residuals_rm811b,
test_obs_frame_source, test_proc_tree_hardening_s144t731 and test_pytest_per_run_temproot_rm878; 10 sites) open with
a verb or "The" ("Map local name -> ...", "Return the requestId of ...", "The fake monotonic clock advances ...")
instead of a lowercase identifier, so the baseline is now 49 sites. The census modules that lane/queue also edits
(dynamic_load, process_global_mutator, tree_removal) are left for after that branch lands.

Twelfth slice (S144-P-702): ten test modules (seven under tests/snapshot_panels - test_aram_balance_view,
test_champ_select_view, test_overlay_drag_replace_guard, test_overlay_hotkey_hints, test_overlay_view,
test_settings_theme_picker and test_spike_curve - plus test_rank_tier_bench_true_audit_s144t738,
test_rank_tier_live_budget and test_resource_manager_hardening_s144; 13 sites) open with a verb or "The" ("The
normMia function coerces ...", "Walk try / except / else / finally ...", "With psutil absent and ... failing, the
probe must read as UNKNOWN") instead of a lowercase identifier, so the baseline is now 36 sites.

Thirteenth slice (S144-P-703): ten test modules (test_loop_control_sibling_writers_lane8_cycle48,
test_mission_control_server, test_no_console_flash_scheduled_tools, test_pt018_ruf036_prod_ratchet_s144p175,
test_rewind_live_writer, test_rewrite_sha_citations, test_rm443_core_loader_retry,
test_routes_moon_sync_true_audit_s144, test_stale_fade_gentle_t12 and test_supervisor_ephemeral_auth_env; 10 sites)
open with a verb or "The" ("Map name -> ...", "The git command emits lowercase; ...", "With retries < 0 the loop is
skipped; ...") instead of a lowercase identifier, so the baseline is now 26 sites.

Fourteenth slice (S144-P-704): eight modules (agents/agent3_testing/suite test_round28, test_round31, test_round42 and
test_round43, tests test_synergy_external_source_budget, test_tft_stage_gate_rm615 and
test_warm_session_history_contract, tools/daemon_slayer_extract.py; 8 sites) open with a verb or "The" ("The argparse
parser should error ...", "Feed n reads of one round ...", "The lolmath source uses camelCase keys ...") instead of a
lowercase identifier, so the baseline is now 18 sites.

Fifteenth slice (S144-P-705): seven agents/daemon_slayer/tests modules (test_hps, test_item_rune_keyed_registry_labels_s144d256,
test_registry_notes_quote_ability_names_s144d428, test_roster_key_id_only_contract_rm330,
test_route_seams_reach_the_client, test_rune_hsp_resist_shield_live_text_s144d386 and
test_scenario_matrix_sequence_honored; 11 sites, test docstrings only, no lane branch touches them) open with a verb or
"The" ("Map rune id -> ...", "At lvl 11 with Redemption ...", "The combo seq=['R'] isolates R ...") instead of a
lowercase identifier, so the baseline is now 7 sites (agents/daemon_slayer/rank.py
is production DS engine code and stays with the ds lane, and the three census modules lane/queue edits are left for
after it lands).

Sixteenth slice (S144-P-706): agents/daemon_slayer/rank.py (one site, _load_offclass_exemptions) opens with "Map
champion key ... -> ..." instead of the lowercase identifier ``champion``, so the baseline is now 6 sites. The module
is not on any lane branch (``git diff main...lane/<x>`` is empty for it on every lane), and the edit is docstring text
only (ast.dump equal with docstrings blanked), so ENGINE_VERSION and every route are unchanged. What stays: the
three census modules lane/queue edits, and the PKG-owned ``ops/launcher/updater.py``,
``tests/test_launcher_update_hardening_pkg6b.py`` and ``tools/build_portable.py``.

Seventeenth slice (S144-P-728): tests/test_lane_sync_landed_marker_rm2089.py landed on main after the baseline was
cut and carried two lowercase-first docstrings (``landed`` and ``test_folded_landing_still_replays_only_newer_lane_commits``),
so the ratchet's no-new-finding check was red at HEAD; they now open "Build a repo where main carries ..." and "The
repo / true-audit shape: ...". The baseline is unchanged at 6 sites.
Re-pinned at the s180 repo landing: the merged tree measures 29 sites in 28 files (new findings from other lanes' modules
and tests are named in ``_BASELINE`` as measured).
Not touched, and named in ``_BASELINE`` with their counts, so it drains in later slices: frozen files (CLAUDE.md),
PKG-owned ``ops/launcher/`` and ``tools/build_portable.py``, the ds lane's ``agents/daemon_slayer/`` tree, and the
rest of the production and test modules, which each need a sentence reworded rather than a letter changed.
``ops/fleet_kit/`` is vendored byte-for-byte and pinned by its MANIFEST, so it is not scanned. The run uses NO config
(``--isolated``) so a per-file-ignore cannot hide a finding. The baseline only shrinks.
"""
from __future__ import annotations

import collections
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("ruff") is None,
    reason="ruff is not importable by this interpreter",
)

_RULES = ("D403",)
_VENDORED = "ops/fleet_kit/"
# file -> finding count. The baseline only shrinks: a new finding fails, and an entry that stops offending (or
# offends less) fails test_baseline_is_exact.
_BASELINE = {
    "agents/agent2_backend/pipeline/orchestrator.py": 1,
    "agents/agent2_backend/ws_server.py": 1,
    "ops/audit/ds_perm_swarm/credit_table_check.py": 1,
    "ops/audit/ds_perm_swarm/run_consolidate.py": 1,
    "ops/launcher/updater.py": 1,
    "scripts/champion_drift_alerts.py": 1,
    "tests/test_c901_mccabe_complexity_prod_census_ratchet_s144p798.py": 1,
    "tests/test_champ_select_shape_true_audit_s144t463.py": 1,
    "tests/test_doc201_return_missing_from_docstring_prod_invariant_ratchet_s144p891.py": 1,
    "tests/test_dynamic_load_census_s144p342.py": 1,
    "tests/test_fleet_kit_v32.py": 1,
    "tests/test_launcher_update_hardening_pkg6b.py": 1,
    "tests/test_plr0912_too_many_branches_prod_census_ratchet_s144p793.py": 1,
    "tests/test_plr0913_too_many_arguments_prod_census_ratchet_s144p788.py": 1,
    "tests/test_process_global_mutator_census_s144p338.py": 1,
    "tests/test_pydocstyle_layout_and_section_rules_zero_ratchet_s144p866.py": 1,
    "tests/test_tests_unused_import_ratchet_s144q200.py": 1,
    "tests/test_tft_roll_odds_true_audit_s144t408.py": 2,
    "tests/test_tree_removal_census_s144p343.py": 1,
    "tools/anvil_shadow_probe.py": 1,
    "tools/backfill_home_items_from_rewind.py": 1,
    "tools/build_portable.py": 1,
    "tools/ds_cross_eval/probe_champion.py": 1,
    "tools/gated_g412_capgap_chip.py": 1,
    "tools/gated_g704_st_census.py": 2,
    "tools/gated_live_probe.py": 1,
    "tools/rofl_tracked_backfill.py": 1,
}


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39",
         "--line-length", "120", "--no-fix", "--no-cache", "--output-format", "json",
         "--select", ",".join(_RULES), *args],
        cwd=REPO_ROOT, capture_output=True, text=True, timeout=300, input=stdin, check=False, **kwargs,
    )
    # ruff exits 1 when it reports anything; 2 is a real failure.
    assert proc.returncode in (0, 1), proc.stderr[-400:]
    return json.loads(proc.stdout)


@pytest.fixture(scope="module")
def tree_counts() -> dict[str, int]:
    tracked = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    assert len(tracked) > 100, "the tracked-file walk returned almost nothing"
    counts: collections.Counter = collections.Counter()
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in tracked and not rel.startswith(_VENDORED):
            counts[rel] += 1
    return dict(counts)


def test_no_new_d403_finding(tree_counts):
    new = {rel: n for rel, n in tree_counts.items() if n > _BASELINE.get(rel, 0)}
    assert not new, f"ruff {_RULES} findings above the baseline, file: count: {new}"


def test_baseline_is_exact(tree_counts):
    """Every baseline entry still offends at its recorded count; one that shrank must be lowered or dropped."""
    stale = {rel: (n, tree_counts.get(rel, 0)) for rel, n in _BASELINE.items() if tree_counts.get(rel, 0) != n}
    assert not stale, f"baseline file: (recorded, measured): {stale}"


def test_probe_is_live():
    """D403 reports a lowercase first word and stays quiet once the docstring opens capitalized."""
    bad = 'def f():\n    """json hook."""\n'
    good = 'def f():\n    """The json hook."""\n'
    found = _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=bad)
    assert {d["code"] for d in found} == set(_RULES), found
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=good) == []
