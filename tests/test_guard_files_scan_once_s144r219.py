"""S144-R-219 - seven whole-tree guards read each file once per run and share only their findings.

Each guard used to repeat its scan: one walk (or one parse) of a file per finding, or one scan of the tree per test.
These tests run a private copy of each guard module over a small tree under ``tmp_path`` and pin the COUNTS (never
seconds): a file is parsed once however many of the guard's tests run, and its module root is walked a few times
however many findings the file holds.

The same small tree is a fault injection: it plants one offender per guard, so every tree test must fail there, each
in a module that has scanned nothing before (the order of the tests, or a run of one test alone, changes nothing).
A second tree then proves that a result is never carried from one tree to another.
"""
from __future__ import annotations

import ast
import importlib.util
import inspect
from collections import Counter
from pathlib import Path

import pytest

from tests._repo_walk import REPO_ROOT

_CENSUSES = {
    "ann001": "test_ann001_unannotated_parameter_prod_census_ratchet_s144p853.py",
    "ann201": "test_ann201_public_function_return_annotation_prod_census_ratchet_s144p849.py",
    "ann202": "test_ann202_private_function_return_annotation_prod_census_ratchet_s144p851.py",
    "fbt003": "test_fbt003_boolean_positional_value_prod_census_ratchet_s144p802.py",
}
_SITE_TEST = {
    "ann001": "test_every_site_is_the_pinned_parameter_shape",
    "ann201": "test_every_site_is_the_pinned_def_shape",
    "ann202": "test_every_site_is_the_pinned_def_shape",
    "fbt003": "test_every_site_is_a_boolean_positional_argument",
}
_CENSUS_TEST = "test_production_census_matches_exactly"
# Six findings of each census rule in one file.
_CENSUS_SOURCE = "".join(
    f"def pub{i}(a{i}):\n    return a{i}\n\n\ndef _priv{i}():\n    return pub{i}(True)\n\n\n" for i in range(6)
)

_TREE_TESTS = {
    "test_docstring_unintended_escape_ratchet_s144p482.py": (
        "test_no_new_offending_docstring",
        "test_baseline_is_exact",
        "test_fixed_files_stay_clean",
    ),
    "test_no_process_wide_stdlib_fakes_rm801.py": (
        "test_no_test_fakes_a_shared_stdlib_attribute_process_wide",
        "test_every_allowlist_entry_still_matches_a_live_site",
    ),
    "test_asyncio_isolation_guard.py": (
        "test_no_isolated_asyncio_testcase_under_tests",
        "test_no_bare_asyncio_loop_entry_points_under_tests",
        "test_no_test_tree_writes_the_running_loop_marker",
        "test_no_local_coroutine_runner_copies_remain",
    ),
}
# This one asks that every allowed site is still found, so it is red on a tree WITHOUT the offender: its own test below.
_ALLOWLIST_TEST = "test_every_allowlist_entry_still_matches_a_live_site"
_ALONE = [(guard, name) for guard, names in _TREE_TESTS.items() for name in names if name != _ALLOWLIST_TEST]
# The one offender file of the tree: a lone backslash in a docstring, a process-wide fake, and one of each asyncio form.
_OFFENDER = "\n".join((
    "import asyncio",
    "import subprocess",
    "import unittest",
    "",
    "",
    "def _run_coro(coro):",
    '    """Run scripts\\build_x.py now."""',
    "    subprocess.run = coro",
    "    asyncio.events._set_running_loop(None)",
    "    return asyncio.run(coro)",
    "",
    "",
    "class T(unittest.IsolatedAsyncioTestCase):",
    "    pass",
    "",
))


def _fresh(guard: str):
    """A private copy of the guard module, so nothing here reads or evicts the real module's results."""
    spec = importlib.util.spec_from_file_location("s144r219_" + guard[:-3], REPO_ROOT / "tests" / guard)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("ascii"))


