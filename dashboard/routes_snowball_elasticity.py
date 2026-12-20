"""GET /api/snowball-elasticity - win-rate by team gold differential (read-only).

Serves core.snowball_elasticity.compute_snowball_elasticity over the LOCAL
rewind_history.db timeline: the tracked player's win % bucketed by TEAM gold
lead at ~10min and ~20min checkpoints. Computed entirely over the operator's own
SR corpus (no global / Riot / Claude dependency); the Build Insights panel polls
this thin HTTP surface.

Request shape:
  GET /api/snowball-elasticity

  No query params today - the surface is SR-only (the gold-lead-at-checkpoint
  signal is meaningless in ARAM / Arena). Any query string (a ``mode`` param
  included, for symmetry with sibling routes) is ignored and never parsed:
  every request reads the one cache entry.

Response is compute_snowball_elasticity()'s dict plus cached (bool) and
elapsed_ms (int, on time.perf_counter, never negative - S144-T-1037).

Cache: 5min in-process - mirrors routes_duration_winrate so a re-polling panel
does not turn the ~680k-row timeline scan into a DB hot loop. Timed on
time.monotonic with 0 <= age < TTL (S144-T-1037: on time.time a wall clock
stepped back kept an entry fresh for the whole step, an entry stamped in the
future was served, and a step forward expired it early). The body is encoded
with allow_nan=False BEFORE anything is cached (S144-T-1041), and the cache
holds only that strict-encodable payload without the per-request fields.

Sending: a response is written to the socket after the cache lock is released
(S144-T-1038: a hit was sent under the lock, so a client that stops reading
held every other request behind it), once per request and outside the error
arm (S144-T-1039): a client gone mid-response (an OSError from the socket) is
logged at debug and dropped, never answered a second time.

Failure modes (a raw exception string is NEVER sent to the client):
  - the core answers without ok True (the history db exists but cannot be
    read) -> 503 with the core's fixed-text payload, never cached, so the
    next request asks the core again (S144-T-3062: it used to be a 200
    "no games" kept for 5 minutes)
  - any fault (the compute raising, a non-dict payload, a payload that is not
    strict JSON) -> 500 {"ok": false, "error": "internal error - see logs"}
    through dashboard._errors.send_error: the cause logged once with its type
    name, capped, scrubbed, with the traceback (S144-T-1040: it was the bare
    exception text, so an empty-message exception logged nothing); never
    cached. If the envelope itself fails, the same fixed body is sent.
"""
from __future__ import annotations

import json
import logging
import threading
import time

from core import snowball_elasticity
from dashboard._dispatch import equals
from dashboard._errors import GENERIC_ERROR, send_error

log = logging.getLogger("rc.web_dashboard")

_ROUTE = "api/snowball-elasticity"
_FIXED_500_BODY = json.dumps(
    {"ok": False, "error": GENERIC_ERROR}).encode("utf-8")

_CACHE_TTL_S = 300.0
_CACHE_KEY = "sr"
# key -> (stamped at, on time.monotonic; strict-encodable payload without the
# per-request cached / elapsed_ms fields). An entry is never mutated after
# insert, so a reader may copy it after releasing the lock.
_CACHE: dict[str, tuple[float, dict]] = {}
_CACHE_LOCK = threading.Lock()


def _fresh(stamp: float, now: float) -> bool:
    """True while ``now - stamp`` is in [0, TTL): a future stamp is stale."""
    return 0.0 <= now - stamp < _CACHE_TTL_S


def _cache_get(now: float) -> dict | None:
    """A copy of the fresh cached payload, else None."""
    with _CACHE_LOCK:
        cached = _CACHE.get(_CACHE_KEY)
    if cached is not None and _fresh(cached[0], now):
        return dict(cached[1])
    return None


def _cache_put(now: float, payload: dict) -> None:
    with _CACHE_LOCK:
        _CACHE[_CACHE_KEY] = (now, payload)


def _elapsed_ms(t0: float) -> int:
    return max(0, int((time.perf_counter() - t0) * 1000))


def _encode(payload: dict) -> bytes:
    return json.dumps(payload, allow_nan=False).encode("utf-8")


def _build(t0: float) -> tuple[int, bytes]:
    """The (status, body) of a request; raises on any fault (never cached)."""
    now = time.monotonic()
    cached = _cache_get(now)
    if cached is not None:
        cached["cached"] = True
        cached["elapsed_ms"] = _elapsed_ms(t0)
        return (200, _encode(cached))

    result = snowball_elasticity.compute_snowball_elasticity()
    if not isinstance(result, dict):
        raise TypeError(
            f"compute returned {type(result).__name__}, not dict")
    answered = result.get("ok") is True
    cacheable = dict(result)
    cacheable.pop("cached", None)
    cacheable.pop("elapsed_ms", None)
    payload = dict(cacheable)
    payload["cached"] = False
    payload["elapsed_ms"] = _elapsed_ms(t0)
    # Encoded before anything is cached (S144-T-1041): a body that is not
    # strict JSON raises into the fixed 500 and is never stored.
    body = _encode(payload)
    if answered:
        _cache_put(now, cacheable)
    return (200 if answered else 503, body)


def _reply(h, status: int, body: bytes) -> None:
    """Send the ONE answer of a request.

    An OSError here means the client went away mid-response; answering it
    again would write a second status line onto the same dead connection, so
    it is logged at debug and dropped (S144-T-1039).
    """
    try:
        h._send(status, body, "application/json")
    except OSError as exc:
        log.debug("%s: client gone before %d was sent: %s",
                  _ROUTE, status, type(exc).__name__)


def _send_last_resort(h, exc: Exception) -> None:
    """Fixed 500, cause logged once with its type name (S144-T-1040)."""
    try:
        send_error(h, exc, fields={"ok": False}, log_traceback=True)
    except OSError as err:
        # The client went away while the error was being sent.
        log.debug("%s: client gone before 500 was sent: %s",
                  _ROUTE, type(err).__name__)
    except Exception as err:  # noqa: BLE001 - send_error failed before sending
        log.warning("%s: error envelope failed: %s", _ROUTE,
                    type(err).__name__)
        _reply(h, 500, _FIXED_500_BODY)


def _serve_snowball_elasticity(h) -> None:
    """GET /api/snowball-elasticity handler."""
    t0 = time.perf_counter()
    try:
        status, body = _build(t0)
    except Exception as exc:  # noqa: BLE001 - every fault is the fixed 500
        _send_last_resort(h, exc)
        return
    _reply(h, status, body)


def _reset_caches() -> None:
    """Test-only: clear response cache."""
    with _CACHE_LOCK:
        _CACHE.clear()


GET_ROUTES = [
    (equals("/api/snowball-elasticity"), _serve_snowball_elasticity),
]
