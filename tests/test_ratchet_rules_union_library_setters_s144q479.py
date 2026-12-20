"""S144-Q-479: library setters in tools/ratchet_rules_union.py.

S144-Q-255 made the reader stop following a call that Python rebinds through an attribute store, ``del`` or
``setattr`` / ``delattr``. Two library families do the same job under another name, and the reader still gave the
stale definite answer for them:

- ``unittest.mock.patch`` (``patch.object(T, "go", f)``, ``patch("x.T.go", f)``, ``patch.multiple(T, go=f)``, as a
  call, a context manager or a decorator) sets the named attribute while it is active;
- the ctypes C-API (``ctypes.pythonapi.PyObject_SetAttr`` / ``PyObject_GenericSetAttr`` / ``PyObject_DelAttr...``)
  sets it with no Python-level ``setattr`` at all.

A patch naming its attribute by a constant now rebinds that name, the way a constant-name ``setattr`` does. Any other
spelling (a non-constant name or target, ``**kwargs``, an alias, ``patch`` held in a variable, a string naming the
patcher, mock's private ``_patch*`` helpers, a ``patch.dict`` whose dict is given by a string path) and every mention of
``pythonapi`` / ``PyDLL`` / ``pydll`` or of a C-API symbol name (``PyObject_SetAttr``) answers None for the whole
file. A bail never gives an answer HEAD did not; the live extraction of every ratchet file is unchanged (measured in
the S144-Q-479 cycle: 267 ratchet files, none uses ``unittest.mock.patch`` or ctypes).

Declared out (other rows): ``patch.dict`` over a namespace handle given as an expression (``globals()``,
``vars()``, ``__dict__``; S144-Q-254 slice A owns the handles), a C symbol fetched by a computed name, and raw memory
writes (``ctypes.memmove`` / ``cast``).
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
    "import sys\n"
    "from unittest.mock import patch\n"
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
    "from unittest.mock import patch\n"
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


def test_the_unpatched_shapes_resolve():
    # The baseline every case below changes by one line: the import of patch alone rebinds nothing.
    assert isinstance(_callee_of(_class("pass"), "go"), ast.FunctionDef)
    assert isinstance(_callee_of(_module("pass"), "_ruff"), ast.FunctionDef)


@pytest.mark.parametrize("rebind", [
    "patch.object(self, 'go', other).start()",
    "patch.object(T, attribute='go', new=other).start()",
    "patch.object(target=T, attribute='go').start()",
    "from unittest import mock; mock.patch.object(T, 'go', other).start()",
    "import unittest.mock; unittest.mock.patch.object(T, 'go', other).start()",
    "with patch.object(T, 'go', other): pass",
    "patch('x.T.go', other).start()",
    "patch(target='x.T.go', new=other).start()",
    "patch('pkg.mod:T.go').start()",
    "from unittest import mock; mock.patch('x.T.go').start()",
    "patch.multiple(T, go=other).start()",
    "patch.multiple('x.T', spec=True, go=other).start()",
])
def test_a_patch_naming_a_member_unbinds_it(rebind):
    # While the patcher is active, `self.go` reaches the patched attribute, not T's def.
    assert _callee_of(_class(rebind), "go") is None, rebind


@pytest.mark.parametrize("decorator", [
    "@patch.object(T, 'go', other)",
    "@patch('x.T.go', other)",
    "@patch.multiple('x.T', go=other)",
])
def test_a_patch_decorator_unbinds_the_member(decorator):
    source = _class("pass").replace("    def test_t(self):\n", f"    {decorator}\n    def test_t(self):\n")
    assert _callee_of(source, "go") is None, decorator


@pytest.mark.parametrize("rebind", [
    "patch.object(sys.modules[__name__], '_ruff', other).start()",
    "patch('x._ruff', other).start()",
    "patch.multiple(sys.modules[__name__], _ruff=other).start()",
])
def test_a_patch_naming_a_module_function_unbinds_the_bare_call(rebind):
    assert _callee_of(_module(rebind), "_ruff") is None, rebind


@pytest.mark.parametrize("rebind", [
    "patch.object(sys.modules[__name__], NAME, other).start()",
    "patch.object(sys.modules[__name__], *ARGS).start()",
    "patch.object(sys.modules[__name__]).start()",
    "patch(TARGET, other).start()",
    "patch(__name__ + '._ruff', other).start()",
    "patch().start()",
    "patch.multiple(sys.modules[__name__], **KW).start()",
    "patch.multiple(*ARGS, result=other).start()",
    "patch.dict('sys.modules', {}).start()",
    "p = patch; p.object(sys.modules[__name__], '_ruff', other).start()",
    "po = patch.object; po(sys.modules[__name__], '_ruff', other).start()",
    "from unittest.mock import patch as p; p.object(sys.modules[__name__], '_ruff', other).start()",
    "import pydoc; pydoc.locate('unittest.mock.patch').object(sys.modules[__name__], '_ruff', other).start()",
    "from unittest import mock; mock._patch_object(sys.modules[__name__], '_ruff', other).start()",
    "from unittest.mock import _patch_object as po; po(sys.modules[__name__], '_ruff', other).start()",
    "import ctypes; ctypes.pythonapi.PyObject_SetAttr(ctypes.py_object(sys.modules[__name__]), "
    "ctypes.py_object('_ruff'), ctypes.py_object(other))",
    "from ctypes import pythonapi as api; api.PyObject_GenericSetAttr(None, None, None)",
    "import ctypes; ctypes.PyDLL(None).PyObject_SetAttrString(None, b'_ruff', None)",
    "import ctypes; ctypes.CDLL(None).PyObject_DelAttrString(None, b'_ruff')",
    "import ctypes; getattr(ctypes.pydll, 'python3').Py_Initialize()",
    "from ctypes import pythonapi as api; fn = getattr(api, SYM); fn(None)",   # only the import names the handle
])
def test_a_library_rebinding_the_reader_cannot_name_unbinds_everything(rebind):
    assert _callee_of(_module(rebind), "_ruff") is None, rebind
    assert _callee_of(_class(rebind.replace("_ruff", "go")), "go") is None, rebind


@pytest.mark.parametrize("line", [
    "patch.object(self, 'result', other).start()",   # a patched name no class or def binds
    "patch('x.T.other_name', other).start()",
    "patch(target='x.T.other_name', new=other).start()",   # a keyword names the target or attribute too
    "patch.object(self, attribute='result', new=other).start()",
    "patch.multiple(T, spec=True, result=other).start()",   # spec is a parameter, not an attribute
    "from unittest import mock; mock.patch.object(self, 'result', other).start()",
    "patch.stopall()",
    "x = patch.TEST_PREFIX",
    "import os; patch.dict(os.environ, {'A': '1'}).start()",   # a dict given as an expression: declared out
    "import ctypes; ctypes.c_int(1)",
    "x = 'patch me'",
])
def test_a_patch_of_another_name_or_an_unrelated_call_keeps_the_resolution(line):
    assert isinstance(_callee_of(_class(line), "go"), ast.FunctionDef), line
    assert isinstance(_callee_of(_module(line.replace("self", "sys")), "_ruff"), ast.FunctionDef), line


def test_a_patch_multiple_parameter_names_no_attribute():
    # `create`, `spec`, `autospec` ... configure patch.multiple; only its other keywords are patched attributes.
    source = _class("patch.multiple('x.U', create=True, spec=None, autospec=None, result=other).start()")
    assert isinstance(_callee_of(source.replace("go", "create"), "create"), ast.FunctionDef)
    assert _callee_of(_class("patch.multiple('x.U', create=True, go=other).start()"), "go") is None


def test_a_patch_of_a_lookup_or_code_dunder_follows_the_setattr_rules():
    # A constant name a patch rebinds is read exactly as a constant-name setattr: a lookup dunder unbinds every
    # member, a code dunder unbinds everything.
    assert _callee_of(_class("patch.object(T, '__getattr__', lambda s, n: other).start()"), "go") is None
    assert _callee_of(_module("patch.object(_ruff, '__code__', other.__code__).start()"), "_ruff") is None
