r"""A function's return annotation does not contradict its own ``return`` statements.

Two shapes, both read straight off the AST of every tracked production ``.py`` file:

- ``-> None`` on a function that returns a value. ``tools/run_phase2_smoke.py`` ``main`` was the one case in the
  tree (measured 2026-12-04): annotated ``-> None``, ends in ``return 0 if result.wasSuccessful() else 1`` and is
  fed to ``sys.exit`` - so the documented "returns 0 on all tests passing" contract was typed as "returns nothing".
  A type checker reads the annotation, a reader trusts it, and the exit code is the whole point of the script.
- ``-> int`` / ``str`` / ``bool`` / ``float`` / ``bytes`` / ``dict`` / ``list`` / ``tuple`` / ``set`` / ``Path`` on a
  function with a bare ``return`` or ``return None``. Measured: zero in the tree.

``return call(...)`` and ``return await call(...)`` are NOT flagged under ``-> None``: handing back another
``-> None`` function's result is legal typing (``agents/_supervisor_http.py`` routes do it), and the callee's own
annotation is what this guard checks. Nested functions, lambdas and classes are not entered when collecting a
function's own returns.

Both baselines are EMPTY and stay empty. ``test_scanner_is_live`` proves each shape is reported and each legal
spelling is quiet, so an empty tree result is a claim about the tree and not about the pattern.
"""
from __future__ import annotations

import ast

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

_SIMPLE_RETURN_TYPES = frozenset(
    {"int", "str", "bool", "float", "bytes", "dict", "list", "tuple", "set", "Path"})
_OUT_OF_SCOPE_PREFIXES = ("tests/", "ops/fleet_kit/")

# file -> function names. Empty: the one offender (run_phase2_smoke.main) was re-annotated in the same slice.
_NONE_BASELINE: dict[str, tuple[str, ...]] = {}
_SIMPLE_BASELINE: dict[str, tuple[str, ...]] = {}


def _in_scope(rel: str) -> bool:
    return not (rel.startswith(_OUT_OF_SCOPE_PREFIXES) or "/tests/" in rel)


def _own_returns(fn: ast.AST) -> list[ast.Return]:
    out: list[ast.Return] = []
    stack = list(fn.body)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            continue
        if isinstance(node, ast.Return):
            out.append(node)
        stack.extend(ast.iter_child_nodes(node))
    return out


def _is_none(value: ast.AST | None) -> bool:
    return value is None or (isinstance(value, ast.Constant) and value.value is None)


def scan_source(src: str) -> tuple[list[str], list[str]]:
    """(``-> None`` functions returning a value, simple-typed functions returning None) in ``src``."""
    none_hits: list[str] = []
    simple_hits: list[str] = []
    for node in ast.walk(ast.parse(src)):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        ann = node.returns
        returns = _own_returns(node)
        if isinstance(ann, ast.Constant) and ann.value is None:
            if any(not _is_none(r.value) and not isinstance(r.value, (ast.Call, ast.Await))
                   for r in returns):
                none_hits.append(node.name)
        elif (isinstance(ann, ast.Name) and ann.id in _SIMPLE_RETURN_TYPES
              and any(_is_none(r.value) for r in returns)):
            simple_hits.append(node.name)
    return sorted(none_hits), sorted(simple_hits)


def _tree_hits() -> tuple[dict[str, tuple[str, ...]], dict[str, tuple[str, ...]], int]:
    none_out: dict[str, tuple[str, ...]] = {}
    simple_out: dict[str, tuple[str, ...]] = {}
    scanned = 0
    for path in repo_files(REPO_ROOT, ("*.py",)):
        rel = relative_posix(path)
        if not _in_scope(rel):
            continue
        scanned += 1
        none_hits, simple_hits = scan_source(path.read_text(encoding="utf-8"))
        if none_hits:
            none_out[rel] = tuple(none_hits)
        if simple_hits:
            simple_out[rel] = tuple(simple_hits)
    return none_out, simple_out, scanned


def test_no_none_annotated_function_returns_a_value():
    none_out, _simple_out, scanned = _tree_hits()
    assert scanned > 500, f"walker reached only {scanned} production files - an empty walk reads as clean"
    assert none_out == _NONE_BASELINE


def test_no_simple_annotated_function_returns_none():
    _none_out, simple_out, _scanned = _tree_hits()
    assert simple_out == _SIMPLE_BASELINE


def test_scanner_is_live():
    flagged_none = {
        "int constant": "def main() -> None:\n    return 0\n",
        "conditional": "def main() -> None:\n    return 0 if ok else 1\n",
        "name": "def f() -> None:\n    x = 1\n    return x\n",
        "async": "async def f() -> None:\n    return 1\n",
        "inside if": "def f() -> None:\n    if a:\n        return 'x'\n",
    }
    for label, src in flagged_none.items():
        assert scan_source(src)[0], label
    quiet_none = {
        "bare return": "def f() -> None:\n    return\n",
        "return None": "def f() -> None:\n    return None\n",
        "return call": "def f() -> None:\n    return g()\n",
        "return await": "async def f() -> None:\n    return await g()\n",
        "nested function": "def f() -> None:\n    def g():\n        return 1\n    g()\n",
        "lambda": "def f() -> None:\n    h = lambda: 1\n    return\n",
        "no annotation": "def f():\n    return 1\n",
        "int annotation": "def f() -> int:\n    return 1\n",
    }
    for label, src in quiet_none.items():
        assert scan_source(src) == ([], []), label
    flagged_simple = {
        "int bare": "def f() -> int:\n    if a:\n        return\n    return 1\n",
        "str None": "def f() -> str:\n    return None\n",
        "dict None": "def f() -> dict:\n    return None\n",
    }
    for label, src in flagged_simple.items():
        assert scan_source(src)[1], label
    quiet_simple = {
        "optional": "def f() -> Optional[int]:\n    return None\n",
        "union": "def f() -> int | None:\n    return None\n",
        "value": "def f() -> int:\n    return 0\n",
        "nested None": "def f() -> int:\n    def g():\n        return None\n    return 1\n",
    }
    for label, src in quiet_simple.items():
        assert scan_source(src)[1] == [], label
