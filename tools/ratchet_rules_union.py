"""Lint a lane's touched files with every rule the isolated ruff ratchet tests hold, and report what is NEW.

Why (S144-Q-238): about 140 tests under tests/ each run ``ruff check --isolated --select <rules>`` over the tree
and hold a rule family at zero (or at a baseline). A lane cycle runs only the tests covering what it touched, so a
lane commit that adds, say, a PT012 or SIM300 finding stays red until a whole suite runs. S144-Q-237 found six
such findings that had sat on lane/queue for several cycles.

This helper reads the rule selections out of those ratchet tests with the AST (never a hand-kept list, so a new
ratchet joins the union by existing), groups them by the flags that change what ruff reports (``--preview``,
``--line-length``, ``--ignore``), runs one ruff pass per group over each file, and compares against the same
file at the merge base of ``--base`` and HEAD. Only a rule whose count in a file went UP is reported, so a
finding a ratchet baselines on the base does not reappear. Each finding names the ratchet test files holding
its rule: run those to confirm.

It is a superset check. The union applies every rule to every file, while a ratchet may scope a rule to tests/
or exclude a path, so a reported finding can be one no ratchet would fail on; the named holder settles it.
Rule selections a ratchet builds at runtime in a shape the reader does not resolve are listed by
``--list-rules`` and fail tests/test_ratchet_rules_union_s144q238.py.

Usage:
  python tools/ratchet_rules_union.py                 changed .py files vs the merge base with main
  python tools/ratchet_rules_union.py <path> ...      those files only
  python tools/ratchet_rules_union.py --base <ref>    another base ref
  python tools/ratchet_rules_union.py --all           every finding, not only the net-new ones
  python tools/ratchet_rules_union.py --list-rules    the union, by group, with holders
Exit 0 = nothing new, 1 = net-new findings, 2 = usage or tool error.
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET_VERSION = "py39"
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_TOKEN = re.compile(r"^[A-Z]{1,5}[0-9]{0,4}$")
_GIT_SCOPE_VARS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")


@dataclass(frozen=True)
class Group:
    """The ruff flags a ratchet passes that change which findings a rule reports."""

    preview: bool
    line_length: int | None
    ignore: tuple[str, ...]


@dataclass(frozen=True)
class Finding:
    path: str
    row: int
    col: int
    code: str
    message: str
    holders: tuple[str, ...] = ()


@dataclass
class Table:
    """Rule union read from the ratchet tests: group -> rule -> ratchet files holding it."""

    groups: dict[Group, dict[str, set[str]]] = field(default_factory=dict)
    unresolved: list[str] = field(default_factory=list)

    def holders(self, code: str) -> tuple[str, ...]:
        """Ratchet files holding CODE exactly; failing that, holding a prefix of it (``B`` for ``B006``)."""
        exact: set[str] = set()
        prefixed: set[str] = set()
        for rules in self.groups.values():
            for rule, files in rules.items():
                if rule == code:
                    exact.update(files)
                elif code.startswith(rule) and not code[len(rule)].isalpha():
                    prefixed.update(files)
        return tuple(sorted(exact or prefixed))


def _run(cmd: list[str], cwd: Path, stdin: str | None = None) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k not in _GIT_SCOPE_VARS}
    return subprocess.run(cmd, cwd=cwd, input=stdin, capture_output=True, text=True, encoding="utf-8",
                          timeout=300, check=False, env=env, creationflags=_NO_WINDOW)


@lru_cache(maxsize=1)
def _rule_index() -> tuple[frozenset[str], frozenset[str]]:
    proc = _run([sys.executable, "-m", "ruff", "rule", "--all", "--output-format", "json"], ROOT)
    if proc.returncode != 0:
        raise RuntimeError(f"ruff rule --all failed: {proc.stderr.strip()}")
    # ruff 0.17 lists a few rules with "code": null (pytest-fixture-autouse, unnecessary-regular-expression-compile
    # in 0.17.2); one None in the set crashed _is_rule's startswith scan (S144-Q-240).
    rows = [r for r in json.loads(proc.stdout) if isinstance(r.get("code"), str) and r["code"]]
    return (frozenset(r["code"] for r in rows), frozenset(r["code"] for r in rows if r.get("preview")))


def known_codes() -> frozenset[str]:
    return _rule_index()[0]


def _is_rule(token: str, codes: frozenset[str]) -> bool:
    return bool(_TOKEN.match(token)) and any(code.startswith(token) for code in codes)


def _strings(node: ast.AST | None, env: dict[str, list[str]]) -> list[str] | None:
    """The comma-split string values NODE evaluates to, or None when the reader cannot tell."""
    if node is None:
        return None
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [part.strip() for part in node.value.split(",") if part.strip()]
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        out: list[str] = []
        for elt in node.elts:
            got = _strings(elt, env)
            if got is None:
                return None
            out.extend(got)
        return out
    if isinstance(node, ast.Dict):
        return _strings(ast.Tuple(elts=[k for k in node.keys if k is not None]), env)
    if isinstance(node, ast.Name):
        return env.get(node.id)
    if isinstance(node, ast.Call) and node.args:
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr == "join":
            return _strings(node.args[0], env)
        if isinstance(func, ast.Name) and func.id in ("tuple", "list", "set", "frozenset", "sorted"):
            return _strings(node.args[0], env)
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.BitOr)):
        left, right = _strings(node.left, env), _strings(node.right, env)
        return None if left is None or right is None else left + right
    return None


def _assignments(tree: ast.Module) -> dict[str, list[str]]:
    env: dict[str, list[str]] = {}
    for _ in range(2):  # a second pass resolves names assigned from names defined later in the walk
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                targets, value = node.targets, node.value
            elif isinstance(node, ast.AnnAssign) and node.value is not None:
                targets, value = [node.target], node.value
            else:
                continue
            got = _strings(value, env)
            if got is None:
                continue
            for target in targets:
                if isinstance(target, ast.Name):
                    merged = env.setdefault(target.id, [])
                    merged.extend(s for s in got if s not in merged)
    return env


_FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _params(fn: ast.AST) -> list[str]:
    return [a.arg for a in fn.args.posonlyargs + fn.args.args + fn.args.kwonlyargs]


def _owners(tree: ast.Module) -> dict[int, ast.AST]:
    """Node id -> the innermost function containing it (ast.walk visits an outer def before its inner ones)."""
    owner: dict[int, ast.AST] = {}
    for fn in ast.walk(tree):
        if isinstance(fn, _FUNCS):
            for inner in ast.walk(fn):
                if inner is not fn:
                    owner[id(inner)] = fn
    return owner


def _probe_names(fn: ast.AST | None) -> set[str]:
    """Names bound once per probe: loop and comprehension targets in FN, and a pytest test function's parameters.

    A ``--select`` taking one of these is a ratchet's per-rule probe (does ruff still report this rule on a
    known-bad snippet), not a scan of the tree, so it adds nothing to the union.
    """
    if fn is None:
        return set()
    names = set(_params(fn)) if fn.name.startswith("test") else set()
    for node in ast.walk(fn):
        if isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
            names.update(t.id for t in ast.walk(node.target) if isinstance(t, ast.Name))
    return names


def _scope_env(env: dict[str, list[str]], fn: ast.AST | None,
               values: dict[tuple[int, str], list[str]]) -> dict[str, list[str]]:
    """ENV as seen inside FN: its parameters take the values its callers pass, never a same-named global."""
    if fn is None:
        return env
    local = dict(env)
    for param in _params(fn):
        local.pop(param, None)
        if (id(fn), param) in values:
            local[param] = values[(id(fn), param)]
    return local


def _param_values(tree: ast.Module, env: dict[str, list[str]],
                  index: _Index) -> dict[tuple[int, str], list[str]]:
    """For each (id of a function, parameter name), the strings the calls of that function pass.

    Followed through helper chains (``_counts(rules)`` calling ``_ruff(rules, ...)``) to a fixpoint. A call
    passing a value the reader cannot resolve (a ratchet's probe call passes its parametrize argument) is skipped;
    the key is absent only when no call resolves, and the caller reports that as unresolved.
    """
    calls = [c for c in ast.walk(tree) if isinstance(c, ast.Call)]
    out: dict[tuple[int, str], list[str]] = {}
    for _ in range(6):
        changed = False
        for call in calls:
            fn = _callee(call, index)
            if fn is None:
                continue
            local = _scope_env(env, index.owner.get(id(call)), out)
            for param, value in _arg_slots(call, fn, index):
                bucket = out.setdefault((id(fn), param), [])
                for item in _strings(value, local) or []:
                    if item not in bucket:
                        bucket.append(item)
                        changed = True
        if not changed:
            break
    return {k: v for k, v in out.items() if v}


def _flags(elts: list[ast.expr], env: dict[str, list[str]]) -> tuple[bool, int | None, list[str]]:
    preview, line_length, ignore = False, None, []
    for i, elt in enumerate(elts):
        if not (isinstance(elt, ast.Constant) and isinstance(elt.value, str)):
            continue
        nxt = elts[i + 1] if i + 1 < len(elts) else None
        if elt.value == "--preview":
            preview = True
        elif elt.value == "--line-length":
            got = _strings(nxt, env) or []
            if got and got[0].isdigit():
                line_length = int(got[0])
        elif elt.value.startswith("--line-length="):
            line_length = int(elt.value.split("=", 1)[1])
        elif elt.value == "--ignore":
            ignore.extend(_strings(nxt, env) or [])
        elif elt.value.startswith("--ignore="):
            ignore.extend(p for p in elt.value.split("=", 1)[1].split(",") if p)
    return preview, line_length, ignore


def _is_isolated_list(node: ast.AST) -> bool:
    return isinstance(node, (ast.List, ast.Tuple)) and any(
        isinstance(e, ast.Constant) and e.value == "--isolated" for e in node.elts)


def _merged_flags(lists: list[ast.AST], env: dict[str, list[str]]) -> tuple[bool, int | None, list[str]]:
    """The OR of --preview, the first --line-length and the union of --ignore over LISTS."""
    preview, line_length, ignore = False, None, []
    for node in lists:
        p, length, ign = _flags(node.elts, env)
        preview = preview or p
        line_length = line_length if line_length is not None else length
        ignore.extend(ign)
    return preview, line_length, ignore


_SELF_NAMES = ("self", "cls")


def _is_self_call(call: ast.Call) -> bool:
    func = call.func
    return isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id in _SELF_NAMES


@dataclass
class _Index:
    """Where the in-file functions and classes of one ratchet source are defined, for resolving its calls.

    A scope is the id of the innermost function enclosing a definition, 0 for the module (a class body is not a
    scope: its methods are reached through the class or self). Keyed by scope, so two tests that each define a
    class ``T`` or a nested ``run`` no longer resolve to whichever came last in the file (S144-Q-244 (b)).

    Methods are keyed by their class NODE, not its short name, so two classes ``A.Meta`` and ``B.Meta`` keep their
    own methods; a class defined directly in another class's body is not in ``classes`` at all, because Python never
    resolves its bare name from a function (a class body does not enclose its methods; S144-Q-246 (c)); it is in
    ``body_classes`` instead, where only a sibling class statement's base list looks it up.
    """

    owner: dict[int, ast.AST]
    funcs: dict[tuple[int, str], ast.AST]            # (scope, name) -> a def outside any class body
    classes: dict[tuple[int, str], ast.ClassDef]     # (scope, name) -> a class whose bare name a function can see
    methods: dict[tuple[int, str], ast.AST]          # (id(class), method name) -> method
    method_class: dict[int, ast.ClassDef]            # id(method) -> its class
    method_names: dict[str, list[ast.AST]] = field(default_factory=dict)  # method name -> every method so named
    class_containers: dict[int, ast.ClassDef] = field(default_factory=dict)  # id(class) -> class whose body holds it
    body_classes: dict[tuple[int, str], ast.ClassDef] = field(default_factory=dict)  # (id(container), name) -> class


def _scope_id(node: ast.AST, owner: dict[int, ast.AST]) -> int:
    fn = owner.get(id(node))
    return id(fn) if fn is not None else 0


def _scope_ids(node: ast.AST, owner: dict[int, ast.AST]) -> list[int]:
    """The scopes NODE can see a name in, innermost first, ending with the module (0)."""
    out: list[int] = []
    fn = owner.get(id(node))
    while fn is not None:
        out.append(id(fn))
        fn = owner.get(id(fn))
    return [*out, 0]


def _class_containers(tree: ast.Module) -> dict[int, ast.ClassDef]:
    """id(class) -> the class whose BODY defines it (at any depth of if / try / with inside that body), for every
    class whose nearest enclosing def or class is a class."""
    out: dict[int, ast.ClassDef] = {}

    def walk(node: ast.AST, container: ast.ClassDef | None) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                if container is not None:
                    out[id(child)] = container
                walk(child, child)
            elif isinstance(child, (*_FUNCS, ast.Lambda)):
                walk(child, None)
            else:
                walk(child, container)

    walk(tree, None)
    return out


def _index(tree: ast.Module, owner: dict[int, ast.AST]) -> _Index:
    containers = _class_containers(tree)
    classes: dict[tuple[int, str], ast.ClassDef] = {}
    body_classes: dict[tuple[int, str], ast.ClassDef] = {}
    methods: dict[tuple[int, str], ast.AST] = {}
    method_class: dict[int, ast.ClassDef] = {}
    method_names: dict[str, list[ast.AST]] = {}
    for cls in (n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)):
        container = containers.get(id(cls))
        if container is None:
            classes[(_scope_id(cls, owner), cls.name)] = cls
        else:
            body_classes[(id(container), cls.name)] = cls
        for fn in (n for n in cls.body if isinstance(n, _FUNCS)):
            methods[(id(cls), fn.name)] = fn
            method_class[id(fn)] = cls
            method_names.setdefault(fn.name, []).append(fn)
    defs = [n for n in ast.walk(tree) if isinstance(n, _FUNCS)]
    return _Index(owner, {(_scope_id(fn, owner), fn.name): fn for fn in defs if id(fn) not in method_class},
                  classes, methods, method_class, method_names, containers, body_classes)


def _enclosing_method(node: ast.AST, index: _Index) -> ast.AST | None:
    fn = index.owner.get(id(node))
    while fn is not None and id(fn) not in index.method_class:
        fn = index.owner.get(id(fn))
    return fn


def _visible_class(name: str, node: ast.AST, index: _Index) -> ast.ClassDef | None:
    """The in-file class the bare NAME means at NODE (nearest visible scope first), or None."""
    return next((index.classes[(s, name)] for s in _scope_ids(node, index.owner) if (s, name) in index.classes),
                None)


def _base_class(name: str, cls: ast.ClassDef, index: _Index) -> ast.ClassDef | None:
    """The in-file class the base NAME of CLS means. A class statement runs in the body that holds it, so a class
    defined in a class body sees its sibling classes there first, then the scopes a function there would see."""
    container = index.class_containers.get(id(cls))
    if container is not None and (id(container), name) in index.body_classes:
        return index.body_classes[(id(container), name)]
    return _visible_class(name, cls, index)


def _c3_merge(seqs: list[list[object]]) -> list[object] | None:
    """Python's C3 merge; None when the bases admit no consistent order."""
    seqs = [list(s) for s in seqs if s]
    out: list[object] = []
    while seqs:
        head = next((s[0] for s in seqs if not any(s[0] in t[1:] for t in seqs)), None)
        if head is None:
            return None
        out.append(head)
        seqs = [rest for rest in (t[1:] if t[0] == head else t for t in seqs) if rest]
    return out


def _mro(cls: ast.ClassDef, index: _Index, stack: frozenset[int] = frozenset()) -> list[object]:
    """CLS's method resolution order over its in-file bases (C3, as Python computes it).

    A base that is not a bare name of an in-file class (``unittest.TestCase``, an import) stands in as an opaque
    entry with no methods, so its place in the order is kept but nothing in the file is found through it. A cyclic
    or inconsistent hierarchy (which Python itself refuses) falls back to depth-first, left to right.
    """
    if id(cls) in stack:
        return [cls]
    seqs: list[list[object]] = []
    bases: list[object] = []
    for base in cls.bases:
        found = _base_class(base.id, cls, index) if isinstance(base, ast.Name) else None
        entry: object = found if found is not None else ("opaque", id(base))
        seqs.append(_mro(found, index, stack | {id(cls)}) if found is not None else [entry])
        bases.append(entry)
    merged = _c3_merge([*seqs, bases])
    if merged is None:
        merged = [entry for seq in seqs for entry in seq]
    return [cls, *merged]


def _class_method(cls: ast.ClassDef, name: str, index: _Index) -> ast.AST | None:
    """Method NAME of CLS or of the first in-file class in its MRO that defines it (S144-Q-246 (d))."""
    for entry in _mro(cls, index):
        if isinstance(entry, ast.ClassDef) and (id(entry), name) in index.methods:
            return index.methods[(id(entry), name)]
    return None


def _callee(call: ast.Call, index: _Index) -> ast.AST | None:
    """The in-file function CALL reaches, resolved in the scopes the call can see (S144-Q-244 (b)).

    - a bare name: the nearest enclosing def of that name outside a class body;
    - ``self.`` / ``cls.``: the method of the class around the call or of its in-file bases; failing that (a base
      outside the file), the one in-file method of that name if exactly one class defines it, else None - never the
      last same-named def in the file, and never a module-level function (S144-Q-246 (d));
    - ``Class.method(...)`` of an in-file class in a visible scope (S144-Q-243 (b)), through its in-file bases; any
      other attribute call names another object's function, never the file's own same-named one (S144-Q-242 (a)).
    """
    func = call.func
    if isinstance(func, ast.Name):
        scopes = _scope_ids(call, index.owner)
        return next((index.funcs[(s, func.id)] for s in scopes if (s, func.id) in index.funcs), None)
    if not (isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name)):
        return None
    if _is_self_call(call):
        method = _enclosing_method(call, index)
        if method is not None:
            found = _class_method(index.method_class[id(method)], func.attr, index)
            if found is not None:
                return found
        named = index.method_names.get(func.attr, [])
        return named[0] if len(named) == 1 else None
    cls = _visible_class(func.value.id, call, index)
    return _class_method(cls, func.attr, index) if cls is not None else None


