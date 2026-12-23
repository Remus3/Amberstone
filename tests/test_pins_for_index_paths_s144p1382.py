"""S144-P-1382: census_pins_for also names a test whose verdict rests on which paths the git index holds.

``test_every_tracked_manifest_directory_is_listed`` filters the paths of ``git ls-files``, so a new ``requirements.txt``
in a new folder turns it red, whatever the file says. A ``_PATH_PINS`` row holds the paths that can do that, and counts
only when the change adds or deletes such a file. The scan below finds the test files that filter the index, or a walk
of a whole tree, by the path text and hold the result to nothing, to a set or to a bound. It fails when one has neither
a row nor a reason in _PATHS_MOVE_NOTHING.

Not looked for: one retired file named whole (``"x.py" not in tracked``), a page whose cited paths must exist, a floor
on the number of files, and a file with census or ratchet in its name. _SCAN_MISSES holds the rows whose filter the scan cannot read.
"""
from __future__ import annotations

import ast
import re
import subprocess
from pathlib import Path

import pytest

from tests._repo_walk import REPO_ROOT, tracked_relpaths
from tools import census_pins_for as cpf
from tools.precommit_gate import MAX_TRACKED_PATH_CHARS

_BUILD_OUTPUT = "test_run_packaged_smoke_launcher_pkg6.py"
_CI_TREES = "test_ci_collects_orphan_suite_trees.py"
_CODEQL = "test_codeql_config_pinned_s144p900.py"
_DDRAGON = "test_ddragon_archive_retention_rm489.py"
_LEFTOVERS = "test_tracked_merge_leftovers_s144p325.py"
_LENGTH = "test_tracked_path_length_rm422.py"
_LOOP_CONFIGS = "test_loop_config_notes_relocated.py"
_MANIFESTS = "test_dependabot_config_covers_every_manifest_s144p897.py"
_NOTICE = "test_notice_prose_claims_s144p920.py"
_RASTERS = "test_notice_asset_dirs_rm2231.py"
_SKIPS = "test_skip_condition_hygiene.py"
_TFT_ICONS = "test_tft_icon_cache.py"
_WEB_ROWS = "test_web_ascii_sweep.py"

# The scan finds these, and no file that comes or goes turns them red by its path alone, or another rule lists them.
_PATHS_MOVE_NOTHING = {
    "test_adr016_claims_s144p979.py": "the list is of files that hold a name: its _TREE_PINS row",
    "test_atomic_write_guard_rm258_rm261.py": (
        "both sides come from one walk, or the last file of a whole skipped folder goes; its _TREE_PINS row has the rest"),
    "test_contributing_claims_s144p911.py": "only a file that page names can turn it red, by going",
    "test_doc_action_ref_hygiene.py": "the walk asks git for .md files only, and the test checks that it did",
    "test_github_community_templates_s144p901.py": "only a template, or a file one names, can turn it red, by going",
    "test_lift_doc_paths_live_files_rm1115_s144d80.py": "both sides come from the index; the rest is what the files say",
    "test_local_paths_template_retired_s144p1253.py": "the list is of files that hold a name; else one retired file",
    "test_md_guard_selector_bound_argv_s144q40b.py": "the paths are of a made-up tree",
    "test_mypy_config_and_ci_step_pinned_s144p898.py": (
        "only the last .py of core/ going can turn it red; a mypy.ini edit moves the entry, not a path"),
    "test_pins_for_index_paths_s144p1382.py": "this scan: its _TREE_PINS row",
    "test_py_source_ascii_rm300.py": "the list is of files that hold a character",
    "test_repo_walk.py": "both sides come from the index, or the walk itself leaves the folder out",
    "test_security_policy_claims_s144p910.py": "only a file that page names can turn it red, by going",
    "test_ward_cue_cites_s144p99.py": "the list is of files that hold a name",
    "test_web_js_esm_parse.py": "the list is of files that do not parse",
}

# Rows for a filter the scan cannot read, with what hides it.
_SCAN_MISSES = {
    _CI_TREES: "the helper cuts the file name off and keeps the folder",
    _DDRAGON: "the path is cut up by Path(...).parts",
    _LOOP_CONFIGS: "the pattern sits in the call of the walk",
    _SKIPS: "the helper cuts the file name off and keeps the folder",
    _WEB_ROWS: "the walk is a method call on a module name, and the rows sit in tests/guard_data (RM-2282)",
}

