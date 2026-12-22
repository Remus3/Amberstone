"""Finds install folders handed to code that writes in them (the WA9 census's second half)."""
# The line census in test_wa9_runtime_state_root_s185c45a.py counts the writers;
# it cannot see where a writer's folder comes from. This one follows the folder:
#   1. an install folder is an expression built on `__file__`, on a constant that
#      is (SCRIPT_DIR, REPO_ROOT, ...), or on `install_root()`;
#   2. it is followed through locals, parameters, `self` attributes and base
#      classes, across every module given;
#   3. a site is a call that hands such a folder to a parameter of another module
#      that ends in a write, however many calls further on. A call the line
#      census counts itself (`atomic_write_json(folder / name, ...)`) is not one.
# A call of whatever another call returned (`getattr(mod, name)(folder)`) cannot
# be followed, so it counts as a site. Not followed: containers, return values,
# dataclass fields, and calls on an object whose class is not named in the call.
from __future__ import annotations

import ast
from collections import defaultdict
from typing import NamedTuple

INSTALL = ("install",)
_ANY = ("written to",)
_PATH_CALLS = {"Path", "PurePath", "str", "fspath", "join", "dirname", "abspath", "realpath",
               "normpath"}
_PATH_METHODS = {"resolve", "absolute", "joinpath", "with_name", "with_suffix", "expanduser"}
_WRITE_METHODS = {"write_text", "write_bytes", "mkdir", "touch", "unlink", "rename"}
_WRITE_CALLS = {"replace", "makedirs", "copyfile", "copy2", "copytree", "connect"}
_WRITE_OWNERS = {"os", "shutil", "sqlite3"}
_DEFS = (ast.FunctionDef, ast.AsyncFunctionDef)


class Site(NamedTuple):
    """One call that passes an install folder to a writer."""

    rel: str
    line: int
    callee: str


class _Module:
    def __init__(self, rel, tree):
        self.rel = rel
        parts = rel[:-3].split("/")
        self.package = parts[:-1]
        self.name = ".".join(parts[:-1] if parts[-1] == "__init__" else parts)
        self.tree = tree
        self.defs = {n.name: n for n in tree.body if isinstance(n, (*_DEFS, ast.ClassDef))}
        self.imports = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    self.imports[a.asname or a.name] = a.name
            elif isinstance(node, ast.ImportFrom):
                up = self.package[:len(self.package) + 1 - node.level] if node.level else []
                base = ".".join([*up, *([node.module] if node.module else [])])
                for a in node.names:
                    self.imports[a.asname or a.name] = f"{base}.{a.name}"
        self.constants = {}


def _dotted(node):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    return ".".join([node.id, *reversed(parts)]) if isinstance(node, ast.Name) else ""


