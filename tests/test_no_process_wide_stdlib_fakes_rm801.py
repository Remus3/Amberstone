"""RM-801 guard: no test fakes a SHARED stdlib attribute process-wide.

`monkeypatch.setattr(mod.subprocess, "run", fake)` (likewise `Popen`,
`urllib.request.urlopen`, `socket.socket`) rebinds the attribute on the one
module object every thread in the pytest(-xdist) worker shares. A leftover
server, poller or fixture thread from an earlier test file then calls the fake
too: its calls land in the fake's record and its own I/O breaks. That is the
CI run 39877078008 failure shape (gw0, linux; LEDGER 1758, fix `ea008366b`).

The scoped form rebinds the MODULE UNDER TEST's own global name to a view of
the real module (`tests/_module_view.py`):

    bind_module_view(monkeypatch, mod, "subprocess", run=fake)

Detection is on the AST, never the text (memory
`feedback_importorskip_vs_rm515_guard`): every `*.setattr(...)`,
builtin `setattr(...)`, `patch(...)` / `patch.object(...)` /
`patch.multiple(...)` call (decorators included) and every plain attribute
assignment, in every .py under `tests/` and `agents/daemon_slayer/tests/`. A
patch target is process-wide when its object expression ends in a shared
stdlib module name (`subprocess`, `urllib.request` / `request`, `socket`) -
through an import alias of the test file, or an alias any tracked module of
the repo binds (`ddr.urllib_request` for `from urllib import request as
urllib_request`) - or its dotted string target ends in one
(`"subprocess.run"`, `"tools.x.subprocess.run"`). A non-literal attribute
name on a shared module (`for attr in (...): setattr(subprocess, attr, f)`)
is resolved through a constant for-loop, else flagged. A value wrapped in
`this_thread_only(...)` is the sanctioned thread-scoped form and passes.

RM-815 closed six shapes the RM-801 verifier found it blind to: a
`sys.modules['subprocess']` entry (stored, patched or read through), a plain
alias variable (`sp = mod.subprocess`, also via `importlib.import_module`),
the module's own dict (`setitem(subprocess.__dict__, ...)`, `vars(...)`,
`patch.dict`), `patch.multiple('subprocess', ...)` on a string target, a
keyword-only `patch.object(target=..., attribute=...)`, and `delattr` /
`del` (siblings swept: `delitem`, `setdefault` / `update`, `import sys as
_s`, `from sys import modules`).

RM-880 (a) widened the attribute set to the 25 process-wide sites in 14 files
the RM-815 census found: `os.name` / `os.kill` / `os.killpg`, `os.path.exists`
/ `isfile` / `isdir` (`path` counts only under an `os`: `x.path` is a request's
or a fixture's path far more often than os.path), `shutil.which`,
`socketserver.BaseServer.serve_forever` and `ssl.SSLContext.load_cert_chain`
(class attributes: one patch reaches every instance). A non-literal name
bound by `@pytest.mark.parametrize("NAME", [...])` resolves like a constant
for-loop, scoped to the decorated function. The RM-411 fault helper is ruled
scoped by design (ALLOWLIST below). RM-880 (b) closed the `this_thread_only`
late-thread gap: a thread a leftover thread starts after install gets the
real function, by creator lineage. RM-880 (c) made the alias pass follow
Python's scopes (`_Scopes`: a function-local `sp = mod.subprocess` no longer
taints a sibling function's `sp = mod.helpers`, and a file-wide first binding
no longer hides a later function's real alias) and read the walrus, tuple /
list target, for / comprehension target (every module walked), `getattr(mod,
'subprocess')` and `mod.__dict__['subprocess']` / `vars(mod)[...]` /
`.__dict__.get(...)` forms, plus a parameter default (`def f(_sp=_sp)`). A
bare shared-module name (`subprocess`) stays that module even where a scope
binds it to a non-module (a parameter, a helper): conservative on purpose;
bound to another shared module, it is that module. Still RM-880: the
tripwires (d).
"""
from __future__ import annotations

import ast
import os
import shutil
import subprocess
import threading
import types
import urllib.request
from functools import lru_cache
from pathlib import Path

import pytest

from tests._module_view import (
    _current_test_file,
    _lineage_of,
    _record_lineage,
    bind_module_view,
    bind_os_path,
    bind_subprocess,
    bind_urlopen,
    bind_which,
    this_thread_only,
)
from tests._repo_walk import iter_repo_files, self_check
from tests._timing_budget import fleet_test_guard

REPO_ROOT = Path(__file__).resolve().parent.parent
SCAN_DIRS = ("tests", "agents/daemon_slayer/tests")

# Shared stdlib module (terminal name of the patched object) -> the attributes
# whose process-wide rebinding this guard refuses.
SHARED_ATTRS: dict[str, frozenset[str]] = {
    "subprocess": frozenset({
        "run", "Popen", "call", "check_call", "check_output",
        "getoutput", "getstatusoutput",
    }),
    # `urllib.request` ends in `request`; only urllib.request owns `urlopen`.
    "request": frozenset({"urlopen"}),
    # `connect`: `socket.socket` ends in `socket` too, so a patch of the
    # CLASS attribute every socket instance shares resolves here (s135 C1:
    # tests/test_routes_tft.py faked socket.socket.connect process-wide).
    "socket": frozenset({"socket", "create_connection", "getaddrinfo", "connect"}),
    # RM-880: the shared attributes the RM-815 census found faked process-wide.
    "os": frozenset({"name", "kill", "killpg"}),
    # `os.path` ends in `path`; read as os.path only under an `os` (_QUALIFIED).
    "path": frozenset({"exists", "isfile", "isdir"}),
    "shutil": frozenset({"which"}),
    # Class attributes: patching one rebinds it for every instance.
    "BaseServer": frozenset({"serve_forever"}),      # socketserver.BaseServer
    "SSLContext": frozenset({"load_cert_chain"}),    # ssl.SSLContext
}

# A terminal that is the shared object only when its parent resolves to the
# named terminal (`os.path`, `mod.os.path`, an `os.path` import alias), never
# a bare `x.path` (`self.path`, a request's path, a fixture's path).
_QUALIFIED = {"path": "os"}

# Import-alias resolution: the module a bare test-file name stands for.
_MODULE_TERMINAL = {
    "subprocess": "subprocess",
    "urllib.request": "request",
    "socket": "socket",
    "os": "os",
    "os.path": "path",
    "shutil": "shutil",
}

# `from <module> import <name> [as <alias>]` forms that bind a terminal.
_FROM_TERMINAL = {
    ("urllib", "request"): "request",
    ("os", "path"): "path",
    ("socketserver", "BaseServer"): "BaseServer",
    ("ssl", "SSLContext"): "SSLContext",
}

# RM-880 ruling on the RM-411 fault helper `tests/_replace_faults.py`
# `scoped_fs_fault` (install, then restore in a finally): SCOPED BY DESIGN,
# kept. It is flagged only because its attribute name is a parameter. That
# name is checked against `_SCOPED_NAMES` (replace / rename / open, else
# ValueError), none of which is in SHARED_ATTRS["os"]
# (`test_the_rm411_ruling_still_holds` pins both facts). The shim is
# PATH-scoped: a call from any thread whose dst / path is outside the test's
# root is delegated to the real function, which the helper proves on entry
# with a control call outside the root. A module view cannot stand in for it:
# the writers under test reach os.replace through many modules
# (core.polled_json and every writer), which is why RM-411 injects the fault
# at the os boundary. The restore line puts back the real function; it fakes
# nothing. Its two RM-411 self-tests (`tests/test_scoped_fs_fault_rm411.py`
# restore lines) resolve through their parametrize lists and are not hits.
_RM411_RULING = ("RM-411 scoped_fs_fault: a path-scoped shim on os.replace / "
                 "os.rename / os.open only (disjoint from the os set), "
                 "delegating every out-of-root call; scoped by design (RM-880)")

# Sites that must stay process-wide with a PLAIN fake, as
# {(relpath, lineno): why}. Every other RM-801 / RM-880 site is scoped through
# a module view, or through this_thread_only where no module-global name
# exists.
ALLOWLIST: dict[tuple[str, int], str] = {
    ("tests/_replace_faults.py", 229): _RM411_RULING,   # install the shim
    ("tests/_replace_faults.py", 234): _RM411_RULING,   # restore the real
}


def _import_bindings(node: ast.AST) -> dict[str, str]:
    """The names one import statement binds to a shared stdlib module."""
    out: dict[str, str] = {}
    if isinstance(node, ast.Import):
        for a in node.names:
            if a.asname and a.name in _MODULE_TERMINAL:
                out[a.asname] = _MODULE_TERMINAL[a.name]
            elif not a.asname:
                head = a.name.split(".")[0]
                if head in _MODULE_TERMINAL:
                    out[head] = _MODULE_TERMINAL[head]
    elif isinstance(node, ast.ImportFrom):
        for a in node.names:
            term = _FROM_TERMINAL.get((node.module, a.name))
            if term:
                out[a.asname or a.name] = term
    return out


