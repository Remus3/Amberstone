"""S144-Q-246: four binding defects in tools/ratchet_rules_union.py the S144-Q-244 verifier named.

(a) ``_method_kind`` read only a bare-Name decorator, so ``@builtins.classmethod`` / ``@builtins.staticmethod`` read
    as a plain method. (b) ``cls._plain(...)`` against a plain method skipped its ``self`` parameter, but a plain
    function reached through the class receives nothing implicitly. (c) The class index ignored class-body nesting, so
    a class nested in another class's body answered a bare-name lookup Python never makes, and two nested classes of
    one name in different outer classes collided. (d) The ``self.`` fallback was the last def of that name anywhere in
    the file; it now follows the in-file bases of the class, then a name only one in-file method carries.

Each case is a synthetic source that resolved wrong before the fix (the select either read as unresolved or took
another helper's flags) and right after it. The live extraction over the ratchet files is unchanged by the fix,
measured as a before / after diff of ``collect()`` in the S144-Q-246 cycle report; the S144-Q-238 tests pin it.
"""
from __future__ import annotations

import ast

from tools import ratchet_rules_union as rru

_PLAIN = rru.Group(False, None, ())
_PREVIEW = rru.Group(True, None, ())


# The flag literal is assembled here, never written whole, so this file is not itself read as a ruff ratchet by
# rru.ratchet_files (which would then require it to contribute a rule).
_ISO = "'--" + "isolated'"


def _groups_by_rule(source: str) -> dict[str, set]:
    occurrences, unresolved = rru.extract_source(source.replace("ISO", _ISO), rru.known_codes())
    assert unresolved == []
    by_rule: dict[str, set] = {}
    for group, rules in occurrences:
        for rule in rules:
            by_rule.setdefault(rule, set()).add(group)
    return by_rule


def test_a_dotted_builtins_decorator_is_read_as_classmethod_or_staticmethod():
    # (a) `@builtins.classmethod` passes cls implicitly on `T._run('F401')`; `@builtins.staticmethod def _c(cls)`
    # passes nothing on `self._c('RUF005')`, so 'RUF005' binds to the parameter NAMED cls. Before the fix both read as
    # plain methods: 'F401' went to cls and _c's cls was skipped, so both selects read as unresolved.
    source = (
        "import builtins\n"
        "import subprocess\n"
        "class T:\n"
        "    @builtins.classmethod\n"
        "    def _run(cls, rules):\n"
        "        return subprocess.run(['ruff', 'check', ISO, '--select', rules, '.'])\n"
        "    @builtins.staticmethod\n"
        "    def _c(cls):\n"
        "        return subprocess.run(['ruff', 'check', ISO, '--select', cls, '.'])\n"
        "    def test_a(self):\n"
        "        T._run('F401')\n"
        "        self._c('RUF005')\n"
    )
    assert set(_groups_by_rule(source)) == {"F401", "RUF005"}


def test_a_dotted_decorator_of_another_module_is_not_a_method_kind():
    # Positive control for (a): only the builtins module's names count.
    for deco in ("functools.cache", "other.classmethod", "other.staticmethod"):
        fn = ast.parse(f"class T:\n    @{deco}\n    def f(cls):\n        pass\n").body[0].body[0]
        assert rru._method_kind(fn) is None, deco


def test_a_plain_method_called_through_cls_passes_self_explicitly():
    # (b) `cls._plain(cls(), 'F401')`: a plain function reached through the class receives nothing implicitly, so
    # cls() binds to self and 'F401' to rules. Before the fix self was skipped, cls() went to rules and the select
    # read as unresolved.
    source = (
        "import subprocess\n"
        "class T:\n"
        "    def _plain(self, rules):\n"
        "        return subprocess.run(['ruff', 'check', ISO, '--select', rules, '.'])\n"
        "    @classmethod\n"
        "    def run_all(cls):\n"
        "        cls._plain(cls(), 'F401')\n"
    )
    assert set(_groups_by_rule(source)) == {"F401"}


def test_a_self_call_of_a_plain_method_still_skips_self():
    # Positive control for (b): `self._plain('B')` passes the instance implicitly.
    source = (
        "import subprocess\n"
        "class T:\n"
        "    def _plain(self, rules):\n"
        "        return subprocess.run(['ruff', 'check', ISO, '--select', rules, '.'])\n"
        "    def test_a(self):\n"
        "        self._plain('B')\n"
    )
    assert set(_groups_by_rule(source)) == {"B"}


