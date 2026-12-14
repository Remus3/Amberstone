r"""No test-tree module holds tests under a file name pytest never collects (S144-P-1086).

pytest collects a module only when its file name matches ``python_files``, and ``pytest.ini`` keeps the default
(``test_*.py`` and ``*_test.py``). Measured 2026-12-13 on pytest 9.2.0 in a scratch tree: seven files under
``tests/`` each holding ``def test_ok(): pass`` - ``test_a.py``, ``a_test.py``, ``check_b.py``, ``tests_c.py``,
``testd.py``, ``conftest.py`` and ``__init__.py`` - and ``pytest tests --collect-only`` reported ``2 tests
collected``. The other five are dropped with NO output: no warning, no skip, no error. Naming such a file
explicitly (``pytest tests/check_b.py``) does collect it (``1 passed``), so the author who wrote and ran the file
saw it green, and every directory run since - the gated whole suite included - never ran it at all. A test that no run collects is zero signal that reads as a passing one.

The rule, read off the AST of every tracked ``.py`` in a test tree (under ``tests/``, any ``*/tests/`` tree such as
``agents/daemon_slayer/tests/``, ``tools/tests/`` and ``oss/*/tests/``, and ``agents/agent3_testing/suite/``): a
file whose name is NOT ``test_*.py`` / ``*_test.py`` must not define, at module level, a function named ``test*``
(a ``@pytest.fixture`` is not a test and is skipped), or a class named ``Test*`` or with a base (a
``unittest.TestCase`` subclass) that holds a ``test*`` method. ``conftest.py`` and ``__init__.py`` are in scope:
pytest collects tests from neither. A module that holds shared test bodies on purpose must say so in
``_BASELINE``, with the test module that imports them; there is none today.

The sibling half - a correctly named module inside a directory ``norecursedirs`` prunes - is already pinned by
``tests/test_pytest_collect_isolation.py::test_no_real_test_directory_is_excluded``.

Measured 2026-12-13 over every tracked test-tree ``.py``: zero offenders. ``_BASELINE`` is EMPTY;
``test_scanner_is_live`` proves each shape is reported and each legal spelling is quiet, so an empty tree result
is a claim about the tree and not about the pattern.
"""
from __future__ import annotations

import ast

from tests._census_doc_counts import beyond_kept, local_counts, running_counts, stale_counts
from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

# file -> names of the uncollected tests it defines. Empty: the tree has no offender.
_BASELINE: dict[str, tuple[str, ...]] = {}


def _in_test_tree(rel: str) -> bool:
    return rel.startswith(("tests/", "agents/agent3_testing/suite/")) or "/tests/" in rel


def _is_collected_name(rel: str) -> bool:
    name = rel.rsplit("/", 1)[-1]
    return name.startswith("test_") or name.endswith("_test.py")


def _is_fixture(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    for dec in fn.decorator_list:
        target = dec.func if isinstance(dec, ast.Call) else dec
        if ast.unparse(target).rsplit(".", 1)[-1] == "fixture":
            return True
    return False


def scan_source(src: str) -> list[str]:
    """Names of the module-level tests a file would hold if pytest collected it."""
    hits: list[str] = []
    for node in ast.parse(src).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name.startswith("test") and not _is_fixture(node):
                hits.append(node.name)
        elif (isinstance(node, ast.ClassDef) and (node.name.startswith("Test") or node.bases)
              and any(isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                      and item.name.startswith("test") for item in node.body)):
            hits.append(node.name)
    return sorted(set(hits))


def _tree_hits() -> tuple[dict[str, tuple[str, ...]], int, int]:
    out: dict[str, tuple[str, ...]] = {}
    scanned = misnamed = 0
    for path in repo_files(REPO_ROOT, ("*.py",)):
        rel = relative_posix(path)
        if not _in_test_tree(rel):
            continue
        scanned += 1
        if _is_collected_name(rel):
            continue
        misnamed += 1
        hits = scan_source(path.read_text(encoding="utf-8"))
        if hits:
            out[rel] = tuple(hits)
    return out, scanned, misnamed


def test_no_test_module_hides_behind_an_uncollected_name():
    out, scanned, misnamed = _tree_hits()
    assert scanned > 500, f"walker reached only {scanned} test-tree files - an empty walk reads as clean"
    assert misnamed > 20, f"only {misnamed} non-test_ names (conftest / helpers) - the name filter is suspect"
    assert out == _BASELINE


def test_scope_and_name_rule():
    assert _in_test_tree("tests/check_x.py")
    assert _in_test_tree("tests/rc2_l3/helpers.py")
    assert _in_test_tree("agents/daemon_slayer/tests/x.py")
    assert _in_test_tree("tools/tests/x.py")
    assert _in_test_tree("oss/win32_atomic_io/tests/x.py")
    assert _in_test_tree("agents/agent3_testing/suite/x.py")
    assert not _in_test_tree("tools/pytest_guard.py")
    assert not _in_test_tree("core/test_like.py")
    assert _is_collected_name("tests/test_x.py")
    assert _is_collected_name("tests/x_test.py")
    assert not _is_collected_name("tests/conftest.py")
    assert not _is_collected_name("tests/__init__.py")
    assert not _is_collected_name("tests/tests_x.py")
    assert not _is_collected_name("tests/testx.py")
    assert not _is_collected_name("tests/check_x.py")


def test_scanner_is_live():
    flagged = {
        "test function": "def test_t():\n    assert x\n",
        "bare test prefix": "def testing_t():\n    assert x\n",
        "async": "async def test_t():\n    assert x\n",
        "marked test": "@pytest.mark.slow\ndef test_t():\n    assert x\n",
        "Test class": "class TestC:\n    def test_t(self):\n        assert x\n",
        "TestCase subclass": "class Checks(unittest.TestCase):\n    def test_t(self):\n        assert x\n",
    }
    for label, src in flagged.items():
        assert scan_source(src), label
    quiet = {
        "helper function": "def check():\n    assert x\n",
        "fixture named test_": "@pytest.fixture\ndef test_counts():\n    return {}\n",
        "fixture call form": "@pytest.fixture(scope='module')\ndef test_counts():\n    return {}\n",
        "plain helper class": "class Helper:\n    def test_t(self):\n        assert x\n",
        "Test class with no test methods": "class TestData:\n    rows = ()\n",
        "nested test function": "def helper():\n    def test_t():\n        assert x\n    return test_t\n",
        "constant named test": "test_rows = ()\n",
    }
    for label, src in quiet.items():
        assert scan_source(src) == [], label


def test_the_docstring_restates_no_count_of_the_baseline() -> None:
    """S144-Q-194 slice 14 (S144-P-1120): the docstring names ``_BASELINE`` and restates no count of it.

    The count it keeps is dated: the 2026-12-13 scratch-tree measurement's "seven files".
    Read through the shared detector, and through ``local_counts`` for the ratchet's own nouns
    (findings, hits, modules, rows), so any other count fails.
    """
    doc = __doc__ or ""
    qualifiers = ("production", "test")
    assert "``_BASELINE``" in doc, "the docstring must point at the dict that holds the baseline"
    stale = beyond_kept(stale_counts(doc, qualifiers=qualifiers), ("seven files",))
    assert not stale, f"the docstring restates a count (drop it, name the dict): {stale}"
    running = running_counts(doc)
    assert not running, f"the docstring carries a running count parenthetical (drop it, name the dict): {running}"
    nouns = ("findings?", "hits?", "modules?", "rows?")
    local = beyond_kept(local_counts(doc, nouns, qualifiers), ())
    assert not local, f"the docstring restates a count of findings, hits, modules or rows: {local}"
