"""RM-2277: census_pins_for also names a guard that looks in every .py file and mentions no tests.

``tests/test_py_source_ascii_rm300.py`` reads every tracked .py file, so a new test file can turn it red. The selector
found the guards on test files by words only test code has, and this one holds none of them. A ``_SOURCE_PINS`` row now
says what such a guard looks for. The scan below fails when a new guard of this kind has neither a row nor a place in
``_READS_A_PART``.
"""
from __future__ import annotations

import ast
import re
import subprocess
from pathlib import Path

import pytest

from tests import test_dead_endpoint_cleanup_item186 as endpoints
from tests import test_dead_module_constants_s144p1101 as constants
from tests._repo_walk import REPO_ROOT
from tools import census_pins_for as cpf

_ASCII = "test_py_source_ascii_rm300.py"
_READS = re.compile(r"read_text|read_bytes|open\(|ast\.parse|_read\(|_text\(")

# They list the .py files, or can, and open no more than a part of them. Measured 2026-12-22: each file was run with an
# audit hook on ``open``, and it opened fewer than 1000 of the 4965 files under tests/.
_READS_A_PART = {
    "test_adjudicator_swap_doc_claims_s144p928.py",
    "test_adr003_adr004_claims_s144p970.py",
    "test_adr007_claims_s144p972.py",
    "test_adr009_adr010_claims_s144p974.py",
    "test_adr011_claims_s144p978.py",
    "test_agents_doc_claims_s144p922.py",
    "test_anthropic_base_url_pin.py",
    "test_asset_fileset_y11.py",
    "test_ci_full_suite_shards.py",
    "test_ci_watchdog_plan_doc_claims_s144p925.py",
    "test_coach_trace_enemy_target_callers_s144p1213.py",
    "test_code_of_conduct_claims_s144p912.py",
    "test_codeql_config_pinned_s144p900.py",
    "test_command_doc_script_cites_s144p284.py",
    "test_contributing_claims_s144p911.py",
    "test_cost_health_watchdog_purposes_baseline.py",
    "test_cost_tracker_vision_bucket_removed_s144p61.py",
    "test_css_html_ascii_hygiene.py",
    "test_dated_test_name_rm722d_s156.py",
    "test_dependabot_config_covers_every_manifest_s144p897.py",
    "test_distribution_gate_rm2164.py",
    "test_docs_ds_archetype_picker_s134d14.py",
    "test_docs_ds_coach_dispatch_s144d03.py",
    "test_docs_subdir_md_script_cites_s144p292.py",
    "test_docstring_self_usage_flags_s144p1191.py",
    "test_ds_axis_consumer_docstrings_s144d638.py",
    "test_ds_cc_reader_prose_s144d646.py",
    "test_ds_engine_logger_boot_order_s144d59.py",
    "test_ds_engine_logger_scrub_s144d58.py",
    "test_ds_permutation_swarm_plan_doc_claims_s144p936.py",
    "test_feature_policy_doc_claims_s144p923.py",
    "test_fleet_kit_v30.py",
    "test_gen_archmap_gitignored_file_s144d14.py",
    "test_github_community_templates_s144p901.py",
    "test_hotkeys_true_audit_s144t1293.py",
    "test_inbox_responder_exec.py",
    "test_inbox_responder_runner.py",
    "test_interval_stamp_monotonic_s144p370.py",
    "test_item_exclusions_meta_s144p1173.py",
    "test_launcher_updater.py",
    "test_living_doc_script_cites_s144p285.py",
    "test_local_hosts_config.py",
    "test_loopback_only_listeners_s185c35.py",
    "test_mc_headless_control_plane.py",
    "test_md_guard_selector_bound_argv_s144q40b.py",
    "test_md_guard_selector_option_args_s144q41.py",
    "test_md_guard_selector_residue_s144q40.py",
    "test_md_relative_link_targets_s144p294.py",
    "test_module_stamp_monotonic_s144p371.py",
    "test_mypy_config_and_ci_step_pinned_s144p898.py",
    "test_no_bot_push_or_ui_merge.py",
    "test_no_console_flash_scheduled_tools.py",
    "test_no_drive_root_scratch_e2145.py",
    "test_no_llm_precompute_plan_doc_claims_s144p939.py",
    "test_notice_asset_dirs_rm2231.py",
    "test_operator_identity_example_keys_s144p1250.py",
    "test_operator_notify.py",
    "test_orphan_ops_legacy_bat_chain_rm721.py",
    "test_orphan_ops_loop_spawn_lanes_rm721.py",
    "test_orphan_ops_rc_bootstrap_rm721.py",
    "test_orphan_scripts_extract_css_panels_s144.py",
    "test_orphan_scripts_parse_external_arena_s144.py",
    "test_orphan_tools_extract_panels_s144.py",
    "test_orphan_tools_legion_agent_boot_s144.py",
    "test_pages_publish_surface_s144p908.py",
    "test_pgr_reframe_s2_doc_claims_s144p1011.py",
    "test_postgame_tft_capture_rm616.py",
    "test_rank_tier_source_example_keys_s144p1249.py",
    "test_remote_lcu_control_ruling_2026_12_08.py",
    "test_replay_frame_analysis_spec_doc_claims_s144p941.py",
    "test_replay_roster_example_keys_s144p1252.py",
    "test_replay_t4_frame_cv_doc_claims_s144p942.py",
    "test_repo_walk.py",
    "test_return_annotation_literal_kind_s144p1078.py",
    "test_return_annotation_matches_returns_s144p1077.py",
    "test_riot_api_cache_eviction.py",
    "test_rm364_prompt_sanitizer_population.py",
    "test_rm413_wal_pragma_result_checked.py",
    "test_rm713_a_remainder_archive.py",
    "test_rm713_dated_artifact_archive_s144p301.py",
    "test_rm713_hold_corpus_archive_s144p302.py",
    "test_rm713_last_two_paths_archive_s156.py",
    "test_root_ignored_md_cite_s144p1131.py",
    "test_ruff_per_file_ignores_resolve_s144p283.py",
    "test_run_packaged_smoke_launcher_pkg6.py",
    "test_security_policy_claims_s144p910.py",
    "test_shadow_appenders_lf_s144p190.py",
    "test_subproject_md_script_cites_s144p291.py",
    "test_suite_does_not_write_live_tree.py",
    "test_text_mode_subprocess_stdin_lf_s144p1076.py",
    "test_tft_cv_live_gate_doc_s144p1201.py",
    "test_tft_icon_cache.py",
    "test_tft_local_player_reconcile_s135.py",
    "test_tft_meta_provenance_rm846.py",
    "test_tft_setdata_runtime_cache_s182.py",
    "test_tracked_blobs_lf_only_s144p899.py",
    "test_tracked_config_files_parse_s144p320.py",
    "test_tracked_json_producers_emit_lf_bytes.py",
    "test_tracked_path_length_rm422.py",
    "test_ttl_cache_monotonic_s144p368.py",
    "test_ward_cue_cites_s144p99.py",
}
# They have a row, and list the tree in a way the scan does not read: through a tool, a folder of their own choice or a
# helper.
_LISTED_ANOTHER_WAY = {
    "test_build_portable_bundle_pkg.py",
    "test_ci_impact_selector.py",
    "test_concurrent_headless_contract_doc_claims_s144p959.py",
    "test_core_game_window_move_s144r19.py",
    "test_local_paths_template_retired_s144p1253.py",
    "test_pins_for_test_file_guards_s203.py",
    "test_pins_for_whole_tree_guards_rm2277.py",
}
# It opens every .py file, but asks only about tests/guard_data, and a _FOLDER_PINS row watches that folder.
_ASKS_ABOUT_ONE_FOLDER = "test_guard_data_split_rc2.py"