_METHOD_KINDS = ("classmethod", "staticmethod")
# Methods Python makes a classmethod / staticmethod without a decorator.
_IMPLICIT_KINDS = {"__init_subclass__": "classmethod", "__class_getitem__": "classmethod", "__new__": "staticmethod"}


def _method_kind(fn: ast.AST) -> str | None:
    """``"classmethod"`` or ``"staticmethod"`` when FN carries that decorator, bare or as ``builtins.<kind>``
    (S144-Q-246 (a)), or is one of the dunders Python makes one implicitly; else None."""
    names = {d.id for d in fn.decorator_list if isinstance(d, ast.Name)}
    names |= {d.attr for d in fn.decorator_list
              if isinstance(d, ast.Attribute) and isinstance(d.value, ast.Name) and d.value.id == "builtins"}
    return next((kind for kind in _METHOD_KINDS if kind in names), _IMPLICIT_KINDS.get(fn.name))


def _receiver_kind(call: ast.Call, index: _Index) -> str | None:
    """``"class"`` or ``"instance"``: what the ``self`` / ``cls`` receiver of CALL is bound to, read from the nearest
    enclosing def that binds that name. Known only when that def is a method taking the name as its first positional
    parameter: a classmethod binds a class, a plain method an instance (a metaclass's ``cls`` too). None otherwise.
    """
    name = call.func.value.id
    fn = index.owner.get(id(call))
    while fn is not None:
        spec = fn.args
        positional = [a.arg for a in spec.posonlyargs + spec.args]
        bound = positional + [a.arg for a in spec.kwonlyargs]
        bound += [a.arg for a in (spec.vararg, spec.kwarg) if a is not None]
        if name in bound:
            if id(fn) not in index.method_class or positional[:1] != [name]:
                return None
            kind = _method_kind(fn)
            return "class" if kind == "classmethod" else "instance" if kind is None else None
        fn = index.owner.get(id(fn))
    return None


