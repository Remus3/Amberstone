# arch: cc_conditional pressure panel backend | section=dashboard | frozen=no
"""GET /api/cc-conditional-pressure - ally vs enemy CONDITIONAL CC balance.

FIRST DASHBOARD UI CONSUMER of ``cc_conditional`` and the 5th overall
consumer of the ``cc_conditional`` ecosystem. Prior consumers (engine
math chain) shipped at ENGINE 1.38.0 + 1.39.0:

  1. cc_pressure (DIRECT, ENGINE 1.38.0, item 142 Slice A):
     ``compute_cc_pressure(champion, mode, include_conditional=False)``
     gains the opt-in kwarg. The CcPressureResult dataclass exposes
     ``conditional_cc_seconds`` (post-tenacity probability-weighted
     contribution) + ``conditional_entries`` (canonical Q-W-E-R tuple).
  2. compute_ehp (INDIRECT, ENGINE 1.39.0, item 143 Slice A):
     threads ``include_conditional`` through to per-enemy
     ``compute_cc_pressure`` calls so the EHP scorer's
     ``cc_blended_ehp`` field can reflect conditional CC.
  3. compute_hybrid (INDIRECT, ENGINE 1.39.0, item 143 Slice B):
     threads ``include_conditional`` to ALL 3 internal ``compute_ehp``
     call sites via the ``**_ehp_kwargs`` gating pattern.

This route is the FIRST DASHBOARD UI surface for the conditional CC
axis. It surfaces a champ-select chip comparing ally vs enemy
conditional CC seconds. The math is intentionally SYMMETRIC mirror of
``routes_cc_blended_ehp_threat.py`` (item 140 Slice A) but reads the
conditional contribution directly from ``CcPressureResult`` rather
than going through the EHP scorer - the conditional CC axis is a
SEPARATE signal from the cc_blended_ehp axis (the EHP axis blends
unconditional CC into a single number; this chip surfaces the
probability-weighted CONDITIONAL contribution standalone).

Request shape:
  GET /api/cc-conditional-pressure?ally=<champ,champ,...>
                                  &enemy=<champ,champ,...>
                                  [&mode=ARAM]

  ally   : comma-separated canonical DDragon ids ("Brand", "Mordekaiser",
           "TwistedFate"). Blank entries are silently skipped before
           handing to compute_cc_pressure (which itself fail-softs on
           unknown champions, mirrors per-spell registry contract).
  enemy  : symmetric.
  mode   : SR | ARAM | KIWI | ARENA | BRAWL, ASCII case-insensitive,
           ASCII blanks stripped. Defaults ARAM (the chip mounts during
           champ-select and ARAM/Mayhem is where aramTenacity actually
           shifts the post-tenacity conditional contribution). Anything
           else - a Unicode-blank-padded value, a non-ASCII spelling that
           upper-cases into a mode - falls to ARAM (S144-T-1192).

Response shape:
  {
    "ok":                       true,
    "mode":                     "ARAM",
    "ally_conditional_cc_s":    <float>,  # avg per ally
    "enemy_conditional_cc_s":   <float>,  # avg per enemy
    "ratio":                    <ally/enemy float>,
    "tier":                     "good" | "warn" | "bad",
    "ally_total_cc_seconds":    <float>,  # summed across ally roster
    "enemy_total_cc_seconds":   <float>,  # summed across enemy roster
    "elapsed_ms":               <int>,   # perf_counter, never negative
    "cached":                   <bool>
  }

Note: ``ally_conditional_cc_s`` + ``enemy_conditional_cc_s`` are
averages (sum / count) to mirror routes_cc_blended_ehp_threat. The
``ally_total_cc_seconds`` + ``enemy_total_cc_seconds`` fields carry
the summed values for tier-decision transparency. The SORTED cache key
below is safe: the body is a sum and a mean per side, and sum() of floats
is compensated (Python 3.12+), so a permuted roster computes the same
body (characterized by the s144t370 true-audit tests).

Failure modes (a raw exception string never reaches the client):
  - 400  ally OR enemy param literally missing (parse_qs returns no
         key for it), or a side longer than MAX_CHAMPION_LIST (RM-299b).
  - 200  ok=false reason="no_champions" when BOTH sides resolve to
         zero usable champions (blanks / empty inputs).
  - 200  ok=true ratio=1.0 tier="warn" when total_cc_seconds is 0.0
         on both sides (no registered conditional CC threat). The
         per-side averages are still 0.0 + surfaced for transparency.
  - 503  cc_pressure import fails ("DS engine unavailable") or the
         engine raises / returns a conditional_cc_seconds that is not a
         finite non-negative real for ANY champion ("DS engine compute
         failed"). Never cached. A failed champion used to be skipped,
         so a side whose every champion failed read as "no conditional
         CC" and the chip showed a confident FAVORABLE (ratio 1e9) or AT
         RISK for an engine fault, cached for 5 min (S144-T-1193). The
         cause is logged with its type name (and the traceback for a
         compute fault; S144-T-1190).
  - 500  any other fault, or a payload that is not strict JSON (NaN /
         inf), is the fixed {"ok": false, "error":
         "cc-conditional-pressure failed - see logs"} through
         dashboard._errors.send_error; never cached (S144-T-1191).

One answer per request: the reply is sent outside the error arm, so a
client gone mid-response (an OSError from the socket) is logged at
debug and dropped, never answered a second time on the same connection;
a failure of the last-resort error reply is logged, never re-sent
(S144-T-1189 / S144-T-1190).

SYMMETRIC CONSTRUCTION (load-bearing semantic, mirrors item 140):
  - The ALLY side averages conditional_cc_seconds across each ALLY
    champion (enemy conditional CC erodes ally fight effectiveness).
  - The ENEMY side averages conditional_cc_seconds across each ENEMY
    champion (ally conditional CC erodes enemy fight effectiveness).
  - Ratio is ally_avg / enemy_avg.
  - tier=good when ratio >= 1.05 - ENEMY carries MORE conditional CC
    threat to land on us (follow-up window for us; their CC will
    stick longer than ours conditionally). Wait - that's backwards
    for a defensive read.
  - Re-read: the chip surfaces who has MORE conditional CC THREAT.
    The convention here is the SAME as routes_cc_blended_ehp_threat:
    HIGHER ally number = GOOD for ally (we weather their CC better).
    For routes_cc_blended_ehp_threat that meant: ally has higher
    cc_blended_ehp = ally weathers better.
  - For this chip: a HIGH ally_conditional_cc_s means ally's CONDITIONAL
    CC on enemies is high; we're feeding the enemy roster's CC totals
    to ally side, so ratio>1 means OUR (ally) CC threat exceeds
    THEIRS, which is GOOD for us. The chip's framing matches.

Tier bands:
  ratio >= 1.05      -> "good"  (our conditional CC threat exceeds theirs)
  0.95 <= ratio < 1.05 -> "warn"  (even balance)
  ratio < 0.95       -> "bad"   (their conditional CC threat exceeds ours)

5-min TTL in-process cache keyed on (sorted_ally_tuple,
sorted_enemy_tuple, mode), bounded at ``_CACHE_MAX``
entries (expired entries dropped on write, RM-1329). Mode-aware so
ARAM and SR don't share
cache slots. Mirrors ``routes_cc_blended_ehp_threat`` discipline.
Timed on time.monotonic: a wall-clock step never keeps an entry fresh
and an entry stamped in the future is never served (S144-T-1187). A
cache hit is written to the socket after the lock is released
(S144-T-1188).

Don't-redo:
  * SYMMETRIC CONSTRUCTION is load-bearing. ALLY side feeds the
    ENEMY roster as the contributing source set, vice versa. Do NOT
    collapse to same-side feeds (would invert the threat-balance
    signal per the item 140 don't-redo).
  * Default mode is ARAM (chip mounts during champ-select where
    ARAM/Mayhem is the most common mode whose tenacity shifts the
    conditional CC contribution). SR + Arena still compute cleanly
    at identity tenacity.
  * Tier bands 1.05 / 0.95 mirror routes_cc_blended_ehp_threat
    exactly. Do NOT vary without retuning the panel tests AND
    keeping the two chips visually coherent.
  * cc_conditional ecosystem now has 5 consumers in production:
    cc_pressure direct + compute_ehp indirect + compute_hybrid
    indirect + (parallel slice) coach prompt + THIS dashboard UI.
"""
from __future__ import annotations