class PassedFolders:
    """The flow of folders through a set of modules, given as {path: source}."""

    def __init__(self, sources):
        """Read every module and follow its folders."""
        self.modules = {}
        for rel, text in sources.items():
            mod = _Module(rel, ast.parse(text))
            self.modules[mod.name] = mod
        self.edges = defaultdict(set)  # folder source -> where it goes
        self.calls = []  # (site, sources of the folder, what receives it)
        for _round in range(3):  # a constant may be built on one from a later module
            for mod in self.modules.values():
                self._read_constants(mod)
        for mod in self.modules.values():
            self._read_module(mod)

    # -- names

    def _find(self, mod, dotted):
        """Return (module, name inside it) for a dotted name used in `mod`, or None."""
        head, _, rest = dotted.partition(".")
        if head in mod.defs or head in mod.constants:
            return mod, dotted
        full = mod.imports.get(head)
        if full is None:
            full = next((i for a, i in mod.imports.items() if dotted.startswith(a + ".")), None)
            if full is None:
                return None
            rest = dotted[len(full) + 1:]
        full = f"{full}.{rest}" if rest else full
        owner = full
        while owner and owner not in self.modules:
            owner = owner.rpartition(".")[0]
        return (self.modules[owner], full[len(owner) + 1:]) if owner and owner != full else None

    def _method(self, mod, cls, name, depth=5):
        """Return (module, class, function) for a method, looking in the bases too."""
        for node in cls.body:
            if isinstance(node, _DEFS) and node.name == name:
                return mod, cls, node
        for base in cls.bases if depth else ():
            found = self._class(mod, _dotted(base))
            hit = found and self._method(*found, name, depth - 1)
            if hit:
                return hit
        return None

    def _class(self, mod, dotted):
        found = self._find(mod, dotted) if dotted else None
        node = found and found[0].defs.get(found[1])
        return (found[0], node) if isinstance(node, ast.ClassDef) else None

    def _callee(self, mod, cls, func):
        """Return (module, class or None, function) for a call, or None."""
        dotted = _dotted(func)
        owner, _, name = dotted.rpartition(".")
        if cls is not None and owner in ("self", "cls"):
            return self._method(mod, cls, name)
        if cls is not None and dotted == "cls":
            return self._method(mod, cls, "__init__")
        if cls is not None and isinstance(func, ast.Attribute) and isinstance(func.value, ast.Call) \
                and _dotted(func.value.func) == "super":
            parents = [self._class(mod, _dotted(b)) for b in cls.bases]
            return next((m for m in (self._method(*p, func.attr) for p in parents if p) if m), None)
        found = self._find(mod, dotted) if dotted else None
        if found is None:
            return None
        node = found[0].defs.get(found[1])
        if isinstance(node, _DEFS):
            return found[0], None, node
        if isinstance(node, ast.ClassDef):
            return self._method(found[0], node, "__init__")
        made = self._class(mod, owner) if owner else None
        return self._method(*made, name) if made else None

    # -- folders

    def _sources(self, expr, mod, names):
        """Return where the folder `expr` names comes from; empty when it is no folder."""
        def of(e):
            return self._sources(e, mod, names)

        if isinstance(expr, ast.Name):
            if expr.id == "__file__":
                return {INSTALL}
            return names.get(expr.id) or self._constant(mod, expr.id)
        if isinstance(expr, ast.Attribute):
            if isinstance(expr.value, ast.Name) and expr.value.id == "self":
                return names.get("self." + expr.attr) or {("self", expr.attr)}
            if expr.attr in ("parent", "parents"):
                return of(expr.value)
            return self._constant(mod, _dotted(expr))
        if isinstance(expr, (ast.Subscript, ast.NamedExpr)):
            return of(expr.value)
        if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Div):
            return of(expr.left)
        if isinstance(expr, ast.BoolOp):
            return set().union(*map(of, expr.values))
        if isinstance(expr, ast.IfExp):
            return of(expr.body) | of(expr.orelse)
        return self._call_sources(expr, of) if isinstance(expr, ast.Call) else set()

    @staticmethod
    def _call_sources(call, of):
        name = _dotted(call.func).rpartition(".")[2]
        if name == "install_root":
            return {INSTALL}
        if isinstance(call.func, ast.Attribute) and call.func.attr in _PATH_METHODS:
            return of(call.func.value)
        return of(call.args[0]) if name in _PATH_CALLS and call.args else set()

    def _constant(self, mod, dotted):
        found = self._find(mod, dotted) if dotted else None
        return found[0].constants.get(found[1], set()) if found else set()

    def _read_constants(self, mod):
        for node in mod.tree.body:
            value = getattr(node, "value", None)
            if isinstance(node, (ast.Assign, ast.AnnAssign)) and value is not None:
                got = self._sources(value, mod, {})
                for target in getattr(node, "targets", None) or [node.target]:
                    if got and isinstance(target, ast.Name):
                        mod.constants[target.id] = got

    # -- the flow

    def _read_module(self, mod):
        for node in mod.tree.body:
            if isinstance(node, ast.ClassDef):
                for part in node.body:
                    self._read_scope(mod, node, part)
            else:
                self._read_scope(mod, None, node)

    def _read_scope(self, mod, cls, scope):
        names = {}
        if isinstance(scope, _DEFS):
            names = {a.arg: {(mod.name, cls.name if cls else "", scope.name, a.arg)}
                     for a in _parameters(scope)}
        assigns = [n for n in ast.walk(scope) if isinstance(n, (ast.Assign, ast.AnnAssign))]
        for _round in range(2):  # a name may be used above the line that sets it
            for node in assigns:
                self._assign(node, mod, cls, names)
        for node in ast.walk(scope):
            if isinstance(node, ast.Call):
                self._call(node, mod, cls, names)

    def _own(self, sources, mod, cls):
        return {(mod.name, cls.name if cls else "", s[1]) if s[0] == "self" else s for s in sources}

    def _assign(self, node, mod, cls, names):
        got = self._sources(node.value, mod, names) if node.value is not None else set()
        for target in getattr(node, "targets", None) or [node.target]:
            if got and isinstance(target, ast.Name):
                names[target.id] = names.get(target.id, set()) | got
            elif got and _dotted(target).startswith("self.") and cls is not None:
                for source in self._own(got, mod, cls):
                    self.edges[source].add((mod.name, cls.name, target.attr))

    def _call(self, call, mod, cls, names):
        site = Site(mod.rel, call.lineno, ast.unparse(call.func))
        args = [(i, a) for i, a in enumerate(call.args)] + [(k.arg, k.value) for k in call.keywords]
        given = [(key, self._own(self._sources(a, mod, names), mod, cls)) for key, a in args]
        written = _writes(call)
        if written == "receiver":
            given.append(("", self._own(self._sources(call.func.value, mod, names), mod, cls)))
        for source in set().union(*(s for _k, s in given)) if written else ():
            self.edges[source].add(_ANY)
        if written:
            return
        callee = self._callee(mod, cls, call.func)
        for key, sources in given:
            if sources and isinstance(call.func, ast.Call):
                self.calls.append((site, sources, _ANY))
            elif sources and callee is not None:
                self._pass(site, sources, callee, key)

    def _pass(self, site, sources, callee, key):
        mod, cls, func = callee
        params = _parameters(func)
        named = {p.arg for p in params}
        if isinstance(key, int):
            key = params[key].arg if key < len(params) - len(func.args.kwonlyargs) else None
        if key in named:
            node = (mod.name, cls.name if cls else "", func.name, key)
            if mod.rel != site.rel:
                self.calls.append((site, sources, node))
            for source in sources:
                self.edges[source].add(node)

    def sites(self):
        """Return every call that hands an install folder to a writer."""
        installed = _reach({INSTALL}, self.edges)
        back = defaultdict(set)
        for source, ends in self.edges.items():
            for end in ends:
                back[end].add(source)
        writers = _reach({_ANY}, back)
        return sorted({site for site, sources, node in self.calls
                       if node in writers and sources & installed})


