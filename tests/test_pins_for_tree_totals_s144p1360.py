"""S144-P-1360: census_pins_for also names a census that counts over the whole tree without ruff.

``tests/test_file_open_lifetime_census_s144p355.py`` pins how many file opens the tree has. It names no file and runs
no ruff rule, so the NAMED and RULE tests of ``tools/census_pins_for.py`` both passed it by, and 25e97a9a0d left it
red on the lane branch. Printing every such census for every edit would add about a quarter of an hour to a cycle, so
each has a row in ``_TREE_PINS``: the source tokens it counts. It is printed when the functions the edit changed hold
one of them. The guards below fail when a new census of this kind has no row, or when one runs ruff on codes the
RULE test cannot see.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from tests import test_dynamic_load_census_s144p342 as dynamic_load
from tests import test_machine_state_mutator_census_s144p344 as machine_state
from tests import test_process_global_mutator_census_s144p338 as process_global
from tests._repo_walk import REPO_ROOT
from tools import census_pins_for as cpf

_FILE_OPENS = "test_file_open_lifetime_census_s144p355.py"

# A pin file that reads the git index (through _repo_walk, _prod_census or git itself) or walks a folder tree ...
_WALKS = re.compile(
    r"""repo_files\(|tracked_relpaths\(|["']ls-files["']|rglob\(|os\.walk\(|\*\*/|"""
    r"""_prod_census\s+import|import\s+_prod_census""")
# ... and one that asks ruff, so the RULE test covers it.
_ASKS_RUFF = re.compile(r"""["']ruff["']|_ruff|run_ruff""")

# Names ruff in a requirements file, in the name of a test file or in a made-up command, and runs no rule of it.
_RUFF_IS_A_PACKAGE = {
    "test_ci_docs_guard_coverage.py",
    "test_dependabot_config_covers_every_manifest_s144p897.py",
    "test_text_mode_subprocess_stdin_lf_s144p1076.py",
}

# Walks the tree but reads no .py, so a .py edit cannot move it.
_NOT_PYTHON = {
    "test_dark_values_ratchet_oq6.py",
    "test_untracked_todo_marker_ratchet_web_s144p323.py",
    "test_web_css_size_ratchet_rm726c1.py",
    "test_workflow_checkout_persist_credentials_ratchet_s144p895.py",
}


def _pins() -> dict[str, str]:
    return {p.name: p.read_text(encoding="utf-8") for p in cpf.pin_files(REPO_ROOT)}


def _named_census(name: str) -> bool:
    # The files named after something else have their own scan (s144p1381).
    return any(token in name for token in cpf._PIN_TOKENS)


def _names(picked: dict[Path, str]) -> set[str]:
    return {path.name for path in picked}


def _tree(base: str, head: str) -> set[str]:
    return _names(cpf.tree_pins(cpf.changed_source(base, head), cpf.pin_files(REPO_ROOT)))


# --- the rows ---------------------------------------------------------------------------------------------------------


def test_every_census_that_counts_for_itself_has_a_row() -> None:
    own = {n for n, text in _pins().items()
           if _named_census(n) and _WALKS.search(text) and not _ASKS_RUFF.search(text)}
    assert _FILE_OPENS in own
    assert len(own) > 40, "the scan lost the self-counting censuses"
    assert own - _NOT_PYTHON == set(filter(_named_census, cpf._TREE_PINS)), (
        "a census that walks the tree without ruff needs a row in tools/census_pins_for.py _TREE_PINS naming the "
        "source tokens it counts (or a place in _NOT_PYTHON here if it reads no .py); a row whose census is gone goes")
    assert own >= _NOT_PYTHON


# "~" is taken out before use: with the whole name here the scans would take this file for a census of that kind.
@pytest.mark.parametrize("source", [
    "from tests._prod_census ~import held\n\n\ndef test():\n    assert len(held()) == TOTAL\n",
    "from tests import ~_prod_census\n\n\ndef test():\n    assert len(_prod_census.held()) == TOTAL\n",
])
def test_a_census_that_walks_only_through_the_shared_helper_is_seen(source: str) -> None:
    """RM-2268: tests/_prod_census.py does the walk, so the census itself names no walk."""
    source = source.replace("~", "")
    assert _WALKS.search(source)
    assert not _ASKS_RUFF.search(source)


def test_each_row_matches_the_source_its_census_tests_itself_with() -> None:
    texts = _pins()
    dead = [name for name, tokens in cpf._TREE_PINS.items() if not re.search(tokens, texts[name])]
    assert not dead, f"a row's tokens are nowhere in its census: {dead}"


def test_only_these_censuses_are_named_for_every_edit() -> None:
    # A name renamed, a cite reworded or a compile warning has no token to look for. Together they take under two
    # minutes; a row moved here costs every edit its run time, so the set is pinned.
    always = {name for name, tokens in cpf._TREE_PINS.items() if re.search(tokens, "")}
    assert always == {
        "test_core_module_without_production_referrer_ratchet_s144p892.py",
        "test_dangling_guard_name_cite_ratchet_s144p1119.py",
        "test_dangling_py_cite_ratchet_s144p273.py",
        "test_dangling_symbol_cite_ratchet_s144p277.py",
        "test_stale_patch_target_ratchet_s144p309.py",
        "test_thread_loop_survival_census_s144p359.py",
        "test_tracked_eof_newline_s144p326.py",
        "test_tracked_py_compile_warning_zero_ratchet_s144p331.py",
        "test_zero_reference_defs_census_s144p498.py",
    }
    assert _tree("x = 1\n", "x = 2\n") == always
    assert _tree("x = 1\n", "x = 1\n") == set()


# --- what a change picks ----------------------------------------------------------------------------------------------


def test_one_more_file_open_names_the_census_that_counts_them() -> None:
    base = "def f(p):\n    return p.stat().st_size\n"
    head = "def f(p):\n    with p.open('rb') as fh:\n        return len(fh.read(16))\n"
    assert _FILE_OPENS in _tree(base, head)
    assert _FILE_OPENS in _tree(head, base), "removing one moves the total as well"
    assert _FILE_OPENS in _tree("", head), "a new file"
    assert _FILE_OPENS in _tree(head, ""), "a deleted file"


def test_the_whole_changed_function_is_read_not_only_its_changed_lines() -> None:
    # The open itself is not edited: dropping the finally is what makes it unsafe.
    base = "def f(p):\n    fh = open(p)\n    try:\n        g(fh)\n    finally:\n        done(fh)\n"
    head = "def f(p):\n    fh = open(p)\n    g(fh)\n    done(fh)\n"
    assert _FILE_OPENS in _tree(base, head)


def test_an_untouched_function_does_not_count() -> None:
    other = "def f(p):\n    with open(p) as fh:\n        return fh.read()\n\n\n"
    picked = _tree(other + "def g():\n    return 1\n", other + "def g():\n    return 2\n")
    assert _FILE_OPENS not in picked


@pytest.mark.parametrize(
    ("base", "head", "census"),
    [
        ('c.execute(\n    "SELECT 1"\n)\n', 'c.execute(\n    f"SELECT {t}"\n)\n',
         "test_dynamic_sql_site_ratchet_s144p324.py"),
        ("from xml import (\n    sax,\n)\n", "from xml import (\n    sax,\n    dom,\n)\n",
         "test_xml_parser_import_census_s144p442.py"),
        ("class C:\n    X = open(\n        'a',\n    )\n", "class C:\n    X = open(\n        'b',\n    )\n", _FILE_OPENS),
    ],
)
def test_a_loose_line_brings_its_whole_statement(base: str, head: str, census: str) -> None:
    assert census in _tree(base, head)


def test_a_renamed_class_brings_its_methods() -> None:
    body = ":\n    def f(self, p):\n        with open(p) as fh:\n            return fh.read()\n"
    assert _FILE_OPENS in _tree("class A" + body, "class B" + body)
    tail = "\n    def g(self):\n        return {}\n"
    picked = _tree("class A" + body + tail.format(1), "class A" + body + tail.format(2))
    assert _FILE_OPENS not in picked, "an edit in one method does not bring the others"


def test_a_source_that_does_not_parse_is_read_whole() -> None:
    assert _FILE_OPENS in _tree("open(p)\nx = 1\n", "open(p)\nx = (\n")


@pytest.mark.parametrize(
    ("line", "census"),
    [
        ("subprocess.Popen(argv)", "test_popen_lifecycle_census_s144p347.py"),
        ("subprocess.run(argv)", "test_subprocess_no_window_census_s144p334.py"),
        ("subprocess.run(argv)", "test_subprocess_timeout_ratchet_s144p302.py"),
        ("threading.Thread(target=g)", "test_thread_daemon_census_s144p336.py"),
        ("os.environ['A'] = 'b'", "test_environ_write_census_s144p339.py"),
        ("sqlite3.connect(p)", "test_sqlite_connection_lifetime_census_s144p345.py"),
        ("shutil.rmtree(p)", "test_tree_removal_census_s144p343.py"),
        ("self._lock.acquire()", "test_lock_acquire_release_census_s144p351.py"),
        ("time.sleep(1)", "test_sleep_under_lock_census_s144p357.py"),
        ("p.write_text(x)", "test_path_text_io_encoding_census_s144p372.py"),
        ("assert x", "test_production_assert_census_s144p439.py"),
        ("os.kill(pid, 9)", "test_machine_state_mutator_census_s144p344.py"),
        ("run(['powercfg /h off'])", "test_machine_state_mutator_census_s144p344.py"),
        ("uvicorn.run(app, '')", "test_wildcard_bind_census_s144p333.py"),
        ("uvicorn.run(app, ' ')", "test_wildcard_bind_census_s144p333.py"),
        ("server(' ')", "test_wildcard_bind_census_s144p333.py"),
        ("class exec: pass", "test_unsafe_call_census_s144p316.py"),
        ("conn.close()", "test_sqlite_connection_lifetime_census_s144p345.py"),
        ("ENV['A'] = 'b'", "test_environ_write_census_s144p339.py"),
        ("q.get()", "test_unbounded_blocking_wait_census_s144p437.py"),
        ("# TODO later", "test_untracked_todo_marker_ratchet_s144p322.py"),
    ],
)
def test_a_counted_call_names_its_census(line: str, census: str) -> None:
    assert census in _tree("def f():\n    pass\n", f"def f():\n    {line}\n    pass\n")


def test_the_machine_state_row_knows_every_word_its_census_counts() -> None:
    words = machine_state._KILL_NAMES | machine_state._ZERO_CALL_NAMES
    for pattern in (machine_state._CENSUS_RE.pattern, machine_state._ZERO_RE.pattern):
        words |= set(re.findall(r"[a-z]+-[a-z]+|[a-z]{3,}", pattern.replace("(?:\\.exe)?\\s+(?:add|delete|import|load|unload)", "")))
    assert {"setx", "taskkill", "set-service", "reg"} <= words
    tokens = re.compile(cpf._TREE_PINS["test_machine_state_mutator_census_s144p344.py"])
    missed = sorted(word for word in words if not tokens.search(word))
    assert not missed, f"that census counts these, its row in _TREE_PINS does not name them: {missed}"


@pytest.mark.parametrize(
    ("census", "names"),
    [
        ("test_dynamic_load_census_s144p342.py", dynamic_load._LOAD_CALLS),
        ("test_process_global_mutator_census_s144p338.py",
         process_global._MUTATOR_CALLS | process_global._MUTATOR_ASSIGNS),
    ],
)
def test_a_row_knows_every_name_its_census_lists(census: str, names: frozenset[str]) -> None:
    assert names
    missed = sorted(name for name in names if not re.search(cpf._TREE_PINS[census], f"{name}("))
    assert not missed, f"that census counts these, its row in _TREE_PINS does not name them: {missed}"


# --- codes the RULE test could not see --------------------------------------------------------------------------------


def test_codes_joined_in_one_string_are_seen(tmp_path: Path) -> None:
    joined = tmp_path / "test_ws_ratchet_s1.py"
    joined.write_text('_RULES = "W391,E228, E262"\n', encoding="utf-8")
    family = tmp_path / "test_family_ratchet_s1.py"
    family.write_text('_RULE = "ASYNC"\n', encoding="utf-8")
    compared = tmp_path / "test_compared_ratchet_s1.py"
    compared.write_text('assert kind == "ASYNC"\nX = ["ASYNC"]\n', encoding="utf-8")
    files = [joined, family, compared]
    assert cpf.rule_pins({"E228", "E262", "E2"}, files) == {joined: {"E228", "E262"}}
    assert cpf.rule_pins({"ASYNC210", "ASYNCX1"}, files) == {family: {"ASYNC210"}}


def test_every_census_that_asks_ruff_is_reached_by_a_code() -> None:
    out = cpf._run([cpf.sys.executable, "-m", "ruff", "rule", "--all", "--output-format", "json"], REPO_ROOT)
    codes = {row["code"] for row in cpf.json.loads(out) if row["code"]}
    files = cpf.pin_files(REPO_ROOT)
    reached = _names(cpf.rule_pins(codes, files))
    asking = {n for n, text in _pins().items() if _ASKS_RUFF.search(text)}
    assert len(asking) > 200, "the scan lost the ruff censuses"
    assert asking - reached == _RUFF_IS_A_PACKAGE, "no code in these names selects them, or an exemption is spent"


# --- end to end -------------------------------------------------------------------------------------------------------


def test_select_reads_the_working_tree_against_the_base(tmp_path: Path) -> None:
    def git(*args: str) -> None:
        subprocess.run(
            ["git", "-c", "core.hooksPath=", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
            cwd=tmp_path, check=True, capture_output=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

    def write(rel: str, text: str) -> None:
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")

    write("core/a.py", "def f(p):\n    return p\n")
    write("core/gone.py", "def f(p):\n    with open(p) as fh:\n        return fh.read()\n")
    cites = "test_dangling_py_cite_ratchet_s144p273.py"
    write(f"tests/{_FILE_OPENS}", "TOTAL = 1\n")
    write(f"tests/{cites}", "ALLOWED = 0\n")
    git("init", "-q")
    git("add", "core", "tests")
    git("commit", "-q", "-m", "base")
    write("core/a.py", "def f(p):\n    with open(p) as fh:\n        return fh.read()\n")
    (tmp_path / "core/gone.py").unlink()
    picked = cpf.select(["core/a.py", "core/gone.py", "README.md"], root=tmp_path, base="HEAD")
    assert picked == {
        f"tests/{cites}": ["counts over the tree, core/a.py", "counts over the tree, core/gone.py"],
        f"tests/{_FILE_OPENS}": ["counts over the tree, core/a.py", "counts over the tree, core/gone.py"],
    }
    assert cpf.select(["core/a.py"], root=tmp_path, base="HEAD", rules=False) == {}
