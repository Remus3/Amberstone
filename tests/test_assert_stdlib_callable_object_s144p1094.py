r"""No assertion in the tree tests a stdlib, builtin or module-level function, class or module object (S144-P-1094).

A function, a class or a module is always true, so an assertion whose subject resolves to one of them cannot fail:
the call was dropped (``assert os.path.exists`` for ``assert os.path.exists(p)``, ``assert callable`` for
``assert callable(x)``) and the test reads green on a broken tree. S144-P-1089 / S144-P-1092 pin the purely
syntactic truthy shapes (a lambda, a display, a pathlib or iterator object); this guard pins the shapes that need a
binding to resolve. Measured 2026-12-13 with ruff 0.17.3, ``ruff check --isolated --select ALL --preview`` over a
probe module holding every shape below: only S101 (a bare ``assert`` exists) and PT009 (a unittest spelling) fire,
so nothing names the truthy subject and a new one lands unseen.

This holds all three slices of the split row S144-P-1094 (cut from S144-P-1093, which did not converge): stdlib
and builtin subjects (a), a bare name bound to a module-level def or class of the same file (b), and a
``self.m`` / ``cls.m`` / ``C.m`` method subject (c). No other attribute chain on a def or class (``helper.x``,
``Box.m.n``, an inherited ``self.m``) is resolved.

The subject is read off ``assert X``, ``assert X, msg``, ``assert X is not None``, ``<any>.assertTrue(X)`` and
``<any>.assertIsNotNone(X)``. ``X`` is a name or an attribute chain on a name, and it is flagged when it RESOLVES,
without running the code under test, to an object whose type is a function, builtin, method descriptor, class or
module and defines neither ``__bool__`` nor ``__len__`` (so an Enum class, whose truth is its member count, is never
flagged):

- a stdlib name, attribute chain included: ``assert os.path.exists`` / ``assert shutil.which`` /
  ``from os.path import isfile`` then ``assert isfile``. Only a root in ``sys.stdlib_module_names`` that no tracked
  path in the repo shadows (a directory or a ``.py`` stem of that name anywhere: ``lib/http/`` and
  ``tft/cv/profile.py`` are two today) is imported. The import must be absolute, a statement of the module body
  itself or of a module-level ``try`` body (never under an ``if``, so ``if TYPE_CHECKING:`` is out), above the
  assertion's line, and EVERY binding of the root name anywhere in the file must be that same import.
- a builtin the file binds nowhere, in any scope: ``assert callable`` / ``assert len`` / ``assert str.startswith``.
- (b) a bare name whose ONLY binding anywhere in the file, in any scope, is one module-level ``def`` / ``async def``
  or ``class`` statement: ``def helper(): ...`` then ``assert helper``; ``class Box: ...`` then ``assert Box`` (the
  call, or the instance, was dropped). The statement obeys the import's rule above: the module body or a
  module-level ``try`` body, above the assertion's line. It carries no decorator (a decorator can return anything,
  so a ``@pytest.fixture`` def is never flagged), and a class takes no keyword (a metaclass can define
  ``__bool__`` / ``__len__``) and no base but ``object`` while the file binds no ``object`` (a base brings its
  metaclass: an ``enum.Enum`` subclass is false when empty). A class's own ``__bool__`` makes its INSTANCES falsy,
  never the class, so it is flagged. A parameter, loop name, ``global`` rebind, ``del``, second ``def`` or import of
  the same name anywhere in the file leaves it alone: the scope is the whole file, not the assertion's scope, so a
  local that shadows a module-level def silences it (measured 2026-12-13: 13 bare-name assertion subjects in the
  tree share a name with some def or class, and every one of them is bound at least twice in its file). The one
  blind spot this slice accepts: ANOTHER module that rebinds this module's def to a falsy value
  (``mod.helper = None``) before the assertion runs is not seen; the tree has no hit, so no tree assertion leans
  on it, and a new one would still read as a dropped call. A class name is bound only when its whole body has run,
  so an assertion inside the class's own body (a NameError, never the class) is left alone.
- (c) ``self.m`` / ``cls.m`` read directly in the body of a method (never in a nested def, lambda, decorator,
  default or annotation) whose FIRST parameter is ``self`` / ``cls`` and is bound nowhere else in that method, the
  method undecorated or decorated by a bare ``@classmethod`` the file never rebinds; and ``C.m`` on a ``C`` that
  passes slice (b)'s class rule. In both, the class holding ``m`` is plain (no decorator, no keyword, so no
  metaclass, and no base but an unrebound ``object``), ``m`` is an undecorated ``def`` / ``async def`` statement of
  that class's own body (not under an ``if``), EVERY binding of the name ``m`` anywhere in the file is an
  undecorated def directly in some class body (so a property, a ``m = None`` in a subclass, a local or a module
  global of that name leaves it alone), no class of the file defines or stores ``__getattr__`` /
  ``__getattribute__``, and nothing in the file stores, deletes or names in a string ``__class__`` / ``__bases__``
  (``self.__class__ = other`` swaps the class ``m`` is looked up on). The instance and class gates below (an attribute store, a string constant or a keyword
  naming ``m``, any ``__dict__`` / ``vars()``) cover the instance-dict overrides. The cross-module limit this slice
  accepts: a SUBCLASS defined in another module that overrides ``m`` with a falsy value, another module storing
  ``obj.m``, or a caller passing a non-instance as ``self`` (``C.t(other)``) is not seen; the tree has no hit, so no
  tree assertion leans on it, and a new one would still read as a dropped call.

Every link of a chain before the last must be a module or a class, so a chain through an instance
(``sys.stdout.write``, which ``contextlib.redirect_stdout(None)`` or pythonw makes fail) is never resolved.

Nothing at all is resolved in a file that holds any of: a star import; a ``globals()`` / ``vars()`` / ``locals()``
call; an ``exec`` / ``eval`` call; any ``__dict__`` or ``modules`` name or attribute, string constants included
(``os.__dict__['path'] = None``, ``self.__dict__.update(...)``, ``sys.modules['json'] = stub``,
``patch.dict('sys.modules', ...)``); any ``__builtins__`` name; a setter or patcher call (``setattr`` / ``delattr`` /
``__setattr__`` / ``__delattr__`` / ``setitem`` / ``delitem`` / ``__setitem__`` / ``__delitem__`` / ``patch`` /
``<x>.object`` / ``<x>.multiple``) that names no string constant among its first two positional arguments or takes
``**`` keywords; or a setter name used as a value (``sa = setattr``, ``partial(setattr, ...)``). Each can bind a name
or an attribute no AST shows, and so can each shape S144-P-1095 adds:
a patcher reached through a name no call site shows (``from unittest.mock import patch as p``; ``p = patch`` or
``po = patch.object`` in a file that imports ``patch``; ``p = mock.patch``, ``po = mock.patch.object``); a
``getattr`` whose attribute is computed or names a patcher (``getattr(builtins, 'set' + 'attr')``,
``getattr(mock, 'patch')``); any string constant naming a setter (``getattr(builtins, 'setattr')``,
``methodcaller('__setattr__', ...)``); and any ``__globals__`` / ``f_globals`` / ``f_locals`` / ``f_builtins`` name,
attribute or string (``sys._getframe().f_globals['os'] = None``, ``helper.__globals__[...]``). The ``patch`` value
rule is import-gated because ``patch`` is also a game-patch word here (``meta.patch``). Measured 2026-12-13 over the
files holding a name or attribute assertion subject: the hardening took the resolvable count from 1371 to 1316, 54
of the 55 on the ``getattr`` rule, accepted because any object's ``__setattr__`` is one ``getattr`` away.
S144-P-1097 adds a patcher read as a value through a module alias of ``unittest.mock`` or ``mock`` (``import
unittest.mock as um; p = um.patch``, ``from unittest import mock as m; po = m.patch.object``), settled once the whole
file is read so an alias imported below the read or inside a function counts; ``<x>.patch`` on any other name stays
resolvable. Measured 2026-12-13: the resolvable count stays 1316 (one tree file aliases ``unittest.mock`` and reads
no patcher through it).

A subject is also left alone when its root or any link of its chain is stored or deleted as an attribute anywhere in the file (``os.path.exists = None``, ``builtins.callable = None``,
``del os.path``), is any keyword argument's name (``mock.patch.multiple(os.path, exists=None)``), or is named by any
string constant in the file, read as a dotted path's last part (``setattr(os.path, 'exists', None)``,
``monkeypatch.setattr('os.path.exists', None)``, ``mock.patch('os.path.exists', None)``,
``patch.object(os.path, 'exists', None)``). The scan under-reports by design.

Measured 2026-12-13, for slices (a), (b) and (c) alike (550 single-link attribute subjects, 2 of them naming a method
def of their file, both on a non-parameter local): no hit across the tree (``tests/_repo_walk``, the vendored
``ops/fleet_kit/`` left out as MAIN's), so ``_BASELINE`` is EMPTY and stays empty. ``test_scanner_is_live`` proves each shape is reported and each
near-miss legal spelling is quiet - every shape the S144-P-1093 verifier rounds R1-R3 and the S144-P-1094 (a)
verifier reproduced as a false positive is one of them, and so is the class-body self-reference slice (b) flagged
until slice (c) - so an empty tree result is a claim about the tree and not
about the pattern.
"""
from __future__ import annotations

