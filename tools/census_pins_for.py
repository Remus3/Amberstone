"""Print the census / ratchet test files a change to the given paths can turn red.

Why (S144-Q-431): census and ratchet tests pin exact per-file finding counts,
so a Tier-1 run of "the touched tests" misses them, and each lane row that
edited tools/stop_claim_gate.py moved pins the merger's gated suite then
found red (q487 repaired ten). Add the files this prints to the Tier-1 run.

A census / ratchet file is a ``test_*.py`` under ``tests/`` or
``agents/daemon_slayer/tests/`` whose stem holds ``census`` or ``ratchet``, or
one with a ``_TREE_PINS``, ``_SOURCE_PINS``, ``_FOLDER_PINS`` or ``_PATH_PINS`` row: some
whole-tree counts, and some lists of files, sit in a file named after something
else (S144-P-1381, S144-P-1382). It is selected when:

- NAMED: it carries a touched path as a whole quoted literal
  (``"tools/build_shell.py"``), the row that moves when that file's count moves;
- STORE: a data folder of ``tests/guard_data/`` holds the touched path as a row,
  or is where it lies, and the file loads that folder. Any test file counts
  here, whatever its name (``store_pins``, RM-2282);
- RULE: the touched path is Python and a ruff code's count in it moved
  against the merge base (``ruff check --isolated --preview --select ALL``,
  plus a ``D203,D213`` pass for the rules ALL drops as incompatible),
  and the file carries that code as a stem token (``test_plr2004_...``), a
  quoted literal (``"PLR2004"``), one of a comma-joined literal
  (``"W391,E228"``) or the family it selects (``_RULE = "ASYNC"``). A new
  finding in a file a census does not name yet is a new row, which that
  census refuses;
- TREE: it counts something over the whole tree without ruff, so neither test
  above can see it, and a function or statement the change touched holds a
  token of what it counts (``_TREE_PINS``, S144-P-1360);
- SOURCE: it lists files and reads them. ``tests/guard_reads.json`` says, from a run
  with a hook on ``open``, which it was told about and in which folders it opens a
  new one (``tests/_guard_read_probe.py``, RM-2277). An edit of the first names it.
  So does a new or an edited file in the second, if the change holds what the guard
  looks for (``_SOURCE_PINS``; a guard with no row there is named for any change);
- FOLDER: it takes the names of the files one folder holds, and the change adds
  or deletes a file that listing sees, Python or not (``_FOLDER_PINS``,
  S144-P-1382). An edit inside a file moves no name;
- PATH: it filters the paths of the whole tree, and the change adds or deletes a
  file at a path that can turn it red, such as a ``requirements.txt`` in a new
  folder (``_PATH_PINS``, S144-P-1382).

A new or changed test module also selects the guards that judge every test file
(TESTS, ``scans_tests``): a skip without a condition, an environ read in an
assert, a test nobody collects. They are found in their own source and need no
row: such a guard lists .py files over a tree, and it either starts in a test
folder or knows a word only test code has (``importorskip``, ``xfail``, an ``assert``
node). A guard on one fixed name is not one of them, nor is one that reads the whole
tree with none of these words (a rule on every byte or every docstring): those have a
``_SOURCE_PINS`` row.

The list is the MINIMUM. Add any guard you know the change can turn red.

NAMED and RULE err wide on purpose: an extra file costs seconds, a missed one
ships a red census. TREE is narrower, because all of its censuses together
take about a quarter of an hour. Its tokens are chosen by hand from what each
detector looks for, so it is a filter and not a proof: an edit that moves a
count without one of them in the code it touched is missed, for example a call
under a name bound elsewhere. A pin over files that are not Python and are not
named (a byte size) is not found at all, nor is a page or a config whose named
files must exist when one of them is deleted, nor a floor on the number of files
that a deletion breaks. In a file with neither word in its
name only a count, a baseline with entries, a list of .py files, a listing of one
folder or a filter over the paths is looked for: a ban on source text with no
entries or an exact set of other names is not found (S144-P-1382). The gated
suite still runs.

Usage:
    python tools/census_pins_for.py [--base main] [--no-rules] [--why] [PATH ...]

With no PATH, the paths changed since the merge base of ``--base`` and HEAD
(working tree included, untracked files too) are used. So ``--base HEAD`` is for
work not committed yet. Once it is committed nothing differs from HEAD: name the
commit the work started from (``--base <merge-base>``). An empty comparison says
so on stderr.
"""
from __future__ import annotations

import argparse
import ast
import difflib
import json
import re
import shutil
import string
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

REPO_ROOT = Path(__file__).resolve().parent.parent
# Each folder here holds the rows of one guard, outside that guard's own source.
STORE_ROOT = "tests/guard_data"
# What each guard that lists files opened when it was run (tests/_guard_read_probe.py writes it).
READS = "tests/guard_reads.json"
PIN_ROOTS = ("tests", "agents/daemon_slayer/tests")
_PIN_TOKENS = frozenset({"census", "ratchet"})
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
# One git or ruff call; the longest (ruff over every touched file) takes seconds.
_RUN_TIMEOUT_S = 600
_GIT = shutil.which("git") or "git"
_RUFF_ARGS = (
    "check", "--isolated", "--preview", "--target-version", "py39",
    "--no-cache", "--exit-zero", "--output-format", "json",
)
# ALL drops one rule of each incompatible pair (D203 / D211, D212 / D213), and
# the repo pins a census on the dropped side too, so a second pass selects them.
_RULE_PASSES = ("ALL", "D203,D213")
# A literal of two or more codes, and a name assigned one bare family.
_JOINED_CODES = re.compile(r"""(["'])([A-Z]+\d+(?:\s*,\s*[A-Z]+\d+)+)\1""")
_FAMILY = re.compile(r"""(?<![=!<>])=\s*(["'])([A-Z]{2,})\1""")

