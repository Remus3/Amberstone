"""S144-P-1382: census_pins_for also names a test that pins which files one folder holds.

``test_engine_package_file_set_is_exact`` holds the module names of ``tft/engine``, so a new module there turns it red,
whatever the module's source says. No ``_TREE_PINS`` token can see that: a ``_FOLDER_PINS`` row holds the path to match,
and the row counts only when the change adds or deletes such a file. The scan below finds the test files that take the
names a listing of one real folder gives, and fails when one has neither a row nor a reason in _NAMES_MOVE_NOTHING.

Not looked for: names taken from the git index or from a walk of a whole tree, and a listing whose folder is passed in.
"""
from __future__ import annotations

import ast
import re
import subprocess
from pathlib import Path

import pytest

from tests._repo_walk import REPO_ROOT
from tools import census_pins_for as cpf

_ENGINE = "test_adr017_adr018_claims_s144p980.py"
_ROUNDS = "test_tft_rounds_store.py"
_ADRS = "test_adr_index_matches_adrs_s144p917.py"
# In two parts: tests/test_ddragon_archive_retention_rm489.py reads a whole one as a cite of a patch that must exist.
_NEW_DDRAGON = "data/meta_build/ddragon/" + "16.99.1/"

# The scan finds these, and the names a folder holds cannot turn them red, or another rule already lists them.
_NAMES_MOVE_NOTHING = {
    "test_live_first_cache_population_rm295c.py": "the list is of files that hold a name: its _TREE_PINS row",
    "test_melee_ranged_sites_s144d512.py": "the name only skips the leaf module; the source of the rest is what counts",
    "test_orphan_tools_legion_agent_boot_s144.py": "the package names only tell a repo import from a library one",
    "test_public_surface_fictional_riot_ids_s185.py": "the names only place copies in a made-up tree",
    "test_skill_dispatch_v10.py": "the listed folder is the gitignored command mirror",
}

_LISTS = frozenset({"glob", "iterdir", "listdir", "scandir"})
_LOOPS = (ast.For, ast.SetComp, ast.ListComp, ast.GeneratorExp, ast.DictComp)
_MAY_LIST = re.compile("|".join(rf"{call}\(" for call in sorted(_LISTS)))  # cheap: most files list no folder
_READS_THE_FILE = re.compile(r"read_|_text\(|open\(|ast\.parse|_load\(|import_module")


def _module_names(tree: ast.Module) -> dict[str, ast.expr | None]:
    """Map each name the module body binds to its value (None for an import)."""
    names: dict[str, ast.expr | None] = {}
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names.update({(alias.asname or alias.name).split(".")[0]: None for alias in node.names})
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names.update({target.id: node.value for target in targets if isinstance(target, ast.Name)})
    return names


def _lists_a_folder(value: ast.AST, real: set[str], held: set[str]) -> bool:
    """Say whether ``value`` lists a folder built from module names only, or uses a name that holds such a list."""
    for node in ast.walk(value):
        if isinstance(node, ast.Name) and node.id in held:
            return True
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in _LISTS:
            folder = node.args[0] if node.func.attr.endswith("dir") and node.args else node.func.value
            roots = {name.id for name in ast.walk(folder) if isinstance(name, ast.Name)}
            if roots and roots <= real:
                return True
    return False


def _takes_names(loop: ast.AST, var: ast.expr) -> bool:
    return isinstance(var, ast.Name) and any(
        isinstance(node, ast.Attribute) and node.attr in {"name", "stem"}
        and isinstance(node.value, ast.Name) and node.value.id == var.id for node in ast.walk(loop))


def _pins_folder_names(text: str) -> bool:
    """Say whether a loop in ``text`` takes the file names of one real folder without reading the files."""
    if not _MAY_LIST.search(text):
        return False
    tree = ast.parse(text)
    top = _module_names(tree)
    real = set(top)
    held_top = {name for name, value in top.items() if value is not None and _lists_a_folder(value, real, set())}
    for scope in [tree, *(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef))]:
        held = set(held_top)
        for node in ast.walk(scope):
            if isinstance(node, ast.Assign) and _lists_a_folder(node.value, real, held):
                held |= {target.id for target in node.targets if isinstance(target, ast.Name)}
        for loop in ast.walk(scope):
            if not isinstance(loop, _LOOPS):
                continue
            parts = [loop] if isinstance(loop, ast.For) else loop.generators
            if (
                any(_lists_a_folder(part.iter, real, held) and _takes_names(loop, part.target) for part in parts)
                and not _READS_THE_FILE.search(ast.unparse(loop))
            ):
                return True
    return False