_WALKS = re.compile(
    r"""repo_files\(|tracked_relpaths\(|["']ls-files["']|rglob\(|os\.walk\(|"""
    r"""_prod_census\s+import|import\s+_prod_census|_prod_census\.held\(""")
_READS_THE_FILE = re.compile(r"_?read\w*\(|_text\(|open\(|ast\.parse|_load\(|import_module|stat\(")
_LOOPS = (ast.For, ast.SetComp, ast.ListComp, ast.GeneratorExp, ast.DictComp)
_PATH_ARGS = frozenset({"paths", "rels", "tracked"})


def _called(node: ast.AST) -> set[str]:
    return {call.func.id for call in ast.walk(node) if isinstance(call, ast.Call) and isinstance(call.func, ast.Name)}


def _uses(node: ast.AST, names: set[str]) -> bool:
    return any(isinstance(name, ast.Name) and name.id in names for name in ast.walk(node))


def _asks_the_path(loop: ast.AST, var: str) -> bool:
    """Say whether ``loop`` asks something of the text of the path ``var``."""
    name, text = rf"\b{re.escape(var)}\b", ast.unparse(loop)
    asks = (name + r"(?:\.name|\.lower\(\))?\.(?:startswith|endswith|r?split|count)\(",
            r"(?:match|search|fullmatch|_dir_of|_ext|len)\([^()]*" + name)
    return any(re.search(ask, text) for ask in asks)


def _path_filters(scope: ast.AST, walkers: set[str], given: set[str]) -> list[ast.AST]:
    """List the loops in ``scope`` that filter walked paths by their text and read no file."""
    held = walkers | given
    for node in ast.walk(scope):
        if isinstance(node, ast.Assign) and not _READS_THE_FILE.search(ast.unparse(node.value)) and (
                _uses(node.value, held) or _WALKS.search(ast.unparse(node.value))):
            held |= {target.id for target in node.targets if isinstance(target, ast.Name)}
    found = []
    for loop in ast.walk(scope):
        if not isinstance(loop, _LOOPS) or _READS_THE_FILE.search(ast.unparse(loop)):
            continue
        for part in [loop] if isinstance(loop, ast.For) else loop.generators:
            variables = [name.id for name in ast.walk(part.target) if isinstance(name, ast.Name)]
            walked = _uses(part.iter, held) or _WALKS.search(ast.unparse(part.iter))
            if walked and any(_asks_the_path(loop, var) for var in variables):
                found.append(loop)
    return found


def _is_held(test: ast.expr, moves: set[int], names: set[str]) -> bool:
    """Say whether one assert holds a filtered list to nothing, to a set or under a bound."""
    def moved(value: ast.expr) -> bool:
        return _uses(value, names) or any(id(node) in moves for node in ast.walk(value))

    if isinstance(test, ast.BoolOp):
        return any(_is_held(value, moves, names) for value in test.values)
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        return moved(test.operand)
    if not isinstance(test, ast.Compare) or len(test.ops) != 1:
        return False
    left, op, right = test.left, test.ops[0], test.comparators[0]
    if isinstance(op, ast.Eq):
        return moved(left) or moved(right)
    return moved(left) if isinstance(op, (ast.Lt, ast.LtE)) else isinstance(op, (ast.Gt, ast.GtE)) and moved(right)


