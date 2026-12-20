"""S144-R-37 slice (a), module 5 of 7 - /api/ds-relscore serialises strictly.

Defect (measured 2026-11-12 at local main ``bbd3113ed``, research row
S144-R-37, slice landed as S144-Q-224): ``dashboard/routes_ds_relscore.py``
serialised every reply with ``json.dumps``' default ``allow_nan=True``. The
S144-T-680 sanitiser drops a ranker row whose ``delta_dps`` is not finite,
but two engine-reachable values still reached the browser under a 200 as a
bare ``NaN`` / ``Infinity`` token, which ``JSON.parse`` rejects:

  * ``score_pct`` overflows: with a subnormal positive top delta (``5e-324``)
    and a finite negative row, ``delta / top * 100`` is ``-inf`` and
    ``round(-inf, 1)`` is still ``-inf``;
  * the auto-resolved target resists: ``round(nan, 1)`` is ``nan``, and the
    ``build_full`` answer carries the same ``target`` block.

The miss path also stored the payload with ``_cache_put`` BEFORE it
serialised it (the order trap the row names for sweep and statcheck;
relscore shares it), so a strict dump at the send alone would have answered
the fixed 500 on every cache hit for the whole TTL - and a non-JSON value
was already replayed that way.

Contract pinned here:
  * a payload holding a non-finite float is the route's fixed 500 (the
    outer guard's ``send_error`` envelope ``{"ok": false, "error":
    "ds-relscore failed - see logs"}``), and that body parses strictly;
  * a payload that failed to serialise (non-finite, or a non-JSON value) is
    never cached: a second identical request within the TTL computes again;
  * a finite payload (ranked and ``build_full``) is byte-identical to the
    permissive encoding, on the miss and on the cache hit;
  * the fixed 400 / 503 bodies are unchanged;
  * every ``json.dumps`` call in the module passes ``allow_nan=False`` (the
    per-module half of the row's repo guard, which lands after module 7).

The snapshot, the resist curve and the ranker are stubbed at the module's
own seams (``_get_snapshot``, ``_resolve_target``, and
``agents.daemon_slayer.rank.rank_items``, all looked up at call time), so
these tests pin the transport, not ranking numbers (those are
tests/test_routes_ds_relscore.py and its siblings).
"""
from __future__ import annotations

import ast
import json
import pathlib
import types

import pytest

import agents.daemon_slayer.rank as rank_mod
from dashboard import routes_ds_relscore as R

_MODULE = pathlib.Path(R.__file__)
_FIXED_500 = {"ok": False, "error": "ds-relscore failed - see logs"}
_PATH = "/api/ds-relscore?champion=Caitlyn&mode=SR&level=11"
_SIX = "3031,3036,3006,3072,3094,3033"
_TARGET = {"armor": 80.0, "mr": 52.0, "level": 11, "mode": "SR"}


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


def _row(item_id: str, delta: float, gold: int = 1000):
    return types.SimpleNamespace(item_id=item_id, item_name=f"Item {item_id}",
                                 delta_dps=delta, gold=gold)


@pytest.fixture
def engine(monkeypatch):
    R._reset_caches()
    box = {
        "rows": [_row("3031", 200.0, 3450), _row("3036", 150.0, 3000)],
        "target": dict(_TARGET),
    }
    calls = {"rank": 0, "target": 0}
    ids = ("3031", "3036", "3006", "3072", "3094", "3033")
    snapshot = types.SimpleNamespace(champions={"Caitlyn": object()},
                                     items={i: object() for i in ids})

    def _rank_items(*_a, **_kw):
        calls["rank"] += 1
        return types.SimpleNamespace(ranked=list(box["rows"]))

    def _resolve_target(mode, level):
        calls["target"] += 1
        return dict(box["target"])

    monkeypatch.setattr(R, "_get_snapshot", lambda: snapshot)
    monkeypatch.setattr(R, "_resolve_target", _resolve_target)
    monkeypatch.setattr(rank_mod, "rank_items", _rank_items)
    # A module-local clock, never a process-wide stdlib fake: elapsed_ms is 0.
    monkeypatch.setattr(R, "time",
                        types.SimpleNamespace(monotonic=lambda: 1000.0))
    yield calls, box
    R._reset_caches()


def _serve(path: str = _PATH) -> _StubHandler:
    h = _StubHandler(path)
    R._serve_ds_relscore(h)
    return h


def test_an_overflowing_score_pct_is_the_fixed_500(engine) -> None:
    """Engine-reachable: every delta is finite (so the S144-T-680 filter keeps
    both rows), but a subnormal top delta makes ``score_pct`` ``-inf``."""
    _calls, box = engine
    box["rows"] = [_row("3031", 5e-324), _row("3036", -1.0)]
    h = _serve()
    assert h.status == 500
    assert _strict_loads(h.body) == _FIXED_500


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
@pytest.mark.parametrize("path", [_PATH, _PATH + "&items=" + _SIX],
                         ids=["ranked", "build_full"])
def test_a_non_finite_target_resist_is_the_fixed_500(engine, bad,
                                                     path) -> None:
    _calls, box = engine
    box["target"]["mr"] = bad
    h = _serve(path)
    assert h.status == 500
    assert _strict_loads(h.body) == _FIXED_500


