"""S144-Q-248: class-body aliases and receiver-rebinding scopes in tools/ratchet_rules_union.py.

(a) A method defined by assignment in a class body (``_ruff = staticmethod(_ruff)``, ``run = classmethod(_h)``,
    ``run = _helper``, ``alias = other_method``) was not a member of the class, so ``self._ruff(...)`` there resolved
    to nothing and the select took the file-wide union of every isolated list. It is now a member of that class with
    the kind its assignment gives it: the wrapper's kind, else the kind of what it names. A later assignment of the
    same name the reader cannot follow removes the member, as Python rebinds it.
(b) A lambda or a comprehension that rebinds ``self`` / ``cls`` inside a method was not a binding scope for the
    receiver, so the receiver read as the enclosing method's (a class in a classmethod) instead of unknown.

Each case is a synthetic source that resolved wrong before the fix and right after it. The live extraction over the
ratchet files is unchanged by the fix, measured as a before / after diff of ``collect()`` in the S144-Q-248 cycle
report; the S144-Q-238 tests pin it.
"""
from __future__ import annotations

import ast

from tools import ratchet_rules_union as rru

_PREVIEW = rru.Group(True, None, ())
_WIDE = rru.Group(False, None, ("E501",))

# The flag literal is assembled here, never written whole, so this file is not itself read as a ruff ratchet by
# rru.ratchet_files (which would then require it to contribute a rule).
_ISO = "'--" + "isolated'"

# A second helper with other flags, so a select that falls back to the file-wide union reads as preview AND E501.
_WIDE_HELPER = (
    "def _wide(args):\n"
    "    return subprocess.run(['ruff', 'check', ISO, '--ignore', 'E501', *args])\n"
    "def test_w():\n"
    "    _wide(['--select', 'B'])\n"
)


def _groups_by_rule(source: str) -> dict[str, set]:
    occurrences, unresolved = rru.extract_source(source.replace("ISO", _ISO), rru.known_codes())
    assert unresolved == []
    by_rule: dict[str, set] = {}
    for group, rules in occurrences:
        for rule in rules:
            by_rule.setdefault(rule, set()).add(group)
    return by_rule


def _attr_calls(source: str) -> tuple[dict[str, ast.Call], rru._Index]:
    tree = ast.parse(source)
    index = rru._index(tree, rru._owners(tree))
    calls = {c.func.attr: c for c in ast.walk(tree) if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute)}
    return calls, index


def _bound(source: str, attr: str) -> list[tuple[str, str]]:
    """(parameter, argument source) for the one call of ATTR in SOURCE, as the binder reads it."""
    calls, index = _attr_calls(source)
    call = calls[attr]
    return [(name, ast.unparse(arg)) for name, arg in rru._arg_slots(call, rru._callee(call, index), index)]


def test_a_staticmethod_alias_of_a_module_function_is_a_member():
    # `_ruff = staticmethod(_ruff)` names the module function; `self._ruff([...])` passes nothing implicitly, so the
    # list binds to args and the select takes _ruff's own flags. Before the fix it resolved to nothing and took the
    # file-wide union (preview plus E501).
    source = (
        "import subprocess\n"
        "def _ruff(args):\n"
        "    return subprocess.run(['ruff', 'check', ISO, '--preview', *args])\n"
        "class T:\n"
        "    _ruff = staticmethod(_ruff)\n"
        "    def test_t(self):\n"
        "        self._ruff(['--select', 'F401'])\n"
    ) + _WIDE_HELPER
    by_rule = _groups_by_rule(source)
    assert by_rule["F401"] == {_PREVIEW}
    assert by_rule["B"] == {_WIDE}


def test_a_classmethod_alias_passes_cls_implicitly():
    # `run = classmethod(_h)`: `T.run([...])` passes the class as cls, so the list binds to args.
    source = (
        "import subprocess\n"
        "def _h(cls, args):\n"
        "    return subprocess.run(['ruff', 'check', ISO, '--preview', *args])\n"
        "class T:\n"
        "    run = classmethod(_h)\n"
        "    def test_t(self):\n"
        "        T.run(['--select', 'F401'])\n"
    ) + _WIDE_HELPER
    assert _groups_by_rule(source)["F401"] == {_PREVIEW}