def _pins_index_paths(text: str) -> bool:
    """Say whether a test in ``text`` rests on which paths the index or a tree walk holds."""
    if not _WALKS.search(text):
        return False
    body = ast.parse(text).body
    functions = [node for node in body if isinstance(node, ast.FunctionDef)]
    helpers = [f for f in functions if not f.name.startswith("test") and not _READS_THE_FILE.search(ast.unparse(f))]
    walkers = {f.name for f in helpers if _WALKS.search(ast.unparse(f))}
    walkers |= {alias.asname or alias.name for node in body if isinstance(node, ast.ImportFrom)
                and node.module == "tests._prod_census" for alias in node.names if alias.name == "held"}
    for _ in range(3):  # a helper that hands on what a walker gave it
        walkers |= {f.name for f in helpers if _called(f) & walkers}
    filters = {f.name for f in helpers if _path_filters(f, walkers, {arg.arg for arg in f.args.args} & _PATH_ARGS)}
    for test in (f for f in functions if f.name.startswith("test")):
        if "tmp_path" in ast.unparse(test):
            continue
        loops = _path_filters(test, walkers, {arg.arg for arg in test.args.args} & (walkers | _PATH_ARGS))
        moves, names = {id(loop) for loop in loops}, set(filters)
        for _ in range(3):
            for node in ast.walk(test):
                if isinstance(node, ast.Assign) and (
                        _uses(node.value, names) or any(id(part) in moves for part in ast.walk(node.value))):
                    names |= {target.id for target in node.targets if isinstance(target, ast.Name)}
                elif isinstance(node, ast.For) and id(node) in moves:
                    names |= {call.func.value.id for call in ast.walk(node) if isinstance(call, ast.Call)
                              and isinstance(call.func, ast.Attribute) and call.func.attr in {"add", "append"}
                              and isinstance(call.func.value, ast.Name)}
        if any(isinstance(node, ast.Assert) and _is_held(node.test, moves, names) for node in ast.walk(test)):
            return True
    return False


def _picked(*moved: str) -> set[str]:
    return {path.name for rel in moved for path in cpf.path_pins(rel, cpf.pin_files(REPO_ROOT))}


def test_every_test_that_filters_the_index_by_path_has_a_row() -> None:
    found = {path.name for sub in cpf.PIN_ROOTS for path in (REPO_ROOT / sub).glob("test_*.py")
             if not any(token in path.stem for token in cpf._PIN_TOKENS)
             and _pins_index_paths(path.read_text(encoding="utf-8"))}
    assert {_MANIFESTS, _TFT_ICONS, _NOTICE, _LENGTH} <= found, "a helper, a ban, a for loop and a length"
    assert found - set(_PATHS_MOVE_NOTHING) == set(cpf._PATH_PINS) - set(_SCAN_MISSES), (
        "a test that filters the paths of the index needs a row in tools/census_pins_for.py _PATH_PINS with the paths "
        "that can turn it red (or a reason in _PATHS_MOVE_NOTHING here); a row whose filter is gone goes")
    assert found >= set(_PATHS_MOVE_NOTHING)
    assert set(cpf._PATH_PINS) >= set(_SCAN_MISSES)
    assert not found & set(_SCAN_MISSES), "the scan reads this one now"


@pytest.mark.parametrize(("source", "found"), [
    ("def test():\n    assert not [p for p in tracked_relpaths() if p.startswith('a/')]\n", True),
    ("def test():\n    t = git(['git', 'ls-files'])\n    bad = [p for p in t if X.search(p)]\n    assert bad == []\n", True),
    ("def _t():\n    return tracked_relpaths()\ndef test():\n    x = {p.split('/')[0] for p in _t()}\n"
     "    assert x and x <= Y\n", True),
    ("def _dirs(paths):\n    return {p for p in paths if p.endswith('.in')}\ndef _t():\n    return tracked_relpaths()\n"
     "def test():\n    assert _dirs(_t()) <= Y\n", True),
    ("def test():\n    bad = []\n    for p in repo_files():\n        if p.name.endswith('.x'):\n            bad.append(p)\n"
     "    assert bad == []\n", True),
    ("def test():\n    assert sorted(p for p in D.rglob('*') if len(p) > 9) == []\n", True),
    # RM-2268: the walk is in tests/_prod_census.py, and the source names it by import only.
    ("from tests._prod_census import held\ndef test():\n    assert not [p for p in held() if p.startswith('a/')]\n", True),
    ("from tests._prod_census import held as h\ndef test():\n    x = {p.split('/')[0] for p in h()}\n    assert x <= Y\n",
     True),
    ("from tests import _prod_census\ndef test():\n    bad = [p for p in _prod_census.held() if p.endswith('.x')]\n"
     "    assert bad == []\n", True),
    ("from tests._prod_census import is_prod\ndef test():\n    assert not [p for p in NAMES if p.startswith('a/')]\n", False),
    ("def test():\n    assert any(p.startswith('a/') for p in tracked_relpaths())\n", False),
    ("def test():\n    x = [p for p in tracked_relpaths() if p.startswith('a/')]\n    assert len(x) >= 5\n", False),
    ("def test():\n    assert not [p for p in repo_files() if p.name.endswith('.x') and 'y' in _read(p)]\n", False),
    ("def test():\n    assert 'a.py' not in tracked_relpaths()\n", False),
    ("def test(tmp_path):\n    assert not [p for p in tmp_path.rglob('*') if p.name.endswith('.x')]\n", False),
    ("def test():\n    assert not [p for p in NAMES if p.startswith('a/')]\n", False),
])
def test_the_scan_reads_each_shape_of_path_filter(source: str, found: bool) -> None:
    assert _pins_index_paths(source) is found


