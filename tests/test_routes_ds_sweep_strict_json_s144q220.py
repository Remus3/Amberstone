"""S144-R-37 slice (a), module 1 of 7 - /api/ds-sweep serialises strictly.

Defect (measured 2026-11-12 at local main ``bbd3113ed``, research row
S144-R-37, slice landed as S144-Q-220): ``dashboard/routes_ds_sweep.py``
serialised every reply with ``json.dumps``' default ``allow_nan=True``. A
non-finite engine number (``round(float(nan), 2)`` is still ``nan``) reached
the browser as a bare ``NaN`` / ``Infinity`` token, which ``JSON.parse``
rejects, under a 200. Worse, the route cached the payload BEFORE it
serialised it, so a strict dump placed only at the send would have answered
the fixed 500 on every cache hit for the whole TTL.

Contract pinned here:
  * a payload holding a non-finite float is the route's fixed 500 (the
    ``send_error`` envelope), and that body parses strictly;
  * the failed payload is never cached: a second identical request within
    the TTL computes again;
  * a finite payload is byte-identical to the permissive encoding, on the
    miss and on the cache hit;
  * every ``json.dumps`` call in the module passes ``allow_nan=False`` (the
    per-module half of the row's repo guard, which lands after module 7).

The engine is stubbed, so these tests pin the transport, not DPS numbers
(those are tests/test_routes_ds_sweep.py).
"""
from __future__ import annotations

import ast
import json
import pathlib
import types

import pytest

from dashboard import routes_ds_sweep as rt

_MODULE = pathlib.Path(rt.__file__)
_FIXED_500 = {"ok": False, "error": "ds-sweep failed - see logs"}
_PATH = "/api/ds-sweep?champion=Caitlyn&axis=armor&item_ids=3031"


def _strict_loads(body: bytes):
    def _refuse(token: str):
        raise ValueError(f"non-finite token {token}")

    return json.loads(body.decode("utf-8"), parse_constant=_refuse)


class _Harness:
    def __init__(self, path: str) -> None:
        self.path = path
        self.status: int | None = None
        self.body: bytes = b""
        self.sends = 0

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.status = status
        self.body = body
        self.sends += 1


def _payload(dps: float) -> dict:
    return {"ok": True, "champion": "Caitlyn", "axis": "target_armor",
            "mode": "SR", "level": 11, "item_ids": ["3031"],
            "points": [{"x": 0.0, "dps": dps, "phase": "mid"}],
            "count": 1}


@pytest.fixture
def calls(monkeypatch):
    rt._reset_caches()
    seen: list[float] = []
    box = {"dps": 1.0}

    def _fake(champion, axis, item_ids, mode, level, max_v, step):
        seen.append(box["dps"])
        return _payload(box["dps"])

    monkeypatch.setattr(rt, "_compute", _fake)
    # A module-local clock, never a process-wide stdlib fake: elapsed_ms is 0.
    monkeypatch.setattr(rt, "time", types.SimpleNamespace(
        monotonic=lambda: 1000.0))
    yield seen, box
    rt._reset_caches()


def _serve(path: str = _PATH) -> _Harness:
    h = _Harness(path)
    rt._serve_ds_sweep(h)
    return h


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_a_non_finite_payload_is_the_fixed_500(calls, bad) -> None:
    _seen, box = calls
    box["dps"] = bad
    h = _serve()
    assert h.status == 500
    assert h.sends == 1
    assert _strict_loads(h.body) == _FIXED_500


def test_a_non_finite_payload_is_not_cached(calls) -> None:
    seen, box = calls
    box["dps"] = float("nan")
    first = _serve()
    assert first.status == 500
    assert len(rt._CACHE) == 0
    second = _serve()
    assert second.status == 500
    assert len(seen) == 2, "the second request must compute, not replay"


def test_a_finite_payload_is_byte_identical_on_miss_and_hit(calls) -> None:
    seen, _box = calls
    miss = _serve()
    want = dict(_payload(1.0), cached=False, elapsed_ms=0)
    assert miss.status == 200
    assert miss.body == json.dumps(want).encode("utf-8")
    hit = _serve()
    want_hit = dict(want, cached=True)
    assert hit.status == 200
    assert hit.body == json.dumps(want_hit).encode("utf-8")
    assert len(seen) == 1


def test_a_non_finite_engine_number_through_compute_is_the_fixed_500(
        monkeypatch) -> None:
    """The real ``_compute`` rounds the engine's weighted_dps; nan survives."""
    rt._reset_caches()
    from agents.daemon_slayer import dps_sweep

    point = types.SimpleNamespace(x=0.0, weighted_dps=float("nan"),
                                  phase="mid")
    result = types.SimpleNamespace(points=[point], level=11)
    monkeypatch.setattr(dps_sweep, "compute_dps_sweep",
                        lambda *a, **k: result)
    monkeypatch.setattr(rt, "_load_snapshot", dict)
    try:
        h = _serve()
    finally:
        rt._reset_caches()
    assert h.status == 500
    assert _strict_loads(h.body) == _FIXED_500


def _dumps_calls(tree: ast.AST) -> list[ast.Call]:
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        if (isinstance(fn, ast.Attribute) and fn.attr == "dumps"
                and isinstance(fn.value, ast.Name) and fn.value.id == "json"):
            out.append(node)
    return out


def _is_strict(call: ast.Call) -> bool:
    return any(
        kw.arg == "allow_nan" and isinstance(kw.value, ast.Constant)
        and kw.value.value is False
        for kw in call.keywords
    )


def test_every_json_dumps_in_the_module_is_strict() -> None:
    tree = ast.parse(_MODULE.read_text(encoding="utf-8"))
    found = _dumps_calls(tree)
    assert len(found) >= 1, "the scan found no json.dumps call at all"
    loose = [c.lineno for c in found if not _is_strict(c)]
    assert loose == [], f"json.dumps without allow_nan=False at lines {loose}"


def test_the_strict_scan_reads_a_permissive_call_as_loose() -> None:
    good = ast.parse("json.dumps(x, allow_nan=False)")
    bad = ast.parse("json.dumps(x)\njson.dumps(x, allow_nan=True)\n")
    assert [_is_strict(c) for c in _dumps_calls(good)] == [True]
    assert [_is_strict(c) for c in _dumps_calls(bad)] == [False, False]