import ast
import builtins
import importlib
import re
import sys
import types

from tests._census_doc_counts import beyond_kept, local_counts, running_counts, stale_counts
from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

# file -> ((line, reason), ...). Empty: no assertion in the tree tests a stdlib, builtin or module-level
# def / class object.
_BASELINE: dict[str, tuple[tuple[int, str], ...]] = {}

_VENDORED_PREFIX = "ops/fleet_kit/"

# Stdlib roots never imported by the scan (an import with a visible side effect, or a GUI toolkit).
_NO_IMPORT = frozenset({"antigravity", "this", "turtle", "turtledemo", "tkinter", "idlelib", "__hello__",
                        "__phello__"})

_CALLABLE_KINDS = (types.FunctionType, types.BuiltinFunctionType, types.MethodDescriptorType,
                   types.WrapperDescriptorType, types.ClassMethodDescriptorType, types.ModuleType, type)

_DOTTED = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:[.:][A-Za-z_][A-Za-z0-9_]*)*")

# A name or attribute that reaches a namespace through a dict: the module table, any object's __dict__, a
# function's module globals and a frame's globals, locals and builtins (sys._getframe().f_globals['os'] = None).
_NAMESPACE_DICTS = frozenset({"__dict__", "modules", "__globals__", "f_globals", "f_locals", "f_builtins"})

# Calls that store or delete an attribute or a key by a name given as an argument.
_SETTERS = frozenset({"setattr", "delattr", "__setattr__", "__delattr__", "setitem", "delitem", "__setitem__",
                      "__delitem__"})
# mock.patch / patch(...) by any receiver; patch.object / patch.multiple by attribute only (object() is a builtin).
_PATCHERS = frozenset({"patch"})
_PATCHER_ATTRS = frozenset({"object", "multiple"})
# Modules whose alias reaches a patcher as <alias>.patch (import unittest.mock as um; from unittest import mock as m).
_MOCK_MODULES = frozenset({"mock", "unittest.mock"})


def _terminal(node: ast.AST) -> str:
    """The last name of a Name or Attribute node, else ''."""
    return node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else ""


def _always_true_object(obj: object) -> bool:
    """A function, builtin, descriptor, class or module whose type gives it no ``__bool__`` / ``__len__``."""
    kind = type(obj)
    return isinstance(obj, _CALLABLE_KINDS) and not hasattr(kind, "__bool__") and not hasattr(kind, "__len__")


class _Bindings(ast.NodeVisitor):
    """Every node that binds a name anywhere in a module, any scope, plus every attribute a file may rebind."""

    def __init__(self) -> None:
        self.by_name: dict[str, list[ast.AST]] = {}
        self.attr_names: set[str] = set()  # attributes stored / deleted, or named by a string constant
        self.dynamic = False  # something binds a name or an attribute that no AST shows
        self._call_funcs: set[int] = set()
        self._receivers: set[int] = set()  # the value of an attribute read: patch in patch.object(...)
        self._bare_patch_value = False  # a bare patch name read as a value (p = patch / po = patch.object)
        self._imports_patch = False  # from unittest.mock import patch (any module)
        self._mock_aliases: set[str] = set()  # um in import unittest.mock as um / from unittest import mock as um
        self._alias_patch_values: set[str] = set()  # um in p = um.patch / po = um.patch.object, any name um

    def _add(self, name: str, node: ast.AST) -> None:
        self.by_name.setdefault(name, []).append(node)

    @staticmethod
    def _patcher(node: ast.AST) -> bool:
        """``patch`` (a bare name, a patcher once the file imports it) or ``<x>.mock.patch`` / ``mock.patch``. A game
        patch read as ``meta.patch`` or a local ``patch`` in a file that imports no patcher is not one."""
        if isinstance(node, ast.Name):
            return node.id in _PATCHERS
        return (isinstance(node, ast.Attribute) and node.attr in _PATCHERS
                and _terminal(node.value) == "mock")

    def _patcher_value(self, node: ast.Name | ast.Attribute) -> bool:
        """``patch`` / ``mock.patch`` / ``mock.patch.object`` read as a value, neither called nor the receiver of an
        attribute read: ``p = patch``, ``po = mock.patch.object``, ``partial(patch, ...)``. A call through the new
        name passes a target no call site shows."""
        if id(node) in self._call_funcs or id(node) in self._receivers:
            return False
        return self._patcher(node) or (isinstance(node, ast.Attribute) and node.attr in _PATCHER_ATTRS
                                       and self._patcher(node.value))

    @staticmethod
    def _patch_receiver(node: ast.Attribute) -> str:
        """``um`` for ``um.patch`` / ``um.patch.object`` / ``um.patch.multiple`` on a bare name ``um``, else ''."""
        if node.attr in _PATCHER_ATTRS and isinstance(node.value, ast.Attribute):
            node = node.value
        if node.attr in _PATCHERS and isinstance(node.value, ast.Name):
            return node.value.id
        return ""

    def visit_Module(self, node: ast.Module) -> None:
        self.generic_visit(node)
        if self._bare_patch_value and self._imports_patch:
            self.dynamic = True  # p = patch, with patch imported from unittest.mock (or any module)
        if self._alias_patch_values & self._mock_aliases:
            self.dynamic = True  # p = um.patch, with um a module alias of unittest.mock or mock

    def visit_Name(self, node: ast.Name) -> None:
        if node.id == "__builtins__" or node.id in _NAMESPACE_DICTS:
            self.dynamic = True  # __builtins__['callable'] = None rebinds a builtin through a dict
        if node.id in _SETTERS and id(node) not in self._call_funcs:
            self.dynamic = True  # sa = setattr / partial(setattr, ...) - a setter no call site names
        if isinstance(node.ctx, ast.Load) and self._patcher_value(node):
            self._bare_patch_value = True  # p = patch - a patcher only when the file imports one
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            self._add(node.id, node)

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if node.attr in _NAMESPACE_DICTS:
            self.dynamic = True  # os.__dict__['path'] = None / sys.modules['json'] = stub write a namespace
        if node.attr in _SETTERS and id(node) not in self._call_funcs:
            self.dynamic = True  # sa = object.__setattr__ - a setter no call site names
        if isinstance(node.ctx, ast.Load) and self._patcher_value(node):
            if isinstance(node.value, ast.Name) and node.attr in _PATCHER_ATTRS:
                self._bare_patch_value = True  # po = patch.object - a patcher only when the file imports patch
            else:
                self.dynamic = True  # p = mock.patch / po = mock.patch.object
        elif (isinstance(node.ctx, ast.Load) and id(node) not in self._call_funcs
              and id(node) not in self._receivers and self._patch_receiver(node)):
            # p = um.patch - a patcher only when um is a module alias of unittest.mock or mock, which an import
            # anywhere in the file can make it, so it is settled once the whole module is read
            self._alias_patch_values.add(self._patch_receiver(node))
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            self.attr_names.add(node.attr)
        self._receivers.add(id(node.value))
        self.generic_visit(node)

    def visit_Constant(self, node: ast.Constant) -> None:
        # 'exists' / 'os.path.exists' as a setattr, monkeypatch.setattr, mock.patch or patch.object target
        if isinstance(node.value, str) and _DOTTED.fullmatch(node.value):
            last = re.split(r"[.:]", node.value)[-1]
            if last in _NAMESPACE_DICTS or last in _SETTERS:
                # patch.dict('sys.modules', ...); getattr(builtins, 'setattr') / methodcaller('__setattr__', ...)
                # fetch a setter no call site names
                self.dynamic = True
            self.attr_names.add(last)

    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        self._call_funcs.add(id(func))
        name = _terminal(func)
        if name == "getattr" and len(node.args) >= 2:
            attr = node.args[1]
            if (not isinstance(attr, ast.Constant) or not isinstance(attr.value, str)
                    or attr.value in _PATCHERS or attr.value in _PATCHER_ATTRS):
                # getattr(builtins, 'set' + 'attr') / getattr(mock, 'patch') can return a setter or a patcher
                self.dynamic = True
        for kw in node.keywords:
            if kw.arg is not None:
                self.attr_names.add(kw.arg)  # mock.patch.multiple(os.path, exists=None)
        if (name in _SETTERS or name in _PATCHERS
                or (isinstance(func, ast.Attribute) and name in _PATCHER_ATTRS)):
            named = any(isinstance(a, ast.Constant) and isinstance(a.value, str) for a in node.args[:2])
            if not named or any(kw.arg is None for kw in node.keywords):
                self.dynamic = True  # the stored name is computed, so any attribute or key may be the one
        if isinstance(func, ast.Name) and func.id in ("globals", "vars", "locals", "exec", "eval"):
            self.dynamic = True  # a namespace written through a dict or a string binds names no AST shows
        self.generic_visit(node)

    def visit_arg(self, node: ast.arg) -> None:
        self._add(node.arg, node)
        self.generic_visit(node)

    def _visit_named(self, node: ast.AST) -> None:
        self._add(node.name, node)  # type: ignore[attr-defined]
        self.generic_visit(node)

    # ast.NodeVisitor dispatches on visit_<NodeClass>, so the mixedCase name is the stdlib contract (S144-P-640).
    visit_FunctionDef = _visit_named  # noqa: N815
    visit_AsyncFunctionDef = _visit_named  # noqa: N815
    visit_ClassDef = _visit_named  # noqa: N815
    visit_TypeVar = _visit_named  # noqa: N815
    visit_ParamSpec = _visit_named  # noqa: N815
    visit_TypeVarTuple = _visit_named  # noqa: N815

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            if alias.name in _MOCK_MODULES and alias.asname:
                self._mock_aliases.add(alias.asname)  # import unittest.mock as um
            self._add(alias.asname or alias.name.split(".")[0], node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        for alias in node.names:
            if alias.name == "*" or alias.name in _NAMESPACE_DICTS or alias.name in _SETTERS:
                self.dynamic = True  # a star import binds names no AST shows; from sys import modules
            if alias.name in _PATCHERS:
                self._imports_patch = True
            if alias.name in _PATCHERS and alias.asname not in (None, alias.name):
                self.dynamic = True  # from unittest.mock import patch as p - p(...) is a patcher call
            if node.module == "unittest" and alias.name == "mock" and alias.asname:
                self._mock_aliases.add(alias.asname)  # from unittest import mock as m
            self._add(alias.asname or alias.name, node)

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        if node.name:
            self._add(node.name, node)
        self.generic_visit(node)

    def visit_Global(self, node: ast.Global) -> None:
        for name in node.names:
            self._add(name, node)

    # The NodeVisitor dispatch name again (S144-P-640).
    visit_Nonlocal = visit_Global  # noqa: N815

    def visit_MatchAs(self, node: ast.MatchAs) -> None:
        if node.name:
            self._add(node.name, node)
        self.generic_visit(node)

    def visit_MatchStar(self, node: ast.MatchStar) -> None:
        if node.name:
            self._add(node.name, node)

    def visit_MatchMapping(self, node: ast.MatchMapping) -> None:
        if node.rest:
            self._add(node.rest, node)
        self.generic_visit(node)


_FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)
_DEFS = (*_FUNCS, ast.ClassDef)
# A def of either name in any class of the file can make an attribute read return anything, and a store of
# __class__ / __bases__ swaps the class an instance or a class looks a method up on.
_ATTR_HOOKS = ("__getattr__", "__getattribute__", "__class__", "__bases__")


