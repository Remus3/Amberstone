r"""No test body holds an ``assert`` inside ``contextlib.suppress(<broad>)`` (S144-P-1080).

``AssertionError`` is an ``Exception``. A test that writes::

    with contextlib.suppress(Exception):
        assert thing_is_right()

passes whether or not ``thing_is_right()`` holds: the failed assert is swallowed by the context manager meant for
a production error. It is the ``with`` sibling of the try/except trap pinned by
``tests/test_no_assert_swallowed_by_broad_except_s144p1079.py`` (that guard reads ``ast.Try`` only, so a
``suppress`` block is invisible to it). ``suppress(BaseException)`` and ``suppress(AssertionError)`` swallow it too.

The rule, read straight off the AST of every tracked test file (``tests/``, any ``*/tests/`` tree, ``tools/tests/``):
a ``with`` / ``async with`` statement with a ``suppress(...)`` item naming ``Exception`` / ``BaseException`` /
``AssertionError`` (any dotted spelling, any position in the argument list) whose OWN body (nested functions,
lambdas and classes are not entered) holds an ``assert``. A ``suppress`` of a NARROW type (``OSError``,
``FileNotFoundError``) cannot swallow an assert and is quiet; so is a broad ``suppress`` whose body holds no
assert, and an assert placed after the block.

Measured 2026-12-04 over every tracked test file: zero offenders. ``_BASELINE`` is EMPTY and stays empty;
``test_scanner_is_live`` proves each shape is reported and each legal spelling is quiet, so an empty tree result is
a claim about the tree and not about the pattern.
"""
from __future__ import annotations

import ast

from tests._census_doc_counts import beyond_kept, local_counts, running_counts, stale_counts
from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

_SWALLOWING = frozenset({"Exception", "BaseException", "AssertionError"})

# file -> (function name, line of the with). Empty: the tree has no offender.
_BASELINE: dict[str, tuple[tuple[str, int], ...]] = {}


def _is_test_file(rel: str) -> bool:
    return rel.startswith("tests/") or "/tests/" in rel


def _is_broad_suppress(expr: ast.expr) -> bool:
    """True for ``suppress(...)`` / ``contextlib.suppress(...)`` naming a type that swallows an assert."""
    if not isinstance(expr, ast.Call):
        return False
    if ast.unparse(expr.func).rsplit(".", 1)[-1] != "suppress":
        return False
    return any(ast.unparse(a).rsplit(".", 1)[-1] in _SWALLOWING for a in expr.args)


def _own_nodes(root_nodes: list[ast.stmt], types: tuple[type, ...]) -> list[ast.AST]:
    """Nodes of ``types`` under ``root_nodes``; nested functions, lambdas and classes are not entered."""
    out: list[ast.AST] = []
    stack: list[ast.AST] = list(root_nodes)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            continue
        if isinstance(node, types):
            out.append(node)
        stack.extend(ast.iter_child_nodes(node))
    return out


def scan_source(src: str) -> list[tuple[str, int]]:
    """(enclosing function name, with line) for every broad suppress block whose body holds an assert."""
    hits: list[tuple[str, int]] = []
    for fn in ast.walk(ast.parse(src)):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for node in _own_nodes(fn.body, (ast.With, ast.AsyncWith)):
            if not any(_is_broad_suppress(item.context_expr) for item in node.items):
                continue
            if _own_nodes(node.body, (ast.Assert,)):
                hits.append((fn.name, node.lineno))
    return sorted(set(hits))


def _tree_hits() -> tuple[dict[str, tuple[tuple[str, int], ...]], int]:
    out: dict[str, tuple[tuple[str, int], ...]] = {}
    scanned = 0
    for path in repo_files(REPO_ROOT, ("*.py",)):
        rel = relative_posix(path)
        if not _is_test_file(rel):
            continue
        scanned += 1
        hits = scan_source(path.read_text(encoding="utf-8"))
        if hits:
            out[rel] = tuple(hits)
    return out, scanned


def test_no_test_assert_is_swallowed_by_a_broad_suppress():
    out, scanned = _tree_hits()
    assert scanned > 500, f"walker reached only {scanned} test files - an empty walk reads as clean"
    assert out == _BASELINE


def test_scanner_is_live():
    flagged = {
        "suppress Exception": "def t():\n    with suppress(Exception):\n        assert x\n",
        "contextlib.suppress": "def t():\n    with contextlib.suppress(Exception):\n        assert x\n",
        "BaseException": "def t():\n    with suppress(BaseException):\n        assert x\n",
        "AssertionError": "def t():\n    with suppress(AssertionError):\n        assert x\n",
        "tuple args, broad second": "def t():\n    with suppress(OSError, Exception):\n        assert x\n",
        "attribute spelling": "def t():\n    with suppress(builtins.Exception):\n        assert x\n",
        "assert nested in if": "def t():\n    with suppress(Exception):\n        if a:\n            assert x\n",
        "second item suppresses": "def t():\n    with open(p) as f, suppress(Exception):\n        assert x\n",
        "async with": "async def t():\n    async with suppress(Exception):\n        assert x\n",
        "in a method": "class C:\n    def t(self):\n        with suppress(Exception):\n            assert x\n",
        "nested with": "def t():\n    with suppress(Exception):\n        with other():\n            assert x\n",
    }
    for label, src in flagged.items():
        assert scan_source(src), label
    quiet = {
        "narrow type": "def t():\n    with suppress(OSError):\n        assert x\n",
        "narrow tuple": "def t():\n    with suppress(OSError, KeyError):\n        assert x\n",
        "no assert in body": "def t():\n    with suppress(Exception):\n        run()\n",
        "assert after the block": "def t():\n    with suppress(Exception):\n        run()\n    assert x\n",
        "assert in nested def": (
            "def t():\n    with suppress(Exception):\n        def g():\n            assert x\n"),
        "not a suppress": "def t():\n    with other(Exception):\n        assert x\n",
        "pytest.raises": "def t():\n    with pytest.raises(Exception):\n        assert x\n",
        "plain with": "def t():\n    with open(p) as f:\n        assert x\n",
        "suppress no args": "def t():\n    with suppress():\n        assert x\n",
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
