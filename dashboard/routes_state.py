"""State / health / version routes.

Slice 2C (2026-05-01): handlers carved out of web_dashboard._Handler.
Group 2 - state-shaped GETs that the dashboard polls frequently.

Each route receives the BaseHTTPRequestHandler (`h`) as its sole
argument and uses `h._send(code, body, ctype)` to write the response.
Module-level GET_ROUTES is consumed by `dashboard._dispatch`.
"""
import functools
import hashlib
import json
from dashboard._errors import GENERIC_ERROR, send_error
import logging
import math
import os
import threading
import time
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler

from dashboard._context import APP_DIR, read_json, read_json_checked
from dashboard._dispatch import equals, prefix
from dashboard._json_flags import (
    bad_flag_body,
    coerce_json_flag,
    first_ambiguous_flag,
)
from dashboard._state_builder import build_state
from dashboard._writers import (
    atomic_write_json,
    force_vision_scan,
    set_pregame,
)
from tft.hud.publish import HUD

# Cost sweep 2026-08-02 (S6): /api/health/all calls _agent6_audit_outcomes_ex once
# per request and the scan below read + json.loads EVERY line of a file measured
# at 4,645,089 bytes / 5,813 lines - 33.5-47.0 ms of a 41.6-53.6 ms route, at a
# measured 0.134 req/s, growing monotonically because the file only appends.
#
# Keyed on the source file's identity rather than a clock: a TTL would trade
# health freshness for speed, and stale health is precisely the thing that must
# never be stale. A stat key invalidates on the very next request after a write,
# so the served body is byte-identical to the unmemoized scan at every moment.
#
# st_size is in the key because st_mtime_ns alone cannot carry the discrimination
# here: measured on both the repo and temp volumes, mtime advances in ~1 ms steps,
# so two writes in the same millisecond share a timestamp. Every mutation path
# changes the size - appends grow it, and Scheduler.compact rewrites only when the
# line count strictly drops (agents/agent1_lead/scheduler.py `Scheduler.compact`).
_A6_MEMO: tuple | None = None


def _agent6_audit_outcomes(max_count: int = 3) -> list:
    """Return the last ``max_count`` agent6-full-audit-pass final events from
    agents/state/task_queue.jsonl, oldest-first.

    Lane 8 cycle 19: this line used to read "Returns [] on any error", which was
    FALSE and contradicted the inline comment six lines down that correctly says
    a failed scan "yields a TRUNCATED list". The comment was right: a read that
    blows up mid-scan returns whatever had accumulated, which is `[]` only when
    the failure happened to come first. Malformed LINES are now skipped rather
    than aborting the scan, but a read FAILURE still truncates - which is
    exactly why the `_ex` form exists.

    Callers that must distinguish "scan failed" from "clean, nothing to report"
    want :func:`_agent6_audit_outcomes_ex` - see the note on its `scanned_clean`
    return. This wrapper keeps the historical list-only contract.
    """
    return _agent6_audit_outcomes_ex(max_count)[0]


def _agent6_audit_outcomes_ex(max_count: int = 3) -> tuple[list, bool]:
    """As :func:`_agent6_audit_outcomes`, plus whether the scan RAN TO COMPLETION.

    Lane 8 cycle 19: the list alone cannot carry that. An unreadable or
    mid-rewrite `task_queue.jsonl` returned `[]`, `len(last_two) >= 2` was then
    False, and `/api/health/all` fell through to a confident **green** - a read
    error and a clean audit history were indistinguishable to the health dot.
    MEASURED: with `read_text` raising OSError on the live 4.6 MB file, the
    rollup served `{"last_outcomes": [], "status": "green"}`. That file is
    append-only, growing, and rewritten by `Scheduler.compact`, so a read
    landing mid-rewrite is the realistic trigger. The module's own comment says
    "stale health is precisely the thing that must never be stale"; a false
    green is worse than stale.
    """
    global _A6_MEMO
    q = APP_DIR / "agents" / "state" / "task_queue.jsonl"
    if not q.exists():
        return [], True  # no history yet is a CLEAN scan, not a failed one
    try:
        st = q.stat()
        sig = (st.st_mtime_ns, st.st_size, max_count)
    except OSError:
        sig = None
    memo = _A6_MEMO
    if sig is not None and memo is not None and memo[0] == sig:
        # Copied out so a caller mutating the list cannot corrupt the memo.
        return list(memo[1]), True  # only a clean scan is ever memoized
    outcomes: list = []
    # A read that blew up mid-scan yields a TRUNCATED list, and memoizing that
    # would pin a wrong answer until the file next changes. Only a scan that ran
    # to completion is cacheable.
    scanned_clean = True
    try:
        for raw_entry in q.read_text(encoding="utf-8", errors="replace").splitlines():
            raw = raw_entry.strip()
            if not raw:
                continue
            try:
                ev = json.loads(raw)
            except (json.JSONDecodeError, ValueError):
                continue
            # Lane 8 cycle 19: the loop validated JSON SYNTAX but never JSON
            # SHAPE. A line that parses to a non-object (`123`, `"x"`, `[1,2]`)
            # made `ev.get` raise AttributeError, and the `except` below is
            # OUTSIDE this loop, so one bad line aborted the scan for the whole
            # file. Because the caller keeps the TAIL (`outcomes[-max_count:]`),
            # the entries lost were always the most RECENT ones - exactly the
            # failures the yellow dot exists to report. Measured: a single
            # scalar line flipped /api/health/all from yellow to GREEN while
            # agent6 was failing consecutively. Skip it like an unparseable one.
            if not isinstance(ev, dict):
                continue
            task = ev.get("task") or {}
            if not isinstance(task, dict):
                continue
            if task.get("op") != "agent6-full-audit-pass":
                continue
            if ev.get("event") not in ("completed", "failed", "reclassified_completed"):
                continue
            # Lane 8 cycle 19: `last_error` is raw subprocess stderr from the
            # agent runner and this dict is serialized into the /api/health/all
            # body. MEASURED live 2026-08-30: it served 227 characters of raw
            # `claude` CLI stderr naming an auth env var, on a port confirmed
            # reachable off-loopback the same day. CLAUDE.md "Error Handling":
            # log the raw text, serve a friendly degraded line. The key is kept
            # (str or None, same as before) so the served shape is unchanged -
            # no consumer reads it (the `fetch("/api/health/all")` in web/js/main.js is the only fetcher).
            raw_err = task.get("last_error")
            if raw_err:
                log.warning("agent6 task %s last_error: %s",
                            task.get("id"), raw_err)
            outcomes.append({
                "task_id": task.get("id"),
                "event": ev.get("event"),
                "ts": ev.get("ts"),
                "status": task.get("status"),
                "last_error": GENERIC_ERROR if raw_err else None,
            })
    except Exception as exc:  # noqa: BLE001
        log.warning("agent6 audit-outcomes scan: %s: %s",
                    type(exc).__name__, exc)
        scanned_clean = False
    # RM-244(d): `outcomes[-0:]` is `outcomes[0:]` - max_count=0 returned
    # EVERYTHING and a negative count dropped from the wrong end.
    result = outcomes[-max_count:] if max_count > 0 else []
    if sig is not None and scanned_clean:
        _A6_MEMO = (sig, list(result))
    return result, scanned_clean


log = logging.getLogger("rc.web_dashboard")


def _as_list(value: object) -> list:
    """RM-415 envelope coercion seam: ``value`` when it is a list, else ``[]``.

    ``data.get("allPlayers") or []`` substitutes only for a MISSING / falsey
    value; a retyped non-iterable (bool, int, float) reached the ``for`` and
    raised TypeError, which every caller here caught and logged - silently
    discarding the live answer. core/liveclient_cache.py validates only the
    top-level envelope, so inner fields arrive untouched.
    """
    return value if isinstance(value, list) else []


def _payload_int(payload: dict, key: str, default: int,
                 lo: int | None = None, hi: int | None = None) -> int:
    """RM-1328: an integer field of a JSON POST body, never a 500.

    The bare ``int(payload.get(key) or default)`` form raised OverflowError
    on ``Infinity`` / ``1e400`` (json.loads accepts both), ValueError on
    ``NaN`` and on a non-numeric string, and TypeError on a list or object;
    every route here let that fall to its outer ``except`` and answered 500.
    Anything that is not an integer-like value takes ``default``, as a
    missing or falsey value always did. A JSON boolean is not an integer
    either (``int(True)`` read as 1), so it takes the default too. The result
    is clamped to ``[lo, hi]`` when given.

    Over HTTP this is the SECOND layer on /api/ds-preview and
    /api/build-order: their request model (``dashboard/api_schema.py``,
    RM-243) answers 400 ``bad_request_body`` first for NaN, Infinity,
    "abc", a list or 7.9, so here only what the model admits arrives (a
    boolean, 0, an out-of-range integer). /api/console-error has no model,
    so there this is the only guard (s160, q090).
    """
    raw = payload.get(key)
    if not raw or isinstance(raw, bool):
        n = default
    else:
        try:
            n = int(raw)
        except (TypeError, ValueError, OverflowError):
            n = default
    if lo is not None:
        n = max(lo, n)
    if hi is not None:
        n = min(hi, n)
    return n


def _as_str(value: object) -> str:
    """RM-456 sibling of ``_as_list``: ``value`` when it is a str, else ``""``.

    Same rule as ``core.enemy_aware_stats._as_str``, which the name matcher behind
    ``_resolve_my_champion`` uses; kept module-local like ``_as_list``.
    """
    return value if isinstance(value, str) else ""


