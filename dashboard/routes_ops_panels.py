# arch: ops panels backend (seam map / drift strip / gated queue) | section=dashboard | frozen=no
"""GET /api/ops/{seam-map,drift-strip,gated-queue} - ADDENDUM A concepts 3/4/5,
plus GET /api/ops/ingest-freshness (Y-08 match-ingest freshness card).

Thin dashboard wire over ``core.ops_panels``. NO compute lives here: every
number is derived in that module so it stays testable without a server, and
this file only parses nothing, caches briefly and serialises.

All four are cheap disk reads, but ``web/ops.html`` polls them every 30 s, so
each response is cached for ``_TTL`` seconds. The cache is deliberately short:
these panels exist to show DRIFT, and a long TTL would make the panel itself a
source of staleness - the exact failure it is meant to surface.

Fail-soft contract, matching the sibling route modules: every request gets
exactly one HTTP 200 with a strict-JSON body. A compute that raises, returns
something other than a dict, or returns a value strict JSON cannot carry (a
NaN / inf, a Path, a set) degrades THAT request to the fixed
``{"ok": false, "reason": "panel computation failed"}`` - the cause is logged
with its traceback, never put in the body - and is never cached, so the next
poll recomputes. A compute that itself reports ``ok: False`` (a missing file)
passes through and is cached like any other answer. One broken data source
degrades one card instead of blanking the dashboard.

s144 true-audit (tests/test_routes_ops_panels_true_audit_s144.py): the TTL
runs on ``time.monotonic()`` (S144-T-1429), ``elapsed_ms`` on
``time.perf_counter()`` floored at 0 (S144-T-1430), a non-dict result is never
cached (S144-T-1431), and the body is encoded strictly inside the guard before
anything is cached (S144-T-1432).
"""
from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable

from dashboard._dispatch import equals

from core import ops_panels

log = logging.getLogger(__name__)

_TTL = 15.0
# key -> (stamped at, on time.monotonic; a top-level copy of the compute's
# dict, already proven strict-JSON-encodable, without the per-request cached /
# elapsed_ms fields). An entry is never mutated after insert, so a reader may
# use it after releasing the lock. The keys are the four literals below, so
# the cache is bounded by construction.
_CACHE: dict[str, tuple[float, dict]] = {}
_CACHE_LOCK = threading.Lock()

_FAILED_REASON = "panel computation failed"


def _elapsed_ms(t0: float) -> int:
    """Whole milliseconds since ``t0`` on ``perf_counter``, never negative."""
    return max(0, int((time.perf_counter() - t0) * 1000))


def _encode(payload: dict) -> bytes:
    """Strict JSON bytes; a NaN / inf raises ValueError, an unencodable value TypeError."""
    return json.dumps(payload, allow_nan=False).encode("utf-8")


def _cache_get(key: str, now: float) -> dict | None:
    """The cached payload for ``key`` while younger than ``_TTL``, else None."""
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
    if hit is not None and now - hit[0] < _TTL:
        return hit[1]
    return None


def _build(key: str, fn: Callable[[], object], t0: float) -> bytes:
    """The response body for one request; raises on any compute fault.

    Two requests that miss at once both compute and the later store wins:
    the computes are cheap, read-only disk reads, so no single-flight lock.
    """
    now = time.monotonic()
    hit = _cache_get(key, now)
    if hit is not None:
        return _encode(dict(hit, cached=True, elapsed_ms=_elapsed_ms(t0)))
    payload = fn()
    if not isinstance(payload, dict):
        raise TypeError(f"{key} compute returned {type(payload).__name__}, not a dict")
    snapshot = dict(payload)
    # Encoded BEFORE the store, so a body strict JSON cannot carry raises
    # into the degraded answer and is never cached.
    body = _encode(dict(snapshot, cached=False, elapsed_ms=_elapsed_ms(t0)))
    with _CACHE_LOCK:
        _CACHE[key] = (now, snapshot)
    return body


def _serve(h, key: str, fn: Callable[[], object]) -> None:
    """Answer one panel GET: always 200, strict JSON, degraded on any fault."""
    t0 = time.perf_counter()
    try:
        body = _build(key, fn, t0)
    except Exception:  # never 500 a panel; the cause is logged with its traceback
        log.exception("ops panel %s failed", key)
        body = _encode({"ok": False, "reason": _FAILED_REASON,
                        "elapsed_ms": _elapsed_ms(t0)})
    h._send(200, body, "application/json")


def _serve_seam_map(h) -> None:
    """GET /api/ops/seam-map."""
    _serve(h, "seam-map", ops_panels.compute_seam_map)


def _serve_drift_strip(h) -> None:
    """GET /api/ops/drift-strip."""
    _serve(h, "drift-strip", ops_panels.compute_drift_strip)


def _serve_gated_queue(h) -> None:
    """GET /api/ops/gated-queue."""
    _serve(h, "gated-queue", ops_panels.compute_gated_queue)


def _serve_ingest_freshness(h) -> None:
    """GET /api/ops/ingest-freshness (Y-08) - read-only; no retry/give-up POST."""
    _serve(h, "ingest-freshness", ops_panels.compute_ingest_freshness)


GET_ROUTES = [
    (equals("/api/ops/seam-map"), _serve_seam_map),
    (equals("/api/ops/drift-strip"), _serve_drift_strip),
    (equals("/api/ops/gated-queue"), _serve_gated_queue),
    (equals("/api/ops/ingest-freshness"), _serve_ingest_freshness),
]

POST_ROUTES: list = []