def _folder(*moved: str) -> set[str]:
    return {path.name for rel in moved for path in cpf.folder_pins(rel, cpf.pin_files(REPO_ROOT))}


def test_every_test_that_takes_the_names_in_a_folder_has_a_row() -> None:
    found = {path.name for sub in cpf.PIN_ROOTS for path in (REPO_ROOT / sub).glob("test_*.py")
             if _pins_folder_names(path.read_text(encoding="utf-8"))}
    assert {_ENGINE, _ROUNDS, _ADRS} <= found, "a set held equal, a name bound first, and a for loop"
    assert found - set(_NAMES_MOVE_NOTHING) == set(cpf._FOLDER_PINS), (
        "a test that takes the names of the files in one folder needs a row in tools/census_pins_for.py _FOLDER_PINS "
        "with the path to match (or a reason in _NAMES_MOVE_NOTHING here); a row whose listing is gone goes")
    assert found >= set(_NAMES_MOVE_NOTHING)


@pytest.mark.parametrize(("source", "found"), [
    ("D = ROOT\nassert {p.name for p in D.glob('*.py')} == {'a.py'}\n", True),
    ("import m\nassert {p.stem for p in (m.ROOT / 'x').iterdir() if p.is_dir()} == set()\n", True),
    ("D = 1\ndef f():\n    files = sorted(D.glob('*.py'))\n    assert {p.name for p in files} == {'a.py'}\n", True),
    ("D = 1\nFILES = list(D.glob('*.py'))\ndef f():\n    assert [p.stem for p in FILES] == []\n", True),
    ("D = 1\ndef f():\n    for p in sorted(D.iterdir()):\n        out[p.name] = 1\n", True),
    ("import os\nD = 1\nx = [e.name for e in os.scandir(D)]\n", True),
    ("def f(tmp_path):\n    assert [p.name for p in tmp_path.iterdir()] == ['a']\n", False),
    ("D = 1\nx = [p.name for p in D.glob('*.py') if 'a' in p.read_text()]\n", False),
    ("D = 1\nx = [p.name for p in D.rglob('*.py')]\n", False),
    ("D = 1\nx = [p.stat() for p in D.glob('*.py')]\n", False),
])
def test_the_scan_reads_each_shape_of_listing(source: str, found: bool) -> None:
    assert _pins_folder_names(source) is found


@pytest.mark.parametrize("name", sorted(cpf._FOLDER_PINS))
def test_each_row_matches_a_tracked_file(name: str) -> None:
    # A row for a folder that moved away would match nothing for ever.
    tracked = subprocess.run(["git", "ls-files", "-z"], cwd=REPO_ROOT, capture_output=True, check=True, timeout=60)
    paths = tracked.stdout.decode("utf-8").split("\0")
    for part in cpf._FOLDER_PINS[name].split("|"):
        assert any(re.fullmatch(part, rel) for rel in paths), part