# RC2 6.3 (L4): the dashboard update cadence is ONE tunable shared by the
# /api/state TTL cache AND the SSE re-build tick. The IO timing map
# (docs/_archive/2026-07-28-research-consolidation/RC2_RESEARCH_io_timing_map.md) flagged that these two MUST
# match (a TTL shorter than the tick wastes builds; longer stalls the stream)
# yet they were two independent 1.0s literals that could silently drift.
# Folding them into one constant makes the invariant structural. Default
# halved 1.0 -> 0.5s (operator-approved E12/L4): halves worst-case "champ
# select updates slow" latency with no new connections (SSE is push) and the
# 2x build/s bounded by the _deterministic_coaching 3.0s DS-call TTL. Clamped
# to a floor so a 0/garbage override never spins a 0s-sleep SSE loop or a 0s
# TTL (every tick rebuilds). Env-tunable to restore 1.0 if ever needed.
# RM-244(c): and to a CEILING - "inf" or "1e9" used to freeze the TTL cache
# permanently and make the SSE loop `time.sleep(inf)`. A non-finite value
# (including "nan", which compares False against both bounds) is garbage and
# falls back to the default.
_STATE_CADENCE_FLOOR_S = 0.1
_STATE_CADENCE_CEIL_S = 5.0


def _state_cadence_s() -> float:
    try:
        v = float(os.environ.get("RC_STATE_CADENCE_SEC", "0.5"))
    except (TypeError, ValueError):
        v = 0.5
    if not math.isfinite(v):
        v = 0.5
    return min(_STATE_CADENCE_CEIL_S, max(_STATE_CADENCE_FLOOR_S, v))


_STATE_CADENCE_S = _state_cadence_s()

# /api/state cache - populated lazily on first hit; declared at module
# scope so the request handler can rebind it. _STATE_CADENCE_S TTL absorbs
# high-frequency dashboard polls (5+ tabs polling tightly would
# otherwise duplicate the vision-relay round-trip in _build_state).
_STATE_CACHE_PAYLOAD: bytes | None = None
_STATE_CACHE_TS: float = 0.0
_STATE_CACHE_GEN: int = 0               # RM-245(c): bumped per completed build
_STATE_BUILD_LOCK = threading.Lock()    # RM-245(c): one builder at a time

# S7 instrumentation (2026-06-10, operator report "champ select updates
# slow"): a build_state() that creeps past the SSE tick stretches every
# update the dashboard sees, but nothing logged the cost. One WARN per
# slow build (rare by construction) names the phase so the next slow
# champ select self-diagnoses from the log.
_SLOW_BUILD_WARN_S = 0.25


def _timed_build_state() -> dict:
    t0 = time.monotonic()
    state = build_state()
    elapsed = time.monotonic() - t0
    if elapsed >= _SLOW_BUILD_WARN_S:
        phase = ""
        try:
            phase = (state.get("lcu") or {}).get("phase") or ""
        except Exception:  # noqa: BLE001
            pass
        log.warning("state-build slow: %dms phase=%s",
                    int(elapsed * 1000), phase or "?")
    return state


def _state_payload_cached() -> bytes:
    """Serialized /api/state payload behind the shared _STATE_CADENCE_S TTL cache.

    Cycle-8 audit (slice B): previously only _serve_state used the TTL
    cache while every SSE subscriber re-ran a full build_state() per 1s
    tick - N tabs duplicated the LCU/liveclient round-trips + the
    deterministic compute N times per second. Both paths share this
    helper now; the SSE tick equals the TTL (both _STATE_CADENCE_S, RC2
    6.3) so freshness is unchanged. The cache HIT path stays lock-free; a
    MISS is single-flight since RM-245(c) (see below). Raises on build
    failure - callers keep their own degradation (500 for /api/state, no
    event at all for SSE, RM-245(a))."""
    global _STATE_CACHE_PAYLOAD, _STATE_CACHE_TS, _STATE_CACHE_GEN
    now = time.monotonic()
    if _STATE_CACHE_PAYLOAD is not None and (now - _STATE_CACHE_TS) < _STATE_CADENCE_S:
        return _STATE_CACHE_PAYLOAD
    # RM-245(c): in-flight dedupe. The "unlocked on purpose" reasoning above
    # holds only for a FAST build; logs/ carried 542 `state-build slow` lines
    # at 1003-1699 ms against the 0.5 s TTL, so every subscriber missed on
    # every tick and ran its own concurrent LCU + relay round-trip. Now ONE
    # caller builds; the others wait on the lock and take the payload it
    # produced (the generation moved while they waited) instead of
    # rebuilding. A failed build raises to the builder only; a waiter then
    # tries once itself, so a transient failure is not amplified.
    gen_seen = _STATE_CACHE_GEN
    with _STATE_BUILD_LOCK:
        if gen_seen != _STATE_CACHE_GEN and _STATE_CACHE_PAYLOAD is not None:
            return _STATE_CACHE_PAYLOAD
        now = time.monotonic()
        if (_STATE_CACHE_PAYLOAD is not None
                and (now - _STATE_CACHE_TS) < _STATE_CADENCE_S):
            return _STATE_CACHE_PAYLOAD
        payload = json.dumps(_timed_build_state()).encode("utf-8")
        _STATE_CACHE_PAYLOAD = payload
        _STATE_CACHE_TS = time.monotonic()
        _STATE_CACHE_GEN += 1
        return payload


@functools.lru_cache(maxsize=1)  # parsed once per build, not per subscriber
def _payload_is_tft(payload: bytes) -> bool:
    """Return whether a serialized /api/state is a TFT one."""
    doc = json.loads(payload)
    return isinstance(doc, dict) and doc.get("mode_key") == "tft"


def _with_tft_hud(payload: bytes) -> bytes:
    """Return the payload with the live ``tft_hud`` block on it (TFT-HUD-01)."""
    # Joined to the cached bytes at serve time, so a screen read shows at once
    # instead of after the next build. Outside a TFT game, or with nothing read,
    # the payload is returned unchanged.
    try:
        block = HUD.block()
        if block is None or not _payload_is_tft(payload):
            return payload
        return payload[:-1] + b', "tft_hud": ' + json.dumps(block).encode("utf-8") + b"}"
    except (TypeError, ValueError) as exc:  # the block never costs the payload
        log.warning("tft_hud: %s", exc)
        return payload


# --- capability-gap shadow telemetry (L4 Phase-D consumer, item 632) ---------
# Default-OFF (RC flip discipline): when RC_CAPGAP_SHADOW is truthy, the live
# /api/state path computes core.ds_capability_gap.build_capability_gap from the
# liveclient snapshot and LOGS the top capability deficit. It adds no served
# field, never raises, and is throttled to one line per _CAPGAP_THROTTLE_S.
_CAPGAP_THROTTLE_S = 30.0
_capgap_last_log = float("-inf")  # never logged; monotonic stamp (S144-P-371)


def _resolve_my_champion(liveclient_data) -> str:
    """Active player's DDragon championName from a liveclient snapshot, else "".

    The rows come from ``enemy_aware_stats.active_player_rows``, the matcher
    behind ``active_player_team``, so champion and team describe one player. A
    full Riot ID wins; rows that share only the game name and disagree on the
    champion are ambiguous and give "", never the first row (S144-T-3304).
    """
    from core.enemy_aware_stats import active_player_rows

    champs = {_as_str(p.get("championName")) for p in active_player_rows(liveclient_data)}
    return champs.pop() if len(champs) == 1 else ""


def _capgap_shadow_eval(liveclient_data, mode: str = "SR"):
    """Resolve my champ + enemy comp from a liveclient snapshot and return the
    capability-gap verdict dict, or None when uncomputable / no gap fired.
    Pure (no IO), never raises."""
    try:
        from core.ds_capability_gap import build_capability_gap
        from core.enemy_aware_stats import active_player_team

        my_champ = _resolve_my_champion(liveclient_data)
        if not my_champ:
            return None
        my_team = active_player_team(liveclient_data)
        if not my_team:
            return None
        # RM-461: a non-string championName is REFUSED (skipped) through the
        # same _as_str _resolve_my_champion uses, not stringified into a fake
        # enemy like "5" or "True". Valid string names are unchanged.
        enemies = [
            _as_str(p.get("championName"))
            for p in _as_list(liveclient_data.get("allPlayers"))
            if isinstance(p, dict) and p.get("team") != my_team
            and _as_str(p.get("championName"))
        ]
        res = build_capability_gap(my_champ, enemies, mode)
        return res if res.get("applies") else None
    except Exception as exc:  # noqa: BLE001 - shadow telemetry never breaks /api/state
        log.debug("capgap-shadow eval: %s", exc)
        return None


def _capgap_shadow_log():
    """Default-OFF shadow telemetry: log the live capability-gap top deficit.
    Returns the verdict dict it logged (for tests), or None. Never raises."""
    global _capgap_last_log
    if os.environ.get("RC_CAPGAP_SHADOW", "0").strip().lower() not in ("1", "true", "yes", "on"):
        return None
    now = time.monotonic()
    if now - _capgap_last_log < _CAPGAP_THROTTLE_S:
        return None
    try:
        from core.liveclient_cache import get as _lc_get

        snap = _lc_get()
        if snap.data is None or snap.age_s >= 8.0:
            return None
        res = _capgap_shadow_eval(snap.data)
        if res:
            _capgap_last_log = now
            top = (res.get("gaps") or [{}])[0]
            log.info(
                "capgap-shadow: champ=%s top_gap=%s demand=%s verdict=%s",
                res.get("my_champion"), res.get("top_gap"),
                top.get("demand_count"), res.get("verdict"),
            )
        return res
    except Exception as exc:  # noqa: BLE001
        log.debug("capgap-shadow log: %s", exc)
        return None


def _serve_state(h) -> None:
    try:
        code, body = 200, _with_tft_hud(_state_payload_cached())
    except Exception as exc:  # noqa: BLE001
        log.warning("api/state: %s", exc)
        code, body = 500, b'{"error":"state_build_failed"}'
    # Outside the try: a client lost mid-reply is not a failed build and must
    # not get a second response (S144-T-3234).
    h._send(code, body, "application/json")
    # Shadow telemetry side-effect - never affects the response (default OFF).
    try:
        _capgap_shadow_log()
    except Exception:  # noqa: BLE001
        pass