import json
import logging
import math
import threading
import time
from urllib.parse import parse_qs, urlparse

from core.log_scrub import scrub_log
from dashboard._dispatch import equals
from dashboard._errors import send_error
from dashboard._get_caps import MAX_CHAMPION_LIST, reject_oversized

log = logging.getLogger("rc.web_dashboard")

_ROUTE = "api/cc-conditional-pressure"
_PUBLIC_500 = "cc-conditional-pressure failed - see logs"

# 5-min response TTL mirrors routes_cc_blended_ehp_threat exactly.
_CACHE_TTL_S = 300.0
# key -> (stamped at, on time.monotonic; strict-JSON payload without the
# per-request cached / elapsed_ms overrides). Never mutated after insert,
# so a reader may use an entry after releasing the lock.
_CACHE: dict[tuple, tuple[float, dict]] = {}
_CACHE_LOCK = threading.Lock()
# RM-1329: the key carries caller champion strings, so bound the cache.
_CACHE_MAX = 256

# Tier band thresholds. Mirrors routes_cc_blended_ehp_threat exactly.
# See module docstring "Tier bands". Do not change without updating
# the test that pins these values.
_TIER_GOOD_THRESHOLD = 1.05
_TIER_BAD_THRESHOLD = 0.95

# Mode whitelist. The cc-pressure aggregator is mode-agnostic but
# aramTenacity only applies on ARAM-family modes. The dashboard chip
# defaults to ARAM because that's where the signal actually lives;
# SR / Arena / Brawl still compute cleanly (identity tenacity).
_DEFAULT_MODE = "ARAM"
_VALID_MODES = frozenset(("SR", "ARAM", "KIWI", "ARENA", "BRAWL"))