def test_a_class_nested_in_a_class_body_does_not_answer_a_bare_name_lookup():
    # (c) Inside a method of Outer the bare name Inner is the module-level class: a class body is not an enclosing
    # scope for its methods. Before the fix both classes sat at scope 0 under the short name, the nested one (defined
    # later) won, and F401 took its --preview.
    source = (
        "import subprocess\n"
        "class Inner:\n"
        "    def _run(self, args):\n"
        "        return subprocess.run(['ruff', 'check', ISO, *args])\n"
        "class Outer:\n"
        "    class Inner:\n"
        "        def _run(self, args):\n"
        "            return subprocess.run(['ruff', 'check', ISO, '--preview', *args])\n"
        "    def test_a(self):\n"
        "        Inner._run(Inner(), ['--select', 'F401'])\n"
    )
    assert _groups_by_rule(source)["F401"] == {_PLAIN}


def test_two_nested_classes_of_one_name_keep_their_own_methods():
    # Same root as (c): A.Meta and B.Meta were one key (scope 0, "Meta"), so self._r inside A.Meta reached B.Meta's
    # _r and PLR0402 lost its --preview.
    source = (
        "import subprocess\n"
        "class A:\n"
        "    class Meta:\n"
        "        def _r(self, args):\n"
        "            return subprocess.run(['ruff', 'check', ISO, '--preview', *args])\n"
        "        def test_a(self):\n"
        "            self._r(['--select', 'PLR0402'])\n"
        "class B:\n"
        "    class Meta:\n"
        "        def _r(self, args):\n"
        "            return subprocess.run(['ruff', 'check', ISO, *args])\n"
        "        def test_b(self):\n"
        "            self._r(['--select', 'F401'])\n"
    )
    by_rule = _groups_by_rule(source)
    assert by_rule["PLR0402"] == {_PREVIEW}
    assert by_rule["F401"] == {_PLAIN}


def test_an_inherited_self_call_follows_the_in_file_base_not_the_last_def():
    # (d) TestC inherits _ruff from Base through Mid. Before the fix the fallback was the LAST def named _ruff in the
    # file (Other._ruff, --preview), so F401 took a flag its ratchet never passes.
    source = (
        "import subprocess\n"
        "class Base:\n"
        "    def _ruff(self, args):\n"
        "        return subprocess.run(['ruff', 'check', ISO, *args])\n"
        "class Mid(Base):\n"
        "    pass\n"
        "class TestC(Mid):\n"
        "    def test_c(self):\n"
        "        self._ruff(['--select', 'F401'])\n"
        "class Other:\n"
        "    def _ruff(self, args):\n"
        "        return subprocess.run(['ruff', 'check', ISO, '--preview', *args])\n"
        "    def test_o(self):\n"
        "        self._ruff(['--select', 'B'])\n"
    )
    by_rule = _groups_by_rule(source)
    assert by_rule["F401"] == {_PLAIN}
    assert by_rule["B"] == {_PREVIEW}


def _attr_calls(source: str) -> tuple[dict[str, ast.Call], rru._Index]:
    tree = ast.parse(source)
    index = rru._index(tree, rru._owners(tree))
    calls = {c.func.attr: c for c in ast.walk(tree) if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute)}
    return calls, index


def test_a_self_call_with_no_in_file_base_is_bound_only_by_a_unique_method_name():
    # (d) With no in-file base to follow, a method name only one in-file class defines is still followed (a mixin
    # composed outside the file), but a name two classes define is ambiguous and binds to neither, never to one
    # chosen by file order. A module-level function is not a method, so it never answers a self. call.
    calls, index = _attr_calls(
        "import unittest\n"
        "class Mixin:\n"
        "    def _one(self, args):\n"
        "        return args\n"
        "class X:\n"
        "    def _two(self, args):\n"
        "        return args\n"
        "class Y:\n"
        "    def _two(self, args):\n"
        "        return args\n"
        "def _three(args):\n"
        "    return args\n"
        "class TestE(unittest.TestCase):\n"
        "    def test_e(self):\n"
        "        self._one(1)\n"
        "        self._two(2)\n"
        "        self._three(3)\n"
    )
    assert rru._callee(calls["_one"], index).name == "_one"
    assert rru._callee(calls["_two"], index) is None
    assert rru._callee(calls["_three"], index) is None


def test_a_class_qualified_call_of_an_inherited_method_follows_the_base():
    # Same root as (d) on a class-qualified call: `TestC._ruff(self, ...)` names a method TestC inherits from Base.
    calls, index = _attr_calls(
        "class Base:\n"
        "    def _ruff(self, args):\n"
        "        return args\n"
        "class TestC(Base):\n"
        "    def test_c(self):\n"
        "        TestC._ruff(self, 1)\n"
        "class Other:\n"
        "    def _ruff(self, args):\n"
        "        return args\n"
    )
    found = rru._callee(calls["_ruff"], index)
    assert found is not None
    assert index.method_class[id(found)].name == "Base"