def _skips_first(call: ast.Call, fn: ast.AST, positional: list[str], index: _Index | None = None) -> bool:
    """Whether CALL passes FN's first positional parameter implicitly (S144-Q-244 (a)).

    A classmethod's cls is passed on any attribute call (``self.``, ``cls.``, ``Class.``); a staticmethod receives
    nothing. A plain method reached through ``Class.`` is a plain function: the caller passes self explicitly
    (S144-Q-243 (b)). Through a ``self.`` / ``cls.`` receiver it gets the instance when the receiver is an instance
    and nothing when the receiver is a class (``cls`` in a classmethod; S144-Q-246 (b)); with the receiver unknown
    (no INDEX, or a name no enclosing method binds first), when its first parameter is named self / cls.
    """
    kind = _method_kind(fn)
    if not isinstance(call.func, ast.Attribute):
        return False
    if kind is not None:
        return kind == "classmethod"
    if not _is_self_call(call):
        return False
    receiver = _receiver_kind(call, index) if index is not None else None
    if receiver is not None:
        return receiver == "instance"
    return positional[:1] in (["self"], ["cls"])


def _arg_slots(call: ast.Call, fn: ast.AST, index: _Index | None = None) -> list[tuple[str, ast.AST]]:
    """(parameter name, argument expression) for each argument CALL binds to a parameter of FN.

    A parameter the call passes implicitly (self / cls, see ``_skips_first``) is skipped. A star can expand to zero
    items, so a starred argument, and every argument after one, may land in any parameter from the count of plain
    arguments before it on, never only at its raw index (S144-Q-243 (c)); ``**mapping`` in any named parameter or
    ``**kwargs``.
    """
    spec = fn.args
    positional = [a.arg for a in spec.posonlyargs + spec.args]
    if positional and _skips_first(call, fn, positional, index):
        positional = positional[1:]
    vararg = [spec.vararg.arg] if spec.vararg else []
    kwarg = [spec.kwarg.arg] if spec.kwarg else []
    slots: list[tuple[str, ast.AST]] = []
    least, after_star = 0, False
    for arg in call.args:
        if isinstance(arg, ast.Starred):
            after_star = True
            slots.extend((name, arg) for name in positional[least:] + vararg)
            continue
        if after_star:
            slots.extend((name, arg) for name in positional[least:] + vararg)
        elif least < len(positional):
            slots.append((positional[least], arg))
        else:
            slots.extend((name, arg) for name in vararg)
        least += 1
    named = positional + [a.arg for a in spec.kwonlyargs]
    for kw in call.keywords:
        if kw.arg is None:
            slots.extend((name, kw.value) for name in named + kwarg)
        else:
            slots.extend((name, kw.value) for name in ([kw.arg] if kw.arg in named else kwarg))
    return slots


