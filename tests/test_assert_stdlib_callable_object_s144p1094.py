r"""No assertion in the tree tests a stdlib, builtin or module-level function, class or module object (S144-P-1094).

A function, a class or a module is always true, so an assertion whose subject resolves to one of them cannot fail:
the call was dropped (``assert os.path.exists`` for ``assert os.path.exists(p)``, ``assert callable`` for
``assert callable(x)``) and the test reads green on a broken tree. S144-P-1089 / S144-P-1092 pin the purely
syntactic truthy shapes (a lambda, a display, a pathlib or iterator object); this guard pins the shapes that need a
binding to resolve. Measured 2026-12-13 with ruff 0.17.3, ``ruff check --isolated --select ALL --preview`` over a
probe module holding every shape below: only S101 (a bare ``assert`` exists) and PT009 (a unittest spelling) fire,
so nothing names the truthy subject and a new one lands unseen.

This holds slices (a) and (b) of the split row S144-P-1094 (cut from S144-P-1093, which did not converge): stdlib
and builtin subjects (a), and a bare name bound to a module-level def or class of the same file (b). A
``self.m`` / ``cls.m`` / ``C.m`` method or any attribute chain on a def or class (slice c) is not resolved here at
all.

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
  on it, and a new one would still read as a dropped call.

Every link of a chain before the last must be a module or a class, so a chain through an instance
(``sys.stdout.write``, which ``contextlib.redirect_stdout(None)`` or pythonw makes fail) is never resolved.

Nothing at all is resolved in a file that holds any of: a star import; a ``globals()`` / ``vars()`` / ``locals()``
call; an ``exec`` / ``eval`` call; any ``__dict__`` or ``modules`` name or attribute, string constants included
(``os.__dict__['path'] = None``, ``self.__dict__.update(...)``, ``sys.modules['json'] = stub``,
``patch.dict('sys.modules', ...)``); any ``__builtins__`` name; a setter or patcher call (``setattr`` / ``delattr`` /
``__setattr__`` / ``__delattr__`` / ``setitem`` / ``delitem`` / ``__setitem__`` / ``__delitem__`` / ``patch`` /
``<x>.object`` / ``<x>.multiple``) that names no string constant among its first two positional arguments or takes
``**`` keywords; or a setter name used as a value (``sa = setattr``, ``partial(setattr, ...)``). Each can bind a name
or an attribute no AST shows. A subject is also left alone when its root or any link of its chain is stored or
deleted as an attribute anywhere in the file (``os.path.exists = None``, ``builtins.callable = None``,
``del os.path``), is any keyword argument's name (``mock.patch.multiple(os.path, exists=None)``), or is named by any
string constant in the file, read as a dotted path's last part (``setattr(os.path, 'exists', None)``,
``monkeypatch.setattr('os.path.exists', None)``, ``mock.patch('os.path.exists', None)``,
``patch.object(os.path, 'exists', None)``). The scan under-reports by design.

Measured 2026-12-13, for slices (a) and (b) alike: no hit across the tree (``tests/_repo_walk``, the vendored
``ops/fleet_kit/`` left out as MAIN's), so the baseline is EMPTY and stays empty. ``test_scanner_is_live`` proves each shape is reported and each
near-miss legal spelling is quiet - every shape the S144-P-1093 verifier rounds R1-R3 and the S144-P-1094 (a)
verifier reproduced as a false positive is one of them - so an empty tree result is a claim about the tree and not
about the pattern.
"""
from __future__ import annotations

import ast
import builtins
import importlib
import re
import sys
import types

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

# A name or attribute that reaches a namespace through a dict: the module table, any object's __dict__.
_NAMESPACE_DICTS = frozenset({"__dict__", "modules"})

# Calls that store or delete an attribute or a key by a name given as an argument.
_SETTERS = frozenset({"setattr", "delattr", "__setattr__", "__delattr__", "setitem", "delitem", "__setitem__",
                      "__delitem__"})
