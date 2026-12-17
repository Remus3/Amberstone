# arch: cc_blended_ehp threat panel backend | section=dashboard | frozen=no
"""GET /api/cc-blended-ehp-threat - ally vs enemy CC-blended EHP balance.

FIRST DASHBOARD UI CONSUMER of ``cc_blended_ehp`` (closes item 139
carry (a)). The field had 3 prior consumers when this slice shipped:

  1. Engine math (item 137 commit 99164e8):
     ``agents.daemon_slayer.ehp.compute_ehp(enemy_champions=())``
     returns ``EhpResult.cc_blended_ehp`` - the blended_ehp value
     after a multiplicative CC-discount derived from
     ``compute_cc_pressure`` summed across the enemy roster.
  2. Coach prompt (item 138 Slice A commit 738c005):
     ``core.cc_blended_ehp_context.cc_blended_ehp_impact_line()``
     renders a single prompt line summarising the same number.
  3. DS scorer (item 139 Slice A commit 0523511):
     ``agents.daemon_slayer.hybrid.compute_hybrid(enemy_champions=())``
     swaps ``beta * blended_ehp`` for ``beta * cc_blended_ehp``
     inside the hybrid_score scalar.

This route is the FIRST DASHBOARD UI surface - a small champ-select
threat-tag chip that compares ally-team vs enemy-team cc_blended_ehp
ratios. For ALLY side, enemy CC erodes ally EHP, so we compute
``cc_blended_ehp`` for each ally with the ENEMY roster fed in as
``enemy_champions``. Symmetrically, for ENEMY side we feed the ALLY
roster (their CC erodes enemy EHP). The ratio
``ally_avg / enemy_avg`` is the load-bearing comparison: > 1.05
means ally CC weathers better (good); < 0.95 means enemy CC erodes
us more (bad); in between is warn (even).

Request shape:
  GET /api/cc-blended-ehp-threat?ally=<champ,champ,...>
                                &enemy=<champ,champ,...>
                                [&mode=ARAM]

  ally   : comma-separated canonical DDragon ids ("Annie", "Garen",
           "MonkeyKing"). Blank entries and unknown champions are
           silently skipped (mirrors compute_ehp's fail-soft
           contract on enemy_champions and compute_cc_pressure).
  enemy  : symmetric.
  mode   : SR | ARAM | KIWI | ARENA | BRAWL, ASCII case-insensitive,
           ASCII blanks stripped. Defaults ARAM (the panel surfaces
           during champ-select and ARAM/Mayhem are the modes where
           aramTenacity actually shifts the CC pressure value - SR is
           identity). Anything else - a Unicode-blank-padded value, a
           non-ASCII spelling that upper-cases into a mode - falls to
           ARAM (S144-T-1200).

Response shape:
  {
    "ok":                       true,
    "mode":                     "ARAM",
    "ally_avg_cc_blended_ehp":  <float>,
    "enemy_avg_cc_blended_ehp": <float>,
    "ratio":                    <ally/enemy float>,
    "tier":                     "good" | "warn" | "bad",
    "ally_total_cc_seconds":    <float>,   # operator CC summed
    "enemy_total_cc_seconds":   <float>,
    "elapsed_ms":               <int>,   # perf_counter, never negative
    "cached":                   <bool>
  }

Failure modes (a raw exception string never reaches the client):
  - 400  ally OR enemy param literally missing (parse_qs returns
         no key), or a side longer than MAX_CHAMPION_LIST (RM-299b).
  - 200  ok=false reason="no_champions" when BOTH sides resolve
         to zero usable champions (blanks / unknowns silently
         skipped on each side; empty inputs return early). An
         UNKNOWN champion is one the DS snapshot does not carry
         (compute_ehp raises KeyError for it); only that is skipped.
  - 200  ok=true ratio=1.0 tier="warn" when total_cc_seconds is
         0.0 on both sides (no registered CC threat - the chip
         shows even/no-threat). The averages are still computed
         and surfaced for caller transparency.
  - 503  DS data snapshot fails to import ("DS engine unavailable"),
         or fails to load, or compute_ehp raises for a champion the
         snapshot DOES carry, or returns a cc_blended_ehp /
         enemy_cc_pressure_s that is not a finite non-negative real
         ("DS engine compute failed"). Never cached. Such a champion
         used to be skipped like an unknown one, so it left its
         side's average and a side whose every champion failed read
         as "no champions" - a neutral or one-sided chip for an
         engine fault, cached for 5 min (S144-T-1201). The cause is
         logged with its type name (and the traceback for a compute
         fault; S144-T-1198).
  - 500  any other fault, or a payload that is not strict JSON (NaN /
         inf), is the fixed {"ok": false, "error":
         "cc-blended-ehp-threat failed - see logs"} through
         dashboard._errors.send_error; never cached (S144-T-1199).

One answer per request: the reply is sent outside the error arm, so a
client gone mid-response (an OSError from the socket) is logged at
debug and dropped, never answered a second time on the same connection;
a failure of the last-resort error reply is logged, never re-sent
(S144-T-1197 / S144-T-1198).

Tier bands:
  ratio >= 1.05      -> "good"  (ally CC weathers better)
  0.95 <= ratio < 1.05 -> "warn"  (even balance)
  ratio < 0.95       -> "bad"   (enemy CC erodes us more)

5-min TTL in-process cache keyed on (DS patch, sorted_ally_tuple,
sorted_enemy_tuple, mode), bounded at ``_CACHE_MAX``
entries (expired entries dropped on write, RM-1329). Mirrors
routes_post_game_rubric +
routes_ban_suggest 5-min TTL discipline. Timed on time.monotonic: a
wall-clock step never keeps an entry fresh and an entry stamped in the
future is never served (S144-T-1195). A cache hit is written to the
socket after the lock is released (S144-T-1196). The SORTED key is
safe: each side's body is a mean of per-champion values plus one
roster-level CC total that every champion of the side shares
(measured: compute_cc_pressure depends on the opposing roster and mode
only), and sum() of floats is compensated (Python 3.12+), so a
permuted roster computes the body the cache serves it (characterized
by the s144t371 true-audit tests).

Don't-redo:
  * Default mode is ARAM because the dashboard chip mounts during
    champ-select where ARAM/Mayhem are the modes whose tenacity
    actually moves the needle; SR can still be requested via
    explicit mode=SR.
  * The route deliberately uses canonical DDragon ids in the
    query string (not numeric DDragon keys). This matches the
    cc_pressure registry shape exactly and avoids a
    numeric-id->slug resolution step on the hot path. The frontend
    chip resolves ``CHAMPS.byId[numeric_id]`` once at render time.
  * Symmetric construction is the contract: ally side fed enemy
    roster in enemy_champions; enemy side fed ally roster. Do NOT
    feed the same-side roster (would compute self-vs-self which
    is meaningless for the comparison).
  * tier bands 1.05 / 0.95 are operator-tunable midpoints (sit
    next to the engine's _CC_EFFECTIVENESS_FACTOR=0.5 +
    _FIGHT_WINDOW_S=6.0 calibration constants). Do NOT change
    without retuning the panel tests too.
  * The DataSnapshot is loaded once per patch + memoized at module scope.
    When ``data/daemon_slayer/current.txt`` names another patch (a DS
    extract re-points it from another process) the snapshot is rebuilt on
    the next request, and the 300 s response cache is keyed by the patch
    the pointer named when the request began, so an extract is served
    without an RC restart (S144-Q-236, the routes_ds_knobs shape).
"""
from __future__ import annotations

