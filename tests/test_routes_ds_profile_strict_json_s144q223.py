"""S144-R-37 slice (a), module 4 of 7 - /api/ds-profile serialises strictly.

Defect (measured 2026-11-12 at local main ``bbd3113ed``, research row
S144-R-37, slice landed as S144-Q-223): ``dashboard/routes_ds_profile.py``
serialised every reply with ``json.dumps``' default ``allow_nan=True``. An
infinite scorer headline (``round(inf, 2)`` is still ``inf``; ``_pct`` caps
the ratio at 1.0, so the axis still reads pct 100) or a non-finite scaling
slope (``_trajectory`` maps NaN to EVEN without complaint) reached the browser
under a 200 as a bare ``Infinity`` / ``NaN`` token, which ``JSON.parse``
rejects. The miss path also stored the payload with ``_cache_put`` BEFORE it
serialised it (the order trap the row names for sweep and statcheck; profile
shares it), so a strict dump at the send alone would have answered the fixed
500 on every cache hit for the whole TTL.

Measured on the base, not changed here: a NaN or -inf headline already fails
inside ``_pct`` (``round`` of NaN / -inf raises) and is the route's 503
``DS engine compute failed`` - pinned below as unchanged.

Contract pinned here:
  * a payload holding a non-finite float (an infinite headline score, a
    non-finite scaling slope) is the route's fixed 500 (the outer guard's
    ``send_error`` envelope ``{"ok": false, "error": "ds-profile failed - see
    logs"}``), and that body parses strictly;
  * a payload that failed to serialise (non-finite, or a non-JSON value) is
    never cached: a second identical request within the TTL computes again;
  * a finite payload is byte-identical to the permissive encoding, on the
    miss and on the cache hit;
  * the fixed 400 / 503 / no_profile bodies are unchanged;
  * every ``json.dumps`` call in the module passes ``allow_nan=False`` (the
    per-module half of the row's repo guard, which lands after module 7).

The eight scorers are stubbed at the module's own ``_compute_results`` seam
and the leaguewide maxima at ``_axis_maxima`` (both looked up at call time),
so these tests pin the transport, not profile numbers (those are
tests/test_routes_ds_profile.py).
"""
from __future__ import annotations

import ast
import json
import pathlib
import types

import pytest

from dashboard import routes_ds_profile as R

_MODULE = pathlib.Path(R.__file__)
_FIXED_500 = {"ok": False, "error": "ds-profile failed - see logs"}
_PATH = "/api/ds-profile?champion=Vayne&mode=SR"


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


def _results(*, mobility=4.0, slope=0.5, empty=False):
    ns = types.SimpleNamespace
    spells = [] if empty else [ns(kind="DASH", weighted_units=1.0)]
    src = [] if empty else ["src"]
    zero = 0.0 if empty else None

    def v(x):
        return zero if empty else x

    return (
        ns(total_mobility_score=v(mobility), spells=spells),
        ns(total_sustain_score=v(2.0), spells=spells),
        ns(scaling_score=v(3.0), scaling_slope=v(slope), sources=src),
        ns(waveclear_score=v(5.0), top_kind="AOE", ranged_shove=True,
           sources=src),
        ns(threatrange_score=v(6.0), top_band="LONG", is_artillery=False,
           sources=src),
        ns(zonecontrol_score=v(7.0), top_kind="ZONE", controls_terrain=True,
           sources=src),
        ns(objdamage_score=v(8.0), top_kind="AUTO",
           pressures_structures=False, sources=src),
        ns(duel_score=v(9.0), top_kind="ONHIT", ramps=True, sources=src),
    )


@pytest.fixture
def engine(monkeypatch):
    R._reset_caches()
    calls: list[str] = []
    box = {"res": _results()}

    def _compute_results(champion, mode):
        calls.append(champion)
        return box["res"]

    monkeypatch.setattr(R, "_compute_results", _compute_results)
    monkeypatch.setattr(
        R, "_axis_maxima", lambda: {k: 10.0 for k, _ in R._AXIS_ORDER})
    # A module-local clock, never a process-wide stdlib fake: elapsed_ms is 0.
    monkeypatch.setattr(R, "time", types.SimpleNamespace(
        monotonic=lambda: 1000.0))
    yield calls, box
    R._reset_caches()


def _serve(path: str = _PATH) -> _StubHandler:
    h = _StubHandler(path)
    R._serve_ds_profile(h)
    return h


def test_an_infinite_headline_is_the_fixed_500(engine) -> None:
    _calls, box = engine
    box["res"] = _results(mobility=float("inf"))
    h = _serve()
    assert h.status == 500
    assert _strict_loads(h.body) == _FIXED_500


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_a_non_finite_scaling_slope_is_the_fixed_500(engine, bad) -> None:
    _calls, box = engine
    box["res"] = _results(slope=bad)
    h = _serve()
    assert h.status == 500
    assert _strict_loads(h.body) == _FIXED_500


