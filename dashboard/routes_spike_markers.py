# arch: live power-spike markers backend | section=dashboard | frozen=no
"""GET /api/spike-markers - discrete level + item-completion spike markers.

Competitor lift #4 (Aggregator C power-spike timeline; DEPTH spec
``docs/_archive/COMPETITOR_LIFT_2026-05-30.md`` "Lift 4"). Thin dashboard wire over
``agents.daemon_slayer.spike_markers.compute_spike_markers`` - the marker
MATH (which level / item-completion spike is crossed, which is next) keyed
on the operator's LIVE champion + level + owned items. NO new ENGINE math,
NO schema lift, NO new dependency; the engine module is a read-only
classifier over RC's own DS curves.

Sibling of ``routes_cc_conditional_pressure.py`` (cache + fail-soft discipline) and
``routes_spike_curve.py`` (the team-vs-team sparkline this complements).
Where spike-curve renders a synthetic minute->level->item team power
curve, this route surfaces the OPERATOR's discrete spike thresholds keyed
on their actual live state - the in-game "now you can fight" markers.

Request shape:
  GET /api/spike-markers?champion=<id>&level=<1..18>[&items=<id,id,...>]
                         [&mode=SR][&item_count=<n>][&minor=1]

  champion   : canonical DDragon id ("Aatrox", "Jinx") or a Live Client
               display name ("Tahm Kench", a localized name). REQUIRED.
               Whitespace-stripped; at most _CHAMPION_MAX characters and no
               C0 control character or DEL, else 400 "champion param
               invalid" (S144-T-1013), the value never echoed.
  level      : operator's live champion level: an optional ASCII sign then
               ASCII digits. Junk (and "1_0", non-ASCII digits, a digit
               run past int()'s limit) reads as the default 1; the engine
               clamps to 1..18.
  items      : comma-separated owned item ids (threaded to the DS curve
               for the optional dps_at annotation). Blank entries skipped.
  mode       : SR | ARAM | ARENA | BRAWL, ASCII letters only, any case.
               Defaults SR. Threaded to the DS curve; does NOT move the
               spike thresholds.
  item_count : explicit count of FINISHED legendary items, same ASCII
               integer shape as level. When absent or junk, the engine
               defaults to min(len(items), 3).
  minor      : "1" / "true" / "yes" to include the 9/13/18 minor level
               breakpoints.

  Every value but champion has ASCII blanks (space, tab, CR, LF, FF, VT)
  stripped from both ends, never Unicode ones (S144-T-1012: str.strip()
  ate U+3000 / U+00A0, int() read "1_0" and non-ASCII digits, and
  str.upper() turned U+017F into "S", so junk was computed and cached as
  a real request).

Response shape:
  {
    "ok":         true,
    "champion":   "Aatrox",
    "level":      8,
    "markers": [
      {"kind":"level","threshold":6,"label":"R unlock","crossed":true,
       "next":false,"dps_at":210.4},
      {"kind":"level","threshold":11,"label":"R rank 2","crossed":false,
       "next":true,"dps_at":318.9},
      ...
      {"kind":"item","threshold":1,"label":"first item","crossed":true,
       "next":false},
      ...
    ],
    "next":       {"kind":"level","threshold":11,...} | null,
    "count":      <int>,
    "elapsed_ms": <int, perf_counter, never negative>,
    "cached":     <bool>
  }

  A non-finite dps_at (NaN / +-inf from the DS curve) reads as null in the
  markers and in next (S144-T-1016), so the body is strict JSON the
  browser's JSON.parse accepts.

Failure modes (a raw exception string is NEVER sent to the client):
  - 400  champion param literally missing / blank.
  - 400  champion param over-long or carrying a control character.
  - 400  mode outside the four above, with a fixed text and the supported list
         (RM-1330); the engine is not called and nothing is cached.
  - 200  ok=false reason=no_markers when the engine returns no markers
         (blank champion that slipped the 400 guard - defensive).
  - 503  spike_markers import / compute fails (DS engine unreachable); the
         cause is logged once with its type name and traceback.
  - 500  {"ok": false, "error": "spike-markers failed - see logs"} for any
         other fault (dashboard._errors.send_error: cause logged once with
         its type name, scrubbed, with the traceback), including a payload
         that is not strict JSON; never cached.

5-min TTL in-process cache keyed on (champion, level, sorted items, mode,
item_count, minor). Mirrors routes_cc_conditional_pressure cache discipline, and is
bounded at ``_CACHE_MAX`` entries (expired entries dropped on write). Timed on
time.monotonic with 0 <= age < TTL (S144-T-1010: a wall-clock step never keeps
an entry fresh, an entry stamped in the future is never served and is dropped
on the next write). The body is encoded with allow_nan=False BEFORE anything
is cached (S144-T-1016). A response is written to the socket after the cache
lock is released (S144-T-1011), once per request and outside the error arm
(S144-T-1014): a client gone mid-response (an OSError from the socket) is
logged at debug and dropped, never answered a second time.

Don't-redo:
  * The LIVE-clock cursor (a "now" line at game_time on the strip) is the
    live-game-only visual half of this lift and is OWED - NOT this route.
    This route returns the discrete marker MATH, which is mock-testable
    headless; the frontend renders the markers; the cursor is wired when a
    live game proves the visual.
  * item_count is the FINISHED-legendary count when the caller has it;
    otherwise the engine proxies min(len(items), 3). RC does not re-derive
    item completion from raw ids here.
"""
from __future__ import annotations