# mock.patch / patch(...) by any receiver; patch.object / patch.multiple by attribute only (object() is a builtin).
_PATCHERS = frozenset({"patch"})
_PATCHER_ATTRS = frozenset({"object", "multiple"})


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

    def _add(self, name: str, node: ast.AST) -> None:
        self.by_name.setdefault(name, []).append(node)

    def visit_Name(self, node: ast.Name) -> None:
        if node.id == "__builtins__" or node.id in _NAMESPACE_DICTS:
            self.dynamic = True  # __builtins__['callable'] = None rebinds a builtin through a dict
        if node.id in _SETTERS and id(node) not in self._call_funcs:
            self.dynamic = True  # sa = setattr / partial(setattr, ...) - a setter no call site names
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            self._add(node.id, node)

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if node.attr in _NAMESPACE_DICTS:
            self.dynamic = True  # os.__dict__['path'] = None / sys.modules['json'] = stub write a namespace
        if node.attr in _SETTERS and id(node) not in self._call_funcs:
            self.dynamic = True  # sa = object.__setattr__ - a setter no call site names
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            self.attr_names.add(node.attr)
        self.generic_visit(node)

    def visit_Constant(self, node: ast.Constant) -> None:
        # 'exists' / 'os.path.exists' as a setattr, monkeypatch.setattr, mock.patch or patch.object target
        if isinstance(node.value, str) and _DOTTED.fullmatch(node.value):
            last = re.split(r"[.:]", node.value)[-1]
            if last in _NAMESPACE_DICTS:
                self.dynamic = True  # patch.dict('sys.modules', ...)
            self.attr_names.add(last)

    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        self._call_funcs.add(id(func))
        name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""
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

    visit_FunctionDef = _visit_named
    visit_AsyncFunctionDef = _visit_named
    visit_ClassDef = _visit_named
    visit_TypeVar = _visit_named
    visit_ParamSpec = _visit_named
    visit_TypeVarTuple = _visit_named

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self._add(alias.asname or alias.name.split(".")[0], node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        for alias in node.names:
            if alias.name == "*" or alias.name in _NAMESPACE_DICTS or alias.name in _SETTERS:
                self.dynamic = True  # a star import binds names no AST shows; from sys import modules
            self._add(alias.asname or alias.name, node)

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        if node.name:
            self._add(node.name, node)
        self.generic_visit(node)

    def visit_Global(self, node: ast.Global) -> None:
        for name in node.names:
            self._add(name, node)

    visit_Nonlocal = visit_Global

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


_DEFS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def _unconditional_bindings(tree: ast.Module) -> set[int]:
    """ids of the import, def and class statements of the module body itself or of a module-level ``try`` body, at
    any depth of ``try`` nesting: the ones that run on import. An ``if`` / ``with`` / ``for`` body, a handler, a def
    or a class is never entered."""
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
            stem = part[:-3] if part.endswith(".py") else part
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
    root = module.split(".")[0]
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

    def _plain_def(self, node: ast.AST, text: str) -> str | None:
        """Why the module-level def or class ``node`` is always true, or None unless it is undecorated and (for a
        class) takes no keyword and no base but an unrebound ``object``, so its metaclass is ``type``."""
        if not isinstance(node, _DEFS) or node.decorator_list:
            return None
        if isinstance(node, ast.ClassDef):
            if node.keywords or "object" in self.bindings.by_name:
                return None
            if not all(isinstance(base, ast.Name) and base.id == "object" for base in node.bases):
                return None
            return f"class {text} is a class object, always true - the call or the instance was dropped"
        return f"def {text} is a function object, always true - the call was dropped"

    def resolve(self, subject: ast.AST, line: int) -> str | None:
        """Why ``subject`` is always true, or None when it cannot be proven from the module alone."""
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
        if not binds:
            obj = _walk_chain(getattr(builtins, root, None), chain)
            if obj is not None and _always_true_object(obj):
                return f"builtin {text} is always true - the call was dropped"
            return None
        if not all(id(b) in self.run_on_import and b.lineno < line for b in binds):  # type: ignore[attr-defined]
            return None
        if any(isinstance(b, _DEFS) for b in binds):
            # slice (b): the one binding of a bare name is a module-level def or class; a chain is slice (c)
            return self._plain_def(binds[0], text) if len(binds) == 1 and not chain else None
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
        reason = resolver.resolve(subject, node.lineno)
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
        "self method (slice c)": "class C:\n    def ready(self):\n        return 0\n    def t(self):\n"
                                 "        assert self.ready\n",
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
        "def attribute chain (slice c)": "def helper():\n    return 0\ndef t():\n    assert helper.__wrapped__\n",
        "class attribute chain (slice c)": "class Box:\n    def m(self):\n        return 0\ndef t():\n"
                                           "    assert Box.m\n",
        "def rebound by walrus": "def helper():\n    return 0\ndef t():\n    (helper := None)\n    assert helper\n",
        "pytest fixture taken as a parameter": "import pytest\n@pytest.fixture\ndef calls():\n    return []\n"
                                                 "def t(calls):\n    assert calls\n",
        "def and an import of one name":"from mylib import helper\ndef helper():\n    return 0\ndef t():\n"
                                         "    assert helper\n",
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
