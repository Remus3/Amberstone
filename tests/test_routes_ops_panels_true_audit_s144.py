"""s144 true-audit of ``dashboard/routes_ops_panels.py`` - the four ``/api/ops/*`` poll routes.

ops.html polls all four every 30 s; the route caches each panel for ``_TTL`` (15 s). Findings, each pinned
red-first against the pre-audit module:

- S144-T-1429: the cache stamped and aged entries on ``time.time()``. A backward wall-clock step (NTP, a
  manual change, a VM resume) kept a stale panel alive for the size of the step - on a panel whose whole job
  is to show drift - and a forward step expired the cache early. The stamp never leaves the process, so it
  is ``time.monotonic()`` now.
- S144-T-1430: ``elapsed_ms`` was the difference of two ``time.time()`` reads, so a backward step during a
  compute reported a negative duration. It is ``time.perf_counter()`` now, floored at 0.
- S144-T-1431: a compute result that is not a dict was CACHED before ``dict(payload, cached=...)`` raised,
  so one bad result turned every request of the next 15 s into a logged traceback. It is checked before it
  is stored, degrades that one request and is never cached.
- S144-T-1432: ``json.dumps`` ran OUTSIDE the never-500 guard and non-strict. A NaN went out as the bare
  token ``NaN``, which the browser's ``res.json()`` rejects (the card read "unavailable - " plus the
  parser's own message), and a value json cannot encode (a Path, a set) escaped the route as a fixed 500 -
  both cached for 15 s. The payload is encoded strictly, inside the guard, BEFORE it is cached; a failure
  degrades that one request to the fixed ``ok: False`` payload at 200 and is never cached.
- S144-T-1433: the module docstring said "all three" panels; there are four routes.
"""
from __future__ import annotations

import json
import math
import time
from pathlib import Path

import pytest

from dashboard import routes_ops_panels as r

_KEYS = ("seam-map", "drift-strip", "gated-queue", "ingest-freshness")


class _H:
    """A ``_send`` sink standing in for the request handler."""

    def __init__(self) -> None:
        self.sent: list[tuple[int, bytes, str]] = []

    def _send(self, status: int, body: bytes, ctype: str) -> None:
        self.sent.append((status, body, ctype))


@pytest.fixture(autouse=True)
def _clean_cache():
    r._CACHE.clear()
    yield
    r._CACHE.clear()


def _serve(fn, key: str = "k") -> tuple[int, dict]:
    h = _H()
    r._serve(h, key, fn)
    assert len(h.sent) == 1, "exactly one answer per request"
    status, body, ctype = h.sent[0]
    assert ctype == "application/json"
    return status, json.loads(body.decode("utf-8"), parse_constant=_reject_constant)


def _reject_constant(name: str):
    raise AssertionError(f"non-strict JSON constant {name!r} in the body")


class _Counter:
    def __init__(self, payload) -> None:
        self.payload = payload
        self.calls = 0

    def __call__(self):
        self.calls += 1
        return self.payload


# --------------------------------------------------------------- characterization


def test_four_get_routes_and_no_post():
    paths = []
    for matcher, handler in r.GET_ROUTES:
        hit = [k for k in _KEYS if matcher(f"/api/ops/{k}")]
        assert len(hit) == 1
        paths.append(hit[0])
        assert callable(handler)
    assert sorted(paths) == sorted(_KEYS)
    assert r.POST_ROUTES == []


def test_a_fresh_entry_is_served_from_cache_and_marked():
    fn = _Counter({"ok": True, "v": 1})
    s1, p1 = _serve(fn)
    s2, p2 = _serve(fn)
    assert (s1, s2) == (200, 200)
    assert fn.calls == 1
    assert p1["cached"] is False and p2["cached"] is True
    assert p1["v"] == p2["v"] == 1
    assert isinstance(p1["elapsed_ms"], int) and isinstance(p2["elapsed_ms"], int)


def test_a_raising_compute_degrades_to_a_200_and_is_not_cached(caplog):
    calls = []

    def boom():
        calls.append(1)
        raise OSError("disk gone")

    s, p = _serve(boom)
    assert s == 200
    assert p["ok"] is False and p["reason"] == "panel computation failed"
    assert "disk gone" not in json.dumps(p)
    _serve(boom)
    assert len(calls) == 2, "a failure is never cached"


def test_an_ok_false_compute_payload_passes_through():
    s, p = _serve(_Counter({"ok": False, "reason": "doc not found"}))
    assert s == 200 and p["ok"] is False and p["reason"] == "doc not found"


def test_cache_keys_are_independent():
    a, b = _Counter({"ok": True, "v": "a"}), _Counter({"ok": True, "v": "b"})
    assert _serve(a, "a")[1]["v"] == "a"
    assert _serve(b, "b")[1]["v"] == "b"
    assert (a.calls, b.calls) == (1, 1)


def test_each_route_handler_serves_its_own_compute(monkeypatch):
    names = {
        "_serve_seam_map": "compute_seam_map",
        "_serve_drift_strip": "compute_drift_strip",
        "_serve_gated_queue": "compute_gated_queue",
        "_serve_ingest_freshness": "compute_ingest_freshness",
    }
    for handler_name, compute_name in names.items():
        monkeypatch.setattr(r.ops_panels, compute_name, lambda n=compute_name: {"ok": True, "src": n})
    for handler_name, compute_name in names.items():
        h = _H()
        getattr(r, handler_name)(h)
        assert json.loads(h.sent[0][1])["src"] == compute_name