def _bound_by(node: ast.AST) -> int:
    """The last line of the statement that binds a name: a class name is bound only once its whole body has run, so
    an assertion inside the body reads an unbound name (NameError), never the class."""
    if isinstance(node, ast.ClassDef):
        return node.end_lineno or node.lineno
    return node.lineno  # type: ignore[attr-defined]


def _unconditional_bindings(tree: ast.Module) -> set[int]:
    """Return the ids of the import, def and class statements of the module body itself or of a module-level
    ``try`` body, at any depth of ``try`` nesting: the ones that run on import. An ``if`` / ``with`` / ``for``
    body, a handler, a def or a class is never entered."""
    out: set[int] = set()
    stack: list[ast.stmt] = list(tree.body)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.Import, ast.ImportFrom, *_DEFS)):
            out.add(id(node))
        elif isinstance(node, (ast.Try, ast.TryStar)):
            stack.extend(node.body)
    return out


def shadowed_roots(rel_paths: list[str]) -> frozenset[str]:
    """Stdlib top-level names that some repo path shadows: a directory or a ``.py`` stem of that name."""
    out: set[str] = set()
    for rel in rel_paths:
        for part in rel.split("/"):
            stem = part.removesuffix(".py")
            if stem in sys.stdlib_module_names:
                out.add(stem)
    return frozenset(out)


def _import_target(node: ast.AST, name: str) -> tuple[str, str | None] | None:
    """(module, attribute-or-None) that the absolute import ``node`` binds to ``name``; None for anything else."""
    if isinstance(node, ast.Import):
        for alias in node.names:
            if alias.asname == name:
                return alias.name, None
            if alias.asname is None and alias.name.split(".")[0] == name:
                return name, None
    if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
        for alias in node.names:
            if (alias.asname or alias.name) == name:
                return node.module, alias.name
    return None


def _resolve_stdlib(module: str, attr: str | None) -> object | None:
    root = module.split(".", 1)[0]
    if root not in sys.stdlib_module_names or root in _NO_IMPORT:
        return None
    try:
        obj: object = importlib.import_module(module)
    except ImportError:
        return None
    if attr is None:
        return obj
    if hasattr(obj, attr):
        return getattr(obj, attr)
    try:
        return importlib.import_module(f"{module}.{attr}")
    except ImportError:
        return None


def _walk_chain(obj: object, chain: list[str]) -> object | None:
    """``obj.a.b...`` for ``chain``; None when ``obj`` is None, a link is missing, or a link before the last is
    not a module or a class (an instance such as ``sys.stdout`` can be swapped at runtime)."""
    for attr in chain:
        if obj is None or not isinstance(obj, (types.ModuleType, type)) or not hasattr(obj, attr):
            return None
        obj = getattr(obj, attr)
    return obj