# /api/state-stream SSE - Tier 4 #16 (2026-05-01). Pushes /api/state
# payload on change + heartbeat every _SSE_HEARTBEAT_S so the dashboard
# can skip its dedicated LCU poller and HTTP-fallback /api/state polls
# while a stream is connected. EventSource on the client auto-reconnects
# on disconnect, so we cap connection lifetime at _SSE_MAX_DURATION_S
# to keep dispatcher threads from accumulating across long sessions.
_SSE_TICK_S         = _STATE_CADENCE_S  # re-build cadence; SHARED with the TTL (RC2 6.3)
_SSE_HEARTBEAT_S    = 15.0    # max idle gap before a forced emit
_SSE_MAX_DURATION_S = 600.0   # close + let client reconnect after 10min
_SSE_MAX_SUBSCRIBERS = 8      # cap concurrent open streams
_SSE_WRITE_STALL_S  = 60.0    # per-write socket bound; same as /api/events
_sse_count = 0
_sse_count_lock = threading.Lock()


def _arm_write_stall(h):
    """Bound every socket write by _SSE_WRITE_STALL_S. Returns (sock, prior)
    to restore, or None when the handler has no settable socket (tests).

    dashboard/server.py hands the handler an UNTIMED socket, so without this
    a client that stops reading blocks the write once the send buffer fills,
    holding the thread and a subscriber slot forever: the lifetime cap is
    only checked between writes (s144 true-audit, RM-1032)."""
    sock = getattr(h, "connection", None)
    if not callable(getattr(sock, "settimeout", None)):
        return None
    try:
        prior = sock.gettimeout()
        sock.settimeout(_SSE_WRITE_STALL_S)
    except OSError:
        return None
    return sock, prior


def _restore_timeout(armed) -> None:
    if armed is None:
        return
    sock, prior = armed
    try:
        sock.settimeout(prior)
    except OSError:
        pass


def _claim_sse_slot() -> bool:
    # Takes one subscriber slot; False (nothing taken) when the house is full.
    global _sse_count
    with _sse_count_lock:
        if _sse_count >= _SSE_MAX_SUBSCRIBERS:
            return False
        _sse_count += 1
        return True


def _write_state_frame(h: BaseHTTPRequestHandler, payload: bytes) -> bool:
    """Write one SSE state frame; return False when the client is gone."""
    try:
        h.wfile.write(b"data: " + payload + b"\n\n")
        h.wfile.flush()
    except OSError:
        return False
    return True


def _stream_tick(h: BaseHTTPRequestHandler, base: bytes, hud_seen: int,
                 last_hash: "bytes | None", last_emit: float) -> "tuple[bytes, float] | None":
    """Stream one built state for one tick; return the new (hash, emit time)."""
    # None: the client is gone. TFT-HUD-01: a HUD read inside the tick goes out
    # on the state in hand, without waiting for the tick or for a rebuild.
    tick_end = time.monotonic() + _SSE_TICK_S
    while True:
        payload = _with_tft_hud(base)
        ph = hashlib.md5(payload, usedforsecurity=False).digest()
        now = time.monotonic()
        if ph != last_hash or (now - last_emit) >= _SSE_HEARTBEAT_S:
            if not _write_state_frame(h, payload):
                return None
            last_hash, last_emit = ph, now
        if payload is base:  # no HUD block: nothing to wake for
            time.sleep(_SSE_TICK_S)
            return last_hash, last_emit
        left = tick_end - time.monotonic()
        if left <= 0:
            return last_hash, last_emit
        hud_seen = HUD.wait(hud_seen, left)


def _serve_state_stream(h) -> None:
    r"""Long-lived SSE response. Streams /api/state payloads as `data: ...\n\n`
    events whenever the JSON hash changes, plus a periodic heartbeat so a
    closed connection drops within ~15s instead of accumulating silently.
    A client that stays connected but stops reading is dropped once one
    write stalls past _SSE_WRITE_STALL_S. Lifetime and heartbeat run on the
    monotonic clock, so a wall-clock step cannot stretch either. A peer lost
    at any write, the headers included, ends the stream quietly."""
    global _sse_count
    if not _claim_sse_slot():
        # Sent with the lock free: a refused client that does not read must not
        # block other requests or an ending stream's slot release.
        h._send(503, b'{"error":"too_many_subscribers"}', "application/json")
        return
    armed = None
    try:
        armed = _arm_write_stall(h)
        # Send the SSE response headers manually - `_send` sets a
        # Content-Length, which would terminate the response after
        # the first chunk.
        h.send_response(200)
        h.send_header("Content-Type", "text/event-stream")
        h.send_header("Cache-Control", "no-store")
        h.send_header("Connection", "close")  # one-shot per connection
        h.send_header("X-Accel-Buffering", "no")
        try:
            sock = h.connection
            if hasattr(sock, "cipher") and callable(sock.cipher):
                h.send_header("Strict-Transport-Security", "max-age=31536000")
        except Exception:  # noqa: BLE001
            pass

        last_hash: bytes | None = None
        last_emit = 0.0
        start = time.monotonic()
        # Suggested retry delay if the connection drops (browsers honor this).
        try:
            h.end_headers()  # the first socket write
            h.wfile.write(b"retry: 2000\n\n")
            h.wfile.flush()
        except OSError:
            return

        while time.monotonic() - start < _SSE_MAX_DURATION_S:
            # Cycle-8 audit (slice B): go through the shared _STATE_CADENCE_S TTL
            # payload cache so N subscribers + the HTTP poller dedupe to
            # one build_state() per second instead of N+1.
            hud_seen = HUD.generation()  # before the block is read: no change is missed
            try:
                base = _state_payload_cached()
            except Exception as exc:  # noqa: BLE001
                log.warning("state-stream build: %s", exc)
                # RM-245(a): this used to send `data: {}`, which the client
                # applies as AUTHORITATIVE EMPTY STATE - it nulls six cached
                # fields, flips the view router to "client", and stamps
                # lastSseTs, which holds the HTTP-fallback repair off for 4 s.
                # Decision: send NO data event. An SSE comment line keeps the
                # connection alive and is ignored by EventSource; with no
                # fresh event, the client's own fallback poll runs and the
                # /api/state 500 path keeps the last-good render.
                try:
                    h.wfile.write(b": state-build-failed\n\n")
                    h.wfile.flush()
                except (OSError, ConnectionError):
                    return
                time.sleep(_SSE_TICK_S)
                continue
            sent = _stream_tick(h, base, hud_seen, last_hash, last_emit)
            if sent is None:
                return  # client disconnected
            last_hash, last_emit = sent
    finally:
        _restore_timeout(armed)
        with _sse_count_lock:
            _sse_count -= 1


def _serve_health(h) -> None:
    d = read_json("ops/runtime/health.json")
    # AUDIT 2026-04-28: stamp the canonical RC app version.
    try:
        from core.version import version_string as _vs
        d["rc_version"] = _vs()
    except Exception:  # noqa: BLE001
        d["rc_version"] = ""
    h._send(200, json.dumps(d).encode("utf-8"), "application/json")


#: RM-191: health.json older than this reads as a STALE heartbeat (the writer
#: ticks every ~1 s; 15 s absorbs a GC pause or a slow state provider).
_RC_HEARTBEAT_STALE_S = 15.0
#: RM-191: a DevRuntime fatal within this window turns the rollup yellow.
_RC_FATAL_RECENT_S = 300.0
#: Y-13: the /api/health/all sub-probe blocks whose unknown or errored result
#: is named in `why` and caps the rollup at yellow ("rc" is the health.json
#: read itself, judged by alive/staleness, not a sub-probe).
_HEALTH_SUBPROBES = ("vision", "daemon_slayer", "supervisor", "cost",
                     "agent6", "rc_fatal")


