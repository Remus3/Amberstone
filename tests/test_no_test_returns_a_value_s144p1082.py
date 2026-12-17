r"""No collected test function returns a value (S144-P-1082).

A test that ends in ``return check()`` instead of ``assert check()`` PASSES whatever ``check()`` returns. pytest
treats a non-None return as a mistake but only WARNS about it: measured 2026-12-13 on pytest 9.2.0, a module holding
``def test_x(): return False`` reports ``1 passed, 2 warnings`` (``PytestReturnNotNoneWarning``, "Did you mean to use
``assert`` instead of ``return``?"), and this repo's ``pytest.ini`` sets no ``filterwarnings`` that would turn it
into an error. ``unittest`` is the same: a ``TestCase`` method returning a value only raises a
``DeprecationWarning``. So the test is green while it checks nothing - the same vacuous-pass class as an assert a
broad ``except`` swallows (S144-P-1079), reached by a different keyword.

The rule, read straight off the AST of every tracked test module (``test_*.py`` / ``*_test.py`` under ``tests/``,
any ``*/tests/`` tree, ``tools/tests/``, ``oss/*/tests/``), using pytest's default collection names (``pytest.ini``
overrides none of them): a module-level function named ``test*``, or a method named ``test*`` of a module-level
class named ``Test*`` or a class with a base (a ``unittest.TestCase`` subclass), nested classes included, holds a
``return`` with a value other than ``None`` in its OWN body (nested functions, lambdas and classes are not entered:
a helper or callback defined inside a test may return what it likes). A function decorated as a fixture is not a
test and is skipped - pytest 9.2 does not collect a ``@pytest.fixture`` named ``test_*`` (two ratchet modules hold
one, ``test_code_counts``, and it returns its counts by design).

Measured 2026-12-13 over every tracked test module: zero offenders. ``_BASELINE`` is EMPTY and stays empty;
``test_scanner_is_live`` proves each shape is reported and each legal spelling is quiet, so an empty tree result is
a claim about the tree and not about the pattern.
"""
from __future__ import annotations

import ast

from tests._census_doc_counts import beyond_kept, local_counts, running_counts, stale_counts
from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

# file -> ((test name, line of the return), ...). Empty: the tree has no offender.
_BASELINE: dict[str, tuple[tuple[str, int], ...]] = {}


def _is_test_module(rel: str) -> bool:
    if not (rel.startswith("tests/") or "/tests/" in rel):
        return False
    name = rel.rsplit("/", 1)[-1]
    return name.startswith("test_") or name.endswith("_test.py")