def _aliases(tree: ast.AST) -> dict[str, str]:
    """Bare names in this file bound to a shared stdlib module."""
    out: dict[str, str] = {}
    for node in ast.walk(tree):
        out.update(_import_bindings(node))
    return out


@lru_cache(maxsize=1)
def repo_module_aliases() -> dict[str, str]:
    """Every alias a tracked repo module binds to a shared stdlib module
    (`_sp`, `_ur`, `urllib_request`, ...), so `<mod>.<alias>` in a test is read
    as the shared module. The text check only skips files with no ` as `; the
    AST of each remaining file decides."""
    out: dict[str, str] = {}
    for path in iter_repo_files(REPO_ROOT, ("*.py",)):
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if " as " not in text:
            continue
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue
        out.update({name: term for name, term in _aliases(tree).items() if name not in SHARED_ATTRS})
    return out


def _normalise_sys(tree: ast.AST) -> ast.AST:
    """Rewrite `import sys as _s` names to `sys` and `from sys import modules
    [as m]` names to `sys.modules`, so one predicate reads every spelling of
    `sys.modules` (RM-815)."""
    sys_names: set[str] = set()
    mod_names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            sys_names.update(a.asname for a in node.names
                             if a.name == "sys" and a.asname)
        elif isinstance(node, ast.ImportFrom) and node.module == "sys":
            mod_names.update(a.asname or a.name for a in node.names
                             if a.name == "modules")
    if not (sys_names or mod_names):
        return tree

    class _Rename(ast.NodeTransformer):
        def visit_Name(self, n: ast.Name) -> ast.AST:
            if n.id in sys_names:
                return ast.copy_location(ast.Name("sys", n.ctx), n)
            if n.id in mod_names:
                return ast.copy_location(
                    ast.Attribute(ast.Name("sys", ast.Load()), "modules", n.ctx), n)
            return n

    return ast.fix_missing_locations(_Rename().visit(tree))


def _is_sys_modules(expr: ast.AST) -> bool:
    """`sys.modules` (or `_sys.modules`, `mod.sys.modules`)."""
    if not (isinstance(expr, ast.Attribute) and expr.attr == "modules"):
        return False
    v = expr.value
    name = v.id if isinstance(v, ast.Name) else getattr(v, "attr", "")
    return name.endswith("sys")


def _sys_modules_entry(expr: ast.AST) -> str | None:
    """`sys.modules['subprocess']` / `sys.modules.get('subprocess')` /
    `importlib.import_module('subprocess')` -> the shared-module name it
    stands for (RM-815), else None."""
    key = None
    if isinstance(expr, ast.Subscript) and _is_sys_modules(expr.value):
        key = _str(expr.slice)
    elif (isinstance(expr, ast.Call) and isinstance(expr.func, ast.Attribute)
          and expr.func.attr == "get" and _is_sys_modules(expr.func.value)
          and expr.args):
        key = _str(expr.args[0])
    elif isinstance(expr, ast.Call) and expr.args:
        # `__import__('x.y')` returns the TOP package, so only an undotted
        # name stands for the module there.
        f = expr.func
        fname = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
        name = _str(expr.args[0])
        if fname == "import_module" or (fname == "__import__" and name
                                        and "." not in name):
            key = name
    return _MODULE_TERMINAL.get(key) if key else None


def _dict_owner(expr: ast.AST | None) -> ast.AST | None:
    """`X.__dict__` / `vars(X)` -> X, else None."""
    if isinstance(expr, ast.Attribute) and expr.attr == "__dict__":
        return expr.value
    if (isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name)
            and expr.func.id == "vars" and len(expr.args) == 1):
        return expr.args[0]
    return None


def _attribute_read(expr: ast.AST) -> ast.Attribute | None:
    """`getattr(X, 'a')`, `X.__dict__['a']`, `vars(X)['a']` and
    `X.__dict__.get('a')` read X's attribute `a`: the `X.a` they stand for
    (RM-880 (c)), else None."""
    obj = name = None
    if isinstance(expr, ast.Call) and expr.args:
        f = expr.func
        if (isinstance(f, ast.Name) and f.id == "getattr"
                and len(expr.args) >= 2):
            obj, name = expr.args[0], _str(expr.args[1])
        elif isinstance(f, ast.Attribute) and f.attr == "get":
            obj, name = _dict_owner(f.value), _str(expr.args[0])
    elif isinstance(expr, ast.Subscript):
        obj, name = _dict_owner(expr.value), _str(expr.slice)
    if obj is None or name is None:
        return None
    return ast.Attribute(value=obj, attr=name, ctx=ast.Load())


def _terminals(expr: ast.AST, resolve, attr_aliases: dict[str, str]
               ) -> tuple[str, ...]:
    """Every shared-module name EXPR can resolve to (a for-target over two
    modules is both), in binding order; () = none. RESOLVE maps a Name node
    to the modules it is bound to in its own scope: None = unbound in every
    scope it can see, () = bound, to no module (`_Scopes.resolve`)."""
    entry = _sys_modules_entry(expr)
    if entry:
        return (entry,)
    if isinstance(expr, ast.NamedExpr):
        return _terminals(expr.value, resolve, attr_aliases)
    read = _attribute_read(expr)
    if read is not None:
        return _terminals(read, resolve, attr_aliases)
    if isinstance(expr, ast.Name):
        found = resolve(expr)
        if found:
            return found
        # A bare shared-module name stays that module even when the scope
        # binds it to a non-module: conservative, as before RM-880 (c).
        return ((expr.id,) if expr.id in SHARED_ATTRS
                and expr.id not in _QUALIFIED else ())
    if isinstance(expr, ast.Attribute):
        if expr.attr in SHARED_ATTRS:
            parent = _QUALIFIED.get(expr.attr)
            if parent is None:
                return (expr.attr,)
            # RM-880: `x.path` is os.path only under an `os`.
            if parent in _terminals(expr.value, resolve, attr_aliases):
                return (expr.attr,)
            return ()
        term = attr_aliases.get(expr.attr)
        return (term,) if term else ()
    return ()


_COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)


class _Scope:
    __slots__ = (
        "bindings",
        "globals",
        "locals",
        "node",
        "nonlocals",
        "parent",
    )

    def __init__(self, node: ast.AST, parent: "_Scope | None") -> None:
        self.node = node
        self.parent = parent
        self.locals: set[str] = set()
        self.globals: set[str] = set()
        self.nonlocals: set[str] = set()
        # name -> every shared module a binding of it stands for
        self.bindings: dict[str, tuple[str, ...]] = {}


