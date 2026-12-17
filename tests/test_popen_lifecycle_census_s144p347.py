"""S144-P-347 - every direct production ``subprocess.Popen`` call is a named row with a checked lifecycle.

S144-P-334 pins that each spawn passes ``creationflags``; S144-P-302 pins a ``timeout=`` on
the blocking calls (``run`` / ``check_output``). Neither says what happens to a ``Popen``
HANDLE, the only spawn shape that outlives its call: a pipe nobody drains stalls the child on a
full buffer, and a child nobody waits for or kills is a leaked handle (and a zombie off
Windows). This census enumerates every ``Popen`` in the tracked non-test ``.py`` and requires
a named row in ``_ROWS`` declaring which of the lifecycle classes below it follows, then CHECKS
the declaration against the enclosing function's AST:

- WAITED: the enclosing function calls ``.wait(`` or ``.communicate(`` ON THE HANDLE (bounded
  reap). The handle is the ``Popen(...)`` call itself or the name / attribute it is bound to
  (``=``, an annotated ``=``, ``:=`` or ``with ... as``); a ``.wait(`` on an Event, a thread or
  another child does not count (S144-P-1142).
- TERMINATED: the enclosing function calls ``.terminate(`` or ``.kill(`` on the handle (stop, no
  reap: the caller is a short-lived CLI that exits next).
- DETACHED: fire-and-forget by design; none of stdin / stdout / stderr is ``PIPE`` (a piped
  stream with no reader is the hang), so the child can only outlive the caller harmlessly. A
  stream is read by keyword or by position, and it is piped when ``PIPE`` or its value ``-1``
  appears anywhere in the argument (a conditional included); a ``**`` or ``*`` splat is unread, so
  it refuses DETACHED (S144-P-1145). A name in a stream argument is followed to the innermost
  scope that binds it (then outward to the module) and read through every binding there, and
  through the names those bindings use (S144-P-1146); a class body is one of those scopes only
  for a spawn written directly in it, as Python resolves names (S144-P-1147).
- OWNED: the handle is stored on an attribute (``self.proc = Popen(...)``) for another method
  to stop, and some method of the class the spawn sits in (the module when there is no class)
  calls ``.wait(`` / ``.communicate(`` / ``.terminate(`` / ``.kill(`` on that same attribute
  (S144-P-1144).
- A row may name several classes; every named class must hold.

Measured 2026-11-07 over the git index (alias-aware AST): every direct ``Popen`` call is a row in
``_ROWS``, at most one per production file, and ``_SPAWN_ROW_COUNT`` pins how many rows there are
(S144-P-432 added tools/landing_sampler.py's spawn on 2026-11-08). A bare reference to
``subprocess.Popen`` that is not a call is counted per file in ``_REFERENCES``
(ops/launcher/service_host.py binds it as an injected default constructor and calls it through
``self._popen``; PKG-owned, so only pinned here as a reference count, its lifecycle is the
launcher's own tests'). ``ops/fleet_kit/`` (vendored, byte-pinned, never edited here), ``tests/`` and
``agents/agent3_testing/suite/`` (test code) and ``docs/_archive/`` are out of scope; two
docstring mentions (moon_vision_server.py, tools/inbox_responder_procs.py) are prose, not
calls, and are not seen. Stated limits: a DIRECT call through the module, an import alias or
``from subprocess import Popen`` only; a reference passed or stored and called later is counted
(``_REFERENCES``) but its lifecycle is not read; ``asyncio.create_subprocess_*`` and
``os.spawn*`` are not covered (none in non-test code, probed 2026-11-07); an OWNED stop is read
as present in the class, not proven to run (nothing checks that the stopping method is ever
called, and a subclass or another object stopping it does not count); the
handle match is by expression, so a name rebound to another object before its ``.wait(`` still
counts, a handle passed to a helper that reaps it does not, nor does one bound by tuple unpacking,
into a subscript or through a second name (``q = p``), and a reap made on only one branch
counts as if it ran on every path (the read is not path-sensitive); a stream name is followed
through ``=``, an annotated or augmented ``=``, ``:=``, ``with ... as``, a parameter default and
an import (a ``from ... import PIPE`` reads as ``PIPE``, S144-P-1150) only: one bound by a
parameter with no default, a ``for`` target or tuple unpacking is read as not ``PIPE``, ``global`` / ``nonlocal`` move a name's reads and bindings to the
module / the nearest enclosing function binding it (S144-P-1149; a name the declaration leaves
unbound reads as not ``PIPE``), a binding counts
wherever it sits in its scope, before or after the spawn, and a spawn in a default, a decorator
or a base list is read in the scope of the ``def`` / ``class`` it belongs to, not the one
Python evaluates it in (a name in a parameter default IS read where Python evaluates it); a
comprehension is not read as a scope, so its own targets bind in the scope around it and, in a
class body, it sees the names that body binds, which Python hides from it.
"""
from __future__ import annotations

import ast

from tests._census_doc_counts import beyond_kept, local_counts, running_counts, stale_counts
from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

_OUT_OF_SCOPE = ("tests/", "ops/fleet_kit/", "agents/agent3_testing/suite/", "docs/_archive/")