_OPENS = r"open|ZipFile|close\("
_WRITERS = (
    r"open|write_text|TemporaryFile|FileHandler|basicConfig|TextIOWrapper|csv|"
    r"newline|linesep|mode|sys\.(?:__)?std"
)
_SPAWNS = (
    r"subprocess|Popen|check_output|check_call|communicate|create_subprocess|"
    r"\b(?:run|call)\("
)
_HANDLERS = r"FileHandler|basicConfig|_open\b"
# Any edit can turn it red (a name renamed, a cite reworded, a warning made).
_EVERY_EDIT = r""
# Census file -> the source it counts. A census that reads the git index
# without ruff needs a row (tests/test_pins_for_tree_totals_s144p1360.py), and so
# does a count or a list of files in a file with neither word in its name
# (tests/test_pins_for_counts_by_other_names_s144p1381.py).
_TREE_PINS = {
    "test_archive_extraction_census_s144p341.py": r"extract|unpack_archive",
    "test_contextmanager_generator_return_ratchet_s144p310.py": r"contextmanager",
    "test_core_module_without_production_referrer_ratchet_s144p892.py": _EVERY_EDIT,
    "test_dangling_guard_name_cite_ratchet_s144p1119.py": _EVERY_EDIT,
    "test_dangling_py_cite_ratchet_s144p273.py": _EVERY_EDIT,
    "test_dangling_symbol_cite_ratchet_s144p277.py": _EVERY_EDIT,
    "test_docstring_unintended_escape_ratchet_s144p482.py": r"\\",
    "test_ds_unread_claims_s144d642.py": (  # a DS reader, registry or unread-claim prose
        r"daemon_slayer|DataSnapshot|_per_spell_cc|_ability_amp_overrides|summoners|enemy_runes|"
        r"dsp_live_consumers|ability_dps|FORWARD-MARKER|NOTHING consumes|no production consumer"
    ),
    "test_dynamic_load_census_s144p342.py": (
        r"importlib|import_module|__import__|spec_from|SourceFileLoader|runpy|"
        r"reload\(|\bimp\b|load_(?:source|module)"
    ),
    "test_dynamic_sql_site_ratchet_s144p324.py": r"(?i)execute|sql",
    "test_env_numeric_parse_ratchet_s144p366.py": r"(?i)env",
    "test_environ_write_census_s144p339.py": r"(?i)env",
    "test_file_open_lifetime_census_s144p355.py": _OPENS,
    "test_get_event_loop_ratchet_s144p307.py": r"get_event_loop",
    "test_lock_acquire_release_census_s144p351.py": r"(?i)lock|acquire|release",
    "test_machine_state_mutator_census_s144p344.py": (
        # Stems, as that census would count the whole words in this file too.
        r"(?i)kill|terminate|_exit|send_signal|schtask|\bwmi|SetValue|"
        r"(?:Create|Delete|Save|Load)Key|DeleteValue|EnvironmentVariable|"
        r"\breg\b|\bset[x]|\bnets|powercf|icacl|takeow|bcdedi|"
        r"-(?:Process|Service|ScheduledTask|ExecutionPolicy|MpPreference|"
        r"NetFirewallRule|NetAdapter|ItemProperty)"
    ),
    "test_messages_create_timeout_ratchet_s144p1138.py": (
        r"messages|tracked_anthropic|with_options"
    ),
    "test_network_call_timeout_ratchet_s144p301.py": (
        r"urlopen|create_connection|HTTPS?Connection|requests|httpx|(?i:session)"
    ),
    "test_os_open_fd_lifetime_census_s144p350.py": _OPENS,
    "test_path_text_io_encoding_census_s144p372.py": r"read_text|write_text",
    "test_popen_lifecycle_census_s144p347.py": (
        r"Popen|communicate|terminate|\.wait\(|\.kill\("
    ),
    "test_process_global_mutator_census_s144p338.py": (
        r"chdir|umask|putenv|unsetenv|add_dll|signal|setitimer|atexit|"
        r"setdefaulttimeout|setrecursion|setswitch|settrace|setprofile|"
        r"audithook|stack_size|filterwarnings|simplefilter|disable\(|"
        r"captureWarnings|setLoggerClass|LogRecordFactory|setlocale|add_type|"
        r"faulthandler|\bgc\.|seed\(|set_event_loop|tracemalloc|sys\.std|"
        r"excepthook|unraisablehook|_https_context|socket\.|time\.sleep|"
        r"sys\.modules"
    ),
    "test_production_assert_census_s144p439.py": r"\bassert\b",
    "test_removed_stdlib_api_ratchet_s144p314.py": (
        r"utcnow|utcfromtimestamp|coroutine|event_loop_policy|EventLoopPolicy|"
        r"find_loader|get_loader|getdefaultlocale|getargspec|\bast\b|\bimp\b"
    ),
    "test_sleep_under_lock_census_s144p357.py": r"(?i)sleep",
    "test_socket_lifetime_census_s144p348.py": r"socket|create_connection",
    "test_source_line_cites_ratchet_s144p100.py": r"(?i)\.\w+:\d|\blines? \d",
    "test_sqlite_connection_lifetime_census_s144p345.py": (
        r"connect|sqlite|clos(?:e|ing)\(|open_ro|open_db|_conn\b"
    ),
    "test_stale_patch_target_ratchet_s144p309.py": _EVERY_EDIT,
    "test_stdlib_file_handler_tree_ratchet_s144p453.py": _HANDLERS,
    "test_subprocess_no_window_census_s144p334.py": _SPAWNS,
    "test_subprocess_text_encoding_census_s144p374.py": _SPAWNS,
    "test_subprocess_text_input_newline_census_s144p1059.py": _SPAWNS,
    "test_subprocess_timeout_ratchet_s144p302.py": _SPAWNS,
    "test_test_code_text_io_encoding_census_s144p434.py": r"read_text|write_text",
    "test_text_mode_writer_newline_tree_ratchet_s144p243.py": _WRITERS,
    "test_text_open_and_shellout_census_s144p433.py": (
        _WRITERS + r"|create_subprocess|popen|system\("
    ),
    "test_text_writer_lf_ratchet_rm481_s144p279.py": _WRITERS,
    "test_thread_daemon_census_s144p336.py": r"Thread|Timer|daemon",
    "test_thread_loop_survival_census_s144p359.py": _EVERY_EDIT,
    "test_thread_pool_census_s144p337.py": r"ThreadPool|max_workers|_POOL",
    "test_tls_noverify_census_s144p313.py": (
        r"CERT_NONE|unverified|check_hostname|\bssl\b"
    ),
    "test_timing_bounds_use_budget_u5.py": r"(?i)wait|timeout|elapsed|monotonic|perf_counter|time\(",
    "test_tracked_db_s144q525.py": r":memory:",
    "test_tracked_py_compile_warning_zero_ratchet_s144p331.py": _EVERY_EDIT,
    "test_tree_log_sink_lf_ratchet_s144p201.py": _HANDLERS + r"|open|newline",
    "test_tree_removal_census_s144p343.py": (
        r"rmtree|rmdir|removedirs|unlink|remove\("
    ),
    "test_tree_text_writer_lf_ratchet_s144p90.py": _WRITERS,
    "test_unbounded_blocking_wait_census_s144p437.py": (
        r"\b(?:get|join|result|wait)\(\s*\)|communicate"
    ),
    "test_unclosed_open_read_ratchet_s144p594.py": r"open\(",
    "test_unreferenced_task_ratchet_s144p107.py": r"create_task|ensure_future",
    "test_unsafe_call_census_s144p316.py": (
        r"system|popen|pickle|marshal|shelve|yaml|\beval\b|\bexec\b|shell"
    ),
    "test_untracked_todo_marker_ratchet_s144p322.py": r"TODO|FIXME|HACK",
    "test_urlopen_response_lifetime_census_s144p349.py": r"urlopen|open_local",
    "test_variable_mode_open_census_s144p373.py": _WRITERS,
    "test_wallclock_wait_loop_census_s144p363.py": r"\btime\b|\bwhile\b",
    "test_wildcard_bind_census_s144p333.py": (
        r"(?i)0\.0\.0\.0|::|0:0|host|addr|bind|listen|serve|tcpsite|datagram|"
        r"\brun\(|(?<![\"'])(?:\"\s*\"|'\s*')(?![\"'])"  # an empty host is any
    ),
    "test_win32_handle_lifetime_census_s144p352.py": (
        r"OpenProcess|CreateFileW|CreateMutexW|CreateJobObject|Toolhelp32|"
        r"CloseHandle|_win_open|_win_create"
    ),
    "test_winreg_key_lifetime_census_s144p354.py": (
        r"winreg|OpenKey|CreateKey|ConnectRegistry|CloseKey"
    ),
    "test_xml_parser_import_census_s144p442.py": r"\bxml|lxml",
    "test_zero_reference_defs_census_s144p498.py": _EVERY_EDIT,
    # Files named after something else. A token is a part of the name looked for,
    # or spells it apart, where the whole name here would count as one more use.
    "test_adr005_adr006_claims_s144p967.py": (
        r"riotgames|urlopen|urllib\.request|requests\.|httpx|aiohttp"
    ),
    "test_adr012_adr013_claims_s144p976.py": r"precomputed_laning",
    "test_adr016_claims_s144p979.py": r"ReplayBuffer|vod_retent",
    "test_ascii_source_sweep.py": r"[^\x00-\x7f]|U\+[0-9A-F]{4}",
    "test_atomic_write_guard_rm258_rm261.py": r"replace|\.tmp\b|with_suffix|with_name",
    "test_burst_test_symbol_cites_s144d33.py": r"magic_burst",
    "test_ci_yml_line_cites_s144p1075.py": r"ci\.yml",
    "test_cite_by_symbol_doc_claims_s144p921.py": r"SHARED_SHA256|CHANNEL_PIN",
    "test_coach_settings_keys_s144p1240.py": (
        r"(?i)coach_settings|\bcfg\b|_num\(|_config_enabled|_load_obs_config|"
        r"locate_ffmpeg|disabled_coaches"
    ),
    "test_control_endpoint_membership_rm296c.py": r"lcu-cmd",
    "test_cost_health_watchdog_vision_lever_s144p58.py": (
        r"extract_vision|GameVisionReader|acquire_vision|vision_calls|VISION_RATE"
    ),
    "test_crit_chance_overrides_live_text_s144d383.py": r"\.86|\b86|8\.6",
    "test_dashboard_route_comment_cites_s144p986.py": r"routes_loop_contr",
    "test_docs_api_error_shapes_s144d66.py": r"RC_DASH_TOKEN",
    "test_docs_ds_arena_trinket_s134d11.py": (
        r"(?i:arena_trinket)|_filter_candidates|inject_ids|defensive_only"
    ),
    "test_docs_ds_calibration_pipeline_s134d12.py": r"log_ds_run|ds_calibrat",
    "test_ds_patch_fallback_resolver_s144q234.py": (
        r"""["']\d{1,3}\.\d{1,3}\.\d{1,3}["']"""
    ),
    "test_ds_live_route_gate.py": r"(?i)skip|require_live_engine",
    "test_engine_line_cites_closing_rm1053_s144d81.py": (
        r"\.py\W+(?:(?:around|near|at)\s+)?(?:lines?|ln|L)?\W*\d|"
        r"daemon_slayer\.\w+:\d"
    ),
    "test_engine_line_cites_repo_wide_s144d33.py": r"\.py:\d",
    "test_external_sources_example_keys_s144p1248.py": r"external_source",
    "test_frozen_file_list_contract.py": r"# arch:|frozen=yes",
    "test_gated_g237_lband_shadow.py": r"live-bench|live_benchmark_ban",
    "test_gated_g241_ocr_native.py": r"grab_nativ",
    "test_item_survival_registries_live_text_s144d368.py": r"omnivamp",
    "test_lane_worktrees_example_keys_s144p1254.py": r"lane_worktrees\.json",
    "test_laning_verdict_flip_retired.py": r"precomputed_laning",
    "test_live_first_cache_population_rm295c.py": r"\b_LOADED(?:_AT)?\b",
    "test_loop_config_notes_doc_claims_s144p927.py": r"config(?:\.dry)?\.json",
    "test_mode_provenance_notes_rm329.py": r"MODE_MAP_ID|maps id",
    "test_no_app_py_module_refs_s144p1206.py": (
        r"\bapp\.py|sr_aram_work|POLL_INTERVAL_S|BACKOFF_M"
    ),
    "test_no_hardcoded_home_path.py": r"(?i)users[\\/]",
    "test_pins_for_folder_listings_s144p1382.py": r"(?:glob|iterdir|listdir|scandir)\(",
    "test_pins_for_index_paths_s144p1382.py": (
        r"repo_files\(|tracked_relpaths\(|ls-files|rglob\(|os\.walk\("
    ),
    "test_prod_line_cites_gitignore_masterplan_s144p1063.py": (
        r"(?i)gitignore|master[-_ ]plan"
    ),
    "test_r70_symbol_cites_s144d33.py": r"magic_burst",
    "test_rm2118_unique_commit_tmpfile_and_delivery.py": r"inbox_deliver",
    "test_rune_procs_prose_live_text_s144d397.py": r"compute_rune_proc|8021",
    "test_skins_chromas_doc_claims_s144p937.py": (
        r"refresh_cdragon|selected_skin|chromas_f|skins_f"
    ),
    "test_target_state_caller_p1l4.py": r"compute_target_stats",
    "test_test_only_modules_baseline_s144p233.py": r"import|\.py\b",
    "test_tft_engine_guards.py": r"ENGINE_NAME|(?i:aug[u]r)",
    "test_tft_gt_source_order_parity_s144q28.py": r"\bGT_SOURCE",
    "test_tls_floor_rm752.py": r"SSLContext|server_context|client_context",
    "test_tls_policy_true_audit_s144t1769.py": (
        r"(?:min|max)imum_version|set_ciphers|PROTOCOL_(?:TLS|SSL)"
    ),
    "test_token_stays_on_loopback_s197.py": r"X-RC-Token|urlopen",
    "test_tracked_eof_newline_s144p326.py": _EVERY_EDIT,
    "test_wa9_runtime_state_root_s185c45a.py": (
        r"open|write_text|write_bytes|os\.replace|mkdir|sqlite3|FileHandler|"
        r"json\.dump|atomic_write|runtime_path"
    ),
    "test_wr_denominator_consistency.py": (  # a win-named numerator, then a slash
        r"resolved_w|(?is:(?<![a-z])(?:wins?|won|lw)(?![a-z]).*/)"
    ),
    "test_writer_inventory_cites_s144p49.py": r"coaching_data_loc",
}