class _Scopes:
    """Python's name scopes over one parsed file, and the shared-module alias
    variables bound in each (RM-815 file-wide; RM-880 (c) scope-aware).

    A name bound anywhere in a function is local to it (unless `global` /
    `nonlocal`), so a binding never leaks to a sibling function or to the
    module; a free name resolves outward, skipping class bodies; a walrus in
    a comprehension binds in the enclosing scope. Binding sites: imports,
    `x = v`, `x: T = v`, `x := v`, tuple / list targets over a same-length
    tuple / list value (pairwise), a `for` / comprehension target over a
    literal tuple / list / set (every element), and a parameter default.
    Within one scope a name keeps EVERY module any of its bindings stands
    for (a may-alias union, so the order of bindings never hides one, and
    the fixpoint only grows a finite set); a class body also reads the
    enclosing scope's binding."""

    def __init__(self, tree: ast.AST, attr_aliases: dict[str, str]) -> None:
        self.module = _Scope(tree, None)
        self.of: dict[int, _Scope] = {}
        # (lineno, col, target Name node, values: ast nodes or terminals)
        self.sites: list[tuple[int, int, ast.Name, list]] = []
        self._visit(tree, self.module)
        self._finish(self.module)
        self._bind(attr_aliases)

    # ------------------------------------------------------------ scopes

    def _visit(self, node: ast.AST, scope: _Scope) -> None:
        self.of[id(node)] = scope
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.Lambda)):
            if not isinstance(node, ast.Lambda):
                scope.locals.add(node.name)
                for d in node.decorator_list:
                    self._visit(d, scope)
                if node.returns is not None:
                    self._visit(node.returns, scope)
            inner = _Scope(node, scope)
            a = node.args
            for d in a.defaults + [d for d in a.kw_defaults if d is not None]:
                self._visit(d, scope)
            for arg in (a.posonlyargs + a.args + a.kwonlyargs
                        + [x for x in (a.vararg, a.kwarg) if x is not None]):
                inner.locals.add(arg.arg)
                self.of[id(arg)] = inner
                if arg.annotation is not None:
                    self._visit(arg.annotation, scope)
            # A default is a binding site of its parameter (`def f(_sp=_sp)`),
            # its value read in the enclosing scope.
            positional = a.posonlyargs + a.args
            for arg, d in (list(zip(positional[len(positional)
                                               - len(a.defaults):],
                                    a.defaults))
                           + list(zip(a.kwonlyargs, a.kw_defaults))):
                if d is not None:
                    tgt = ast.copy_location(ast.Name(arg.arg, ast.Store()),
                                            arg)
                    self.of[id(tgt)] = inner
                    self.sites.append((arg.lineno, arg.col_offset, tgt, [d]))
            body = node.body if isinstance(node.body, list) else [node.body]
            for b in body:
                self._visit(b, inner)
            self._finish(inner)
            return
        if isinstance(node, ast.ClassDef):
            scope.locals.add(node.name)
            for d in node.decorator_list + node.bases + [
                    k.value for k in node.keywords]:
                self._visit(d, scope)
            inner = _Scope(node, scope)
            for b in node.body:
                self._visit(b, inner)
            self._finish(inner)
            return
        if isinstance(node, _COMPREHENSIONS):
            inner = _Scope(node, scope)
            for i, gen in enumerate(node.generators):
                # The first iterable is evaluated in the enclosing scope.
                self._visit(gen.iter, scope if i == 0 else inner)
                self._visit(gen.target, inner)
                self._for_site(gen.target, gen.iter)
                for cond in gen.ifs:
                    self._visit(cond, inner)
            elts = ([node.key, node.value] if isinstance(node, ast.DictComp)
                    else [node.elt])
            for e in elts:
                self._visit(e, inner)
            self._finish(inner)
            return
        if isinstance(node, ast.Global):
            scope.globals.update(node.names)
        elif isinstance(node, ast.Nonlocal):
            scope.nonlocals.update(node.names)
        elif isinstance(node, ast.Name) and isinstance(
                node.ctx, (ast.Store, ast.Del)):
            scope.locals.add(node.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for a in node.names:
                if a.name != "*":
                    scope.locals.add(a.asname or a.name.split(".")[0])
            for name, term in _import_bindings(node).items():
                tgt = ast.copy_location(ast.Name(name, ast.Store()), node)
                self.of[id(tgt)] = scope
                self.sites.append((node.lineno, node.col_offset, tgt, [term]))
        elif isinstance(node, ast.ExceptHandler) and node.name:
            scope.locals.add(node.name)
        elif isinstance(node, ast.NamedExpr):
            owner = scope
            while isinstance(owner.node, _COMPREHENSIONS):
                owner = owner.parent
            owner.locals.add(node.target.id)
            self.of[id(node.target)] = owner
            self._pair(node.target, node.value)
            self._visit(node.value, scope)
            return
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            if node.value is not None:
                targets = (node.targets if isinstance(node, ast.Assign)
                           else [node.target])
                for t in targets:
                    self._pair(t, node.value)
        elif isinstance(node, (ast.For, ast.AsyncFor)):
            self._for_site(node.target, node.iter)
        for child in ast.iter_child_nodes(node):
            self._visit(child, scope)

    def _finish(self, scope: _Scope) -> None:
        if scope.parent is not None:
            self.module.locals.update(scope.globals)
            scope.locals -= scope.globals | scope.nonlocals

    def _pair(self, target: ast.AST, value: ast.AST) -> None:
        if isinstance(target, ast.Name):
            self.sites.append((target.lineno, target.col_offset, target,
                               [value]))
        elif (isinstance(target, (ast.Tuple, ast.List))
              and isinstance(value, (ast.Tuple, ast.List))
              and len(target.elts) == len(value.elts)
              and not any(isinstance(e, ast.Starred)
                          for e in target.elts + value.elts)):
            for t, v in zip(target.elts, value.elts):
                self._pair(t, v)

    def _for_site(self, target: ast.AST, it: ast.AST) -> None:
        if isinstance(target, ast.Name) and isinstance(
                it, (ast.Tuple, ast.List, ast.Set)):
            self.sites.append((target.lineno, target.col_offset, target,
                               list(it.elts)))

    # ------------------------------------------------------------ lookup

    def lookup(self, name: str, scope: _Scope) -> _Scope | None:
        """The scope NAME resolves to when read in SCOPE, or None. `global`
        is the module, even past an enclosing function that binds the name;
        `_finish` already dropped a `nonlocal` name from its scope's
        locals."""
        s: _Scope | None = scope
        while s is not None:
            if name in s.globals:
                return self.module if name in self.module.locals else None
            if name in s.locals:
                return s
            s = self._enclosing(s)
        return None

    @staticmethod
    def _enclosing(scope: _Scope) -> _Scope | None:
        """SCOPE's parent, skipping class bodies: a class body's names are
        invisible to the scopes it encloses."""
        s = scope.parent
        while s is not None and s.parent is not None and isinstance(
                s.node, ast.ClassDef):
            s = s.parent
        return s

    def resolve(self, node: ast.Name) -> tuple[str, ...] | None:
        owner = self.lookup(node.id, self.of.get(id(node), self.module))
        if owner is None:
            return None
        found = owner.bindings.get(node.id, ())
        if isinstance(owner.node, ast.ClassDef):
            # A class body reads its own namespace, then falls back outward
            # (`sp = sp`, or a read before the class binds the name).
            outer = self._enclosing(owner)
            outer = self.lookup(node.id, outer) if outer else None
            if outer is not None:
                found = tuple(dict.fromkeys(
                    found + outer.bindings.get(node.id, ())))
        return found

    def _bind(self, attr_aliases: dict[str, str]) -> None:
        self.sites.sort(key=lambda s: (s[0], s[1]))
        changed = True
        while changed:
            changed = False
            for _line, _col, tgt, values in self.sites:
                owner = self.lookup(tgt.id, self.of.get(id(tgt), self.module))
                if owner is None:
                    continue
                have = owner.bindings.get(tgt.id, ())
                terms = dict.fromkeys(have)
                for v in values:
                    found = ((v,) if isinstance(v, str)
                             else _terminals(v, self.resolve, attr_aliases))
                    terms.update(dict.fromkeys(found))
                if len(terms) > len(have):
                    owner.bindings[tgt.id] = tuple(terms)
                    changed = True


def _module_dict(expr: ast.AST | None, resolve,
                 attr_aliases: dict[str, str]) -> ast.AST | None:
    """`X.__dict__` / `vars(X)` -> X when X is a shared module (RM-815)."""
    obj = _dict_owner(expr)
    if obj is not None and _terminals(obj, resolve, attr_aliases):
        return obj
    return None


def _dotted_hit(target: str, attr_aliases: dict[str, str]) -> bool:
    parts = target.split(".")
    if len(parts) < 2:
        return False
    term = parts[-2] if parts[-2] in SHARED_ATTRS else attr_aliases.get(parts[-2])
    if term is None or parts[-1] not in SHARED_ATTRS[term]:
        return False
    parent = _QUALIFIED.get(parts[-2])
    if parent is None:
        return True
    # `"tools.x.os.path.exists"`, never `"tools.x.path.exists"` (RM-880).
    if len(parts) < 3:
        return False
    above = parts[-3] if parts[-3] in SHARED_ATTRS else attr_aliases.get(parts[-3])
    return above == parent


def _loop_constants(tree: ast.AST) -> dict[str, set[str]]:
    """`for NAME in ("a", "b"):` -> {NAME: {"a", "b"}} (unions every loop)."""
    out: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if (isinstance(node, (ast.For, ast.AsyncFor))
                and isinstance(node.target, ast.Name)
                and isinstance(node.iter, (ast.Tuple, ast.List, ast.Set))):
            vals = [_str(e) for e in node.iter.elts]
            if all(v is not None for v in vals):
                out.setdefault(node.target.id, set()).update(vals)
    return out


def _param_constants(tree: ast.AST) -> dict[int, dict[str, set[str]]]:
    """id(node) -> {NAME: {"a", "b"}} for every node inside a function
    decorated `@pytest.mark.parametrize("NAME", ["a", "b"])` (RM-880): a
    parametrized name is a constant for-loop scoped to its function. Only a
    single name over all-literal values; anything else stays unknown."""
    out: dict[int, dict[str, set[str]]] = {}
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        consts: dict[str, set[str]] = {}
        for dec in fn.decorator_list:
            if not (isinstance(dec, ast.Call)
                    and isinstance(dec.func, ast.Attribute)
                    and dec.func.attr == "parametrize"):
                continue
            kw = {k.arg: k.value for k in dec.keywords if k.arg}
            argname = _str(_arg(dec.args, kw, 0, "argnames"))
            values = _arg(dec.args, kw, 1, "argvalues")
            if (argname is None or "," in argname
                    or not isinstance(values, (ast.List, ast.Tuple, ast.Set))):
                continue
            vals = [_str(e) for e in values.elts]
            if vals and all(v is not None for v in vals):
                consts.setdefault(argname.strip(), set()).update(vals)
        if consts:
            for sub in ast.walk(fn):
                out.setdefault(id(sub), {}).update(consts)
    return out


def _is_patch_func(func: ast.AST) -> bool:
    """`patch`, `mock.patch`, `unittest.mock.patch`."""
    return ((isinstance(func, ast.Name) and func.id == "patch")
            or (isinstance(func, ast.Attribute) and func.attr == "patch"))


def _str(node: ast.AST | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _thread_scoped(value: ast.AST | None) -> bool:
    """VALUE is `this_thread_only(...)` (tests/_module_view.py): the patch
    stays process-wide, but every thread alive at install time (another
    test's leftover server or poller) keeps the real function."""
    if not isinstance(value, ast.Call):
        return False
    f = value.func
    return ((isinstance(f, ast.Name) and f.id == "this_thread_only")
            or (isinstance(f, ast.Attribute) and f.attr == "this_thread_only"))


def _arg(args: list, kw: dict, index: int, name: str) -> ast.AST | None:
    return args[index] if len(args) > index else kw.get(name)


def scan_source(src: str,
                attr_aliases: dict[str, str] | None = None) -> list[tuple[int, str]]:
    """Every process-wide shared-stdlib fake in SRC as (lineno, rendering).

    ATTR_ALIASES maps an attribute name to the shared module it stands for
    (default: every alias the tracked repo binds, `repo_module_aliases()`).
    """
    if attr_aliases is None:
        attr_aliases = repo_module_aliases()
    tree = _normalise_sys(ast.parse(src))
    resolve = _Scopes(tree, attr_aliases).resolve
    loops = _loop_constants(tree)
    params = _param_constants(tree)
    hits: list[tuple[int, str]] = []

    def names_of(node: ast.AST | None) -> set[str] | None:
        """The attribute name(s) NODE can be; None = unknown (non-literal)."""
        s = _str(node)
        if s is not None:
            return {s}
        if not isinstance(node, ast.Name):
            return None
        found = loops.get(node.id, set()) | params.get(id(node), {}).get(
            node.id, set())
        return found or None

    def obj_attr(obj: ast.AST, names: set[str] | None, line: int,
                 value: ast.AST | None) -> None:
        terms = _terminals(obj, resolve, attr_aliases)
        if not terms or _thread_scoped(value):
            return
        if names is None:
            hits.append((line, f"{ast.unparse(obj)}.<non-literal name>"))
        shared = set().union(*(SHARED_ATTRS[t] for t in terms))
        for name in sorted((names or set()) & shared):
            hits.append((line, f"{ast.unparse(obj)}.{name}"))

    def dotted_target(dotted: str, line: int, value: ast.AST | None) -> None:
        if _dotted_hit(dotted, attr_aliases) and not _thread_scoped(value):
            hits.append((line, dotted))

    def mapping_item(mapping: ast.AST | None, key: ast.AST | None, line: int,
                     value: ast.AST | None) -> None:
        """A store into MAPPING[KEY]: a shared module's `sys.modules` entry,
        or a shared function through the module's own dict (RM-815)."""
        if mapping is None or _thread_scoped(value):
            return
        name = _str(key)
        if _is_sys_modules(mapping) or _str(mapping) == "sys.modules":
            if name in _MODULE_TERMINAL:
                hits.append((line, f"sys.modules[{name!r}]"))
            return
        obj = _module_dict(mapping, resolve, attr_aliases)
        if obj is not None:
            obj_attr(obj, names_of(key), line, value)

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            f, args = node.func, node.args
            kw = {k.arg: k.value for k in node.keywords if k.arg}
            fname = (f.attr if isinstance(f, ast.Attribute)
                     else f.id if isinstance(f, ast.Name) else None)
            if fname in ("setattr", "delattr"):
                first = _arg(args, kw, 0, "target")
                second = _arg(args, kw, 1, "name")
                value = (_arg(args, kw, 2, "value") if fname == "setattr"
                         else None)
                dotted = _str(first)
                if dotted is not None:
                    # A dotted setattr's value is its 2nd argument; a dotted
                    # delattr has none (its 2nd is `raising`).
                    dotted_target(dotted, node.lineno,
                                  second if fname == "setattr" else None)
                elif first is not None and second is not None:
                    obj_attr(first, names_of(second), node.lineno, value)
            elif fname in ("setitem", "delitem") and isinstance(f, ast.Attribute):
                value = (_arg(args, kw, 2, "value") if fname == "setitem"
                         else None)
                mapping_item(_arg(args, kw, 0, "dic"), _arg(args, kw, 1, "name"),
                             node.lineno, value)
            elif (fname in ("setdefault", "update")
                  and isinstance(f, ast.Attribute)):
                # `sys.modules.setdefault('subprocess', m)`,
                # `vars(subprocess).update(run=f)`; mapping_item ignores any
                # other mapping.
                if fname == "setdefault" and args:
                    mapping_item(f.value, args[0], node.lineno,
                                 args[1] if len(args) > 1 else None)
                elif fname == "update":
                    pairs = [(ast.Constant(k), v) for k, v in kw.items()]
                    if args and isinstance(args[0], ast.Dict):
                        pairs += [(k, v) for k, v in zip(args[0].keys,
                                                         args[0].values)
                                  if k is not None]
                    for key, value in pairs:
                        mapping_item(f.value, key, node.lineno, value)
            elif _is_patch_func(f):
                dotted = _str(_arg(args, kw, 0, "target"))
                if dotted is not None:
                    dotted_target(dotted, node.lineno, _arg(args, kw, 1, "new"))
            elif (fname == "object" and isinstance(f, ast.Attribute)
                  and _is_patch_func(f.value)):
                target = _arg(args, kw, 0, "target")
                attribute = _arg(args, kw, 1, "attribute")
                if target is not None and attribute is not None:
                    obj_attr(target, names_of(attribute), node.lineno,
                             _arg(args, kw, 2, "new"))
            elif (fname == "multiple" and isinstance(f, ast.Attribute)
                  and _is_patch_func(f.value)):
                target = _arg(args, kw, 0, "target")
                dotted = _str(target)
                for name, value in kw.items():
                    if name == "target":
                        continue
                    if dotted is not None:
                        dotted_target(f"{dotted}.{name}", node.lineno, value)
                    elif target is not None:
                        obj_attr(target, {name}, node.lineno, value)
            elif (fname == "dict" and isinstance(f, ast.Attribute)
                  and _is_patch_func(f.value)):
                mapping = _arg(args, kw, 0, "in_dict")
                values = _arg(args, kw, 1, "values")
                items = [(k, v) for k, v in kw.items()
                         if k not in ("in_dict", "values", "clear")]
                pairs = [(ast.Constant(k), v) for k, v in items]
                if isinstance(values, ast.Dict):
                    pairs += [(k, v) for k, v in zip(values.keys, values.values)
                              if k is not None]
                for key, value in pairs:
                    mapping_item(mapping, key, node.lineno, value)
        elif isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign,
                               ast.Delete)):
            if isinstance(node, (ast.Assign, ast.Delete)):
                targets = node.targets
            else:
                targets = [node.target]
            value = getattr(node, "value", None)
            for t in targets:
                for sub in ast.walk(t):
                    if isinstance(sub, ast.Attribute):
                        obj_attr(sub.value, {sub.attr}, node.lineno, value)
                    elif (isinstance(sub, ast.Subscript)
                          and isinstance(sub.ctx, (ast.Store, ast.Del))):
                        mapping_item(sub.value, sub.slice, node.lineno, value)
    return sorted(set(hits))


