"""S144-D-618 - ``_decimal_past_int_cap`` skips its MRO walk for the plain types.

S144-D-615 made every non-Decimal input walk the real MRO (through
``type.__dict__`` descriptors) to find its ``__int__`` owner, about 7x the
earlier per-call cost, on every int / float / str level any DS leaf reads.
Each of those plain types answers None (no type owns ``Decimal.__int__``), so
an identity check returns None first. Identity, not ``in (...)``: a tuple
membership test calls ``==``, and a metaclass ``__eq__`` must never run
(``test_level_decimal_subclass_s144d615.test_metaclass_hook_is_never_consulted``).

The helper's 19 copies stay AST-identical (the S144-D-616 guard), so checking
each copy here checks the one shape.
"""

from __future__ import annotations

import ast
import importlib
import time
from decimal import Decimal

import pytest

from agents.daemon_slayer.tests.test_decimal_cap_copies_identical_s144d616 import (
    _copies,
)

_FAST = ("int", "float", "bool", "str")


def _helpers():
    out = {}
    for mod in sorted(_copies()):
        m = importlib.import_module(f"agents.daemon_slayer.{mod}")
        out[mod] = m._decimal_past_int_cap
    return out


HELPERS = _helpers()


def test_every_copy_is_covered():
    assert len(HELPERS) == 19, sorted(HELPERS)


def _is_fast_path(node: ast.stmt) -> bool:
    """``if cls is int or cls is float or ...: return None``, exactly."""
    if not isinstance(node, ast.If) or node.orelse:
        return False
    test = node.test
    if not (isinstance(test, ast.BoolOp) and isinstance(test.op, ast.Or)):
        return False
    names = []
    for cmp in test.values:
        if not (
            isinstance(cmp, ast.Compare)
            and isinstance(cmp.left, ast.Name) and cmp.left.id == "cls"
            and len(cmp.ops) == 1 and isinstance(cmp.ops[0], ast.Is)
            and isinstance(cmp.comparators[0], ast.Name)
        ):
            return False
        names.append(cmp.comparators[0].id)
    body = node.body
    return (
        tuple(names) == _FAST
        and len(body) == 1
        and isinstance(body[0], ast.Return)
        and isinstance(body[0].value, ast.Constant)
        and body[0].value.value is None
    )


@pytest.mark.parametrize("mod", sorted(_copies()))
def test_fast_path_runs_before_the_mro_walk(mod):
    """Right after ``cls = type(level)``, before any ``type.__dict__`` read."""
    fn = _copies()[mod]
    body = [s for s in fn.body
            if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant))]
    assert ast.unparse(body[0]) == "cls = type(level)", mod
    assert _is_fast_path(body[1]), (mod, ast.unparse(body[1]))
    walk = ast.unparse(body[2])
    assert walk.startswith("if cls is not Decimal:") and "__mro__" in walk, mod


class _IntSub(int):
    pass


class _StrSub(str):
    __slots__ = ()


PLAIN = [0, 18, -3, 10 ** 400, 7.9, float("inf"), float("nan"), True, False,
         "18", "1e10000000", ""]


@pytest.mark.parametrize("value", PLAIN, ids=repr)
@pytest.mark.parametrize("mod", sorted(HELPERS))
def test_plain_types_answer_none(mod, value):
    assert HELPERS[mod](value) is None


@pytest.mark.parametrize("mod", sorted(HELPERS))
def test_non_fast_types_still_walk_and_answer_as_before(mod):
    """Subclasses of the plain types and other types keep the walk's answer."""
    fn = HELPERS[mod]
    assert fn(_IntSub(5)) is None
    assert fn(_StrSub("1e10000000")) is None
    assert fn(None) is None
    assert fn(b"1e10000000") is None
    assert fn(Decimal("1e10000000")) == float("inf")
    assert fn(Decimal("-1e4300")) == float("-inf")
    assert fn(Decimal("1e4299")) is None


def _best_of(fn, value, n=20000, rounds=5) -> float:
    best = float("inf")
    for _ in range(rounds):
        t = time.perf_counter()
        for _ in range(n):
            fn(value)
        best = min(best, time.perf_counter() - t)
    return best


class _OwnInt:
    """Owns ``__int__`` in its own dict: the walk stops at its first class,
    exactly as it does for ``int`` without the fast path."""

    def __int__(self) -> int:
        return 5


def test_fast_path_is_cheaper_than_the_walk():
    """An int never pays the MRO walk a same-length walk still pays.

    Without the fast path an int and ``_OwnInt`` walk the same one step (no
    exception on either), so they cost about the same; with it the int is
    measured about 10x cheaper. Best-of-5 timings and a 2x bound, so a loaded
    box does not flake it.
    """
    fn = HELPERS["combo"]
    assert fn(_OwnInt()) is None
    assert 2 * _best_of(fn, 18) < _best_of(fn, _OwnInt())