# Test file -> what it looks for in the files it lists (READS), where it holds no
# count (tests/test_pins_for_whole_tree_guards_rm2277.py). Written as in _TREE_PINS: a
# name looked for whole is given in part here. None: the guard's own _DEAD and
# _DELETED names are what it looks for (_own_names).
# A guard for a deleted file reads this one as well and must not find the name: the \x is a letter of it.
_SOURCE_PINS: dict[str, str | None] = {
    "test_adr009_adr010_claims_s144p974.py": r"(?i)crafting roun[d]",
    "test_adr011_claims_s144p978.py": r"game_host",
    "test_adr014_laning_cites_by_symbol_s144d194.py": r"load_laning_scenarios",
    "test_anthropic_base_url_pin.py": r"\bAnthropic\b",
    "test_bare_py_ban.py": r"(?<![\w.-])py(?:\.exe)?[\"']?\s",
    "test_build_portable_bundle_pkg.py": (  # what starts at boot, and what is imported by name
        r"(?i)schtask|ScheduledTask|-At(?:Startup|LogOn)|CurrentVersion|LoginItem|"
        r"[\\/:(\"'](?:common\s?)?startu[p]\b|SpecialFolder|CSIDL_|FOLDERID_|Schedule\.Service|import_module"
    ),
    "test_ci_docs_guard_coverage.py": r"(?i)\.md\b",
    "test_ci_impact_selector.py": r"_repo_walk|ls-files",
    "test_cli_logging_print_conversion_s144p214.py": r"\b(?:file|end|flush|sep)=",
    "test_coach_trace_enemy_target_callers_s144p1213.py": r"record_enemy_targe[t]",
    "test_composition_advisor_dead_names_s144p1114.py": None,
    "test_concurrent_headless_contract_doc_claims_s144p959.py": r"MAX_CONCURRENT_SL",
    "test_core_game_window_move_s144r19.py": r"_game_windo",
    "test_cost_health_watchdog_purposes_baseline.py": r"purpose\s*=",
    "test_cost_tracker_vision_bucket_removed_s144p61.py": (
        r"(?i)vision_(?:rate|burs[t]|token|calls_per|dedupe)|_vb_"
    ),
    "test_css_split_family_rm726.py": r"header\.css",
    "test_cwd_relative_data_paths_s144q11.py": r"\bPath\(\s*r?[\"'][./\\]*data\b",
    "test_ddragon_archive_retention_rm489.py": r"meta_build/ddragon/\d",
    "test_dead_endpoint_cleanup_item186.py": None,
    "test_dead_function_base_coach_fetch_game_data_s144p1105.py": None,
    "test_dead_function_iter_vendored_json_s144p1104.py": None,
    "test_dead_method_register_thread_s144p1103.py": None,
    "test_dead_module_constants_s144p1101.py": None,
    "test_dead_property_total_seen_s144p1108.py": None,
    "test_dead_selfmonitor_supervisor_readers_s144p1113.py": None,
    "test_deleted_cooldown_watch_citations_s144d233.py": r"cooldown_watch",
    "test_desktop_e2e_rails.py": r"pywinauto|\bmss\b",
    "test_distribution_gate_rm2164.py": (
        r"r_cooldown_[s]|r_read[y]|ult-(?:pil[l]|va[l])|(?i:distribution)"
    ),
    "test_docstring_self_usage_flags_s144p1191.py": r"add_argument|\bpython(?:\.exe)?\s",
    "test_ds_axis_consumer_docstrings_s144d638.py": (
        r"compute_(?:allyamp|antitank|cc_output|extendedduel|mobility|objdamage|scaling|sustain|"
        r"threatrange|waveclear|zonecontrol|mana_bounded_combo)|build_capability_gap|ally_flat_hp_grant"
    ),
    "test_ds_cc_reader_prose_s144d646.py": (
        r"compute_cc_pressure|get_conditional_entries|conditional_c(?:c|redit)_seconds|aram_tenacity_mult"
    ),
    "test_feature_policy_doc_claims_s144p923.py": r"policy_source_statu[s]|get_summary",
    "test_fleet_kit_v30.py": r"RUNS_CAP",
    "test_gated_g245_spawn_stream.py": r"_wave_timing",
    "test_headless_env.py": (
        r"(?i)claude(?:\.cmd|\.exe)?[\"']|claude_(?:cli|exe)|default_claude|anthropic_base"
    ),
    "test_hotkeys_true_audit_s144t1293.py": r"hotkeys",
    "test_interval_stamp_monotonic_s144p370.py": r"\btime\.time\b|\btime\(\)",
    "test_item_exclusions_meta_s144p1173.py": r"is_redundant",
    "test_jade_alias_wording_guard.py": r"Jade_",
    "test_lift_doc_paths_live_files_rm1115_s144d80.py": r"COMPETITOR_LIFT",
    "test_local_paths_template_retired_s144p1253.py": r"local_paths|bridge_(?:shared|remote)",
    "test_loop_director_prompt_cites_s144p46.py": r"director_prompt",
    "test_loopback_only_listeners_s185c35.py": (
        r"(?i)Server\(|bind|listen|--host|[\"']::[\"']|0\.0\.0\.0"
    ),
    "test_lua_text_one_definition_s144q06.py": r"strip_lua|long_bracket|is_primary_rec",
    "test_mc_headless_control_plane.py": r"web[/\\]+m[c]|\bmc\.(?:js|css)|arm_confir[m]",
    "test_module_stamp_monotonic_s144p371.py": r"\btime\.time\b|\btime\(\)",
    "test_mojibake_hygiene.py": r"[^\x00-\x7f]",
    "test_no_bot_push_or_ui_merge.py": (
        r"(?i)pr[\"',\s]+merge|/merge\b|PullRequestAutoMerge|user\.(?:name|email)|"
        r"GIT_(?:AUTHOR|COMMITTER)_|\bgit\b.*\b(?:push|commit)\b|contents\s*:|uses:"
    ),
    "test_obs_cv_minimap_plan_doc_claims_s144p946.py": (
        r"vision_template_match|SetCurrentProgramScene|SaveReplayBuffer|request_response"
    ),
    "test_onhit_dps_symbol_cites_s144d30.py": r"onhit_dps\.py",
    "test_operator_identity_example_keys_s144p1250.py": r"operator_identity",
    "test_operator_notify.py": r"\b_toast\b",
    "test_orphan_ops_legacy_bat_chain_rm721.py": r"launch_new_syste[m]|autostart_on_logi[n]",
    "test_orphan_ops_loop_spawn_lane\x73_rm721.py": r"spawn_lane[s]",
    "test_orphan_ops_rc_bootstra\x70_rm721.py": r"rc_bootstra[p]",
    "test_orphan_scripts_extract_css_panel\x73_s144.py": r"extract_css_panel[s]",
    "test_orphan_scripts_parse_external_aren\x61_s144.py": r"parse_external_aren[a]",
    "test_orphan_tools_extract_panels_s144.py": r"extract_panel[s]",
    "test_orphan_tools_legion_agent_boo\x74_s144.py": r"legion_agent_boo[t]|/agent\b",
    "test_performance_tracker_dead_rating_loaders_s144p1099.py": None,
    "test_pins_for_test_file_guards_s203.py": r"(?:repo_files|tracked_relpaths|os\.walk|glob)\(|ls-files",
    "test_pins_for_whole_tree_guards_rm2277.py": r"(?:repo_files|tracked_relpaths)\(|ls-files",
    "test_poller_lane8_cycle14.py": r"8e8f13",
    "test_postgame_tft_capture_rm616.py": r"lol-gameflow|eog-stats",
    # Its needle is a byte, but a new file is what it was written for.
    "test_py_source_ascii_rm300.py": _EVERY_EDIT,
    "test_rank_tier_source_example_keys_s144p1249.py": r"rank_tier_source",
    "test_rc2_p73_quarantine.py": (
        r"hotfix_(?:sr_adc|arena_mage)|migrate_(?:abilities_units|carry_summoners)|"
        r"champion_loadout_(?:handcurate|backfill)"
    ),
    "test_rc_lcu_pool_default_prose_guard_rm358.py": r"RC_LCU_POO",
    "test_rename_sweep_doc_claims_s144p954.py": r"(?i)riot.{0,3}commander",
    "test_replay_frame_analysis_spec_doc_claims_s144p941.py": r"zstd|zstandard",
    "test_replay_roster_example_keys_s144p1252.py": r"replay_roster",
    "test_replay_t4_frame_cv_doc_claims_s144p942.py": r"healthBa[r]|outlineSelec[t]",
    "test_requirements_lock_utf8_rm273.py": r"[\x00\ufffd]",  # UTF-16 read as UTF-8
    "test_return_annotation_literal_kind_s144p1078.py": (
        r"->\s*(?:None|int|str|bool|float|bytes|dict|list|tuple|set|Path)\s*:"
    ),
    "test_return_annotation_matches_returns_s144p1077.py": (
        r"->\s*(?:None|int|str|bool|float|bytes|dict|list|tuple|set|Path)\s*:"
    ),
    "test_riot_api_cache_eviction.py": r"evict_to_ca[p]|EVICT_CONFIRM_TOKE[N]",
    "test_rm292b_pbe_coach_retired.py": r"tft_pbe_(?:coach|engine)",
    "test_rm364_prompt_sanitizer_population.py": r"messages\.create|get_coaching",
    "test_rm413_wal_pragma_result_checked.py": r"(?i)journal",
    "test_rm_id_registry_users_s144p1218.py": r"rm_id_regist",
    "test_root_ignored_md_cite_s144p1131.py": r"\.md\b",
    "test_scheduled_task_docstring_commands.py": r"(?i)/TN\b|-TaskName",
    "test_smart_quote_hygiene.py": r"[^\x00-\x7f]",
    "test_stale_prose_claims_s144p227.py": r"provider_cascad|pro_match_ind",
    "test_suite_does_not_write_live_tree.py": r"SHADOW_PATH",
    "test_supervisor_cross_machine_retired_d026_s182.py": r"smb_credential_pres|SMB_TARG",
    "test_text_line_endings.py": _EVERY_EDIT,  # a CR at a line end is gone once the text is read
    "test_text_mode_subprocess_stdin_lf_s144p1076.py": r"\binput\s*=",
    "test_tft_cv_live_gate_doc_s144p1201.py": r"LIVE_SHOW_ACCURACY",
    "test_tft_engine_compare_unwired_s144p1219.py": (
        r"tft\.engine|\.compare\b|(?s:import\W.{0,200}\bcompare\b)"
    ),
    "test_tft_local_player_reconcile_s135.py": r"isInteractabl[e]",
    "test_tft_ocr_fields_dead_read_fields_s144p1100.py": r"read_field|ocr_fields import \*",
    "test_tracked_merge_leftovers_s144p325.py": r"(?m)^(?:<{7}|={7}|>{7})",
    "test_ttl_cache_monotonic_s144p368.py": r"\btime\.time\b|\btime\(\)",
}