# file -> (classes, reason). One Popen per file at this measurement; the count is pinned too.
_ROWS: dict[str, tuple[tuple[str, ...], str]] = {
    "coaches/voice_coach.py": (
        ("DETACHED",), "SAPI speech via a hidden powershell; all three streams DEVNULL, self-exits"),
    "tools/desktop_e2e/backend.py": (
        ("DETACHED",), "desktop E2E launches a GUI app, keeps the handle in a pid-keyed dict and force-kills by pid (taskkill) on teardown, so the static census reads it as DETACHED (no proc.wait/terminate); tools venv, operator-gated (ADR-019)"),
    "core/daemon_slayer_client.py": (
        ("DETACHED",), "DS launcher relaunch; returns the pid, DsWatchdog tracks the port, not the handle"),
    "dashboard/_vision_watchdog.py": (
        ("DETACHED",), "vision server respawn; returns the pid, the watchdog probes :8889"),
    "ops/loop/lane_launcher.py": (
        ("DETACHED",), "lane runner (hidden powershell) outlives the launcher; _spawn returns the handle, all streams DEVNULL"),
    "ops/rc_dev_runtime.py": (
        ("WAITED",), "FROZEN; short liveness window via proc.wait(timeout=verify_alive_s), then fire-and-forget"),
    "ops/rc_supervisor.py": (
        ("OWNED",), "FROZEN; self.process is the supervised app, stopped by the supervisor's restart path"),
    "tools/console_flash_control.py": (
        ("WAITED",), "positive-control spawns, each proc.wait(timeout=30)"),
    "tools/credential_history_scan.py": (
        ("WAITED", "TERMINATED"), "cat-file --batch stream; finally kills a live child then waits"),
    "tools/dev_cli.py": (
        ("DETACHED",), "start.bat launch: the CLI returns immediately, nothing piped"),
    "tools/inbox_responder_procs.py": (
        ("WAITED",), "communicate(timeout), kill tree on timeout; piped streams drained by communicate"),
    "tools/landing_sampler.py": (
        ("DETACHED",), "launch_child appends both streams to a log file, nothing piped; PopenChild.wait()/stop() own the handle"),
    "tools/perseus_recall.py": (
        ("TERMINATED",), "one-shot MCP stdio client; finally closes stdin and terminates, the CLI exits next"),
    "tools/perseus_sync.py": (
        ("OWNED",), "Vault.proc is a long-lived MCP stdio server; Vault.close() closes stdin and terminates"),
    "tools/run_packaged_smoke.py": (
        ("WAITED", "TERMINATED"), "PKG-owned smoke harness; waits for the host exit, kills on overrun"),
}

_SPAWN_ROW_COUNT = 15

# file -> number of bare ``subprocess.Popen`` references that are not a direct call (an injected
# constructor). Counted, not lifecycle-checked. Measured 2026-11-07.
_REFERENCES = {"ops/launcher/service_host.py": 1}


def _aliases(tree: ast.AST) -> tuple[set[str], set[str]]:
    mods: set[str] = set()
    funcs: set[str] = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            mods.update((a.asname or a.name) for a in n.names if a.name == "subprocess")
        elif isinstance(n, ast.ImportFrom) and n.module == "subprocess":
            funcs.update((a.asname or a.name) for a in n.names if a.name == "Popen")
    return mods, funcs


def _is_popen(call: ast.Call, mods: set[str], funcs: set[str]) -> bool:
    f = call.func
    return (isinstance(f, ast.Attribute) and f.attr == "Popen"
            and isinstance(f.value, ast.Name) and f.value.id in mods) or (
        isinstance(f, ast.Name) and f.id in funcs)


def _parents(tree: ast.AST) -> dict[ast.AST, ast.AST]:
    return {c: p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}


def _enclosing_function(node: ast.AST, parents: dict[ast.AST, ast.AST]) -> ast.AST | None:
    cur = parents.get(node)
    while cur is not None and not isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef)):
        cur = parents.get(cur)
    return cur


def _handles(call: ast.Call, parents: dict[ast.AST, ast.AST]) -> set[str]:
    """``ast.dump`` of every expression the Popen's handle is reachable through (S144-P-1142).

    The call itself (``Popen(...).wait()``), plus the name or attribute it is bound to by an
    assignment, an annotated assignment, a walrus or ``with ... as``.
    """
    out = {ast.dump(call)}
    p = parents.get(call)
    if isinstance(p, ast.Assign):
        out.update(ast.dump(t) for t in p.targets if isinstance(t, (ast.Name, ast.Attribute)))
    elif isinstance(p, (ast.AnnAssign, ast.NamedExpr)) and p.value is call:
        out.add(ast.dump(p.target))
    elif isinstance(p, ast.withitem) and p.optional_vars is not None:
        out.add(ast.dump(p.optional_vars))
    return {_load(d) for d in out}


def _load(dump: str) -> str:
    """A bound target dumps with ``ctx=Store()``; its later use as a receiver dumps ``ctx=Load()``."""
    return dump.replace("ctx=Store()", "ctx=Load()")


def _method_calls(scope: ast.AST, handles: set[str]) -> set[str]:
    """The method names called ON one of ``handles`` inside ``scope``."""
    return {n.func.attr for n in ast.walk(scope)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and _load(ast.dump(n.func.value)) in handles}


_STREAM_SLOTS = (3, 4, 5)  # Popen(args, bufsize, executable, stdin, stdout, stderr, ...)


_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)


def _scope_chain(node: ast.AST, parents: dict[ast.AST, ast.AST], tree: ast.AST) -> list[ast.AST]:
    """Return the function / lambda scopes around ``node``, innermost first, then the module.

    A class body leads the chain only when ``node`` sits directly in it: a method, a lambda or a
    nested class body does not see the names a class body binds (S144-P-1147).
    """
    chain: list[ast.AST] = []
    cur = parents.get(node)
    while cur is not None:
        if isinstance(cur, _SCOPES) or (isinstance(cur, ast.ClassDef) and not chain):
            chain.append(cur)
        cur = parents.get(cur)
    return [*chain, tree]


def _own_nodes(scope: ast.AST) -> list[ast.AST]:
    """Return the nodes of ``scope`` itself, not of a function, lambda or class nested in it."""
    out: list[ast.AST] = []
    todo = list(ast.iter_child_nodes(scope))
    while todo:
        n = todo.pop()
        out.append(n)
        if not isinstance(n, (*_SCOPES, ast.ClassDef)):
            todo.extend(ast.iter_child_nodes(n))
    return out


def _parameters(scope: ast.AST) -> dict[str, ast.expr | None]:
    """Map each parameter of a function or lambda ``scope`` to its default (None when it has none)."""
    if not isinstance(scope, _SCOPES):
        return {}
    a = scope.args
    positional = [*a.posonlyargs, *a.args]
    defaults = [None] * (len(positional) - len(a.defaults)) + list(a.defaults)
    pairs = [*zip(positional, defaults), *zip(a.kwonlyargs, a.kw_defaults)]
    pairs += [(x, None) for x in (a.vararg, a.kwarg) if x is not None]
    return {arg.arg: default for arg, default in pairs}


