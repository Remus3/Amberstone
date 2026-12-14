r"""No assertion in the tree is truthy by construction (S144-P-1089).

An ``assert`` whose test is true whatever the code under test does is a test that cannot fail: it reads green on a
broken tree. Ruff already covers some of these shapes and the lint bundles hold them at zero (PLW0129 an ``assert``
on a string literal, PLR0124 ``x == x``, SIM222 ``... or True``, F631 an ``assert`` on a tuple, PT015 / B011 the
always-FALSE side). Measured 2026-12-13 with ruff 0.17.3, ``ruff check --isolated --select ALL --preview`` over a
probe module: NO rule fires on any shape below, so a new one lands unseen.

- ``assert True`` / ``assert 1`` / ``assert b"x"`` - a truthy constant (a string constant is PLW0129's).
- ``assert [x]`` / ``assert {x}`` / ``assert {"k": x}`` - a non-empty list, set or dict display (a tuple is F631's).
- ``assert lambda: 0`` - a function object is always true.
- ``assert len(xs) >= 0`` / ``assert len(xs) > -1`` / ``assert 0 <= len(xs)`` - ``len`` never returns a negative.
- ``assert isinstance(x, object)`` - every Python value is an ``object``.
- ``assert pytest.approx(x)`` / ``assert approx(x)`` - the approx object is truthy; the comparison was dropped.
- The unittest spellings of the same: ``self.assertTrue(<any shape above>)`` and
  ``self.assertGreaterEqual(len(xs), 0)``.

The rule is read straight off the AST of every tracked ``.py`` (``tests/_repo_walk``) outside the vendored fleet kit
(``ops/fleet_kit/`` is MAIN's, byte-pinned, never edited here). Production code is in scope too: an ``assert`` there
that cannot fail is dead weight with a misleading message. Assertion text inside a string (an inner suite handed to
``pytester``, a probe source like the ones below) is not an AST node, so it is not read.

Measured 2026-12-13: 93890 ``assert`` statements across 5593 scanned modules, none of the ``assert`` shapes; the
unittest spellings found ONE, ``tests/test_comp_coverage.py`` ``test_shared_vulns_bounded`` asserting
``assertGreaterEqual(len(sv), 0)``. It now asserts what the lower side can actually get wrong: ``sv`` is a list and
names each vulnerability axis at most once (``core.comp_coverage.compute_team_coverage`` builds it one row per axis
of ``VULN_AXES``). The baseline is EMPTY and stays empty; ``test_scanner_is_live`` proves each shape is reported and each near-miss legal spelling is
quiet, so an empty tree result is a claim about the tree and not about the pattern.
"""
from __future__ import annotations

import ast

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

# file -> ((line, reason), ...). Empty: no assertion in the tree is truthy by construction.
_BASELINE: dict[str, tuple[tuple[int, str], ...]] = {}

_VENDORED_PREFIX = "ops/fleet_kit/"


def _is_len_call(node: ast.AST) -> bool:
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "len"
            and len(node.args) == 1 and not node.keywords)


def _int_const(node: ast.AST) -> int | float | None:
    """The numeric value of a literal like ``0``, ``-1`` or ``-1.5``; None for anything else."""
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        inner = _int_const(node.operand)
        return None if inner is None else -inner
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return node.value
    return None


def _len_floor_reason(left: ast.AST, op: ast.cmpop, right: ast.AST) -> str | None:
    """``len(x) >= n`` with n <= 0, ``len(x) > n`` with n < 0, and the mirrored spellings."""
    mirror = {ast.LtE: ast.GtE, ast.Lt: ast.Gt}
    if _is_len_call(right) and type(op) in mirror:
        left, right, op = right, left, mirror[type(op)]()
    if not _is_len_call(left):
        return None
    bound = _int_const(right)
    if bound is None:
        return None
    if (isinstance(op, ast.GtE) and bound <= 0) or (isinstance(op, ast.Gt) and bound < 0):
        return "len() is never negative"
    return None


def truthy_reason(test: ast.AST) -> str | None:
    """Why ``test`` is true whatever the program state, or None when it can be false."""
    if isinstance(test, ast.Constant):
        if isinstance(test.value, str):
            return None  # PLW0129 holds this one; not double-counted here
        return "truthy constant" if test.value else None
    if isinstance(test, (ast.List, ast.Set)):
        return "non-empty display" if test.elts else None
    if isinstance(test, ast.Dict):
        return "non-empty display" if test.keys else None
    if isinstance(test, ast.Lambda):
        return "a function object is always true"
    if isinstance(test, ast.Compare) and len(test.ops) == 1:
        return _len_floor_reason(test.left, test.ops[0], test.comparators[0])
    if isinstance(test, ast.Call):
        func = test.func
        if (isinstance(func, ast.Name) and func.id == "isinstance" and len(test.args) == 2
                and isinstance(test.args[1], ast.Name) and test.args[1].id == "object"):
            return "every value is an object"
        name = func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else ""
        if name == "approx":
            return "bare approx object - the comparison was dropped"
    return None