# --------------------------------------------------------------- S144-T-1429


def test_a_forward_wall_clock_step_does_not_expire_a_fresh_entry(monkeypatch):
    fn = _Counter({"ok": True})
    _serve(fn)
    real = time.time
    monkeypatch.setattr(r.time, "time", lambda: real() + 3600.0)
    assert _serve(fn)[1]["cached"] is True
    assert fn.calls == 1


def test_a_backward_wall_clock_step_does_not_keep_an_expired_entry(monkeypatch):
    fn = _Counter({"ok": True})
    _serve(fn)
    real_mono, real_wall = time.monotonic, time.time
    monkeypatch.setattr(r.time, "monotonic", lambda: real_mono() + r._TTL + 1.0)
    monkeypatch.setattr(r.time, "time", lambda: real_wall() - 3600.0)
    assert _serve(fn)[1]["cached"] is False
    assert fn.calls == 2


def test_an_entry_expires_after_the_ttl_on_the_monotonic_clock(monkeypatch):
    fn = _Counter({"ok": True})
    _serve(fn)
    real_mono = time.monotonic
    monkeypatch.setattr(r.time, "monotonic", lambda: real_mono() + r._TTL - 1.0)
    assert _serve(fn)[1]["cached"] is True
    monkeypatch.setattr(r.time, "monotonic", lambda: real_mono() + r._TTL + 1.0)
    assert _serve(fn)[1]["cached"] is False
    assert fn.calls == 2


# --------------------------------------------------------------- S144-T-1430


def test_elapsed_ms_is_never_negative_across_a_backward_wall_step(monkeypatch):
    real_wall = time.time

    def stepping():
        # The wall clock jumps back an hour while the panel computes.
        monkeypatch.setattr(r.time, "time", lambda: real_wall() - 3600.0)
        return {"ok": True}

    _s, p = _serve(stepping)
    assert p["elapsed_ms"] >= 0


def test_elapsed_ms_is_measured_on_perf_counter(monkeypatch):
    seq = iter([10.0, 12.5])
    monkeypatch.setattr(r.time, "perf_counter", lambda: next(seq))
    _s, p = _serve(_Counter({"ok": True}))
    assert p["elapsed_ms"] == 2500


def test_elapsed_ms_is_floored_at_zero_if_the_timer_reads_backwards(monkeypatch):
    seq = iter([100.0, 99.0])
    monkeypatch.setattr(r.time, "perf_counter", lambda: next(seq))
    _s, p = _serve(_Counter({"ok": True}))
    assert p["elapsed_ms"] == 0


# --------------------------------------------------------------- S144-T-1431


@pytest.mark.parametrize("bad", [None, ["ok"], "ok", 3, (("ok", True),)], ids=repr)
def test_a_non_dict_result_degrades_and_is_never_cached(bad):
    fn = _Counter(bad)
    s, p = _serve(fn)
    assert s == 200 and p["ok"] is False and p["reason"] == "panel computation failed"
    assert r._CACHE == {}
    good = _Counter({"ok": True, "v": 2})
    fn.payload = good.payload
    s2, p2 = _serve(fn)
    assert s2 == 200 and p2 == {**good.payload, "cached": False, "elapsed_ms": p2["elapsed_ms"]}
    assert fn.calls == 2


# --------------------------------------------------------------- S144-T-1432


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf], ids=repr)
def test_a_non_finite_float_never_reaches_the_wire_and_is_not_cached(bad):
    fn = _Counter({"ok": True, "rows": [{"v": bad}]})
    s, p = _serve(fn)
    assert s == 200 and p["ok"] is False and p["reason"] == "panel computation failed"
    assert r._CACHE == {}
    _serve(fn)
    assert fn.calls == 2


@pytest.mark.parametrize("bad", [Path("x"), {1, 2}, object()], ids=lambda v: type(v).__name__)
def test_an_unencodable_value_is_a_degraded_200_not_a_500(bad):
    fn = _Counter({"ok": True, "v": bad})
    s, p = _serve(fn)
    assert s == 200 and p["ok"] is False and p["reason"] == "panel computation failed"
    assert r._CACHE == {}


def test_the_cached_entry_is_a_snapshot_not_the_computes_own_dict():
    shared = {"ok": True, "v": 1}
    _serve(_Counter(shared))
    shared["v"] = 99
    shared["extra"] = "late"
    _s, p = _serve(_Counter({"ok": True, "v": -1}))
    assert p["cached"] is True and p["v"] == 1 and "extra" not in p


def test_the_degraded_body_carries_no_exception_text_but_the_log_does(caplog):
    def boom():
        raise ValueError("secret-ish detail <repo>/x")

    caplog.set_level("DEBUG", logger=r.log.name)
    _s, p = _serve(boom, "seam-map")
    body = json.dumps(p)
    assert "secret-ish" not in body and "<repo>" not in body
    recs = [rec for rec in caplog.records if rec.name == r.log.name]
    assert recs, "the raw cause is logged, never swallowed"
    assert any(rec.exc_info and rec.exc_info[0] is ValueError for rec in recs)
    assert any("seam-map" in rec.getMessage() for rec in recs)


# --------------------------------------------------------------- S144-T-1433


def test_docstring_counts_four_routes():
    doc = r.__doc__ or ""
    assert "All three" not in doc and "all three" not in doc
    assert len(r.GET_ROUTES) == 4