import json
import logging
import math
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from core.ds_snapshot_cache import Built, still_current
from core.failed_load_gate import FailedLoadGate
from core.log_scrub import scrub_log
from dashboard._dispatch import equals
from dashboard._errors import send_error
from dashboard._get_caps import MAX_CHAMPION_LIST, reject_oversized

log = logging.getLogger("rc.web_dashboard")

_ROUTE = "api/cc-blended-ehp-threat"
_PUBLIC_500 = "cc-blended-ehp-threat failed - see logs"

# 5-min response TTL mirrors routes_post_game_rubric / routes_ban_suggest.
_CACHE_TTL_S = 300.0
# key -> (stamped at, on time.monotonic; strict-JSON payload without the
# per-request cached / elapsed_ms overrides). Never mutated after insert,
# so a reader may use an entry after releasing the lock. The key starts
# with the patch current.txt named when the request began (None when it is
# missing or blank), so an answer from another patch is a miss (S144-Q-236).
_CACHE: dict[tuple, tuple[float, dict]] = {}
_CACHE_LOCK = threading.Lock()
# RM-1329: the key carries caller champion strings, so bound the cache.
_CACHE_MAX = 256

# Lazy DS snapshot, loaded once per patch. S144-Q-236: the memo records the
# patch it was built from and is rebuilt when current.txt names another one
# (tools/daemon_slayer_extract.py rewrites it from another process). The DS
# data root is the one DataSnapshot.load() defaults to.
_DS_DIR = Path(__file__).resolve().parent.parent / "data" / "daemon_slayer"
_SNAPSHOT = None
_SNAPSHOT_BUILT: Built = None
_SNAPSHOT_LOCK = threading.Lock()
# Backs off a failing REBUILD (RM-443 shape); a first load is never gated.
_SNAPSHOT_GATE = FailedLoadGate()
# What a rebuild of a patch directory caught mid-extract can raise:
# SnapshotNotFound is a FileNotFoundError, a torn JSON file a ValueError, a
# wrong shape inside the canonicalizers a LookupError / TypeError.
_REBUILD_ERRORS = (OSError, ValueError, LookupError, TypeError,
                   AttributeError, RecursionError)