import json
import logging
import math
import re
import threading
import time
from urllib.parse import parse_qs, urlparse

from core.distribution import is_distribution
from dashboard._dispatch import equals
from dashboard._errors import send_error

log = logging.getLogger("rc.web_dashboard")

_ROUTE = "api/spike-markers"
_PUBLIC_500 = "spike-markers failed - see logs"
_FIXED_500_BODY = json.dumps(
    {"ok": False, "error": _PUBLIC_500}).encode("utf-8")
# RM-2168: a distributed build (core/distribution.py) serves no power-spike
# markers at all; the client gate in web/js/panels/active_match.js never asks.
_DISTRIBUTION_404_BODY = json.dumps(
    {"ok": False, "error": "not available in this build"}).encode("utf-8")

# 5-min response TTL mirrors routes_cc_conditional_pressure exactly.
_CACHE_TTL_S = 300.0
# key -> (stamped at, on time.monotonic; strict-encodable payload without the
# per-request cached / elapsed_ms fields). An entry is never mutated after
# insert, so a reader may copy it after releasing the lock.
_CACHE: dict[tuple, tuple[float, dict]] = {}
_CACHE_LOCK = threading.Lock()
# RM-1329: the TTL was only checked on read and nothing bounded the size,
# and the key carries the caller's champion string plus unclamped level /
# item_count ints, so every distinct request stayed resident for the process
# lifetime.
_CACHE_MAX = 256

# RM-1330: an unknown mode reached the engine and the cache key and answered
# ok=true (measured: ZZQ and CLASSIC equalled SR on all 173 champions). Same set
# as routes_ds_sweep (RM-1327).
_SUPPORTED_MODES: tuple[str, ...] = ("SR", "ARAM", "ARENA", "BRAWL")

# S144-T-1013: the longest champion display name is well under 20 characters
# (localized ones included); 64 leaves room and bounds what a request can put
# into a 5 min cache key.
_CHAMPION_MAX = 64
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")

# S144-T-1012: ASCII-only parsing. str.strip() with no argument also strips
# Unicode blanks, int() reads "1_0" and non-ASCII digits, and str.upper()
# maps U+017F to "S".
_ASCII_BLANKS = " \t\r\n\f\v"
_INT_RE = re.compile(r"[+-]?[0-9]+")


def _first(qs: dict, name: str) -> str:
    return (qs.get(name) or [""])[0].strip(_ASCII_BLANKS)


def _parse_item_list(raw: str) -> list[str]:
    """Split a comma-separated item-id list, strip blanks."""
    if not raw:
        return []
    out: list[str] = []
    for part in raw.split(","):
        s = part.strip()
        if s:
            out.append(s)
    return out


def _ascii_int(raw: str) -> int | None:
    """An optional ASCII sign then ASCII digits as an int, else None.

    The one ValueError left after the shape check is a digit run past
    int()'s conversion limit (4300 digits by default).
    """
    if not raw or not _INT_RE.fullmatch(raw):
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def _parse_int(raw: str, default: int) -> int:
    """Parse an int param; fall to ``default`` on blank / garbage."""
    value = _ascii_int(raw)
    return default if value is None else value