# A path that turns the test red when a file comes there. Each was put in the index once, and the test then failed.
_COMES = [
    ("tools/bridge_watcher_x.py", "test_adr003_adr004_claims_s144p970.py"),
    ("core/lessons_x.py", "test_adr012_adr013_claims_s144p976.py"),
    ("tools/lessons_x.py", "test_adr012_adr013_claims_s144p976.py"),
    ("dashboard/routes_bridge_x.py", "test_adr012_adr013_claims_s144p976.py"),
    ("dashboard/routes_lessons.pyi", "test_adr012_adr013_claims_s144p976.py"),
    ("docs/BRIDGE.md", "test_adr012_adr013_claims_s144p976.py"),
    ("agents/agent9_x/run.py", "test_agents_doc_claims_s144p922.py"),
    ("web/x.js", "test_asset_fileset_y11.py"),
    ("web/js/panels/x.js", _WEB_ROWS),
    ("web/x.html", _WEB_ROWS),
    ("tests/test_ci_watchdog_x.py", "test_ci_watchdog_plan_doc_claims_s144p925.py"),
    ("docs/_archive/2026-01/x.js", _CODEQL),
    ("web/js/x.tsx", _CODEQL),
    ("web/js/x.MTS", _CODEQL),
    ("tools/x/requirements.txt", _MANIFESTS),
    ("tools/x/pyproject.toml", _MANIFESTS),
    ("tools/x/package.json", _MANIFESTS),
    ("Share/x.md", "test_docs_ds_coach_dispatch_s144d03.py"),
    ("tests/x_pkg/__init__.py", "test_empty_test_packages_rm722.py"),
    ("tools/fleet_suite_gate.py", "test_fleet_kit_v15.py"),
    ("data/meta_build/x/y.html", "test_gitattributes_prose_claims_s144p918.py"),
    ("ops/loop/config.x.json", _LOOP_CONFIGS),
    ("web/img/x.png", _RASTERS),
    ("web/img/y.PNG", _RASTERS),
    ("data/x_augment_stats.json", _NOTICE),
    ("ops/audit/lolmath_ds_sweep/x.json", _NOTICE),
    ("data/tft/icon_cache/x.json", _NOTICE),
    ("docs/_archive/x.bat", "test_rm713_a_remainder_archive.py"),
    ("tools/GATE_PROBE_x.md", "test_rm713_a_remainder_archive.py"),
    ("tools/dist/x.txt", _BUILD_OUTPUT),
    ("tools/build/x.txt", _BUILD_OUTPUT),
    ("tools/x/test_x.py", _SKIPS),
    ("test_x.py", _SKIPS),
    ("tools/x/test_x.py", _CI_TREES),
    ("data/tft/x.json", _TFT_ICONS),
    ("tft/x.png", _TFT_ICONS),
    ("data/meta/tft_set19_x.json", "test_tft_setdata_runtime_cache_s182.py"),
    ("data/meta/x/tft_set19_x.json", "test_tft_setdata_runtime_cache_s182.py"),
    ("data/tft/x.json", "test_tft_setdata_runtime_cache_s182.py"),
    ("core/x.py.orig", _LEFTOVERS),
    ("web/Thumbs.db", _LEFTOVERS),
    ("docs/" + "x" * (MAX_TRACKED_PATH_CHARS - 4), _LENGTH),
    # A file whose whole name is the suffix the test looks for, at the root where the row takes the whole tree.
    (".orig", _LEFTOVERS),
    ("~", _LEFTOVERS),
    (".png", _RASTERS),
    ("_augment_stats.json", _NOTICE),
    ("data/daemon_slayer/16.1.1/.json", "test_artifact_patch_marker_guard.py"),
    ("data/meta_build/.html", "test_gitattributes_prose_claims_s144p918.py"),
    ("docs/_archive/.bat", "test_rm713_a_remainder_archive.py"),
    ("tft/.png", _TFT_ICONS),
    ("tools/x/test_.py", _CI_TREES),
    ("tools/x/_test.py", _CI_TREES),
    ("tools/x/test_.py", _SKIPS),
    ("web/.css", "test_asset_fileset_y11.py"),
    # Served from web/css/ only in that letter case.
    ("web/CSS/x.css", "test_asset_fileset_y11.py"),
    # "Tests/" is not the known tests/ tree where letter case counts.
    ("Tests/test_x.py", _CI_TREES),
    ("Tests/test_x.py", _SKIPS),
    # Off Windows a name can hold a line break, and it is one more character.
    ("docs/x\n" + "x" * (MAX_TRACKED_PATH_CHARS - 6), _LENGTH),
]