def test_a_non_finite_payload_is_not_cached(engine) -> None:
    calls, box = engine
    box["target"]["armor"] = float("nan")
    first = _serve()
    assert first.status == 500
    assert len(R._CACHE) == 0
    second = _serve()
    assert second.status == 500
    assert calls["rank"] == 2, "the second request must compute, not replay"


def test_a_payload_that_cannot_serialise_is_not_cached(engine,
                                                       monkeypatch) -> None:
    """Same root cause, sibling shape: a non-JSON value raises TypeError in
    the dump. The ranker's fields are coerced (float / int / str ids), so
    this is driven at the ``_compute`` seam; the reply was already the fixed
    500, and the cache replayed it for the TTL."""
    computes: list[str] = []

    def _compute(champion, mode, items, level):
        computes.append(champion)
        return {"ok": True, "champion": champion, "target": dict(_TARGET),
                "rows": [object()], "count": 1}

    monkeypatch.setattr(R, "_compute", _compute)
    first = _serve()
    assert first.status == 500
    assert _strict_loads(first.body) == _FIXED_500
    assert len(R._CACHE) == 0
    second = _serve()
    assert second.status == 500
    assert len(computes) == 2, "the second request must compute, not replay"


def test_a_finite_payload_is_byte_identical_on_miss_and_hit(engine) -> None:
    calls, _box = engine
    want = {
        "ok": True,
        "champion": "Caitlyn",
        "target": dict(_TARGET),
        "rows": [
            {"item_id": "3031", "name": "Item 3031", "delta_dps": 200.0,
             "score_pct": 100.0, "gold": 3450},
            {"item_id": "3036", "name": "Item 3036", "delta_dps": 150.0,
             "score_pct": 75.0, "gold": 3000},
        ],
        "count": 2,
    }
    miss = _serve()
    assert miss.status == 200
    assert miss.body == json.dumps(
        {**want, "cached": False, "elapsed_ms": 0}).encode("utf-8")
    hit = _serve()
    assert hit.status == 200
    assert hit.body == json.dumps(
        {**want, "cached": True, "elapsed_ms": 0}).encode("utf-8")
    assert calls["rank"] == 1


def test_the_build_full_body_is_unchanged_and_cached(engine) -> None:
    calls, _box = engine
    want = {"ok": False, "reason": "build_full", "champion": "Caitlyn",
            "target": dict(_TARGET), "rows": [], "count": 0}
    path = _PATH + "&items=" + _SIX
    miss = _serve(path)
    assert miss.status == 200
    assert miss.body == json.dumps(
        {**want, "cached": False, "elapsed_ms": 0}).encode("utf-8")
    hit = _serve(path)
    assert hit.body == json.dumps(
        {**want, "cached": True, "elapsed_ms": 0}).encode("utf-8")
    assert calls["target"] == 1
    assert calls["rank"] == 0


def test_the_no_rows_body_is_unchanged(engine) -> None:
    _calls, box = engine
    box["rows"] = [_row("3031", float("nan"))]
    h = _serve()
    assert h.status == 200
    assert h.body == json.dumps({
        "ok": False, "reason": "no_rows", "champion": "Caitlyn",
        "target": dict(_TARGET), "rows": [], "count": 0,
        "cached": False, "elapsed_ms": 0,
    }).encode("utf-8")


@pytest.mark.parametrize(("path", "want"), [
    ("/api/ds-relscore", {"ok": False, "error": "champion param required"}),
    ("/api/ds-relscore?champion=", {"ok": False,
                                    "error": "champion param required"}),
    ("/api/ds-relscore?champion=Caitlyn&mode=URF",
     {"ok": False, "error": "unsupported mode",
      "supported": ["SR", "ARAM", "ARENA", "BRAWL"]}),
    ("/api/ds-relscore?champion=Caitlyn&items=" + ",".join(["1"] * 17),
     {"ok": False, "error": "too many items"}),
    ("/api/ds-relscore?champion=NotAChamp",
     {"ok": False, "error": "unknown champion"}),
    ("/api/ds-relscore?champion=Caitlyn&items=zzz",
     {"ok": False, "error": "unknown item"}),
])
def test_the_fixed_400_bodies_are_unchanged(engine, path, want) -> None:
    h = _serve(path)
    assert h.status == 400
    assert h.body == json.dumps(want).encode("utf-8")


def test_the_compute_failure_body_is_unchanged(engine, monkeypatch) -> None:
    def _boom(*_a, **_kw):
        raise RuntimeError("engine fell over")

    monkeypatch.setattr(rank_mod, "rank_items", _boom)
    h = _serve()
    assert h.status == 503
    assert h.body == json.dumps(
        {"ok": False, "error": "DS engine compute failed"}).encode("utf-8")


def test_the_import_failure_body_is_unchanged(engine, monkeypatch) -> None:
    def _missing():
        raise ImportError("no engine")

    monkeypatch.setattr(R, "_get_snapshot", _missing)
    h = _serve()
    assert h.status == 503
    assert h.body == json.dumps(
        {"ok": False, "error": "DS engine unavailable"}).encode("utf-8")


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