def _scanned_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for d in SCAN_DIRS:
        files += [p for p in (root / d).rglob("*.py")
                  if "__pycache__" not in p.parts]
    return sorted(files)


@lru_cache(maxsize=1)
def _all_hits(root: Path) -> tuple[tuple[str, int, str], ...]:
    """Every hit under ROOT. One scan serves every test of this file
    (S144-R-219); the result is immutable, and ROOT is the cache key, so a
    scan of another tree never reads this tree's hits."""
    out = []
    for path in _scanned_files(root):
        rel = path.relative_to(root).as_posix()
        for line, what in scan_source(path.read_text(encoding="utf-8")):
            out.append((rel, line, what))
    return tuple(out)


# ------------------------------------------------------------- the guard


def test_no_test_fakes_a_shared_stdlib_attribute_process_wide():
    offenders = [h for h in _all_hits(REPO_ROOT) if (h[0], h[1]) not in ALLOWLIST]
    assert not offenders, (
        f"{len(offenders)} process-wide stdlib fake(s); scope each to the "
        "module under test with tests/_module_view.py bind_subprocess("
        "monkeypatch, mod, run=fake) / bind_urlopen(monkeypatch, mod, fake) / "
        "bind_which(monkeypatch, mod, fake) / bind_os_path(monkeypatch, mod, "
        "exists=fake) / bind_module_view(monkeypatch, mod, 'os', name='nt') / "
        "bind_stdlib(...), a class attribute on the code under test's own "
        "subclass, or this_thread_only(fake, real) where no module-local "
        "name exists (RM-801, RM-880):\n"
        + "\n".join(f"  {r}:{n}: {w}" for r, n, w in offenders))