def _dotted(node: ast.AST) -> str | None:
    """``a.b.c`` for an attribute chain on a plain name, else None."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _dotted(node.value)
        return f"{base}.{node.attr}" if base is not None else None
    return None


def _mentions(node: ast.AST, names: set[str]) -> bool:
    """Whether NODE reads a carried value. NAMES holds plain names and dotted attribute paths (``self.cmd``).

    An attribute chain on a plain name hits when its root is a carried name or it is (or extends) a carried path,
    so ``self.path`` does not read a carried ``self.cmd``; a bare name hits when it is carried or owns a carried
    path (the whole object is passed on, S144-Q-244 (c)).
    """
    owners = {n.split(".", 1)[0] for n in names if "." in n}

    def hit(n: ast.AST) -> bool:
        if isinstance(n, ast.Name):
            return n.id in names or n.id in owners
        path = _dotted(n) if isinstance(n, ast.Attribute) else None
        if path is not None:
            return path.split(".", 1)[0] in names or any(path == c or path.startswith(c + ".") for c in names)
        return any(hit(child) for child in ast.iter_child_nodes(n))

    return hit(node)


def _target_names(target: ast.AST) -> set[str]:
    """What a binding TARGET stores into: a name, each element of a tuple / list / starred target, the dotted path
    of an attribute (``self.cmd``, never the owner ``self`` alone) and the container of a subscript (``d`` for
    ``d[key]``, never the index ``key``) (S144-Q-244 (c))."""
    if isinstance(target, (ast.Tuple, ast.List)):
        return {name for elt in target.elts for name in _target_names(elt)}
    if isinstance(target, ast.Starred):
        return _target_names(target.value)
    if isinstance(target, ast.Subscript):
        return _target_names(target.value)
    path = _dotted(target)
    if path is not None:
        return {path}
    return _target_names(target.value) if isinstance(target, ast.Attribute) else set()


def _bindings(fn: ast.AST) -> list[tuple[ast.AST, list[ast.AST]]]:
    """(source expression, target nodes) for every name binding in FN: assignments, ``for`` and comprehension
    targets (bound from the iterable) and ``with ... as`` targets (bound from the context expression)."""
    out: list[tuple[ast.AST, list[ast.AST]]] = []
    for node in ast.walk(fn):
        if isinstance(node, ast.Assign):
            out.append((node.value, node.targets))
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign, ast.NamedExpr)) and node.value is not None:
            out.append((node.value, [node.target]))
        elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
            out.append((node.iter, [node.target]))
        elif isinstance(node, ast.withitem) and node.optional_vars is not None:
            out.append((node.context_expr, [node.optional_vars]))
    return out


def _derived_names(fn: ast.AST, names: set[str]) -> set[str]:
    """NAMES plus every local FN binds from an expression mentioning one of them: an assignment
    (``cmd = [*args, 'tests']``), a ``for`` / comprehension target over one, or a ``with ... as`` target
    (S144-Q-243 (a)). A target adds what it stores into (``_target_names``), not every name inside it."""
    out = set(names)
    bindings = _bindings(fn)
    changed = True
    while changed:
        changed = False
        for value, targets in bindings:
            if not _mentions(value, out):
                continue
            for name in (name for t in targets for name in _target_names(t)):
                if name not in out:
                    out.add(name)
                    changed = True
    return out


def _helper_isolated_lists(node: ast.AST, parents: dict[int, ast.AST], index: _Index) -> list[ast.AST]:
    """The isolated command lists of the in-file helper NODE is passed to, or [] when there is none to follow.

    NODE must be a direct argument of the call (positional or keyword). A helper holding no isolated list itself
    is followed through the in-file functions it calls (``_scan(args)`` calling ``_ruff([*args, ...])``), but only
    the calls that pass on the parameter NODE bound to, or a local built from it (S144-Q-242 (b)).
    """
    parent = parents.get(id(node))
    if isinstance(parent, ast.keyword):
        parent = parents.get(id(parent))
    if not isinstance(parent, ast.Call) or node is parent.func:
        return []
    fn = _callee(parent, index)
    if fn is None:
        return []
    seen: set[tuple[int, frozenset[str]]] = set()
    frontier = [(fn, frozenset(name for name, arg in _arg_slots(parent, fn, index) if arg is node))]
    while frontier:
        lists: list[ast.AST] = []
        callees: list[tuple[ast.AST, frozenset[str]]] = []
        for current, carried in frontier:
            if (id(current), carried) in seen:
                continue
            seen.add((id(current), carried))
            lists.extend(n for n in ast.walk(current) if _is_isolated_list(n))
            if not carried:
                continue
            reach = _derived_names(current, set(carried))
            for call in (c for c in ast.walk(current) if isinstance(c, ast.Call)):
                callee = _callee(call, index)
                if callee is None:
                    continue
                received = frozenset(name for name, arg in _arg_slots(call, callee, index) if _mentions(arg, reach))
                if received:
                    callees.append((callee, received))
        if lists:
            return lists
        frontier = callees
    return []


def extract_source(source: str, codes: frozenset[str]) -> tuple[list[tuple[Group, set[str]]], list[str]]:
    """Every ``--select`` in a ratchet test's source, as (group, rules), plus the ones it cannot resolve.

    A select outside an isolated command list takes the flags of the in-file helper it is passed to (S144-Q-240
    (c)); only when there is no helper to follow does it take the file-wide OR / union of every isolated list.
    """
    tree = ast.parse(source)
    isolated = [n for n in ast.walk(tree) if _is_isolated_list(n)]
    if not isolated:
        return [], []
    env = _assignments(tree)
    owner = _owners(tree)
    index = _index(tree, owner)
    params = _param_values(tree, env, index)
    parents = {id(child): parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
    file_flags = _merged_flags(isolated, env)
    occurrences: list[tuple[Group, set[str]]] = []
    unresolved: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.List, ast.Tuple)):
            continue
        for i, elt in enumerate(node.elts):
            if not (isinstance(elt, ast.Constant) and isinstance(elt.value, str)):
                continue
            if elt.value == "--select":
                arg = node.elts[i + 1] if i + 1 < len(node.elts) else None
                scope = owner.get(id(node))
                if isinstance(arg, ast.Name) and arg.id in _probe_names(scope):
                    continue
                got = _strings(arg, _scope_env(env, scope, params))
            elif elt.value.startswith("--select="):
                got = _strings(ast.Constant(elt.value.split("=", 1)[1]), env)
            else:
                continue
            rules = {t for t in (got or []) if _is_rule(t, codes)}
            if not rules:
                unresolved.append(f"line {elt.lineno}: {ast.unparse(node)[:120]}")
                continue
            own_preview, own_length, own_ignore = _flags(node.elts, env)
            if _is_isolated_list(node):
                group = Group(own_preview, own_length, tuple(sorted(set(own_ignore))))
            else:
                helper = _helper_isolated_lists(node, parents, index)
                outer_preview, outer_length, outer_ignore = (
                    _merged_flags(helper, env) if helper else file_flags)
                group = Group(own_preview or outer_preview, own_length if own_length is not None else outer_length,
                              tuple(sorted(set(own_ignore) | set(outer_ignore))))
            occurrences.append((group, rules))
    return occurrences, unresolved


def ratchet_files(root: Path) -> list[Path]:
    """Test files under tests/ (top level, where every ruff ratchet lives) that build an isolated ruff command."""
    out = []
    for path in sorted((root / "tests").glob("*.py")):
        text = path.read_text(encoding="utf-8")
        if '"--isolated"' in text or "'--isolated'" in text:
            out.append(path)
    return out


def collect(root: Path = ROOT, codes: frozenset[str] | None = None) -> Table:
    codes = known_codes() if codes is None else codes
    table = Table()
    for path in ratchet_files(root):
        rel = path.relative_to(root).as_posix()
        occurrences, unresolved = extract_source(path.read_text(encoding="utf-8"), codes)
        table.unresolved.extend(f"{rel} {u}" for u in unresolved)
        for group, rules in occurrences:
            bucket = table.groups.setdefault(group, {})
            for rule in rules:
                bucket.setdefault(rule, set()).add(rel)
    return table


def preview_only_rules(table: Table) -> set[str]:
    """Rules ruff marks preview that the union holds only under --preview."""
    preview_codes = _rule_index()[1]
    held_stable = {r for g, rules in table.groups.items() if not g.preview for r in rules}
    return {r for g, rules in table.groups.items() if g.preview for r in rules
            if r in preview_codes and r not in held_stable}


_INERT_SELECTION = re.compile(r"Selection `([^`]+)` has no effect")


def inert_rules(warnings: set[str]) -> set[str]:
    """Rules ruff's WARNINGS say it selected but ran as no-ops (a preview rule selected without --preview)."""
    return {m.group(1) for line in warnings for m in [_INERT_SELECTION.search(line)] if m}