def _is_fixture(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    for dec in fn.decorator_list:
        target = dec.func if isinstance(dec, ast.Call) else dec
        if ast.unparse(target).rsplit(".", 1)[-1] == "fixture":
            return True
    return False


def _value_returns(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> list[int]:
    """Lines of the function's own ``return <value>`` statements, ``return None`` excluded."""
    lines: list[int] = []
    stack: list[ast.AST] = list(fn.body)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            continue
        returns_none = isinstance(node, ast.Return) and (
            node.value is None or (isinstance(node.value, ast.Constant) and node.value.value is None))
        if isinstance(node, ast.Return) and not returns_none:
            lines.append(node.lineno)
        stack.extend(ast.iter_child_nodes(node))
    return lines


def _collected_tests(body: list[ast.stmt], *, in_class: bool) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
    out: list[ast.FunctionDef | ast.AsyncFunctionDef] = []
    for node in body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name.startswith("test") and not _is_fixture(node):
                out.append(node)
        elif isinstance(node, ast.ClassDef) and (node.name.startswith("Test") or node.bases or in_class):
            out.extend(_collected_tests(node.body, in_class=True))
    return out


def scan_source(src: str) -> list[tuple[str, int]]:
    """(test name, return line) for every collected test function that returns a value."""
    hits = [(fn.name, line)
            for fn in _collected_tests(ast.parse(src).body, in_class=False)
            for line in _value_returns(fn)]
    return sorted(set(hits))


def _tree_hits() -> tuple[dict[str, tuple[tuple[str, int], ...]], int]:
    out: dict[str, tuple[tuple[str, int], ...]] = {}
    scanned = 0
    for path in repo_files(REPO_ROOT, ("*.py",)):
        rel = relative_posix(path)
        if not _is_test_module(rel):
            continue
        scanned += 1
        hits = scan_source(path.read_text(encoding="utf-8"))
        if hits:
            out[rel] = tuple(hits)
    return out, scanned


def test_no_collected_test_returns_a_value():
    out, scanned = _tree_hits()
    assert scanned > 500, f"walker reached only {scanned} test modules - an empty walk reads as clean"
    assert out == _BASELINE


def test_scope_names_test_modules_only():
    assert _is_test_module("tests/test_x.py")
    assert _is_test_module("tests/rc2_l3/test_x.py")
    assert _is_test_module("tools/tests/test_x.py")
    assert _is_test_module("oss/win32_atomic_io/tests/x_test.py")
    assert not _is_test_module("tests/_repo_walk.py")
    assert not _is_test_module("tests/conftest.py")
    assert not _is_test_module("tools/test_like_name.py")


def test_scanner_is_live():
    flagged = {
        "return False": "def test_t():\n    return False\n",
        "return a call": "def test_t():\n    return check()\n",
        "return in a branch": "def test_t():\n    if a:\n        return x == 1\n    assert y\n",
        "async": "async def test_t():\n    return await check()\n",
        "Test class method": "class TestC:\n    def test_t(self):\n        return self.ok\n",
        "TestCase subclass": "class Checks(unittest.TestCase):\n    def test_t(self):\n        return 1\n",
        "nested Test class": "class TestA:\n    class TestB:\n        def test_t(self):\n            return 1\n",
        "bare test prefix": "def testing_t():\n    return 0\n",
        "non-fixture decorator": "@pytest.mark.slow\ndef test_t():\n    return 1\n",
        "return in a loop": "def test_t():\n    for x in xs:\n        return x\n",
    }
    for label, src in flagged.items():
        assert scan_source(src), label
    quiet = {
        "bare return": "def test_t():\n    if a:\n        return\n    assert x\n",
        "return None": "def test_t():\n    return None\n",
        "helper not named test": "def check():\n    return 1\n",
        "nested helper returns": "def test_t():\n    def g():\n        return 1\n    assert g() == 1\n",
        "lambda returns": "def test_t():\n    f = lambda: 1\n    assert f() == 1\n",
        "nested class method": "def test_t():\n    class H:\n        def test_m(self):\n            return 1\n    assert H\n",
        "fixture named test_": "@pytest.fixture\ndef test_counts():\n    return {}\n",
        "fixture call form": "@pytest.fixture(scope='module')\ndef test_counts():\n    return {}\n",
        "bare fixture import": "@fixture\ndef test_counts():\n    return {}\n",
        "plain helper class": "class Helper:\n    def test_t(self):\n        return 1\n",
        "assert only": "def test_t():\n    assert x\n",
    }
    for label, src in quiet.items():
        assert scan_source(src) == [], label


def test_the_docstring_restates_no_count_of_the_baseline() -> None:
    """S144-Q-194 slice 14 (S144-P-1120): the docstring names ``_BASELINE`` and restates no count of it.

    Read through the shared detector, and through ``local_counts`` for the ratchet's own nouns
    (findings, hits, modules, rows), so any other count fails.
    """
    doc = __doc__ or ""
    qualifiers = ("production", "test")
    assert "``_BASELINE``" in doc, "the docstring must point at the dict that holds the baseline"
    stale = beyond_kept(stale_counts(doc, qualifiers=qualifiers), ())
    assert not stale, f"the docstring restates a count (drop it, name the dict): {stale}"
    running = running_counts(doc)
    assert not running, f"the docstring carries a running count parenthetical (drop it, name the dict): {running}"
    nouns = ("findings?", "hits?", "modules?", "rows?")
    local = beyond_kept(local_counts(doc, nouns, qualifiers), ())
    assert not local, f"the docstring restates a count of findings, hits, modules or rows: {local}"
