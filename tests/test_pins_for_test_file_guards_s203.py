"""S203 C25 E: a new or changed test file selects the guards that judge every test file.

A slice that added a test file turned test_skip_condition_hygiene.py and
test_no_environ_in_assert_operands.py red, and tools/census_pins_for.py named
neither. Such a guard is found in its own source: it lists .py files over a tree
and starts in a test folder or knows a word only test code has.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import census_pins_for as cpf

REPO = Path(__file__).resolve().parent.parent
# Each one has been red for, or was written against, a fault in a new test file.
_KNOWN = {
    "tests/test_asyncio_isolation_guard.py",
    "tests/test_atomic_write_fault_injection_is_portable.py",
    "tests/test_no_assert_swallowed_by_broad_except_s144p1079.py",
    "tests/test_no_environ_in_assert_operands.py",
    "tests/test_no_misnamed_test_module_s144p1086.py",
    "tests/test_no_process_wide_stdlib_fakes_rm801.py",
    "tests/test_no_uncollected_test_class_s144p1084.py",
    "tests/test_pytest_marks_are_registered_s144p1090.py",
    "tests/test_requirements_currency_rm515.py",
    "tests/test_skip_condition_hygiene.py",
    "tests/test_xfail_markers_are_strict_s144p1087.py",
}


def _select(*paths: str) -> set[str]:
    return set(cpf.select(paths, root=REPO, base="HEAD"))


@pytest.mark.parametrize("touched", [
    "tests/test_repo_walk.py",
    "agents/daemon_slayer/tests/test_no_cwd_relative_paths.py",
    "tests/_repo_walk.py",  # a helper is judged too
])
def test_a_touched_test_file_selects_the_guards_on_test_files(touched: str) -> None:
    assert _select(touched) >= _KNOWN


def test_a_touched_production_file_does_not() -> None:
    assert not _KNOWN & _select("tools/census_pins_for.py")


def test_a_census_is_left_to_its_own_rule() -> None:
    """S101 counts asserts over the tree: it is named when a count moves, not for every test file."""
    picked = {path.name for path in cpf.test_scans(REPO)}
    assert not {name for name in picked if name in cpf._TREE_PINS or "census" in name or "ratchet" in name}


@pytest.mark.parametrize("source", [
    'TESTS = ROOT / "tests"\nfor p in TESTS.rglob("*.py"):\n    ast.parse(p.read_text())\n',
    'for p in repo_files(ROOT / "tests", ("*.py",)):\n    p.read_text()\n',
    'for p in repo_files(ROOT, ("*.py",)):\n    isinstance(node, ast.Assert)\n',
    'for d, _, names in os.walk(base):\n    [n for n in names if n.startswith("test_")]\n',
    'out = run(["git", "ls-files"])\nPS = [p for p in out if p.startswith("tests/") and p.endswith(".py")]\n',
    'out = run(["git", "ls-files", "-z"])\nBAD = node.attr == "importorskip"\n',
])
def test_a_guard_on_test_files_is_known_by_its_source(source: str) -> None:
    assert cpf.scans_tests(source)


@pytest.mark.parametrize("source", [
    'for p in repo_files(ROOT, ("*.py",)):\n    assert "retired_name" not in p.read_text()\n',
    'PS = [p for p in repo_files(ROOT, ("*.py",)) if not p.startswith("tests/")]\n',
    'def test_one():\n    assert node.attr == "xfail"\n',  # lists nothing
    'for p in (ROOT / "core").glob("*.py"):\n    p.read_text()\n',
])
def test_a_guard_on_something_else_is_not(source: str) -> None:
    assert not cpf.scans_tests(source)


def test_an_empty_comparison_says_that_nothing_was_compared(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cpf, "changed_paths", lambda _base, _root: [])
    assert cpf.main(["--base", "HEAD", "--root", str(REPO)]) == 0
    out, err = capsys.readouterr()
    assert out == "", "the list on stdout stays clean for $(...)"
    assert "no file differs from the merge base with HEAD" in err
    assert "--base <the commit it started from>" in err
    assert cpf.main(["--no-rules", "--root", str(REPO), "tools/stop_claim_gate.py"]) == 0
    assert capsys.readouterr().err == ""
