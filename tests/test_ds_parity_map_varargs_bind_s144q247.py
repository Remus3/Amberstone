"""S144-Q-247 - the parity map binds positional arguments the way Python does.

``tools/ds_parity_map.build_map`` used to bind positional argument ``i`` of an
engine call to ``_params(engine)[i]``: the underscore-filtered signature list,
keyword-only and variadic names included. That raw index is Python's binding
only while every engine is a plain ``f(a, b, c)``. It is wrong three ways, all
inert on the live server today (S144-Q-245 measured 33 calls, 0 hazards):

  * a ``*args`` engine: the excess past the positional parameters lands on
    the keyword-only names that follow ``*args`` instead of on ``*args``;
  * an ``_underscore`` positional: every later argument shifts one name left;
  * a starred argument: every later slot is unknown, yet it was bound anyway.

Each case below drives ``build_map`` itself over a synthetic server, so the
assertion is on the map a caller reads (``carried`` / ``unreachable``), not on
a helper. The before/after pair the row asks for is these tests red on the
base and green on the fix. The live calls are checked against Python's own
binder (``inspect.Signature.bind_partial``) as an independent oracle.
"""
from __future__ import annotations

import ast
import inspect
import types
from pathlib import Path

import pytest

from tools import ds_parity_map

_ENGINE_MODULE = "agents.daemon_slayer.fake_engine_s144q247"


def _eng_var(a, b, *rest, k=None):
    return a, b, rest, k


def _eng_under(a, _b, c):
    return a, _b, c


def _eng_kwonly(a, *, k=None):
    return a, k


def _route_x(body):
    return body


_ENGINES = {
    "eng_var": _eng_var,
    "eng_under": _eng_under,
    "eng_kwonly": _eng_kwonly,
}


def _map_for(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, body: str) -> dict:
    """Run build_map over one synthetic route whose handler body is ``body``."""
    server = types.ModuleType("fake_server_s144q247")
    for name, fn in _ENGINES.items():
        engine = types.FunctionType(fn.__code__, fn.__globals__, name,
                                    fn.__defaults__, fn.__closure__)
        engine.__kwdefaults__ = fn.__kwdefaults__
        engine.__module__ = _ENGINE_MODULE
        setattr(server, name, engine)
    server._POST_ROUTES = {"/x": _route_x}
    src = tmp_path / "server.py"
    src.write_text("def _route_x(body):\n" + "".join(
        f"    {line}\n" for line in body.strip().splitlines()), encoding="utf-8")
    monkeypatch.setattr(ds_parity_map, "_server_module", lambda: server)
    monkeypatch.setattr(ds_parity_map, "SERVER_PY", src)
    return ds_parity_map.build_map()["/x"]