def test_a_plain_alias_of_a_module_function_binds_self_on_an_instance_call():
    # `run_it = _helper`: a plain function stored on the class is a method, so `self.run_it([...])` passes the
    # instance as the function's first parameter and the list binds to args.
    source = (
        "import subprocess\n"
        "def _helper(obj, args):\n"
        "    return subprocess.run(['ruff', 'check', ISO, '--preview', *args])\n"
        "class T:\n"
        "    run_it = _helper\n"
        "    def test_t(self):\n"
        "        self.run_it(['--select', 'F401'])\n"
    ) + _WIDE_HELPER
    assert _groups_by_rule(source)["F401"] == {_PREVIEW}
    assert _bound(source.replace("ISO", _ISO), "run_it") == [("args", "['--select', 'F401']")]


def test_a_plain_alias_called_through_the_class_passes_nothing_implicitly():
    # Positive control: `T.run_it(self, [...])` reaches the plain function through the class, so self binds to obj.
    source = (
        "def _helper(obj, args):\n"
        "    return args\n"
        "class T:\n"
        "    run_it = _helper\n"
        "    def test_t(self):\n"
        "        T.run_it(self, 1)\n"
    )
    assert _bound(source, "run_it") == [("obj", "self"), ("args", "1")]


def test_an_alias_of_an_earlier_member_keeps_that_member_kind():
    # `alias = _s` copies the staticmethod descriptor, so `self.alias(x)` passes nothing implicitly.
    source = (
        "class T:\n"
        "    @staticmethod\n"
        "    def _s(cls):\n"
        "        return cls\n"
        "    alias = _s\n"
        "    def test_t(self):\n"
        "        self.alias(1)\n"
    )
    assert _bound(source, "alias") == [("cls", "1")]


def test_a_wrapped_earlier_member_takes_the_wrapper_kind():
    # `_r = staticmethod(_r)` over an earlier plain def in the same body names that def (the class namespace is read
    # first), now a staticmethod: `self._r(x)` binds x to the parameter named self.
    source = (
        "def _r(args):\n"
        "    return args\n"
        "class T:\n"
        "    def _r(self, args):\n"
        "        return args\n"
        "    _r = staticmethod(_r)\n"
        "    def test_t(self):\n"
        "        self._r(1)\n"
    )
    calls, index = _attr_calls(source)
    found = rru._callee(calls["_r"], index)
    assert index.method_class[id(found)].name == "T"
    assert _bound(source, "_r") == [("self", "1")]


def test_the_last_binding_of_a_name_in_a_class_body_wins():
    # A def after an alias of the same name replaces it, and an alias after a def replaces the def.
    source = (
        "def _mod(args):\n"
        "    return args\n"
        "class A:\n"
        "    _r = staticmethod(_mod)\n"
        "    def _r(self, args):\n"
        "        return args\n"
        "    def test_a(self):\n"
        "        self._r(1)\n"
    )
    calls, index = _attr_calls(source)
    assert index.method_class[id(rru._callee(calls["_r"], index))].name == "A"
    source = (
        "def _mod(args):\n"
        "    return args\n"
        "class B:\n"
        "    def _r(self, args):\n"
        "        return args\n"
        "    _r = staticmethod(_mod)\n"
        "    def test_b(self):\n"
        "        self._r(1)\n"
    )
    calls, index = _attr_calls(source)
    assert rru._callee(calls["_r"], index).name == "_mod"
    assert _bound(source, "_r") == [("args", "1")]


def test_an_unfollowable_rebinding_removes_the_member():
    # A value the reader cannot follow (a constant, an import, a nested class, an unpacking, an augmented
    # assignment) rebinds the name to an object it cannot see into, so the earlier def is no longer what `self._r`
    # reaches; it binds to nothing rather than to a stale def.
    for rebind in ("_r = None", "import os as _r", "class _r: pass", "_r, other = 1, 2", "_r += 1",
                   "_r = make(_r, 1)"):
        calls, index = _attr_calls(
            "class T:\n"
            "    def _r(self, args):\n"
            "        return args\n"
            f"    {rebind}\n"
            "    def test_t(self):\n"
            "        self._r(1)\n"
        )
        assert rru._callee(calls["_r"], index) is None, rebind


