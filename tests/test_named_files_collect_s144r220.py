"""S144-R-220: naming many test files does not build a node for every other file.

The fault is counted, not timed: pytest lists the folder of a named file again
for each named file, so 10 names in a folder of 30 build 300 module nodes. The
hook in tests/_named_files_only.py brings that to 100. The rest of this file
holds what must NOT change: the tests collected, their order and the messages.

The hook uses no private pytest name, but it leans on what `Session.collect`
does. `test_pytest_still_needs_the_hook` and
`test_pytest_never_asks_about_a_named_path` name that behaviour, so a pytest
release that changes it fails there and says what to do.
"""
import importlib.util
import os
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests import _named_files_only as named

pytest_plugins = ["pytester"]

_HOOK = "tests._named_files_only"
_FILES = 30
_COUNTER = """
import atexit, os
SEEN = {"modules": 0, "asked": []}
def pytest_pycollect_makemodule(module_path, parent):
    SEEN["modules"] += 1
def pytest_ignore_collect(collection_path, config):
    SEEN["asked"].append(collection_path.name)
def pytest_collection_finish(session):
    print("MODULES", SEEN["modules"])
    print("ASKED", *sorted(set(SEEN["asked"])))
"""
_BODY = """
import pytest
class TestC:
    def test_in_class(self): pass
@pytest.mark.parametrize("v", ["a", "b"])
def test_p(v): pass
def test_{n}(): pass
"""
_WORKERS = [()] + ([("-n", "2", "--dist", "loadfile")] if importlib.util.find_spec("xdist") else [])


@pytest.fixture
def tree(pytester, monkeypatch):
    """30 test files in one folder, some in a sub folder, and files with a fault."""
    pytester.makeini("[pytest]\n")
    pytester.makeconftest(_COUNTER)
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).resolve().parents[1]))
    pkg = pytester.mkdir("t")
    for i in range(_FILES):
        (pkg / f"test_{i:02d}.py").write_text(_BODY.replace("{n}", str(i)), encoding="ascii")
    (pkg / "sub").mkdir()
    (pkg / "sub" / "test_s.py").write_text(_BODY.replace("{n}", "s"), encoding="ascii")
    (pkg / "helper.py").write_text("def test_helper(): pass\n", encoding="ascii")
    (pkg / "broken.py").write_text("raise RuntimeError('broken on purpose')\n", encoding="ascii")
    return pytester


def _run(tree, *args, hook=True):
    plugin = ("-p", _HOOK) if hook else ()
    return tree.runpytest_subprocess("-p", "no:cacheprovider", "-p", "no:randomly", *plugin, *args)


def _line(result, word):
    return next(line for line in result.outlines if line.startswith(word)).split()[1:]


def _names(count, step=1):
    return [f"t/test_{i:02d}.py" for i in range(0, count * step, step)]


def test_ten_named_files_build_100_module_nodes_not_300(tree):
    result = _run(tree, "--collect-only", "-q", "-s", *_names(10))
    assert result.ret == 0
    assert _line(result, "MODULES") == ["100"]


def test_pytest_still_needs_the_hook(tree):
    result = _run(tree, "--collect-only", "-q", "-s", *_names(10), hook=False)
    built = int(_line(result, "MODULES")[0])
    assert built > 100, (
        f"pytest {pytest.__version__} builds {built} module nodes for 10 named files of {_FILES} "
        "without the hook: pytest issue 15187 is fixed. Delete tests/_named_files_only.py, its "
        "line in the rootdir conftest.py and this file (S144-R-220).")


def test_pytest_never_asks_about_a_named_path(tree):
    """The hook keeps the named paths anyway; this names the contract it rests on."""
    result = _run(tree, "--collect-only", "-q", "-s", "t/test_03.py", "t/sub/test_s.py", hook=False)
    asked = _line(result, "ASKED")
    assert "test_04.py" in asked, (
        f"pytest {pytest.__version__} no longer calls pytest_ignore_collect for the unnamed "
        "neighbours of a named file: tests/_named_files_only.py has no effect (S144-R-220).")
    assert not {"test_03.py", "test_s.py", "sub", "t"} & set(asked), (
        f"pytest {pytest.__version__} now calls pytest_ignore_collect for a path named on the "
        "command line: re-check tests/_named_files_only.py (S144-R-220).")


