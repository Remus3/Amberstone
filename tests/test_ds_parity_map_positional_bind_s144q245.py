"""S144-Q-245 - the parity map's raw-index argument bind is inert, and stays so.

``tools/ds_parity_map.build_map`` binds each positional argument of an engine
call to an engine parameter by its RAW index::

    for i, arg in enumerate(call.args):
        ...
        if i < len(params):
            carried[params[i]] = ...

``params`` is ``_params(engine)``: every signature name that does not start
with ``_``, keyword-only and variadic names included. That index is the true
binding only while three things hold for every engine call ``server.py``
makes:

  1. no positional argument is starred (``f(*xs)`` - its length is unknown, so
     every later argument's slot is unknown);
  2. the first N filtered names ARE the first N real positional parameters (an
     ``_underscore`` positional, or a keyword-only name, would shift the bind);
  3. a call passes no more positional arguments than the engine has
     positional parameters (the excess would land on keyword-only names).

Measured 2026-11-13 (s144 queue lane, cycle 333): 33 engine calls across the
``_POST_ROUTES`` handlers, 0 starred, 0 misaligned, 0 overflowing. The row is
CLOSED AS INERT rather than fixed, per its own acceptance. This guard is the
row's Reverses-if, made mechanical: if it goes red, the raw-index bind is
mis-attributing ``carried`` on a live route, and the fix is in
``build_map`` (bind against the real positional parameters, and stop binding
at the first starred argument), not in this test.
"""
from __future__ import annotations

import ast
import inspect

from tools import ds_parity_map


def _hazard(call: ast.Call, engine) -> str | None:
    """Why the raw-index bind of ``call`` against ``engine`` is unsound, or None."""
    if any(isinstance(arg, ast.Starred) for arg in call.args):
        return "starred positional argument"
    params = inspect.signature(engine).parameters.values()
    positional = [
        p.name for p in params
        if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)
    ]
    n = len(call.args)
    if n > len(positional):
        return f"{n} positional arguments, {len(positional)} positional parameters"
    filtered = ds_parity_map._params(engine)
    if filtered[:n] != positional[:n]:
        return f"raw index binds {filtered[:n]}, Python binds {positional[:n]}"
    return None


def _live_calls() -> list[tuple[str, str, ast.Call, object]]:
    server = ds_parity_map._server_module()
    tree = ast.parse(ds_parity_map.SERVER_PY.read_text(encoding="utf-8"))
    handlers = {
        node.name: node for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name.startswith("_route_")
    }
    out = []
    for route, handler_fn in server._POST_ROUTES.items():
        fn = handlers.get(handler_fn.__name__)
        if fn is None:
            continue
        for name, call in ds_parity_map._engine_calls(fn, server):
            out.append((route, name, call, getattr(server, name)))
    return out


def _call(src: str) -> ast.Call:
    node = ast.parse(src, mode="eval").body
    assert isinstance(node, ast.Call)
    return node


def _f(a, _b, c):
    return a, _b, c


def _g(a, *, k=None):
    return a, k


def _h(a, b, *rest, k=None):
    return a, b, rest, k


def test_live_engine_calls_exist() -> None:
    # An empty enumeration would pass the guard below vacuously.
    assert len(_live_calls()) >= 20


def test_no_live_engine_call_defeats_the_raw_index_bind() -> None:
    bad = [
        f"{route} -> {name}: {why}"
        for route, name, call, engine in _live_calls()
        if (why := _hazard(call, engine)) is not None
    ]
    assert bad == []


def test_hazard_flags_a_starred_argument() -> None:
    assert _hazard(_call("_h(x, *ys)"), _h) == "starred positional argument"


def test_hazard_flags_an_underscore_positional_shift() -> None:
    why = _hazard(_call("_f(x, y, z)"), _f)
    assert why is not None
    assert "['a', 'c']" in why


def test_hazard_flags_overflow_onto_keyword_only() -> None:
    why = _hazard(_call("_g(x, y)"), _g)
    assert why == "2 positional arguments, 1 positional parameters"


def test_hazard_passes_sound_binds() -> None:
    assert _hazard(_call("_f(x)"), _f) is None
    assert _hazard(_call("_g(x, k=y)"), _g) is None
    assert _hazard(_call("_h(x, y)"), _h) is None