def _serve_health_all(h) -> None:
    # Consolidated rollup: RC health + vision-server health +
    # supervisor PID lock view + cost-banner state. One green/
    # yellow/red dot for the dashboard top-right.
    try:
        rollup = {"rc": read_json("ops/runtime/health.json")}
        try:
            with urllib.request.urlopen("http://127.0.0.1:8889/health", timeout=2) as r:
                rollup["vision"] = json.loads(r.read())
        except Exception as e:  # noqa: BLE001
            log.warning("health/all vision probe: %s: %s", type(e).__name__, e)
            rollup["vision"] = {"alive": False, "error": GENERIC_ERROR}
        try:
            with urllib.request.urlopen("http://127.0.0.1:8860/health", timeout=2) as r:
                ds_data = json.loads(r.read())
                rollup["daemon_slayer"] = {**ds_data, "alive": ds_data.get("status") == "ok"}
        except Exception as e:  # noqa: BLE001
            log.warning("health/all daemon-slayer probe: %s: %s", type(e).__name__, e)
            rollup["daemon_slayer"] = {"alive": False, "error": GENERIC_ERROR}
        try:
            sup = read_json("ops/runtime/supervisor.pid")
            # AUDIT 2026-04-29: also surface oslock state - when the
            # .oslock sidecar exists, the OS-level msvcrt byte-range
            # lock is held by the supervisor process.
            oslock_path = APP_DIR / "ops" / "runtime" / "supervisor.pid.oslock"
            rollup["supervisor"] = {
                "pid":       sup.get("pid"),
                "run_id":    sup.get("run_id"),
                "locked_at": sup.get("locked_at"),
                "oslock_present": oslock_path.exists(),
            }
        except Exception as e:  # noqa: BLE001
            log.warning("health/all supervisor probe: %s: %s", type(e).__name__, e)
            rollup["supervisor"] = {"error": GENERIC_ERROR}
        try:
            from core.version import version_string as _vs
            rollup["rc_version"] = _vs()
        except Exception:  # noqa: BLE001
            rollup["rc_version"] = ""
        try:
            from core.cost_tracker import get_tracker as _gt
            rollup["cost"] = {"banner": _gt().banner_state(),
                              "today_usd": _gt().daily_spend().get("total_usd", 0.0)}
        except Exception as e:  # noqa: BLE001
            log.warning("health/all cost probe: %s: %s", type(e).__name__, e)
            rollup["cost"] = {"error": GENERIC_ERROR}
        try:
            agent6_outcomes, a6_scan_ok = _agent6_audit_outcomes_ex(max_count=3)
            # Defence in depth at the serialization boundary. The producer above
            # already scrubs, but this is the point where the dict reaches the
            # wire, and this leak class has now recurred three times (RM-134 on
            # the shared envelope, lane 8 cycle 18 on routes_diag, cycle 19
            # here). A future edit to the producer must not be able to reopen it.
            agent6_outcomes = [
                {**o, "last_error": GENERIC_ERROR} if o.get("last_error") else o
                for o in agent6_outcomes
            ]
            last_two = agent6_outcomes[-2:]
            consecutive_fails = (
                len(last_two) >= 2
                and all(o.get("event") == "failed" for o in last_two)
            )
            # Lane 8 cycle 19: a scan that did not run to completion must NOT
            # read as green. `[]` from an unreadable file used to be
            # indistinguishable from `[]` meaning "clean history", so an I/O
            # error on the 4.6 MB append-only queue reported a confident green.
            # "unknown" is the honest third state, and it is the value this
            # handler already uses when the whole agent6 probe raises.
            rollup["agent6"] = {
                "last_outcomes": agent6_outcomes,
                "status": ("yellow" if consecutive_fails
                           else "green" if a6_scan_ok else "unknown"),
            }
        except Exception as e:  # noqa: BLE001
            log.warning("health/all agent6 probe: %s: %s", type(e).__name__, e)
            rollup["agent6"] = {"error": GENERIC_ERROR, "status": "unknown"}
        # RM-191: the DevRuntime fatal record, read IN-PROCESS (the dashboard
        # runs inside the RC process) so it is visible even while the
        # health.json write is the thing failing, plus the heartbeat age -
        # the 2026-08-09 outage was a frozen health.json that still read
        # alive=true from a live pid.
        rc_fatal_recent = False
        rc_fatal_age_s = None
        try:
            from ops.rc_dev_runtime import fatal_stats as _fatal_stats
            rollup["rc_fatal"] = _fatal_stats()
            _last = rollup["rc_fatal"].get("last_at")
            if _last:
                _age = (datetime.now(timezone.utc)
                        - datetime.fromisoformat(_last)).total_seconds()
                rc_fatal_recent = _age <= _RC_FATAL_RECENT_S
                rc_fatal_age_s = round(_age, 1)
        except Exception as e:  # noqa: BLE001
            log.warning("health/all rc fatal probe: %s: %s", type(e).__name__, e)
            rollup["rc_fatal"] = {"error": GENERIC_ERROR}
        # S144-U-843: serve the flag the verdict below reads, and the fault's
        # age, so the dot can name WHY it is yellow (web/js/lib/
        # health_dot_text.js). The window and the clock are the server's; the
        # client never rebuilds them. None = no fault recorded or unreadable.
        rollup["rc_fatal_recent"] = rc_fatal_recent
        rollup["rc_fatal_age_s"] = rc_fatal_age_s
        # RM-282: the coaching-data lock's degradation counters, read
        # IN-PROCESS. Before this they reached a human only as a rate-floored
        # WARNING in logs/, which nothing scrapes; this is the polled channel.
        # Informational only - it does not move the status dot.
        try:
            from core.coaching_data_lock import coaching_data_lock_stats as _cdl
            rollup["coaching_data_lock"] = _cdl()
        except Exception as e:  # noqa: BLE001
            log.warning("health/all coaching-data-lock probe: %s: %s",
                        type(e).__name__, e)
            rollup["coaching_data_lock"] = {"error": GENERIC_ERROR}
        # RM-235: per-game Live Client subresource failure counters (reset by
        # SrAramWorker at each game boundary). Informational; no status move.
        try:
            from game_reader.snapshot_normalizer import (
                get_liveclient_subresource_failures as _lcsf,
            )
            rollup["liveclient_subresource_failures"] = _lcsf()
        except Exception as e:  # noqa: BLE001
            log.warning("health/all liveclient-subresource probe: %s: %s",
                        type(e).__name__, e)
            rollup["liveclient_subresource_failures"] = {"error": GENERIC_ERROR}
        # RM-1217: the OBS keep-warm grab failure counters (RM-1216), read
        # IN-PROCESS from the publisher singleton dashboard/server.py starts,
        # so a cold keep-warm slot (a wrong frame_source_name) is visible on a
        # polled channel, not only in a once-per-connection WARNING.
        # Informational; no status move.
        try:
            from core.obs_publisher import get_publisher as _obs_publisher
            rollup["obs_keep_warm_grab_failures"] = (
                _obs_publisher().grab_failure_counts())
        except Exception as e:  # noqa: BLE001
            log.warning("health/all obs keep-warm probe: %s: %s",
                        type(e).__name__, e)
            rollup["obs_keep_warm_grab_failures"] = {"error": GENERIC_ERROR}
        rc_stale = False
        _upd = (rollup.get("rc") or {}).get("updated_at")
        if _upd:
            try:
                _hb = datetime.fromisoformat(str(_upd))
                if _hb.tzinfo is None:
                    _hb = _hb.replace(tzinfo=timezone.utc)
                _hb_age = (datetime.now(timezone.utc) - _hb).total_seconds()
                rollup["rc_heartbeat_age_s"] = round(_hb_age, 1)
                rc_stale = _hb_age > _RC_HEARTBEAT_STALE_S
            except (TypeError, ValueError):
                pass
        rollup["rc_stale"] = rc_stale
        rc_ok = bool(rollup.get("rc", {}).get("alive")) and not rc_stale
        vis_ok = bool(rollup.get("vision", {}).get("alive"))
        # S144-U-842: vision up WITHOUT its API key skips every screen read
        # (core/moon_proxy.py MoonProxy._ping needs alive AND api_key_ok) while
        # its frame and live-client relays still serve, so it caps the rollup
        # at yellow, not red. Only an explicit False counts; a vision block
        # that does not carry the key is unchanged.
        vis_key_missing = (vis_ok
                           and rollup.get("vision", {}).get("api_key_ok") is False)
        ds_ok = bool(rollup.get("daemon_slayer", {}).get("alive"))
        # RM-245(d): fail CLOSED. When the cost probe itself errors the block
        # has no `banner`, and `None != "over"` used to read as healthy.
        _banner = rollup.get("cost", {}).get("banner")
        cost_ok = _banner is not None and _banner != "over"
        agent6_degraded = (rollup.get("agent6") or {}).get("status") == "yellow"
        # Y-13 (external reference L2): unknown is not neutral. A sub-probe
        # that reports status "unknown" (agent6 incomplete scan) or carries an
        # error (it raised) went unmeasured, so it is named here and caps the
        # verdict at yellow - it must never let the rollup read green.
        rollup["why"] = [
            k for k in _HEALTH_SUBPROBES
            if isinstance(rollup.get(k), dict)
            and (rollup[k].get("status") == "unknown" or rollup[k].get("error"))
        ]
        if not rc_ok or not vis_ok:
            rollup["status"] = "red"
        elif (not cost_ok
              or not ds_ok
              or vis_key_missing
              or rollup.get("cost", {}).get("banner") == "warn"
              or agent6_degraded
              or rc_fatal_recent
              or rollup["why"]):
            rollup["status"] = "yellow"
        else:
            rollup["status"] = "green"
        _scrub_rc_error_text(rollup)
        h._send(200, json.dumps(rollup).encode("utf-8"), "application/json")
    except Exception as exc:  # noqa: BLE001
        log.warning("api/health/all: %s", exc)
        send_error(h, exc)


#: Raw-text fields of the RC heartbeat (ops/runtime/health.json, written by the
#: frozen ops/rc_dev_runtime.py) that can carry exception text.
_RC_ERROR_TEXT_KEYS = ("last_reload_error", "game_poll_worker_last_error")


def _scrub_fatal_ring(ring) -> None:
    """Replace each fatal entry's raw `summary` with the generic line in place;
    `at` and `kind` stay (RM-191 reads `kind`)."""
    if not isinstance(ring, list):
        return
    for i, entry in enumerate(ring):
        if isinstance(entry, dict) and entry.get("summary"):
            ring[i] = {**entry, "summary": GENERIC_ERROR}


def _scrub_rc_error_text(rollup: dict) -> None:
    """Wire-boundary scrub for /api/health/all (same leak class as RM-134 and
    the agent6 scrub above). The `rc` block is health.json served as read and
    `rc_fatal` is the in-process fatal ring; both carry raw exception text - a
    heartbeat rename failure names the absolute repo path (measured
    2026-10-09). Non-empty text becomes GENERIC_ERROR; null stays null; keys,
    counts, `at` and `kind` are kept so the served shape is unchanged. The raw
    text is already in logs/ and ops/runtime/last_fatal.txt."""
    rc = rollup.get("rc")
    if isinstance(rc, dict):
        for key in _RC_ERROR_TEXT_KEYS:
            if rc.get(key):
                rc[key] = GENERIC_ERROR
        _scrub_fatal_ring(rc.get("recent_fatals"))
    fatal = rollup.get("rc_fatal")
    if isinstance(fatal, dict):
        _scrub_fatal_ring(fatal.get("recent"))


def _serve_ui_version(h) -> None:
    # Auto-reload signal: hash the mtimes of the css/js/html we serve
    # from web/. Dashboard polls and reloads when the hash changes.
    #
    # s171.8: defer to dashboard._static.compute_asset_hash so the
    # auto-reload poller agrees with inject_asset_hash on what counts
    # as a watched asset. The previous 4-file allow-list silently
    # excluded js/main.js + js/panels/* + css/panels/*, which meant
    # edits to ESM panel modules and per-panel CSS never triggered
    # the auto-reload - operator's browser served stale champ_select.js
    # through the entire s164 -> s171.7 window.
    try:
        from dashboard._static import compute_asset_hash
        digest = compute_asset_hash()
        h._send(200, json.dumps({"v": digest}).encode(), "application/json")
    except Exception as exc:  # noqa: BLE001
        # Lane 8 cycle 19: was `{"error": str(exc)[:200]}` into the body with NO
        # log call at all, so the raw text (an absolute path, a module name) went
        # to the wire and the failure was otherwise unobservable. This endpoint
        # is the cache-bust signal, so a silent failure serves stale panel JS.
        log.warning("api/ui-version: %s: %s", type(exc).__name__, exc)
        send_error(h, exc)