def test_an_opaque_rebinding_hides_the_base_and_other_classes():
    # Verifier round 1 (B1): the opaque value is what Python finds first on T, so neither Base._r (through the MRO)
    # nor A._r (through the unique-name fallback) answers `self._r`.
    calls, index = _attr_calls(
        "class Base:\n"
        "    def _r(self, z, a=None):\n"
        "        return z\n"
        "class T(Base):\n"
        "    _r = None\n"
        "    def t(self):\n"
        "        self._r(100)\n"
    )
    assert rru._callee(calls["_r"], index) is None
    calls, index = _attr_calls(
        "import unittest\n"
        "class A:\n"
        "    def _r(self, z, a=None):\n"
        "        return z\n"
        "class T(unittest.TestCase):\n"
        "    _r = None\n"
        "    def t(self):\n"
        "        self._r(100)\n"
    )
    assert rru._callee(calls["_r"], index) is None
    calls, index = _attr_calls(
        "import unittest\n"
        "class Mixin:\n"
        "    _r = None\n"
        "class T(unittest.TestCase):\n"
        "    def t(self):\n"
        "        self._r(100)\n"
    )
    assert rru._callee(calls["_r"], index) is None
    # An opaque binding still counts in the unique-name fallback: Mixin or X could be the base composed outside the
    # file, so the name is ambiguous and binds to neither.
    calls, index = _attr_calls(
        "import unittest\n"
        "class Mixin:\n"
        "    _r = None\n"
        "class X:\n"
        "    def _r(self, z):\n"
        "        return z\n"
        "class T(unittest.TestCase):\n"
        "    def t(self):\n"
        "        self._r(100)\n"
    )
    assert rru._callee(calls["_r"], index) is None


def test_a_hand_applied_decorator_is_followed_like_the_decorator_syntax():
    # Verifier round 1 (B1): `_r = deco(_r)` is `@deco def _r`, which the reader follows to the def, so T._r (not
    # Base._r) answers and 100 binds to a. A staticmethod wrapper outside another wrapper still gives its kind.
    source = (
        "def deco(f):\n"
        "    return f\n"
        "class Base:\n"
        "    def _r(self, z, a=None):\n"
        "        return z\n"
        "class T(Base):\n"
        "    def _r(self, a):\n"
        "        return a\n"
        "    _r = deco(_r)\n"
        "    def t(self):\n"
        "        self._r(100)\n"
    )
    calls, index = _attr_calls(source)
    assert index.method_class[id(rru._callee(calls["_r"], index))].name == "T"
    assert _bound(source, "_r") == [("a", "100")]
    source = source.replace("_r = deco(_r)", "_r = staticmethod(deco(_r))")
    assert _bound(source, "_r") == [("self", "100")]
    # The outermost kind wrapper is the descriptor attribute access invokes, so it decides the kind.
    assert _bound(source.replace("_r = staticmethod(deco(_r))", "_r = staticmethod(classmethod(_r))"),
                  "_r") == [("self", "100")]
    assert _bound(source.replace("_r = staticmethod(deco(_r))", "_r = classmethod(staticmethod(_r))"),
                  "_r") == [("a", "100")]
    source = source.replace("_r = staticmethod(deco(_r))", "_r = (lambda f: f)(_r)")
    assert _bound(source, "_r") == [("a", "100")]


def test_new_takes_its_implicit_kind_by_member_name_not_by_def_name():
    # Verifier round 1 (B3): Python makes the member NAMED __new__ a staticmethod. `al = __new__` copies the plain
    # function the def made, so `self.al(100)` passes the instance; `__new__ = _n` is a staticmethod however the
    # function it names is called, so `self.__new__(100)` passes nothing implicitly.
    source = (
        "class T:\n"
        "    def __new__(c, a=None):\n"
        "        return c\n"
        "    al = __new__\n"
        "    def t(self):\n"
        "        self.al(100)\n"
    )
    assert _bound(source, "al") == [("a", "100")]
    source = (
        "def _n(c, a=None):\n"
        "    return c\n"
        "class T:\n"
        "    __new__ = _n\n"
        "    def t(self):\n"
        "        self.__new__(100)\n"
    )
    assert _bound(source, "__new__") == [("c", "100")]