def scan_source(src: str) -> list[tuple[int, str]]:
    """(line, reason) for every assertion in ``src`` that cannot fail."""
    hits: list[tuple[int, str]] = []
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Assert):
            reason = truthy_reason(node.test)
            if reason:
                hits.append((node.lineno, reason))
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.args
              and not any(isinstance(a, ast.Starred) for a in node.args)):
            if node.func.attr == "assertTrue":
                reason = truthy_reason(node.args[0])
                if reason:
                    hits.append((node.lineno, f"assertTrue: {reason}"))
            elif node.func.attr == "assertGreaterEqual" and len(node.args) >= 2:
                reason = _len_floor_reason(node.args[0], ast.GtE(), node.args[1])
                if reason:
                    hits.append((node.lineno, f"assertGreaterEqual: {reason}"))
            elif node.func.attr == "assertGreater" and len(node.args) >= 2:
                reason = _len_floor_reason(node.args[0], ast.Gt(), node.args[1])
                if reason:
                    hits.append((node.lineno, f"assertGreater: {reason}"))
    return sorted(set(hits))


def _tree_hits() -> tuple[dict[str, tuple[tuple[int, str], ...]], int, int]:
    out: dict[str, tuple[tuple[int, str], ...]] = {}
    scanned = 0
    asserts = 0
    for path in repo_files(REPO_ROOT, ("*.py",)):
        rel = relative_posix(path)
        if rel.startswith(_VENDORED_PREFIX):
            continue
        scanned += 1
        src = path.read_text(encoding="utf-8")
        if "assert" not in src:
            continue
        asserts += sum(1 for node in ast.walk(ast.parse(src)) if isinstance(node, ast.Assert))
        hits = scan_source(src)
        if hits:
            out[rel] = tuple(hits)
    return out, scanned, asserts


def test_no_assertion_is_truthy_by_construction():
    out, scanned, asserts = _tree_hits()
    assert scanned > 2000, f"walker reached only {scanned} modules - an empty walk reads as clean"
    assert asserts > 10000, f"only {asserts} assert statements seen - the scanner or the walk went blind"
    assert out == _BASELINE


def test_scanner_is_live():
    flagged = {
        "assert True": "assert True\n",
        "assert 1": "assert 1\n",
        "assert 1.5": "assert 1.5\n",
        "assert bytes": "assert b'x'\n",
        "assert Ellipsis": "assert ...\n",
        "list display": "def t(x):\n    assert [x]\n",
        "set display": "def t(x):\n    assert {x}\n",
        "dict display": "def t(x):\n    assert {'k': x}\n",
        "lambda": "assert lambda: 0\n",
        "len ge 0": "def t(xs):\n    assert len(xs) >= 0\n",
        "len gt -1": "def t(xs):\n    assert len(xs) > -1\n",
        "len ge -3": "def t(xs):\n    assert len(xs) >= -3\n",
        "0 le len": "def t(xs):\n    assert 0 <= len(xs)\n",
        "-1 lt len": "def t(xs):\n    assert -1 < len(xs)\n",
        "len ge 0.0": "def t(xs):\n    assert len(xs) >= 0.0\n",
        "isinstance object": "def t(x):\n    assert isinstance(x, object)\n",
        "pytest.approx": "import pytest\ndef t(x):\n    assert pytest.approx(x)\n",
        "bare approx": "from pytest import approx\ndef t(x):\n    assert approx(x, rel=1e-3)\n",
        "with message": "def t(xs):\n    assert len(xs) >= 0, 'never fires'\n",
        "assertTrue True": "class T:\n    def test(self):\n        self.assertTrue(True)\n",
        "assertTrue list": "class T:\n    def test(self, x):\n        self.assertTrue([x], 'msg')\n",
        "assertTrue len": "class T:\n    def test(self, xs):\n        self.assertTrue(len(xs) >= 0)\n",
        "assertGreaterEqual len 0": "class T:\n    def test(self, xs):\n        self.assertGreaterEqual(len(xs), 0)\n",
        "assertGreater len -1": "class T:\n    def test(self, xs):\n        self.assertGreater(len(xs), -1)\n",
        "nested in a test": "def test_t(rows):\n    for r in rows:\n        if r:\n            assert True\n",
    }
    for label, src in flagged.items():
        assert scan_source(src), label
    quiet = {
        "real comparison": "def t(xs):\n    assert len(xs) >= 1\n",
        "len gt 0": "def t(xs):\n    assert len(xs) > 0\n",
        "len le 0": "def t(xs):\n    assert len(xs) <= 0\n",
        "0 lt len": "def t(xs):\n    assert 0 < len(xs)\n",
        "len ge name": "def t(xs, n):\n    assert len(xs) >= n\n",
        "two-arg len lookalike": "def t(xs):\n    assert my.len(xs) >= 0\n",
        "chained compare": "def t(xs):\n    assert 0 <= len(xs) <= 3\n",
        "falsy constant": "assert 0\n",
        "None": "assert None\n",
        "empty list": "assert []\n",
        "empty dict": "assert {}\n",
        "string constant (PLW0129)": "assert 'x'\n",
        "comprehension": "def t(xs):\n    assert [x for x in xs]\n",
        "isinstance real type": "def t(x):\n    assert isinstance(x, int)\n",
        "isinstance tuple with object": "def t(x):\n    assert isinstance(x, (int, str))\n",
        "approx compared": "import pytest\ndef t(x):\n    assert x == pytest.approx(1.0)\n",
        "assertTrue on a name": "class T:\n    def test(self, x):\n        self.assertTrue(x)\n",
        "assertTrue star": "class T:\n    def test(self, a):\n        self.assertTrue(*a)\n",
        "assertGreaterEqual real": "class T:\n    def test(self, xs):\n        self.assertGreaterEqual(len(xs), 1)\n",
        "assertion text in a string": "SUITE = '''\nassert True\nassert len(xs) >= 0\n'''\n",
        "assert name": "def t(x):\n    assert x\n",
    }
    for label, src in quiet.items():
        assert scan_source(src) == [], label