# S144-T-1192: str.strip() with no argument also strips Unicode blanks, and
# str.upper() folds non-ASCII letters into ASCII ones (dotless i -> I).
_ASCII_BLANKS = " \t\r\n\f\v"


def _parse_mode(raw: str) -> str:
    """ASCII case-insensitive mode; anything else falls to the default."""
    value = raw.strip(_ASCII_BLANKS)
    if not value or not value.isascii():
        return _DEFAULT_MODE
    value = value.upper()
    return value if value in _VALID_MODES else _DEFAULT_MODE


def _parse_champ_list(raw: str) -> list[str]:
    """Split a comma-separated DDragon-id list, strip blanks.

    Unknown ids (those not in the cc_pressure / cc_conditional
    registries) are NOT filtered here - compute_cc_pressure fail-softs
    on them per its contract (returns 0.0 conditional_cc_seconds). We
    only drop literal blanks here so "Brand,,Mordekaiser" doesn't
    carry a phantom entry into the average denominator.
    """
    if not raw:
        return []
    out: list[str] = []
    for part in raw.split(","):
        s = part.strip()
        if s:
            out.append(s)
    return out


def _tier_for(ratio: float) -> str:
    if ratio >= _TIER_GOOD_THRESHOLD:
        return "good"
    if ratio < _TIER_BAD_THRESHOLD:
        return "bad"
    return "warn"


def _cache_key(ally: list[str], enemy: list[str], mode: str) -> tuple:
    return (
        tuple(sorted(ally)),
        tuple(sorted(enemy)),
        mode,
    )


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


