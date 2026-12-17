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

S144-P-1092 added the shapes below, each measured unflagged by the same ruff run (``--select ALL --preview``; an
f-string with a literal part is PLW0129's and stays out):

- ``assert (x for x in xs)`` - a generator object is always true, even over an empty input.
- ``assert filter(...)`` / ``map`` / ``zip`` / ``iter`` / ``reversed`` / ``enumerate`` (the bare builtin name) - a
  lazy iterator object is always true; ``list(filter(...))`` or ``any(...)`` is the spelling that can fail.
- ``assert Path(p)`` / ``pathlib.PurePath(p)`` (any pathlib class), also joined with ``/`` - a path object is always
  true, so the ``.exists()`` / ``.is_file()`` call was dropped.
- ``assert re.compile(p)`` - a compiled pattern is always true; ``assert object()`` likewise.
- ``assert not None`` / ``not 0`` / ``not False`` / ``not ""`` / ``not []`` / ``not ()`` / ``not {}`` - a negated
  falsy literal.
- ``self.assertFalse(<falsy literal>)``, read as ``assert not <arg>``, and ``self.assertTrue(<any new shape>)``.

Measured 2026-12-13 after S144-P-1092: 93902 ``assert`` statements and 1527 ``assertFalse`` calls across 5595
scanned modules, no hit of any new shape, so ``_BASELINE`` stays empty.

The rule is read straight off the AST of every tracked ``.py`` (``tests/_repo_walk``) outside the vendored fleet kit
(``ops/fleet_kit/`` is MAIN's, byte-pinned, never edited here). Production code is in scope too: an ``assert`` there
that cannot fail is dead weight with a misleading message. Assertion text inside a string (an inner suite handed to
``pytester``, a probe source like the ones below) is not an AST node, so it is not read.

Measured 2026-12-13: 93890 ``assert`` statements across 5593 scanned modules, none of the ``assert`` shapes; the
unittest spellings found ONE, ``tests/test_comp_coverage.py`` ``test_shared_vulns_bounded`` asserting
``assertGreaterEqual(len(sv), 0)``. It now asserts what the lower side can actually get wrong: ``sv`` is a list and
names each vulnerability axis at most once (``core.comp_coverage.compute_team_coverage`` builds it one row per axis
of ``VULN_AXES``). ``_BASELINE`` is EMPTY and stays empty; ``test_scanner_is_live`` proves each shape is reported and each near-miss legal spelling is
quiet, so an empty tree result is a claim about the tree and not about the pattern.
"""
from __future__ import annotations

import ast

from tests._census_doc_counts import beyond_kept, local_counts, running_counts, stale_counts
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


# S144-P-1092: builtins whose result is a lazy iterator object, true even over an empty input (the py2 list habit).
_LAZY_ITERATOR_BUILTINS = frozenset({"filter", "map", "zip", "iter", "reversed", "enumerate"})
_PATH_CLASSES = frozenset({"Path", "PurePath", "PosixPath", "WindowsPath", "PurePosixPath", "PureWindowsPath"})


def _is_path_object(node: ast.AST) -> bool:
    """``Path(...)`` / ``pathlib.Path(...)`` (any pathlib class), or such an object joined with ``/``."""
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        return _is_path_object(node.left)
    if not isinstance(node, ast.Call):
        return False
    func = node.func
    if isinstance(func, ast.Name):
        return func.id in _PATH_CLASSES
    return (isinstance(func, ast.Attribute) and func.attr in _PATH_CLASSES
            and isinstance(func.value, ast.Name) and func.value.id == "pathlib")


def _is_falsy_literal(node: ast.AST) -> bool:
    """None / False / 0 / "" / b"" or an empty list, tuple or dict display: false whatever the state."""
    if isinstance(node, ast.Constant):
        return not node.value
    if isinstance(node, (ast.List, ast.Tuple)):
        return not node.elts
    if isinstance(node, ast.Dict):
        return not node.keys
    return False


def truthy_reason(test: ast.AST) -> str | None:
    """Why ``test`` is true whatever the program state, or None when it can be false."""
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        return "negated falsy literal" if _is_falsy_literal(test.operand) else None
    if isinstance(test, ast.GeneratorExp):
        return "a generator object is always true"
    if _is_path_object(test):
        return "a pathlib object is always true - the .exists() / .is_file() call was dropped"
    if isinstance(test, ast.Constant):
        if isinstance(test.value, str):
            return None  # PLW0129 holds this one; not double-counted here
        return "truthy constant" if test.value else None
    if isinstance(test, (ast.List, ast.Set, ast.Dict)):
        items = test.keys if isinstance(test, ast.Dict) else test.elts
        return "non-empty display" if items else None
    if isinstance(test, ast.Lambda):
        return "a function object is always true"
    if isinstance(test, ast.Compare) and len(test.ops) == 1:
        return _len_floor_reason(test.left, test.ops[0], test.comparators[0])
    if isinstance(test, ast.Call):
        return _call_reason(test)
    return None


def _call_reason(call: ast.Call) -> str | None:
    """Why the call's result is true whatever the program state, or None when it can be false."""
    func = call.func
    if (isinstance(func, ast.Name) and func.id == "isinstance" and len(call.args) == 2
            and isinstance(call.args[1], ast.Name) and call.args[1].id == "object"):
        return "every value is an object"
    name = func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else ""
    if name == "approx":
        return "bare approx object - the comparison was dropped"
    if isinstance(func, ast.Name) and func.id in _LAZY_ITERATOR_BUILTINS:
        return f"{func.id}() returns an iterator object, always true even when empty"
    if isinstance(func, ast.Name) and func.id == "object" and not call.args and not call.keywords:
        return "a bare object() is always true"
    if (isinstance(func, ast.Attribute) and func.attr == "compile" and isinstance(func.value, ast.Name)
            and func.value.id == "re"):
        return "a compiled pattern is always true - the match call was dropped"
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
            elif node.func.attr == "assertFalse":
                # assertFalse(x) passes exactly when ``not x`` is true (S144-P-1092)
                reason = truthy_reason(ast.UnaryOp(op=ast.Not(), operand=node.args[0]))
                if reason:
                    hits.append((node.lineno, f"assertFalse: {reason}"))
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
        # S144-P-1092 shapes
        "generator expression": "def t(xs):\n    assert (x for x in xs if x)\n",
        "filter": "def t(xs):\n    assert filter(None, xs)\n",
        "map": "def t(xs):\n    assert map(str, xs)\n",
        "zip": "def t(xs):\n    assert zip(xs, xs)\n",
        "iter": "def t(xs):\n    assert iter(xs)\n",
        "reversed": "def t(xs):\n    assert reversed(xs)\n",
        "enumerate": "def t(xs):\n    assert enumerate(xs)\n",
        "object()": "assert object()\n",
        "Path(p)": "from pathlib import Path\ndef t(p):\n    assert Path(p)\n",
        "pathlib.PurePath(p)": "import pathlib\ndef t(p):\n    assert pathlib.PurePath(p)\n",
        "Path(p) / name": "from pathlib import Path\ndef t(p):\n    assert Path(p) / 'x.json'\n",
        "re.compile": "import re\ndef t(p):\n    assert re.compile(p)\n",
        "not None": "assert not None\n",
        "not 0": "assert not 0\n",
        "not False": "assert not False\n",
        "not empty string": "assert not ''\n",
        "not empty list": "assert not []\n",
        "not empty tuple": "assert not ()\n",
        "not empty dict": "assert not {}\n",
        "assertTrue filter": "class T:\n    def test(self, xs):\n        self.assertTrue(filter(None, xs))\n",
        "assertFalse None": "class T:\n    def test(self):\n        self.assertFalse(None)\n",
        "assertFalse empty list": "class T:\n    def test(self):\n        self.assertFalse([], 'msg')\n",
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
        # S144-P-1092 near misses
        "list comprehension": "def t(xs):\n    assert [x for x in xs]\n",
        "any over a generator": "def t(xs):\n    assert any(x for x in xs)\n",
        "list(filter(...))": "def t(xs):\n    assert list(filter(None, xs))\n",
        "next(iter(...))": "def t(xs):\n    assert next(iter(xs))\n",
        "method named filter": "def t(qs):\n    assert qs.filter(a=1)\n",
        "Path(p).exists()": "from pathlib import Path\ndef t(p):\n    assert Path(p).exists()\n",
        "Path compared": "from pathlib import Path\ndef t(p, q):\n    assert Path(p) == q\n",
        "other module Path": "import mylib\ndef t(p):\n    assert mylib.Path(p)\n",
        "re.compile(...).match": "import re\ndef t(p, s):\n    assert re.compile(p).match(s)\n",
        "re.match": "import re\ndef t(p, s):\n    assert re.match(p, s)\n",
        "object with args": "def t(x):\n    assert object(x)\n",
        "not a name": "def t(x):\n    assert not x\n",
        "not 1": "assert not 1\n",
        "not a non-empty list": "def t(x):\n    assert not [x]\n",
        "assertFalse a name": "class T:\n    def test(self, x):\n        self.assertFalse(x)\n",
        "assertFalse True": "class T:\n    def test(self):\n        self.assertFalse(True)\n",
        "assertFalse star": "class T:\n    def test(self, a):\n        self.assertFalse(*a)\n",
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
