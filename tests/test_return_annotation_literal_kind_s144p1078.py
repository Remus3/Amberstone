r"""A return annotation names a type the function's own literal returns can satisfy (S144-P-1078).

Sibling of ``test_return_annotation_matches_returns_s144p1077.py`` (which pins ``-> None`` vs a value and a simple
type vs ``return None``). Two more shapes, both read straight off the AST of every tracked production ``.py`` file:

- A generator (the body holds ``yield`` / ``yield from``) annotated ``-> None`` or a plain value type
  (``int`` / ``str`` / ``bool`` / ``float`` / ``bytes`` / ``dict`` / ``list`` / ``tuple`` / ``set`` / ``Path``). Calling
  it returns a generator object, so the annotation is wrong for every caller and a type checker accepts a
  ``for`` over a ``-> None`` result only by reading the lie. Measured 2026-12-04 over 1098 files: zero.
- A function annotated ``-> int`` / ``float`` / ``bool`` / ``str`` / ``bytes`` / ``dict`` / ``list`` / ``tuple`` / ``set``
  with a ``return`` of a LITERAL of another kind (``return "x"`` under ``-> int``, ``return []`` under ``-> bool``,
  an f-string under ``-> bytes``). Scope is the bare-name annotation and the literal return: a subscripted
  (``list[int]``), quoted or attribute-spelled annotation, and a signed number (``return -1``), are not read. ``bool`` satisfies ``int`` and ``float``, ``int`` satisfies ``float`` (PEP 484
  numeric tower), nothing else crosses. A name, call or expression is never judged: only a literal states its
  kind on the page. Measured: zero.

Both baselines are EMPTY and stay empty. ``test_scanner_is_live`` proves each shape is reported and each legal
spelling is quiet, so an empty tree result is a claim about the tree and not about the pattern.
"""
from __future__ import annotations

import ast

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

_PLAIN_TYPES = frozenset(
    {"int", "str", "bool", "float", "bytes", "dict", "list", "tuple", "set", "Path"})
# annotation -> the literal kinds that satisfy it
_ACCEPTS: dict[str, frozenset[str]] = {
    "int": frozenset({"int", "bool"}),
    "float": frozenset({"float", "int", "bool"}),
    "bool": frozenset({"bool"}),
    "str": frozenset({"str"}),
    "bytes": frozenset({"bytes"}),
    "list": frozenset({"list"}),
    "dict": frozenset({"dict"}),
    "tuple": frozenset({"tuple"}),
    "set": frozenset({"set"}),
}
_OUT_OF_SCOPE_PREFIXES = ("tests/", "ops/fleet_kit/")

# file -> function names. Empty: the tree has no offender of either shape.
_GENERATOR_BASELINE: dict[str, tuple[str, ...]] = {}
_LITERAL_BASELINE: dict[str, tuple[str, ...]] = {}


def _in_scope(rel: str) -> bool:
    return not (rel.startswith(_OUT_OF_SCOPE_PREFIXES) or "/tests/" in rel)


def _own_nodes(fn: ast.AST, types: tuple[type, ...]) -> list[ast.AST]:
    """Nodes of ``types`` in ``fn``'s own body: nested functions, lambdas and classes are not entered."""
    out: list[ast.AST] = []
    stack = list(fn.body)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            continue
        if isinstance(node, types):
            out.append(node)
        stack.extend(ast.iter_child_nodes(node))
    return out


def _literal_kind(value: ast.AST | None) -> str | None:
    """The kind a ``return`` value states on the page, or None when it is not a literal."""
    if isinstance(value, ast.Constant):
        name = type(value.value).__name__
        return name if name in _ACCEPTS else None
    if isinstance(value, ast.JoinedStr):
        return "str"
    if isinstance(value, (ast.List, ast.ListComp)):
        return "list"
    if isinstance(value, (ast.Dict, ast.DictComp)):
        return "dict"
    if isinstance(value, ast.Tuple):
        return "tuple"
    if isinstance(value, (ast.Set, ast.SetComp)):
        return "set"
    return None