def _conditional_seconds(result) -> float:
    """The engine's ``conditional_cc_seconds`` as a finite non-negative float.

    A missing or None value is 0.0 (the empty-result contract). Anything
    else that is not a finite non-negative int / float (a bool, a str, NaN,
    inf, a negative) is an engine fault and raises ValueError, so the
    request is the 503, never a silently wrong ratio (S144-T-1193).
    """
    value = getattr(result, "conditional_cc_seconds", 0.0)
    if value is None:
        return 0.0
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(
            f"conditional_cc_seconds is {type(value).__name__}")
    value = float(value)
    if not math.isfinite(value) or value < 0.0:
        raise ValueError("conditional_cc_seconds is not a finite >= 0 real")
    return value


def _side_conditional(roster: list[str], mode: str) -> tuple[float, float, int]:
    """Compute (avg, total, scored_count) of conditional_cc_seconds for one side.

    Each champion in ``roster`` is scored via
    ``compute_cc_pressure(champion, mode, include_conditional=True)``.
    Unknown / blank entries contribute 0.0 and still count in the average
    (the cc_pressure fail-soft contract; the empty result returns
    ``conditional_cc_seconds=0.0``).

    A champion whose score RAISES is not skipped: skipping dropped it from
    the average, and a side whose every champion failed read as "no
    conditional CC" - a confident good / bad tier for an engine fault
    (S144-T-1193). The fault propagates to the handler's 503.

    Returns (avg, total, scored_count). When roster is empty, returns
    (0.0, 0.0, 0). When ALL entries score 0 (no registered conditional
    CC on any champ), the result is still (0.0, 0.0, len(roster)) - the
    chip rendering layer interprets total=0.0 on both sides as warn.
    """
    if not roster:
        return (0.0, 0.0, 0)
    from agents.daemon_slayer.cc_pressure import compute_cc_pressure

    values = [
        _conditional_seconds(
            compute_cc_pressure(champ, mode, include_conditional=True))
        for champ in roster
    ]
    total = sum(values)
    avg = total / len(values)
    return (avg, total, len(values))


def _compute(allies: list[str], enemies: list[str], mode: str) -> dict:
    """Build the response payload from scratch (no cache).

    The math (see module docstring): both sides score the
    ``conditional_cc_seconds`` field via
    ``compute_cc_pressure(include_conditional=True)``. Ally + enemy
    sides are computed independently; the chip then ratios + tiers.
    """
    ally_avg, ally_total, ally_scored = _side_conditional(allies, mode)
    enemy_avg, enemy_total, enemy_scored = _side_conditional(enemies, mode)

    if ally_scored == 0 and enemy_scored == 0:
        return {
            "ok":     False,
            "mode":   mode,
            "reason": "no_champions",
        }

    # When BOTH sides have zero registered conditional CC, the ratio
    # is not informative (no conditional CC threat on the table); the
    # chip should render in the neutral warn tier. This is the symmetric
    # identity contract pinned by MathTests::test_zero_cc_both_sides...
    if ally_total == 0.0 and enemy_total == 0.0:
        ratio = 1.0
        tier = "warn"
    elif enemy_avg == 0.0:
        # Ally has conditional CC, enemy has none. Ally CC threat
        # exceeds enemy's by definition; surface a saturated good
        # tier with a sentinel high ratio (clamp at a large finite
        # number rather than inf so JSON serialises cleanly).
        ratio = float("inf") if ally_avg > 0.0 else 1.0
        # Clamp inf to a large finite value for JSON safety (chip
        # renders the ratio as-is; an inf would NaN in JS).
        if ratio == float("inf"):
            ratio = 1e9
        tier = "good"
    elif ally_avg == 0.0:
        # Enemy has conditional CC, ally has none. Enemy CC threat
        # exceeds ours.
        ratio = 0.0
        tier = "bad"
    else:
        ratio = ally_avg / enemy_avg
        tier = _tier_for(ratio)

    return {
        "ok":                      True,
        "mode":                    mode,
        "ally_conditional_cc_s":   ally_avg,
        "enemy_conditional_cc_s":  enemy_avg,
        "ratio":                   ratio,
        "tier":                    tier,
        "ally_total_cc_seconds":   ally_total,
        "enemy_total_cc_seconds":  enemy_total,
    }