def _asset_stamp_mtime() -> float:
    """Max mtime across EVERY static asset the overlay/dashboard serves out of
    web/ - the hot-reload poller signal. 2026-06-29: this MUST mirror the
    fileset dashboard._static.compute_asset_hash walks (since Y-11 both read
    dashboard._static.asset_fileset()), not just the original three files. With only
    index.html/dashboard.css/main.js tracked, edits to a per-panel ESM module
    (e.g. js/panels/minimap_zoi.js) never bumped the stamp, so the in-game
    Electron overlay never auto-reloaded and the operator only ever saw stale
    panel JS unless they manually relaunched rc-shell (the root cause of the
    long-standing "fix never reached the overlay" / electron_overlay_only trap)."""
    # Y-11 (external reference L2): the fileset is the SAME function
    # compute_asset_hash uses - one glob, no second hand list to drift.
    from dashboard import _static
    mtimes = []
    for _rel, p in _static.asset_fileset():
        try:
            mtimes.append(p.stat().st_mtime)
        except OSError:
            pass
    return max(mtimes) if mtimes else 0.0


def _serve_asset_stamp(h) -> None:
    # 2026-04-30: hot-reload signal. Returns the max mtime across the
    # dashboard's static assets so a tiny client poller can detect file
    # changes and refresh without the user alt-tabbing to hit Ctrl+F5.
    try:
        stamp = _asset_stamp_mtime()
        h._send(200, json.dumps({"mtime": stamp}).encode(),
                "application/json")
    except Exception as exc:  # noqa: BLE001
        # RM-245(b): was 200 {"mtime":0}, indistinguishable from "assets
        # never change" - the hot-reload signal went silently dead. A 503 is
        # skipped by the poller (`if (!r.ok) return;`, web/js/main.js) and
        # the failure is logged where the operator will see it.
        log.warning("asset-stamp: %s: %s", type(exc).__name__, exc)
        h._send(503, b'{"ok":false,"mtime":null}', "application/json")


# -- POST handlers (slice 2C-7a) --------------------------------------


# Lane 8 cycle 19: a TRUTHY wrong-typed field used to kill the handler with NO
# HTTP RESPONSE AT ALL - `.strip()` sat outside the try, so `{"text": 123}` raised
# an uncaught AttributeError, the worker thread died and the socket closed empty.
# Only FALSY wrong types were safe (`[]`, `0`, `null`, `{}` fall through `or ""`),
# which is why it survived. LEDGER 1181 checked the CONTAINER type in
# `_handler.py` and `{"text": 123}` IS a dict, so that guard could not see it.
# `api_schema` declares `text: str` and pydantic does reject it, but
# `_dispatch._validate_request_body` only LOGS the verdict and dispatches anyway
# (RM-243 covers making that validator reject, which changes every POST route).
#
# The `text` cap is the other half: nothing on the path bounded the length
# (`_writers.set_pregame` and `core.coaching_payload.pregame` are both uncapped),
# so one 1 MiB POST inflated EVERY /api/state response and SSE frame at 2 Hz
# across up to 8 subscribers, and survived restart because it lands on disk.
_MAX_PREGAME_CHARS = 4000


def _serve_input_post(h, payload) -> None:
    raw = payload.get("text")
    if raw is not None and not isinstance(raw, str):
        h._send(400, b'{"error":"text_must_be_a_string"}', "application/json"); return
    text = (raw or "").strip()
    if not text:
        h._send(400, b'{"error":"empty_text"}', "application/json"); return
    if len(text) > _MAX_PREGAME_CHARS:
        log.warning("api/input: rejected %d chars (cap %d)",
                    len(text), _MAX_PREGAME_CHARS)
        h._send(400, b'{"error":"text_too_long"}', "application/json"); return
    try:
        set_pregame(text)
        log.info("dashboard input: %d chars accepted", len(text))
        h._send(200, b'{"ok":true}', "application/json")
    except Exception as exc:  # noqa: BLE001
        log.warning("api/input write: %s", exc)
        h._send(500, b'{"error":"write_failed"}', "application/json")


def _serve_command_post(h, payload) -> None:
    # See the note above _serve_input_post: same uncaught-AttributeError class.
    raw = payload.get("command")
    if raw is not None and not isinstance(raw, str):
        h._send(400, b'{"error":"command_must_be_a_string"}', "application/json"); return
    cmd = (raw or "").strip().lower()
    try:
        if cmd == "force_vision":
            force_vision_scan()
        elif cmd == "refresh":
            # Touch coaching_data.json to bump mtime; coaches re-emit.
            # Held under the shared coaching_data_lock so a coach
            # R-M-W in another thread can't clobber the read+rewrite
            # cycle (NOTE-003 fix).
            from core.coaching_data_lock import coaching_data_lock
            with coaching_data_lock():
                # RM-278: a failed read must not be written back as {}.
                d, ok = read_json_checked("coaching_data.json")
                if ok:
                    atomic_write_json("coaching_data.json", d)
                else:
                    log.warning("refresh: coaching_data.json unreadable - "
                                "skipping the rewrite rather than clobbering it")
        elif cmd == "clear_pregame":
            set_pregame("")
        elif cmd == "screen_read":
            # s240: on-demand VLM coach. Non-blocking - writes a pending
            # marker + spawns the Sonnet pass on a daemon thread; the
            # result lands on /api/state.screen_read for the dashboard
            # pill. In-flight dedupe lives in trigger_screen_read().
            from dashboard._screen_read import trigger_screen_read
            trigger_screen_read()
        else:
            h._send(400, b'{"error":"unknown_command"}', "application/json"); return
        log.info("dashboard command: %s", cmd)
        h._send(200, b'{"ok":true}', "application/json")
    except Exception as exc:  # noqa: BLE001
        log.warning("api/command %s: %s", cmd, exc)
        h._send(500, b'{"error":"command_failed"}', "application/json")


# /api/console-error server-side throttle (10 Hz cap, all clients combined).
# Migrated from web_dashboard._CE_LAST_TS/_CE_DROPPED in slice 2C-7a - nothing
# outside this handler reads the counters.
_CE_LAST_TS: float = float("-inf")  # monotonic stamp, nothing yet (S144-P-371)
_CE_DROPPED: int   = 0


# Max filled item slots = a complete build (mirrors agents.daemon_slayer.rank
# DEFAULT_SLOT_COUNT=6). Hardcoded, NOT imported: routes_state.py must not pull
# the in-process DS engine (split-brain guard vs the live :8860 server).
# Also the /api/build-order slots cap and default (S144-T-1704); the mirror is
# checked in tests/test_build_order_slot_cap_s144t1704.py.
_MAX_BUILD_SLOTS = 6

# A1 (QA 2026-07-03 champ-select QA): tolerated aliases -> canonical mode.
# Canonical vocabulary = agents.daemon_slayer.rank.MODE_MAP_ID keys
# (SR / ARAM / ARENA / BRAWL; hardcoded here per the split-brain guard
# above). KIWI is the Live Client gameMode for ARAM Mayhem (queue 2400);
# CHERRY is Riot's Arena gameMode. Without the alias these fell through
# the engine's per-mode item-legality filter to allow-all.
_DS_PREVIEW_MODE_ALIASES = {
    "KIWI":        "ARAM",
    "ARAM_5V5":    "ARAM",
    "ARAM_MAYHEM": "ARAM",
    "CHERRY":      "ARENA",
}

# SLICE A defect 1: /api/ds-preview seam opt-in.
#
# The route used to call rank_for_primary_archetype with a FIXED kwarg list,
# so no caller could reach ANY of the dispatcher's seam flags - the champ
# select + in-game BUILD preview always ranked at the client defaults. These
# three tables name the seams the body may opt into; the key IS the
# dispatcher parameter name (the ``rank_for_primary_archetype`` signature in
# core/daemon_slayer_client.py), so the
# route stays a pass-through and never restates an engine default.
#
# Only NON-DEFAULT values are forwarded (the same `if flag: kwargs[...]`
# idiom as the ``seams`` block of ``dispatch_for_coach`` in
# coach_integration/archetype_dispatch.py), which keeps a
# flagless request byte-identical to the pre-fix call - a client that echoes
# its whole state back with every seam off changes nothing.
_DS_PREVIEW_SEAM_BOOLS = (
    "exempt_offclass_by_win",
    "prefer_kit_axis_by_win",
    "prefer_survivability_by_win",
    "assume_magic_burst",
    "assume_passive_as_stacks",
    "apply_target_vuln",
    "assume_missing_hp_heal_amp",
    "widen_carry_pool",
)
# Float seams: forwarded whenever present + parseable. enemy_ad_share /
# enemy_ap_share are the EHP-side comp split - note the probe trap: the raw
# POST /rank route is the CARRY scorer and silently ignores them; only the
# per-archetype route consumes them, which is exactly what this handler calls.
_DS_PREVIEW_SEAM_FLOATS = (
    "enemy_ad_share",
    "enemy_ap_share",
    "caster_missing_hp_pct",
)
# score_by is a string seam with a closed value set (tank Term A); anything
# outside the whitelist is dropped rather than passed to the engine.
_DS_PREVIEW_SCORE_BY_VALUES = ("blended", "team_blended")
_DS_PREVIEW_SCORE_BY_DEFAULT = "blended"