def test_an_alias_is_inherited_through_an_in_file_base():
    calls, index = _attr_calls(
        "def _mod(args):\n"
        "    return args\n"
        "class Base:\n"
        "    _r = staticmethod(_mod)\n"
        "class T(Base):\n"
        "    def test_t(self):\n"
        "        self._r(1)\n"
    )
    assert rru._callee(calls["_r"], index).name == "_mod"


def test_an_alias_answers_the_unique_name_fallback_with_its_own_kind():
    # A mixin composed outside the file: T has no in-file base, and Mixin is the only class with a member _r, an
    # alias whose staticmethod kind still decides the binding.
    source = (
        "import unittest\n"
        "def _mod(args):\n"
        "    return args\n"
        "class Mixin:\n"
        "    _r = staticmethod(_mod)\n"
        "class T(unittest.TestCase):\n"
        "    def test_t(self):\n"
        "        self._r(1)\n"
    )
    calls, index = _attr_calls(source)
    assert rru._callee(calls["_r"], index).name == "_mod"
    assert _bound(source, "_r") == [("args", "1")]


def test_an_aliased_module_function_is_still_a_plain_function_for_a_bare_call():
    # The alias does not make the module function a method: a bare `_h(x)` passes nothing implicitly.
    source = (
        "def _h(cls, args):\n"
        "    return args\n"
        "class T:\n"
        "    run = classmethod(_h)\n"
        "def test_x():\n"
        "    _h(1, 2)\n"
    )
    tree = ast.parse(source)
    index = rru._index(tree, rru._owners(tree))
    call = next(c for c in ast.walk(tree)
                if isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id == "_h")
    fn = rru._callee(call, index)
    assert fn.name == "_h"
    assert id(fn) not in index.method_class
    assert [(n, ast.unparse(a)) for n, a in rru._arg_slots(call, fn, index)] == [("cls", "1"), ("args", "2")]


def test_b_a_lambda_rebinding_cls_in_a_classmethod_makes_the_receiver_unknown():
    # `lambda cls: cls._r('F401')` binds its own cls (here an instance), so the receiver is no longer the
    # classmethod's class. Unknown falls back to the first-parameter-name rule: _r's self is skipped and 'F401'
    # binds to rules. Before the fix the receiver read as a class, self took 'F401' and the select was unresolved.
    source = (
        "import subprocess\n"
        "class T:\n"
        "    def _r(self, rules):\n"
        "        return subprocess.run(['ruff', 'check', ISO, '--select', rules, '.'])\n"
        "    @classmethod\n"
        "    def run_all(cls):\n"
        "        go = lambda cls: cls._r('F401')\n"
        "        go(cls())\n"
    )
    assert set(_groups_by_rule(source)) == {"F401"}


def test_b_a_comprehension_rebinding_cls_in_a_classmethod_makes_the_receiver_unknown():
    source = (
        "import subprocess\n"
        "class T:\n"
        "    def _r(self, rules):\n"
        "        return subprocess.run(['ruff', 'check', ISO, '--select', rules, '.'])\n"
        "    @classmethod\n"
        "    def run_all(cls):\n"
        "        return [cls._r('F401') for cls in [cls()]]\n"
    )
    assert set(_groups_by_rule(source)) == {"F401"}


def test_b_a_lambda_or_comprehension_binding_another_name_keeps_the_receiver():
    # Positive control: a lambda / comprehension that does not bind cls leaves the classmethod's cls a class, so
    # `cls._r(cls(), x)` passes nothing implicitly.
    for body in ("go = lambda other: cls._r(cls(), 1)", "return [cls._r(cls(), 1) for other in [0]]"):
        source = (
            "class T:\n"
            "    def _r(self, rules):\n"
            "        return rules\n"
            "    @classmethod\n"
            "    def run_all(cls):\n"
            f"        {body}\n"
        )
        assert _bound(source, "_r") == [("self", "cls()"), ("rules", "1")], body