# Tier band thresholds. See module docstring "Tier bands". Do not change
# without updating the test that pins these.
_TIER_GOOD_THRESHOLD = 1.05
_TIER_BAD_THRESHOLD = 0.95

# Default per-champ level + items for the dashboard chip. Champ-select
# is pre-game, so we score at a mid-game proxy (level 11, 0 items) -
# the comparison is roster-vs-roster, not full-build vs full-build.
_DEFAULT_LEVEL = 11

# Mode whitelist. The cc-pressure aggregator is mode-agnostic but
# aramTenacity only applies on ARAM-family modes. The dashboard chip
# defaults to ARAM because that's where the signal actually lives;
# SR / Arena / Brawl still compute cleanly (identity tenacity).
_DEFAULT_MODE = "ARAM"
_VALID_MODES = frozenset(("SR", "ARAM", "KIWI", "ARENA", "BRAWL"))

# S144-T-1200: str.strip() with no argument also strips Unicode blanks, and
# str.upper() folds non-ASCII letters into ASCII ones (dotless i -> I).
_ASCII_BLANKS = " \t\r\n\f\v"


def _read_ds_patch() -> str:
    """Return the patch current.txt names, read as DataSnapshot.load does."""
    return (_DS_DIR / "current.txt").read_text(encoding="utf-8").strip()


def _cache_patch() -> str | None:
    """Return the response-cache patch (None: pointer unreadable or blank)."""
    try:
        return _read_ds_patch() or None
    except (OSError, ValueError):
        return None


def _load_snapshot():
    """Return the memoized DS DataSnapshot, rebuilt on a DS patch flip."""
    # A snapshot this loader built from another patch than current.txt names
    # now is rebuilt (S144-Q-236). While a rebuild fails the loaded snapshot
    # is served, the first failure of a streak is logged and the gate backs
    # off further attempts; an unreadable or blank pointer, or a snapshot
    # assigned to ``_SNAPSHOT`` from outside, is served as loaded. With
    # nothing loaded a failed load raises, as before (the route's 503).
    global _SNAPSHOT, _SNAPSHOT_BUILT
    with _SNAPSHOT_LOCK:
        loaded = _SNAPSHOT
        if still_current(loaded, _SNAPSHOT_BUILT, _read_ds_patch):
            return loaded
        from agents.daemon_slayer.data_loader import DataSnapshot

        if loaded is None:
            snap = DataSnapshot.load(data_root=_DS_DIR)
        else:
            if not _SNAPSHOT_GATE.should_attempt():
                return loaded
            try:
                snap = DataSnapshot.load(data_root=_DS_DIR)
            except _REBUILD_ERRORS as exc:
                if _SNAPSHOT_GATE.record_failure():
                    log.warning("%s: DS snapshot rebuild failed"
                                " (%s: %s) - serving patch %s", _ROUTE,
                                type(exc).__name__, scrub_log(str(exc)),
                                getattr(loaded, "patch", "?"))
                return loaded
        _SNAPSHOT_GATE.record_success()
        _SNAPSHOT = snap
        _SNAPSHOT_BUILT = (snap.patch, snap)
        return snap