def test_every_allowlist_entry_still_matches_a_live_site():
    live = {(r, n) for r, n, _w in _all_hits(REPO_ROOT)}
    stale = sorted(set(ALLOWLIST) - live)
    assert not stale, f"stale RM-801 allowlist entries: {stale}"
    assert all(why.strip() for why in ALLOWLIST.values())


def test_the_walk_is_not_vacuous():
    files = _scanned_files(REPO_ROOT)
    rels = {p.relative_to(REPO_ROOT).as_posix() for p in files}
    assert len(files) > 500, len(files)
    assert "tests/_module_view.py" in rels
    assert any(r.startswith("agents/daemon_slayer/tests/") for r in rels)


# ---------------------------------------- the detector, on synthetic sources


_FLAGGED = [
    "monkeypatch.setattr(mod.subprocess, 'run', f)",
    "monkeypatch.setattr(mod.subprocess, 'Popen', f)",
    "monkeypatch.setattr(subprocess, 'check_output', f)",
    "monkeypatch.setattr(lc.urllib.request, 'urlopen', f)",
    "monkeypatch.setattr(urllib.request, 'urlopen', f)",
    "monkeypatch.setattr(m.socket, 'socket', f)",
    "monkeypatch.setattr('subprocess.run', f)",
    "monkeypatch.setattr('tools.x.subprocess.Popen', f)",
    "mp.setattr(target=subprocess, name='run', value=f)",
    "setattr(subprocess, 'run', f)",
    "mock.patch('subprocess.run')",
    "unittest.mock.patch('urllib.request.urlopen', f)",
    "patch('tools.x.subprocess.run', f)",
    "mock.patch.object(subprocess, 'Popen', f)",
    "patch.object(mod.subprocess, 'run')",
    "patch.multiple(subprocess, run=f)",
    "subprocess.run = f",
    "mod.urllib.request.urlopen = f",
]

_CLEAN = [
    "bind_module_view(monkeypatch, mod, 'subprocess', run=f)",
    "monkeypatch.setattr(mod, 'subprocess', view)",
    "monkeypatch.setattr(mod, 'run', f)",
    "monkeypatch.setattr(mod, 'urlopen', f)",
    "monkeypatch.setattr(mod.subprocess_helpers, 'run', f)",
    "monkeypatch.setattr(subprocess, 'TimeoutExpired', f)",
    "monkeypatch.setattr('tools.x.run', f)",
    "mock.patch('tools.x._run')",
    "x = subprocess.run",
    "subprocess.run(['git'])",
    "'monkeypatch.setattr(subprocess, \"run\", f)'",
    # thread-scoped (tests/_module_view.py this_thread_only)
    "monkeypatch.setattr(subprocess, 'run', this_thread_only(f, real))",
    "monkeypatch.setattr('subprocess.run', this_thread_only(f, real))",
    "mock.patch('subprocess.Popen', this_thread_only(f, real))",
    "mock.patch('subprocess.Popen', new=mv.this_thread_only(f, real))",
    "mock.patch.object(subprocess, 'run', new=this_thread_only(f, real))",
    "subprocess.run = this_thread_only(f, real)",
]


def test_the_detector_flags_every_process_wide_form():
    missed = [s for s in _FLAGGED if not scan_source(s)]
    assert not missed, missed


def test_the_detector_resolves_import_aliases():
    assert scan_source("import subprocess as sp\nsp.run = f\n")
    assert scan_source("from urllib import request as r\n"
                       "monkeypatch.setattr(r, 'urlopen', f)\n")
    assert scan_source("import urllib.request as ur\n"
                       "monkeypatch.setattr(ur, 'urlopen', f)\n")
    assert not scan_source("import mymod as subp\nsubp.run = f\n")


def test_the_detector_passes_every_scoped_form():
    wrong = [s for s in _CLEAN if scan_source(s)]
    assert not wrong, wrong


def test_a_thread_scoped_patch_with_a_plain_fake_is_still_flagged():
    assert scan_source("monkeypatch.setattr(subprocess, 'run', wrap(f))")
    assert scan_source("mock.patch('subprocess.run', side_effect=f)")


def test_the_detector_reads_a_repo_module_alias_as_the_shared_module():
    # tools/ddragon_mirror_refresh.py: `from urllib import request as
    # urllib_request` - its test patched ddr.urllib_request.urlopen (RM-801
    # verifier finding; the attribute name alone hides the module).
    alias = {"urllib_request": "request", "_sp": "subprocess"}
    assert scan_source("monkeypatch.setattr(ddr.urllib_request, 'urlopen', f)", alias)
    assert scan_source("monkeypatch.setattr('t.ddr.urllib_request.urlopen', f)", alias)
    assert scan_source("mod._sp.Popen = f", alias)
    assert not scan_source("monkeypatch.setattr(ddr.urllib_request, 'urlopen', f)", {})
    assert not scan_source("monkeypatch.setattr(ddr, 'urllib_request', view)", alias)


def test_the_repo_alias_walk_is_not_vacuous():
    self_check()
    found = repo_module_aliases()
    assert found.get("urllib_request") == "request", found
    assert found.get("_sp") == "subprocess", found
    assert found.get("_ur") == "request", found


def test_the_detector_resolves_a_non_literal_attribute_name():
    loop = ("for attr in ('run', 'Popen'):\n"
            "    monkeypatch.setattr(subprocess, attr, f)\n")
    assert scan_source(loop)
    assert scan_source("monkeypatch.setattr(subprocess, pick(), f)")
    assert scan_source("setattr(subprocess, name, f)")
    assert not scan_source("for attr in ('TimeoutExpired',):\n"
                           "    monkeypatch.setattr(subprocess, attr, f)\n")
    assert not scan_source("for attr in ('run', 'Popen'):\n"
                           "    monkeypatch.setattr(subprocess, attr,\n"
                           "        this_thread_only(f, getattr(subprocess, attr)))\n")


def test_the_detector_covers_getaddrinfo():
    assert scan_source("monkeypatch.setattr(socket, 'getaddrinfo', f)")


def test_the_detector_covers_the_socket_class_connect():
    assert scan_source("monkeypatch.setattr(socket.socket, 'connect', f)")
    assert scan_source("monkeypatch.setattr('socket.socket.connect', f)")
    assert not scan_source("monkeypatch.setattr(socket.socket, 'connect',"
                           " this_thread_only(f, socket.socket.connect))")


# RM-815: the six shapes the RM-801 verifier found the detector blind to.
_FLAGGED_RM815 = {
    "sys.modules entry": [
        "monkeypatch.setitem(sys.modules, 'subprocess', fake_mod)",
        "sys.modules['subprocess'] = fake_mod",
        "monkeypatch.setattr(sys.modules['subprocess'], 'run', f)",
        "sys.modules['urllib.request'].urlopen = f",
        "monkeypatch.setattr(sys.modules.get('socket'), 'socket', f)",
        "mock.patch.dict(sys.modules, {'socket': fake_mod})",
        "mock.patch.dict('sys.modules', subprocess=fake_mod)",
        "import sys as _s\n_s.modules['subprocess'] = fake_mod",
        "from sys import modules\nmodules['socket'] = fake_mod",
        "from sys import modules as mm\nmonkeypatch.setattr(mm['subprocess'], 'run', f)",
        "sys.modules.setdefault('subprocess', fake_mod)",
        "sys.modules.update({'urllib.request': fake_mod})",
        "monkeypatch.delitem(sys.modules, 'subprocess')",
    ],
    "plain alias variable": [
        "sp = mod.subprocess\nmonkeypatch.setattr(sp, 'run', f)",
        "sp = subprocess\nsp.Popen = f",
        "a = mod.subprocess\nb = a\nb.run = f",
        "s = sys.modules['socket']\nmonkeypatch.setattr(s, 'socket', f)",
        "sp = importlib.import_module('subprocess')\nsp.run = f",
        "monkeypatch.setattr(__import__('socket'), 'socket', f)",
    ],
    "the module dict": [
        "monkeypatch.setitem(subprocess.__dict__, 'run', f)",
        "monkeypatch.setitem(vars(mod.subprocess), 'Popen', f)",
        "subprocess.__dict__['run'] = f",
        "mock.patch.dict(subprocess.__dict__, {'run': f})",
        "mock.patch.dict(vars(socket), socket=f)",
        "monkeypatch.delitem(subprocess.__dict__, 'run')",
        "vars(subprocess).update(run=f)",
    ],
    "patch.multiple on a string target": [
        "patch.multiple('subprocess', run=f)",
        "mock.patch.multiple('tools.x.subprocess', Popen=f)",
        "mock.patch.multiple(target='urllib.request', urlopen=f)",
    ],
    "keyword-only patch.object": [
        "mock.patch.object(target=subprocess, attribute='run', new=f)",
        "patch.object(mod.subprocess, attribute='Popen')",
    ],
    "delattr": [
        "monkeypatch.delattr(subprocess, 'run')",
        "monkeypatch.delattr('subprocess.run')",
        "delattr(mod.socket, 'socket')",
        "del subprocess.run",
    ],
}

