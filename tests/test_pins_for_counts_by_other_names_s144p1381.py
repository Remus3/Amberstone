"""S144-P-1381: census_pins_for also names a whole-tree count whose file name says neither census nor ratchet.

``tools/census_pins_for.py`` took its candidates by file name. ``test_census_ratchet`` sits in
``tests/test_wa9_runtime_state_root_s185c45a.py``, so it was never listed, and 834b72b085 left it red on the lane
branch. A ``_TREE_PINS`` row now makes a file a candidate whatever its name. The scan below finds the test files that
walk the git index, a folder tree or one folder, or run git grep, and hold a pinned count, a baseline with entries, or (S144-P-1382) a
list of .py files, named or written inside the assert, that must equal what the walk finds, and fails when one has no
row.

Not looked for, though an edit can turn each red: a ban whose baseline is empty, and an exact set of names that are not
all .py files. A list written inside an assert is not seen in a file that _NOT_A_PY_COUNT holds for another list.
S144-P-1382 is the row for those.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from tests import test_adr012_adr013_claims_s144p976 as adr_tools
from tests import test_atomic_write_guard_rm258_rm261 as atomic_write
from tests import test_engine_line_cites_closing_rm1053_s144d81 as engine_cites
from tests import test_frozen_file_list_contract as frozen_list
from tests import test_loop_config_notes_doc_claims_s144p927 as loop_config
from tests import test_r70_symbol_cites_s144d33 as burst_fields
from tests import test_test_only_modules_baseline_s144p233 as test_only
from tests import test_tft_engine_guards as engine_name
from tests import test_wa9_runtime_state_root_s185c45a as wa9
from tests import test_wr_denominator_consistency as win_rate
from tests._repo_walk import REPO_ROOT
from tools import census_pins_for as cpf

_WA9 = "test_wa9_runtime_state_root_s185c45a.py"
_ATOMIC = "test_atomic_write_guard_rm258_rm261.py"
_ENGINE_CITES = "test_engine_line_cites_closing_rm1053_s144d81.py"
_LIVE_GATE = "test_ds_live_route_gate.py"
_EOF = "test_tracked_eof_newline_s144p326.py"

_WRITERS = "test_writer_inventory_cites_s144p49.py"
_LANING = "test_laning_verdict_flip_retired.py"
_LIVE_FIRST = "test_live_first_cache_population_rm295c.py"
_SOURCES = "test_external_sources_example_keys_s144p1248.py"
_WIN_RATE = "test_wr_denominator_consistency.py"
_TRINKET = "test_docs_ds_arena_trinket_s134d11.py"
_ADR_TOOLS = "test_adr012_adr013_claims_s144p976.py"
_RIOT = "test_adr005_adr006_claims_s144p967.py"
_REPLAY = "test_adr016_claims_s144p979.py"
_BURST = "test_burst_test_symbol_cites_s144d33.py"
_BURST_FIELDS = "test_r70_symbol_cites_s144d33.py"
_PINS = "test_cite_by_symbol_doc_claims_s144p921.py"
_VISION = "test_cost_health_watchdog_vision_lever_s144p58.py"
_DS_LOG = "test_docs_ds_calibration_pipeline_s134d12.py"
_POLL = "test_no_app_py_module_refs_s144p1206.py"
_SKINS = "test_skins_chromas_doc_claims_s144p937.py"
_ENGINE_NAME = "test_tft_engine_guards.py"
_MODE_NOTE = "test_mode_provenance_notes_rm329.py"
_RUNES = "test_rune_procs_prose_live_text_s144d397.py"

_WALKS = re.compile(
    r"""repo_files\(|tracked_relpaths\(|["']ls-files["']|rglob\(|os\.walk\(|\*\*/|glob\(["']\*\.py|"git", ["']grep["']|"""
    r"""_prod_census\s+import|import\s+_prod_census""")

_INLINE = "<written inside the assert>"

# Found by the scan, and no edit inside a .py file can move what it counts.
_NOT_A_PY_COUNT = {
    "test_adjudicator_swap_doc_claims_s144p928.py": "the list is what a scanner finds in made-up text",
    "test_adr015_claims_s144p977.py": "the list is the keys of one table in tests/test_loop_concurrency.py",
    "test_adr017_adr018_claims_s144p980.py": "_ENGINE_FILES is a folder listing: it has a _FOLDER_PINS row",
    "test_build_portable_bundle_pkg.py": "the lists are files of a made-up tree",
    "test_ci_collects_orphan_suite_trees.py": "the list is the target of a made-up CI step",
    "test_ci_impact_selector.py": "_WALKERS are files of a made-up tree",
    "test_citation_audit_spaced_paths.py": "the lists are the cites in made-up text",
    "test_codeql_config_pinned_s144p900.py": "the list is the push paths of a made-up workflow",
    "test_done_md_push_ci_shape.py": "the list is the checks in a made-up CI step",
    "test_ds_extract_aram_neutral_rm805.py": "NEUTRAL is a made-up data row",
    "test_ds_extract_lolmath_blocks_rm807.py": "ZERO_SPLIT is a made-up data row",
    "test_empty_test_packages_rm722.py": "the list says what an empty package holds",
    "test_gen_archmap_gitignored_file_s144d14.py": "_IGNORED_FILES are files of a made-up tree",
    "test_hot_reload.py": "_LEGIT_FILES are files of a made-up tree",
    "test_ignored_prune_manifest.py": "the list is files of a made-up tree",
    "test_launcher_updater.py": "the lists are files of a made-up update",
    "test_no_console_flash_scheduled_tools.py": "the lists are files of a made-up tree",
    "test_no_production_caller_claims_s144p1073.py": "the list is files of a made-up tree",
    "test_notice_asset_dirs_rm2231.py": "the counts are of image files: it has a _PATH_PINS row",
    "test_pgr_reframe_s2_doc_claims_s144p1011.py": "the list is the modules a page names",
    "test_pins_for_whole_tree_guards_rm2277.py": "the lists are the test files its own scan finds: it has a _SOURCE_PINS row",
    "test_planner_beam_search.py": "_FAKE_CATALOG is a made-up item list",
    "test_py_source_ascii_rm300.py": "the lists are files of a made-up tree",
    "test_pytest_guard.py": "the list is the paths of a made-up payload",
    "test_repo_walk.py": "the lists are files of a made-up tree",
    "test_rm824_loop_control_reply_scrub.py": "CASES holds the HTTP status of each reply",
    "test_rm_id_registry_users_s144p1218.py": "_NUMBER_WORDS spells numbers",
    "test_root_walkers_prune.py": "_GAM_LEGIT are files of a made-up tree",
    "test_ruff_per_file_ignores_resolve_s144p283.py": "the lists are made-up config keys",
    "test_test_prose_script_cites_s144p286.py": "the list is the cites in made-up text",
    "test_tft_rounds_store.py": "the list is a folder listing: it has a _FOLDER_PINS row",
    "test_ward_cue_cites_s144p99.py": "the list is the cites in made-up text",
}


_UNITTEST_EQUAL = frozenset({"assertEqual", "assertSetEqual", "assertCountEqual"})
_WRAPPERS = frozenset({"set", "frozenset", "sorted", "list", "tuple"})


def _holds_count(value: ast.expr) -> bool:
    if isinstance(value, ast.Tuple):
        return any(_holds_count(item) for item in value.elts)
    return isinstance(value, ast.Constant) and type(value.value) is int


def _is_empty(value: ast.expr) -> bool:
    if isinstance(value, ast.Dict):
        return not value.keys
    if isinstance(value, (ast.List, ast.Set, ast.Tuple)):
        return not value.elts
    return isinstance(value, ast.Call) and not value.args


def _lists_py_files(value: ast.expr) -> bool:
    """Say whether every entry of a literal (or of the literal a call wraps) is a .py path, or a tuple led by one."""
    if isinstance(value, ast.Call) and value.args:
        value = value.args[0]
    entries = value.keys if isinstance(value, ast.Dict) else getattr(value, "elts", [])
    leads = [item.elts[0] if isinstance(item, ast.Tuple) and item.elts else item for item in entries]
    return bool(leads) and all(
        isinstance(lead, ast.Constant) and isinstance(lead.value, str) and lead.value.endswith(".py") for lead in leads)


def _names_in(value: ast.AST) -> set[str]:
    """Name what an operand is built from: ``X``, ``set(X)``, ``a - X`` and ``{*X}``, but not ``len(X)``."""
    if isinstance(value, ast.Name):
        return {value.id}
    if isinstance(value, ast.Call):
        is_len = isinstance(value.func, ast.Name) and value.func.id == "len"
        parts = [] if is_len else value.args
    elif isinstance(value, (ast.BinOp, ast.Set, ast.List, ast.Tuple, ast.Starred)):
        parts = list(ast.iter_child_nodes(value))
    else:
        parts = []
    return {name for part in parts for name in _names_in(part)}


def _is_py_list(value: ast.expr) -> bool:
    """Say whether an operand is a written-out list of .py files: ``{X}``, ``set([X])`` or ``a - {X}``, not ``f([X])``."""
    if isinstance(value, ast.BinOp):
        return _is_py_list(value.left) or _is_py_list(value.right)
    if isinstance(value, ast.Call):
        return isinstance(value.func, ast.Name) and value.func.id in _WRAPPERS and any(map(_is_py_list, value.args))
    return _lists_py_files(value)


def _equal_operands(tree: ast.Module) -> list[ast.expr]:
    """List every operand of an ``==`` or of a unittest equality in ``tree``."""
    operands: list[ast.expr] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare) and any(isinstance(op, ast.Eq) for op in node.ops):
            operands += [node.left, *node.comparators]
        elif isinstance(node, ast.Call) and getattr(node.func, "attr", "") in _UNITTEST_EQUAL:
            operands += node.args[:2]
    return operands


def _pin_tables(text: str) -> list[str]:
    """Name the pins in ``text``: a PIN number, a table of counts, a baseline, a file list held equal, named or not."""
    tree = ast.parse(text)
    operands = _equal_operands(tree)
    held = {name for operand in operands for name in _names_in(operand)}
    found = [_INLINE] if any(map(_is_py_list, operands)) else []
    for node in tree.body:
        if not isinstance(node, (ast.Assign, ast.AnnAssign)) or node.value is None:
            continue
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        value = node.value
        for name in (t.id for t in targets if isinstance(t, ast.Name)):
            words = set(name.split("_"))
            counts = isinstance(value, ast.Dict) and bool(value.values) and all(map(_holds_count, value.values))
            if (
                ("PIN" in words and _holds_count(value))
                or (counts and "MIN" not in words)  # a floor only has to be reached
                or (words & {"BASELINE", "UNCLASSIFIED"} and not _is_empty(value))
                or (name in held and _lists_py_files(value))
            ):
                found.append(name)
    return found


def _tree(base: str, head: str) -> set[str]:
    picked = cpf.tree_pins(cpf.changed_source(base, head), cpf.pin_files(REPO_ROOT))
    return {path.name for path in picked}


def _by_other_names() -> set[str]:
    return {name for name in cpf._TREE_PINS if not any(token in name for token in cpf._PIN_TOKENS)}


def test_every_count_under_another_name_has_a_row() -> None:
    found = set()
    for sub in cpf.PIN_ROOTS:
        for path in (REPO_ROOT / sub).glob("test_*.py"):
            if any(token in path.stem for token in cpf._PIN_TOKENS):
                continue
            text = path.read_text(encoding="utf-8")
            if _WALKS.search(text) and _pin_tables(text):
                found.add(path.name)
    assert {_WA9, _LIVE_GATE, _LIVE_FIRST} <= found, "read from the index, from a folder walk and from one folder"
    assert found - set(_NOT_A_PY_COUNT) == _by_other_names(), (
        "a test that counts or lists files over the tree needs a row in tools/census_pins_for.py _TREE_PINS naming the "
        "source tokens it looks for (or a place in _NOT_A_PY_COUNT here); a row whose pin is gone goes")
    assert found >= set(_NOT_A_PY_COUNT)


@pytest.mark.parametrize(
    ("source", "names"),
    [
        ("SITES_PIN = 5\n", ["SITES_PIN"]),
        ("_A = {'a.py': 2}\n", ["_A"]),
        ("_A: dict = {'a.py': (2, 'why')}\n", ["_A"]),
        ("_BASELINE = {'a.py': 'why'}\n", ["_BASELINE"]),
        ("_X_BASELINE = frozenset({'a.py'})\n", ["_X_BASELINE"]),
        ("_X_UNCLASSIFIED = DATA.rows\n", ["_X_UNCLASSIFIED"]),
        ("_BASELINE = {}\n_B_BASELINE = frozenset()\n", []),
        ("_A = {'a.py'}\nassert f() == _A\n", ["_A"]),
        ("_A = frozenset({('a.py', 'C.m')})\nassert f() == _A\n", ["_A"]),
        ("_A = ('a.py',)\nassert set(_A) == f()\n", ["_A"]),
        ("_A = {'a.py': 'why'}\nassert f() == {'b.py', *_A}\n", ["_A"]),
        ("_A = {'a.py'}\nassert f() == g() - _A\n", ["_A"]),
        ("_A = {'a.py': {'f'}}\nself.assertEqual(f(), set(_A), 'why')\n", ["_A"]),
        ("_A = {'a.py'}\nassert f() <= _A\nassert len(_A) == 1\nself.assertEqual(f(), 1, _A)\n", []),
        ("def test():\n    assert f() == ['a.py'], f()\n", [_INLINE]),
        ("assert set(f()) == {'a.py', 'b.py'}\n", [_INLINE]),
        ("assert f() == {'a.py': 1}\n", [_INLINE]),
        ("assert f() == [('a.py', 'g', True)]\n", [_INLINE]),
        ("assert f() == sorted(['a.py'])\n", [_INLINE]),
        ("assert f() - {'a.py'} == set()\n", [_INLINE]),
        ("self.assertEqual(f(), ['a.py'], 'why')\n", [_INLINE]),
        ("_A = {'a.py'}\nassert f() == _A\nassert g() == ['b.py']\n", [_INLINE, "_A"]),
        ("assert f(['a.py']) == []\nassert len(['a.py']) == 1\nassert f() <= {'a.py'}\n", []),
        ("assert f() == 'a.py'\nassert f() == ['a.py', 'b.js']\nself.assertEqual(f(), [], ['a.py'])\n", []),
        ("_A = {'a.js'}\n_B = {'a.py', 'b.js'}\n_C = set()\nassert f() == _A == _B == _C\n", []),
        ("_MIN_FILES = {'core': 40}\nWINDOW = 3\nPIN = 'abc'\nON_PIN = True\n", []),
    ],
)
def test_the_scan_reads_each_shape_of_pin(source: str, names: list[str]) -> None:
    assert _pin_tables(source) == names


def test_a_count_that_walks_only_through_the_shared_helper_is_seen() -> None:
    """RM-2268: tests/_prod_census.py does the walk, so the file itself names no walk."""
    # "~" is taken out before use: with the whole name here this scan would find its own file.
    source = "from tests._prod_census ~import held\nSITES_PIN = 5\ndef test():\n    assert len(held()) == SITES_PIN\n"
    source = source.replace("~", "")
    assert _WALKS.search(source)
    assert _pin_tables(source) == ["SITES_PIN"]


def test_a_row_makes_its_file_a_candidate_whatever_its_name() -> None:
    assert cpf.is_pin_file(Path("tests") / _WA9)
    assert {path.name for path in cpf.pin_files(REPO_ROOT)} >= _by_other_names()
    assert not cpf.is_pin_file(Path("tests/test_repo_walk.py"))


@pytest.mark.parametrize(
    ("line", "census"),
    [
        ("log = path.open('ab')", _WA9),
        ("path.parent.mkdir(parents=True)", _WA9),
        ("atomic_write_json(path, doc)", _WA9),
        ("os.replace(tmp, path)", _ATOMIC),
        ("tmp = path.with_suffix('.tmp')", _ATOMIC),
        ("raise unittest.SkipTest('DS server is down')", _LIVE_GATE),
        ("require_live_engine('probe')", _LIVE_GATE),
        ("ctx = ssl.SSLContext(proto)", "test_tls_floor_rm752.py"),
        ("ctx = tls_policy.client_context_noverify()", "test_tls_floor_rm752.py"),
        ("ctx.set_ciphers('ALL')", "test_tls_policy_true_audit_s144t1769.py"),
        ("patch = read() or '16.12.1'", "test_ds_patch_fallback_resolver_s144q234.py"),
        ("root = r'C:" + "\\Users" + "\\someone'", "test_no_hardcoded_home_path.py"),
        ("x = cfg.get('timeout_seconds')", "test_coach_settings_keys_s144p1240.py"),
        ("from core import highlight_reel", "test_test_only_modules_baseline_s144p233.py"),
        ("pass  # the install step, ci" + ".yml:40", "test_ci_yml_line_cites_s144p1075.py"),
        ("pass  # .gitignore" + ":40", "test_prod_line_cites_gitignore_masterplan_s144p1063.py"),
        ("pass  # see dps" + ".py:40", "test_engine_line_cites_repo_wide_s144d33.py"),
        ("with coaching_data_lock(): pass", _WRITERS),
        ("from core import precomputed_laning_coach as plc", _LANING),
        ("_LOADED_AT = 0.0", _LIVE_FIRST),
        ("x = external_sources.value('k')", _SOURCES),
        ("req.add_header('X-RC-Token', tok)", "test_token_stays_on_loopback_s197.py"),
        ("urllib.request.urlopen(req)", "test_token_stays_on_loopback_s197.py"),
        ("GT_SOURCE_ORDER = ('a',)", "test_tft_gt_source_order_parity_s144q28.py"),
        ("GT_SOURCES = ('a',)", "test_tft_gt_source_order_parity_s144q28.py"),
        ("GT_SOURCE_BY_RM616 = {'a': 'b'}", "test_tft_gt_source_order_parity_s144q28.py"),
        ("cfg = ROOT / 'config.json'", "test_loop_config_notes_doc_claims_s144p927.py"),
        ("cfg = 'ops/lane_worktrees.json'", "test_lane_worktrees_example_keys_s144p1254.py"),
        ("pass  # arch: role | section=core | frozen=yes", "test_frozen_file_list_contract.py"),
        ("ids = strip_arena_trinkets(ids, mode)", _TRINKET),
        ("pool = _filter_candidates(items, **kw)", _TRINKET),
        ("if row.defensive_only: pass", _TRINKET),
        ("ARENA_TRINKET_IDS = frozenset({'3348'})", _TRINKET),
        ("wins, n, _ = resolved_wr(rows)", _WIN_RATE),
        ("wr = wins / total", _WIN_RATE),
        ("wr = sum(g['win'] for g in rows) / len(rows)", _WIN_RATE),
        ("x = '" + chr(0xB7) + "'", "test_ascii_source_sweep.py"),
        ("url = 'https://americas.api.riotgames.com/lol'", _RIOT),
        ("with urllib.request.urlopen(req) as fh: pass", _RIOT),
        ("body = requests.get(url, timeout=5)", _RIOT),
        ("from core import precomputed_laning_coach as plc", _ADR_TOOLS),
        ("self._req('SaveReplayBuffer')", _REPLAY),
        ("from core import vod_retention", _REPLAY),
        ("x = row.magic_burst_base", _BURST),
        ("x = effects.total_magic_burst_damage(rows)", _BURST_FIELDS),
        ("SHARED_SHA256 = {}", _PINS),
        ("CHANNEL_PIN = 'x'", _PINS),
        ("_post('http://127.0.0.1:8889/lcu-cmd', body)", "test_control_endpoint_membership_rm296c.py"),
        ("text = _mp.extract_vision(img, model)", _VISION),
        ("reader = GameVisionReader(cfg)", _VISION),
        ("vision_calls_per_min = 4", _VISION),
        ("acquire_vision_token()", _VISION),
        ("rate = CFG_VISION_RATE_PER_MIN", _VISION),
        ("from dashboard import routes_loop_control", "test_dashboard_route_comment_cites_s144p986.py"),
        ("tok = os.environ.get('RC_DASH_TOKEN', '')", "test_docs_api_error_shapes_s144d66.py"),
        ("from core.ds_calibration import log_ds_run", _DS_LOG),
        ("import core.ds_calibration", _DS_LOG),
        ("from core import live_benchmark_band as lbb", "test_gated_g237_lband_shadow.py"),
        ("frame = screen_grab.grab_native()", "test_gated_g241_ocr_native.py"),
        ("from core.sr_aram_worker import SrAramWorker", _POLL),
        ("time.sleep(BACKOFF_MAX_S)", _POLL),
        ("pass  # shared with app" + ".py", _POLL),
        ("path = root / 'inbox_deliveries.jsonl'", "test_rm2118_unique_commit_tmpfile_and_delivery.py"),
        ("skins.refresh_cdragon_cache()", _SKINS),
        ("rows = skins.chromas_for(1)", _SKINS),
        ("rows = skins_for(1)", _SKINS),
        ("x = selected_skin_from_lcu(doc)", _SKINS),
        ("x = compute_target_stats_from_items(ids, level)", "test_target_state_caller_p1l4.py"),
        ("label = '" + engine_name.tft_engine.ENGINE_NAME.upper() + " picks'", _ENGINE_NAME),
        ("cap = 86e-2", "test_crit_chance_overrides_live_text_s144d383.py"),
        ("cap = 8.6e-1", "test_crit_chance_overrides_live_text_s144d383.py"),
        ("cap = 0.86", "test_crit_chance_overrides_live_text_s144d383.py"),
        ("stats['omnivamp'] = 0.1", "test_item_survival_registries_live_text_s144d368.py"),
        ("note = f'mode={m} not in MODE_MAP_ID - no per-mode item filter applied'", _MODE_NOTE),
        ("note = f'mode={m} -> maps id {n}'", _MODE_NOTE),
        ("from .rune_procs import compute_rune_proc_damage", _RUNES),
        ("names = {p.name for p in folder.iterdir()}", "test_pins_for_folder_listings_s144p1382.py"),
        ("names = [rel for rel in tracked_rel" + "paths() if rel]", "test_pins_for_index_paths_s144p1382.py"),
        ("FLEET = 8021", _RUNES),
    ],
)
def test_a_counted_line_names_its_count(line: str, census: str) -> None:
    plain, counted = "def f():\n    x = 1\n", f"def f():\n    x = 1\n    {line}\n"
    assert census in _tree(plain, counted)
    assert census in _tree(counted, plain), "a fix moves the count as well"
    assert census not in _tree(plain, "def f():\n    x = 2\n")


@pytest.mark.parametrize("sample", [
    "p.write_text(x)", "p.write_bytes(x)", "open(p, 'w')", "open(p, 'ab')", "os.replace(a, b)", "p.mkdir()",
    "sqlite3.connect(p)", "logging.FileHandler(p)", "json.dump(x, fh)", "atomic_write_text(p, x)",
])
def test_the_write_row_knows_every_call_its_census_counts(sample: str) -> None:
    assert wa9._WRITE_RE.search(sample), "that census no longer counts this"
    assert re.search(cpf._TREE_PINS[_WA9], sample)


def test_the_engine_cite_row_knows_every_shape_its_census_counts() -> None:
    tokens = re.compile(cpf._TREE_PINS[_ENGINE_CITES])
    for tail in (".py:339)", ".py lines 289-324", ".py:L12", ".py`:339", ".py#L339", ".py (line 339)",
                 ".py around line 339", ".py: ~339"):
        sample = "rank" + tail
        assert engine_cites._line_has_cite(sample), sample
        assert tokens.search(sample), sample
    dotted = "agents.daemon_slayer.rank" + ":778"
    assert engine_cites._line_has_cite(dotted)
    assert tokens.search(dotted)


def test_the_atomic_write_row_knows_both_things_its_census_counts(tmp_path: Path) -> None:
    for line in ("t.replace(p)", "x = str(p) + '.tmp'", "x = p.with_name(p.name + '.tmp')"):
        module = tmp_path / "m.py"
        module.write_text(f"def f(t, p):\n    {line}\n", encoding="utf-8", newline="\n")
        assert any(atomic_write.scan([("core/m.py", module)])), line
        assert re.search(cpf._TREE_PINS[_ATOMIC], line), line


def test_the_win_rate_row_knows_every_division_its_scan_reads() -> None:
    tokens = re.compile(cpf._TREE_PINS[_WIN_RATE])
    for numerator in ("wins", "n_wins", "win_sum", "cell.wins_x", "g['tracked_win']", "lw", "won", "win2", "WINS"):
        for line in (f"x = {numerator} / n\n", f"x = (100.0 * {numerator}\n     / n)\n"):
            assert win_rate._win_divisions(line), line
            assert tokens.search(line), line
    for other in ("x = window / n\n", "x = swing / n\n", "wins = n\n"):
        assert not win_rate._win_divisions(other), other
        assert not tokens.search(other), other


def test_the_loop_config_row_knows_every_path_its_scan_reads() -> None:
    forms = ('ROOT / "ops" / "loop" / "config.json"', '_HERE / "config.json"',
             'Join-Path $PSScriptRoot "config.json"', "ops\\loop\\config.json", "ops\\loop\\config.dry.json")
    for form in forms:
        assert any(rx.search(form) for rx in loop_config._CODE_FORMS), form
        assert re.search(cpf._TREE_PINS["test_loop_config_notes_doc_claims_s144p927.py"], form), form
    unread = [rx.pattern for rx in loop_config._CODE_FORMS if not any(map(rx.search, forms))]
    assert not unread, f"a path form with no sample here: {unread}"


def test_the_burst_field_row_knows_every_field_its_scan_reads() -> None:
    names = (*burst_fields._FIELDS, burst_fields._HELPER)
    assert len(names) > 2
    assert [name for name in names if not re.search(cpf._TREE_PINS[_BURST_FIELDS], name)] == []


def test_no_row_spells_a_library_module_whole() -> None:
    # A whole name in this tool reads as a consumer of the module, and hides one that nothing else uses.
    modules, _ = test_only._tree()
    paths = [pattern for patterns in cpf._PATH_PINS.values() for pattern in patterns]
    words = test_only._words("\n".join([*cpf._TREE_PINS.values(), *cpf._FOLDER_PINS.values(), *paths]))
    assert "ENGINE_NAME" in words
    assert sorted(words & {Path(rel).stem for rel in modules}) == []


def test_a_copy_of_the_frozen_list_names_its_contract_by_path() -> None:
    # The row has no token for the hand-kept copies: that test spells the path of each, so NAMED lists it.
    mirrors = [rel for rel, _ in (*frozen_list.PARITY_MIRRORS, frozen_list.SUBSET_MIRROR)]
    assert len(mirrors) > 1
    contract = [path for path in cpf.pin_files(REPO_ROOT) if path.name == "test_frozen_file_list_contract.py"]
    assert contract
    assert [rel for rel in mirrors if cpf.named_pins(rel, contract) != contract] == []


def test_a_replay_tool_names_the_adr_count_that_spells_its_path() -> None:
    # That count reads three named tools for a word the row does not hold, so NAMED lists it.
    claims = [path for path in cpf.pin_files(REPO_ROOT) if path.name == _ADR_TOOLS]
    assert len(adr_tools._REPLAY_TOOLS) == 3
    assert [rel for rel in adr_tools._REPLAY_TOOLS if cpf.named_pins(rel, claims) != claims] == []
    assert claims


def test_a_renamed_holder_names_the_list_that_spells_it() -> None:
    # The lock list spells Class.method, so the header of the class moves it too.
    body = ":\n    def m(self):\n        with coaching_data_lock():\n            pass\n"
    assert _WRITERS in _tree("class A" + body, "class B" + body)
    assert _WRITERS in _tree("class A" + body, "class A" + body.replace("def m", "def n"))


def test_a_change_to_the_blank_end_of_a_file_is_a_change() -> None:
    # Only empty lines differ, so the text they hold is empty too; it read as "nothing changed".
    assert _EOF in _tree("x = 1\n", "x = 1\n\n")
    assert _EOF in _tree("x = 1\n\n", "x = 1\n")
    assert _EOF in _tree("x = 1\n", "x = 1")
    assert _tree("x = 1\n", "x = 1\n") == set()
