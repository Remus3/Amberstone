"""S144-Q-255: attribute-level rebinding in tools/ratchet_rules_union.py.

The index reads a class member as what the class BODY binds and a function as what its ``def`` says. Python can
change either after the fact through an attribute, and the reader used to resolve the call anyway, to the def that
no longer runs:

- an attribute store, ``del`` or ``setattr`` / ``delattr`` naming a member (``self.go = other``, ``T.go = f``,
  ``setattr(self, "go", f)``): the instance or class attribute is what ``self.go(...)`` now reaches;
- the same naming a module function (``sys.modules[__name__]._ruff = f``): a bare ``_ruff(...)`` reads the module
  global, which is that attribute;
- ``__getattribute__`` / ``__getattr__`` bound on a class, or ``__class__`` / ``__bases__`` / ``__dict__`` stored:
  attribute lookup itself, the instance's class or the MRO changed, so no member is trusted;
- ``__code__`` / ``__defaults__`` / ``__kwdefaults__`` stored, or ``setattr`` / ``delattr`` spelled any other way
  (a non-constant name, an alias, ``obj.__setattr__``): nothing in the file is trusted.

Each answer is now None (the call is not followed; the select takes the file-wide flags or reads as unresolved, which
is loud). A bail never gives an answer HEAD did not; the live extraction is unchanged (0 of the live ratchet files
carry any of these, measured in the S144-Q-255 cycle; the S144-Q-238 tests pin it).

Declared out (other rows): the namespace handles ``__dict__[...]`` / ``vars()`` / ``globals()`` / ``exec`` and
class-body scoping (S144-Q-254 slice A), metaclass machinery (S144-Q-254 slice B), and wrappers or decorators that
return a non-function (read transparent by doctrine).
"""
from __future__ import annotations

import ast

import pytest

from tools import ratchet_rules_union as rru

# The flag literal is assembled here, never written whole, so this file is not itself read as a ruff ratchet by
# rru.ratchet_files (which would then require it to contribute a rule).
_ISO = "'--" + "isolated'"

_CLASS = (
    "import subprocess\n"
    "def other(args):\n"
    "    return args\n"
    "class T:\n"
    "    def go(self, args):\n"
    "        return subprocess.run(['ruff', 'check', ISO, '--preview', *args])\n"
    "    def setUp(self):\n"
    "        REBIND\n"
    "    def test_t(self):\n"
    "        self.go(['--select', 'F401'])\n"
)

_MODULE = (
    "import subprocess\n"
    "import sys\n"
    "def other(args):\n"
    "    return args\n"
    "def _ruff(args):\n"
    "    return subprocess.run(['ruff', 'check', ISO, '--preview', *args])\n"
    "REBIND\n"
    "def test_t():\n"
    "    _ruff(['--select', 'F401'])\n"
)


def _callee_of(source: str, name: str) -> ast.AST | None:
    """What the reader resolves the last call of NAME (a bare name or an attribute) in SOURCE to."""
    tree = ast.parse(source.replace("ISO", _ISO))
    index = rru._index(tree, rru._owners(tree))
    calls = [c for c in ast.walk(tree) if isinstance(c, ast.Call)
             and ((isinstance(c.func, ast.Name) and c.func.id == name)
                  or (isinstance(c.func, ast.Attribute) and c.func.attr == name))]
    assert calls, name
    calls.sort(key=lambda c: (c.lineno, c.col_offset))
    return rru._callee(calls[-1], index)


def _class(rebind: str) -> str:
    return _CLASS.replace("REBIND", rebind)


def _module(rebind: str) -> str:
    return _MODULE.replace("REBIND", rebind)


def test_the_unrebound_shapes_resolve():
    # The baseline every case below changes by one line: with nothing rebound, both calls reach their def.
    assert isinstance(_callee_of(_class("pass"), "go"), ast.FunctionDef)
    assert isinstance(_callee_of(_module("pass"), "_ruff"), ast.FunctionDef)


@pytest.mark.parametrize("rebind", [
    "self.go = other",
    "self.go: object = other",
    "self.go += other",
    "del self.go",
    "T.go = staticmethod(other)",
    "type(self).go = other",
    "obj = self; obj.go = other",
    "for self.go in [other]: pass",
    "with open('x') as self.go: pass",
    "[None for self.go in [other]]",
    "setattr(self, 'go', other)",
    "delattr(T, 'go')",
    "import builtins; builtins.setattr(self, 'go', other)",
])
def test_an_attribute_store_of_a_member_name_unbinds_it(rebind):
    # The instance attribute (or the class attribute set later) is what `self.go` reaches, not T's def.
    assert _callee_of(_class(rebind), "go") is None, rebind


def test_a_member_stored_from_module_scope_unbinds_it_on_every_class():
    source = _class("pass") + "T.go = other\n"
    assert _callee_of(source, "go") is None
    # Through the class, and through an in-file subclass's MRO.
    source = (_class("pass") + "class U(T):\n    def test_u(self):\n        U.go(self, ['--select', 'B'])\n"
              "U.go = other\n")
    assert _callee_of(source, "go") is None


def test_a_member_aliasing_an_unbound_module_function_is_unbound_too():
    # `run = _ruff` in a class body reaches the module function, which an attribute store replaced first.
    source = (
        "import sys\n"
        "def _ruff(args):\n"
        "    return args\n"
        "sys.modules[__name__]._ruff = len\n"
        "class T:\n"
        "    run = staticmethod(_ruff)\n"
        "    def test_t(self):\n"
        "        self.run(['--select', 'B'])\n"
    )
    assert _callee_of(source, "run") is None


