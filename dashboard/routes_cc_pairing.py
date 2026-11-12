# arch: cc_conditional ally-pairing panel backend | section=dashboard | frozen=no
"""GET /api/cc-pairing - which ally conditional CC a teammate can set up.

CS1 (operator batch 2026-06-08). Thin dashboard wire over
``agents.daemon_slayer.cc_pairing.compute_cc_pairing`` - a read-only JOIN
of the existing ``cc_conditional`` registry that surfaces, for the
operator's OWN roster, each conditional CC entry whose condition an ALLY
can set up (dual_enemy / debuffed_target / terrain / traverse), the
plausible enabler teammates, and a human-readable setup hint. NO new
compute, NO ENGINE math change, NO schema lift; the join lives entirely
in the engine module.

Sibling of ``routes_cc_conditional_pressure.py`` (same cache + fail-soft
+ status discipline). Where the cc-conditional-pressure chip ratios
ally-vs-enemy CONDITIONAL CC seconds into a single balance number, THIS
route surfaces the per-entry PAIRING data for the operator's OWN team -
the gap that scalar does not fill.


Request shape:
  GET /api/cc-pairing?ally=<champ,champ,...>[&top_n=6]

  ally  : comma-separated canonical DDragon ids ("Sett", "Vex",
          "Taliyah"). Blank entries are silently skipped. Unknown ids and
          ids with no ally-enablable conditional CC contribute no card
          (compute_cc_pairing fail-softs per its contract). More than
          MAX_CHAMPION_LIST entries -> 400 (RM-299b).
  top_n : optional int cap on returned cards (default 6). Clamped to
          [0, 12]. ASCII blanks are stripped from both ends; anything but
          an optional ASCII sign plus ASCII digits ("0_1", non-ASCII
          digits, a Unicode-blank-padded value), a negative and an empty
          value fall to 6 (S144-T-1177).

Response shape:
  {
    "ok":         true,
    "cards": [
      {
        "champion":      "Vex",
        "spell":         "E",
        "spell_key":     "E",        # alias of spell for FE symmetry
        "cc_kind":       "fear",
        "cc_duration_s": 1.5,        # max-rank raw conditional CC seconds
        "condition":     "debuffed_target",
        "probability":   0.5,        # operator-tunable condition midpoint
        "setup_hint":    "fires on a debuffed target - land a teammate CC / mark first",
        "enablers":      ["Leona"]   # teammates with a hard-CC / displace tool
      },
      ...
    ],
    "count":      <int>,
    "elapsed_ms": <int>,             # perf_counter, never negative
    "cached":     <bool>
  }

Failure modes (a raw exception string never reaches the client):
  - 400  ally param literally missing (parse_qs returns no key), or an
         oversized ally list.
  - 200  ok=false reason=no_champions when ally resolves to zero usable
         champions (blanks / empty input).
  - 503  cc_pairing import fails ("DS engine unavailable") or the compute
         raises ("DS engine compute failed"); the cause is logged with its
         type name (and the traceback for a compute fault; S144-T-1175).
         Never cached.
  - 500  any other fault, or a payload that is not strict JSON (NaN /
         inf), is the fixed {"ok": false, "error": "cc-pairing failed -
         see logs"} through dashboard._errors.send_error; never cached
         (S144-T-1176).

One answer per request: the reply is sent outside the error arm, so a
client gone mid-response (an OSError from the socket) is logged at debug
and dropped, never answered a second time on the same connection; a
failure of the last-resort error reply is logged, never re-sent
(S144-T-1174 / S144-T-1175).

5-min TTL in-process cache keyed on (ally tuple IN REQUEST ORDER, top_n),
bounded at ``_CACHE_MAX`` entries (expired entries dropped on write,
RM-1329). The key keeps the roster order because compute_cc_pairing orders
each card's enablers by roster order, so a permuted roster must not be
answered with another order's enablers (S144-T-1171, the S144-T-578
filing). Timed on time.monotonic: a wall-clock step never keeps an entry
fresh and an entry stamped in the future is never served (S144-T-1172). A
cache hit is written to the socket after the lock is released (S144-T-1173).

Don't-redo:
  * This route takes NO mode param: the pairing fact (which condition an
    ally can set up + who has the tools) is intrinsic to the abilities,
    not the map. ARAM tenacity scales how long the CC then locks down,
    which is a SEPARATE signal already on the cc-conditional-pressure
    chip; this route is the per-entry setup view.
  * The ally roster feeds BOTH the cards (whose conditional CC) AND the
    enabler resolution (which teammate can set it up) - they share the
    same roster by construction (a teammate is only an enabler if they
    are on the operator's team). Do NOT split the two inputs.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from urllib.parse import parse_qs, urlparse

from core.log_scrub import scrub_log
from dashboard._dispatch import equals
from dashboard._errors import send_error
from dashboard._get_caps import MAX_CHAMPION_LIST, reject_oversized

log = logging.getLogger("rc.web_dashboard")

_ROUTE = "api/cc-pairing"
_PUBLIC_500 = "cc-pairing failed - see logs"

# 5-min response TTL mirrors routes_cc_conditional_pressure exactly.
_CACHE_TTL_S = 300.0
# key -> (stamped at, on time.monotonic; strict-JSON payload without the
# per-request cached / elapsed_ms fields). Never mutated after insert, so a
# reader may use an entry after releasing the lock.
_CACHE: dict[tuple, tuple[float, dict]] = {}
_CACHE_LOCK = threading.Lock()
# RM-1329: the key carries caller champion strings, so bound the cache.
_CACHE_MAX = 256

_DEFAULT_TOP_N = 6
_MAX_TOP_N = 12

# S144-T-1177: ASCII-only top_n. str.strip() with no argument also strips
# Unicode blanks, and int() reads "0_1" and non-ASCII digits.
_ASCII_BLANKS = " \t\r\n\f\v"
_INT_RE = re.compile(r"[+-]?[0-9]+")


def _parse_champ_list(raw: str) -> list[str]:
    """Split a comma-separated DDragon-id list, strip blanks."""
    if not raw:
        return []
    out: list[str] = []
    for part in raw.split(","):
        s = part.strip()
        if s:
            out.append(s)
    return out


def _parse_top_n(raw: str) -> int:
    """Parse the top_n cap; clamp to [0, _MAX_TOP_N]; fall to default."""
    if not raw or not _INT_RE.fullmatch(raw):
        return _DEFAULT_TOP_N
    try:
        # ASCII sign + digits only, so the one ValueError left is a run
        # past int()'s conversion limit (4300 digits by default).
        n = int(raw)
    except ValueError:
        return _DEFAULT_TOP_N
    if n < 0:
        return _DEFAULT_TOP_N
    return min(n, _MAX_TOP_N)


def _cache_key(ally: list[str], top_n: int) -> tuple:
    # S144-T-1171: request order, never sorted (enablers follow it).
    return (tuple(ally), top_n)


def _fresh(ts: float, now: float) -> bool:
    return 0.0 <= now - ts < _CACHE_TTL_S


def _cache_get(key: tuple, now: float) -> dict | None:
    with _CACHE_LOCK:
        cached = _CACHE.get(key)
    if cached is not None and _fresh(cached[0], now):
        return cached[1]
    return None


def _cache_put(key: tuple, now: float, payload: dict) -> None:
    """Store ``payload`` under ``key``, then bound the cache (RM-1329,
    the routes_ds_sweep RM-1327 discipline): drop every entry that is not
    fresh (expired, or stamped in the future), and past ``_CACHE_MAX``
    drop the oldest."""
    with _CACHE_LOCK:
        _CACHE[key] = (now, dict(payload))
        for k in [k for k, (ts, _) in _CACHE.items() if not _fresh(ts, now)]:
            _CACHE.pop(k, None)
        while len(_CACHE) > _CACHE_MAX:
            oldest = min(_CACHE, key=lambda k: _CACHE[k][0])
            _CACHE.pop(oldest, None)


def _card_to_dict(card) -> dict:
    return {
        "champion":      card.champion,
        "spell":         card.spell,
        "spell_key":     card.spell,
        "cc_kind":       card.cc_kind,
        "cc_duration_s": round(float(card.cc_duration_s), 2),
        "condition":     card.condition,
        "probability":   round(float(card.probability), 2),
        "setup_hint":    card.setup_hint,
        "enablers":      list(card.enablers),
    }


def _compute(allies: list[str], top_n: int) -> dict:
    """Build the response payload from scratch (no cache)."""
    from agents.daemon_slayer.cc_pairing import compute_cc_pairing

    result = compute_cc_pairing(allies)
    cards = [_card_to_dict(c) for c in result.cards]
    if top_n is not None and top_n >= 0:
        cards = cards[:top_n]
    return {
        "ok":    True,
        "cards": cards,
        "count": len(cards),
    }


def _elapsed_ms(t0: float) -> int:
    return max(0, int((time.perf_counter() - t0) * 1000))


def _encode(payload: dict) -> bytes:
    """Strict JSON; a NaN / inf raises ValueError (S144-T-1176)."""
    return json.dumps(payload, allow_nan=False).encode("utf-8")


class _Captured:
    """A ``_send`` sink, so a shared helper's reply becomes this route's
    one (status, body) instead of a write of its own (S144-T-1174)."""

    def __init__(self) -> None:
        self.sent: tuple[int, bytes] | None = None

    def _send(self, status: int, body: bytes, _content_type: str) -> None:
        self.sent = (status, body)


def _build(h, t0: float) -> tuple[int, bytes]:
    """(status, body) for one request; raises only on an unexpected fault."""
    qs = parse_qs(urlparse(h.path).query or "", keep_blank_values=True)
    if "ally" not in qs:
        return (400, _encode({"ok": False, "error": "ally param required"}))

    ally_raw = (qs.get("ally") or [""])[0].strip()
    top_n = _parse_top_n((qs.get("top_n") or [""])[0].strip(_ASCII_BLANKS))
    ally_ids = _parse_champ_list(ally_raw)

    # RM-299b: compute_cc_pairing scores ally PAIRS - quadratic fan-out.
    sink = _Captured()
    if reject_oversized(sink, MAX_CHAMPION_LIST, ally=ally_ids) and sink.sent:
        return sink.sent
    if not ally_ids:
        return (200, _encode({
            "ok":         False,
            "reason":     "no_champions",
            "cards":      [],
            "count":      0,
            "elapsed_ms": _elapsed_ms(t0),
            "cached":     False,
        }))

    key = _cache_key(ally_ids, top_n)
    now = time.monotonic()
    cached = _cache_get(key, now)
    if cached is not None:
        payload = dict(cached)
        payload["cached"] = True
        payload["elapsed_ms"] = _elapsed_ms(t0)
        return (200, _encode(payload))

    try:
        payload = _compute(ally_ids, top_n)
    except ImportError as exc:
        log.warning("%s: DS engine import failed: %s: %s", _ROUTE,
                    type(exc).__name__, scrub_log(str(exc)))
        return (503, _encode({"ok": False, "error": "DS engine unavailable"}))
    except Exception as exc:  # noqa: BLE001 - degraded 503, cause logged
        log.warning("%s: DS engine compute failed: %s: %s", _ROUTE,
                    type(exc).__name__, scrub_log(str(exc)), exc_info=exc)
        return (503, _encode({"ok": False,
                              "error": "DS engine compute failed"}))

    cacheable = dict(payload)
    payload["cached"] = False
    payload["elapsed_ms"] = _elapsed_ms(t0)
    # Encoded before anything is cached (S144-T-1176): a body that is not
    # strict JSON raises into the fixed 500 and is never stored.
    body = _encode(payload)
    _cache_put(key, now, cacheable)
    return (200, body)


def _reply(h, status: int, body: bytes) -> None:
    """Send the ONE answer of a request.

    An OSError here means the client went away mid-response; answering it
    again would write a second status line onto the same dead connection,
    so it is logged at debug and dropped (S144-T-1174).
    """
    try:
        h._send(status, body, "application/json")
    except OSError as exc:
        log.debug("%s: client gone before %d was sent: %s",
                  _ROUTE, status, type(exc).__name__)


def _send_last_resort(h, exc: Exception) -> None:
    """Fixed 500, cause logged once with its type name (RM-835).

    send_error raises nothing before ``h._send`` for a real exception, so
    a failure here came from the send itself; it is logged and never
    re-sent, so a request is answered at most once (S144-T-1175).
    """
    try:
        send_error(h, exc, public_msg=_PUBLIC_500, fields={"ok": False},
                   log_traceback=True)
    except Exception as err:  # noqa: BLE001 - logged, never a second answer
        log.warning("%s: error reply not sent: %s", _ROUTE,
                    type(err).__name__)


def _serve_cc_pairing(h) -> None:
    """GET /api/cc-pairing handler."""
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
    (equals("/api/cc-pairing"), _serve_cc_pairing),
]

POST_ROUTES: list = []