def _parse_item_count(raw: str):
    """Parse the optional explicit finished-legendary count.

    Returns None (engine proxies from len(items)) on blank / garbage so
    the absence of the param is distinct from an explicit 0.
    """
    return _ascii_int(raw)


def _cache_put(key: tuple, now: float, payload: dict) -> None:
    """Store ``payload`` under ``key``, then bound the cache (RM-1329,
    the routes_ds_sweep RM-1327 discipline): drop every entry that is not
    fresh (expired, or stamped in the future - S144-T-1010), and past
    ``_CACHE_MAX`` drop the oldest."""
    with _CACHE_LOCK:
        _CACHE[key] = (now, dict(payload))
        for k in [k for k, (ts, _) in _CACHE.items()
                  if not 0.0 <= now - ts < _CACHE_TTL_S]:
            _CACHE.pop(k, None)
        while len(_CACHE) > _CACHE_MAX:
            oldest = min(_CACHE, key=lambda k: _CACHE[k][0])
            _CACHE.pop(oldest, None)


def _cache_get(key: tuple, now: float) -> dict | None:
    """A copy of the fresh payload under ``key``, else None."""
    with _CACHE_LOCK:
        cached = _CACHE.get(key)
    if cached is not None and 0.0 <= now - cached[0] < _CACHE_TTL_S:
        return dict(cached[1])
    return None


def _cache_key(champion: str, level: int, items: list[str], mode: str,
               item_count, minor: bool) -> tuple:
    return (champion, level, tuple(sorted(items)), mode, item_count, minor)


def _compute(champion: str, level: int, items: list[str], mode: str,
             item_count, minor: bool) -> dict:
    """Build the response payload from scratch (no cache)."""
    from agents.daemon_slayer.spike_markers import compute_spike_markers

    result = compute_spike_markers(
        champion,
        level,
        item_ids=items,
        mode=mode,
        item_count_done=item_count,
        include_minor=minor,
    )
    d = result.to_dict()
    return {
        "ok":      True,
        "champion": d["champion"],
        "level":   d["level"],
        "item_count_done": d["item_count_done"],
        "markers": d["markers"],
        "next":    d["next"],
        "count":   len(d["markers"]),
    }


def _finite_dps(marker):
    """``marker`` with a non-finite float dps_at read as None (S144-T-1016).

    The engine takes the DS curve's weighted_dps as float(...), so a NaN /
    inf would otherwise go out as a bare token JSON.parse rejects. A marker
    that is not a dict, or whose dps_at is not a float, is returned as is.
    """
    if not isinstance(marker, dict):
        return marker
    dps = marker.get("dps_at")
    if isinstance(dps, float) and not math.isfinite(dps):
        return {**marker, "dps_at": None}
    return marker


def _sanitize(payload: dict) -> dict:
    """``payload`` (a fresh copy) with every non-finite dps_at as None."""
    markers = payload.get("markers")
    if isinstance(markers, list):
        payload["markers"] = [_finite_dps(m) for m in markers]
    if "next" in payload:
        payload["next"] = _finite_dps(payload["next"])
    return payload


def _elapsed_ms(t0: float) -> int:
    return max(0, int((time.perf_counter() - t0) * 1000))


def _encode(payload: dict) -> bytes:
    return json.dumps(payload, allow_nan=False).encode("utf-8")


def _resolve_champion(champion: str) -> str:
    """Bridge a Live Client display name to the canonical DDragon id.

    2026-06-10: the active-match panel sends the coach payload's champion
    verbatim - a Live Client DISPLAY name ("Tahm Kench"). The DS curve
    keys canonical DDragon ids, so the dps_at annotation silently dropped
    for multi-word champs. Canonical ids pass through unchanged; a bridge
    failure keeps the name as sent and is logged at debug by type
    (S144-T-1015: it was swallowed without a trace).
    """
    try:
        from core.archetype_picks import canonical_champion_id
        return canonical_champion_id(champion) or champion
    except Exception as exc:  # noqa: BLE001 - the bridge is a nicety, fail-soft
        log.debug("%s: champion bridge failed: %s", _ROUTE,
                  type(exc).__name__)
        return champion