def _point_at(module, root: Path, monkeypatch) -> None:
    """Make a guard copy scan ``root`` in place of the checkout."""
    if hasattr(module, "_SCAN_ROOTS"):
        monkeypatch.setattr(module, "_REPO_ROOT", root)
        monkeypatch.setattr(module, "_TESTS_DIR", root / "tests")
        monkeypatch.setattr(module, "_SCAN_ROOTS", (root / "tests",))
        return
    monkeypatch.setattr(module, "REPO_ROOT", root)
    if hasattr(module, "repo_module_aliases"):
        monkeypatch.setattr(module, "repo_module_aliases", dict)
        monkeypatch.setattr(module, "ALLOWLIST", {})
    if hasattr(module, "_FIXED"):
        # The offender stands in for a fixed file, and for a baseline file, that went bad again.
        monkeypatch.setattr(module, "_FIXED", ("pkg/bad.py",))
        monkeypatch.setattr(module, "_BASELINE", {"pkg/bad.py": 0})


def _offender_tree(root: Path) -> None:
    for rel in ("tests/test_bad.py", "pkg/bad.py"):
        _write(root, rel, _OFFENDER)
    _write(root, "tests/test_clean.py", "X = 1\n")


def _clean_tree(root: Path) -> None:
    _write(root, "tests/test_clean.py", "X = 1\n")
    _write(root, "pkg/bad.py", "X = 3\n")


def _fails(module, name: str) -> bool:
    try:
        getattr(module, name)()
    except AssertionError:
        return True
    return False


def _count_parses(monkeypatch) -> Counter:
    seen: Counter = Counter()
    real = ast.parse

    def parse(source, *args, **kwargs):
        seen[source] += 1
        return real(source, *args, **kwargs)

    monkeypatch.setattr(ast, "parse", parse)
    return seen


@pytest.fixture
def census(request, tmp_path, monkeypatch):
    """A census guard copy over two production files with twelve findings, plus the ruff runs it starts."""
    if importlib.util.find_spec("ruff") is None:
        pytest.skip("ruff is not importable by this interpreter")
    module = _fresh(_CENSUSES[request.param])
    _write(tmp_path, "pkg/one.py", _CENSUS_SOURCE)
    _write(tmp_path, "pkg/two.py", "X = 1\n" + _CENSUS_SOURCE)
    _point_at(module, tmp_path, monkeypatch)
    held = frozenset({"pkg/one.py", "pkg/two.py"})
    by_root = len(inspect.signature(module._held).parameters) == 1
    monkeypatch.setattr(module, "_held", (lambda _root: held) if by_root else (lambda: held))
    runs: list[list[str]] = []
    real = module._ruff

    def ruff(args, *rest, **kwargs):
        runs.append(args)
        return real(args, *rest, **kwargs)

    monkeypatch.setattr(module, "_ruff", ruff)
    return module, _SITE_TEST[request.param], runs


@pytest.mark.parametrize("census", sorted(_CENSUSES), indirect=True)
def test_a_census_reads_each_file_once_however_many_findings(census, monkeypatch):
    module, site_test, runs = census
    parses = _count_parses(monkeypatch)
    root_walks: Counter = Counter()
    real_children = ast.iter_child_nodes

    def children(node):
        if isinstance(node, ast.Module):
            root_walks[node] += 1
        return real_children(node)

    monkeypatch.setattr(ast, "iter_child_nodes", children)
    # The pinned totals are the checkout's, so both tests fail on this tree, at the end of their scan.
    assert _fails(module, _CENSUS_TEST)
    assert _fails(module, site_test)
    assert sorted(parses.values()) == [1, 1], "a census file was parsed again"
    assert len(root_walks) == 2
    assert max(root_walks.values()) <= 3, "a census file is walked once per finding"
    assert runs == [["."]], "the whole-tree ruff run was repeated"


@pytest.mark.parametrize("census", sorted(_CENSUSES), indirect=True)
def test_a_census_result_is_immutable_and_bound_to_its_tree(census, tmp_path, monkeypatch):
    module, _site_test, _runs = census
    first = module._prod_findings(tmp_path)
    assert isinstance(first, tuple)
    assert all(isinstance(f, tuple) for f in first)
    assert Counter(f[0] for f in first) == {"pkg/one.py": 6, "pkg/two.py": 6}
    other = tmp_path / "other"
    _write(other, "pkg/one.py", "X = 1\n")
    assert module._prod_findings(other) == ()
    assert module._prod_findings(tmp_path) == first