def _parse_mode(raw: str) -> str:
    """ASCII case-insensitive mode; anything else falls to the default."""
    value = raw.strip(_ASCII_BLANKS)
    if not value or not value.isascii():
        return _DEFAULT_MODE
    value = value.upper()
    return value if value in _VALID_MODES else _DEFAULT_MODE


def _parse_champ_list(raw: str) -> list[str]:
    """Split a comma-separated DDragon-id list, strip blanks.

    Unknown ids (those not in the snapshot or not in the CC pressure
    registry) are NOT filtered here - _compute_side_avg skips a scored
    champion the snapshot does not carry, and compute_cc_pressure
    ignores an unknown opposing champion (its fail-soft contract). We only drop literal blanks here so an "Annie,,Garen"
    input doesn't carry a phantom entry.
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
    """Return the response-cache key; current.txt's patch comes first."""
    # Read when the key is built, BEFORE the compute: an answer whose
    # computation straddles a flip is keyed by the older patch and misses
    # afterwards (S144-Q-236).
    return (
        _cache_patch(),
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


def _engine_real(result, field: str) -> float:
    """``result.<field>`` as a finite non-negative float.

    A missing or None value is 0.0 (the pre-audit ``or 0.0`` reading of an
    empty result). Anything else that is not a finite non-negative int /
    float (a bool, a str, NaN, inf, a negative) is an engine fault and
    raises ValueError, so the request is the 503, never a silently wrong
    ratio (S144-T-1201).
    """
    value = getattr(result, field, 0.0)
    if value is None:
        return 0.0
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field} is {type(value).__name__}")
    value = float(value)
    if not math.isfinite(value) or value < 0.0:
        raise ValueError(f"{field} is not a finite >= 0 real")
    return value


def _known(snapshot, champ: str) -> bool:
    """True when the DS snapshot carries ``champ`` (compute_ehp's
    ``snapshot.champion`` lookup; an unknown id raises KeyError there)."""
    return champ in snapshot.champions


def _compute_side_avg(snapshot, allies: list[str], enemies: list[str],
                      mode: str) -> tuple[float, float, int]:
    """Compute the average cc_blended_ehp + total CC seconds for one side.

    Each champ in ``allies`` is scored via compute_ehp with ``enemies``
    threaded into enemy_champions. The summed enemy_cc_pressure_s is
    identical across all allies on the same side (compute_cc_pressure
    only depends on enemies + mode; measured over all 173 champions in
    every mode) - we still pull it from the first scored result for
    transparency.

    A champion the snapshot does not carry is skipped (the caller-typo
    fail-soft contract: compute_ehp raises KeyError for it). A champion
    the snapshot DOES carry whose score raises is NOT skipped: skipping
    dropped it from the average, and a side whose every champion failed
    read as "no champions" - a neutral or one-sided chip for an engine
    fault (S144-T-1201). The fault propagates to the handler's 503.

    Returns (avg_cc_blended_ehp, total_cc_seconds, scored_count).
    Returns (0.0, 0.0, 0) when no champion of the side is known.
    """
    known = [champ for champ in allies if _known(snapshot, champ)]
    if not known:
        return (0.0, 0.0, 0)
    from agents.daemon_slayer.ehp import compute_ehp

    values: list[float] = []
    total_cc_s = 0.0
    for champ in known:
        r = compute_ehp(
            snapshot,
            champ,
            level=_DEFAULT_LEVEL,
            item_ids=(),
            mode=mode,
            enemy_ad_share=0.5,
            enemy_ap_share=0.5,
            enemy_champions=enemies,
        )
        cc_s = _engine_real(r, "enemy_cc_pressure_s")
        values.append(_engine_real(r, "cc_blended_ehp"))
        if len(values) == 1:
            total_cc_s = cc_s

    avg = sum(values) / len(values)
    return (avg, total_cc_s, len(values))


