"""RM-2277: census_pins_for also names a guard that lists files for itself and mentions no tests.

``tests/test_py_source_ascii_rm300.py`` reads every tracked .py file, so a new file can turn it red. The selector found
such guards by words that only test code has, and this one holds none of them. ``tests/guard_reads.json`` now says which
files each such guard opened when it was run (``tests/_guard_read_probe.py`` runs them), and a ``_SOURCE_PINS`` row says
what the guard looks for there. A guard with no row is named for any change in the folders it reads.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from tests import _guard_read_probe as probe
from tests import test_dead_endpoint_cleanup_item186 as endpoints
from tests import test_dead_module_constants_s144p1101 as constants
from tests._repo_walk import REPO_ROOT
from tools import census_pins_for as cpf

_ASCII = "test_py_source_ascii_rm300.py"
_ENDINGS = "test_text_line_endings.py"
_READS = json.loads((REPO_ROOT / cpf.READS).read_text(encoding="utf-8"))
_BY_NAME = {Path(name).name: row for name, row in _READS.items()}


def _picked(base: str, head: str, rel: str) -> set[str]:
    source = cpf.changed_source(base, head) if rel.endswith(".py") else cpf.changed_lines(base, head)
    return {path.name for path in cpf.source_pins(rel, source, cpf.guard_reads(REPO_ROOT))}


def _a_new_file(guard: str) -> str:
    """Return a new path that ``guard`` opens: a .py file if it opens one."""
    lists = _BY_NAME[guard]["lists"]
    kind = ".py" if ".py" in lists else min(lists, default=".py")
    return f"{lists.get(kind, ['tests'])[0]}/zz_sample{kind}".removeprefix("./")


# --- the measurement and the rows ----------------------------------------------------------------------------------


def test_every_guard_that_lists_files_was_measured() -> None:
    found = {path.relative_to(REPO_ROOT).as_posix() for path in probe.guards()}
    assert f"tests/{_ASCII}" in found
    assert found == set(_READS), (
        "commit the new guard, then run: python tests/_guard_read_probe.py <the guard>. Then give it a row in "
        "tools/census_pins_for.py _SOURCE_PINS saying what it looks for, unless any change in its folders can matter")
    assert {Path(name).name for name in found} >= set(cpf._SOURCE_PINS)
    assert len([row for row in _READS.values() if row["lists"]]) > 100, "the measurement saw no new files"


# Neither a file nor a folder of the product is opened: each reads a tree it made itself, or only tests.
_OPENS_NOTHING = {
    "test_cache_ddragon_assets_version_rm372.py", "test_citation_audit_spaced_paths.py",
    "test_dashboard_writers_true_audit_s144.py", "test_data_pipeline_icon_failures_s144p1390.py",
    "test_data_pipeline_lf_writes.py", "test_dated_test_name_rm722d_s156.py",
    "test_ds_cross_eval_probe_champion_true_audit_s144t519.py", "test_e_move_helpers.py",
    "test_fleet_test_guard_lane_driver_rm874.py", "test_game_data_fetch_true_audit_s144t1539.py",
    "test_gen_archmap_gitignored_file_s144d14.py", "test_install_dir_writes_c49.py", "test_lane_lock.py",
    "test_loop_control_idempotency.py", "test_md_guard_selector_bound_argv_s144q40b.py",
    "test_md_guard_selector_option_args_s144q41.py", "test_md_guard_selector_residue_s144q40.py",
    "test_repo_walk.py", "test_rerate_tft_names_s144r244.py", "test_rofl_dedupe_atomic_swap_rm258.py",
    "test_rofl_dedupe_true_audit_s144t833.py", "test_tft_rounds_location_s203c16b.py",
}


def test_a_guard_that_was_seen_to_open_nothing_is_a_known_one() -> None:
    """It may read through git or node, which the hook cannot see: then it needs a _READ_UNSEEN row."""
    silent = {name for name, row in _BY_NAME.items() if not row["lists"] and not row["opens"]}
    assert silent - set(cpf._READ_UNSEEN) == _OPENS_NOTHING
    assert silent >= set(cpf._READ_UNSEEN)


@pytest.mark.parametrize(("guard", "rel", "named"), [
    ("test_tracked_blobs_lf_only_s144p899.py", "ops/zz.cmd", True),
    ("test_tracked_blobs_lf_only_s144p899.py", ".githooks/pre-push", True),
    ("test_tracked_blobs_lf_only_s144p899.py", "core/zz.py", False),
    ("test_web_js_esm_parse.py", "web/js/panels/zz.js", True),
    ("test_web_js_esm_parse.py", "rc-shell/src/zz.js", False),
])
def test_a_guard_that_reads_through_another_program_is_named(guard: str, rel: str, named: bool) -> None:
    assert (guard in _picked("x = 1\n", "x = 2\n", rel)) is named


@pytest.mark.parametrize(("source", "seen"), [
    ("for p in repo_files(ROOT, ('*.py',)):\n    p.read_text()\n", True),
    ("for p in walk.iter_repo_files(ROOT):\n    p.read_bytes()\n", True),
    ("for p in repo_files():\n    p.read_text()\n", True),
    ("for p in repo_files(ROOT, patterns=PATTERNS):\n    p.read_text()\n", True),
    ("for r in tracked_relpaths():\n    open(r)\n", True),
    ("run(['git', 'ls-files', '-z'])\nopen(p)\n", True),
    ("run(['git', 'ls-files', '*.py'])\nopen(p)\n", True),
    ("run(['git', 'ls-files', *more])\nopen(p)\n", True),
    ("for p in walk.held():\n    p.read_text()\n", True),
    ("for p in (ROOT / 'core').rglob('*.py'):\n    p.read_text()\n", True),
    ("for p in ROOT.glob('**/*.py'):\n    p.read_text()\n", True),
    ("for top, dirs, names in os.walk(ROOT):\n    open(names[0])\n", True),
    ("for p in repo_files(ROOT, ('*.py',)):\n    print(p)\n", False),  # reads nothing
    ("for p in repo_files(ROOT, ('*.ps1',)):\n    p.read_text()\n", False),
    ("for p in repo_files(ROOT / 'core', ('*.py',)):\n    p.read_text()\n", False),
    ("run(['git', 'ls-files', 'web/js'])\nopen(p)\n", False),
    ("for p in tmp_path.rglob('*.py'):\n    p.read_text()\n", False),
    ("for n in ast.walk(tree):\n    open(n)\n", False),
    ("for p in ROOT.glob('*.py'):\n    p.read_text()\n", False),  # one folder: _FOLDER_PINS
])
def test_the_scan_reads_each_way_to_list_the_tree(source: str, seen: bool) -> None:
    assert probe.lists_files(source) is seen


def test_the_measurement_keeps_folders_and_the_files_it_was_told_about() -> None:
    tracked = ["core/a.py", "core/deep/b.py", "web/js/c.js", "docs/d.md", "README.md", "tests/test_e.py", "Core.bin"]
    assert probe.new_files(tracked) == [
        "core/deep/zz_probe_new.py", "core/zz_probe_new.py", "docs/zz_probe_new.md",
        "tests/test_zz_probe_new.py", "tests/zz_probe_new.py", "web/js/zz_probe_new.js", "zz_probe_new.md"]
    seen = {"core/zz_probe_new.py", "core/deep/zz_probe_new.py", "core/a.py", "zz_probe_new.md", "readme.md",
            "web/js/c.js", "tests/test_e.py", "core.bin", "pytest.ini", "not/tracked.py"}
    assert probe.compact(seen, {"pytest.ini"}, [*tracked, "pytest.ini"]) == {
        "lists": {".md": ["."], ".py": ["core"]}, "opens": ["Core.bin", "web/js/c.js"]}


# --- what a change picks ----------------------------------------------------------------------------------------------


def _repo(root: Path, guard: str, row: dict[str, object]) -> None:
    (root / "tests").mkdir()
    (root / "core").mkdir()
    (root / "tests" / guard).write_bytes((REPO_ROOT / "tests" / guard).read_bytes())
    (root / cpf.READS).write_text(json.dumps({f"tests/{guard}": row}), encoding="utf-8")
    (root / "core" / "told.txt").write_bytes(b"one\n")
    for args in (["init", "-q"], ["add", "."], ["commit", "-q", "-m", "base"]):
        subprocess.run(
            ["git", "-c", "core.hooksPath=", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
            cwd=root, check=True, capture_output=True, timeout=60,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )


def test_a_new_production_file_selects_the_guards_that_open_it(tmp_path: Path) -> None:
    guard = "test_ttl_cache_monotonic_s144p368.py"
    _repo(tmp_path, guard, {"lists": {".py": ["core"]}, "opens": ["core/told.txt"]})
    (tmp_path / "web").mkdir()
    for rel in ("core/new.py", "web/new.py"):
        (tmp_path / rel).write_bytes(b"import time\nC = {}\nC[1] = (time.time(), 2)\n")
    (tmp_path / "core" / "plain.py").write_bytes(b"X = 1\n")
    why = {f"tests/{guard}": ["lists files and looks for what changed in core/new.py"]}
    assert cpf.select(["core/new.py"], root=tmp_path, base="HEAD") == why
    assert cpf.select(["core/plain.py"], root=tmp_path, base="HEAD") == {}, "it holds nothing the guard looks for"
    assert cpf.select(["web/new.py"], root=tmp_path, base="HEAD") == {}, "the guard does not open that folder"
    assert cpf.select(["core/told.txt"], root=tmp_path, base="HEAD") == {f"tests/{guard}": ["opens core/told.txt"]}


def test_a_new_test_file_selects_the_ascii_guard(tmp_path: Path) -> None:
    _repo(tmp_path, _ASCII, {"lists": {".py": ["tests"]}, "opens": []})
    new = "tests/test_new_rm2277.py"
    (tmp_path / new).write_bytes(b"def test_one():\n    assert 1 + 1 == 2\n")
    picked = cpf.select([new], root=tmp_path, base="HEAD")
    assert picked == {f"tests/{_ASCII}": [f"lists files and looks for what changed in {new}"]}
    assert cpf.select(["README.md"], root=tmp_path, base="HEAD") == {}


def test_a_guard_with_a_row_and_no_measurement_is_taken_to_read_every_py_file(tmp_path: Path) -> None:
    _repo(tmp_path, _ASCII, {"lists": {}, "opens": []})
    (tmp_path / cpf.READS).unlink()
    (tmp_path / "core" / "new.py").write_bytes(b"X = 1\n")
    assert set(cpf.select(["core/new.py"], root=tmp_path, base="HEAD")) == {f"tests/{_ASCII}"}


@pytest.mark.parametrize(("rel", "most"), [
    ("core/zz_new.py", 2), ("core/deep/zz_new.py", 2), ("tests/zz_new.py", 2), ("dashboard/zz_new.py", 3),
    ("tools/zz_new.py", 4), ("agents/daemon_slayer/zz_new.py", 8), ("docs/zz_new.md", 4), ("data/zz_new.json", 3),
    ("web/js/zz_new.js", 20), ("web/css/zz_new.css", 17),
])
def test_a_plain_edit_names_few_guards(rel: str, most: int) -> None:
    """A guard with no row costs each edit in its folders its run time, so the number is held down."""
    assert _picked("", "", rel) == set()
    picked = _picked("x = 1\n", "x = 2\n", rel)
    assert _ENDINGS in picked
    assert len(picked) <= most, f"give the new one a _SOURCE_PINS row: {sorted(picked)}"
    if rel.endswith(".py"):
        assert _ASCII in picked


# "~" is taken out before use: with the whole text here the guard it is for would find it.
@pytest.mark.parametrize(("guard", "head"), [
    ("test_adr009_adr010_claims_s144p974.py", 'HINT = "craf~ting round"'),
    ("test_adr011_claims_s144p978.py", "from core.game_~host import GAME_HOST"),
    ("test_adr014_laning_cites_by_symbol_s144d194.py", "x = load_laning_~scenarios(1, 2)"),
    ("test_anthropic_base_url_pin.py", "import anthropic\nc = anthropic.Anth~ropic()"),
    ("test_bare_py_ban.py", 'subprocess.run("p~y -m pip")'),
    ("test_build_portable_bundle_pkg.py", 'run(["scht~asks", "/Run"])'),
    ("test_ci_docs_guard_coverage.py", 'PAGE = "docs/OPERATIONS.~md"'),
    ("test_ci_impact_selector.py", "from tests import _repo_~walk"),
    ("test_cli_logging_print_conversion_s144p214.py", 'logger.info("m", fi~le=out)'),
    ("test_coach_trace_enemy_target_callers_s144p1213.py", "coach_trace.record_enemy_~target(1)"),
    ("test_concurrent_headless_contract_doc_claims_s144p959.py", "MAX_CONCURRENT_~SLOTS = 3"),
    ("test_core_game_window_move_s144r19.py", "from vision_server import _game_~window"),
    ("test_cost_health_watchdog_purposes_baseline.py", 'track(purpo~se="zz_new")'),
    ("test_cost_tracker_vision_bucket_removed_s144p61.py", "t.acquire_vision_~token()"),
    ("test_css_split_family_rm726.py", 'P = ROOT / "header.~css"'),
    ("test_cwd_relative_data_paths_s144q11.py", 'from pathlib import Path\nP = Path("da~ta/x.json")'),
    ("test_ddragon_archive_retention_rm489.py", 'P = "data/meta_build/~ddragon/16.11.1/item.json"'),
    ("test_deleted_cooldown_~watch_citations_s144d233.py", "import cooldown_~watch"),
    ("test_desktop_e2e_rails.py", "import pywin~auto"),
    ("test_distribution_gate_rm2164.py", 'K = "r_cooldown~_s"'),
    ("test_docstring_self_usage_flags_s144p1191.py",
     '"""Run it.\n\npyth~on core/zz_sample.py --gone\n"""\nP.add_argument("--here")'),
    ("test_ds_axis_consumer_docstrings_s144d638.py", "compute_ant~itank(1)"),
    ("test_ds_cc_reader_prose_s144d646.py", "get_conditional_~entries(1)"),
    ("test_feature_policy_doc_claims_s144p923.py", 'K = "policy_source_~status"'),
    ("test_fleet_kit_v30.py", "from ops.fleet_kit.lanes import RUNS_~CAP"),
    ("test_gated_g245_spawn_stream.py", "from core import _wave_~timing"),
    ("test_headless_env.py", 'run(["cla~ude", "-p"])'),
    ("test_hotkeys_true_audit_s144t1293.py", "from core import hot~keys\nhot~keys.start(1)"),
    ("test_interval_stamp_monotonic_s144p370.py",
     "import time\nclass A:\n    def f(self):\n        self._t = time.ti~me()\n"
     "    def g(self):\n        return time.ti~me() - self._t > 3"),
    ("test_item_exclusions_meta_s144p1173.py", "def f():\n    return is_redun~dant(1, [])"),
    ("test_jade_alias_wording_guard.py", "# Jade~_Ahri is an alias"),
    ("test_lift_doc_paths_live_files_rm1115_s144d80.py", "# docs/COMPETITOR_~LIFT_2026-06-18.md"),
    ("test_local_paths_template_retired_s144p1253.py", 'cfg.get("bridge_~remote_url")'),
    ("test_loop_director_prompt_cites_s144p46.py", "# director_~prompt.md:14"),
    ("test_loopback_only_listeners_s185c35.py", 'HOST = "0.~0.0.0"'),
    ("test_lua_text_one_definition_s144q06.py", "def _strip_~lua_comments(text): ..."),
    ("test_mc_headless_control_plane.py", 'P = open("web/~mc/index.html")'),
    ("test_module_stamp_monotonic_s144p371.py",
     "import time\n_T = 0.0\ndef f():\n    global _T\n    if time.ti~me() - _T > 3:\n        _T = time.ti~me()"),
    ("test_mojibake_hygiene.py", 'X = "\u00e2\u201d\u20ac"'),
    ("test_no_bot_push_or_ui_merge.py", 'run(["gh", "p~r", "merge", "7"])'),
    ("test_obs_cv_minimap_plan_doc_claims_s144p946.py", "from core import vision_template_~match"),
    ("test_onhit_dps_symbol_cites_s144d30.py", "# onhit_dps.~py:494"),
    ("test_operator_identity_example_keys_s144p1250.py", 'P = ROOT / "operator_~identity.json"'),
    ("test_operator_notify.py", "def _to~ast(title, body): ..."),
    ("test_orphan_ops_legacy_bat_chain_rm721.py", 'B = "launch_new_~system.bat"'),
    ("test_orphan_ops_loop_spawn_lanes_rm721.py", 'B = "spawn_~lanes.ps1"'),
    ("test_orphan_ops_rc_bootstrap_rm721.py", "import rc_boot~strap"),
    ("test_orphan_scripts_extract_css_panels_s144.py", "import extract_css_~panels"),
    ("test_orphan_scripts_parse_external_arena_s144.py", "import parse_external_~arena"),
    ("test_orphan_tools_extract_panels_s144.py", 'T = "tools/extract_~panels.py"'),
    ("test_orphan_tools_legion_agent_boot_s144.py", 'T = "legion_agent_~boot.ps1"'),
    ("test_pins_for_test_file_guards_s203.py", "FILES = repo_~files(ROOT)"),
    ("test_pins_for_whole_tree_guards_rm2277.py", "FILES = tracked_~relpaths()"),
    ("test_poller_lane8_cycle14.py", 'T = "8e8f~131e"'),
    ("test_postgame_tft_capture_rm616.py", 'R = "/lol-game~flow/v1/phase"'),
    ("test_rank_tier_source_example_keys_s144p1249.py", 'P = ROOT / "rank_tier_~source.json"'),
    ("test_rc2_p73_quarantine.py", "import champion_loadout_~handcurate"),
    ("test_rc_lcu_pool_default_prose_guard_rm358.py", "# RC_LCU_~POOL is off by default"),
    ("test_rename_sweep_doc_claims_s144p954.py", 'NAME = "Riot ~Commander"'),
    ("test_replay_frame_analysis_spec_doc_claims_s144p941.py", "import zst~andard"),
    ("test_replay_roster_example_keys_s144p1252.py", 'P = "replay_~roster.json"'),
    ("test_replay_t4_frame_cv_doc_claims_s144p942.py", 'K = "health~BarWards"'),
    ("test_requirements_lock_utf8_rm273.py", "x\x00=\x001\x00"),
    ("test_return_annotation_literal_kind_s144p1078.py", "def f(a) -~> int:\n    return 'x'"),
    ("test_return_annotation_matches_returns_s144p1077.py", "def f(a) -~> None:\n    return 1"),
    ("test_riot_api_cache_eviction.py", "cache.evict_to_~cap(1)"),
    ("test_rm292b_pbe_coach_retired.py", "from coaches import tft_pbe_~coach"),
    ("test_rm364_prompt_sanitizer_population.py", "client.mess~ages.create(model=m)"),
    ("test_rm413_wal_pragma_result_checked.py", 'conn.execute("PRAGMA jour~nal_mode=WAL")'),
    ("test_rm_id_registry_users_s144p1218.py", "from tools import rm_id_~registry"),
    ("test_root_ignored_md_cite_s144p1131.py", "# see RC_WORK_TRACKER.~md"),
    ("test_scheduled_task_docstring_commands.py", "DOC = 'schtasks /Create /T~N `RC-X`'"),
    ("test_smart_quote_hygiene.py", 'X = "\u2019"'),
    ("test_stale_prose_claims_s144p227.py", "from core import provider_~cascade"),
    ("test_suite_does_not_write_live_tree.py", 'SHADOW~_PATH = "x"'),
    ("test_supervisor_cross_machine_retired_d026_s182.py", "SMB_~TARGET = 1"),
    ("test_text_mode_subprocess_stdin_lf_s144p1076.py",
     "import subprocess\nsubprocess.run(['x'], in~put='a', text=True)"),
    ("test_tft_cv_live_gate_doc_s144p1201.py", "x = acc.LIVE_SHOW_~ACCURACY"),
    ("test_tft_engine_compare_unwired_s144p1219.py", "from . import (\n    comp~are,\n)"),
    ("test_tft_local_player_reconcile_s135.py", 'K = "isInter~actable"'),
    ("test_tft_ocr_fields_dead_read_fields_s144p1100.py", "ocr_fields.read_~fields(img)"),
    ("test_tracked_merge_leftovers_s144p325.py", "<<<<~<<< HEAD"),
    ("test_ttl_cache_monotonic_s144p368.py", "import time\n_C = {}\ndef f(k):\n    _C[k] = (time.ti~me(), 1)"),
])
def test_what_a_guard_looks_for_names_it(guard: str, head: str) -> None:
    guard, head = guard.replace("~", ""), head.replace("~", "")
    rel = _a_new_file(guard)
    assert guard not in _picked("x = 1\n", "x = 2\n", rel)
    assert guard in _picked("x = 1\n", f"x = 1\n{head}\n", rel)
    assert guard in _picked(f"x = 1\n{head}\n", "x = 1\n", rel), "taking it away can move the verdict as well"


@pytest.mark.parametrize("guard", sorted(name for name, tokens in cpf._SOURCE_PINS.items() if tokens is None))
def test_each_name_a_guard_holds_as_gone_names_it(guard: str) -> None:
    names = cpf._own_names((REPO_ROOT / "tests" / guard).read_text(encoding="utf-8"))
    rel = _a_new_file(guard)
    assert names
    missed = [name for name in names if guard not in _picked("x = 1\n", f"x = 1\ny = {name!r}\n", rel)]
    assert not missed
    assert guard not in _picked("x = 1\n", "x = 1\ny = 2\n", rel)


def test_the_names_are_the_ones_the_guards_look_for() -> None:
    held = cpf._own_names((REPO_ROOT / "tests/test_dead_module_constants_s144p1101.py").read_text(encoding="utf-8"))
    assert set(held) >= {*constants._DEAD, *constants._PY_DEAD}
    kept = {name for _gone, keep in constants._CASES.values() for name in keep}
    assert not kept & set(held), "a name that must stay is not one of them"
    routes = cpf._own_names((REPO_ROOT / "tests/test_dead_endpoint_cleanup_item186.py").read_text(encoding="utf-8"))
    assert set(routes) == {*endpoints._DELETED_ROUTES, *endpoints._DELETED_HANDLERS}


def test_every_row_is_held_to_a_change() -> None:
    marks = test_what_a_guard_looks_for_names_it.pytestmark
    sampled = {row[0].replace("~", "") for mark in marks for row in mark.args[1]}
    own = {name for name, tokens in cpf._SOURCE_PINS.items() if tokens is None}
    assert sampled | own | {_ASCII, _ENDINGS} == set(cpf._SOURCE_PINS)