def _imported_values(node: ast.Import | ast.ImportFrom, name: str) -> list[ast.expr] | None:
    """None when ``node`` does not bind ``name``; else the values it reads as (S144-P-1150).

    An import binds its alias, or the first dotted part of a plain ``import``. A
    ``from ... import PIPE`` reads as the bare name ``PIPE``; any other import has no readable value.
    """
    out: list[ast.expr] | None = None
    for a in node.names:
        if (a.asname or a.name.split(".")[0]) == name:
            out = out or []
            if isinstance(node, ast.ImportFrom) and a.name == "PIPE":
                out.append(ast.Name(id="PIPE", ctx=ast.Load()))
    return out


def _bound_values(scope: ast.AST, name: str) -> tuple[bool, list[ast.expr], ast.expr | None]:
    """Report whether ``scope`` binds ``name``, the value of each body binding it can read, and the default.

    Read: ``=``, an annotated or augmented ``=``, ``:=``, ``with ... as`` (the context expression)
    and a parameter default, returned apart because it is evaluated outside ``scope``
    (S144-P-1148). An import binds its alias, or the first dotted part of a plain ``import``; a
    ``from ... import PIPE`` reads as ``PIPE``, any other import with no readable value
    (S144-P-1150). A parameter with no default, a ``for`` target, tuple unpacking and the like bind the name with no readable
    value (S144-P-1146).
    """
    params = _parameters(scope)
    bound = name in params
    default = params.get(name)
    values: list[ast.expr] = []
    for n in _own_nodes(scope):
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store) and n.id == name:
            bound = True
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            imported = _imported_values(n, name)
            bound = bound or imported is not None
            values += imported or []
        if isinstance(n, ast.Assign):
            targets = n.targets
        elif isinstance(n, (ast.AnnAssign, ast.AugAssign, ast.NamedExpr)) and n.value is not None:
            targets = [n.target]
        else:
            targets = []
        if any(isinstance(t, ast.Name) and t.id == name for t in targets):
            values.append(n.value)
        elif isinstance(n, ast.withitem) and isinstance(
                n.optional_vars, ast.Name) and n.optional_vars.id == name:
            values.append(n.context_expr)
    return bound, values, default


def _declares(scope: ast.AST, name: str) -> str | None:
    """``"global"`` or ``"nonlocal"`` when ``scope`` itself declares ``name`` so (S144-P-1149).

    A module-level ``global`` is a no-op, so a module never declares.
    """
    if isinstance(scope, ast.Module):
        return None
    for n in _own_nodes(scope):
        if isinstance(n, ast.Global) and name in n.names:
            return "global"
        if isinstance(n, ast.Nonlocal) and name in n.names:
            return "nonlocal"
    return None


def _nonlocal_target(scope: ast.AST, name: str, parents: dict[ast.AST, ast.AST]) -> ast.AST | None:
    """The function / lambda whose ``name`` a ``nonlocal name`` in ``scope`` binds (class bodies skipped)."""
    cur = parents.get(scope)
    while cur is not None:
        if isinstance(cur, _SCOPES):
            kind = _declares(cur, name)
            if kind == "global":
                return None
            if kind is None and _bound_values(cur, name)[0]:
                return cur
        cur = parents.get(cur)
    return None


def _rebinders(scope: ast.AST, name: str, parents: dict[ast.AST, ast.AST]) -> list[ast.AST]:
    """Every scope nested in ``scope`` whose ``global`` / ``nonlocal`` binds ``scope``'s ``name``.

    A ``global`` anywhere binds the module's name; a ``nonlocal`` binds the nearest enclosing
    function that binds the name itself; a class body is never the target (S144-P-1149).
    """
    if isinstance(scope, ast.ClassDef):
        return []
    want = "global" if isinstance(scope, ast.Module) else "nonlocal"
    return [n for n in ast.walk(scope)
            if n is not scope and isinstance(n, (*_SCOPES, ast.ClassDef))
            and _declares(n, name) == want
            and (want == "global" or _nonlocal_target(n, name, parents) is scope)]


def _names_a_pipe(value: ast.expr, chain: list[ast.AST] | None = None,
                  seen: frozenset[tuple[int, str]] = frozenset(),
                  parents: dict[ast.AST, ast.AST] | None = None) -> bool:
    """``PIPE`` (an attribute or an imported name) or its value ``-1`` anywhere in ``value``.

    With a scope ``chain``, every other name in ``value`` is followed to the innermost scope
    that binds it and read through each binding there, recursively (S144-P-1146). A parameter
    default is read in the chain of the ``def`` / ``lambda`` itself, a class body first when it
    sits directly in one, as Python evaluates it (S144-P-1148).
    """
    for n in ast.walk(value):
        if (isinstance(n, ast.Attribute) and n.attr == "PIPE") or (
                isinstance(n, ast.Name) and n.id == "PIPE"):
            return True
        if (isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub)
                and isinstance(n.operand, ast.Constant) and n.operand.value == 1):
            return True
        if isinstance(n, ast.Constant) and n.value == -1:
            return True
        if chain and isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and _follows_to_a_pipe(
                n.id, chain, seen, parents):
            return True
    return False


def _follows_to_a_pipe(name: str, chain: list[ast.AST], seen: frozenset[tuple[int, str]],
                       parents: dict[ast.AST, ast.AST] | None) -> bool:
    """Read ``name`` in the innermost scope of ``chain`` that binds it, through every binding there.

    A ``global`` declaration jumps to the module and a ``nonlocal`` one to the next enclosing
    scope; a binding made in a nested scope through ``global`` / ``nonlocal`` is read with the
    scope it binds, in the scope chain of its own statement (S144-P-1149).
    """
    i = 0
    while i < len(chain):
        scope = chain[i]
        kind = _declares(scope, name)
        if kind is not None:
            i = len(chain) - 1 if kind == "global" else i + 1
            continue
        bound, values, default = _bound_values(scope, name)
        rebinders = _rebinders(scope, name, parents) if parents is not None else []
        if not (bound or rebinders):
            i += 1
            continue
        key = (id(scope), name)
        if key in seen:
            return False
        inner = seen | {key}
        outer = (_scope_chain(scope, parents, chain[-1]) if parents is not None
                 else chain[i + 1:])
        if any(_names_a_pipe(v, chain[i:], inner, parents) for v in values) or (
                default is not None and _names_a_pipe(default, outer, inner, parents)):
            return True
        return any(_names_a_pipe(v, _scope_chain(v, parents, chain[-1]), inner, parents)
                   for r in rebinders for v in _bound_values(r, name)[1])
    return False


