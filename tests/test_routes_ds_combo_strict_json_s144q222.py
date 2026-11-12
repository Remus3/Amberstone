"""S144-R-37 slice (a), module 3 of 7 - /api/ds-combo serialises strictly.

Defect (measured 2026-11-12 at local main ``bbd3113ed``, research row
S144-R-37, slice landed as S144-Q-222): ``dashboard/routes_ds_combo.py``
serialised every reply with ``json.dumps``' default ``allow_nan=True``. A
non-finite engine number (``round(float(inf), 1)`` is still ``inf``, and an
infinite ``total_mitigated`` makes the derived ``ttk.dps`` infinite) reached
the browser under a 200 as a bare ``NaN`` / ``Infinity`` token, which
``JSON.parse`` rejects. The miss path also stored the payload with
``_cache_put`` BEFORE it serialised it (the order trap the row names for
sweep and statcheck; combo shares it), so a strict dump at the send alone
would have answered the fixed 500 on every cache hit for the whole TTL, and a
payload that cannot serialise at all (a ``TypeError``) is replayed that way
today.

Contract pinned here:
  * a payload holding a non-finite float (in a hit, in the totals, or in the
    derived TTK block) is the route's fixed 500 (the outer guard's
    ``send_error`` envelope ``{"ok": false, "error": "ds-combo failed - see
    logs"}``), and that body parses strictly;
  * a payload that failed to serialise is never cached: a second identical
    request within the TTL computes again;
  * a finite payload is byte-identical to the permissive encoding, on the
    miss and on the cache hit;
  * the fixed 400 / 503 / empty_sequence bodies are unchanged;
  * every ``json.dumps`` call in the module passes ``allow_nan=False`` (the
    per-module half of the row's repo guard, which lands after module 7).

The engine is stubbed at ``agents.daemon_slayer.combo.compute_combo`` (the
route imports it inside ``_compute`` at call time), so these tests pin the
transport, not combo numbers (those are tests/test_routes_ds_combo.py).
"""
from __future__ import annotations

import ast
import json
import pathlib
import types

import pytest

from agents.daemon_slayer import combo as engine_combo
from dashboard import routes_ds_combo as R

_MODULE = pathlib.Path(R.__file__)
_FIXED_500 = {"ok": False, "error": "ds-combo failed - see logs"}
_PATH = ("/api/ds-combo?champion=Lux&level=11&items=3089&seq=Q,R"
         "&target_armor=40&target_mr=30&target_max_hp=2000&mode=SR")


def _strict_loads(body: bytes):
    def _refuse(token: str):
        raise ValueError(f"non-finite token {token}")

    return json.loads(body.decode("utf-8"), parse_constant=_refuse)


class _StubHandler:
    def __init__(self, path: str) -> None:
        self.path = path
        self.sends: list[tuple[int, bytes, str]] = []

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.sends.append((status, body, content_type))

    @property
    def status(self) -> int:
        assert len(self.sends) == 1, self.sends
        return self.sends[0][0]

    @property
    def body(self) -> bytes:
        assert len(self.sends) == 1, self.sends
        return self.sends[0][1]


def _hit(index: int, action: str, raw=240.0, mitigated=150.0,
         cumulative=150.0, note=""):
    return types.SimpleNamespace(
        index=index, action=action, ability_key=action, is_ability=True,
        form_name=f"{action} form", rank=4, t=0.25 * index, cast_time=0.25,
        cooldown_s=9.0, damage_type="MAGIC", raw=raw, mitigated=mitigated,
        cumulative=cumulative, status="ok", note=note)


def _result(*, raw=240.0, total_raw=480.0, total_mitigated=300.0,
            duration_s=0.5, note=""):
    return types.SimpleNamespace(
        champion="Lux", champion_name="Lux", level=11, mode="SR",
        sequence=["Q", "R"],
        hits=[_hit(0, "Q", raw=raw, note=note),
              _hit(1, "R", cumulative=300.0)],
        total_raw=total_raw, total_mitigated=total_mitigated,
        duration_s=duration_s, notes=["stub"])


@pytest.fixture
def engine(monkeypatch):
    R._reset_caches()
    calls: list[str] = []
    box = {"res": _result()}

    def _combo(champion, level, **kw):
        calls.append(champion)
        return box["res"]

    monkeypatch.setattr(engine_combo, "compute_combo", _combo)
    # A module-local clock, never a process-wide stdlib fake: elapsed_ms is 0.
    monkeypatch.setattr(R, "time", types.SimpleNamespace(time=lambda: 1000.0))
    yield calls, box
    R._reset_caches()


def _serve(path: str = _PATH) -> _StubHandler:
    h = _StubHandler(path)
    R._serve_ds_combo(h)
    return h


_BAD = [float("nan"), float("inf"), float("-inf")]


@pytest.mark.parametrize("bad", _BAD)
def test_a_non_finite_hit_is_the_fixed_500(engine, bad) -> None:
    _calls, box = engine
    box["res"] = _result(raw=bad)
    h = _serve()
    assert h.status == 500
    assert _strict_loads(h.body) == _FIXED_500


