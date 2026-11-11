"""S144-P-688 - ``matchup._can_full_combo`` annotates the tuple it really returns.

The mana gate returns ``(can_full_combo, casts_allowed, gate_ran)`` since S144-D-185 and its
caller unpacks three names, but the return annotation still read ``tuple[bool, int]``. The
check is on the AST so the DS engine is never imported: every ``return`` of the function is a
tuple literal, all of one arity, and the annotation names exactly that many elements.
"""
from __future__ import annotations

import ast

from tests._repo_walk import REPO_ROOT

_SRC = REPO_ROOT / "agents" / "daemon_slayer" / "matchup.py"


def _function() -> ast.FunctionDef:
    tree = ast.parse(_SRC.read_text(encoding="utf-8"))
    found = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_can_full_combo"]
    assert len(found) == 1, "matchup._can_full_combo must exist exactly once"
    return found[0]


def _own_returns(fn: ast.FunctionDef) -> list[ast.Return]:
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


def test_every_return_is_a_tuple_of_one_arity():
    returns = _own_returns(_function())
    assert len(returns) >= 3, "the scan found almost no returns"
    arities = set()
    for r in returns:
        assert isinstance(r.value, ast.Tuple), f"line {r.lineno}: a non-tuple return"
        arities.add(len(r.value.elts))
    assert arities == {3}, arities


def test_return_annotation_names_the_same_arity():
    fn = _function()
    ann = fn.returns
    assert isinstance(ann, ast.Subscript), "the return annotation must be tuple[...]"
    assert isinstance(ann.value, ast.Name) and ann.value.id == "tuple"
    assert isinstance(ann.slice, ast.Tuple)
    assert len(ann.slice.elts) == 3, ast.unparse(ann)
    assert [ast.unparse(e) for e in ann.slice.elts] == ["bool", "int", "bool"]


def test_summary_line_ends_in_a_period():
    doc = ast.get_docstring(_function())
    assert doc and doc.splitlines()[0].rstrip().endswith("."), doc