def _pipes_a_stream(call: ast.Call, chain: list[ast.AST] | None = None,
                    parents: dict[ast.AST, ast.AST] | None = None) -> bool:
    """True unless every stream argument is proven not ``PIPE`` (S144-P-1145).

    A ``**`` or ``*`` splat carries streams the AST cannot read, so it counts as piped; a stream
    passed by position (stdin / stdout / stderr slots) is read like the keyword; a name in a
    stream argument is followed through ``chain`` to its bindings (S144-P-1146).
    """
    if any(kw.arg is None for kw in call.keywords) or any(
            isinstance(a, ast.Starred) for a in call.args):
        return True
    values = [kw.value for kw in call.keywords if kw.arg in ("stdin", "stdout", "stderr")]
    values += [a for i, a in enumerate(call.args) if i in _STREAM_SLOTS]
    return any(_names_a_pipe(v, chain, parents=parents) for v in values)


def _stored_on_attribute(call: ast.Call, parents: dict[ast.AST, ast.AST]) -> set[str]:
    """The loaded ``ast.dump`` of each attribute the Popen is assigned to (empty when none)."""
    p = parents.get(call)
    if not isinstance(p, ast.Assign):
        return set()
    return {_load(ast.dump(t)) for t in p.targets if isinstance(t, ast.Attribute)}


def _owner_scope(node: ast.AST, parents: dict[ast.AST, ast.AST], tree: ast.AST) -> ast.AST:
    """The innermost class around ``node``, else the module (S144-P-1144)."""
    cur = parents.get(node)
    while cur is not None and not isinstance(cur, ast.ClassDef):
        cur = parents.get(cur)
    return cur if cur is not None else tree


def _facts(source: str) -> list[set[str]]:
    """For each Popen call in ``source``: the lifecycle classes its code satisfies."""
    tree = ast.parse(source)
    mods, funcs = _aliases(tree)
    parents = _parents(tree)
    out: list[set[str]] = []
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Call) and _is_popen(n, mods, funcs)):
            continue
        fn = _enclosing_function(n, parents)
        calls = _method_calls(fn, _handles(n, parents)) if fn is not None else set()
        held: set[str] = set()
        if calls & {"wait", "communicate"}:
            held.add("WAITED")
        if calls & {"terminate", "kill"}:
            held.add("TERMINATED")
        if not _pipes_a_stream(n, _scope_chain(n, parents, tree), parents):
            held.add("DETACHED")
        attrs = _stored_on_attribute(n, parents)
        if attrs and _method_calls(_owner_scope(n, parents, tree), attrs) & {
                "wait", "communicate", "terminate", "kill"}:
            held.add("OWNED")
        out.append(held)
    return out


def _in_annotation(node: ast.AST, parents: dict[ast.AST, ast.AST]) -> bool:
    """True when ``node`` sits inside a type annotation (a name, not a spawn)."""
    child, cur = node, parents.get(node)
    while cur is not None:
        if isinstance(cur, ast.AnnAssign) and cur.annotation is child:
            return True
        if isinstance(cur, ast.arg) and cur.annotation is child:
            return True
        if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef)) and cur.returns is child:
            return True
        child, cur = cur, parents.get(cur)
    return False


def _bare_references(source: str) -> int:
    """``subprocess.Popen`` / imported ``Popen`` named but not called directly."""
    tree = ast.parse(source)
    mods, funcs = _aliases(tree)
    parents = _parents(tree)
    count = 0
    for n in ast.walk(tree):
        named = (isinstance(n, ast.Attribute) and n.attr == "Popen"
                 and isinstance(n.value, ast.Name) and n.value.id in mods) or (
            isinstance(n, ast.Name) and n.id in funcs and isinstance(n.ctx, ast.Load))
        if not named:
            continue
        p = parents.get(n)
        if isinstance(p, ast.Call) and p.func is n:
            continue
        if isinstance(p, ast.ImportFrom) or _in_annotation(n, parents):
            continue
        count += 1
    return count


def _tree_references() -> dict[str, int]:
    out: dict[str, int] = {}
    for p in repo_files(REPO_ROOT, ("*.py",)):
        rel = relative_posix(p)
        if rel.startswith(_OUT_OF_SCOPE) or "/tests/" in rel:
            continue
        try:
            n = _bare_references(p.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError, ValueError):
            continue
        if n:
            out[rel] = n
    return out


def _tree_facts() -> dict[str, list[set[str]]]:
    out: dict[str, list[set[str]]] = {}
    for p in repo_files(REPO_ROOT, ("*.py",)):
        rel = relative_posix(p)
        if rel.startswith(_OUT_OF_SCOPE) or "/tests/" in rel:
            continue
        try:
            facts = _facts(p.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError, ValueError):
            continue
        if facts:
            out[rel] = facts
    return out


def test_walk_is_not_vacuous():
    files = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    assert "core/polled_json.py" in files
    assert "tools/perseus_recall.py" in files
    assert len(_tree_facts()) >= 5


def test_every_popen_is_a_named_row():
    tree = _tree_facts()
    unnamed = sorted(f for f in tree if f not in _ROWS)
    assert not unnamed, (
        "a new subprocess.Popen: add a _ROWS entry naming its lifecycle (WAITED / TERMINATED / "
        f"DETACHED / OWNED) and why: {unnamed}")
    stale = sorted(f for f in _ROWS if f not in tree)
    assert not stale, f"no longer spawn a Popen - drop from _ROWS: {stale}"
    assert len(_ROWS) == _SPAWN_ROW_COUNT
    grown = {f: len(v) for f, v in tree.items() if len(v) != 1}
    assert not grown, f"one Popen per row is pinned; a second needs its own row shape: {grown}"