# TRI-STATE seams. Read this before "fixing" the asymmetry with the eight
# plain bools above - it is deliberate, not an oversight.
#
# Those eight all default FALSE in the engine, so the repo-wide "forward only
# non-default values" idiom (`if flag: kwargs[key] = True`) can express their
# entire range: absent == False == the default. apply_squishy_burst_target
# defaults TRUE (the ``rank_for_primary_archetype`` default in
# core/daemon_slayer_client.py - the L4 burst-carry target
# swap), so that same idiom can only ever say "on"; it physically cannot
# express turning the seam OFF, which is why this seam was originally left
# unexposed on /api/ds-preview entirely.
#
# A tri-state fixes that without touching the client signature or its True
# default: the route resolves the third state by OMITTING the kwarg.
#   absent / null -> omitted -> engine default (currently True)
#   true          -> True    -> forced on
#   false         -> False   -> forced off (the state the idiom could not reach)
# Only bools and the unambiguous strings "true" / "false" parse. Ints are NOT
# accepted (a client sending 0/1 for "unset" would silently force the seam);
# anything else is dropped, i.e. inherited - the same never-500, never-flip-a-
# different-knob contract every other seam here follows.
_DS_PREVIEW_SEAM_TRISTATE = (
    "apply_squishy_burst_target",
)
_DS_PREVIEW_TRISTATE_STRINGS = {"true": True, "false": False}


def _parse_tristate(raw) -> "bool | None":
    """Coerce a tri-state seam value; ``None`` means "inherit / drop"."""
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str):
        return _DS_PREVIEW_TRISTATE_STRINGS.get(raw.strip().lower())
    return None


def _ds_preview_seam_kwargs(payload: dict) -> dict:
    """Extract + coerce the seam flags a /api/ds-preview body opted into.

    Returns only non-default entries, keyed by the dispatcher's own
    parameter names. A body with no seam keys returns ``{}``. Unparseable
    values are dropped (a malformed seam must never 500 the preview or
    silently flip a different knob).

    RM-414: the default-OFF boolean seams are read with
    ``coerce_json_flag`` (dashboard/_json_flags.py), never bare truthiness -
    ``{"assume_magic_burst": "false"}`` used to turn the seam ON. An
    AMBIGUOUS boolean seam is answered 400 by ``_serve_ds_preview_post``
    before this runs; the drop here is only the fail-safe for a direct
    caller.

    The tri-state seams are the one exception to "non-default only": an
    explicit ``false`` IS forwarded, because their engine default is True
    and omission is what means "inherit" (see _DS_PREVIEW_SEAM_TRISTATE).
    Omission still produces no entry, so a seam-less body is unchanged.
    """
    seams: dict = {}
    if not isinstance(payload, dict):
        return seams

    for key in _DS_PREVIEW_SEAM_BOOLS:
        if coerce_json_flag(payload, key, False) is True:
            seams[key] = True

    for key in _DS_PREVIEW_SEAM_TRISTATE:
        parsed = _parse_tristate(payload.get(key))
        if parsed is not None:
            seams[key] = parsed

    # RM-1326: json.loads hands this function NaN / inf for the bare
    # NaN / Infinity tokens and for 1e400, and an int a 400-digit literal
    # that float() cannot convert (OverflowError). Every such value is
    # dropped like any other unparseable seam: a non-finite share used to
    # reach the engine as a NaN token and darken the preview, and an
    # OverflowError used to escape and 500 it.
    ceiling = payload.get("cost_ceiling")
    if ceiling is not None:
        try:
            seams["cost_ceiling"] = int(ceiling)
        except (TypeError, ValueError, OverflowError):
            pass

    for key in _DS_PREVIEW_SEAM_FLOATS:
        raw = payload.get(key)
        if raw is None:
            continue
        try:
            val = float(raw)
        except (TypeError, ValueError, OverflowError):
            continue
        if math.isfinite(val):
            seams[key] = val

    score_by = payload.get("score_by")
    if isinstance(score_by, str):
        candidate = score_by.strip().lower()
        if (candidate in _DS_PREVIEW_SCORE_BY_VALUES
                and candidate != _DS_PREVIEW_SCORE_BY_DEFAULT):
            seams["score_by"] = candidate

    return seams


def _serve_ds_preview_post(h, payload) -> None:
    """POST {champion, mode, level?, items?, archetype?} -> DS top picks.
    Used by the champ-select overlay + in-game active-match panel.

    s171.4 (2026-05-12): in-game requests now pull live enemy itemization
    from the liveclient relay and compute target_armor / target_mr /
    target_max_hp from those items. Previously the DS rank used a fixed
    armor=0 / mr=0 / hp=0 baseline, so picks didn't shift when enemies
    bought defensive items (operator complaint: "DS dps increase items
    were always the same"). The fallback is the s170 mode/level scaled
    curve from compute_enemy_stats - used for champ-select (no game
    yet) and when the relay is unreachable.

    s182 (2026-05-13): routes through rank_for_primary_archetype() so the
    scorer matches the operator's chosen archetype. Optional ``archetype``
    field in the payload overrides the persisted pick (CS picker UI uses
    it for hover preview without committing). Response gains ``scorer`` +
    ``archetype`` siblings so the dashboard can label the unit correctly.

    A1 (QA 2026-07-03): canonical ``mode`` vocabulary is SR | ARAM |
    ARENA | BRAWL (the rank.MODE_MAP_ID key set). Event-mode gameMode
    strings clients historically sent are tolerated and aliased to
    canonical (KIWI / ARAM_5V5 / ARAM_MAYHEM -> ARAM, CHERRY -> ARENA)
    via ``_DS_PREVIEW_MODE_ALIASES``; unknown values pass through.
    """
    try:
        from core.daemon_slayer_client import rank_for_primary_archetype
        from core.archetype_picks import canonical_champion_id, get_archetype_for
        champion = str(payload.get("champion") or "").strip()
        if not champion:
            h._send(400, json.dumps({"error": "champion required"}).encode(), "application/json")
            return
        # RM-414: an AMBIGUOUS boolean seam flag is a client error, answered
        # after the champion check so that error's precedence is unchanged.
        bad_flag = first_ambiguous_flag(payload, _DS_PREVIEW_SEAM_BOOLS)
        if bad_flag:
            h._send(400, bad_flag_body(bad_flag), "application/json")
            return
        # 2026-06-10: the active-match panel sends the coach payload's
        # champion verbatim - a Live Client DISPLAY name ("Tahm Kench").
        # DS registries key canonical DDragon ids; without the bridge the
        # rank silently 0.0-misses every multi-word champion. Canonical
        # ids (champ-select callers) pass through unchanged.
        champion = canonical_champion_id(champion) or champion
        mode = str(payload.get("mode") or "SR").upper()
        # A1 (QA 2026-07-03): alias event-mode vocab (KIWI -> ARAM,
        # CHERRY -> ARENA) to canonical so the per-mode item filter +
        # ARAM/Arena modifiers apply instead of falling to allow-all.
        mode = _DS_PREVIEW_MODE_ALIASES.get(mode, mode)
        level = _payload_int(payload, "level", 6, 1, 18)  # RM-1328
        # RM-1372: a non-list is [] - a scalar raised TypeError (500) and a
        # str was iterated per character ("3031" -> "3", "0", "3", "1").
        items = [str(i) for i in _as_list(payload.get("items")) if i]

        # s182: caller override wins; otherwise resolve from the persisted
        # pick (or DDragon-tag default). Empty string -> falls through to
        # carry inside the dispatcher.
        archetype = str(payload.get("archetype") or "").strip().lower()
        if not archetype:
            archetype = (get_archetype_for(champion).get("primary") or "carry").lower()

        # A full build has no open slot; the DS ranker returns None / raises for
        # it. That is a normal late-game state, not "engine unavailable" - return
        # a graceful empty 200 instead of a 503 (the in-game BUILD panel polls
        # this every ~4s and spammed the overlay console once the build was
        # complete). The base BUILD picks still render from /api/state.
        # _MAX_BUILD_SLOTS is hardcoded (mirrors rank.DEFAULT_SLOT_COUNT) rather
        # than imported: routes_state.py must NOT pull the in-process engine
        # (split-brain guard test_routes_state_has_no_in_process_engine_import).
        if len(items) >= _MAX_BUILD_SLOTS:
            h._send(200, json.dumps({
                "ok": True, "ranked": [], "reason": "build_complete",
                "scorer": "dps", "archetype": archetype,
            }).encode(), "application/json")
            return

        # s171.4: derive target stats from live enemy items when possible.
        # Fallback to mode/level curve. Override path: caller passed
        # explicit target_* fields in body (used by champ-select preview).
        tgt = _resolve_ds_target_stats(payload, mode=mode, level=level)

        rank_kwargs: dict = {
            "champion": champion, "archetype": archetype, "level": level,
            "item_ids": items, "mode": mode, "top": 8, "sort_by": "delta", "timeout": 2.0,
            "target_armor": tgt["target_armor"],
            "target_mr": tgt["target_mr"],
            "target_max_hp": tgt["target_max_hp"],
            "target_bonus_hp": tgt["target_bonus_hp"],
        }
        rank_kwargs.update(_ds_preview_seam_kwargs(payload))

        out = rank_for_primary_archetype(**rank_kwargs)
        if out is None:
            h._send(503, json.dumps({"ok": False, "error": "DS engine unavailable"}).encode(),
                    "application/json")
            return
        scorer = str(out.get("scorer") or "dps")
        ranked_in = list(out.get("ranked") or [])

        def _delta(row: dict) -> float:
            # Bruiser's hybrid scorer surfaces three separate fields; for
            # the dashboard's existing "+Ndps" tile we display the
            # hybrid_delta_pct as a percentage. All other scorers ship a
            # unified `delta` key (carry: delta_dps; tank: delta_ehp;
            # mage: delta_ability_dps; assassin: delta_burst; enchanter:
            # delta_hps). Falls back to delta_dps for legacy compatibility.
            if scorer == "hybrid":
                return float(row.get("hybrid_delta_pct", 0.0)) * 100.0
            return float(row.get("delta", row.get("delta_dps", 0.0)))

        # s183: stamp `scorer` per-row so the dashboard's build chooser
        # (which caches just the rows, not the response envelope) can map
        # each row's delta to the correct unit suffix. Mirrors the
        # `display_rows` shape from coach_integration.archetype_dispatch.
        # BATCH A (2026-07-06): forward the engine-supplied unique_passive_key
        # as ``family`` so the in-game LIVE (Daemon Slayer) row can family-dedupe
        # its display (drop a 2nd/3rd same-unique-family item, e.g. two
        # Last-Whisper). The engine no-double rule is authoritative - the client
        # holds NO family-literal map; it reads this field. "" when the row has
        # no unique-passive family.
        # RM-870: the same engine value ALSO ships under its own name,
        # ``unique_passive_key`` - the key the build planner reads
        # (core/build_planner/planner.py beam + forced resolve,
        # scoring._seed_family). /api/build-plan seeds the planner from these
        # rows (routes_build_plan._make_route_seed_fn), and with ``family``
        # alone every live row looked family-less, so the planner could plan
        # two items sharing one unique passive. ``family`` stays for the
        # active_match.js display reader.
        result = []
        for r in ranked_in:
            upk = str(r.get("unique_passive_key") or "")
            result.append({"item_id": r.get("item_id", ""),
                           "item_name": r.get("item_name", ""),
                           "delta_dps": round(_delta(r), 1),
                           "gold": int(r.get("gold", 0) or 0),
                           "scorer": scorer,
                           "unique_passive_key": upk,
                           "family": upk})
        # s171.6: defensive-pick ranker. Computes the enemy team's
        # threat profile (AD/AP/burst/tank) and recommends defensive
        # items keyed to the threat. Cheap - pure stat math, no
        # network. Skipped when no enemy champions resolvable.
        threat = None
        defensive = []
        # BATCH 4 (docs/specs/2026-07-19-silent-except-triage.md, 2c): the
        # import guard narrows to ImportError, which is all the import itself
        # can raise.
        try:
            from core.defensive_picks import (
                compute_threat_profile, recommend_defensive_items,
            )
        except ImportError as exc:
            log.debug("ds-preview defensive import: %s", exc)
            compute_threat_profile = None
        # The COMPUTE below stays broad on purpose - it is NOT an import
        # guard. compute_threat_profile reads the DDragon champ-info file and
        # recommend_defensive_items coerces caller-supplied threat floats, so
        # OSError / ValueError / TypeError are all genuinely reachable.
        # Narrowing to ImportError here would let those escape to the outer
        # handler at the bottom of this function and 500 the whole ds-preview
        # route, losing the build recommendation because an OPTIONAL advisory
        # section failed. That is a regression, not a fix, so it stays broad.
        # (_resolve_enemy_champions already swallows internally and returns [].)
        try:
            if compute_threat_profile is not None:
                enemy_names = _resolve_enemy_champions(payload)
                if enemy_names:
                    threat = compute_threat_profile(enemy_names, enemy_items=None)
                    defensive = recommend_defensive_items(
                        threat, my_champion=champion,
                        my_owned_items=items, top_n=4,
                    )
        except Exception as exc:  # noqa: BLE001
            log.debug("ds-preview defensive resolve: %s", exc)
        # L4 Phase-D capability-gap surface (RC_CAPGAP_SURFACE - default ON
        # since the 2026-07-03 champ-select QA ruling A5; set
        # RC_CAPGAP_SURFACE=0 in the env to disable). Pure additive consumer
        # of the in-process multi-axis capability-gap synthesizer
        # (core.ds_capability_gap.build_capability_gap). Never raises into
        # the envelope - any failure leaves the field None and is logged at
        # debug. Only populated when the flag is ON, enemies resolve, and
        # the synthesizer reports applies=True.
        capability_gap = None
        try:
            if os.environ.get("RC_CAPGAP_SURFACE", "1").strip().lower() in ("1", "true", "yes", "on"):
                from core.ds_capability_gap import build_capability_gap
                cg_enemies = _resolve_enemy_champions(payload)
                if cg_enemies:
                    cg = build_capability_gap(champion, cg_enemies, mode)
                    if cg.get("applies"):
                        capability_gap = cg
        except Exception as exc:  # noqa: BLE001
            log.debug("ds-preview capability_gap: %s", exc)
        h._send(200, json.dumps({
            "ok": True, "ranked": result,
            "scorer":          scorer,
            # On a kit-less fallback the dispatcher served a ds.dps carry
            # build (fell_back), so echo "carry" for a coherent champ-select
            # label instead of the requested-but-unservable mage/assassin/
            # enchanter. Non-fallback keeps the requested archetype (incl. the
            # explicit CS-picker override - test_archetype_override_propagates).
            "archetype":       "carry" if out.get("fell_back") else archetype,
            "target_stats":    tgt,
            "threat":          threat,
            "defensive":       defensive,
            "capability_gap":  capability_gap,
        }).encode(), "application/json")
    except Exception as exc:  # noqa: BLE001
        # Lane 8 cycle 19: was `{"error": str(exc)[:200]}` into the body, while
        # the sibling `_serve_build_order_post` handled the SAME input with
        # `send_error`. Everything inside this try (registry reads, champion id
        # resolution, build planning) can raise an OSError carrying an absolute
        # path. The asymmetry with the sibling is what makes it an oversight.
        log.warning("ds-preview: %s", exc)
        send_error(h, exc)