class _Resolver:
    def __init__(self, tree: ast.Module, shadowed: frozenset[str]) -> None:
        self.bindings = _Bindings()
        self.bindings.visit(tree)
        self.run_on_import = _unconditional_bindings(tree)
        self.shadowed = shadowed
        self.parent: dict[int, ast.AST] = {}
        for node in ast.walk(tree):
            for child in ast.iter_child_nodes(node):
                self.parent[id(child)] = node

    def _plain_class(self, node: ast.AST) -> bool:
        """``node`` is an undecorated class with no keyword and no base but an unrebound ``object``: its metaclass is
        ``type`` and its MRO is itself and ``object``."""
        return (isinstance(node, ast.ClassDef) and not node.decorator_list and not node.keywords
                and "object" not in self.bindings.by_name
                and all(isinstance(base, ast.Name) and base.id == "object" for base in node.bases))

    def _plain_def(self, node: ast.AST, text: str) -> str | None:
        """Why the module-level def or class ``node`` is always true, or None unless it is undecorated and (for a
        class) plain (``_plain_class``)."""
        if not isinstance(node, _DEFS) or node.decorator_list:
            return None
        if isinstance(node, ast.ClassDef):
            if not self._plain_class(node):
                return None
            return f"class {text} is a class object, always true - the call or the instance was dropped"
        return f"def {text} is a function object, always true - the call was dropped"

    def _method_def(self, cls: ast.ClassDef, attr: str) -> bool:
        """Slice (c): ``attr`` is an undecorated def of ``cls``'s own body, every binding of the name ``attr``
        anywhere in the file is an undecorated def directly in some class body, no class of the file defines
        ``__getattr__`` / ``__getattribute__``, and the file stores no ``__class__`` / ``__bases__``."""
        if any(hook in self.bindings.by_name or hook in self.bindings.attr_names for hook in _ATTR_HOOKS):
            return False
        if not any(isinstance(stmt, _FUNCS) and stmt.name == attr for stmt in cls.body):
            return False
        return all(isinstance(b, _FUNCS) and not b.decorator_list and isinstance(self.parent.get(id(b)), ast.ClassDef)
                   for b in self.bindings.by_name.get(attr, []))

    def _method_subject(self, root: str, attr: str, anchor: ast.AST, text: str) -> str | None:
        """Slice (c): why ``root.attr`` read in the method that directly holds ``anchor`` is always true, ``root``
        being that method's first parameter (``self``, or ``cls`` under a bare ``@classmethod``) and ``attr`` a
        method def of its plain class; None otherwise."""
        below, method = anchor, self.parent.get(id(anchor))
        while method is not None and not isinstance(method, (*_FUNCS, ast.Lambda, ast.ClassDef)):
            below, method = method, self.parent.get(id(method))
        if not isinstance(method, _FUNCS) or not any(stmt is below for stmt in method.body):
            return None  # a decorator, default or annotation runs in the enclosing scope, not the method
        cls = self.parent.get(id(method))
        if not isinstance(cls, ast.ClassDef) or not self._plain_class(cls) or not self._method_def(cls, attr):
            return None
        if method.decorator_list:
            deco = method.decorator_list
            if not (len(deco) == 1 and isinstance(deco[0], ast.Name) and deco[0].id == "classmethod"
                    and "classmethod" not in self.bindings.by_name):
                return None
        params = [*method.args.posonlyargs, *method.args.args]
        if not params or params[0].arg != root:
            return None
        local = _Bindings()
        local.visit(method)
        if local.by_name.get(root) != [params[0]]:
            return None  # the first parameter is rebound, shadowed or declared global / nonlocal in the method
        return f"{text} is a method object, always true - the call was dropped"

    def resolve(self, subject: ast.AST, line: int, anchor: ast.AST | None = None) -> str | None:
        """Why ``subject`` is always true, or None when it cannot be proven from the module alone. ``anchor`` is the
        assertion node, which places a ``self.m`` / ``cls.m`` subject in its method."""
        if self.bindings.dynamic:
            return None
        chain: list[str] = []
        node = subject
        while isinstance(node, ast.Attribute):
            chain.append(node.attr)
            node = node.value
        if not isinstance(node, ast.Name):
            return None
        chain.reverse()
        root = node.id
        if any(part in self.bindings.attr_names for part in (root, *chain)):
            return None  # rebound or patched somewhere in the file - it can be falsy
        text = ast.unparse(subject)
        binds = self.bindings.by_name.get(root, [])
        if len(chain) == 1 and anchor is not None:
            reason = self._method_subject(root, chain[0], anchor, text)
            if reason:
                return reason
        if not binds:
            obj = _walk_chain(getattr(builtins, root, None), chain)
            if obj is not None and _always_true_object(obj):
                return f"builtin {text} is always true - the call was dropped"
            return None
        if not all(id(b) in self.run_on_import and _bound_by(b) < line for b in binds):
            return None
        if any(isinstance(b, _DEFS) for b in binds):
            if len(binds) != 1:
                return None
            if not chain:  # slice (b): the one binding of a bare name is a module-level def or class
                return self._plain_def(binds[0], text)
            # slice (c): C.m on a module-level plain class C whose own body defs m; a longer chain is not resolved
            if len(chain) == 1 and self._plain_class(binds[0]) and self._method_def(binds[0], chain[0]):
                return f"{text} is a function object, always true - the call was dropped"
            return None
        targets = {_import_target(b, root) for b in binds}
        if len(targets) != 1 or None in targets:
            return None
        module, attr = targets.pop()  # type: ignore[misc]
        if module.split(".")[0] in self.shadowed:
            return None  # a repo path of that name can win the import
        obj = _walk_chain(_resolve_stdlib(module, attr), chain)
        if obj is not None and _always_true_object(obj):
            return f"{text} is a {type(obj).__name__} object, always true - the call was dropped"
        return None


def _subject(node: ast.AST) -> ast.AST | None:
    """The tested expression of an assertion, with ``X is not None`` read as ``X``."""
    test: ast.AST | None = None
    if isinstance(node, ast.Assert):
        test = node.test
    elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
          and node.func.attr in ("assertTrue", "assertIsNotNone") and node.args
          and not isinstance(node.args[0], ast.Starred)):
        test = node.args[0]
    if (isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], ast.IsNot)
            and isinstance(test.comparators[0], ast.Constant) and test.comparators[0].value is None):
        test = test.left
    return test


def scan_tree(tree: ast.Module, shadowed: frozenset[str] = frozenset()) -> list[tuple[int, str]]:
    """(line, reason) for every assertion in ``tree`` whose subject is a stdlib, builtin or module-level def / class
    object."""
    resolver: _Resolver | None = None
    hits: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        subject = _subject(node)
        if not isinstance(subject, (ast.Name, ast.Attribute)):
            continue
        resolver = resolver or _Resolver(tree, shadowed)
        reason = resolver.resolve(subject, node.lineno, node)
        if reason:
            hits.append((node.lineno, reason))
    return sorted(set(hits))


def scan_source(src: str, shadowed: frozenset[str] = frozenset()) -> list[tuple[int, str]]:
    return scan_tree(ast.parse(src), shadowed)


def _tree_hits() -> tuple[dict[str, tuple[tuple[int, str], ...]], int, int]:
    out: dict[str, tuple[tuple[int, str], ...]] = {}
    scanned = 0
    asserts = 0
    paths = repo_files(REPO_ROOT, ("*.py",))
    shadowed = shadowed_roots([relative_posix(path) for path in paths])
    for path in paths:
        rel = relative_posix(path)
        if rel.startswith(_VENDORED_PREFIX):
            continue
        scanned += 1
        src = path.read_text(encoding="utf-8")
        if "assert" not in src:
            continue
        tree = ast.parse(src)
        asserts += sum(1 for node in ast.walk(tree) if isinstance(node, ast.Assert))
        hits = scan_tree(tree, shadowed)
        if hits:
            out[rel] = tuple(hits)
    return out, scanned, asserts


def test_no_assertion_tests_a_stdlib_or_builtin_callable_object():
    out, scanned, asserts = _tree_hits()
    assert scanned > 2000, f"walker reached only {scanned} modules - an empty walk reads as clean"
    assert asserts > 10000, f"only {asserts} assert statements seen - the scanner or the walk went blind"
    assert out == _BASELINE