def test_each_declared_lifecycle_holds_in_the_code():
    tree = _tree_facts()
    broken = {}
    for rel, (classes, _reason) in _ROWS.items():
        held = tree[rel][0]
        missing = [c for c in classes if c not in held]
        if missing:
            broken[rel] = missing
    assert not broken, (
        "a declared Popen lifecycle no longer holds (a piped detached child with no reader, a "
        f"wait that was removed, a handle no longer stored): {broken}")


def test_bare_popen_references_are_pinned():
    """An injected / stored ``subprocess.Popen`` is a spawn the call census cannot read."""
    assert _tree_references() == _REFERENCES, (
        "a subprocess.Popen reference that is not a direct call appeared or went: its lifecycle "
        "is unread by this census - review it, then update _REFERENCES")


def test_rows_are_well_formed_and_reasoned():
    known = {"WAITED", "TERMINATED", "DETACHED", "OWNED"}
    for rel, (classes, reason) in _ROWS.items():
        assert classes and set(classes) <= known, rel
        assert len(reason) >= 25, rel
        assert reason.isascii(), rel
        assert (REPO_ROOT / rel).is_file(), rel


def test_detector_classifies_each_shape():
    waited = "import subprocess\ndef f():\n    p = subprocess.Popen(['x'])\n    p.wait(timeout=3)\n"
    assert {"WAITED", "DETACHED"} <= _facts(waited)[0]
    comm = ("import subprocess as sp\ndef f():\n"
            "    p = sp.Popen(['x'], stdout=sp.PIPE)\n    return p.communicate()\n")
    held = _facts(comm)[0]
    assert "WAITED" in held and "DETACHED" not in held
    killed = ("from subprocess import Popen\ndef f():\n"
              "    p = Popen(['x'], stdin=-1)\n    p.kill()\n")
    assert "TERMINATED" in _facts(killed)[0]
    owned = ("import subprocess\nclass C:\n    def go(self):\n"
             "        self.p = subprocess.Popen(['x'], stderr=subprocess.PIPE)\n"
             "    def stop(self):\n        self.p.terminate()\n")
    held = _facts(owned)[0]
    assert "OWNED" in held and "DETACHED" not in held


def test_detector_flags_a_handle_with_no_lifecycle_at_all():
    """Positive control: a piped, never-waited, never-stopped local handle holds NO class."""
    leak = ("import subprocess\ndef f():\n"
            "    p = subprocess.Popen(['x'], stdout=subprocess.PIPE)\n    return p.pid\n")
    assert _facts(leak) == [set()]
    # a different module's Popen, and a non-call mention, are not spawns
    assert _facts("import os\nos.Popen(['x'])\n") == []
    assert _facts("import subprocess\nx = subprocess.Popen\n") == []


def test_detached_reads_every_spelling_of_a_pipe():
    """S144-P-1145: DETACHED is refused for a stream the detector cannot prove unpiped.

    DETACHED read only a ``stdin`` / ``stdout`` / ``stderr`` keyword whose value WAS ``PIPE``, so the
    pipe's own value ``-1`` (``subprocess.PIPE == -1``), a ``PIPE`` inside a conditional, a stream
    passed positionally and a ``**`` / ``*`` splat all passed as fire-and-forget: a piped child with
    no reader, the hang the class exists to rule out.
    """
    head = "import subprocess\nfrom subprocess import PIPE\ndef f(cond, kw, a, fh):\n    "
    piped = (
        "subprocess.Popen(['x'], stdin=-1)",
        "subprocess.Popen(['x'], stdout=subprocess.PIPE if cond else None)",
        "subprocess.Popen(['x'], stderr=cond and PIPE)",
        "subprocess.Popen(['x'], **kw)",
        "subprocess.Popen(['x'], *a)",
        "subprocess.Popen(['x'], -1, None, subprocess.PIPE)",
        "subprocess.Popen(['x'], -1, None, None, -1)",
        "subprocess.Popen(['x'], -1, None, None, None, PIPE)",
    )
    for spawn in piped:
        assert "DETACHED" not in _facts(head + spawn + "\n")[0], spawn
    # the unpiped shapes stay DETACHED; bufsize=-1 (the default, second positional) is not a pipe
    unpiped = (
        "subprocess.Popen(['x'])",
        "subprocess.Popen(['x'], -1)",
        "subprocess.Popen(['x'], -1, None, subprocess.DEVNULL, fh, subprocess.STDOUT)",
        "subprocess.Popen(['x'], bufsize=-1, stdout=fh, stderr=subprocess.STDOUT)",
        "subprocess.Popen(['x'], stdin=None, stdout=subprocess.DEVNULL)",
    )
    for spawn in unpiped:
        assert "DETACHED" in _facts(head + spawn + "\n")[0], spawn


