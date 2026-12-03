"""S144-P-709 - ruff D301 (backslash in a docstring that is not raw) is held at a shrink-only baseline.

D301 is not selected by ruff.toml. Measured 2026-11-11 with ``ruff check --isolated --line-length 120`` (target py39)
over the tracked Python: 232 findings. This slice converted ten production docstrings (coaches/aram_coach.py,
core anvil_shadow, cc_threat, log_rotation, mayhem_augment_source, operator_identity, polled_json and rofl_archive,
dashboard routes_loop_status and routes_state) to a raw docstring where every backslash was a doubled pair standing for one literal
backslash: the raw form drops each doubling, so the evaluated docstring is byte-identical (checked with ``ast.literal_eval`` on the old and new
token, and ``ast.dump`` of the whole module is equal). Docstrings that hold a real escape (a newline escape meant
as a newline) are NOT converted by this recipe: they need a per-site decision.

Second slice (same recipe, same equality checks): nine more production modules (core log_scrub, prompt_sanitize and
vision_token, lcu_postgame_collector, ops/loop headless_env and queue_loop, agents agent1_lead scheduler, agent2_backend
game_ingest and agent7_context input_parser) drop 13 sites, leaving 209 in 176 files. core/ports.py is deliberately NOT
converted: its raw form would spell a drive-rooted path with a single backslash in a tracked line, which the
pre-push sibling sweep may read as a path (not measured either way); it stays in the baseline until the
sentence is reworded without a drive-rooted path.

Third slice (same recipe): ten test modules (test_poller_true_audit_s144, test_post_game_rubric_true_audit_s144t230,
test_postmortem_task_hidden_launch, test_postmortem_writer_atomic_rm258, test_precommit_gate_quoted_path_rm818,
test_prune_ds_calibration_writer_s144p13, test_py_source_ascii_rm300, test_riot_api_cache_eviction,
test_scrapers_atomic_write_rm258 and test_shadow_appenders_lf_s144p190) drop 10 sites, leaving 199 in 166 files.
test_queue_loop and test_rc_dev_runtime_atomic_write_retry are deliberately NOT converted: their raw form would spell
a drive-rooted example path with single backslashes (the same sibling-sweep doubt as core/ports.py).

Fourth slice (same recipe): ten more test modules (test_coach_trace_lf_s144p186, test_config_file_script_cites_s144p290,
test_credential_patterns_left_edge, test_dashboard_redirect_location_rm745, test_data_pipeline_lf_writes,
test_ddragon_fetch_writer_emits_lf, test_download_aram_icons_no_import_probe_s144p22, test_ds_calibration_log_lf_s144p185,
test_ds_table_generators_lf and test_ds_writers_lf_rm448, which had two sites) drop 11 sites, leaving 188 in 156 files.

Fifth slice (same recipe): ten more test modules (test_ascii_rule_true_audit_s144 and test_ddragon_version_path_guard, which
had two sites each, test_batch_embed_stamp_gate_a45b, test_batch_system_tools_rm826, test_bot_merge_check_atomic_write_rm258,
test_ci_checkout_history_depth, test_citation_audit_spaced_paths, test_draft_meta_freshness_hardening_s144,
test_ds_wiki_staleness_ap_forms and test_inbox_responder_check_ignore_rm861) drop 12 sites, leaving 176 in 146 files.
test_docstring_unintended_escape_ratchet_s144p482 and test_env_name_case_prod_ratchet_s144p215 are deliberately NOT converted
(their raw form would spell a drive-letter path with a single backslash), nor is test_ds_file_line_cites_af_s144d33 (its raw
form spells a py-colon-backslash-d run a drive-rooted path scan could read as a drive).

Sixth slice (same recipe): ten more test modules (test_input_parser_redos_codeql, test_install_bat_key_stage_rm779,
test_install_startup_shortcut_rm826, test_json_authored_glyph_hygiene, test_log_scrub_true_audit_s144, test_loop_concurrency,
test_mayhem_augment_source_hardening_s144, test_mc_auth_true_audit_s144t129, test_mojibake_hygiene, which had two sites, and
test_perf_tracker_ascii_labels) drop 11 sites, leaving 165 in 136 files. test_lane_log_tail is deliberately NOT converted: its
docstring holds a real escape (a NUL spelled as a backslash-x00 run that the module means as an escape), which needs a per-site decision.

Seventh slice (same recipe): ten more test modules (test_polled_json_true_audit_s144t223, test_pth204_pth103_pth115_ratchet_s144p539,
test_pyi_fly_prod_ratchet_s144p216, test_q003_escaped_quote_ratchet_s144p235, test_regex_literal_raw_pattern_ratchet_s144p523,
test_rewind_catchup_state_writer_atomic_rm258, test_rm361_sr_prompt_sanitize_bypass, test_rm364_prompt_sanitizer_population, which had
two sites, test_rm830_quoted_path_sweep and test_role_profiles_ascii_item428) drop 11 sites, leaving 154 in 126 files.
test_rm813_push_gate_mount_spellings is deliberately NOT converted (its raw form would spell a UNC mount path with single
separators, the same sibling-sweep doubt as core/ports.py), nor are test_retired_agent_prose_s144p445 (a drive-letter
path) and test_pth123_builtin_open_ratchet_s144p551 (a real escape that needs a per-site decision).

Eighth slice (same recipe): ten more test modules (test_routes_damage_mix_hardening_s144t595, test_routes_recordings_hardening_s144,
test_routes_state_field_typing, test_scheduler_queue_log_lf_s144p146, test_script_file_script_cites_s144p289 and the five
test_tft_*_true_audit modules for engine comps, local_player, rounds store, tft_set and sources eog_file) drop 10 sites, leaving
144 in 116 files. test_run_deploy_test_continuations_rm826 is deliberately NOT converted: its docstring spells a deploy command
line with percent-variable path segments, which would read as single-backslash paths once raw.

Ninth slice (same recipe): ten more test modules (test_text_mode_writer_newline_tree_ratchet_s144p243,
test_text_writer_lf_ratchet_rm481_s144p279, test_tracked_eof_newline_s144p326, test_tracked_writer_lf_bytes,
test_tracked_writer_lf_sweep, which had two sites, test_tree_log_sink_lf_ratchet_s144p201,
test_tree_text_writer_lf_ratchet_s144p90, test_truth_gate_git_paths_rm861, test_truth_gate_head_hardening_rm775 and
test_variable_mode_open_census_s144p373) drop 11 sites, leaving 133 in 106 files. test_task_xml_templates_rm723 is
deliberately NOT converted: its docstring spells a drive-letter-like NUL-interleaved sample (a UTF-16 misread of a drive path)
beside a percent-variable name, so a path scan could read the raw form as a single-backslash path (the same doubt as
test_run_deploy_test_continuations_rm826), and test_tools_ascii_hygiene holds a real
escape in its module docstring (a per-site decision).

Tenth slice (same recipe): ten more test modules (test_agent0_evaluator_hardening_s144t686, test_handler_trust_boundary_hygiene,
test_inbox_responder_mutants, which had two sites, test_isc002_backslash_concat_ratchet_s144p237, test_loop_controller_git_paths_rm861,
which had two sites, test_loop_executor_git_paths_rm861, test_p0_inventory_csv_lf_s144p10, test_p0_inventory_git_paths_rm861,
test_p2w1_dash_a and test_p2w4_hw2_e) drop 12 sites, leaving 121 in 96 files. test_no_hardcoded_home_path, test_inbox_responder_runner
and test_no_console_flash_scheduled_tools are deliberately NOT converted (a UNC share, a long-path prefix and a drive-letter path
would read as single-separator paths once raw), and test_inbox_responder_runner_state_writers_rm258 holds a real escape.

Eleventh slice (same recipe): ten more modules (tests/_crlf_text_layer, test_prompt_sanitize_bypass, which had six sites,
test_p3c23_token_equiv_git_paths_rm861, test_rofl_extract, test_sibling_sweep_prefilter_f2, test_skill_point_tracker_true_audit_s144,
test_stop_claim_gate_alt_scan_s144q04, which had two sites, test_stop_claim_gate_bypass_env_escapes_s144q145,
test_stop_claim_gate_bypass_quoting_rm698 and test_stop_claim_gate_git_options_redos) drop 17 sites, leaving 104 in 86 files.
The other test_stop_claim_gate_* modules, test_watcher_and_decision_appenders_lf_s144p191 and the two test_web_ascii_sweep* modules
are convertible and stay for a later slice.

Twelfth slice (same recipe): ten more modules (test_stop_claim_gate_heredoc_summary_scan_rm829, test_stop_claim_gate_span_scan_rm814, which had
two sites, test_supervisor_http_lane8_cycle15, which had two sites, test_watcher_and_decision_appenders_lf_s144p191, the two test_web_ascii_sweep*
modules, and scripts precommit_pycompile, repair_tft_match_rows, install_hooks and wakeup_prune, which had four) drop 15 sites, leaving 89 in
76 files. The remaining test_stop_claim_gate and test_xdist_suite_fragments modules, tests/phase7_polish/test_wakeup_prune and the
drive-letter, UNC and real-escape modules stay for per-site decisions.

Thirteenth slice (same recipe): ten tools modules (bootstrap_env_check, dev_cli, run_phase2_perf, run_phase2_smoke and
run_phase3_snapshot_regressions, whose docstrings spell a relative tools-backslash-name.cmd run line, shadow_archive_split and
rewrite_sha_citations, whose usage lines end in a doubled-backslash line continuation, gated_vision_pillow, precommit_gate, which spells
NUL separators as backslash-zero runs, and credential_patterns) drop 10 sites, leaving 79 in 66 files. A scan of the other flagged
modules with a conversion script that refuses an odd backslash run (a real escape), a drive-letter, UNC or percent-variable path, a
non-ASCII or CRLF file and any file another lane branch changes found these convertible and left for later slices: tests
phase7_polish/test_wakeup_prune, test_rm876_structural_mount_spellings, test_tools_ascii_hygiene, test_xdist_suite_fragments_s144q33,
test_ds_file_line_cites_af_s144d33, agents agent3_testing test_agent0, scripts rewind_scraper, tft local_player and sources eog_file, and tools
ascii_escape_py, backfill_match_ingest_misattribution, build_python_embed, ci_impact_selector, daemon_slayer_wiki_ability_extract,
gated_g5_focus_layout, gated_rm881_duo_lobby, inbox_responder_exec, live_write_tracer, session_checklist, sibling_name_sweep and
slice_orchestrator.

Fourteenth slice (same recipe, same scan): ten more modules (tests phase7_polish/test_wakeup_prune, which had three sites, and
test_xdist_suite_fragments_s144q33, which had two, tft local_player and sources/eog_file, whose docstrings quote a unicode-escape
spelling, and tools ascii_escape_py, backfill_match_ingest_misattribution, ci_impact_selector, gated_g5_focus_layout,
gated_rm881_duo_lobby and slice_orchestrator) drop 13 sites, leaving 66 in 56 files. Left for a later slice or a per-site decision:
test_rm876_structural_mount_spellings (a drive-letter-then-slash spelling), tools/build_python_embed (a PKG row the lane exclusions
keep), tools/sibling_name_sweep, test_tools_ascii_hygiene, agents agent3_testing test_agent0 and scripts/rewind_scraper; the scan
also found tools daemon_slayer_wiki_ability_extract, inbox_responder_exec (two sites), live_write_tracer and session_checklist convertible.

Fifteenth slice (same recipe, same scan): seven modules (tools daemon_slayer_wiki_ability_extract, inbox_responder_exec, which had two
function docstrings, live_write_tracer and session_checklist, plus tests/test_tools_ascii_hygiene, which had two, agents agent3_testing
test_agent0 and scripts/rewind_scraper, whose docstrings spell relative paths) drop 9 sites, leaving 57 in 49 files. The conversion
script skips a docstring that is already raw and one with an odd backslash run (a real escape); inbox_responder_exec's module docstring
is already raw, so it is untouched. Still left: test_rm876_structural_mount_spellings (a drive-letter-then-slash spelling),
tools/build_python_embed (a PKG row the lane exclusions keep) and tools/sibling_name_sweep.

Sixteenth slice (same recipe, same scan): five modules (scripts audit_api_surface, prune_synthetic_matches and rewind_catchup, whose usage
lines spell a relative scripts-backslash-name.py run, tools screen_agent, whose scheduled-task recipe spells repo-placeholder paths, and
tools strip_u2500, whose docstring quotes a backslash-x-NN spelling) drop 5 sites, leaving 52 in 44 files. Left on purpose: tools/repair_mojibake
(a trailing line-continuation backslash is a real escape), tools/scheduled_boot_verify (a percent-variable path), tools/start_daemon_slayer,
tools/start_ds_matchdb_mcp and ops/migrate/e_move_helpers (drive-letter spellings) and tools/keybind_listener (lane/true-audit changed it).

Seventeenth slice (same recipe, same scan): four tools modules (stop_claim_gate, which had four function docstrings quoting shell
backslash escapes, truth_gate, whose docstring quotes a backslash-quote, sibling_name_sweep, which had two, and ds_matchdb_mcp_server,
whose scheduled-task recipe spells a repo-placeholder path) drop 8 sites, leaving 44 in 40 files. Left on purpose: every remaining
file spells a drive-letter, UNC or percent-variable path, holds a real escape, is frozen (ops/rc_supervisor), or is a packaged-app path the
lane exclusions keep (tools/build_python_embed, tools/run_packaged_smoke, tests/test_launcher_key_read_rm810: all-pairs, relative segments only,
so convertible once the main session releases them); tools/keybind_listener was another lane's when last scanned and tools/phase_watcher spells
a drive-letter install path.

Eighteenth slice (same recipe, same scan, run over every file still in the baseline): two modules (agents/agent0_gatekeeper/evaluator,
whose _load_allowlist and _subdir_ok docstrings quote a trailing backslash after a share or folder name, and
oss/win32_atomic_io _atomic, whose atomic_write_json docstring quotes a lone-surrogate backslash-u spelling) drop 3 sites, leaving 41 in
39 files. evaluator keeps one site on purpose: its UNC-prefix docstring would spell a double-backslash prefix once raw. The rest of the
baseline was re-read docstring by docstring and is all drive-letter, UNC, percent-variable or real-escape text (a backslash-n, a
backslash-quote, a backslash-x-NN run), so the cheap all-pairs recipe is exhausted outside the packaged-app files the lane exclusions keep.

The baseline only shrinks: a new finding fails, and an entry that stops offending (or offends less) fails
test_baseline_is_exact. ``ops/fleet_kit/`` is vendored byte-for-byte and pinned by its MANIFEST, so it is not scanned.
The run uses NO config (``--isolated``) so a per-file-ignore cannot hide a finding.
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

_RULES = ("D301",)
_VENDORED = "ops/fleet_kit/"
# file -> finding count. The baseline only shrinks (re-pinned at the s180 repo landing to the merged tree's measured
# counts: other lanes had added sites).
_BASELINE = {
    "agents/_supervisor_ephemeral.py": 1,
    "agents/agent0_gatekeeper/evaluator.py": 1,
    "agents/daemon_slayer/_crit_conversion_overrides.py": 1,
    "agents/daemon_slayer/tests/test_roster_key_id_only_contract_rm330.py": 1,
    "core/ports.py": 1,
    "dashboard/_writers.py": 1,
    "dashboard/routes_vision_calibrator.py": 1,
    "docs/_rescore/tally.py": 1,
    "docs/_rsc_score/calibrate.py": 1,
    "docs/_rsc_score/calibrate_rep.py": 1,
    "ops/loop/scratch_root.py": 1,
    "ops/migrate/e_move_helpers.py": 1,
    "ops/rc_supervisor.py": 1,
    "ops/rc_transactional_deploy.py": 1,
    "tests/snapshot_panels/test_build_insights_wpa_spoken.py": 1,
    "tests/test_aram_coach_items_display_s144r31a1.py": 1,
    "tests/test_arena_target_rule_true_audit_s144t471.py": 1,
    "tests/test_cc_threat_true_audit_s144.py": 1,
    "tests/test_census_empty_anchor_s144q201.py": 1,
    "tests/test_contextmanager_generator_return_ratchet_s144p310.py": 1,
    "tests/test_docstring_unintended_escape_ratchet_s144p482.py": 1,
    "tests/test_ds_file_line_cites_af_s144d33.py": 1,
    "tests/test_ds_scaling_build_hardening_s144t401.py": 1,
    "tests/test_ds_waveclear_build_hardening_s144t402.py": 1,
    "tests/test_env_name_case_prod_ratchet_s144p215.py": 1,
    "tests/test_inbox_responder_runner.py": 1,
    "tests/test_inbox_responder_runner_state_writers_rm258.py": 1,
    "tests/test_json_flags_true_audit_s144.py": 1,
    "tests/test_lane_log_tail.py": 1,
    "tests/test_launcher_key_read_rm810.py": 2,
    "tests/test_llm_prompt_ascii_s144r48.py": 2,
    "tests/test_loop_config_notes_doc_claims_s144p927.py": 1,
    "tests/test_no_console_flash_scheduled_tools.py": 1,
    "tests/test_no_hardcoded_home_path.py": 1,
    "tests/test_pages_publish_surface_s144p908.py": 1,
    "tests/test_precommit_msg_check_true_audit_s144.py": 1,
    "tests/test_pth123_builtin_open_ratchet_s144p551.py": 1,
    "tests/test_queue_loop.py": 1,
    "tests/test_rc_dev_runtime_atomic_write_retry.py": 1,
    "tests/test_retired_agent_prose_s144p445.py": 1,
    "tests/test_rm813_push_gate_mount_spellings.py": 1,
    "tests/test_rm876_structural_mount_spellings.py": 2,
    "tests/test_rofl_api_pull.py": 1,
    "tests/test_role_profiles_true_audit_s144t1024.py": 1,
    "tests/test_routes_cc_blended_ehp_threat_true_audit_s144t371.py": 1,
    "tests/test_routes_cc_conditional_pressure_true_audit_s144t370.py": 1,
    "tests/test_routes_peel_priority_true_audit_s144t369.py": 1,
    "tests/test_run_deploy_test_continuations_rm826.py": 1,
    "tests/test_scratch_root_true_audit_s144t524.py": 1,
    "tests/test_sibling_name_sweep.py": 1,
    "tests/test_stop_claim_gate.py": 1,
    "tests/test_stop_claim_gate_bash_escapes_s144q288.py": 2,
    "tests/test_stop_claim_gate_clobber_redirect_s144q312.py": 1,
    "tests/test_stop_claim_gate_declare_assign_s144q315.py": 1,
    "tests/test_stop_claim_gate_func_assign_s144q318.py": 1,
    "tests/test_stop_claim_gate_func_call_s144q330.py": 1,
    "tests/test_stop_claim_gate_git_redirect_s144q321.py": 1,
    "tests/test_stop_claim_gate_lead_redirect_s144q307.py": 1,
    "tests/test_stop_claim_gate_quoted_opener_prefix_s144q306.py": 1,
    "tests/test_stop_claim_gate_redirected_launcher_s144q313.py": 1,
    "tests/test_stop_claim_gate_sub_value_s144q332.py": 1,
    "tests/test_stop_claim_gate_tick_unescape_s144q286.py": 1,
    "tests/test_stop_claim_gate_unset_word_s144q320.py": 1,
    "tests/test_tally_overlap_hardening_s144t436.py": 1,
    "tests/test_task_xml_templates_rm723.py": 1,
    "tests/test_tracked_blobs_lf_only_s144p899.py": 1,
    "tools/anvil_shadow_probe.py": 1,
    "tools/build_python_embed.py": 1,
    "tools/keybind_listener.py": 1,
    "tools/phase_watcher.py": 1,
    "tools/repair_mojibake.py": 1,
    "tools/rofl_tracked_backfill.py": 1,
    "tools/run_packaged_smoke.py": 1,
    "tools/scheduled_boot_verify.py": 1,
    "tools/start_daemon_slayer.py": 1,
    "tools/start_ds_matchdb_mcp.py": 1,
    "tools/stop_claim_gate.py": 14,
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


def test_no_new_d301_finding(tree_counts):
    new = {rel: n for rel, n in tree_counts.items() if n > _BASELINE.get(rel, 0)}
    assert not new, f"ruff {_RULES} findings above the baseline, file: count: {new}"


def test_baseline_is_exact(tree_counts):
    """Every baseline entry still offends at its recorded count; one that shrank must be lowered or dropped."""
    stale = {rel: (n, tree_counts.get(rel, 0)) for rel, n in _BASELINE.items() if tree_counts.get(rel, 0) != n}
    assert not stale, f"baseline file: (recorded, measured): {stale}"


def test_probe_is_live():
    """D301 reports a backslash in a plain docstring and stays quiet once the docstring is raw."""
    quotes = chr(34) * 3
    body = "a " + chr(92) + "d b."
    bad = "def f():\n    " + quotes + body + quotes + "\n"
    good = "def f():\n    r" + quotes + body + quotes + "\n"
    found = _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=bad)
    assert {d["code"] for d in found} == set(_RULES), found
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=good) == []