def _compute(allies: list[str], enemies: list[str], mode: str) -> dict:
    """Build the response payload from scratch (no cache).

    The math (see module docstring):
      ALLY side  - cc_blended_ehp averaged across allies, with the
                   ENEMY roster fed as enemy_champions (their CC
                   erodes our EHP).
      ENEMY side - mirror: cc_blended_ehp averaged across enemies,
                   with the ALLY roster fed as enemy_champions.

    The ratio + tier follow.
    """
    snapshot = _load_snapshot()

    ally_avg, ally_total_cc, ally_scored = _compute_side_avg(
        snapshot, allies, enemies, mode,
    )
    enemy_avg, enemy_total_cc, enemy_scored = _compute_side_avg(
        snapshot, enemies, allies, mode,
    )

    if ally_scored == 0 and enemy_scored == 0:
        return {
            "ok":        False,
            "mode":      mode,
            "reason":    "no_champions",
        }

    # Tier + ratio. If either side has no scored champs, the ratio is
    # not meaningful - fall back to a neutral tier so the panel renders
    # cleanly without lying about balance.
    if ally_avg <= 0.0 or enemy_avg <= 0.0:
        ratio = 1.0
        tier = "warn"
    elif ally_total_cc == 0.0 and enemy_total_cc == 0.0:
        # No registered CC on either side - cc_blended_ehp == blended_ehp
        # by the identity contract; the ratio still reflects raw EHP
        # which is informative, but we clamp the tier to "warn" because
        # the chip's whole point is CC threat balance.
        ratio = ally_avg / enemy_avg if enemy_avg > 0.0 else 1.0
        tier = "warn"
    else:
        ratio = ally_avg / enemy_avg
        tier = _tier_for(ratio)

    return {
        "ok":                       True,
        "mode":                     mode,
        "ally_avg_cc_blended_ehp":  ally_avg,
        "enemy_avg_cc_blended_ehp": enemy_avg,
        "ratio":                    ratio,
        "tier":                     tier,
        "ally_total_cc_seconds":    ally_total_cc,
        "enemy_total_cc_seconds":   enemy_total_cc,
    }


def _elapsed_ms(t0: float) -> int:
    return max(0, int((time.perf_counter() - t0) * 1000))


def _encode(payload: dict) -> bytes:
    """Strict JSON; a NaN / inf raises ValueError (S144-T-1199)."""
    return json.dumps(payload, allow_nan=False).encode("utf-8")


class _Captured:
    """A ``_send`` sink, so a shared helper's reply becomes this route's
    one (status, body) instead of a write of its own (S144-T-1197)."""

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

    # RM-299b: compute runs per champion on each side - cap the fan-out.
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
    except Exception as exc:  # degraded 503, cause logged with exc_info
        log.warning("%s: DS engine compute failed: %s: %s", _ROUTE,
                    type(exc).__name__, scrub_log(str(exc)), exc_info=exc)
        return (503, _encode({"ok": False,
                              "error": "DS engine compute failed"}))

    cacheable = dict(payload)
    payload["cached"] = False
    payload["elapsed_ms"] = _elapsed_ms(t0)
    # Encoded before anything is cached (S144-T-1199): a body that is not
    # strict JSON raises into the fixed 500 and is never stored.
    body = _encode(payload)
    if payload.get("ok"):
        _cache_put(key, now, cacheable)
    return (200, body)


def _reply(h, status: int, body: bytes) -> None:
    """Send the ONE answer of a request.

    An OSError here means the client went away mid-response; answering it
    again would write a second status line onto the same dead connection,
    so it is logged at debug and dropped (S144-T-1197).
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
    re-sent, so a request is answered at most once (S144-T-1198).
    """
    try:
        send_error(h, exc, public_msg=_PUBLIC_500, fields={"ok": False},
                   log_traceback=True)
    except Exception as err:  # noqa: BLE001 - logged, never a second answer
        log.warning("%s: error reply not sent: %s", _ROUTE,
                    type(err).__name__)


def _serve_cc_blended_ehp_threat(h) -> None:
    """GET /api/cc-blended-ehp-threat handler."""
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
    """Test-only: clear response + snapshot caches."""
    # Also the snapshot's build record and its rebuild gate (S144-Q-236).
    global _SNAPSHOT, _SNAPSHOT_BUILT
    with _CACHE_LOCK:
        _CACHE.clear()
    with _SNAPSHOT_LOCK:
        _SNAPSHOT = None
        _SNAPSHOT_BUILT = None
        _SNAPSHOT_GATE.reset()


GET_ROUTES = [
    (equals("/api/cc-blended-ehp-threat"), _serve_cc_blended_ehp_threat),
]

POST_ROUTES: list = []
