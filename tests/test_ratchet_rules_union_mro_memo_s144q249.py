"""S144-Q-249: tools/ratchet_rules_union.py `_mro` is memoised per index.

Before the fix `_mro` recomputed every base's order on every call, uncached, so a lattice where each class has two
bases that share their own bases cost 2**depth walks (a 20-deep diamond: about a million). The fix keeps each
class's computed order in its `_Index`, keyed by id(class), so each class is walked once per index.

A cached order is reused only when the walk could not differ: the reader's cycle guard (`stack`) makes the order of
a class inside a cyclic hierarchy depend on where the walk entered, so each entry records the classes its walk
checked and the guard set it saw over them. These tests are timing-free: they count the recursive walks, and they
check the memoised order against Python's own `__mro__` and against the pre-fix uncached reader.
"""
from __future__ import annotations

import ast

import pytest

from tools import ratchet_rules_union as rru

_WALK_CAP = 5000   # a linear walk of a 20-deep lattice needs about 100; the pre-fix walk needs about 2**21


def _reference_mro(cls: ast.ClassDef, index: rru._Index, stack: frozenset[int] = frozenset()) -> list[object]:
    """The pre-fix, uncached `_mro`, verbatim, as the oracle the memoised one must agree with."""
    if id(cls) in stack:
        return [cls]
    seqs: list[list[object]] = []
    bases: list[object] = []
    for base in cls.bases:
        found = rru._base_class(base.id, cls, index) if isinstance(base, ast.Name) else None
        entry: object = found if found is not None else ("opaque", id(base))
        seqs.append(_reference_mro(found, index, stack | {id(cls)}) if found is not None else [entry])
        bases.append(entry)
    merged = rru._c3_merge([*seqs, bases])
    if merged is None:
        merged = [entry for seq in seqs for entry in seq]
    return [cls, *merged]


def _index(source: str) -> tuple[ast.Module, rru._Index]:
    tree = ast.parse(source)
    return tree, rru._index(tree, rru._owners(tree))


def _classes(tree: ast.Module) -> list[ast.ClassDef]:
    return [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]


def _names(order: list[object]) -> list[str]:
    return [e.name if isinstance(e, ast.ClassDef) else "<opaque>" for e in order]


def _diamond(depth: int, root: str = "class D0:\n    pass\n") -> str:
    """D_k has bases A_k and B_k, each of which has the single base D_(k-1): every level shares its base."""
    lines = [root]
    for k in range(1, depth + 1):
        lines.append(f"class A{k}(D{k - 1}):\n    pass\n")
        lines.append(f"class B{k}(D{k - 1}):\n    pass\n")
        lines.append(f"class D{k}(A{k}, B{k}):\n    pass\n")
    return "".join(lines)


def _top(tree: ast.Module, name: str) -> ast.ClassDef:
    return next(c for c in _classes(tree) if c.name == name)


@pytest.fixture
def walks(monkeypatch):
    """Count every recursive MRO walk (the public `_mro` and, if the module has one, its memoised walker)."""
    count = {"n": 0}

    def wrap(fn):
        def counted(*args, **kwargs):
            count["n"] += 1
            if count["n"] > _WALK_CAP:
                raise AssertionError(f"more than {_WALK_CAP} MRO walks: the order is not memoised")
            return fn(*args, **kwargs)
        return counted

    for name in ("_mro", "_mro_walk"):
        if hasattr(rru, name):
            monkeypatch.setattr(rru, name, wrap(getattr(rru, name)))
    return count


def test_a_20_deep_diamond_lattice_walks_each_class_a_bounded_number_of_times(walks):
    tree, index = _index(_diamond(20))
    order = rru._mro(_top(tree, "D20"), index)
    assert len(order) == 61
    assert walks["n"] <= 4 * 61   # each class walked once, plus one cache lookup per edge


def test_the_memoised_order_is_pythons_own_mro_on_the_diamond_lattice():
    source = _diamond(20)
    tree, index = _index(source)
    namespace: dict[str, object] = {}
    exec(compile(source, "<lattice>", "exec"), namespace)
    for name in ("D20", "A20", "B7", "D1", "D0"):
        expected = [c.__name__ for c in namespace[name].__mro__ if c is not object]
        assert _names(rru._mro(_top(tree, name), index)) == expected


def test_a_second_lookup_on_the_same_index_is_served_from_the_cache(walks):
    tree, index = _index(_diamond(20))
    first = rru._mro(_top(tree, "D20"), index)
    before = walks["n"]
    second = rru._mro(_top(tree, "D20"), index)
    assert second == first
    assert walks["n"] - before <= 2