def test_scanner_is_live():
    flagged = {
        "os.path.exists": "import os\ndef t():\n    assert os.path.exists\n",
        "import os.path": "import os.path\ndef t():\n    assert os.path.isfile\n",
        "shutil.which with msg": "import shutil\ndef t():\n    assert shutil.which, 'msg'\n",
        "aliased module": "import os.path as osp\ndef t():\n    assert osp.isdir\n",
        "from-import function": "from os.path import isfile\ndef t():\n    assert isfile\n",
        "from-import module": "from os import path\ndef t():\n    assert path\n",
        "bare module": "import json\ndef t():\n    assert json\n",
        "stdlib class": "import collections\ndef t():\n    assert collections.OrderedDict\n",
        "import under module-level try": "try:\n    import json\nexcept ImportError:\n    raise\n"
                                         "def t():\n    assert json.loads\n",
        "import twice": "import os\nimport os\ndef t():\n    assert os.getcwd\n",
        "import in a nested try": "try:\n    try:\n        import json\n    finally:\n        pass\nexcept ImportError:\n"
                                  "    raise\ndef t():\n    assert json.loads\n",
        "stdlib class method": "import json\ndef t():\n    assert json.JSONDecoder.decode\n",
        "module-level assert below the import": "import os\nassert os.path.exists\n",
        "plain keyword elsewhere": "import os\ndef t():\n    print(end='')\n    assert os.path.exists\n",
        "setattr naming a constant": "import os\nclass C:\n    pass\ndef t():\n    setattr(C, 'x', 1)\n"
                                     "    assert os.path.exists\n",
        "method descriptor": "def t():\n    assert str.startswith\n",
        "builtin function": "def t():\n    assert callable\n",
        "builtin class": "def t():\n    assert int\n",
        "builtins module chain": "import builtins\ndef t():\n    assert builtins.callable\n",
        "is not None": "import os\ndef t():\n    assert os.path.exists is not None\n",
        "assertTrue": "import os\nclass T:\n    def test(self):\n        self.assertTrue(os.path.exists)\n",
        "assertIsNotNone": "import os\nclass T:\n    def test(self):\n        self.assertIsNotNone(os.getcwd)\n",
        "production assert": "import shutil\ndef run():\n    assert shutil.which, 'no tool'\n    return 1\n",
        # slice (b): a module-level undecorated def or plain class
        "module-level def": "def helper():\n    return 0\ndef t():\n    assert helper\n",
        "module-level async def": "async def helper():\n    return 0\ndef t():\n    assert helper\n",
        "plain class": "class Box:\n    pass\ndef t():\n    assert Box\n",
        "class with an object base": "class Box(object):\n    pass\ndef t():\n    assert Box\n",
        "generic class": "class Box[T]:\n    pass\ndef t():\n    assert Box\n",
        "class whose instances are falsy": "class Box:\n    def __bool__(self):\n        return False\n"
                                           "def t():\n    assert Box\n",
        "def is not None": "def helper():\n    return 0\ndef t():\n    assert helper is not None\n",
        "def assertTrue": "def helper():\n    return 0\nclass T:\n    def test(self):\n        self.assertTrue(helper)\n",
        "def in a module-level try": "try:\n    def helper():\n        return 0\nexcept ImportError:\n    raise\n"
                                     "def t():\n    assert helper\n",
        "module-level assert below the def": "def helper():\n    return 0\nassert helper\n",
        "class with a msg": "class Box:\n    pass\ndef t():\n    assert Box, 'msg'\n",
        # slice (c): self.m / cls.m / C.m naming an undecorated def of a plain class
        "self method": "class C:\n    def ready(self):\n        return 0\n    def t(self):\n        assert self.ready\n",
        "self method assertTrue": "class T:\n    def ready(self):\n        return 0\n    def test(self):\n"
                                  "        self.assertTrue(self.ready)\n",
        "self method is not None": "class C:\n    def ready(self):\n        return 0\n    def t(self):\n"
                                   "        assert self.ready is not None\n",
        "self method with a msg": "class C:\n    def ready(self):\n        return 0\n    def t(self):\n"
                                  "        assert self.ready, 'msg'\n",
        "async self method": "class C:\n    async def ready(self):\n        return 0\n    async def t(self):\n"
                             "        assert self.ready\n",
        "self method below its use": "class C:\n    def t(self):\n        assert self.ready\n"
                                     "    def ready(self):\n        return 0\n",
        "first parameter not named self": "class C:\n    def ready(self):\n        return 0\n    def t(me):\n"
                                          "        assert me.ready\n",
        "self method of an object-based class": "class C(object):\n    def ready(self):\n        return 0\n"
                                                "    def t(self):\n        assert self.ready\n",
        "self method of a class nested in a def": "def outer():\n    class C:\n        def ready(self):\n"
                                                  "            return 0\n        def t(self):\n"
                                                  "            assert self.ready\n    return C\n",
        "method overridden by a def in a subclass": "class C:\n    def ready(self):\n        return 0\n"
                                                    "    def t(self):\n        assert self.ready\n"
                                                    "class D(C):\n    def ready(self):\n        return 1\n",
        "cls method in a classmethod": "class C:\n    def ready(self):\n        return 0\n    @classmethod\n"
                                       "    def t(cls):\n        assert cls.ready\n",
        "class-qualified method": "class Box:\n    def m(self):\n        return 0\ndef t():\n    assert Box.m\n",
        "class-qualified method assertTrue": "class Box:\n    def m(self):\n        return 0\nclass T:\n"
                                             "    def test(self):\n        self.assertTrue(Box.m)\n",
        # S144-P-1095 near-misses: each stays flagged, so the hardening below quiets only a real patcher or setter
        "game patch read as an attribute": "import os\ndef t(meta):\n    v = meta.patch\n    assert os.path.exists\n",
        "local named patch, no patcher import": "import os\ndef t(patch):\n    v = patch\n    assert os.path.exists\n",
        "patch imported, only called": "import os\nfrom unittest.mock import patch\ndef t():\n"
                                       "    with patch('json.loads'):\n        assert os.path.exists\n",
        "patch.object called": "import os\nfrom unittest import mock\ndef t():\n"
                               "    with mock.patch.object(os, 'getcwd'):\n        assert os.path.exists\n",
        "patch import aliased to its own name": "import os\nfrom unittest.mock import patch as patch\ndef t():\n"
                                                "    with patch('json.loads'):\n        assert os.path.exists\n",
        "getattr naming a plain attribute": "import os\ndef t():\n    v = getattr(os, 'sep')\n    assert os.path.exists\n",
        "string naming a game patch": "import os\ndef t(d):\n    v = d['patch']\n    assert os.path.exists\n",
        "globals-like local name read": "import os\ndef t(frame):\n    v = frame.f_lineno\n    assert os.path.exists\n",
        # S144-P-1097 near-misses: a patch attribute read on a name that is no mock module alias, or a mock alias
        # whose patcher is only called with a named target or whose non-patcher attribute is bound
        "non-mock module alias, patch read": "import meta as m\nimport os\np = m.patch\ndef t():\n"
                                             "    assert os.path.exists\n",
        "unittest alias, patch read": "import unittest as u\nimport os\np = u.patch\ndef t():\n"
                                      "    assert os.path.exists\n",
        "mock alias, patch only called": "import unittest.mock as um\nimport os\ndef t():\n"
                                         "    with um.patch('json.loads', None):\n        assert os.path.exists\n",
        "mock alias, patch.object only called": "import unittest.mock as um\nimport os\ndef t():\n"
                                                "    with um.patch.object(os, 'getcwd'):\n"
                                                "        assert os.path.exists\n",
        "mock alias, non-patcher attribute bound": "import unittest.mock as um\nimport os\nmm = um.MagicMock\n"
                                                   "def t():\n    assert os.path.exists\n",
        "mock alias, patch read on another name": "from unittest import mock as m\nimport os\ndef t(n):\n"
                                                  "    p = n.patch\n    assert os.path.exists\n",
    }
    for label, src in flagged.items():
        assert scan_source(src), f"scanner missed {label!r}"
    quiet = {
        "called": "import os\ndef t(p):\n    assert os.path.exists(p)\n",
        "module constant": "import os\ndef t():\n    assert os.sep\n",
        "mutable module global": "import sys\ndef t():\n    assert sys.stdout\n",
        "missing attribute": "import os\ndef t():\n    assert os.no_such_name\n",
        "enum class": "import enum\ndef t():\n    assert enum.Enum\n",
        "non-stdlib module": "import mylib\ndef t():\n    assert mylib.helper\n",
        "relative import": "from . import helper\ndef t():\n    assert helper\n",
        "rebound module parameter": "import os\ndef t(os):\n    assert os.path\n",
        "rebound builtin parameter": "def t(callable):\n    assert callable\n",
        "builtin rebound in a class body": "class C:\n    callable = None\n    def t(self):\n        assert callable\n",
        "builtin rebound by walrus": "def t():\n    (callable := None)\n    assert callable\n",
        "builtin rebound by a type param": "def t[callable]():\n    assert callable\n",
        "builtin constant": "def t():\n    assert __debug__\n",
        "a name": "def t(x):\n    assert x\n",
        "import only inside a def": "def f():\n    import os\ndef t():\n    assert os.path.exists\n",
        "import in a def and at module level": "import os\ndef f():\n    import os\n    return os\n"
                                                "def t():\n    assert os.path.exists\n",
        "fallback binding": "try:\n    import tomllib\nexcept ImportError:\n    tomllib = None\n"
                            "def t():\n    assert tomllib\n",
        "deleted name": "import os\ndel os\ndef t():\n    assert os.path\n",
        "global rebind": "import os\ndef f():\n    global os\n    os = None\ndef t():\n    assert os.path\n",
        "not": "import os\ndef t():\n    assert not os.path.exists\n",
        "assertFalse": "import os\nclass T:\n    def test(self):\n        self.assertFalse(os.path.exists)\n",
        "is None": "import os\ndef t():\n    assert os.path.exists is None\n",
        "star import over a builtin": "from mylib import *\ndef t():\n    assert callable\n",
        "star import over a stdlib name": "import os\nfrom mylib import *\ndef t():\n    assert os.path.exists\n",
        "patched stdlib attribute": "import os\ndef t():\n    os.path.exists = None\n    assert os.path.exists\n",
        "deleted stdlib attribute": "import os\ndef t():\n    del os.path.exists\n    assert os.path.exists\n",
        "setattr by name": "import os\ndef t():\n    setattr(os.path, 'exists', None)\n    assert os.path.exists\n",
        "monkeypatched stdlib attribute": "import os\ndef t(monkeypatch):\n"
                                          "    monkeypatch.setattr(os.path, 'exists', None)\n    assert os.path.exists\n",
        "monkeypatched by dotted string": "import os\ndef t(monkeypatch):\n"
                                          "    monkeypatch.setattr('os.path.exists', None)\n    assert os.path.exists\n",
        "mock.patch by dotted string": "import os\nfrom unittest import mock\n@mock.patch('os.path.exists', None)\n"
                                       "def t():\n    assert os.path.exists\n",
        "patch.object": "import os\nfrom unittest import mock\ndef t():\n"
                        "    with mock.patch.object(os.path, 'exists', None):\n        assert os.path.exists\n",
        "setattr with a computed name": "import os\ndef t(n):\n    setattr(os.path, n, None)\n    assert os.path.exists\n",
        "delattr with a computed name": "import os\ndef t(n):\n    delattr(os.path, n)\n    assert os.path.exists\n",
        "patched builtin": "import builtins\ndef t():\n    builtins.callable = None\n    assert callable\n",
        "__builtins__ subscript": "def t():\n    __builtins__['callable'] = None\n    assert callable\n",
        "globals() write": "import os\ndef t():\n    globals()['os'] = None\n    assert os.path\n",
        "vars() write": "import os\ndef t():\n    vars(os)['path'] = None\n    assert os.path\n",
        "locals() call": "def t():\n    locals()\n    assert callable\n",
        "module __dict__ write": "import os\ndef t():\n    os.__dict__['path'] = None\n    assert os.path\n",
        "builtins __dict__ write": "import builtins\ndef t():\n    builtins.__dict__['callable'] = None\n"
                                   "    assert callable\n",
        "sys.modules __dict__ write": "import os\nimport sys\ndef t():\n"
                                      "    sys.modules[__name__].__dict__['os'] = None\n    assert os.path\n",
        "exec rebind": "import os\ndef t():\n    exec('os = None')\n    assert os.path\n",
        "eval call": "def t():\n    eval('1')\n    assert callable\n",
        "patch.multiple keyword": "import os\nfrom unittest import mock\ndef t():\n"
                                  "    with mock.patch.multiple(os.path, exists=None):\n        assert os.path.exists\n",
        "patch.multiple ** keywords": "import os\nfrom unittest import mock\ndef t(kw):\n"
                                      "    with mock.patch.multiple(os.path, **kw):\n        assert os.path.exists\n",
        "patch.object computed name": "import os\nfrom unittest import mock\ndef t(n):\n"
                                      "    with mock.patch.object(os.path, n, None):\n        assert os.path.exists\n",
        "patch computed target": "import os\nfrom unittest.mock import patch\ndef t(target):\n"
                                 "    with patch(target, None):\n        assert os.path.exists\n",
        "object.__setattr__ computed": "import os\ndef t():\n    object.__setattr__(os.path, 'ex' + 'ists', None)\n"
                                       "    assert os.path.exists\n",
        "aliased setattr": "import os\ndef t(n):\n    sa = setattr\n    sa(os.path, n, None)\n    assert os.path.exists\n",
        "setattr in a partial": "import functools\nimport os\ndef t(n):\n    functools.partial(setattr, os.path)(n, None)\n"
                                "    assert os.path.exists\n",
        "computed setitem": "import os\ndef t(monkeypatch, k):\n    monkeypatch.setitem(os.path.__dict__, k, None)\n"
                            "    assert os.path.exists\n",
        "computed sys.modules key": "import sys\nimport types\nsys.modules['js' + 'on'] = types.SimpleNamespace(loads=None)\n"
                                    "import json\ndef t():\n    assert json.loads\n",
        "monkeypatch.setitem sys.modules": "import os\nimport sys\ndef t(monkeypatch):\n"
                                           "    monkeypatch.setitem(sys.modules, 'o' + 's', None)\n    assert os.getcwd\n",
        "from sys import modules": "from sys import modules\nimport json\ndef t():\n    assert json.loads\n",
        "patch.dict sys.modules by string": "import json\nfrom unittest import mock\n"
                                            "@mock.patch.dict('sys.modules', {'json': None})\ndef t():\n"
                                            "    assert json.loads\n",
        "chain through an instance": "import sys\ndef t():\n    assert sys.stdout.write\n",
        "redirected stdout": "import contextlib\nimport sys\ndef t():\n"
                             "    with contextlib.redirect_stdout(None):\n        assert sys.stdout.write\n",
        "import under TYPE_CHECKING": "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import json\n"
                                      "def t():\n    assert json.loads\n",
        "import under if False": "if False:\n    import json\ndef t():\n    assert json.loads\n",
        "import in an except handler": "try:\n    pass\nexcept ImportError:\n    import json\n"
                                       "def t():\n    assert json.loads\n",
        "import under with": "import contextlib\nwith contextlib.suppress(ImportError):\n    import json\n"
                             "def t():\n    assert json.loads\n",
        "assert above the import": "assert json.loads\nimport json\n",
        "attribute store named like the root": "import os\nimport sys\ndef t():\n"
                                                 "    sys.modules[__name__].os = None\n    assert os.path\n",
        # slice (b) near-misses: each leaves a def or class subject alone
        "def called": "def helper():\n    return 0\ndef t():\n    assert helper()\n",
        "not def": "def helper():\n    return 0\ndef t():\n    assert not helper\n",
        "def is None": "def helper():\n    return 0\ndef t():\n    assert helper is None\n",
        "decorated def": "import functools\n@functools.lru_cache\ndef helper():\n    return 0\ndef t():\n"
                         "    assert helper\n",
        "decorated class": "import dataclasses\n@dataclasses.dataclass\nclass Box:\n    pass\ndef t():\n    assert Box\n",
        "class with a base": "from mylib import Base\nclass Box(Base):\n    pass\ndef t():\n    assert Box\n",
        "class with an enum base": "import enum\nclass Box(enum.Enum):\n    pass\ndef t():\n    assert Box\n",
        "class with a metaclass": "class Box(metaclass=Meta):\n    pass\ndef t():\n    assert Box\n",
        "class with a keyword": "class Box(flag=True):\n    pass\ndef t():\n    assert Box\n",
        "class with a starred base": "class Box(*bases):\n    pass\ndef t():\n    assert Box\n",
        "object rebound in the file": "object = list\nclass Box(object):\n    pass\ndef t():\n    assert Box\n",
        "def rebound below": "def helper():\n    return 0\nhelper = None\ndef t():\n    assert helper\n",
        "def defined twice": "def helper():\n    return 0\ndef helper():\n    return 1\ndef t():\n    assert helper\n",
        "def deleted": "def helper():\n    return 0\ndel helper\ndef t():\n    assert helper\n",
        "def global rebind": "def helper():\n    return 0\ndef f():\n    global helper\n    helper = None\n"
                             "def t():\n    assert helper\n",
        "def shadowed by a parameter": "def helper():\n    return 0\ndef t(helper):\n    assert helper\n",
        "def shadowed by a loop name": "def helper():\n    return 0\nfor helper in ():\n    pass\n"
                                       "def t():\n    assert helper\n",
        "def under if": "import sys\nif sys.platform:\n    def helper():\n        return 0\ndef t():\n    assert helper\n",
        "def under TYPE_CHECKING": "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    def helper():\n"
                                   "        return 0\ndef t():\n    assert helper\n",
        "def in an except handler": "try:\n    pass\nexcept ImportError:\n    def helper():\n        return 0\n"
                                    "def t():\n    assert helper\n",
        "def under with": "import contextlib\nwith contextlib.suppress(ImportError):\n    def helper():\n"
                          "        return 0\ndef t():\n    assert helper\n",
        "def only in a class body": "class C:\n    def helper(self):\n        return 0\n    def t(self):\n"
                                    "        assert helper\n",
        "def nested in a def": "def outer():\n    def helper():\n        return 0\n    assert helper\n",
        "assert above the def": "assert helper\ndef helper():\n    return 0\n",
        "def monkeypatched by name": "def helper():\n    return 0\ndef t(monkeypatch, mod):\n"
                                     "    monkeypatch.setattr(mod, 'helper', None)\n    assert helper\n",
        "def patched by dotted string": "from unittest import mock\ndef helper():\n    return 0\n"
                                        "@mock.patch('pkg.mod.helper', None)\ndef t():\n    assert helper\n",
        "def stored as a module attribute": "import sys\ndef helper():\n    return 0\ndef t():\n"
                                            "    sys.modules[__name__].helper = None\n    assert helper\n",
        "def rebound via the module dict": "import sys\ndef helper():\n    return 0\ndef t():\n"
                                           "    sys.modules[__name__].__dict__['helper'] = None\n    assert helper\n",
        "def rebound via globals()": "def helper():\n    return 0\ndef t():\n    globals()['helper'] = None\n"
                                     "    assert helper\n",
        "def rebound by exec": "def helper():\n    return 0\ndef t():\n    exec('helper = None')\n    assert helper\n",
        "def under a star import": "def helper():\n    return 0\nfrom mylib import *\ndef t():\n    assert helper\n",
        "class asserting itself in its body": "class Box:\n    x = 1\n    assert Box\n",
        "def attribute chain (slice c)": "def helper():\n    return 0\ndef t():\n    assert helper.__wrapped__\n",
        "def rebound by walrus": "def helper():\n    return 0\ndef t():\n    (helper := None)\n    assert helper\n",
        "pytest fixture taken as a parameter": "import pytest\n@pytest.fixture\ndef calls():\n    return []\n"
                                                 "def t(calls):\n    assert calls\n",
        "def and an import of one name":"from mylib import helper\ndef helper():\n    return 0\ndef t():\n"
                                         "    assert helper\n",
        # slice (c) near-misses: each leaves a self.m / cls.m / C.m subject alone
        "self method called": "class C:\n    def ready(self):\n        return 0\n    def t(self):\n        assert self.ready()\n",
        "not self method": "class C:\n    def ready(self):\n        return 0\n    def t(self):\n        assert not self.ready\n",
        "self method is None": "class C:\n    def ready(self):\n        return 0\n    def t(self):\n        assert self.ready is None\n",
        "self method chain": "class C:\n    def ready(self):\n        return 0\n    def t(self):\n        assert self.ready.__func__\n",
        "decorated class method subject": "import dataclasses\n@dataclasses.dataclass\nclass C:\n    def ready(self):\n        return 0\n    def t(self):\n        assert self.ready\n",
        "method of a class with a base": "from mylib import Base\nclass C(Base):\n    def ready(self):\n        return 0\n    def t(self):\n        assert self.ready\n",
        "method of a class with a metaclass": "class C(metaclass=Meta):\n    def ready(self):\n        return 0\n    def t(self):\n        assert self.ready\n",
        "method of a class with a keyword": "class C(flag=True):\n    def ready(self):\n        return 0\n    def t(self):\n        assert self.ready\n",
        "property": "class C:\n    @property\n    def ready(self):\n        return 0\n    def t(self):\n        assert self.ready\n",
        "staticmethod subject": "class C:\n    @staticmethod\n    def ready():\n        return 0\n    def t(self):\n        assert self.ready\n",
        "decorated test method": "import pytest\nclass C:\n    def ready(self):\n        return 0\n    @pytest.mark.slow\n    def t(self):\n        assert self.ready\n",
        "staticmethod holding the assert": "class C:\n    def ready(self):\n        return 0\n    @staticmethod\n    def t(self):\n        assert self.ready\n",
        "classmethod rebound in the file": "classmethod = staticmethod\nclass C:\n    def ready(self):\n        return 0\n    @classmethod\n    def t(cls):\n        assert cls.ready\n",
        "__getattr__ in the class": "class C:\n    def ready(self):\n        return 0\n    def __getattr__(self, name):\n        return None\n    def t(self):\n        assert self.ready\n",
        "__getattribute__ in another class": "class C:\n    def ready(self):\n        return 0\n    def t(self):\n        assert self.ready\nclass D(C):\n    def __getattribute__(self, name):\n        return None\n",
        "__getattribute__ stored as an attribute": "class C:\n    def ready(self):\n        return 0\n    def t(self):\n        assert self.ready\nC.__getattribute__ = lambda self, name: None\n",
        "non-def binding in a subclass": "class C:\n    def ready(self):\n        return 0\n    def t(self):\n        assert self.ready\nclass D(C):\n    ready = None\n",
        "method defined under if in the class": "import sys\nclass C:\n    if sys.platform:\n        def ready(self):\n            return 0\n    def t(self):\n        assert self.ready\n",
        "class-level name only": "class C:\n    ready = None\n    def t(self):\n        assert self.ready\n",
        "method of another class only": "class D:\n    def ready(self):\n        return 0\nclass C:\n    def t(self):\n        assert self.ready\n",
        "instance attribute store": "class C:\n    def ready(self):\n        return 0\n    def setup(self):\n        self.ready = None\n    def t(self):\n        assert self.ready\n",
        "setattr on self by name": "class C:\n    def ready(self):\n        return 0\n    def t(self):\n        setattr(self, 'ready', None)\n        assert self.ready\n",
        "instance __dict__ write": "class C:\n    def ready(self):\n        return 0\n    def t(self):\n        self.__dict__['ready'] = None\n        assert self.ready\n",
        "vars of self": "class C:\n    def ready(self):\n        return 0\n    def t(self):\n        vars(self).update(ready=None)\n        assert self.ready\n",
        "keyword named like the method": "class C:\n    def ready(self):\n        return 0\n    def t(self):\n        print(ready=1)\n        assert self.ready\n",
        "local named like the method": "class C:\n    def ready(self):\n        return 0\n    def t(self):\n        ready = None\n        assert self.ready\n",
        "module global named like the method": "ready = None\nclass C:\n    def ready(self):\n        return 0\n    def t(self):\n        assert self.ready\n",
        "self rebound in the method": "class C:\n    def ready(self):\n        return 0\n    def t(self, other):\n        self = other\n        assert self.ready\n",
        "self shadowed by a comprehension": "class C:\n    def ready(self):\n        return 0\n    def t(self, xs):\n        assert [self for self in xs]\n        assert self.ready\n",
        "assert in a nested def": "class C:\n    def ready(self):\n        return 0\n    def t(self):\n        def inner():\n            assert self.ready\n        inner()\n",
        "assert in a nested def that takes self": "class C:\n    def ready(self):\n        return 0\n    def t(self):\n        def inner(self):\n            assert self.ready\n        inner(1)\n",
        "assertTrue in a lambda": "class C:\n    def ready(self):\n        return 0\n    def t(self):\n        f = lambda: self.assertTrue(self.ready)\n        f()\n",
        "assertTrue in a default": "class Outer:\n    def ready(self):\n        return 0\n    def o(self):\n        class C:\n            def ready(self):\n                return 0\n            def t(self, x=self.assertTrue(self.ready)):\n                return x\n        return C\n",
        "subject not the first parameter": "class C:\n    def ready(self):\n        return 0\n    def t(self, other):\n        assert other.ready\n",
        "module-level function with a self parameter": "def ready():\n    return 0\ndef t(self):\n    assert self.ready\n",
        "assert in the class body": "class C:\n    def ready(self):\n        return 0\n    assert C.ready\n",
        "method with no parameters": "class C:\n    def ready(self):\n        return 0\n    def t():\n        assert self.ready\n",
        "method with only *args": "class C:\n    def ready(self):\n        return 0\n    def t(*args):\n        assert args.ready\n",
        "class-qualified method of a rebound class": "class Box:\n    def m(self):\n        return 0\nBox = None\ndef t():\n    assert Box.m\n",
        "class-qualified method of a decorated class": "import dataclasses\n@dataclasses.dataclass\nclass Box:\n    def m(self):\n        return 0\ndef t():\n    assert Box.m\n",
        "class-qualified method of a class with a base": "from mylib import Base\nclass Box(Base):\n    def m(self):\n        return 0\ndef t():\n    assert Box.m\n",
        "class-qualified property": "class Box:\n    @property\n    def m(self):\n        return 0\ndef t():\n    assert Box.m\n",
        "class-qualified class attribute": "class Box:\n    m = None\ndef t():\n    assert Box.m\n",
        "class-qualified method under if": "class Box:\n    def m(self):\n        return 0\nif True:\n    Box = None\ndef t():\n    assert Box.m\n",
        "class-qualified method store": "class Box:\n    def m(self):\n        return 0\ndef t():\n    Box.m = None\n    assert Box.m\n",
        "class-qualified method above the class": "assert Box.m\nclass Box:\n    def m(self):\n        return 0\n",
        "class nested in a def, qualified": "def outer():\n    class Box:\n        def m(self):\n            return 0\n    assert Box.m\n",
        "__class__ store on self": "class C:\n    def ready(self):\n        return 0\n    def t(self, o):\n        self.__class__ = o\n        assert self.ready\n",
        "__class__ set by name": "class C:\n    def ready(self):\n        return 0\n    def t(self, o):\n        object.__setattr__(self, '__class__', o)\n        assert self.ready\n",
        "__bases__ store": "class C:\n    def ready(self):\n        return 0\n    def t(self):\n        assert self.ready\nclass D(C):\n    pass\nD.__bases__ = (object,)\n",
        "__class__ store, class-qualified": "class Box:\n    def m(self):\n        return 0\ndef t(b, o):\n    b.__class__ = o\n    assert Box.m\n",
        "class-qualified method with __getattr__": "class Box:\n    def m(self):\n        return 0\n    def __getattr__(self, name):\n        return None\ndef t():\n    assert Box.m\n",
        # S144-P-1095: a patcher or setter reached through a name no call site shows, or a namespace written
        # through a frame or a function's globals; each target is computed so no string constant names it
        "aliased patch import": "from unittest.mock import patch as p\nimport os\ndef t():\n"
                                "    with p('os.path.' + 'ex' + 'ists', None):\n        assert os.path.exists\n",
        "patch bound to a name": "from unittest.mock import patch\nimport os\np = patch\ndef t():\n"
                                 "    with p('os.path.' + 'ex' + 'ists', None):\n        assert os.path.exists\n",
        "patch.object bound to a name": "from unittest.mock import patch\nimport os\npo = patch.object\ndef t():\n"
                                        "    with po(os.path, 'ex' + 'ists', None):\n        assert os.path.exists\n",
        "mock.patch bound to a name": "from unittest import mock\nimport os\np = mock.patch\ndef t():\n"
                                      "    with p('os.path.' + 'ex' + 'ists', None):\n        assert os.path.exists\n",
        "mock.patch.object bound to a name": "from unittest import mock\nimport os\npo = mock.patch.object\ndef t():\n"
                                             "    with po(os.path, 'ex' + 'ists', None):\n        assert os.path.exists\n",
        "getattr naming a setter": "import builtins\nimport os\ndef t():\n"
                                   "    getattr(builtins, 'setattr')(os.path, 'ex' + 'ists', None)\n    assert os.path.exists\n",
        "getattr with a computed name": "import builtins\nimport os\ndef t():\n"
                                        "    getattr(builtins, 'set' + 'attr')(os.path, 'ex' + 'ists', None)\n"
                                        "    assert os.path.exists\n",
        "getattr naming a patcher": "from unittest import mock\nimport os\ndef t():\n"
                                    "    with getattr(mock, 'patch')('os.path.' + 'ex' + 'ists', None):\n"
                                    "        assert os.path.exists\n",
        "f_globals": "import sys\ndef t():\n    sys._getframe().f_globals['call' + 'able'] = None\n    assert callable\n",
        "f_locals": "import inspect\ndef t():\n    inspect.currentframe().f_back.f_locals['call' + 'able'] = None\n"
                    "    assert callable\n",
        "f_builtins": "import sys\ndef t():\n    sys._getframe().f_builtins['call' + 'able'] = None\n    assert callable\n",
        "getattr naming f_globals": "import sys\ndef t():\n    getattr(sys._getframe(), 'f_globals')['call' + 'able'] = None\n"
                                    "    assert callable\n",
        "__globals__": "def helper():\n    return 0\ndef t():\n    t.__globals__['hel' + 'per'] = None\n    assert helper\n",
        # S144-P-1097: a patcher read as a value through a module alias of unittest.mock or mock, wherever the
        # alias import sits in the file
        "unittest.mock alias, patch bound": "import unittest.mock as um\nimport os\np = um.patch\ndef t():\n"
                                            "    with p('os.path.' + 'ex' + 'ists', None):\n"
                                            "        assert os.path.exists\n",
        "unittest.mock alias, patch.object bound": "import unittest.mock as um\nimport os\npo = um.patch.object\n"
                                                   "def t():\n    with po(os.path, 'ex' + 'ists', None):\n"
                                                   "        assert os.path.exists\n",
        "mock from-import alias, patch bound": "from unittest import mock as m\nimport os\np = m.patch\ndef t():\n"
                                               "    with p('os.path.' + 'ex' + 'ists', None):\n"
                                               "        assert os.path.exists\n",
        "mock from-import alias, patch.object bound": "from unittest import mock as m\nimport os\n"
                                                      "po = m.patch.object\ndef t():\n"
                                                      "    with po(os.path, 'ex' + 'ists', None):\n"
                                                      "        assert os.path.exists\n",
        "third-party mock alias, patch bound": "import mock as m\nimport os\np = m.patch\ndef t():\n"
                                               "    with p('os.path.' + 'ex' + 'ists', None):\n"
                                               "        assert os.path.exists\n",
        "mock alias, patch.multiple bound": "import unittest.mock as um\nimport os\npm = um.patch.multiple\n"
                                            "def t(kw):\n    with pm(os.path, **kw):\n        assert os.path.exists\n",
        "mock alias imported below the read": "import os\ndef t():\n    p = um.patch\n"
                                              "    with p('os.path.' + 'ex' + 'ists', None):\n"
                                              "        assert os.path.exists\nimport unittest.mock as um\n",
        "mock alias imported in a function": "import os\ndef t():\n    import unittest.mock as um\n    p = um.patch\n"
                                             "    with p('os.path.' + 'ex' + 'ists', None):\n"
                                             "        assert os.path.exists\n",
    }
    for label, src in quiet.items():
        assert not scan_source(src), f"scanner flagged legal {label!r}: {scan_source(src)}"
    shadowed_src = "import json\ndef t():\n    assert json.loads\n"
    assert scan_source(shadowed_src), "control for the shadowed-root case must flag without a shadow"
    assert not scan_source(shadowed_src, frozenset({"json"})), "a repo path named json can win the import"


def test_shadowed_roots_reads_every_path_segment():
    rels = ["lib/http/__init__.py", "tft/cv/profile.py", "core/json_util.py", "tools/x.py", "a/b/types.py"]
    assert shadowed_roots(rels) == frozenset({"http", "profile", "types"})
    assert shadowed_roots([]) == frozenset()


def test_baseline_names_only_real_files():
    for rel in _BASELINE:
        assert (REPO_ROOT / rel).is_file(), rel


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