def _resolve_enemy_champions(payload: dict) -> list:
    """Resolve enemy champion names for the defensive-pick ranker.
    Priority:
      1. payload["enemies"] - explicit list of names (champ-select
         what-if exploration).
      2. live liveclient relay - pull non-active-team champion names
         from data.allPlayers[i].championName.
      3. empty list (skip the defensive ranker).
    """
    explicit = payload.get("enemies") or payload.get("enemy_champions")
    if isinstance(explicit, list) and explicit:
        return [str(x) for x in explicit if x]
    try:
        from core.enemy_aware_stats import active_player_team
        from core.liveclient_cache import get as _lc_get
        snap = _lc_get()
        if snap.data is None or snap.age_s >= 8.0:
            return []
        my_team = active_player_team(snap.data)
        if not my_team:
            return []
        players = _as_list((snap.data or {}).get("allPlayers"))
        # A non-string name is skipped, never stringified into a fake enemy
        # (the RM-461 rule _capgap_shadow_eval already follows).
        return [p["championName"]
                for p in players
                if isinstance(p, dict)
                and p.get("team") != my_team
                and _as_str(p.get("championName"))]
    except Exception as exc:  # noqa: BLE001
        log.debug("_resolve_enemy_champions: %s", exc)
        return []


def _enemy_champions_for_target(liveclient_data: dict, exclude_team) -> list:
    """Enemy champion names positionally aligned with
    ``enemy_aware_stats.enemy_items_from_liveclient``.

    MUST mirror that function's player iteration exactly so
    ``enemy_champions[i]`` is the champion whose items are
    ``enemy_items[i]``: same ``allPlayers`` order, skip non-dict, skip
    ``exclude_team``, one entry per remaining player. A missing or non-string
    ``championName`` yields ``""`` (the base layer treats unknown as
    zero base, degrading to item-only for that one enemy).
    """
    if not isinstance(liveclient_data, dict):
        return []
    out: list = []
    for p in _as_list(liveclient_data.get("allPlayers")):
        if not isinstance(p, dict):
            continue
        if exclude_team and p.get("team") == exclude_team:
            continue
        out.append(_as_str(p.get("championName")))
    return out


def _resolve_ds_target_stats(payload: dict, mode: str, level: int) -> dict:
    """Pick the right target_armor / target_mr / target_max_hp source.

    Priority:
      1. Explicit ``target_armor`` / ``target_mr`` / etc. in the request
         body - caller has pre-computed (e.g. champ-select preview with
         a synthetic profile).
      2. Live enemy items from the liveclient relay (in-game), only when the
         operator's own team is known.
      3. ``compute_enemy_stats(mode, level)`` mode/level scaled curve
         (s170) - used when no live data + no explicit overrides.

    Returns a dict with the 4 target_* float fields plus diagnostic
    ``source`` / ``n_enemies`` / ``aggregator`` keys for the caller's
    debug payload.
    """
    # Path 1: explicit override.
    if any(k in payload for k in
           ("target_armor", "target_mr", "target_max_hp", "target_bonus_hp")):
        # P1-L21: coerce defensively. The bare ``float(... or 0.0)`` form
        # handled None / 0 / "" but raised ValueError on a non-numeric
        # string (a malformed champ-select synthetic profile would 500
        # the whole /api/ds-preview + /api/build-order call). A garbage
        # override degrades to a sane 0.0 for that field instead - the
        # same graceful-degrade contract paths 2 and 3 already honor.
        # RM-244(a): `float("nan")` / `float("inf")` succeed, and a
        # non-finite value echoed as `target_stats` serialized to a literal
        # NaN / Infinity token - invalid JSON that hard-fails the browser's
        # `response.json()`, and a poisoned input to the DS seams. A
        # non-finite override degrades to 0.0 like any other garbage.
        def _f(key: str) -> float:
            try:
                v = float(payload.get(key) or 0.0)
            except (TypeError, ValueError, OverflowError):
                return 0.0
            return v if math.isfinite(v) else 0.0
        return {
            "target_armor":    _f("target_armor"),
            "target_mr":       _f("target_mr"),
            "target_max_hp":   _f("target_max_hp"),
            "target_bonus_hp": _f("target_bonus_hp"),
            "n_enemies":       0,
            "source":          "explicit-override",
            "aggregator":      "-",
        }
    # Path 2: live enemy items from the relay.
    try:
        from core.enemy_aware_stats import (
            compute_target_stats_from_items, enemy_items_from_liveclient,
            active_player_team,
        )
        from core.liveclient_cache import get as _lc_get
        snap = _lc_get()
        if snap.data is not None and snap.age_s < 8.0:
            my_team = active_player_team(snap.data)
            # ``enemy_items_from_liveclient(data, exclude_team=my_team)``
            # filters to opponents. With no known own team it would filter
            # nobody and average BOTH teams as "live enemies", so that case
            # takes the curve, as _resolve_enemy_champions returns [].
            enemy_items = (enemy_items_from_liveclient(snap.data, exclude_team=my_team)
                           if my_team else [])
            if enemy_items:
                # P1-L4 fix: pass the enemy champions + level so the
                # champion base resist/HP-by-level is added (the engine
                # treats target_* as absolute, not an item-only delta).
                # _enemy_champions_for_target aligns names positionally
                # with enemy_items (same exclude_team filter + slot
                # order); a name-resolution miss degrades to item-only
                # for that enemy, never raises.
                enemy_champs = _enemy_champions_for_target(snap.data, my_team)
                stats = compute_target_stats_from_items(
                    enemy_items, aggregator="avg",
                    enemy_champions=enemy_champs or None,
                    level=int(level) if enemy_champs else None,
                )
                if stats.get("n_enemies", 0) > 0:
                    return stats
    except Exception as exc:  # noqa: BLE001
        log.debug("ds-preview live-enemy-items resolve: %s", exc)

    # Path 3: fallback to compute_enemy_stats curve.
    try:
        from coach_integration.enemy_stats import compute_enemy_stats
        es = compute_enemy_stats(mode=mode.lower(), level=int(level))
        return {
            "target_armor":    float(getattr(es, "armor",    0.0) or 0.0),
            "target_mr":       float(getattr(es, "mr",       0.0) or 0.0),
            "target_max_hp":   float(getattr(es, "max_hp",   0.0) or 0.0),
            "target_bonus_hp": float(getattr(es, "bonus_hp", 0.0) or 0.0),
            "n_enemies":       0,
            "source":          "mode-level-curve",
            "aggregator":      "-",
        }
    except Exception as exc:  # noqa: BLE001
        log.debug("ds-preview mode-level-curve resolve: %s", exc)

    # Last resort.
    return {
        "target_armor": 0.0, "target_mr": 0.0,
        "target_max_hp": 0.0, "target_bonus_hp": 0.0,
        "n_enemies": 0, "source": "default-zero", "aggregator": "-",
    }