def scan_source(src: str) -> tuple[list[str], list[str]]:
    """(generators annotated None or a plain type, functions returning a literal their annotation refuses)."""
    generator_hits: list[str] = []
    literal_hits: list[str] = []
    for node in ast.walk(ast.parse(src)):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        ann = node.returns
        if _own_nodes(node, (ast.Yield, ast.YieldFrom)):
            if (isinstance(ann, ast.Constant) and ann.value is None) or (
                    isinstance(ann, ast.Name) and ann.id in _PLAIN_TYPES):
                generator_hits.append(node.name)
        if isinstance(ann, ast.Name) and ann.id in _ACCEPTS:
            for ret in _own_nodes(node, (ast.Return,)):
                kind = _literal_kind(ret.value)
                if kind is not None and kind not in _ACCEPTS[ann.id]:
                    literal_hits.append(node.name)
                    break
    return sorted(generator_hits), sorted(literal_hits)


def _tree_hits() -> tuple[dict[str, tuple[str, ...]], dict[str, tuple[str, ...]], int]:
    generator_out: dict[str, tuple[str, ...]] = {}
    literal_out: dict[str, tuple[str, ...]] = {}
    scanned = 0
    for path in repo_files(REPO_ROOT, ("*.py",)):
        rel = relative_posix(path)
        if not _in_scope(rel):
            continue
        scanned += 1
        generator_hits, literal_hits = scan_source(path.read_text(encoding="utf-8"))
        if generator_hits:
            generator_out[rel] = tuple(generator_hits)
        if literal_hits:
            literal_out[rel] = tuple(literal_hits)
    return generator_out, literal_out, scanned


def test_no_generator_is_annotated_none_or_a_plain_type():
    generator_out, _literal_out, scanned = _tree_hits()
    assert scanned > 500, f"walker reached only {scanned} production files - an empty walk reads as clean"
    assert generator_out == _GENERATOR_BASELINE


def test_no_function_returns_a_literal_its_annotation_refuses():
    _generator_out, literal_out, _scanned = _tree_hits()
    assert literal_out == _LITERAL_BASELINE


def test_scanner_is_live():
    flagged_generator = {
        "none": "def f() -> None:\n    yield 1\n",
        "list": "def f() -> list:\n    yield 1\n",
        "yield from": "def f() -> int:\n    yield from g()\n",
        "async": "async def f() -> None:\n    yield 1\n",
        "inside if": "def f() -> str:\n    if a:\n        yield 'x'\n",
    }
    for label, src in flagged_generator.items():
        assert scan_source(src)[0], label
    quiet_generator = {
        "iterator": "def f() -> Iterator[int]:\n    yield 1\n",
        "generator": "def f() -> Generator[int, None, None]:\n    yield 1\n",
        "no annotation": "def f():\n    yield 1\n",
        "nested generator": "def f() -> None:\n    def g():\n        yield 1\n    g()\n",
        "lambda yield": "def f() -> None:\n    h = lambda: (yield)\n",
        "plain function": "def f() -> list:\n    return [1]\n",
    }
    for label, src in quiet_generator.items():
        assert scan_source(src)[0] == [], label
    flagged_literal = {
        "str under int": "def f() -> int:\n    return 'x'\n",
        "list under bool": "def f() -> bool:\n    return []\n",
        "fstring under bytes": "def f() -> bytes:\n    return f'{a}'\n",
        "int under str": "def f() -> str:\n    return 0\n",
        "dict under list": "def f() -> list:\n    if a:\n        return 1\n    return {}\n",
        "float under int": "def f() -> int:\n    return 1.5\n",
        "int under bool": "def f() -> bool:\n    return 0\n",
        "comprehension": "def f() -> dict:\n    return [x for x in y]\n",
        "async": "async def f() -> int:\n    return 'x'\n",
    }
    for label, src in flagged_literal.items():
        assert scan_source(src)[1], label
    quiet_literal = {
        "bool under int": "def f() -> int:\n    return True\n",
        "int under float": "def f() -> float:\n    return 0\n",
        "same kind": "def f() -> str:\n    return 'x'\n",
        "fstring under str": "def f() -> str:\n    return f'{a}'\n",
        "none": "def f() -> int:\n    return None\n",
        "name": "def f() -> int:\n    return x\n",
        "call": "def f() -> int:\n    return len(x)\n",
        "optional": "def f() -> Optional[int]:\n    return 'x'\n",
        "union": "def f() -> int | str:\n    return 'x'\n",
        "nested": "def f() -> int:\n    def g():\n        return 'x'\n    return 1\n",
        "no annotation": "def f():\n    return 'x'\n",
        "dict literal": "def f() -> dict:\n    return {}\n",
    }
    for label, src in quiet_literal.items():
        assert scan_source(src)[1] == [], label