def test_excess_positionals_bind_to_star_args_not_keyword_only(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    entry = _map_for(monkeypatch, tmp_path, """
return eng_var(_opt_str(body, "ka"), _opt_str(body, "kb"), _opt_str(body, "kc"), _opt_str(body, "kd"))
""")
    # Python: a <- ka, b <- kb, rest <- (kc, kd); k is never set positionally.
    assert entry["carried"] == {"a": "ka", "b": "kb", "rest": "kc"}
    assert entry["unreachable"] == ["k"]
    assert entry["dropped"] == []


def test_a_single_excess_positional_binds_to_star_args(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    entry = _map_for(monkeypatch, tmp_path, """
return eng_var(_opt_str(body, "ka"), _opt_str(body, "kb"), _opt_str(body, "kz"), k=_opt_str(body, "kk"))
""")
    assert entry["carried"] == {"a": "ka", "b": "kb", "rest": "kz", "k": "kk"}
    assert entry["unreachable"] == []


def test_an_underscore_positional_does_not_shift_later_arguments(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    entry = _map_for(monkeypatch, tmp_path, """
return eng_under(_opt_str(body, "ka"), _opt_str(body, "kb"), _opt_str(body, "kc"))
""")
    # kb binds to the private _b (not mapped); kc binds to c.
    assert entry["carried"] == {"a": "ka", "c": "kc"}
    assert entry["dropped"] == []


def test_a_starred_argument_unbinds_every_later_positional_slot(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    entry = _map_for(monkeypatch, tmp_path, """
xs = [_opt_str(body, "kx")]
return eng_var(_opt_str(body, "ka"), *xs, _opt_str(body, "kd"))
""")
    # xs may fill b, or b and rest, or nothing: no slot past it is known.
    assert entry["carried"] == {"a": "ka"}
    assert entry["unreachable"] == ["b", "rest", "k"]
    # The keys still reach the engine, so neither is reported dropped.
    assert entry["dropped"] == []


def test_a_starred_argument_past_the_positionals_all_lands_on_star_args(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    entry = _map_for(monkeypatch, tmp_path, """
xs = [_opt_str(body, "kx")]
return eng_var(_opt_str(body, "ka"), _opt_str(body, "kb"), *xs, _opt_str(body, "kd"))
""")
    # a and b are filled, so the star and everything after it go to rest.
    assert entry["carried"] == {"a": "ka", "b": "kb", "rest": "kd"}
    assert entry["unreachable"] == ["k"]


def test_overflow_with_no_star_args_never_lands_on_a_keyword_only_name(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    entry = _map_for(monkeypatch, tmp_path, """
return eng_kwonly(_opt_str(body, "ka"), _opt_str(body, "kb"))
""")
    # Python raises TypeError on this call; k is not bound by it either way.
    assert entry["carried"] == {"a": "ka"}
    assert entry["unreachable"] == ["k"]


def _oracle(n: int, engine: object) -> list[str | None] | None:
    """Python's own binding of ``n`` positional arguments, or None if it refuses."""
    sig = inspect.signature(engine)
    try:
        bound = sig.bind_partial(*range(n)).arguments
    except TypeError:
        return None
    out: list[str | None] = [None] * n
    for name, value in bound.items():
        for i in value if sig.parameters[name].kind is inspect.Parameter.VAR_POSITIONAL else (value,):
            out[i] = None if name.startswith("_") else name
    return out


@pytest.mark.parametrize(("src", "engine"), [
    ("f(x, y, z, w)", _eng_var),
    ("f(x, y, z)", _eng_var),
    ("f(x)", _eng_var),
    ("f(x, y, z)", _eng_under),
    ("f(x)", _eng_kwonly),
])
def test_positional_slots_match_pythons_binder(src: str, engine: object) -> None:
    call = ast.parse(src, mode="eval").body
    assert isinstance(call, ast.Call)
    assert ds_parity_map._positional_slots(call, engine) == _oracle(len(call.args), engine)


def test_an_unreadable_signature_binds_nothing() -> None:
    def no_sig(*args):
        return args

    no_sig.__signature__ = "not a signature"  # inspect.signature raises TypeError
    call = ast.parse("f(x, y)", mode="eval").body
    assert isinstance(call, ast.Call)
    assert ds_parity_map._positional_slots(call, no_sig) == [None, None]


def test_every_live_engine_call_binds_as_python_does() -> None:
    server = ds_parity_map._server_module()
    tree = ast.parse(ds_parity_map.SERVER_PY.read_text(encoding="utf-8"))
    handlers = {
        node.name: node for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name.startswith("_route_")
    }
    checked = 0
    bad = []
    for route, handler_fn in server._POST_ROUTES.items():
        fn = handlers.get(handler_fn.__name__)
        if fn is None:
            continue
        for name, call in ds_parity_map._engine_calls(fn, server):
            engine = getattr(server, name)
            if any(isinstance(a, ast.Starred) for a in call.args):
                continue  # covered by the S144-Q-245 guard (0 live today)
            checked += 1
            got = ds_parity_map._positional_slots(call, engine)
            want = _oracle(len(call.args), engine)
            if got != want:
                bad.append(f"{route} -> {name}: map {got}, Python {want}")
    # An empty enumeration would pass vacuously.
    assert checked >= 20
    assert bad == []