@pytest.mark.parametrize(("rel", "pin"), [
    (".githooks/pre-rebase", _ENGINE),
    ("tft/engine/planner.py", _ENGINE),
    ("tft/rounds/x.py", _ROUNDS),
    ("docs/adr/ADR-099-x.md", _ADRS),
    ("data/champion_profiles/X.json", "test_champion_profiles_schema_s144p1156.py"),
    ("web/css/panels/x.css", "test_dashboard_css_panel_imports_parity.py"),
    ("agents/daemon_slayer/x.py", "test_docs_ds_module_coverage_s144d71.py"),
    ("data/daemon_slayer/16.99.1/items.json", "test_ds_feed_index.py"),
    ("tests/guard_data/atomic_write/x.txt", "test_guard_data_split_rc2.py"),
    ("lane-widget/test/x.test.js", "test_lane_widget_script_covers_the_dir.py"),
    ("rc-shell/test/x.test.js", "test_rc_shell_test_script_covers_the_dir_rm212.py"),
    ("tools/x_shadow_report.py", "test_shadow_jsonl_shared_reader_s144p1308.py"),
    ("tests/test_p2w9_x.py", "test_tests_readme_wave_map_rm722.py"),
    (_NEW_DDRAGON + "item.json", "test_enemy_runes_grievous_wounds_s144d403.py"),
    (_NEW_DDRAGON + "summoner.json", "test_summoners_live_text_s144d405.py"),
    # A file whose whole name is the suffix: "*.json" lists ".json" too.
    ("agents/daemon_slayer/.py", "test_docs_ds_module_coverage_s144d71.py"),
    ("core/_shadow.py", "test_shadow_logs_share_one_append_s144p1380.py"),
    ("data/champion_profiles/.json", "test_champion_profiles_schema_s144p1156.py"),
    ("data/daemon_slayer/16.24.1/.json", "test_ds_feed_index.py"),
    ("lane-widget/test/.test.js", "test_lane_widget_script_covers_the_dir.py"),
    ("rc-shell/test/.test.js", "test_rc_shell_test_script_covers_the_dir_rm212.py"),
    ("tft/engine/.py", _ENGINE),
    ("tft/rounds/.py", _ROUNDS),
    ("tools/_shadow_report.py", "test_shadow_jsonl_shared_reader_s144p1308.py"),
    ("web/css/panels/.css", "test_dashboard_css_panel_imports_parity.py"),
    (".github/ci/requirements-.txt", "test_security_policy_claims_s144p910.py"),
    # Any file makes the patch folder, and these tests take the names of the folders.
    ("data/daemon_slayer/16.99.1/x.txt", "test_ds_feed_index.py"),
    ("data/daemon_slayer/16.99.1/x/y.json", "test_ds_feed_index.py"),
    (_NEW_DDRAGON + "x/y.json", "test_patch_16_23_1_rm2126.py"),
    (_NEW_DDRAGON + "x/y.json", "test_patch_16_24_1_s186.py"),
    # A listing takes a name in any letter case on Windows.
    ("tft/engine/X.PY", _ENGINE),
    ("web/css/panels/x.CSS", "test_dashboard_css_panel_imports_parity.py"),
])
def test_a_file_in_a_listed_folder_names_the_test_that_lists_it(rel: str, pin: str) -> None:
    assert pin in _folder(rel)


@pytest.mark.parametrize("name", sorted(cpf._FOLDER_PINS))
def test_no_row_wants_a_letter_before_a_suffix(name: str) -> None:
    # "[^/]+" is right for a whole name only. Before a suffix it misses the file that is named just that suffix.
    for part in cpf._FOLDER_PINS[name].split("|"):
        assert re.search(r"\[\^/\]\+(?!/|$)", part) is None, part


def test_a_file_one_folder_deeper_or_beside_is_not_in_the_listing() -> None:
    assert _folder("tft/engine/sub/x.py", "tft/engine/notes.txt", "x/tft/engine/a.py", "core/x.py") == set()


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "core.hooksPath=", *args],
                   cwd=root, check=True, capture_output=True, timeout=60)


def test_only_an_added_or_a_deleted_file_moves_a_listing(tmp_path: Path) -> None:
    folder = tmp_path / "tft" / "engine"
    folder.mkdir(parents=True)
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / _ENGINE).write_text("", encoding="utf-8")
    for name in ("edited.py", "gone.py"):
        (folder / name).write_text("x = 1\n", encoding="utf-8", newline="\n")
    _git(tmp_path, "init", "-q", "-b", "trunk")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-q", "-m", "base")
    (folder / "edited.py").write_text("x = 2\n", encoding="utf-8", newline="\n")
    (folder / "gone.py").unlink()
    (folder / "new.py").write_text("", encoding="utf-8")  # an empty file is in the listing too

    def listed(rel: str) -> bool:
        why = cpf.select([rel], root=tmp_path, base="trunk").get(f"tests/{_ENGINE}", [])
        assert why in ([], [f"lists the folder of {rel}"])
        return bool(why)

    assert not listed("tft/engine/edited.py")
    assert listed("tft/engine/gone.py")
    assert listed("tft/engine/new.py")
    (tmp_path / ".githooks").mkdir()
    (tmp_path / ".githooks" / "pre-rebase").write_bytes(b"\xff\xfe")  # not Python, and not text
    assert listed(".githooks/pre-rebase")
    assert cpf.select([".githooks/pre-rebase"], root=tmp_path, base="trunk", rules=False) == {}


def test_a_row_makes_its_file_a_candidate_whatever_its_name() -> None:
    assert {path.name for path in cpf.pin_files(REPO_ROOT)} >= set(cpf._FOLDER_PINS)