_CLEAN_RM815 = [
    "monkeypatch.setitem(sys.modules, 'mypkg', fake_mod)",
    "monkeypatch.setitem(sys.modules, 'subprocess_helpers', fake_mod)",
    "sys.modules['tools.x'] = fake_mod",
    "x = sys.modules['subprocess']",
    "u = __import__('urllib.request')\nu.urlopen = f",
    "import sys as _s\n_s.modules['mypkg'] = fake_mod",
    "sys.modules.update({'mypkg': fake_mod})",
    "sys.modules.setdefault('mypkg', fake_mod)",
    "cfg.update(run=f)",
    "monkeypatch.delitem(os.environ, 'run')",
    "m = importlib.import_module('tools.x')\nm.run = f",
    "mock.patch.dict(sys.modules, {'mypkg': fake_mod})",
    "sp = mod.helpers\nmonkeypatch.setattr(sp, 'run', f)",
    "run = subprocess.run\nrun.x = 1",
    "monkeypatch.setitem(subprocess.__dict__, 'TimeoutExpired', f)",
    "monkeypatch.setitem(mod.__dict__, 'run', f)",
    "monkeypatch.setitem(os.environ, 'run', '1')",
    "mock.patch.dict(os.environ, {'run': '1'})",
    "patch.multiple('tools.x', run=f)",
    "patch.multiple('subprocess', TimeoutExpired=f)",
    "mock.patch.object(target=mod, attribute='subprocess', new=view)",
    "monkeypatch.delattr(mod, 'subprocess')",
    "monkeypatch.delattr(subprocess, 'TimeoutExpired')",
    "monkeypatch.delattr('tools.x.run')",
    "del mod.run",
    "mock.patch.object(target=subprocess, attribute='run',"
    " new=this_thread_only(f, real))",
    "patch.multiple('subprocess', run=this_thread_only(f, real))",
    "monkeypatch.setitem(subprocess.__dict__, 'run', this_thread_only(f, real))",
]


@pytest.mark.parametrize("shape", sorted(_FLAGGED_RM815))
def test_the_detector_flags_each_rm815_shape(shape):
    missed = [s for s in _FLAGGED_RM815[shape] if not scan_source(s)]
    assert not missed, missed


def test_the_detector_passes_the_rm815_clean_forms():
    wrong = [(s, scan_source(s)) for s in _CLEAN_RM815 if scan_source(s)]
    assert not wrong, wrong


def test_an_alias_variable_rebound_twice_keeps_both_modules():
    # Was first-binding-wins ([(3, "a.run")] only); RM-880 (c) keeps every
    # module a name is bound to in its scope, a strict superset, because the
    # first-in-source-order binding hid a later top-level rebinding (a
    # verifier finding). The union only grows, so the fixpoint still ends.
    src = "a = subprocess\na = socket\na.run = f\na.socket = g\n"
    assert scan_source(src) == [(3, "a.run"), (4, "a.socket")]


# RM-880 (a): the widened attribute set, one entry per attribute family, each
# in the shapes its census sites used (and the RM-801 / RM-815 shapes).
_FLAGGED_RM880 = {
    "os.name / kill / killpg": [
        "monkeypatch.setattr(procs.os, 'name', 'nt')",
        "monkeypatch.setattr(os, 'name', 'posix')",
        "os.name = 'nt'",
        "mock.patch('tools.x.os.name', 'nt')",
        "import os as _o\n_o.killpg = f",
        "monkeypatch.setattr(procs.os, 'killpg', f, raising=False)",
        "mock.patch.object(os, 'kill', f)",
        "monkeypatch.setattr('os.kill', f)",
        "monkeypatch.setitem(sys.modules, 'os', fake_mod)",
    ],
    "os.path.exists / isfile / isdir": [
        "monkeypatch.setattr(pr.os.path, 'exists', f)",
        "monkeypatch.setattr(os.path, 'isfile', f)",
        "import os.path as osp\nosp.isdir = f",
        "from os import path\nmonkeypatch.setattr(path, 'exists', f)",
        "from os import path as p\np.isfile = f",
        "mock.patch('os.path.exists', return_value=True)",
        "mock.patch('tools.x.os.path.isdir', f)",
        "p = mod.os.path\nmonkeypatch.setattr(p, 'exists', f)",
    ],
    "shutil.which": [
        "monkeypatch.setattr(bec.shutil, 'which', f)",
        "mock.patch('agents.supervisor.shutil.which', return_value='/x')",
        "mock.patch.object(eph.shutil, 'which', return_value=None)",
        "shutil.which = f",
        "import shutil as _sh\n_sh.which = f",
    ],
    "socketserver.BaseServer.serve_forever": [
        "mock.patch.object(socketserver.BaseServer, 'serve_forever', f)",
        "from socketserver import BaseServer\nBaseServer.serve_forever = f",
        "mock.patch('socketserver.BaseServer.serve_forever', f)",
    ],
    "ssl.SSLContext.load_cert_chain": [
        "monkeypatch.setattr(ssl.SSLContext, 'load_cert_chain', f)",
        "from ssl import SSLContext as C\nmonkeypatch.setattr(C, 'load_cert_chain', f)",
        "mock.patch('ssl.SSLContext.load_cert_chain')",
    ],
    "a parametrized name over a shared attribute": [
        "@pytest.mark.parametrize('attr', ['name', 'sep'])\n"
        "def test_x(attr):\n    setattr(os, attr, f)\n",
        # the list binds only inside its own function
        "@pytest.mark.parametrize('name', ['replace'])\n"
        "def test_a(name):\n    pass\n"
        "def helper(name):\n    setattr(os, name, f)\n",
    ],
}

_CLEAN_RM880 = [
    "bind_module_view(monkeypatch, procs, 'os', name='nt')",
    "monkeypatch.setattr(procs, 'os', view)",
    "bind_which(monkeypatch, bec, f)",
    "bind_os_path(monkeypatch, pr, exists=f)",
    "monkeypatch.setattr(mod._MatchDBHTTPServer, 'serve_forever', f)",
    "bind_module_view(monkeypatch, tls_policy, 'ssl', SSLContext=Sub)",
    "monkeypatch.setattr(mod, 'which', f)",
    # `path` is os.path only under an `os`
    "monkeypatch.setattr(self.path, 'exists', f)",
    "monkeypatch.setattr(fake.path, 'isfile', f)",
    "path.exists = f",
    "mock.patch('tools.x.path.exists', f)",
    # reads and calls are not patches
    "x = os.name",
    "os.kill(pid, 9)",
    "shutil.which('git')",
    "monkeypatch.setattr(shutil, 'which', this_thread_only(f, shutil.which))",
    # a parametrize list disjoint from the os set (the RM-411 self-test shape)
    "@pytest.mark.parametrize('name', ['replace', 'rename'])\n"
    "def test_x(name):\n    setattr(os, name, real)\n",
    "@pytest.mark.parametrize(argnames='name', argvalues=('open',))\n"
    "def test_y(name):\n    setattr(os, name, real)\n",
]


@pytest.mark.parametrize("family", sorted(_FLAGGED_RM880))
def test_the_detector_flags_each_rm880_attribute(family):
    missed = [s for s in _FLAGGED_RM880[family] if not scan_source(s)]
    assert not missed, missed


def test_the_detector_passes_the_rm880_clean_forms():
    wrong = [(s, scan_source(s)) for s in _CLEAN_RM880 if scan_source(s)]
    assert not wrong, wrong


def test_the_rm880_attribute_set_is_pinned():
    # Narrowing any family back would re-open a census site unseen.
    assert SHARED_ATTRS["os"] >= {"name", "kill", "killpg"}
    assert SHARED_ATTRS["path"] >= {"exists", "isfile", "isdir"}
    assert SHARED_ATTRS["shutil"] >= {"which"}
    assert SHARED_ATTRS["BaseServer"] >= {"serve_forever"}
    assert SHARED_ATTRS["SSLContext"] >= {"load_cert_chain"}