def lint_source(source: str, filename: str, table: Table, root: Path = ROOT,
                warnings: set[str] | None = None) -> list[Finding]:
    """Every finding of the union over SOURCE, linted as FILENAME (repo-relative), one ruff pass per group.

    Each ``warning:`` line ruff prints on stderr is added to WARNINGS when given (S144-Q-240 (a)): a rule ruff
    reports as having no effect fires nothing, so a clean result says nothing about it.
    """
    seen: dict[tuple[int, int, str], Finding] = {}
    for group, rules in sorted(table.groups.items(), key=lambda kv: repr(kv[0])):
        cmd = [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", TARGET_VERSION,
               "--no-fix", "--no-cache", "--output-format", "json", "--select", ",".join(sorted(rules))]
        if group.preview:
            cmd.append("--preview")
        if group.line_length is not None:
            cmd += ["--line-length", str(group.line_length)]
        if group.ignore:
            cmd += ["--ignore", ",".join(group.ignore)]
        cmd += ["--stdin-filename", filename, "-"]
        proc = _run(cmd, root, stdin=source)
        if proc.returncode not in (0, 1):
            raise RuntimeError(f"ruff failed on {filename}: {proc.stderr.strip()}")
        if warnings is not None:
            warnings.update(line.strip() for line in (proc.stderr or "").splitlines()
                            if line.strip().lower().startswith("warning:"))
        for row in json.loads(proc.stdout or "[]"):
            code = row.get("code") or "invalid-syntax"
            loc = row.get("location") or {}
            key = (loc.get("row", 0), loc.get("column", 0), code)
            seen.setdefault(key, Finding(filename, key[0], key[1], code, row.get("message", ""),
                                         table.holders(code)))
    return sorted(seen.values(), key=lambda f: (f.row, f.col, f.code))


