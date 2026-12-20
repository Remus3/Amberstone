"""GET /api/perf-curve - per-minute averaged performance curve (read-only).

Serves core.perf_curve.compute_perf_curve over the LOCAL rewind_history.db:
the tracked player's average cumulative gold (or creep score) at each game
minute, split win vs loss, per mode. Computed entirely over the operator's own
corpus (no global / Riot / Claude dependency); the panel polls this thin HTTP
surface. Live client: web/js/panels/perf_curve.js (mode + metric, no
champion).

Request shape:
  GET /api/perf-curve[?mode=sr|aram|arena][&metric=gold|cs][&champion=64]

  Every value has ASCII blanks (space, tab, CR, LF, FF, VT) stripped from
  both ends, never Unicode ones (S144-T-1005: str.strip() also ate U+3000
  and U+00A0).
  mode     : sr | aram | arena. Default aram (the ARAM-dominant corpus).
             Anything else -> 400.
  metric   : gold | cs. Default gold. Anything else -> 400.
  champion : optional Riot integer champion id to filter to one champion:
             an optional ASCII sign then ASCII digits, else 400 "champion
             must be an integer" ("6_4" and non-ASCII digits are refused,
             and so is a digit run past int()'s conversion limit). Omitted
             -> null. An integer no stored row can carry (0, negative, past
             SQLite's 64-bit range) still reaches compute, whose contract
             answers it with zero games and champion null.

  No 400 echoes the caller's value.

Response is compute_perf_curve(...)'s dict plus cached (bool) and elapsed_ms
(int, perf_counter, never negative). The body is dumped with allow_nan=False
BEFORE anything is cached, so a payload that is not strict JSON (compute
bounds every addend so none is expected) is the fixed 500 below and is never
stored - never a bare NaN token the browser's JSON.parse rejects, never a
5 min run of 500s from one bad entry.

Cache: 5min in-process keyed by (mode, metric, champion) - mirrors
routes_duration_winrate so a re-polling panel does not turn the corpus scan
into a DB hot loop. Timed on time.monotonic (a wall-clock step never keeps an
entry fresh; an entry stamped in the future is never served). A response is
written to the socket after the cache lock is released, so a client that
stops reading never holds other requests behind the lock.

One answer per request: the send happens outside the error arm, so a client
gone mid-response (an OSError from the socket) is logged at debug and
dropped, never answered a second time with a 500 on the same connection.

Failure modes (a raw exception string is NEVER leaked to the client):
  - bad mode / metric / champion -> 400 with a short fixed error
  - the core answers without ok True (the history db exists but cannot be
    read) -> 503 with the core's fixed-text payload, never cached, so the
    next request asks the core again (S144-T-3064: it used to be a 200
    "no games" kept for 5 minutes)
  - any other exception -> the fixed 500 {"ok": false, "error": "internal
    error - see logs"} through dashboard._errors.send_error (cause logged
    once with its type name, scrubbed, with the traceback); not cached.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from urllib.parse import parse_qs, urlparse

from core import perf_curve
from dashboard._dispatch import equals
from dashboard._errors import GENERIC_ERROR, send_error

log = logging.getLogger("rc.web_dashboard")

_ROUTE = "api/perf-curve"

_CACHE_TTL_S = 300.0
# (mode, metric, champion) -> (stamped at, on time.monotonic; encoded-clean
# payload without the per-request cached / elapsed_ms fields). Never mutated
# after insert, so a reader may use an entry after releasing the lock.
_CACHE: dict[tuple, tuple[float, dict]] = {}
_CACHE_LOCK = threading.Lock()
_CACHE_MAX = 256
_CACHE_EVICT = 64

_FIXED_500_BODY = json.dumps(
    {"ok": False, "error": GENERIC_ERROR}).encode("utf-8")

# S144-T-1005: ASCII-only parsing. str.strip() with no argument also strips
# Unicode blanks, and int() reads "6_4" and non-ASCII digits.
_ASCII_BLANKS = " \t\r\n\f\v"
_INT_RE = re.compile(r"[+-]?[0-9]+")


def _first(qs: dict, name: str) -> str:
    return (qs.get(name) or [""])[0].strip(_ASCII_BLANKS)


def _parse_mode(raw: str) -> tuple[str, str | None]:
    if not raw:
        return (perf_curve.DEFAULT_MODE, None)
    if raw not in perf_curve.VALID_MODES:
        return ("", f"mode must be one of {', '.join(perf_curve.VALID_MODES)}")
    return (raw, None)


def _parse_metric(raw: str) -> tuple[str, str | None]:
    if not raw:
        return (perf_curve.DEFAULT_METRIC, None)
    if raw not in perf_curve.VALID_METRICS:
        return ("", f"metric must be one of {', '.join(perf_curve.VALID_METRICS)}")
    return (raw, None)


def _parse_champion(raw: str) -> tuple[int | None, str | None]:
    if not raw:
        return (None, None)
    if not _INT_RE.fullmatch(raw):
        return (None, "champion must be an integer")
    try:
        # ASCII sign + digits only, so the one ValueError left is a run
        # past int()'s conversion limit (4300 digits by default).
        return (int(raw), None)
    except ValueError:
        return (None, "champion must be an integer")


def _parse_query(path: str) -> tuple[tuple | None, str | None]:
    """(cache key, None) or (None, fixed 400 message).

    mode is judged before metric, metric before champion.
    """
    qs = parse_qs(urlparse(path).query or "")
    mode, err = _parse_mode(_first(qs, "mode"))
    if err:
        return (None, err)
    metric, err = _parse_metric(_first(qs, "metric"))
    if err:
        return (None, err)
    champion, err = _parse_champion(_first(qs, "champion"))
    if err:
        return (None, err)
    return ((mode, metric, champion), None)


def _elapsed_ms(t0: float) -> int:
    return max(0, int((time.perf_counter() - t0) * 1000))


def _encode(payload: dict) -> bytes:
    return json.dumps(payload, allow_nan=False).encode("utf-8")


def _cache_get(key: tuple, now: float) -> dict | None:
    with _CACHE_LOCK:
        cached = _CACHE.get(key)
    if cached is not None and 0.0 <= now - cached[0] < _CACHE_TTL_S:
        return cached[1]
    return None


def _cache_put(key: tuple, now: float, payload: dict) -> None:
    with _CACHE_LOCK:
        _CACHE[key] = (now, payload)
        if len(_CACHE) > _CACHE_MAX:
            victims = sorted(_CACHE.items(), key=lambda kv: kv[1][0])[:_CACHE_EVICT]
            for k, _ in victims:
                _CACHE.pop(k, None)


def _reply(h, status: int, body: bytes) -> None:
    """Send the ONE answer of a request.

    An OSError here means the client went away mid-response; answering it
    again would write a second status line onto the same dead connection,
    so it is logged at debug and dropped (S144-T-1006).
    """
    try:
        h._send(status, body, "application/json")
    except OSError as exc:
        log.debug("%s: client gone before %d was sent: %s",
                  _ROUTE, status, type(exc).__name__)


def _send_last_resort(h, exc: Exception) -> None:
    """Fixed 500, cause logged once with its type name (S144-T-1007)."""
    try:
        send_error(h, exc, fields={"ok": False}, log_traceback=True)
    except OSError:
        # The client went away while the error was being sent.
        pass
    except Exception:  # noqa: BLE001 - send_error failed before sending
        log.warning("%s: error envelope failed", _ROUTE)
        _reply(h, 500, _FIXED_500_BODY)


def _build(h, t0: float) -> tuple[int, bytes]:
    """(status, body) for one request; raises only on an unexpected fault."""
    key, err = _parse_query(h.path)
    if err:
        return (400, _encode({"ok": False, "error": err}))

    now = time.monotonic()
    cached = _cache_get(key, now)
    if cached is not None:
        payload = dict(cached)
        payload["cached"] = True
        payload["elapsed_ms"] = _elapsed_ms(t0)
        return (200, _encode(payload))

    mode, metric, champion = key
    payload = perf_curve.compute_perf_curve(
        mode=mode, champion=champion, metric=metric)
    answered = payload.get("ok") is True
    cacheable = dict(payload)
    payload["cached"] = False
    payload["elapsed_ms"] = _elapsed_ms(t0)
    # Encoded before anything is cached (S144-T-1008): a body that is not
    # strict JSON raises into the fixed 500 and is never stored.
    body = _encode(payload)
    if answered:
        _cache_put(key, now, cacheable)
    return (200 if answered else 503, body)


def _serve_perf_curve(h) -> None:
    t0 = time.perf_counter()
    try:
        status, body = _build(h, t0)
    except Exception as exc:  # noqa: BLE001 - last resort: fixed 500, cause logged
        _send_last_resort(h, exc)
        return
    _reply(h, status, body)


def _reset_caches() -> None:
    """Test-only: clear response cache."""
    with _CACHE_LOCK:
        _CACHE.clear()


GET_ROUTES = [
    (equals("/api/perf-curve"), _serve_perf_curve),
]