# RM-880 (c): the alias pass follows Python's scopes (a function-local
# binding never leaks to another function or to the module; a free name
# resolves outward, skipping class bodies; `global` / `nonlocal` redirect),
# and it reads the walrus, tuple, for-target, getattr and module-dict forms.
_FLAGGED_RM880C = {
    "walrus": [
        "if (sp := mod.subprocess):\n    sp.run = f",
        "(sp := subprocess)\nsp.Popen = f",
        "monkeypatch.setattr((sp := mod.subprocess), 'run', f)",
        # a walrus in a comprehension binds in the enclosing scope
        "[(sp := mod.subprocess) for _ in x]\nsp.run = f",
    ],
    "tuple": [
        "sp, x = mod.subprocess, 1\nsp.run = f",
        "(a, b) = (os, subprocess)\nb.Popen = f",
        "[s] = [socket]\nmonkeypatch.setattr(s, 'socket', f)",
        "x, (y, sp) = 1, (2, subprocess)\nsp.run = f",
    ],
    "for-target": [
        "for m in (subprocess, mod.subprocess):\n    m.run = f",
        # every module the loop walks, not only the first
        "for m in (subprocess, socket):\n    monkeypatch.setattr(m, 'socket', f)",
        "[setattr(m, 'run', f) for m in [mod.subprocess]]",
    ],
    "getattr": [
        "monkeypatch.setattr(getattr(mod, 'subprocess'), 'run', f)",
        "sp = getattr(mod, 'subprocess')\nsp.Popen = f",
        "getattr(mod, 'socket').socket = f",
        "monkeypatch.setattr(getattr(mod, 'os').path, 'exists', f)",
    ],
    "module dict entry": [
        "monkeypatch.setattr(mod.__dict__['subprocess'], 'run', f)",
        "sp = vars(mod)['subprocess']\nsp.run = f",
        "mod.__dict__.get('subprocess').Popen = f",
    ],
    "scope-aware": [
        # the file-wide first binding (socket) used to hide this one
        "def a():\n    sp = socket\ndef b():\n    sp = subprocess\n    sp.run = f",
        "sp = mod.helpers\ndef b():\n    sp = mod.subprocess\n    sp.run = f",
        "sp = mod.subprocess\ndef b():\n    sp.run = f",
        "def outer():\n    sp = mod.subprocess\n    def inner():\n"
        "        sp.run = f",
        "def a():\n    global sp\n    sp = mod.subprocess\ndef b():\n"
        "    sp.run = f",
        "def outer():\n    sp = mod.helpers\n    def inner():\n"
        "        nonlocal sp\n        sp = mod.subprocess\n    sp.run = f",
        "def a():\n    import subprocess as sp\n    sp.run = f",
        # `global` in a nested function is the module, never the enclosing
        # function's own binding (verifier finding)
        "def outer():\n    sp = mod.helpers\n    def inner():\n"
        "        global sp\n        sp = mod.subprocess\nsp.run = f",
        "sp = mod.subprocess\ndef outer():\n    sp = mod.helpers\n"
        "    def inner():\n        global sp\n        sp.run = f",
    ],
    "same-scope rebinding": [
        # a nested binding must not hide a later top-level one (verifier)
        "if c:\n    sp = socket\nsp = subprocess\nsp.run = f",
        "try:\n    sp = socket\nexcept Exception:\n    pass\n"
        "sp = subprocess\nsp.run = f",
        "def b():\n    if c:\n        sp = socket\n    sp = subprocess\n"
        "    sp.run = f",
        "for i in y:\n    sp = mod.socket\nsp = mod.subprocess\nsp.Popen = f",
        # and the reverse order, which the first-binding rule always missed
        "sp = socket\nif c:\n    sp = subprocess\nsp.run = f",
    ],
    "class body": [
        # a class body falls back to the enclosing scope (verifier)
        "sp = mod.subprocess\nclass C:\n    sp = sp\n    sp.run = f",
        "sp = mod.subprocess\nclass C:\n    sp.run = f\n    sp = 1",
        "sp = mod.subprocess\nclass C:\n    sp.run = f\n    import json as sp",
    ],
    "default parameter": [
        # the fast-local idiom `def run(cmd, _sp=_sp)` (verifier finding)
        "sp = mod.subprocess\ndef b(sp=sp):\n    sp.run = f",
        "def b(x, sp=mod.subprocess, y=1):\n    sp.Popen = f",
        "def b(*, sp=subprocess):\n    sp.run = f",
        "f2 = lambda sp=subprocess: setattr(sp, 'run', f)",
    ],
}

_CLEAN_RM880C = [
    # the row's false positive: one name, a module in one function and a
    # helper in another
    "def a():\n    sp = mod.subprocess\n    sp.run(['x'])\n"
    "def b():\n    sp = mod.helpers\n    sp.run = f",
    "sp = mod.subprocess\ndef b(sp):\n    sp.run = f",
    "sp = mod.subprocess\ndef b(sp=mod.helpers):\n    sp.run = f",
    "def b(sp=mod.subprocess, *, x=mod.helpers):\n    x.run = f",
    "sp = mod.subprocess\ndef b():\n    sp = mod.helpers\n    sp.run = f",
    "def a():\n    sp = mod.subprocess\nsp.run = f",
    "def a():\n    import subprocess as sp\nsp.run = f",
    # a class body's names are not visible inside its methods
    "class C:\n    sp = mod.subprocess\n    def m(self):\n        sp.run = f",
    "sp = mod.subprocess\nf2 = lambda sp: setattr(sp, 'run', f)",
    "for m in (mod.helpers,):\n    m.run = f",
    "sp, x = mod.helpers, subprocess\nsp.run = f",
    "if (sp := mod.helpers):\n    sp.run = f",
    "[m.run for m in (subprocess,)]",
    "monkeypatch.setattr(getattr(mod, 'helpers'), 'run', f)",
    "monkeypatch.setattr(getattr(subprocess, 'run'), 'x', f)",
    "monkeypatch.setattr(mod.__dict__['helpers'], 'run', f)",
    "monkeypatch.setattr(getattr(mod, 'subprocess'), 'TimeoutExpired', f)",
    "monkeypatch.setattr(getattr(mod, 'subprocess'), 'run',"
    " this_thread_only(f, real))",
]


@pytest.mark.parametrize("form", sorted(_FLAGGED_RM880C))
def test_the_detector_flags_each_rm880c_alias_form(form):
    missed = [s for s in _FLAGGED_RM880C[form] if not scan_source(s)]
    assert not missed, missed


def test_the_detector_passes_the_rm880c_clean_forms():
    wrong = [(s, scan_source(s)) for s in _CLEAN_RM880C if scan_source(s)]
    assert not wrong, wrong


def test_a_for_target_over_two_modules_reads_both():
    src = "for m in (subprocess, socket):\n    m.run = f\n    m.socket = g\n"
    assert scan_source(src) == [(2, "m.run"), (3, "m.socket")]


def test_a_bare_shared_module_name_stays_flagged_when_shadowed():
    # Conservative on purpose: a local named `subprocess` bound to a
    # non-module is still read as the module, exactly as before RM-880 (c).
    assert scan_source("def t(subprocess):\n    subprocess.run = f\n")
    assert scan_source("def t():\n    subprocess = mk()\n"
                       "    subprocess.run = f\n")


def test_the_rm411_ruling_still_holds():
    """The ALLOWLIST ruling rests on two facts; a change to either voids it."""
    from tests import _replace_faults as rf
    assert set(rf._SCOPED_NAMES).isdisjoint(SHARED_ATTRS["os"]), (
        "scoped_fs_fault now reaches a name in the os set: re-rule it")
    lines = (REPO_ROOT / "tests" / "_replace_faults.py").read_text(
        encoding="utf-8").splitlines()
    for (rel, n), why in ALLOWLIST.items():
        assert rel == "tests/_replace_faults.py" and why == _RM411_RULING
        assert lines[n - 1].strip().startswith("setattr(os, name, "), (
            rel, n, lines[n - 1])


# ------------------------------------------- the scoping helpers themselves


def _module(name: str, src: str) -> types.ModuleType:
    mod = types.ModuleType(name)
    exec(compile(src, name, "exec"), vars(mod))  # noqa: S102 - fixed source
    return mod


class _FakePopen:
    made: list = []

    def __init__(self, argv, **_kw):
        self.made.append(list(argv))
        self.args, self.returncode = argv, 7

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False

    def communicate(self, input=None, timeout=None):  # noqa: A002
        return ("out", "")

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        return self.returncode

    def kill(self):
        return None


def test_bind_subprocess_is_deep_and_reaches_only_the_module(monkeypatch):
    real_run, real_popen = subprocess.run, subprocess.Popen
    _FakePopen.made = []
    mod = _module("rm801_fake_sp", "import subprocess as _sp\n"
                  "def go():\n"
                  "    return _sp.run(['x'], capture_output=True, text=True)\n")
    assert bind_subprocess(monkeypatch, mod, Popen=_FakePopen) == 1
    got = mod.go()
    assert _FakePopen.made == [["x"]]
    assert got.returncode == 7 and got.stdout == "out"
    # The shared module - every other thread's view - is untouched.
    assert subprocess.run is real_run and subprocess.Popen is real_popen
    assert mod._sp.TimeoutExpired is subprocess.TimeoutExpired


def test_bind_subprocess_layers_and_binds_a_from_import(monkeypatch):
    mod = _module("rm801_fake_from",
                  "import subprocess\nfrom subprocess import run\n")
    assert bind_subprocess(monkeypatch, mod, run=lambda *a, **k: "one") == 2
    bind_subprocess(monkeypatch, mod, check_output=lambda *a, **k: "two")
    assert mod.subprocess.run() == "one" and mod.run() == "one"
    assert mod.subprocess.check_output() == "two"
    monkeypatch.undo()
    assert mod.subprocess is subprocess and mod.run is subprocess.run