_CASES = {
    "one file": ["t/test_05.py"],
    "many, not in name order": [*reversed(_names(9, step=3)), "t/sub/test_s.py", "t/test_01.py"],
    "a file twice": ["t/test_05.py", "t/test_02.py", "t/test_05.py"],
    "a file twice, kept": ["--keep-duplicates", "t/test_05.py", "t/test_02.py", "t/test_05.py"],
    "test ids": ["t/test_05.py::TestC::test_in_class", "t/test_02.py", "t/test_04.py::test_p[b]"],
    "a folder": ["t"],
    "a folder and a file": ["t/sub", "t/test_02.py"],
    "a file and its folder": ["t/test_02.py", "t"],
    "nothing named": [],
    "a file pytest does not match": ["t/helper.py", "t/test_02.py"],
    "a missing file": ["t/test_02.py", "t/test_nope.py"],
    "a missing test": ["t/test_02.py::test_nope", "t/test_03.py"],
    "a file with a fault": ["t/test_02.py", "t/broken.py", "t/test_03.py"],
    "an ignored file": ["--ignore=t/test_02.py", "t/test_02.py", "t/test_03.py"],
    "a deselected test": ["--deselect=t/test_02.py::test_2", "t/test_02.py", "t/test_03.py"],
    "an argument file": ["@list.txt"],
    "module names": ["--pyargs", "t/test_02.py"],
    "a path with ..": ["t/sub/../test_02.py", "t/test_03.py"],
}


def _visible(result):
    """The output without the counters and the run time."""
    return [re.sub(r" in \d[\d.]*s.*", "", line) for line in result.outlines
            if not line.startswith(("MODULES", "ASKED"))]


@pytest.mark.parametrize("case", list(_CASES))
def test_the_same_tests_in_the_same_order_and_the_same_messages(tree, case):
    (tree.path / "list.txt").write_text("\n".join(_names(12)) + "\n", encoding="ascii")
    with_hook = _run(tree, "--collect-only", "-q", *_CASES[case])
    without = _run(tree, "--collect-only", "-q", *_CASES[case], hook=False)
    assert with_hook.ret == without.ret
    assert _visible(with_hook) == _visible(without)
    assert with_hook.errlines == without.errlines


def test_a_missing_file_still_ends_with_a_usage_error(tree):
    result = _run(tree, "t/test_02.py", "t/test_nope.py")
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    result.stderr.fnmatch_lines(["ERROR: file or directory not found: t/test_nope.py"])


@pytest.mark.parametrize("workers", _WORKERS, ids=["one process", "two workers"][:len(_WORKERS)])
def test_a_run_reports_the_same_tests(tree, workers):
    names = [*_names(6, step=4), "t/sub/test_s.py"]
    ids = [sorted(line.split(" ")[-1] for line in _run(tree, "-rA", *workers, *names, hook=hook).outlines
                  if line.startswith("PASSED "))
           for hook in (True, False)]
    assert ids[0] == ids[1]
    assert len(ids[0]) == 7 * 4


def test_last_failed_selects_the_same_tests(tree):
    (tree.path / "t" / "test_03.py").write_text("def test_f(): assert 0\ndef test_g(): pass\n",
                                                encoding="ascii")
    names = _names(6)
    assert tree.runpytest_subprocess(*names).ret == 1
    got = [tree.runpytest_subprocess(*plugin, "--lf", "--collect-only", "-q", *names)
           for plugin in (("-p", _HOOK), ())]
    assert _visible(got[0]) == _visible(got[1])
    assert "t/test_03.py::test_f" in got[0].outlines


def _config(folder, *args, pyargs=False):
    return SimpleNamespace(args=[str(a) for a in args], option=SimpleNamespace(pyargs=pyargs),
                           invocation_params=SimpleNamespace(dir=folder))


@pytest.fixture
def folder(tmp_path):
    for name in ("test_a.py", "test_b.py"):
        (tmp_path / name).write_text("", encoding="ascii")
    return tmp_path


def test_the_kept_paths_are_the_named_files_and_their_folders(folder):
    kept = named.named_paths(_config(folder, "test_a.py::test_x[a::b]"))
    assert kept == {folder / "test_a.py", *(folder / "test_a.py").parents}


def test_a_folder_module_names_or_no_name_switch_it_off(folder):
    assert named.named_paths(_config(folder)) is None
    assert named.named_paths(_config(folder, "test_a.py", folder)) is None
    assert named.named_paths(_config(folder, "test_a.py", pyargs=True)) is None
    assert named.named_paths(_config(folder, "test_a.py", "test_nope.py")) is None


def test_a_second_link_to_a_named_file_switches_it_off(folder):
    """On Windows pytest matches by file identity, so it collects both names."""
    os.link(folder / "test_a.py", folder / "test_c.py")
    assert named.named_paths(_config(folder, "test_a.py")) is None
    assert named.named_paths(_config(folder, "test_b.py")) is not None


def test_a_name_the_folder_does_not_list_switches_it_off(folder, monkeypatch):
    """A Windows short name (TEST_A~1.PY) opens the file, but the listing spells it out."""
    monkeypatch.setattr(named, "_listed", lambda parent: set())
    assert named.named_paths(_config(folder, "test_a.py")) is None


def test_the_rootdir_conftest_loads_it():
    import conftest as root_conftest
    assert _HOOK in root_conftest.pytest_plugins