def _elapsed_ms(t0: float) -> int:
    return max(0, int((time.perf_counter() - t0) * 1000))


def _encode(payload: dict) -> bytes:
    """Strict JSON; a NaN / inf raises ValueError (S144-T-1191)."""
    return json.dumps(payload, allow_nan=False).encode("utf-8")


class _Captured:
    """A ``_send`` sink, so a shared helper's reply becomes this route's
    one (status, body) instead of a write of its own (S144-T-1189)."""

    def __init__(self) -> None:
        self.sent: tuple[int, bytes] | None = None

    def _send(self, status: int, body: bytes, _content_type: str) -> None:
        self.sent = (status, body)


def _build(h, t0: float) -> tuple[int, bytes]:
    """(status, body) for one request; raises only on an unexpected fault."""
    qs = parse_qs(urlparse(h.path).query or "", keep_blank_values=True)
    # keep_blank_values=True so we can distinguish "param literally
    # absent" (400) from "param present but empty" (200 ok=false
    # reason=no_champions). Default parse_qs collapses empty-valued
    # keys which would conflate the two cases.
    if "ally" not in qs or "enemy" not in qs:
        return (400, _encode({
            "ok":    False,
            "error": "ally and enemy params required",
        }))

    mode = _parse_mode((qs.get("mode") or [""])[0])
    ally_ids = _parse_champ_list((qs.get("ally") or [""])[0].strip())
    enemy_ids = _parse_champ_list((qs.get("enemy") or [""])[0].strip())

    # RM-299b: _side_conditional scores per champion - cap the fan-out.
    sink = _Captured()
    if (reject_oversized(sink, MAX_CHAMPION_LIST, ally=ally_ids,
                         enemy=enemy_ids) and sink.sent):
        return sink.sent
    # Both sides empty after parse -> no usable input.
    if not ally_ids and not enemy_ids:
        return (200, _encode({
            "ok":         False,
            "mode":       mode,
            "reason":     "no_champions",
            "elapsed_ms": _elapsed_ms(t0),
            "cached":     False,
        }))

    key = _cache_key(ally_ids, enemy_ids, mode)
    now = time.monotonic()
    cached = _cache_get(key, now)
    if cached is not None:
        payload = dict(cached)
        payload["cached"] = True
        payload["elapsed_ms"] = _elapsed_ms(t0)
        return (200, _encode(payload))

    try:
        payload = _compute(ally_ids, enemy_ids, mode)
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
    # Encoded before anything is cached (S144-T-1191): a body that is not
    # strict JSON raises into the fixed 500 and is never stored.
    body = _encode(payload)
    if payload.get("ok"):
        _cache_put(key, now, cacheable)
    return (200, body)


def _reply(h, status: int, body: bytes) -> None:
    """Send the ONE answer of a request.

    An OSError here means the client went away mid-response; answering it
    again would write a second status line onto the same dead connection,
    so it is logged at debug and dropped (S144-T-1189).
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
    re-sent, so a request is answered at most once (S144-T-1190).
    """
    try:
        send_error(h, exc, public_msg=_PUBLIC_500, fields={"ok": False},
                   log_traceback=True)
    except Exception as err:  # noqa: BLE001 - logged, never a second answer
        log.warning("%s: error reply not sent: %s", _ROUTE,
                    type(err).__name__)


def _serve_cc_conditional_pressure(h) -> None:
    """GET /api/cc-conditional-pressure handler."""
    t0 = time.perf_counter()
    try:
        status, body = _build(h, t0)
    except Exception as exc:  # noqa: BLE001
        # RM-835: a fixed line, never str(exc); send_error logs the cause
        # once, scrubbed, with its type name.
        _send_last_resort(h, exc)
        return
    _reply(h, status, body)


def _reset_caches() -> None:
    """Test-only: clear response cache."""
    with _CACHE_LOCK:
        _CACHE.clear()


GET_ROUTES = [
    (equals("/api/cc-conditional-pressure"), _serve_cc_conditional_pressure),
]

POST_ROUTES: list = []