@pytest.mark.parametrize("bad", [float("nan"), float("-inf")])
def test_a_nan_or_negative_infinite_headline_stays_the_503(engine,
                                                           bad) -> None:
    """Base behaviour, unchanged: ``_pct`` rounds the ratio and raises inside
    ``_compute``, which the compute guard answers as its fixed 503."""
    _calls, box = engine
    box["res"] = _results(mobility=bad)
    h = _serve()
    assert h.status == 503
    assert h.body == json.dumps(
        {"ok": False, "error": "DS engine compute failed"}).encode("utf-8")


def test_a_non_finite_payload_is_not_cached(engine) -> None:
    calls, box = engine
    box["res"] = _results(slope=float("nan"))
    first = _serve()
    assert first.status == 500
    assert len(R._CACHE) == 0
    second = _serve()
    assert second.status == 500
    assert len(calls) == 2, "the second request must compute, not replay"


def test_a_payload_that_cannot_serialise_is_not_cached(engine,
                                                       monkeypatch) -> None:
    """Same root cause, sibling shape: a non-JSON value raises TypeError in
    the dump. The scorers' fields are all coerced (float / str / bool), so
    this is driven at the ``_compute`` seam; the reply was already the fixed
    500, and the cache replayed it for the TTL."""
    computes: list[str] = []

    def _compute(champion, mode):
        computes.append(champion)
        return {"ok": True, "champion": champion, "mode": mode,
                "axes": [object()]}

    monkeypatch.setattr(R, "_compute", _compute)
    first = _serve()
    assert first.status == 500
    assert _strict_loads(first.body) == _FIXED_500
    assert len(R._CACHE) == 0
    second = _serve()
    assert second.status == 500
    assert len(computes) == 2, "the second request must compute, not replay"


def _want(cached: bool) -> dict:
    def axis(key, label, score, detail):
        pct = round(score * 10)
        tier = "HIGH" if pct >= 66 else "MED" if pct >= 33 else "LOW"
        return {"key": key, "label": label, "score": score, "pct": pct,
                "tier": tier, "detail": detail}

    scaling = axis("scaling", "Scaling", 3.0, "scales up")
    scaling.update(slope=0.5, trajectory="UP")
    waveclear = axis("waveclear", "Waveclear", 5.0, "AOE")
    waveclear["ranged_shove"] = True
    threat = axis("threatrange", "Range", 6.0, "long")
    threat["is_artillery"] = False
    zone = axis("zonecontrol", "Zone", 7.0, "zone")
    zone["controls_terrain"] = True
    obj = axis("objdamage", "Objective", 8.0, "auto")
    obj["pressures_structures"] = False
    duel = axis("extendedduel", "Duel", 9.0, "onhit")
    duel["ramps"] = True
    return {
        "ok": True,
        "champion": "Vayne",
        "mode": "SR",
        "axes": [axis("mobility", "Mobility", 4.0, "dash"),
                 axis("sustain", "Sustain", 2.0, "dash"),
                 scaling, waveclear, threat, zone, obj, duel],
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


def test_the_no_profile_body_is_unchanged(engine) -> None:
    _calls, box = engine
    box["res"] = _results(empty=True)
    h = _serve()
    assert h.status == 200
    assert h.body == json.dumps({
        "ok": False, "reason": "no_profile", "champion": "Vayne",
        "mode": "SR", "axes": [], "cached": False, "elapsed_ms": 0,
    }).encode("utf-8")


@pytest.mark.parametrize(("path", "want"), [
    ("/api/ds-profile", {"ok": False, "error": "champion param required"}),
    ("/api/ds-profile?champion=", {"ok": False,
                                   "error": "champion param required"}),
    ("/api/ds-profile?champion=Vayne&mode=URF",
     {"ok": False, "error": "unsupported mode",
      "supported": ["SR", "ARAM", "ARENA", "BRAWL"]}),
])
def test_the_fixed_400_bodies_are_unchanged(engine, path, want) -> None:
    h = _serve(path)
    assert h.status == 400
    assert h.body == json.dumps(want).encode("utf-8")


def test_the_compute_failure_body_is_unchanged(engine, monkeypatch) -> None:
    def _boom(champion, mode):
        raise RuntimeError("engine fell over")

    monkeypatch.setattr(R, "_compute_results", _boom)
    h = _serve()
    assert h.status == 503
    assert h.body == json.dumps(
        {"ok": False, "error": "DS engine compute failed"}).encode("utf-8")


def test_the_import_failure_body_is_unchanged(engine, monkeypatch) -> None:
    def _missing(champion, mode):
        raise ImportError("no engine")

    monkeypatch.setattr(R, "_compute_results", _missing)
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