_DS_PATCH = r"data/daemon_slayer/[^/]+/"
_DDRAGON_PATCH = r"data/meta_build/ddragon/[^/]+/"
# Test file -> the whole path of a file whose arrival or departure moves the
# listing it reads (tests/test_pins_for_folder_listings_s144p1382.py). Letter case
# and a name that is the suffix alone are handled as in _PATH_PINS below.
_FOLDER_PINS: dict[str, str] = {
    "test_adr017_adr018_claims_s144p980.py": r"\.githooks/[^/]+|tft/engine/[^/]*\.py",
    "test_adr_index_matches_adrs_s144p917.py": r"docs/adr/ADR-[^/]*\.md",
    "test_burst_off_axis_live_text_s144d382.py": _DS_PATCH + r"champions\.json",
    "test_champion_ally_reach_live_text_s144d381.py": (
        _DS_PATCH + r"champion_abilities\.json"
    ),
    "test_champion_profiles_schema_s144p1156.py": r"data/champion_profiles/[^/]*\.json",
    "test_dashboard_css_panel_imports_parity.py": r"web/css/panels/[^/]*\.css",
    "test_docs_ds_sidecar_consumers_s144d631.py": (
        r"agents/daemon_slayer/[^/]*\.py|data/daemon_slayer/[^/]+/cdragon_ability_ratios\.json"
    ),
    "test_docs_ds_module_coverage_s144d71.py": r"agents/daemon_slayer/[^/]*\.py",
    "test_ds_32xxxx_map11_label_tests_s144d338.py": (  # two files it must find
        r"agents/daemon_slayer/tests/test_fimbulwinter_shield_r129\.py|"
        r"tests/test_build_order_map_legality\.py"
    ),
    "test_ds_feed_index.py": r"data/daemon_slayer/\d+\.\d+\.\d+/.+",  # names the folders too
    "test_engine_line_cites_closing_rm1053_s144d81.py": (
        r"agents/daemon_slayer/[^/]*\.py"
    ),
    "test_enemy_runes_grievous_wounds_s144d403.py": _DDRAGON_PATCH + r"item\.json",
    "test_guard_data_split_rc2.py": r"tests/guard_data/.+",
    "test_headless_prompts_no_disabled_plugins.py": r"tools/[^/]*headless[^/]*\.md",
    "test_item_proc_hp_registries_live_text_s144d374.py": (
        _DS_PATCH + r"items_meraki\.json"
    ),
    "test_item_resist_ally_grant_live_text_s144d378.py": (
        _DS_PATCH + r"items_meraki\.json"
    ),
    "test_lane_progress_v7.py": r"ops/fleet_kit/[^/]+",
    "test_lane_widget_script_covers_the_dir.py": r"lane-widget/test/[^/]*\.test\.js",
    "test_loop_director_prompt_rules.py": r"ops/loop/config[^/]*\.json",
    "test_loop_module_root_resolution.py": r"ops/loop/[^/]*\.py",
    "test_no_bot_push_or_ui_merge.py": r"\.github/workflows/[^/]*\.ya?ml",
    "test_patch_16_23_1_rm2126.py": _DDRAGON_PATCH + r".+",
    "test_patch_16_24_1_s186.py": _DDRAGON_PATCH + r".+",
    "test_rc_shell_test_script_covers_the_dir_rm212.py": (
        r"rc-shell/test/[^/]*\.test\.js"
    ),
    "test_rm835_dashboard_reply_scrub.py": r"agents/_?supervisor[^/]*\.py",
    "test_routes_ban_suggestions_true_audit.py": r"data/icons/champions/[^/]+",
    "test_routes_ds_matchup_profile_mode_s144q60.py": r"web/js/panels/[^/]*\.js",
    "test_rune_hsp_resist_shield_live_text_s144d386.py": (
        _DDRAGON_PATCH + r"runesReforged\.json"
    ),
    "test_security_policy_claims_s144p910.py": r"\.github/ci/requirements-[^/]*\.txt",
    "test_shadow_jsonl_shared_reader_s144p1308.py": r"tools/[^/]*_shadow_report\.py",
    "test_shadow_logs_share_one_append_s144p1380.py": r"core/[^/]*_shadow\.py",
    "test_skill_probe_recipes.py": r"tools/[^/]*\.md",
    "test_summoners_live_text_s144d405.py": _DDRAGON_PATCH + r"summoner\.json",
    "test_tests_readme_wave_map_rm722.py": r"tests/test_p2w[^/]*\.py",
    "test_tft_rounds_store.py": r"tft/rounds/[^/]*\.py",
    "test_ws3_ws4_shadow_test_leak_rm872.py": r"data/champion_profiles/[^/]*\.json",
}