@pytest.mark.parametrize("src", [
    "import urllib.request\ndef go(u):\n    return urllib.request.urlopen(u)\n",
    "from urllib import request\ndef go(u):\n    return request.urlopen(u)\n",
    "import urllib.request as ur\ndef go(u):\n    return ur.urlopen(u)\n",
    "from urllib.request import urlopen\ndef go(u):\n    return urlopen(u)\n",
])
def test_bind_urlopen_covers_every_import_form(monkeypatch, src):
    real = urllib.request.urlopen
    mod = _module("rm801_fake_url", src)
    assert bind_urlopen(monkeypatch, mod, lambda u, **k: ("fake", u)) >= 1
    assert mod.go("http://x") == ("fake", "http://x")
    assert urllib.request.urlopen is real


def test_bind_stdlib_refuses_a_binding_that_reaches_nothing(monkeypatch):
    mod = _module("rm801_fake_none", "import os\n")
    with pytest.raises(AssertionError, match="holds no name"):
        bind_subprocess(monkeypatch, mod, run=lambda *a, **k: None)


def test_this_thread_only_spares_threads_alive_at_install():
    go, done = threading.Event(), threading.Event()
    seen = {}
    box = {}

    def leftover():
        go.wait(5)
        seen["leftover"] = box["scoped"]()
        done.set()

    t = threading.Thread(target=leftover, daemon=True)
    t.start()
    box["scoped"] = scoped = this_thread_only(lambda: "fake", lambda: "real")
    go.set()
    assert done.wait(fleet_test_guard.budget(5))
    assert seen["leftover"] == "real"
    assert scoped() == "fake"
    late = []
    t2 = threading.Thread(target=lambda: late.append(scoped()))
    t2.start()
    t2.join(5)
    assert late == ["fake"]


def _run_in_thread(fn):
    out = []
    t = threading.Thread(target=lambda: out.append(fn()), daemon=True)
    t.start()
    t.join(5)
    assert out, "thread did not finish"
    return out[0]


_OTHER_FILE_NODEID = "tests/test_some_earlier_file_rm880.py::test_x (call)"


def _start(thread, monkeypatch=None):
    """Start THREAD; with MONKEYPATCH, as if an earlier test FILE started it
    (the lineage hook reads `PYTEST_CURRENT_TEST` at start)."""
    if monkeypatch is None:
        thread.start()
        return
    own = os.environ.get("PYTEST_CURRENT_TEST")
    monkeypatch.setenv("PYTEST_CURRENT_TEST", _OTHER_FILE_NODEID)
    try:
        thread.start()
    finally:
        if own is None:
            monkeypatch.delenv("PYTEST_CURRENT_TEST")
        else:
            monkeypatch.setenv("PYTEST_CURRENT_TEST", own)


def _leftover_children(monkeypatch=None):
    """What a thread alive at install sees in the child and grandchild it
    starts AFTER install."""
    go, done = threading.Event(), threading.Event()
    seen = {}
    box = {}

    def leftover():
        go.wait(5)
        seen["child"] = _run_in_thread(box["scoped"])
        seen["grandchild"] = _run_in_thread(
            lambda: _run_in_thread(box["scoped"]))
        done.set()

    _start(threading.Thread(target=leftover, daemon=True), monkeypatch)
    box["scoped"] = scoped = this_thread_only(lambda: "fake", lambda: "real")
    go.set()
    assert done.wait(fleet_test_guard.budget(5))
    assert scoped() == "fake"
    return seen


def test_this_thread_only_hands_a_leftover_threads_late_child_the_real(
        monkeypatch):
    """RM-880 (b): a thread an earlier file's leftover thread starts AFTER
    install is the leftover's, not this test's: it gets the real function."""
    assert _leftover_children(monkeypatch) == {"child": "real",
                                               "grandchild": "real"}


def test_this_thread_only_keeps_the_fake_for_this_files_own_threads():
    """A thread this test file started before install (its own server or
    poller fixture) still hands the fake to the threads it starts later,
    the shape tests/test_handler_trust_boundary_hygiene.py relies on."""
    assert _leftover_children() == {"child": "fake", "grandchild": "fake"}


def test_this_thread_only_hands_the_installers_descendants_the_fake():
    scoped = this_thread_only(lambda: "fake", lambda: "real")
    assert _run_in_thread(scoped) == "fake"
    assert _run_in_thread(lambda: _run_in_thread(scoped)) == "fake"


@pytest.mark.parametrize("event", [
    "_thread.start_new_thread",       # Thread.start on Python 3.12 (CI)
    "_thread.start_joinable_thread",  # Thread.start on Python 3.13+
])
def test_the_lineage_hook_hears_thread_start_on_every_python(event):
    """CI run 40230847617 (Python 3.12): Thread.start raises
    `_thread.start_new_thread` there and `_thread.start_joinable_thread` from
    3.13 on, each with the Thread's bound `_bootstrap` first. A hook that
    hears one name records no lineage on the other Python, so every late
    thread falls back to FAKE and the RM-880 (b) tests above go red."""
    t = threading.Thread(target=lambda: None)
    _record_lineage(event, (t._bootstrap, (), None))
    assert _lineage_of(t) == (threading.current_thread(), _current_test_file())


@pytest.mark.parametrize("event, first", [
    ("_thread.start_new_thread", "run"),       # a raw start of a bound run
    ("_thread.start_new_thread", "plain"),     # a raw start of a function
    ("_thread.start", "_bootstrap"),           # some other _thread event
    ("os.system", "_bootstrap"),
])
def test_the_lineage_hook_ignores_what_is_not_a_thread_start(event, first):
    t = threading.Thread(target=lambda: None)
    fn = {"run": t.run, "plain": lambda: None, "_bootstrap": t._bootstrap}
    _record_lineage(event, (fn[first], (), None))
    assert _lineage_of(t)[0] is None


def test_the_lineage_hook_records_a_real_thread_start():
    """End to end on whatever Python runs the suite: a real Thread.start
    leaves the starting thread as the recorded creator."""
    t = threading.Thread(target=lambda: None, daemon=True)
    t.start()
    t.join(5)
    assert _lineage_of(t)[0] is threading.current_thread()


def _leftover_server_answer(monkeypatch=None):
    import socket
    import socketserver

    box, seen = {}, []

    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            seen.append(box["scoped"]())
            self.request.sendall(b"k")

    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    loop = threading.Thread(target=server.serve_forever,
                            kwargs={"poll_interval": 0.05}, daemon=True)
    _start(loop, monkeypatch)
    try:
        box["scoped"] = scoped = this_thread_only(lambda: "fake",
                                                  lambda: "real")
        with socket.create_connection(server.server_address, timeout=5) as c:
            assert c.recv(1) == b"k"
        assert scoped() == "fake"
        return seen
    finally:
        server.shutdown()
        server.server_close()
        loop.join(5)


def test_this_thread_only_spares_a_leftover_servers_request_threads(
        monkeypatch):
    """RM-880 (b), the shape its row names: a ThreadingMixIn server an
    earlier test file left running serves a request after install in a
    thread its own accept loop starts - that thread keeps the real one."""
    assert _leftover_server_answer(monkeypatch) == ["real"]


def test_this_thread_only_fakes_this_files_own_servers_request_threads():
    assert _leftover_server_answer() == ["fake"]


def test_bind_which_reaches_only_the_module(monkeypatch):
    real = shutil.which
    mod = _module("rm880_fake_which", "import shutil as _sh\n"
                  "def go():\n    return _sh.which('claude')\n")
    assert bind_which(monkeypatch, mod, lambda *_a, **_k: "/fake/claude") == 1
    assert mod.go() == "/fake/claude"
    assert shutil.which is real
    assert mod._sh.rmtree is not None and mod._sh.Error is shutil.Error


def test_bind_os_path_reaches_only_the_module_and_layers(monkeypatch):
    real_exists, real_isdir = os.path.exists, os.path.isdir
    mod = _module("rm880_fake_os_path", "import os\n"
                  "def go(p):\n    return os.path.exists(p), os.path.isdir(p)\n")
    bind_os_path(monkeypatch, mod, exists=lambda p: "yes")
    bind_os_path(monkeypatch, mod, isdir=lambda p: "dir")
    assert mod.go("nowhere-rm880") == ("yes", "dir")
    assert mod.os.sep == os.sep and mod.os.path.join("a", "b") == os.path.join("a", "b")
    assert os.path.exists is real_exists and os.path.isdir is real_isdir
    monkeypatch.undo()
    assert mod.os is os


def test_bind_module_view_on_os_leaves_the_shared_module(monkeypatch):
    real_name = os.name
    mod = _module("rm880_fake_os", "import os\n"
                  "def go():\n    return os.name, os.killpg(1, 9)\n")
    bind_module_view(monkeypatch, mod, "os", name="rm880",
                     killpg=lambda pid, sig: (pid, sig))
    assert mod.go() == ("rm880", (1, 9))
    assert os.name == real_name and getattr(os, "killpg", None) is not mod.os.killpg