def _strings(node: ast.AST) -> list[str]:
    return [n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)]


def _lists_every_py(text: str) -> bool:
    """Say whether ``text`` reads files and asks for the .py files of the whole tree."""
    if not _READS.search(text):
        return False
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Call):
            name = getattr(node.func, "attr", getattr(node.func, "id", ""))
            if name == "tracked_relpaths":
                return True
            if name in {"repo_files", "iter_repo_files"} and (not node.args or isinstance(node.args[0], ast.Name)):
                kinds = [*node.args[1:], *(k.value for k in node.keywords if k.arg == "patterns")]
                found = [value for kind in kinds for value in _strings(kind)]
                if not found or any(value.endswith((".py", "*")) for value in found):
                    return True
        if isinstance(node, ast.List) and "ls-files" in _strings(node):
            words = _strings(node)
            paths = [w for w in words[words.index("ls-files") + 1:] if not w.startswith("-")]
            if not paths or {"*.py", "*"} & set(paths) or any(isinstance(e, ast.Starred) for e in node.elts):
                return True
    return False


def _files() -> dict[str, Path]:
    return {path.name: path for sub in cpf.PIN_ROOTS for path in (REPO_ROOT / sub).glob("test_*.py")}


def _picked(base: str, head: str) -> set[str]:
    return {path.name for path in cpf.source_pins(cpf.changed_source(base, head), cpf.pin_files(REPO_ROOT))}


# --- the rows ---------------------------------------------------------------------------------------------------------