# The test trees small enough to lose their last file, and one test module.
_SMALL_TEST_TREE = (
    r"(?:agents/agent3_testing/suite|tools/tests|oss/win32_atomic_io/tests)/"
)
_TEST_MODULE = r"(?:.+/)?(?:test_[^/]*|[^/]*_test)\.py"
# A test module outside the trees both tests of the trees already know.
_NEW_TEST_TREE = (
    # "Tests/" is a tree of its own where letter case counts.
    r"(?!(?-i:(?:tests|agents/daemon_slayer/tests)/|" + _SMALL_TEST_TREE + "))"
    + _TEST_MODULE
)
# A page in any folder of docs/: the dated ones have to keep a page each.
_DOCS_FOLDER_PAGE = r"docs/.+/[^/]*\.md"
# Test file -> the whole paths, anywhere in the tree, of the files whose arrival
# or departure can turn it red (tests/test_pins_for_index_paths_s144p1382.py).
# Letter case is ignored, as a file name match does on Windows. A name can be the
# suffix alone (".orig"), so a suffix is written after ".*" and not after ".+".
_PATH_PINS: dict[str, tuple[str, ...]] = {
    "test_adr003_adr004_claims_s144p970.py": (r"tools/bridge_watcher.*",),
    "test_adr012_adr013_claims_s144p976.py": (  # the deleted families
        r"core/(?:bridge|lessons_).*",
        r"tools/(?:bridge|lessons)_.*",
        r"dashboard/(?:routes_bridge|(?:routes_health_peer|routes_lessons|_bridge_log)\.py).*",
        r"docs/BRIDGE\.md|ops/RC-BridgeWatcher\.xml",
        r"data/daemon_slayer/laning_scenarios/[^/]+/[^/]+\.json",  # one must stay
    ),
    "test_agents_doc_claims_s144p922.py": (r"agents/agent\d_\w+/.+",),
    "test_artifact_patch_marker_guard.py": (_DS_PATCH + r"[^/]*\.json",),
    "test_asset_fileset_y11.py": (  # outside the two folders that are served
        # "web/CSS/" is not a served folder, so their names keep their letter case.
        r"web/(?!(?-i:css/.*\.css|js/.*\.js)$).*\.(?:css|js)",
    ),
    "test_ci_collects_orphan_suite_trees.py": (
        _NEW_TEST_TREE,
        _SMALL_TEST_TREE + _TEST_MODULE,  # each has to keep one
    ),
    "test_ci_watchdog_plan_doc_claims_s144p925.py": (r"tests/test_ci_watchdog\w*\.py",),
    "test_codeql_config_pinned_s144p900.py": (
        r"docs/_archive/.+\.(?:pyw?|pyi|jsx?|tsx?|[mc][jt]s)",
        r".+\.(?:pyw|pyi|jsx|tsx|[mc]ts)",  # no push glob covers these
    ),
    "test_ddragon_archive_retention_rm489.py": (_DDRAGON_PATCH + r".+",),
    "test_dependabot_config_covers_every_manifest_s144p897.py": (
        r"(?:.+/)?(?:requirements[^/]*\.(?:in|txt)|pyproject\.toml|package\.json)",
    ),
    "test_docs_ds_coach_dispatch_s144d03.py": (r"Share/.+",),
    "test_docs_subdir_md_script_cites_s144p292.py": (_DOCS_FOLDER_PAGE,),
    "test_empty_test_packages_rm722.py": (  # a package left with no test
        r"(?:agents/daemon_slayer/)?tests/.+/[^/]+",
    ),
    "test_fleet_kit_v15.py": (r"(?:.+/)?fleet_suite_gate\.py",),
    "test_gitattributes_prose_claims_s144p918.py": (
        r".*\.(?:bat|cmd)",
        r"data/meta_build/.*\.html",
    ),
    "test_loop_config_notes_relocated.py": (r"ops/loop/config[^/]*\.json",),
    "test_md_relative_link_targets_s144p294.py": (_DOCS_FOLDER_PAGE,),
    "test_notice_asset_dirs_rm2231.py": (r".*\.(?:png|jpe?g|webp|gif|bmp)",),
    "test_notice_prose_claims_s144p920.py": (
        r"ops/audit/lolmath_ds_sweep/.+",
        r".*_augment_stats\.json",
        r"data/tft/.+",
    ),
    "test_rm713_a_remainder_archive.py": (
        r"docs/_archive/[^/]*\.bat",
        r"tools/.*GATE_PROBE.*",
    ),
    "test_run_packaged_smoke_launcher_pkg6.py": (  # "build" apart: it is a module name too
        r"(?:.+/)?(?:dist|buil[d])/.+",
    ),
    "test_skip_condition_hygiene.py": (
        _NEW_TEST_TREE,
        _SMALL_TEST_TREE + r".*\.py",  # each has to keep one
    ),
    "test_tft_icon_cache.py": (
        r"data/tft/.+",
        r"tft/.*\.(?:png|jpe?g|gif|webp|bmp|tex|dds)",
    ),
    "test_tft_setdata_runtime_cache_s182.py": (
        r"data/tft/.+",
        r"data/meta/(?:.+/)?tft_set19_[^/]*\.json",
    ),
    "test_tracked_merge_leftovers_s144p325.py": (
        r".*(?:\.(?:orig|rej|bak|swp|swo)|~)",
        r"(?:.+/)?(?:\.DS_Store|Thumbs\.db|desktop\.ini)",
    ),
    "test_web_ascii_sweep.py": (r"web/.*\.(?:js|css|html)",),  # each needs a row
    # One over MAX_TRACKED_PATH_CHARS: the tests of this table hold it to that name.
    "test_tracked_path_length_rm422.py": (r"(?s:.{130,})",),
}