@pytest.mark.parametrize("rebind", [
    "sys.modules[__name__]._ruff = other",
    "setattr(sys.modules[__name__], '_ruff', other)",
    "del sys.modules[__name__]._ruff",
])
def test_an_attribute_store_of_a_module_function_name_unbinds_the_bare_call(rebind):
    assert _callee_of(_module(rebind), "_ruff") is None, rebind


def test_an_attribute_store_of_a_module_class_name_unbinds_its_lookups():
    # `T.go(...)` reads the module global T, which the attribute store replaced; and T's own members are blocked, so
    # the unique-name fallback cannot hand T.go to a self-call either.
    source = _class("pass") + "sys.modules[__name__].T = int\nT.go(None, ['--select', 'B'])\n"
    assert _callee_of(source, "go") is None
    source = (_class("pass").replace("    def test_t(self):\n        self.go(['--select', 'F401'])\n", "")
              + "import unittest\nclass U(unittest.TestCase):\n    def test_u(self):\n        self.go(['--select', 'B'])\n"
              + "setattr(sys.modules[__name__], 'T', int)\n")
    assert _callee_of(source, "go") is None
    # T binds no `go` itself; only the module name T leaving the index stops `T.go` reaching its base's def.
    source = (
        "import sys\n"
        "class B:\n"
        "    def go(self, args):\n"
        "        return args\n"
        "class T(B):\n"
        "    pass\n"
        "sys.modules[__name__].T = int\n"
        "T.go(None, ['--select', 'B'])\n"
    )
    assert _callee_of(source, "go") is None
    assert isinstance(_callee_of(source.replace("sys.modules[__name__].T = int\n", ""), "go"), ast.FunctionDef)


@pytest.mark.parametrize("rebind", [
    "self.__class__ = int",
    "setattr(self, '__class__', int)",
    "T.__bases__ = (object,)",
    "self.__dict__ = {'go': other}",
    "T.__getattribute__ = lambda s, n: other",
    "setattr(T, '__getattr__', lambda s, n: other)",
])
def test_a_store_of_a_lookup_dunder_unbinds_every_member(rebind):
    assert _callee_of(_class(rebind), "go") is None, rebind


@pytest.mark.parametrize("dunder", ["__getattribute__", "__getattr__"])
def test_a_class_binding_a_lookup_hook_unbinds_every_member(dunder):
    # `__getattribute__` intercepts every lookup; `__getattr__` serves a name the unique-name fallback would
    # otherwise give to another class (T has no `go`, U does, and T's instances never reach U).
    source = (
        "class U:\n"
        "    def go(self, args):\n"
        "        return args\n"
        "class T:\n"
        f"    def {dunder}(self, name):\n"
        "        return len\n"
        "    def test_t(self):\n"
        "        self.go(['--select', 'B'])\n"
    )
    assert _callee_of(source, "go") is None
    assert _callee_of(source.replace(f"    def {dunder}(self, name):\n        return len\n",
                                     f"    {dunder} = staticmethod(len)\n"), "go") is None


@pytest.mark.parametrize("rebind", [
    "_ruff.__code__ = other.__code__",
    "_ruff.__defaults__ = (['x'],)",
    "_ruff.__kwdefaults__ = {}",
    "setattr(_ruff, '__code__', other.__code__)",
    "setattr(sys.modules[__name__], NAME, other)",
    "s = setattr; s(sys.modules[__name__], '_ruff', other)",
    # Verifier round 1: an import alias is an ast.alias, never a Name mention.
    "from builtins import setattr as s; s(sys.modules[__name__], '_ruff', other)",
    "from builtins import delattr as d; d(sys.modules[__name__], '_ruff')",
    "import builtins as b; from operator import setattr",
    # Verifier round 2: a setter reached by a dotted or module:attr path string.
    "import pydoc; pydoc.locate('builtins.setattr')(sys.modules[__name__], '_ruff', other)",
    "import pkgutil; pkgutil.resolve_name('builtins:delattr')(sys.modules[__name__], '_ruff')",
    "object.__setattr__(sys.modules[__name__], '_ruff', other)",
    "getattr(__builtins__, 'setattr')(sys.modules[__name__], '_ruff', other)",
    "setattr(*ARGS)",
])
def test_a_rebinding_the_reader_cannot_name_unbinds_everything(rebind):
    assert _callee_of(_module(rebind), "_ruff") is None, rebind
    assert _callee_of(_class(rebind.replace("_ruff", "go")), "go") is None, rebind


@pytest.mark.parametrize("line", [
    "self.result = other",          # a store of a name no class binds
    "T.other_name = other",
    "x = self.__class__",           # reads of the dunders, not stores
    "x = other.__code__",
    "x = getattr(self, 'go')",      # getattr reads
    "setattr(self, 'result', 1)",   # a constant name no class or def binds
    "self.go.attr = 1",             # a store INTO the member, not over it
])
def test_an_unrelated_store_or_a_read_keeps_the_resolution(line):
    assert isinstance(_callee_of(_class(line), "go"), ast.FunctionDef), line
    assert isinstance(_callee_of(_module(line.replace("self", "sys")), "_ruff"), ast.FunctionDef), line


def test_a_store_of_one_member_keeps_the_others():
    source = _class("self.go2 = other") + "class V:\n    def go2(self, a):\n        return a\n"
    assert isinstance(_callee_of(source, "go"), ast.FunctionDef)