def test_detached_follows_a_stream_name_to_its_binding():
    """S144-P-1146: a stream passed as a NAME is followed to the binding it reads.

    ``out = subprocess.PIPE; Popen(..., stdout=out)`` passed as DETACHED, because a name in a
    stream argument was read as not ``PIPE``: a piped child with no reader, filed as
    fire-and-forget. The name is followed in the innermost scope that binds it, then outward to
    the module, through further names.
    """
    piped = (
        ("import subprocess\ndef f():\n    out = subprocess.PIPE\n"
         "    subprocess.Popen(['x'], stdout=out)\n"),
        "import subprocess\nOUT = subprocess.PIPE\ndef f():\n    subprocess.Popen(['x'], stdout=OUT)\n",
        "import subprocess\ndef f(out=subprocess.PIPE):\n    subprocess.Popen(['x'], stdout=out)\n",
        "import subprocess\ndef f(*, out=-1):\n    subprocess.Popen(['x'], stdout=out)\n",
        "import subprocess\ndef f():\n    out: int = -1\n    subprocess.Popen(['x'], stdin=out)\n",
        ("import subprocess\ndef f(cond):\n    out = subprocess.PIPE if cond else None\n"
         "    subprocess.Popen(['x'], stderr=out)\n"),
        ("import subprocess\nBASE = subprocess.PIPE\ndef f():\n    out = BASE\n"
         "    subprocess.Popen(['x'], stdout=out)\n"),
        ("import subprocess\ndef f(cond):\n    out = None\n    if cond:\n        out = subprocess.PIPE\n"
         "    subprocess.Popen(['x'], stdout=out)\n"),
        ("import subprocess\ndef f():\n    out = subprocess.PIPE\n    def g():\n"
         "        subprocess.Popen(['x'], stdout=out)\n"),
        ("import subprocess\ndef f():\n    out = subprocess.PIPE\n"
         "    subprocess.Popen(['x'], None, None, None, out)\n"),
    )
    for src in piped:
        assert "DETACHED" not in _facts(src)[0], src
    unpiped = (
        ("import subprocess\ndef f(log):\n    with open(log, 'ab') as fh:\n"
         "        subprocess.Popen(['x'], stdout=fh, stderr=subprocess.STDOUT)\n"),
        "import subprocess\ndef f(log):\n    fh = open(log, 'ab')\n    subprocess.Popen(['x'], stdout=fh)\n",
        "import subprocess\ndef f(fh):\n    subprocess.Popen(['x'], stdout=fh)\n",
        # the local binding shadows the module's PIPE one; another function's binding is not seen
        ("import subprocess\nout = subprocess.PIPE\ndef f():\n    out = None\n"
         "    subprocess.Popen(['x'], stdout=out)\n"),
        ("import subprocess\ndef g():\n    out = subprocess.PIPE\ndef f(out=None):\n"
         "    subprocess.Popen(['x'], stdout=out)\n"),
        # a self-referencing binding terminates
        "import subprocess\ndef f(out=None):\n    out = out or None\n    subprocess.Popen(['x'], stdout=out)\n",
    )
    for src in unpiped:
        assert "DETACHED" in _facts(src)[0], src


def test_detached_reads_a_class_body_binding_only_from_that_class_body():
    """S144-P-1147: a spawn written directly in a class body reads the names that body binds.

    The scope chain held function / lambda scopes and the module only, so ``class C: OUT = PIPE``
    followed by ``Popen(..., stdout=OUT)`` in the same body passed as DETACHED, and a class-body
    ``out = None`` did not shadow a module ``out = PIPE``. Python resolves a name used directly in
    a class body there first; a method, a lambda or a nested class body does not see it.
    """
    piped = (
        "import subprocess\nclass C:\n    OUT = subprocess.PIPE\n    subprocess.Popen(['x'], stdout=OUT)\n",
        ("import subprocess\ndef f():\n    class C:\n        out = -1\n"
         "        subprocess.Popen(['x'], stdin=out)\n"),
    )
    for src in piped:
        assert "DETACHED" not in _facts(src)[0], src
    unpiped = (
        ("import subprocess\nout = subprocess.PIPE\nclass C:\n    out = None\n"
         "    subprocess.Popen(['x'], stdout=out)\n"),
        # the class body is not visible to a method, a lambda or a nested class body
        ("import subprocess\nout = None\nclass C:\n    out = subprocess.PIPE\n    def go(self):\n"
         "        subprocess.Popen(['x'], stdout=out)\n"),
        ("import subprocess\nclass C:\n    out = subprocess.PIPE\n"
         "    go = lambda: subprocess.Popen(['x'], stdout=out)\n"),
        ("import subprocess\nclass A:\n    out = subprocess.PIPE\n    class B:\n"
         "        subprocess.Popen(['x'], stdout=out)\n"),
    )
    for src in unpiped:
        assert "DETACHED" in _facts(src)[0], src


def test_detached_reads_a_parameter_default_in_the_scope_that_evaluates_it():
    """S144-P-1148: a parameter default is evaluated where the ``def`` / ``lambda`` sits, not inside it.

    Its names were followed from the function's own scope outward, so a class-body ``out = PIPE``
    read through ``def m(self, o=out)`` was never seen and the piped child passed as DETACHED, as did
    ``def f(out=out)`` over a module ``out = PIPE`` (the default named its own parameter); and a
    body binding of the same name was read into the default, which Python never does.
    """
    piped = (
        ("import subprocess\nclass C:\n    out = subprocess.PIPE\n    def m(self, o=out):\n"
         "        subprocess.Popen(['x'], stdout=o)\n"),
        ("import subprocess\nclass C:\n    out = -1\n    def m(self, *, o=out):\n"
         "        subprocess.Popen(['x'], stdin=o)\n"),
        ("import subprocess\nclass C:\n    out = subprocess.PIPE\n"
         "    go = lambda o=out: subprocess.Popen(['x'], stderr=o)\n"),
        "import subprocess\nout = subprocess.PIPE\ndef f(out=out):\n    subprocess.Popen(['x'], stdout=out)\n",
    )
    for src in piped:
        assert "DETACHED" not in _facts(src)[0], src
    unpiped = (
        # the function's own body binding is not visible to its default
        ("import subprocess\nout = None\ndef f(o=out):\n    out = subprocess.PIPE\n"
         "    subprocess.Popen(['x'], stdout=o)\n"),
        ("import subprocess\nclass C:\n    out = None\n    def m(self, o=out):\n"
         "        out = subprocess.PIPE\n        subprocess.Popen(['x'], stdout=o)\n"),
        # a default in a def nested in a function reads that function's binding, not the class's
        ("import subprocess\nclass C:\n    out = subprocess.PIPE\n    def m(self):\n"
         "        out = None\n        def g(o=out):\n            subprocess.Popen(['x'], stdout=o)\n"),
    )
    for src in unpiped:
        assert "DETACHED" in _facts(src)[0], src