# A call that lists the .py files of a tree or a folder.
_PY_LISTING = re.compile(
    r"""repo_files\(|tracked_relpaths\(|["']ls-files["']|os\.walk\(|glob\(\s*["'](?:\*\*/)?(?:test_)?\*\.py""",
)
_TEST_FOLDERS = frozenset({"tests", "agents/daemon_slayer/tests"})
# Strings only a guard on test code compares with.
_TEST_WORDS = frozenset({
    "test_", "_test.py", "test_*.py", "xfail", "parametrize", "importorskip",
})


def _starts_in_tests(call: ast.Call) -> bool:
    """Say whether ``call`` lists files from a test folder (``TESTS.glob(...)``)."""
    name = getattr(call.func, "attr", getattr(call.func, "id", ""))
    if name not in {"glob", "rglob", "walk", "repo_files", "iter_repo_files"}:
        return False
    parts = list(ast.walk(call))
    return any(isinstance(part, ast.Name) and "TESTS" in part.id for part in parts) or any(
        isinstance(part, ast.Constant) and part.value in _TEST_FOLDERS for part in parts
    )


def _keeps_tests(node: ast.comprehension) -> bool:
    """Say whether a comprehension keeps the paths under ``tests/`` and drops the rest."""
    kept = [
        part for test in node.ifs
        for part in (test.values if isinstance(test, ast.BoolOp) else [test])
    ]
    return any(
        isinstance(part, ast.Call) and getattr(part.func, "attr", "") == "startswith"
        and any(isinstance(arg, ast.Constant) and arg.value == "tests/" for arg in part.args)
        for part in kept
    )


def scans_tests(text: str) -> bool:
    """Say whether a guard with source ``text`` judges every test file."""
    if not _PY_LISTING.search(text):
        return False
    return any(
        (isinstance(node, ast.Constant) and node.value in _TEST_WORDS)
        or (isinstance(node, ast.Attribute) and node.attr == "Assert")
        or (isinstance(node, ast.Call) and _starts_in_tests(node))
        or (isinstance(node, ast.comprehension) and _keeps_tests(node))
        for node in ast.walk(ast.parse(text))
    )


def is_test_module(rel: str) -> bool:
    """Say whether ``rel`` is a Python file under one of the pin roots."""
    return rel.endswith(".py") and rel.startswith(tuple(f"{sub}/" for sub in PIN_ROOTS))


def test_scans(root: Path) -> list[Path]:
    """List the guards that judge every test file, sorted."""
    # A census, a ratchet or a file with a _TREE_PINS row is left to its own rule.
    return sorted(
        path for sub in PIN_ROOTS for path in (root / sub).glob("test_*.py")
        if path.name not in _TREE_PINS
        and not any(token in path.stem for token in _PIN_TOKENS)
        and scans_tests(_read(path))
    )


def _test_guards(paths: Sequence[str], root: Path) -> dict[Path, set[str]]:
    """Map each guard on every test file to why, when ``paths`` holds a test file."""
    touched = [rel for rel in paths if is_test_module(rel) and (root / rel).is_file()]
    if not touched:
        return {}
    return {path: {f"judges every test file, {touched[0]}"} for path in test_scans(root)}


def is_pin_file(path: Path) -> bool:
    """Say whether ``path`` is a ``test_*.py`` named census / ratchet or with a row."""
    if path.suffix != ".py" or not path.name.startswith("test_"):
        return False
    if any(path.name in table for table in (_TREE_PINS, _SOURCE_PINS, _FOLDER_PINS, _PATH_PINS)):
        return True
    return any(token in path.stem for token in _PIN_TOKENS)


def pin_files(root: Path) -> list[Path]:
    """List the census / ratchet test files under the pin roots, sorted."""
    found: list[Path] = []
    for sub in PIN_ROOTS:
        base = root / sub
        if base.is_dir():
            found.extend(p for p in base.glob("test_*.py") if is_pin_file(p))
    return sorted(found)


def _read(path: Path) -> str:
    """Read a file as UTF-8, replacing undecodable bytes."""
    return path.read_text(encoding="utf-8", errors="replace")


def named_pins(rel: str, files: Iterable[Path]) -> list[Path]:
    """Return the files carrying ``rel`` as a whole quoted literal."""
    pattern = re.compile(r"""(["'])""" + re.escape(rel) + r"\1")
    return [path for path in files if pattern.search(_read(path))]