# A path that turns the test red when it is the last file of its folder and goes.
_GOES = [
    ("tools/tests/test_x.py", _CI_TREES),
    ("oss/win32_atomic_io/tests/test_x.py", _CI_TREES),
    ("agents/agent3_testing/suite/test_x.py", _CI_TREES),
    ("tools/tests/test_x.py", _SKIPS),
    ("oss/win32_atomic_io/tests/.py", _SKIPS),
    ("docs/qa/.md", "test_docs_subdir_md_script_cites_s144p292.py"),
    ("docs/superpowers/plans/.md", "test_md_relative_link_targets_s144p294.py"),
]


@pytest.mark.parametrize(("rel", "pin"), [*_COMES, *_GOES])
def test_a_file_at_a_watched_path_names_the_test_that_watches_it(rel: str, pin: str) -> None:
    assert pin in _picked(rel)
    assert rel not in (tracked_relpaths() or frozenset()), "the sample has to be a file that is not there"


def test_an_ordinary_new_file_names_none_of_them() -> None:
    assert _picked("core/x.py", "tests/test_x.py", "docs/X.md", "web/js/panels/x.json", "tools/x.ps1") == set()
    assert _picked("docs/" + "x" * (MAX_TRACKED_PATH_CHARS - 5)) == set(), "a path at the bound is allowed"


def test_every_row_has_a_sample_or_a_tracked_file_for_each_of_its_paths() -> None:
    # A pattern that matches neither could be wrong for ever.
    tracked = tracked_relpaths() or frozenset()
    assert len(tracked) > 1000
    idle = [(name, pattern) for name, patterns in cpf._PATH_PINS.items() for pattern in patterns
            if not any(re.fullmatch(pattern, rel, re.IGNORECASE) for rel in (*(rel for rel, pin in _COMES if pin == name), *tracked))]
    assert idle == []


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "core.hooksPath=", *args],
                   cwd=root, check=True, capture_output=True, timeout=60)


def test_only_an_added_or_a_deleted_file_names_it(tmp_path: Path) -> None:
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / _MANIFESTS).write_text("", encoding="utf-8")
    for name in ("edited", "gone"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "requirements.txt").write_text("a==1\n", encoding="utf-8", newline="\n")
    _git(tmp_path, "init", "-q", "-b", "trunk")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-q", "-m", "base")
    (tmp_path / "edited" / "requirements.txt").write_text("a==2\n", encoding="utf-8", newline="\n")
    (tmp_path / "gone" / "requirements.txt").unlink()
    (tmp_path / "new").mkdir()
    (tmp_path / "new" / "requirements.txt").write_text("", encoding="utf-8")

    def why(rel: str, rules: bool = True) -> list[str]:
        return cpf.select([rel], root=tmp_path, base="trunk", rules=rules).get(f"tests/{_MANIFESTS}", [])

    assert why("edited/requirements.txt") == []
    for rel in ("gone/requirements.txt", "new/requirements.txt"):
        assert why(rel) == [f"watches the path {rel}"]
        assert why(rel, rules=False) == []


def test_a_row_makes_its_file_a_candidate_whatever_its_name() -> None:
    assert cpf.is_pin_file(Path("tests") / _MANIFESTS)
    assert {path.name for path in cpf.pin_files(REPO_ROOT)} >= set(cpf._PATH_PINS)