def test_detached_honours_global_and_nonlocal():
    """S144-P-1149: a ``global`` / ``nonlocal`` declaration moves a name's binding to another scope.

    The name was read in the scope that declares it, so ``def setup(): global out; out = PIPE``
    left the module's ``out`` unbound and a spawn reading it passed as DETACHED, as did a
    ``nonlocal out; out = PIPE`` in a nested function (the enclosing function's ``out = None`` was
    all that was read) and a ``global out`` at the spawn that should skip an enclosing function's
    ``out = None``. Python reads a declared name in the module (``global``) or in the nearest
    enclosing function that binds it (``nonlocal``), and a binding in the declaring scope binds there.
    """
    piped = (
        # a global rebinding in another function binds the module's name
        ("import subprocess\ndef setup():\n    global out\n    out = subprocess.PIPE\n"
         "def f():\n    subprocess.Popen(['x'], stdout=out)\n"),
        ("import subprocess\nclass C:\n    global out\n    out = -1\n"
         "def f():\n    subprocess.Popen(['x'], stdin=out)\n"),
        # a global at the spawn skips an enclosing function's binding
        ("import subprocess\nout = subprocess.PIPE\ndef outer():\n    out = None\n"
         "    def inner():\n        global out\n        subprocess.Popen(['x'], stdout=out)\n"),
        ("import subprocess\ndef f():\n    global out\n    out = subprocess.PIPE\n"
         "    subprocess.Popen(['x'], stdout=out)\n"),
        # a nonlocal rebinding binds the enclosing function's name, through more than one hop
        ("import subprocess\ndef f():\n    out = None\n    def g():\n        nonlocal out\n"
         "        out = subprocess.PIPE\n    g()\n    subprocess.Popen(['x'], stdout=out)\n"),
        ("import subprocess\ndef f():\n    out = None\n    def g():\n        nonlocal out\n"
         "        def h():\n            nonlocal out\n            out = subprocess.PIPE\n"
         "    subprocess.Popen(['x'], stderr=out)\n"),
        ("import subprocess\ndef f():\n    out = subprocess.PIPE\n    def g():\n        nonlocal out\n"
         "        subprocess.Popen(['x'], stdout=out)\n"),
    )
    for src in piped:
        assert "DETACHED" not in _facts(src)[0], src
    unpiped = (
        # a global at the spawn reads the module, not the enclosing function's PIPE
        ("import subprocess\nout = None\ndef outer():\n    out = subprocess.PIPE\n"
         "    def inner():\n        global out\n        subprocess.Popen(['x'], stdout=out)\n"),
        # a nonlocal binds the nearest enclosing function that binds the name, not an outer one
        ("import subprocess\ndef f():\n    out = None\n    def g():\n        out = None\n"
         "        def h():\n            nonlocal out\n            out = subprocess.PIPE\n"
         "    subprocess.Popen(['x'], stdout=out)\n"),
        # a local binding still shadows a global rebinding elsewhere
        ("import subprocess\ndef setup():\n    global out\n    out = subprocess.PIPE\n"
         "def f():\n    out = None\n    subprocess.Popen(['x'], stdout=out)\n"),
        # a global declared for another name changes nothing
        ("import subprocess\ndef setup():\n    global other\n    other = subprocess.PIPE\n"
         "def f():\n    subprocess.Popen(['x'], stdout=out)\n"),
        # a module-level global is a no-op and terminates
        ("import subprocess\nglobal out\nout = None\n"
         "def f():\n    subprocess.Popen(['x'], stdout=out)\n"),
    )
    for src in unpiped:
        assert "DETACHED" in _facts(src)[0], src


def test_detached_reads_an_import_binding_of_pipe():
    """S144-P-1150: a stream name bound by an import is read through the name it imports.

    An import did not count as a binding, so ``from subprocess import PIPE as OUT`` then
    ``Popen(..., stdout=OUT)`` passed as DETACHED (only the bare name ``PIPE`` was matched): a piped
    child with no reader, the hang the class exists to rule out. And a function-level import of
    another name did not shadow a module ``out = PIPE``, so a DEVNULL stream was refused. An import
    binds its alias (or the first dotted part of a plain ``import``); it reads as piped when the
    imported name is ``PIPE``, whichever module it comes from (``asyncio.subprocess.PIPE`` is ``-1``
    too), and as not piped otherwise.
    """
    piped = (
        "import subprocess\nfrom subprocess import PIPE as OUT\ndef f():\n    subprocess.Popen(['x'], stdout=OUT)\n",
        "import subprocess\ndef f():\n    from subprocess import PIPE as out\n    subprocess.Popen(['x'], stdin=out)\n",
        "from asyncio.subprocess import PIPE as out\nfrom subprocess import Popen\nPopen(['x'], stderr=out)\n",
        # followed through another name
        "from subprocess import Popen, PIPE as P\nOUT = P\ndef f():\n    Popen(['x'], stderr=OUT)\n",
        # an import made through a global binds the module's name
        ("import subprocess\ndef setup():\n    global out\n    from subprocess import PIPE as out\n"
         "def f():\n    subprocess.Popen(['x'], stdout=out)\n"),
    )
    for src in piped:
        assert "DETACHED" not in _facts(src)[0], src
    unpiped = (
        "import subprocess\nfrom subprocess import DEVNULL as out\ndef f():\n    subprocess.Popen(['x'], stdout=out)\n",
        # a function-level import shadows the module's PIPE binding
        ("import subprocess\nout = subprocess.PIPE\ndef f():\n    from subprocess import DEVNULL as out\n"
         "    subprocess.Popen(['x'], stdout=out)\n"),
        ("import subprocess\nout = subprocess.PIPE\ndef f():\n    import os as out\n"
         "    subprocess.Popen(['x'], stdout=out)\n"),
        # an import of another name aliased PIPE elsewhere changes nothing for this name
        "import subprocess\nfrom subprocess import PIPE as other\nsubprocess.Popen(['x'], stdout=None)\n",
    )
    for src in unpiped:
        assert "DETACHED" in _facts(src)[0], src