def store_readers(root: Path) -> dict[str, list[Path]]:
    """Map each data folder under ``tests/guard_data/`` to the test files that load it."""
    base = root / STORE_ROOT
    folders = sorted(d.name for d in base.iterdir() if (d / "__init__.py").is_file()) if base.is_dir() else []
    readers: dict[str, list[Path]] = {name: [] for name in folders}
    if not folders:
        return readers
    for path in sorted(p for sub in PIN_ROOTS for p in (root / sub).glob("test_*.py")):
        text = _read(path)
        if "guard_data" not in text:
            continue
        loaded: set[str] = set()
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Import):
                loaded.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                loaded.update({node.module or "", *(f"{node.module}.{a.name}" for a in node.names)})
        for name in folders:
            if f"{STORE_ROOT.replace('/', '.')}.{name}" in loaded:
                readers[name].append(path)
    return readers


def store_pins(rel: str, root: Path, readers: dict[str, list[Path]]) -> dict[Path, str]:
    """Map each file that loads a data folder with ``rel`` in it to that folder."""
    # A row is a quoted literal in a .py file, and the end of a line in a .txt file.
    row = re.compile(r"""(["'])""" + re.escape(rel) + r"\1|^(?!#).*\s" + re.escape(rel) + "$", re.MULTILINE)
    picked: dict[Path, str] = {}
    for name, files in readers.items():
        folder = f"{STORE_ROOT}/{name}"
        if rel.startswith(f"{folder}/") or any(
            row.search(_read(data)) for data in sorted((root / folder).iterdir())
            if data.is_file() and data.name != "__init__.py"  # the loader names areas, not rows
        ):
            picked.update(dict.fromkeys(files, folder))
    return picked


def rule_pins(codes: set[str], files: Iterable[Path]) -> dict[Path, set[str]]:
    """Map each file pinning one of ``codes`` (module docstring, RULE) to them."""
    picked: dict[Path, set[str]] = {}
    if not codes:
        return picked
    alternation = "|".join(sorted(map(re.escape, codes)))
    quoted = re.compile(r"""(["'])(""" + alternation + r")\1")
    for path in files:
        hits = {code for code in codes if code.lower() in path.stem.split("_")}
        text = _read(path)
        hits.update(match.group(2) for match in quoted.finditer(text))
        for match in _JOINED_CODES.finditer(text):
            hits.update(codes.intersection(re.split(r"\s*,\s*", match.group(2))))
        families = {match.group(2) for match in _FAMILY.finditer(text)}
        hits.update(code for code in codes if code.rstrip(string.digits) in families)
        if hits:
            picked[path] = hits
    return picked


def rule_counts(text: str, rel: str) -> Counter[str]:
    """Count ruff findings per code for ``text`` read as the file ``rel``."""
    if not text:
        return Counter()
    counts: Counter[str] = Counter()
    for rules in _RULE_PASSES:
        argv = [sys.executable, "-m", "ruff", *_RUFF_ARGS, "--select", rules,
                "--stdin-filename", rel, "-"]
        rows = json.loads(_run(argv, Path.cwd(), text) or "[]")
        counts.update(row["code"] for row in rows if row.get("code"))
    return counts


def rule_delta(base_text: str, head_text: str, rel: str) -> set[str]:
    """Return the ruff codes whose count differs between the two texts."""
    before, after = rule_counts(base_text, rel), rule_counts(head_text, rel)
    moved = before.keys() | after.keys()
    return {code for code in moved if before[code] != after[code]}


def _touched_spans(text: str, changed: set[int]) -> set[int]:
    """Widen ``changed`` (1-based lines of ``text``) to the definitions around it."""
    # A statement or function is taken whole, a class only when its header
    # changed, and a text that does not parse is taken whole.
    if not changed:
        return set()
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return set(range(1, len(text.split("\n")) + 1))
    lines = set(changed)
    for node in ast.walk(tree):
        if not isinstance(node, ast.stmt):
            continue
        decorators = getattr(node, "decorator_list", [])
        start = min([node.lineno, *(d.lineno for d in decorators)])
        whole = range(start, (node.end_lineno or start) + 1)
        is_class = isinstance(node, ast.ClassDef)
        seen = range(start, node.body[0].lineno) if is_class else whole
        if not changed.isdisjoint(seen):
            lines.update(whole)
    return lines


def changed_source(base_text: str, head_text: str) -> str:
    """Return the definitions and statements that differ, from both texts."""
    base, head = base_text.split("\n"), head_text.split("\n")
    old: set[int] = set()
    new: set[int] = set()
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, base, head).get_opcodes():
        if tag != "equal":
            old.update(range(i1 + 1, i2 + 1))
            new.update(range(j1 + 1, j2 + 1))
    picked = [base[n - 1] for n in sorted(_touched_spans(base_text, old))]
    picked += [head[n - 1] for n in sorted(_touched_spans(head_text, new))]
    # A change to empty lines only (a blank line at the end) is a change too.
    return "\n".join(picked) + "\n" if picked else ""


def changed_lines(base_text: str, head_text: str) -> str:
    """Return the lines of a file that is not Python and that only one of the texts holds."""
    base, head = Counter(base_text.split("\n")), Counter(head_text.split("\n"))
    return "\n".join([*(base - head), *(head - base)])


def tree_pins(source: str, files: Iterable[Path]) -> list[Path]:
    """Return the files that count, over the whole tree, something in ``source``."""
    if not source:
        return []
    return [
        path for path in files
        if path.name in _TREE_PINS and re.search(_TREE_PINS[path.name], source)
    ]


def _own_names(text: str) -> list[str]:
    """Return the names a guard with source ``text`` holds in a _DEAD or _DELETED value."""
    names: set[str] = set()
    for node in ast.parse(text).body:
        if not isinstance(node, (ast.Assign, ast.AnnAssign)) or node.value is None:
            continue
        target = node.targets[0] if isinstance(node, ast.Assign) else node.target
        name = getattr(target, "id", "")
        if "DEAD" in name or "DELETED" in name:
            held = [node.value]
        elif name == "_CASES" and isinstance(node.value, ast.Dict):  # {module: (gone, kept)}
            held = [value.elts[0] for value in node.value.values if isinstance(value, ast.Tuple)]
        else:
            continue
        names.update(part.value for value in held for part in ast.walk(value)
                     if isinstance(part, ast.Constant) and isinstance(part.value, str) and part.value)
    return sorted(names)


# Test file -> what it reads through git or node, which the hook on ``open`` cannot see. Written as "lists" in READS;
# "" is a folder that holds every other, or a file with no type.
_READ_UNSEEN = {
    # The other text types are in the working-tree guard, test_text_line_endings.py.
    "test_tracked_blobs_lf_only_s144p899.py": {
        kind: [""] for kind in ("", ".ahk", ".bat", ".cmd", ".jsonl", ".log", ".vbs", ".wikitext")
    },
    "test_web_js_esm_parse.py": {".js": ["web/js"]},
}


def _looks_for(path: Path, source: str) -> bool:
    """Say whether ``source`` holds what the guard at ``path`` looks for."""
    tokens = _SOURCE_PINS.get(path.name, _EVERY_EDIT)
    if tokens is None:
        tokens = rf"(?<!\w)(?:{'|'.join(map(re.escape, _own_names(_read(path))))})(?!\w)"
    return bool(source) and re.search(tokens, source) is not None


def listed(lists: dict[str, list[str]], rel: str) -> bool:
    """Say whether ``rel`` is of a type and in a folder that ``lists`` holds."""
    return any(
        not top or ("/" not in rel if top == "." else rel.startswith(f"{top}/"))
        for top in lists.get(Path(rel).suffix, ())
    )