def _serve_analyze_post(h, payload) -> None:
    # Dashboard's "Analyze Now" button - forward POST to the supervisor
    # at :8890. Synchronous: returns supervisor's response. timeout=30
    # because analysis runs are multi-second (default 4 would lop them off).
    try:
        import urllib.request as _ur
        req = _ur.Request(
            "http://127.0.0.1:8890/api/analyze",
            data=json.dumps(payload or {}).encode(),
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        with _ur.urlopen(req, timeout=30) as r:
            body = r.read()
            ctype = r.headers.get("Content-Type", "application/json")
        h._send(200, body, ctype)
    except Exception as exc:  # noqa: BLE001
        log.warning("api/analyze: %s", exc)
        send_error(h, exc)


def _serve_console_error_post(h, payload) -> None:
    # Receives browser-side JS errors from the dashboard
    # (window.onerror, unhandledrejection, console.error). Lands
    # them in RC's log so JS exceptions are visible without the
    # user having to open DevTools. Body shape:
    #   {kind, message, source, lineno, colno, stack, url, ts}
    # Server-side throttle: cap at 10 Hz across ALL clients to
    # prevent a runaway error loop in a misbehaving tab from
    # flooding the daily log. Drops are silent (the client's own
    # `dropped_since_last` field surfaces the count anyway).
    global _CE_LAST_TS, _CE_DROPPED
    _now_ce = time.monotonic()
    if _now_ce - _CE_LAST_TS < 0.1:
        _CE_DROPPED += 1
        h._send(200, b'{"ok":true,"throttled":true}', "application/json")
        return
    _CE_LAST_TS = _now_ce
    if _CE_DROPPED:
        log.info("client-console: %d previously throttled", _CE_DROPPED)
        _CE_DROPPED = 0
    try:
        # Lane 8 cycle 19: these six strings are request-controlled and the sink
        # is logs/YYYY-MM-DD.log, which the operator reads IN A TERMINAL. They
        # were truncated for length but never escaped, so an unauthenticated
        # POST could embed `\x1b[2J\x1b[1;1H` to clear the operator's screen and
        # then write a forged, genuine-looking WARNING line - or a bare newline
        # to forge a whole record. `_handler._scrub_log` is the in-tree helper
        # for exactly this (cycle 13 used it for the log_message override; the
        # sweep never reached here). Imported locally to match this file's
        # existing cross-module style and keep the import graph acyclic.
        from dashboard._handler import _scrub_log
        kind  = _scrub_log(str(payload.get("kind") or "error"))[:30]
        msg   = _scrub_log(str(payload.get("message") or ""))[:600]
        src   = _scrub_log(str(payload.get("source") or ""))[:200]
        line  = _payload_int(payload, "lineno", 0)  # RM-1328
        col   = _payload_int(payload, "colno", 0)
        stack = _scrub_log(str(payload.get("stack") or ""))[:1500]
        url   = _scrub_log(str(payload.get("url") or ""))[:300]
        ua    = _scrub_log(str(h.headers.get("User-Agent", "")))[:80]
        log.warning(
            "client-console %s | %s:%d:%d | %s | url=%s | ua=%s%s",
            kind, src, line, col, msg, url, ua,
            ("\n  stack: " + stack) if stack else "",
        )
        h._send(200, b'{"ok":true}', "application/json")
    except Exception as exc:  # noqa: BLE001
        send_error(h, exc)


def _serve_build_order_post(h, payload) -> None:
    """POST {champion, mode, level?, items?, archetype?, slots?, enemies?}
    -> a contextual, match-specific ORDERED build.

    Sibling of /api/ds-preview but returns a *sequence* instead of a flat
    ranked list: core.build_order.plan_build_order iterates the same
    per-archetype scorer, appending each pick so later slots re-rank
    against the accumulated build + enemy context. The unique-passive
    no-double rule (Trinity Force + Essence Reaver invalid together;
    also lifeline / immolate families) is enforced engine-side via the
    iterate-with-accumulated-item_ids design - no two same-passive items
    can appear in the order. Read-only; the UI seam the dashboard build
    chooser will consume.
    """
    try:
        from core.archetype_picks import canonical_champion_id, get_archetype_for
        from core.build_order import plan_build_order

        champion = str(payload.get("champion") or "").strip()
        if not champion:
            h._send(400, json.dumps({"error": "champion required"}).encode(),
                     "application/json")
            return
        # BATCH A (2026-07-06) blank-meta fix: the in-game BUILD panel sends the
        # coach payload's champion verbatim - a Live Client DISPLAY name ("Kai'Sa",
        # "Tahm Kench"). DS registries key canonical DDragon ids; without this
        # bridge plan_build_order silently 0.0-misses and returns an EMPTY order,
        # so Row2 META wedged on "loading standard build..." forever. ds-preview
        # already canonicalizes (parity); canonical ids pass through unchanged.
        champion = canonical_champion_id(champion) or champion
        mode = str(payload.get("mode") or "SR").upper()
        level = _payload_int(payload, "level", 11, 1, 18)  # RM-1328
        items = [str(i) for i in _as_list(payload.get("items")) if i]  # RM-1372
        # S144-T-1704: a full build is _MAX_BUILD_SLOTS (6). The 7th inventory
        # slot is the Bot lane quest's boots slot, not a 7th purchasable item,
        # so a 7 from the panel plans 6 (tests/test_build_order_slot_cap_s144t1704.py).
        slots = _payload_int(payload, "slots", _MAX_BUILD_SLOTS, 1,
                             _MAX_BUILD_SLOTS)
        # Incumbent-hysteresis opt-in (2026-07-06): the panel may echo the build
        # it is CURRENTLY displaying (item_ids in order) so the planner keeps a
        # shown pick unless a challenger beats it by the margin - damps the
        # PD -> Kraken flip on a level tick. Absent -> byte-identical greedy plan.
        incumbent = [str(i) for i in _as_list(payload.get("incumbent"))
                     if str(i).strip()]

        archetype = str(payload.get("archetype") or "").strip().lower()
        if not archetype:
            archetype = (get_archetype_for(champion).get("primary") or "carry").lower()

        tgt = _resolve_ds_target_stats(payload, mode=mode, level=level)

        res = plan_build_order(
            champion, archetype, level=level, owned_item_ids=items,
            mode=mode, slots=slots, timeout=2.0,
            target_armor=tgt["target_armor"],
            target_mr=tgt["target_mr"],
            target_max_hp=tgt["target_max_hp"],
            target_bonus_hp=tgt["target_bonus_hp"],
            incumbent=incumbent,
        )
        if res is None:
            h._send(503, json.dumps(
                {"ok": False, "error": "DS engine unavailable"}).encode(),
                "application/json")
            return
        out = res.to_dict()
        out["ok"] = True
        out["target_stats"] = tgt
        h._send(200, json.dumps(out).encode(), "application/json")
    except Exception as exc:  # noqa: BLE001
        log.warning("build-order: %s", exc)
        send_error(h, exc)


from dashboard.routes_events import _serve_events  # noqa: E402  RM-604

# -- route table ------------------------------------------------------

# The /api/ui-version handler uses prefix() because the legacy do_GET
# used `startswith`.
GET_ROUTES = [
    (equals("/api/state"),         _serve_state),
    (equals("/api/state-stream"),  _serve_state_stream),
    (equals("/api/events"),        _serve_events),        # RM-604 / X-04
    (equals("/api/health"),        _serve_health),
    (equals("/api/health/all"),    _serve_health_all),
    (prefix("/api/ui-version"),    _serve_ui_version),
    (equals("/api/asset-stamp"),   _serve_asset_stamp),
]

POST_ROUTES = [
    (equals("/api/input"),          _serve_input_post),
    (equals("/api/command"),        _serve_command_post),
    (equals("/api/console-error"),  _serve_console_error_post),
    (equals("/api/analyze"),        _serve_analyze_post),
    (equals("/api/ds-preview"),     _serve_ds_preview_post),
    (equals("/api/build-order"),    _serve_build_order_post),
]