@pytest.mark.parametrize("bad", _BAD)
def test_a_non_finite_total_is_the_fixed_500(engine, bad) -> None:
    _calls, box = engine
    box["res"] = _result(total_raw=bad)
    h = _serve()
    assert h.status == 500
    assert _strict_loads(h.body) == _FIXED_500


def test_an_infinite_ttk_dps_is_the_fixed_500(engine) -> None:
    """A finite mitigated total over a zero-width float duration: the TTK
    block divides into ``dps`` = inf while every totals field is finite."""
    _calls, box = engine
    box["res"] = _result(duration_s=5e-324)
    h = _serve()
    assert h.status == 500
    assert _strict_loads(h.body) == _FIXED_500


def test_a_non_finite_payload_is_not_cached(engine) -> None:
    calls, box = engine
    box["res"] = _result(raw=float("nan"))
    first = _serve()
    assert first.status == 500
    assert len(R._CACHE) == 0
    second = _serve()
    assert second.status == 500
    assert len(calls) == 2, "the second request must compute, not replay"


def test_a_payload_that_cannot_serialise_is_not_cached(engine) -> None:
    """Same root cause, sibling shape: a non-JSON hit ``note`` raises
    TypeError in the dump. The reply was already the fixed 500; the cache
    replayed it for the TTL."""
    calls, box = engine
    box["res"] = _result(note=object())
    first = _serve()
    assert first.status == 500
    assert len(R._CACHE) == 0
    second = _serve()
    assert second.status == 500
    assert len(calls) == 2, "the second request must compute, not replay"


def _want_hit(index: int, action: str, cumulative: float) -> dict:
    return {
        "index": index, "action": action, "ability_key": action,
        "is_ability": True, "form_name": f"{action} form", "rank": 4,
        "t": 0.25 * index, "cast_time": 0.25, "cooldown_s": 9.0,
        "damage_type": "MAGIC", "raw": 240.0, "mitigated": 150.0,
        "cumulative": cumulative, "status": "ok", "note": "",
    }


def _want(cached: bool) -> dict:
    return {
        "ok": True,
        "champion": "Lux",
        "champion_name": "Lux",
        "level": 11,
        "mode": "SR",
        "sequence": ["Q", "R"],
        "hits": [_want_hit(0, "Q", 150.0), _want_hit(1, "R", 300.0)],
        "totals": {"total_raw": 480.0, "total_mitigated": 300.0,
                   "duration_s": 0.5},
        "ttk": {"available": True, "target_hp": 2000.0,
                "combo_mitigated": 300.0, "dps": 600.0,
                "rotations_to_kill": 7, "ttk_s": 3.33, "lethal": False},
        "notes": ["stub"],
        "count": 2,
        "cached": cached,
        "elapsed_ms": 0,
    }


def test_a_finite_payload_is_byte_identical_on_miss_and_hit(engine) -> None:
    calls, _box = engine
    miss = _serve()
    assert miss.status == 200
    assert miss.body == json.dumps(_want(False)).encode("utf-8")
    hit = _serve()
    assert hit.status == 200
    assert hit.body == json.dumps(_want(True)).encode("utf-8")
    assert len(calls) == 1


@pytest.mark.parametrize(("path", "status", "want"), [
    ("/api/ds-combo?seq=Q", 400,
     {"ok": False, "error": "champion param required"}),
    ("/api/ds-combo?champion=Lux", 400,
     {"ok": False, "error": "seq param required"}),
    ("/api/ds-combo?champion=Lux&seq=Q&mode=URF", 400,
     {"ok": False, "error": "unsupported mode",
      "supported": ["SR", "ARAM", "ARENA", "BRAWL"]}),
])
def test_the_fixed_error_bodies_are_unchanged(engine, path, status,
                                              want) -> None:
    h = _serve(path)
    assert h.status == status
    assert h.body == json.dumps(want).encode("utf-8")


def test_the_empty_sequence_body_is_unchanged(engine) -> None:
    h = _serve("/api/ds-combo?champion=Lux&seq=,,&target_max_hp=2000")
    assert h.status == 200
    assert h.body == json.dumps({
        "ok": False, "reason": "empty_sequence", "champion": "Lux",
        "hits": [],
        "totals": {"total_raw": 0.0, "total_mitigated": 0.0,
                   "duration_s": 0.0},
        "ttk": {"available": False, "target_hp": 2000.0,
                "combo_mitigated": 0.0, "dps": None,
                "rotations_to_kill": None, "ttk_s": None, "lethal": False},
        "count": 0, "elapsed_ms": 0, "cached": False,
    }).encode("utf-8")


def test_the_compute_failure_body_is_unchanged(engine, monkeypatch) -> None:
    def _boom(champion, level, **kw):
        raise RuntimeError("engine fell over")

    monkeypatch.setattr(engine_combo, "compute_combo", _boom)
    h = _serve()
    assert h.status == 503
    assert h.body == json.dumps(
        {"ok": False, "error": "DS engine compute failed"}).encode("utf-8")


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