def test_b_the_first_iterable_of_a_comprehension_is_read_in_the_enclosing_scope():
    # Python evaluates a comprehension's first iterable in the enclosing scope, so `cls` there is still the
    # classmethod's class even though the comprehension's target rebinds cls.
    source = (
        "class T:\n"
        "    def _r(self, rules):\n"
        "        return [rules]\n"
        "    @classmethod\n"
        "    def run_all(cls):\n"
        "        return [cls for cls in cls._r(cls(), 1)]\n"
    )
    assert _bound(source, "_r") == [("self", "cls()"), ("rules", "1")]


def test_a_def_wrapped_later_in_the_body_takes_the_wrapper_kind_for_its_own_receiver():
    # `go = classmethod(go)` makes the plain def a classmethod, so inside it cls is a class and `cls._p(cls(), x)`
    # passes nothing implicitly: cls() binds to self and 'F401' to rules. Before the fix cls read as an instance,
    # self was skipped, cls() went to rules and the select read as unresolved.
    source = (
        "import subprocess\n"
        "class T:\n"
        "    def _p(self, rules):\n"
        "        return subprocess.run(['ruff', 'check', ISO, '--select', rules, '.'])\n"
        "    def go(cls):\n"
        "        cls._p(cls(), 'F401')\n"
        "    go = classmethod(go)\n"
    )
    assert set(_groups_by_rule(source)) == {"F401"}


def test_a_def_reached_by_two_members_of_different_kinds_has_an_unknown_receiver():
    # `alt = staticmethod(go)` next to the plain `go`: the def is called both ways, so its cls receiver is unknown and
    # the first-parameter-name rule decides (self is skipped).
    source = (
        "class T:\n"
        "    def _p(self, rules):\n"
        "        return rules\n"
        "    def go(cls):\n"
        "        cls._p(1)\n"
        "    alt = staticmethod(go)\n"
    )
    assert _bound(source, "_p") == [("rules", "1")]
    tree = ast.parse(source)
    index = rru._index(tree, rru._owners(tree))
    go = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "go")
    assert rru._def_kind(go, index) is False


def test_b_lambda_and_def_defaults_are_read_in_the_enclosing_scope():
    # Verifier round 1 (B2): Python evaluates a lambda's or def's defaults (and a def's decorators) where the lambda
    # or def is written, so `cls` there is still the classmethod's class even when the lambda / def rebinds cls:
    # `cls._p(cls(), 100)` passes nothing implicitly, cls() binds to self and 100 to a.
    for line in ("f = lambda cls=cls._p(cls(), 100): cls",
                 "f = lambda *, cls=cls._p(cls(), 100): cls",
                 "def f(cls=cls._p(cls(), 100)):\n            return cls",
                 "@cls._p(cls(), 100)\n        def f(cls):\n            return cls"):
        source = (
            "class T:\n"
            "    def _p(self, a):\n"
            "        return a\n"
            "    @classmethod\n"
            "    def run_all(cls):\n"
            f"        {line}\n"
        )
        assert _bound(source, "_p") == [("self", "cls()"), ("a", "100")], line


def test_b_a_comprehension_storing_into_an_attribute_or_item_of_cls_does_not_rebind_it():
    # Verifier round 2: `for cls.x in ...` and `for d[cls] in ...` READ cls (a Load inside the target), they do not
    # bind it, so cls is still the classmethod's class and `cls._p(1)` binds 1 to self, as Python and HEAD read it.
    for comp in ("[cls._p(1) for cls.x in [5]]", "[cls._p(1) for d[cls] in [5]]",
                 "[cls._p(1) for (cls.x, other) in [(5, 6)]]"):
        source = (
            "class T:\n"
            "    x = 0\n"
            "    def _p(self, a=0):\n"
            "        return a\n"
            "    @classmethod\n"
            "    def k(cls):\n"
            "        d = {}\n"
            f"        return {comp}\n"
        )
        assert _bound(source, "_p") == [("self", "1")], comp