def test_a_class_defined_inside_a_method_is_visible_from_that_method():
    # Positive control for (c): only a class directly in a class BODY is hidden; a class defined inside a method (a
    # function scope) is a local name of that method and `Local._run(...)` there still resolves to it.
    source = (
        "import subprocess\n"
        "class TestM:\n"
        "    def test_m(self):\n"
        "        class Local:\n"
        "            def _run(self, args):\n"
        "                return subprocess.run(['ruff', 'check', ISO, '--preview', *args])\n"
        "        Local._run(Local(), ['--select', 'PLR0402'])\n"
        "def _wide(args):\n"
        "    return subprocess.run(['ruff', 'check', ISO, '--ignore', 'E501', *args])\n"
        "def test_w():\n"
        "    _wide(['--select', 'B'])\n"
    )
    by_rule = _groups_by_rule(source)
    assert by_rule["PLR0402"] == {_PREVIEW}
    assert by_rule["B"] == {rru.Group(False, None, ("E501",))}


def _bound(source: str, attr: str) -> list[tuple[str, str]]:
    """(parameter, argument source) for the one call of ATTR in SOURCE, as the binder reads it."""
    calls, index = _attr_calls(source)
    call = calls[attr]
    return [(name, ast.unparse(arg)) for name, arg in rru._arg_slots(call, rru._callee(call, index), index)]


def test_a_cls_receiver_in_a_plain_method_is_an_instance_and_passes_itself():
    # Verifier round 1 on (b): inside a PLAIN method (here a metaclass's, whose first parameter is named cls), cls is
    # an instance, so `cls._r(1)` passes it implicitly and 1 binds to args. Only a classmethod's cls is a class.
    source = (
        "class M(type):\n"
        "    def _r(cls, args):\n"
        "        return args\n"
        "    def go(cls):\n"
        "        cls._r(1)\n"
    )
    assert _bound(source, "_r") == [("args", "1")]


def test_a_cls_receiver_in_an_implicit_classmethod_is_a_class():
    # Same root: __init_subclass__ is a classmethod without a decorator, so its cls is a class and `cls._plain(cls(),
    # 2)` passes nothing implicitly. Read through a closure, the receiver binding is still the enclosing method's.
    source = (
        "class T:\n"
        "    def _plain(self, args):\n"
        "        return args\n"
        "    def __init_subclass__(cls, **kw):\n"
        "        def inner():\n"
        "            cls._plain(cls(), 2)\n"
        "        inner()\n"
    )
    assert _bound(source, "_plain") == [("self", "cls()"), ("args", "2")]
    fn = ast.parse(source).body[0].body[1]
    assert rru._method_kind(fn) == "classmethod"


def test_an_inherited_self_call_follows_the_c3_order_on_a_diamond():
    # Verifier round 1 on (d): D(B, C) with B(A), C(A); A and C both define _r. Python's MRO is D, B, C, A, so
    # self._r in D is C._r; a depth-first walk would reach A._r first.
    calls, index = _attr_calls(
        "class A:\n"
        "    def _r(self, args):\n"
        "        return args\n"
        "class B(A):\n"
        "    pass\n"
        "class C(A):\n"
        "    def _r(self, args):\n"
        "        return args\n"
        "class D(B, C):\n"
        "    def test_d(self):\n"
        "        self._r(1)\n"
    )
    assert index.method_class[id(rru._callee(calls["_r"], index))].name == "C"


def test_a_base_named_by_a_sibling_class_in_one_class_body_resolves():
    # Verifier round 1 on (c): `class B(A)` inside Outer's body names its sibling Outer.A (a class statement runs in
    # the body that holds it), even though A is hidden from Outer's methods. X also defines _r, so the unique-name
    # fallback cannot answer it.
    calls, index = _attr_calls(
        "class Outer:\n"
        "    class A:\n"
        "        def _r(self, args):\n"
        "            return args\n"
        "    class B(A):\n"
        "        def test_b(self):\n"
        "            self._r(1)\n"
        "class X:\n"
        "    def _r(self, args):\n"
        "        return args\n"
    )
    found = rru._callee(calls["_r"], index)
    assert found is not None
    assert index.method_class[id(found)].name == "A"


def test_a_cyclic_hierarchy_does_not_loop():
    # Python refuses `class A(A)` and a two-class cycle at runtime; the static reader must still terminate.
    calls, index = _attr_calls(
        "class A(B):\n"
        "    def test_a(self):\n"
        "        self._r(1)\n"
        "class B(A):\n"
        "    def _r(self, args):\n"
        "        return args\n"
    )
    assert index.method_class[id(rru._callee(calls["_r"], index))].name == "B"