def test_mutating_a_returned_order_does_not_corrupt_the_cache():
    tree, index = _index(_diamond(3))
    top = _top(tree, "D3")
    expected = list(rru._mro(top, index))
    got = rru._mro(top, index)
    got.clear()
    assert rru._mro(top, index) == expected
    assert rru._mro(_top(tree, "D2"), index) == _reference_mro(_top(tree, "D2"), index)


def test_a_self_referring_redefinition_under_a_deep_lattice_stays_linear(walks):
    # `class D0: ...` then `class D0(D0): ...` is valid Python; the reader resolves the bare base name to the last
    # D0, i.e. to itself, so the cycle guard fires at the bottom of every path. The lattice above it must still be
    # walked once per class: the guard hit is inside each walk, so it does not make the cached order entry-dependent.
    root = "class D0:\n    pass\nclass D0(D0):\n    pass\n"
    tree, index = _index(_diamond(20, root=root))
    walks["n"] = 0
    rru._mro(_top(tree, "D20"), index)
    assert walks["n"] <= 4 * 62
    # The uncached oracle is itself exponential, so the order is checked on a 10-deep copy of the same shape.
    small_tree, small_index = _index(_diamond(10, root=root))
    for name in ("D10", "A10", "D3", "D0"):
        cls = next(c for c in reversed(_classes(small_tree)) if c.name == name)
        assert rru._mro(cls, small_index) == _reference_mro(cls, small_index), name


_HIERARCHIES = {
    "two_class_cycle": "class A(B):\n    pass\nclass B(A):\n    pass\n",
    "self_cycle": "class A(A):\n    pass\n",
    "cycle_under_a_diamond": (
        "class C(E):\n    pass\nclass E(C):\n    pass\n"
        "class L(C):\n    pass\nclass R(E):\n    pass\nclass T(L, R):\n    pass\nclass U(R, L):\n    pass\n"
    ),
    "three_class_cycle_entered_anywhere": (
        "class X(Y):\n    pass\nclass Y(Z):\n    pass\nclass Z(X):\n    pass\n"
        "class P(X, Z):\n    pass\nclass Q(Y):\n    pass\n"
    ),
    "inconsistent_order_falls_back": (
        "class O1:\n    pass\nclass O2:\n    pass\n"
        "class M1(O1, O2):\n    pass\nclass M2(O2, O1):\n    pass\nclass Bad(M1, M2):\n    pass\n"
    ),
    "opaque_and_dotted_bases": (
        "import unittest\nclass Base(unittest.TestCase):\n    pass\nclass Mix(object):\n    pass\n"
        "class T(Base, Mix, Missing):\n    pass\nclass U(T, Mix):\n    pass\n"
    ),
    "classes_nested_in_a_class_body": (
        "class Outer:\n    class Meta:\n        pass\n    class Child(Meta):\n        pass\n"
        "class Meta(Outer):\n    pass\n"
    ),
    "same_name_in_two_scopes": (
        "class K:\n    pass\n"
        "def f():\n    class K(K):\n        pass\n    class J(K):\n        pass\n"
        "class J(K):\n    pass\n"
    ),
}


@pytest.mark.parametrize("name", sorted(_HIERARCHIES))
@pytest.mark.parametrize("order", ["forward", "reverse"])
def test_the_memoised_order_matches_the_uncached_reader_for_every_class_and_entry_order(name, order):
    # One index per case, every class asked in turn, so a later lookup is served from what an earlier one cached;
    # both visiting orders, so a cycle member cached when the walk entered elsewhere is asked directly too.
    tree, index = _index(_HIERARCHIES[name])
    classes = _classes(tree)
    if order == "reverse":
        classes.reverse()
    for cls in classes:
        assert _names(rru._mro(cls, index)) == _names(_reference_mro(cls, index)), cls.name
        assert rru._mro(cls, index) == _reference_mro(cls, index), cls.name


def test_the_cache_belongs_to_one_index():
    tree_a, index_a = _index("class A:\n    pass\nclass B(A):\n    pass\n")
    tree_b, index_b = _index("class A:\n    pass\nclass B:\n    pass\n")
    assert _names(rru._mro(_top(tree_a, "B"), index_a)) == ["B", "A"]
    assert _names(rru._mro(_top(tree_b, "B"), index_b)) == ["B"]
    assert _names(rru._mro(_top(tree_a, "B"), index_a)) == ["B", "A"]


def test_an_inherited_self_call_still_resolves_through_the_memoised_order():
    source = _diamond(12) + (
        "class D0x:\n    pass\n"
        "class Top(D12):\n    def test_x(self):\n        self._r(1)\n"
    ) + "class D0(D0x):\n    def _r(self, args):\n        return args\n"
    tree = ast.parse(source)
    index = rru._index(tree, rru._owners(tree))
    call = next(n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                and n.func.attr == "_r")
    found = rru._callee(call, index)
    assert found is not None
    assert index.method_class[id(found)].name == "D0"