def _parameters(func):
    """Return the parameters a caller fills, `self` and `cls` left out."""
    a = func.args
    named = [*a.posonlyargs, *a.args]
    if named and named[0].arg in ("self", "cls"):
        named = named[1:]
    return [*named, *a.kwonlyargs]


def _writes(call):
    """Tell what a call writes to: "receiver", "argument" or nothing ("")."""
    owner, _, name = _dotted(call.func).rpartition(".")
    if isinstance(call.func, ast.Attribute):
        if call.func.attr in _WRITE_METHODS and owner not in _WRITE_OWNERS:
            return "receiver"
        if call.func.attr == "open" and owner not in ("os", "io", "Image"):
            return "receiver" if _write_mode(call, 0) else ""
    if name.startswith(("atomic_write", "_atomic_write")) or name.endswith("FileHandler"):
        return "argument"
    if name == "open":
        return "argument" if _write_mode(call, 1) else ""
    return "argument" if name in _WRITE_CALLS and owner in _WRITE_OWNERS else ""


def _write_mode(call, position):
    modes = call.args[position:position + 1] + [k.value for k in call.keywords if k.arg == "mode"]
    return any(isinstance(m, ast.Constant) and isinstance(m.value, str) and set(m.value) & set("wax+")
               for m in modes)


def _reach(start, edges):
    seen, todo = set(start), list(start)
    while todo:
        for node in edges.get(todo.pop(), ()):
            if node not in seen:
                seen.add(node)
                todo.append(node)
    return seen
