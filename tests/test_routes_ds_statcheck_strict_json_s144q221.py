"""S144-R-37 slice (a), module 2 of 7 - /api/ds-statcheck serialises strictly.

Defect (measured 2026-11-12 at local main ``bbd3113ed``, research row
S144-R-37, slice landed as S144-Q-221): ``dashboard/routes_ds_statcheck.py``
serialised every reply in ``_send`` with ``json.dumps``' default
``allow_nan=True``. A non-finite engine number (``round(float(inf), 2)`` is
still ``inf``) reached the browser as a bare ``NaN`` / ``Infinity`` token,
which ``JSON.parse`` rejects, under a 200. The route also stored the payload
with ``_cache_put`` BEFORE ``_send`` serialised it, so a strict dump placed
only in ``_send`` would have answered the fixed 500 on every cache hit for the
whole TTL (and a payload that cannot serialise at all, a ``TypeError``, is
replayed that way today).

Contract pinned here:
  * a payload holding a non-finite float (in the headline dps or in the
    stat block) is the route's fixed 500 (``{"ok": false, "error":
    "internal error"}``, the outer guard), and that body parses strictly;
  * a payload that failed to serialise is never cached: a second identical
    request within the TTL computes again;
  * a finite payload is byte-identical to the permissive encoding, on the
    miss and on the cache hit;
  * every ``json.dumps`` call in the module passes ``allow_nan=False`` (the
    per-module half of the row's repo guard, which lands after module 7).

The engine is stubbed through ``_load_engine`` (the pattern of
tests/test_ds_statcheck_lookup_miss_no_echo_s144q55.py), so these tests pin
the transport, not DPS numbers (those are tests/test_routes_ds_statcheck.py).
"""
from __future__ import annotations

import ast
import json
import pathlib
import types

import pytest

from dashboard import routes_ds_statcheck as R

_MODULE = pathlib.Path(R.__file__)
_FIXED_500 = {"ok": False, "error": "internal error"}
_PATH = ("/api/ds-statcheck?champion=Caitlyn&mode=SR&level=11&items=3031"
         "&target_armor=80&target_mr=40&target_hp=2000&target_bonus_hp=500")


def _strict_loads(body: bytes):
    def _refuse(token: str):
        raise ValueError(f"non-finite token {token}")

    return json.loads(body.decode("utf-8"), parse_constant=_refuse)


class _FakeWFile:
    def __init__(self) -> None:
        self.chunks: list[bytes] = []

    def write(self, b: bytes) -> None:
        self.chunks.append(b)


class _FakeHandler:
    def __init__(self, path: str) -> None:
        self.path = path
        self.wfile = _FakeWFile()
        self.statuses: list[int] = []
        self.headers: dict[str, str] = {}

    def send_response(self, code: int) -> None:
        self.statuses.append(code)

    def send_header(self, k: str, v: str) -> None:
        self.headers[k] = v

    def end_headers(self) -> None:
        pass

    @property
    def body(self) -> bytes:
        return b"".join(self.wfile.chunks)


def _result(dps, ad=60.0, phase="mid"):
    stats = {"ad": ad, "ap": 0.0, "as": 0.7, "crit": 0.0, "hp": 1500.0,
             "mp": 400.0, "armor": 50.0, "mr": 40.0}
    return types.SimpleNamespace(
        stats=stats, weighted_dps=dps, phase=phase, champion_name="Caitlyn",
        avg_attack_dmg=50.0, raw_attack_dps=42.0,
        per_attack_on_hit_damage=0.0, mode_multiplier=1.0)


@pytest.fixture
def engine(monkeypatch):
    R._reset_caches()
    seen: list[str] = []
    box = {"res": _result(100.0)}

    def _dps(snap, **kw):
        seen.append(kw["champion_id"])
        return box["res"]

    monkeypatch.setattr(R, "_load_engine", lambda: (object(), _dps))
    # A module-local clock, never a process-wide stdlib fake: elapsed_ms is 0.
    monkeypatch.setattr(R, "time", types.SimpleNamespace(
        perf_counter=lambda: 5.0, monotonic=lambda: 1000.0))
    yield seen, box
    R._reset_caches()


def _serve(path: str = _PATH) -> _FakeHandler:
    h = _FakeHandler(path)
    R._serve_ds_statcheck(h)
    return h


_BAD = [float("nan"), float("inf"), float("-inf")]


@pytest.mark.parametrize("bad", _BAD)
def test_a_non_finite_dps_is_the_fixed_500(engine, bad) -> None:
    _seen, box = engine
    box["res"] = _result(bad)
    h = _serve()
    assert h.statuses == [500]
    assert _strict_loads(h.body) == _FIXED_500


@pytest.mark.parametrize("bad", _BAD)
def test_a_non_finite_stat_is_the_fixed_500(engine, bad) -> None:
    _seen, box = engine
    box["res"] = _result(100.0, ad=bad)
    h = _serve()
    assert h.statuses == [500]
    assert _strict_loads(h.body) == _FIXED_500


def test_a_non_finite_payload_is_not_cached(engine) -> None:
    seen, box = engine
    box["res"] = _result(float("nan"))
    first = _serve()
    assert first.statuses == [500]
    assert len(R._CACHE) == 0
    second = _serve()
    assert second.statuses == [500]
    assert len(seen) == 2, "the second request must compute, not replay"


def test_a_payload_that_cannot_serialise_is_not_cached(engine) -> None:
    """Same root cause, sibling shape: a non-JSON ``phase`` raises TypeError
    in the dump. The reply was already the fixed 500; the cache replayed it."""
    seen, box = engine
    box["res"] = _result(100.0, phase=object())
    first = _serve()
    assert first.statuses == [500]
    assert len(R._CACHE) == 0
    second = _serve()
    assert second.statuses == [500]
    assert len(seen) == 2, "the second request must compute, not replay"


def _want(cached: bool) -> dict:
    return {
        "ok": True,
        "champion": "Caitlyn",
        "inputs": {
            "target_armor": 80.0, "target_mr": 40.0, "target_hp": 2000.0,
            "target_bonus_hp": 500.0, "level": 11, "mode": "SR",
            "items": ["3031"], "armor_source": "override",
            "mr_source": "override",
        },
        "stats": {
            "ad": 60.0, "ap": 0.0, "attack_speed": 0.7, "crit_chance": 0.0,
            "hp": 1500.0, "mp": 400.0, "armor": 50.0, "mr": 40.0,
            "avg_attack_dmg": 50.0, "raw_attack_dps": 42.0,
            "per_attack_on_hit_damage": 0.0, "mode_multiplier": 1.0,
        },
        "dps": 100.0,
        "phase": "mid",
        "count": 12,
        "elapsed_ms": 0.0,
        "cached": cached,
    }


def test_a_finite_payload_is_byte_identical_on_miss_and_hit(engine) -> None:
    seen, _box = engine
    miss = _serve()
    assert miss.statuses == [200]
    assert miss.body == json.dumps(_want(False)).encode("utf-8")
    assert miss.headers["Content-Length"] == str(len(miss.body))
    hit = _serve()
    assert hit.statuses == [200]
    assert hit.body == json.dumps(_want(True)).encode("utf-8")
    assert hit.headers["Content-Length"] == str(len(hit.body))
    assert len(seen) == 1


def test_the_fixed_error_bodies_are_unchanged(engine) -> None:
    h = _serve("/api/ds-statcheck")
    assert h.statuses == [400]
    assert h.body == json.dumps(
        {"ok": False, "error": "champion required"}).encode("utf-8")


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