def test_a_reap_or_stop_counts_only_on_the_spawned_handle():
    """S144-P-1142: WAITED / TERMINATED read the Popen's OWN handle, not any ``.wait(`` in the function.

    The detector accepted a method name anywhere in the enclosing function, so a piped handle that is
    never reaped passed as WAITED when the same function waited on an Event, a thread or another
    child, and as TERMINATED when it killed a different process.
    """
    other = ("import subprocess as sp, threading\ndef f(q):\n"
             "    ev = threading.Event()\n"
             "    p = sp.Popen(['x'], stdout=sp.PIPE)\n"
             "    ev.wait(1)\n    q.communicate()\n    q.kill()\n    ev.terminate()\n"
             "    return p.pid\n")
    assert _facts(other) == [set()]
    self_event = ("import subprocess\nclass C:\n    def go(self):\n"
                  "        p = subprocess.Popen(['x'], stdout=subprocess.PIPE)\n"
                  "        self._stop_event.wait(5)\n        return p\n")
    assert _facts(self_event) == [set()]
    # the shapes the handle legitimately takes still hold
    chained = "import subprocess\ndef f():\n    return subprocess.Popen(['x'], stdout=-1).wait(timeout=3)\n"
    assert "WAITED" in _facts(chained)[0]
    with_as = ("import subprocess\ndef f():\n"
               "    with subprocess.Popen(['x'], stdout=subprocess.PIPE) as p:\n"
               "        return p.communicate(timeout=3)\n")
    assert "WAITED" in _facts(with_as)[0]
    attr = ("import subprocess\nclass C:\n    def go(self):\n"
            "        self.p = subprocess.Popen(['x'], stdout=subprocess.PIPE)\n"
            "        self.p.kill()\n        self.p.wait(timeout=3)\n")
    assert {"WAITED", "TERMINATED", "OWNED"} <= _facts(attr)[0]
    walrus = ("import subprocess\ndef f():\n"
              "    if (p := subprocess.Popen(['x'], stdout=subprocess.PIPE)):\n"
              "        p.terminate()\n")
    assert "TERMINATED" in _facts(walrus)[0]
    annotated = ("import subprocess\ndef f():\n"
                 "    p: subprocess.Popen = subprocess.Popen(['x'], stdout=subprocess.PIPE)\n"
                 "    p.wait()\n")
    assert "WAITED" in _facts(annotated)[0]


def test_every_waited_or_terminated_row_reaps_its_own_handle():
    """Non-vacuity for S144-P-1142: the production rows that declare WAITED / TERMINATED exist and hold."""
    tree = _tree_facts()
    declared = {rel for rel, (classes, _r) in _ROWS.items() if {"WAITED", "TERMINATED"} & set(classes)}
    assert len(declared) >= 4
    for rel in declared:
        classes = set(_ROWS[rel][0]) & {"WAITED", "TERMINATED"}
        assert classes <= tree[rel][0], rel


def test_owned_needs_a_stop_on_the_same_attribute_in_the_class():
    """S144-P-1144: OWNED holds only when the owning class stops or reaps that same attribute.

    OWNED held for any attribute assignment, so a piped handle stored on ``self.p`` and never
    waited, terminated or killed by any method passed as owned. The stop may sit in any method of
    the class the spawn is in (module scope when there is no class), on the bound attribute itself.
    """
    spawn = "        self.p = subprocess.Popen(['x'], stdout=subprocess.PIPE)\n"
    head = "import subprocess\nclass C:\n    def go(self):\n" + spawn
    never = head + "    def close(self):\n        return self.p.pid\n"
    assert "OWNED" not in _facts(never)[0]
    other_attr = head + "    def close(self):\n        self.q.kill()\n        self.p.stdin.close()\n"
    assert "OWNED" not in _facts(other_attr)[0]
    other_class = head + "class D:\n    def close(self):\n        self.p.terminate()\n"
    assert "OWNED" not in _facts(other_class)[0]
    for stop in ("terminate()", "kill()", "wait(timeout=3)", "communicate(timeout=3)"):
        stopped = head + f"    def close(self):\n        self.p.{stop}\n"
        assert "OWNED" in _facts(stopped)[0], stop
    module = ("import subprocess\ndef go(state):\n    state.p = subprocess.Popen(['x'], stdout=-1)\n"
              "def stop(state):\n    state.p.kill()\n")
    assert "OWNED" in _facts(module)[0]


def test_every_owned_row_stops_its_own_attribute():
    """Non-vacuity for S144-P-1144: the production OWNED rows exist and their class stops the handle."""
    tree = _tree_facts()
    owned = {rel for rel, (classes, _r) in _ROWS.items() if "OWNED" in classes}
    assert len(owned) >= 2
    for rel in owned:
        assert "OWNED" in tree[rel][0], rel


def test_the_docstring_restates_no_count_of_the_rows() -> None:
    """S144-Q-187 slice 3: the docstring names ``_ROWS``, ``_SPAWN_ROW_COUNT`` and ``_REFERENCES``, and no count.

    The prose said "13 ``Popen`` calls in 13 production files" after S144-P-432 added the landing sampler's row and
    moved ``_SPAWN_ROW_COUNT`` from 13 to 14, and "which of five lifecycles" while
    ``test_rows_are_well_formed_and_reasoned`` knows four classes: counts the code holds, restated in prose that a lane
    adding a row does not edit (the S144-Q-140 / S144-Q-180 shape). No count is kept. The shared detector reads "13
    production files"; "13 ``Popen`` calls" passes it only through the code span, so ``Popen`` is a qualifier here.
    Pinned locally, because the shared detector does not read them: "<count> lifecycles", "<count> [bare] references",
    "<count> [named] rows", and since S144-Q-192 "<count> classes" and "<count> spawns" ("one row per <x>" is prose,
    not a count; the rule "A row may name two classes" became "several classes" for it).
    """
    doc = __doc__ or ""
    for name in ("``_ROWS``", "``_SPAWN_ROW_COUNT``", "``_REFERENCES``"):
        assert name in doc, f"the docstring must point at {name}, which holds the count"
    stale = beyond_kept(stale_counts(doc, qualifiers=("direct", "production", "``Popen``")), ())
    assert not stale, f"the docstring restates a count _ROWS / _SPAWN_ROW_COUNT already holds (drop it): {stale}"
    running = running_counts(doc)
    assert not running, f"the docstring carries a running count parenthetical (drop it, name the dict): {running}"
    # S144-Q-191: the shared shape reads "Two NAMED rows" and "two ``_ROWS`` rows" too.
    nouns = ("lifecycles?", "references?", "rows?", "class(?:es)?", "spawns?")
    local = local_counts(doc, nouns, ("bare", "named", "direct", "production", "``Popen``"))
    assert not local, f"the docstring restates a count of the classes, rows or references the code holds: {local}"