def test_every_guard_that_reads_the_whole_tree_has_a_row() -> None:
    other_rule = {path.name for path in cpf.test_scans(REPO_ROOT)} | set(cpf._TREE_PINS)
    found = {
        name for name, path in _files().items()
        if name not in other_rule and not any(token in name for token in cpf._PIN_TOKENS)
        and _lists_every_py(path.read_text(encoding="utf-8"))
    }
    assert _ASCII in found
    assert found - _READS_A_PART == set(cpf._SOURCE_PINS) - _LISTED_ANOTHER_WAY, (
        "a guard that reads every .py file needs a row in tools/census_pins_for.py _SOURCE_PINS naming what it looks "
        "for (or a place in _READS_A_PART here if it opens only some of them); a row whose guard is gone goes")
    assert found >= _READS_A_PART
    assert set(cpf._SOURCE_PINS) >= _LISTED_ANOTHER_WAY
    assert set(_files()) >= _LISTED_ANOTHER_WAY
    assert _ASKS_ABOUT_ONE_FOLDER in cpf._FOLDER_PINS


@pytest.mark.parametrize(("source", "seen"), [
    ("for p in repo_files(ROOT, ('*.py',)):\n    p.read_text()\n", True),
    ("for p in walk.iter_repo_files(ROOT):\n    p.read_bytes()\n", True),
    ("for p in repo_files():\n    p.read_text()\n", True),
    ("for p in repo_files(ROOT, patterns=PATTERNS):\n    p.read_text()\n", True),
    ("for r in tracked_relpaths():\n    open(r)\n", True),
    ("run(['git', 'ls-files', '-z'])\nopen(p)\n", True),
    ("run(['git', 'ls-files', '*.py'])\nopen(p)\n", True),
    ("run(['git', 'ls-files', *more])\nopen(p)\n", True),
    ("for p in repo_files(ROOT, ('*.py',)):\n    print(p)\n", False),  # reads nothing
    ("for p in repo_files(ROOT, ('*.ps1',)):\n    p.read_text()\n", False),
    ("for p in repo_files(ROOT / 'core', ('*.py',)):\n    p.read_text()\n", False),
    ("run(['git', 'ls-files', 'web/js'])\nopen(p)\n", False),
])
def test_the_scan_reads_each_way_to_list_the_tree(source: str, seen: bool) -> None:
    assert _lists_every_py(source) is seen


# --- what a change picks ----------------------------------------------------------------------------------------------