@pytest.mark.parametrize("guard", sorted(_TREE_TESTS))
def test_a_tree_guard_parses_each_file_once_for_all_its_tests(guard, tmp_path, monkeypatch):
    module = _fresh(guard)
    _offender_tree(tmp_path)
    # Texts must differ, so that a count belongs to one file.
    _write(tmp_path, "pkg/bad.py", "X = 2\n" + _OFFENDER)
    _point_at(module, tmp_path, monkeypatch)
    parses = _count_parses(monkeypatch)
    assert [name for name in _TREE_TESTS[guard] if not _fails(module, name)] == [
        name for name in _TREE_TESTS[guard] if name == _ALLOWLIST_TEST
    ]
    assert parses, "the scan read nothing"
    assert max(parses.values()) == 1, "a file was parsed once per test"


@pytest.mark.parametrize(("guard", "name"), _ALONE)
def test_a_tree_test_run_alone_catches_the_only_offender(guard, name, tmp_path, monkeypatch):
    verdicts = []
    for root, plant in ((tmp_path / "clean", _clean_tree), (tmp_path / "bad", _offender_tree)):
        module = _fresh(guard)
        plant(root)
        _point_at(module, root, monkeypatch)
        verdicts.append(_fails(module, name))
    assert verdicts == [False, True]


def test_the_allowlist_test_run_alone_catches_a_stale_entry(tmp_path, monkeypatch):
    guard = "test_no_process_wide_stdlib_fakes_rm801.py"
    verdicts = []
    for root, plant in ((tmp_path / "clean", _clean_tree), (tmp_path / "bad", _offender_tree)):
        module = _fresh(guard)
        plant(root)
        _point_at(module, root, monkeypatch)
        monkeypatch.setattr(module, "ALLOWLIST", {("tests/test_bad.py", 8): "a live site"})
        verdicts.append(_fails(module, _ALLOWLIST_TEST))
    assert verdicts == [True, False]


@pytest.mark.parametrize("guard", sorted(_TREE_TESTS))
def test_a_tree_guard_never_carries_a_result_to_another_tree(guard, tmp_path, monkeypatch):
    """Clean, planted, clean again: the first tree test of the guard follows the tree it is pointed at."""
    module = _fresh(guard)
    clean, bad = tmp_path / "clean", tmp_path / "bad"
    _clean_tree(clean)
    _offender_tree(bad)
    verdicts = []
    for root in (clean, bad, clean):
        _point_at(module, root, monkeypatch)
        verdicts.append(_fails(module, _TREE_TESTS[guard][0]))
    assert verdicts == [False, True, False]


def test_the_shared_tree_results_are_read_only(tmp_path, monkeypatch):
    _offender_tree(tmp_path)
    docs, fakes, loops = (_fresh(guard) for guard in _TREE_TESTS)
    for module in (docs, fakes, loops):
        _point_at(module, tmp_path, monkeypatch)
    found = docs._scan_tree(tmp_path)
    assert dict(found) == {"pkg/bad.py": 1}
    with pytest.raises(TypeError):
        found["pkg/bad.py"] = 0
    hits = fakes._all_hits(tmp_path)
    assert hits == (("tests/test_bad.py", 8, "subprocess.run"),)
    findings = loops._findings(loops._SCAN_ROOTS)
    assert isinstance(findings, tuple)
    assert [f.path.name for f in findings] == ["test_bad.py"]
    assert all(isinstance(part, tuple) for part in findings[0][1:])


def test_the_docstring_scan_never_skips_a_source_with_a_lone_carriage_return():
    """A lone carriage return is a line break to the parser, so the backslash pre-check must not judge by ``split``."""
    docs = _fresh("test_docstring_unintended_escape_ratchet_s144p482.py")
    src = 'X = 1\rY = 2\rdef f():\r    """Run scripts\\build_x.py now."""\r'
    assert docs.offending_docstrings(src) == [4]