def net_new(current: str, base: str, filename: str, table: Table, root: Path = ROOT,
            warnings: set[str] | None = None) -> list[Finding]:
    """Findings of every rule whose count in FILENAME rose from BASE to CURRENT."""
    now = lint_source(current, filename, table, root, warnings)
    before = Counter(f.code for f in lint_source(base, filename, table, root)) if base else Counter()
    risen = {code for code, n in Counter(f.code for f in now).items() if n > before[code]}
    return [f for f in now if f.code in risen]


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return _run(["git", *args], repo)


def _merge_base(repo: Path, base: str) -> str:
    proc = _git(repo, "merge-base", base, "HEAD")
    if proc.returncode != 0:
        raise ValueError(f"cannot resolve the merge base of {base!r} and HEAD: {proc.stderr.strip()}")
    return proc.stdout.strip()


def changed_files(repo: Path, base_sha: str) -> list[str]:
    tracked = _git(repo, "diff", "--name-only", "--diff-filter=d", base_sha, "--").stdout.split("\n")
    untracked = _git(repo, "ls-files", "--others", "--exclude-standard").stdout.split("\n")
    names = {n.strip() for n in tracked + untracked if n.strip().endswith(".py")}
    return sorted(n for n in names if (repo / n).is_file())


def _base_text(repo: Path, base_sha: str, rel: str) -> str:
    proc = _git(repo, "show", f"{base_sha}:{rel}")
    return proc.stdout if proc.returncode == 0 else ""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("paths", nargs="*", help="repo-relative files (default: changed .py files vs the base)")
    parser.add_argument("--base", default="main", help="base ref; compared at its merge base with HEAD")
    parser.add_argument("--repo", default=str(ROOT), help="checkout to lint (rules always come from this tree)")
    parser.add_argument("--all", action="store_true", help="report every finding, not only the net-new ones")
    parser.add_argument("--list-rules", action="store_true", help="print the rule union and exit")
    args = parser.parse_args(argv)
    try:
        table = collect(ROOT)
    except RuntimeError as exc:
        print(f"ratchet-rules: {exc}", file=sys.stderr)
        return 2
    if args.list_rules:
        for group, rules in sorted(table.groups.items(), key=lambda kv: repr(kv[0])):
            print(f"{group}: {','.join(sorted(rules))}")
        for item in table.unresolved:
            print(f"UNRESOLVED {item}")
        return 0
    repo = Path(args.repo).resolve()
    try:
        base_sha = _merge_base(repo, args.base)
    except ValueError as exc:
        print(f"ratchet-rules: {exc}", file=sys.stderr)
        return 2
    paths = [p.replace("\\", "/") for p in args.paths] or changed_files(repo, base_sha)
    findings: list[Finding] = []
    warnings: set[str] = set()
    try:
        for rel in paths:
            target = repo / rel
            if not target.is_file():
                print(f"ratchet-rules: no such file {rel}", file=sys.stderr)
                return 2
            current = target.read_text(encoding="utf-8")
            if args.all:
                findings.extend(lint_source(current, rel, table, repo, warnings))
            else:
                findings.extend(net_new(current, _base_text(repo, base_sha, rel), rel, table, repo, warnings))
    except RuntimeError as exc:
        print(f"ratchet-rules: {exc}", file=sys.stderr)
        return 2
    for line in sorted(warnings):
        print(f"ratchet-rules: ruff {line}", file=sys.stderr)
    inert = sorted(inert_rules(warnings))
    if inert:
        # The ratchets holding these rules run the same ruff, so they are blind too; a clean result is not a pass.
        print(f"ratchet-rules: ruff ran {len(inert)} selected rule(s) as no-ops: {','.join(inert)} "
              f"(is the running ruff the CI pin? see tests/test_running_ruff_is_the_ci_pin_s144q239.py)",
              file=sys.stderr)
    for f in findings:
        print(f"{f.path}:{f.row}:{f.col}: {f.code} {f.message} (held by {', '.join(f.holders) or 'no ratchet'})")
    holders = sorted({h for f in findings for h in f.holders})
    if holders:
        # The union is a superset (a ratchet may scope its rule to some paths); the holders settle each finding.
        print(f"confirm: python -m pytest {' '.join(holders)} -q")
    kind = "finding(s)" if args.all else "net-new finding(s)"
    rule_count = len({r for rules in table.groups.values() for r in rules})
    holder_count = len({h for rules in table.groups.values() for files in rules.values() for h in files})
    print(f"ratchet-rules: {len(findings)} {kind} in {len({f.path for f in findings})} of {len(paths)} file(s); "
          f"{rule_count} rules from {holder_count} ratchet test files")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