def test_a_new_test_file_selects_the_ascii_guard(tmp_path: Path) -> None:
    def git(*args: str) -> None:
        subprocess.run(
            ["git", "-c", "core.hooksPath=", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
            cwd=tmp_path, check=True, capture_output=True, timeout=60,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / _ASCII).write_bytes((REPO_ROOT / "tests" / _ASCII).read_bytes())
    git("init", "-q")
    git("add", "tests")
    git("commit", "-q", "-m", "base")
    new = "tests/test_new_rm2277.py"
    (tmp_path / new).write_bytes(b"def test_one():\n    assert 1 + 1 == 2\n")
    picked = cpf.select([new], root=tmp_path, base="HEAD")
    assert picked == {f"tests/{_ASCII}": [f"looks in every .py file for what changed in {new}"]}
    assert cpf.select(["README.md"], root=tmp_path, base="HEAD") == {}


def test_only_these_guards_are_named_for_every_edit() -> None:
    """A row that matches every text costs every edit its run time, so the set is pinned."""
    assert _picked("x = 1\n", "x = 2\n") == {_ASCII, "test_text_line_endings.py"}
    assert _picked("x = 1\n", "x = 1\n") == set()


# "~" is taken out before use: with the whole text here the guard it is for would find it.
@pytest.mark.parametrize(("guard", "head"), [
    ("test_bare_py_ban.py", 'subprocess.run("p~y -m pip")'),
    ("test_build_portable_bundle_pkg.py", 'run(["scht~asks", "/Run"])'),
    ("test_ci_docs_guard_coverage.py", 'PAGE = "docs/OPERATIONS.~md"'),
    ("test_ci_impact_selector.py", "from tests import _repo_~walk"),
    ("test_cli_logging_print_conversion_s144p214.py", 'logger.info("m", fi~le=out)'),
    ("test_concurrent_headless_contract_doc_claims_s144p959.py", "MAX_CONCURRENT_~SLOTS = 3"),
    ("test_core_game_window_move_s144r19.py", "from vision_server import _game_~window"),
    ("test_css_split_family_rm726.py", 'P = ROOT / "header.~css"'),
    ("test_ddragon_archive_retention_rm489.py", 'P = "data/meta_build/~ddragon/16.11.1/item.json"'),
    ("test_deleted_cooldown_~watch_citations_s144d233.py", "import cooldown_~watch"),
    ("test_desktop_e2e_rails.py", "import pywin~auto"),
    ("test_headless_env.py", 'run(["cla~ude", "-p"])'),
    ("test_jade_alias_wording_guard.py", "# Jade~_Ahri is an alias"),
    ("test_lift_doc_paths_live_files_rm1115_s144d80.py", "# docs/COMPETITOR_~LIFT_2026-06-18.md"),
    ("test_local_paths_template_retired_s144p1253.py", 'cfg.get("bridge_~remote_url")'),
    ("test_loop_director_prompt_cites_s144p46.py", "# director_~prompt.md:14"),
    ("test_lua_text_one_definition_s144q06.py", "def _strip_~lua_comments(text): ..."),
    ("test_mojibake_hygiene.py", 'X = "\u00e2\u201d\u20ac"'),
    ("test_onhit_dps_symbol_cites_s144d30.py", "# onhit_dps.~py:494"),
    ("test_pins_for_test_file_guards_s203.py", "FILES = repo_~files(ROOT)"),
    ("test_pins_for_whole_tree_guards_rm2277.py", "FILES = tracked_~relpaths()"),
    ("test_poller_lane8_cycle14.py", 'T = "8e8f~131e"'),
    ("test_rc_lcu_pool_default_prose_guard_rm358.py", "# RC_LCU_~POOL is off by default"),
    ("test_rename_sweep_doc_claims_s144p954.py", 'NAME = "Riot ~Commander"'),
    ("test_requirements_lock_utf8_rm273.py", "x\x00=\x001\x00"),
    ("test_rm292b_pbe_coach_retired.py", "from coaches import tft_pbe_~coach"),
    ("test_rm_id_registry_users_s144p1218.py", "from tools import rm_id_~registry"),
    ("test_scheduled_task_docstring_commands.py", "DOC = 'schtasks /Create /T~N `RC-X`'"),
    ("test_smart_quote_hygiene.py", 'X = "\u2019"'),
    ("test_stale_prose_claims_s144p227.py", "from core import provider_~cascade"),
    ("test_supervisor_cross_machine_retired_d026_s182.py", "SMB_~TARGET = 1"),
    ("test_tft_engine_compare_unwired_s144p1219.py", "from . import (\n    comp~are,\n)"),
    ("test_tracked_merge_leftovers_s144p325.py", "<<<<~<<< HEAD"),
    ("test_tft_ocr_fields_dead_read_fields_s144p1100.py", "ocr_fields.read_~fields(img)"),
])
def test_what_a_guard_looks_for_names_it(guard: str, head: str) -> None:
    guard, head = guard.replace("~", ""), head.replace("~", "")
    assert guard in _picked("x = 1\n", f"x = 1\n{head}\n")
    assert guard in _picked(f"x = 1\n{head}\n", "x = 1\n"), "taking it away can move the verdict as well"


@pytest.mark.parametrize("guard", sorted(name for name, tokens in cpf._SOURCE_PINS.items() if tokens is None))
def test_each_name_a_guard_holds_as_gone_names_it(guard: str) -> None:
    names = cpf._own_names(_files()[guard].read_text(encoding="utf-8"))
    assert names
    missed = [name for name in names if guard not in _picked("x = 1\n", f"x = 1\ny = {name!r}\n")]
    assert not missed
    assert guard not in _picked("x = 1\n", "x = 1\ny = 2\n")


def test_the_names_are_the_ones_the_guards_look_for() -> None:
    held = cpf._own_names(_files()["test_dead_module_constants_s144p1101.py"].read_text(encoding="utf-8"))
    assert set(held) >= {*constants._DEAD, *constants._PY_DEAD}
    kept = {name for _gone, keep in constants._CASES.values() for name in keep}
    assert not kept & set(held), "a name that must stay is not one of them"
    routes = cpf._own_names(_files()["test_dead_endpoint_cleanup_item186.py"].read_text(encoding="utf-8"))
    assert set(routes) == {*endpoints._DELETED_ROUTES, *endpoints._DELETED_HANDLERS}


def test_every_row_is_held_to_a_change() -> None:
    marks = test_what_a_guard_looks_for_names_it.pytestmark
    sampled = {row[0].replace("~", "") for mark in marks for row in mark.args[1]}
    own = {name for name, tokens in cpf._SOURCE_PINS.items() if tokens is None}
    assert sampled | own | {_ASCII, "test_text_line_endings.py"} == set(cpf._SOURCE_PINS)