def _bad(error: str, **extra) -> tuple[int, bytes]:
    return (400, _encode({"ok": False, "error": error, **extra}))


def _build(h, t0: float) -> tuple[int, bytes]:
    """(status, body) for one request; raises only on an unexpected fault."""
    qs = parse_qs(urlparse(h.path).query or "", keep_blank_values=True)
    if "champion" not in qs:
        return _bad("champion param required")

    champion = (qs.get("champion") or [""])[0].strip()
    if not champion:
        return _bad("champion param required")
    if len(champion) > _CHAMPION_MAX or _CONTROL_RE.search(champion):
        # S144-T-1013: a fixed line, never the caller's value.
        return _bad("champion param invalid")

    mode = _first(qs, "mode") or "SR"
    mode = mode.upper() if mode.isascii() else ""
    if mode not in _SUPPORTED_MODES:
        # RM-1330: a fixed line, never the caller's value.
        return _bad("unsupported mode", supported=list(_SUPPORTED_MODES))

    champion = _resolve_champion(champion)

    level = _parse_int(_first(qs, "level"), 1)
    items = _parse_item_list(_first(qs, "items"))
    item_count = _parse_item_count(_first(qs, "item_count"))
    minor = _first(qs, "minor") in ("1", "true", "yes")

    key = _cache_key(champion, level, items, mode, item_count, minor)
    now = time.monotonic()
    cached = _cache_get(key, now)
    if cached is not None:
        cached["cached"] = True
        cached["elapsed_ms"] = _elapsed_ms(t0)
        return (200, _encode(cached))

    try:
        payload = _compute(champion, level, items, mode, item_count, minor)
    except ImportError as exc:
        log.warning("%s import failed: %s", _ROUTE, type(exc).__name__,
                    exc_info=True)
        return (503, _encode({"ok": False, "error": "DS engine unavailable"}))
    except Exception as exc:
        # DS engine fault: a fixed 503, the cause logged with its traceback.
        log.warning("%s compute failed: %s", _ROUTE, type(exc).__name__,
                    exc_info=True)
        return (503, _encode({"ok": False,
                              "error": "DS engine compute failed"}))

    # Defensive no-markers guard (blank champion that slipped the 400).
    if not payload.get("markers"):
        return (200, _encode({
            "ok":         False,
            "reason":     "no_markers",
            "champion":   champion,
            "level":      level,
            "markers":    [],
            "next":       None,
            "count":      0,
            "cached":     False,
            "elapsed_ms": _elapsed_ms(t0),
        }))

    payload = _sanitize(dict(payload))
    cacheable = dict(payload)
    payload["cached"] = False
    payload["elapsed_ms"] = _elapsed_ms(t0)
    # Encoded before anything is cached (S144-T-1016): a body that is not
    # strict JSON raises into the fixed 500 and is never stored.
    body = _encode(payload)
    _cache_put(key, now, cacheable)
    return (200, body)


def _reply(h, status: int, body: bytes) -> None:
    """Send the ONE answer of a request.

    An OSError here means the client went away mid-response; answering it
    again would write a second status line onto the same dead connection,
    so it is logged at debug and dropped (S144-T-1014).
    """
    try:
        h._send(status, body, "application/json")
    except OSError as exc:
        log.debug("%s: client gone before %d was sent: %s",
                  _ROUTE, status, type(exc).__name__)


def _send_last_resort(h, exc: Exception) -> None:
    """Fixed 500, cause logged once with its type name (RM-835,
    S144-T-1015)."""
    try:
        send_error(h, exc, public_msg=_PUBLIC_500, fields={"ok": False},
                   log_traceback=True)
    except OSError:
        # The client went away while the error was being sent.
        pass
    except Exception as err:  # noqa: BLE001 - send_error failed before sending
        log.warning("%s: error envelope failed: %s", _ROUTE,
                    type(err).__name__)
        _reply(h, 500, _FIXED_500_BODY)


def _serve_spike_markers(h) -> None:
    """GET /api/spike-markers handler."""
    if is_distribution():
        _reply(h, 404, _DISTRIBUTION_404_BODY)
        return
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
    (equals("/api/spike-markers"), _serve_spike_markers),
]

POST_ROUTES: list = []