def guard_reads(root: Path) -> dict[Path, dict]:
    """Map each guard that lists files to what it opened when it was run."""
    store = root / READS
    held = json.loads(_read(store)) if store.is_file() else {}
    reads = {root / name: row for name, row in held.items() if (root / name).is_file()}
    # A row says that a guard looks through .py files. If the run saw it open none (git grep did it), or there was no
    # run yet, it is taken to read them all.
    for path in pin_files(root):
        row = reads.get(path, {"lists": {}, "opens": []})
        if path.name in _SOURCE_PINS and ".py" not in row["lists"]:
            reads[path] = {**row, "lists": {**row["lists"], ".py": [""]}}
    for path, row in reads.items():
        row["lists"] = _READ_UNSEEN.get(path.name, row["lists"])
    return reads


def source_pins(rel: str, source: str, reads: dict[Path, dict]) -> dict[Path, str]:
    """Map each guard that opens ``rel``, where ``source`` changed, to the start of its reason."""
    picked: dict[Path, str] = {}
    for path, row in reads.items():
        if rel in row["opens"]:
            picked[path] = "opens"
        elif listed(row["lists"], rel) and _looks_for(path, source):
            picked[path] = "lists files and looks for what changed in"
    return picked


def folder_pins(rel: str, files: Iterable[Path]) -> list[Path]:
    """Return the files that take the names in a folder ``rel`` sits in."""
    return [
        path for path in files
        if path.name in _FOLDER_PINS
        and re.fullmatch(_FOLDER_PINS[path.name], rel, re.IGNORECASE)
    ]


def path_pins(rel: str, files: Iterable[Path]) -> list[Path]:
    """Return the files that watch, over the whole tree, a path such as ``rel``."""
    return [
        path for path in files
        if any(re.fullmatch(row, rel, re.IGNORECASE)
               for row in _PATH_PINS.get(path.name, ()))
    ]


def _place_pins(rel: str, files: Sequence[Path]) -> list[tuple[Path, str]]:
    """Pair each file that watches the place of ``rel`` with the start of its reason."""
    listing = [(path, "lists the folder of") for path in folder_pins(rel, files)]
    return listing + [(path, "watches the path") for path in path_pins(rel, files)]


def _run(argv: list[str], cwd: Path, stdin: str | None = None) -> str:
    """Run ``argv`` in ``cwd`` with no console window and return its stdout.

    Raises:
        RuntimeError: the command exited non-zero.
        subprocess.TimeoutExpired: it ran past _RUN_TIMEOUT_S.

    """
    # Bytes both ways: text-mode input= would hand the child CRLF on Windows.
    proc = subprocess.run(
        argv, cwd=cwd, input=None if stdin is None else stdin.encode("utf-8"),
        capture_output=True, check=False, creationflags=_NO_WINDOW,
        timeout=_RUN_TIMEOUT_S,
    )
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", errors="replace").strip()[:300]
        msg = f"{Path(argv[0]).name} failed: rc {proc.returncode}: {detail}"
        raise RuntimeError(msg)
    return proc.stdout.decode("utf-8").replace("\r\n", "\n")


def _git(root: Path, *args: str) -> str:
    """Run git in ``root`` and return stdout."""
    return _run([_GIT, *args], root)


def merge_base(base: str, root: Path) -> str:
    """Return the merge base of ``base`` and HEAD."""
    return _git(root, "merge-base", base, "HEAD").strip()


def changed_paths(base: str, root: Path) -> list[str]:
    """List paths changed since the merge base with ``base``, untracked included."""
    ref = merge_base(base, root)
    # -z: without it git puts a name with a non-ASCII character in quotes.
    diff = _git(root, "diff", "--name-only", "--no-renames", "-z", ref)
    untracked = _git(root, "ls-files", "--others", "--exclude-standard", "-z")
    return sorted({rel for rel in (diff + untracked).split("\0") if rel})


def _base_text(rel: str, ref: str, root: Path) -> str:
    """Return ``rel`` at ``ref``, or "" where it did not exist or is not text."""
    try:
        return _git(root, "show", f"{ref}:{rel}")
    except (RuntimeError, UnicodeDecodeError):
        return ""


def _came_or_went(rel: str, ref: str, root: Path) -> bool:
    """Say whether ``rel`` is at ``ref`` or on disk, but not both."""
    at_ref = bool(_git(root, "ls-tree", "--name-only", ref, "--", rel))
    return at_ref != (root / rel).is_file()


def _text_pins(
    rel: str, ref: str, root: Path, files: Sequence[Path], reads: dict[Path, dict],
) -> list[tuple[Path, str]]:
    """Pair each file that the text changed in ``rel`` can turn red with why."""
    head = root / rel
    base_text = _base_text(rel, ref, root)
    head_text = _read(head) if head.is_file() else ""
    is_py = rel.endswith(".py")
    source = changed_source(base_text, head_text) if is_py else changed_lines(base_text, head_text)
    pairs = [(path, f"{reason} {rel}") for path, reason in source_pins(rel, source, reads).items()]
    if not is_py:
        return pairs
    pairs += [(path, f"counts over the tree, {rel}") for path in tree_pins(source, files)]
    codes = rule_delta(base_text, head_text, rel) if head_text else set()
    pairs += [(path, f"rule {code} moved in {rel}") for path, hits in rule_pins(codes, files).items() for code in hits]
    return pairs


def select(
    paths: Sequence[str], *, root: Path, base: str, rules: bool = True,
) -> dict[str, list[str]]:
    """Map each census / ratchet test (repo-relative) to why it was picked."""
    files = pin_files(root)
    reasons = _test_guards(paths, root) if rules else {}
    ref = merge_base(base, root) if rules else base
    readers = store_readers(root)
    reads = guard_reads(root) if rules else {}
    for rel in paths:
        for path, folder in store_pins(rel, root, readers).items():
            reasons.setdefault(path, set()).add(f"loads {folder}, which holds {rel}")
        for path in named_pins(rel, files):
            reasons.setdefault(path, set()).add(f"named {rel}")
        if not rules:
            continue
        for path, reason in _place_pins(rel, files):
            if _came_or_went(rel, ref, root):
                reasons.setdefault(path, set()).add(f"{reason} {rel}")
        for path, reason in _text_pins(rel, ref, root, files, reads):
            reasons.setdefault(path, set()).add(reason)
    return {
        path.relative_to(root).as_posix(): sorted(why)
        for path, why in sorted(reasons.items())
    }


def main(argv: Sequence[str] | None = None) -> int:
    """Print the selected test files, one per line."""
    parser = argparse.ArgumentParser(
        description="Census / ratchet tests a change can turn red.",
    )
    parser.add_argument("paths", nargs="*", help="repo-relative paths")
    parser.add_argument("--base", default="main", help="merge-base ref (main)")
    parser.add_argument("--root", default=str(REPO_ROOT), help="repo root")
    parser.add_argument("--no-rules", action="store_true", help="named pins only")
    parser.add_argument("--why", action="store_true", help="append the reasons")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    paths = [p.replace("\\", "/") for p in args.paths]
    if not paths:
        paths = changed_paths(args.base, root)
        if not paths:
            sys.stderr.write(
                f"census_pins_for: no file differs from the merge base with {args.base}, so no"
                " guard was looked for. This does not mean that none is needed: for work already"
                " committed pass --base <the commit it started from>.\n")
    picked = select(paths, root=root, base=args.base, rules=not args.no_rules)
    # LF only, so `$(python tools/census_pins_for.py)` in Git Bash reads clean paths.
    if hasattr(sys.stdout, "reconfigure"):
        # A changed path can hold a letter the code page of a pipe lacks.
        sys.stdout.reconfigure(newline="\n", errors="backslashreplace")
    for rel, why in picked.items():
        line = f"{rel}  # {'; '.join(why)}" if args.why else rel
        sys.stdout.write(line + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
