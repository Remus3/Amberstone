"""
core/liveclient_cache.py - process-wide shared cache for the Live Client snapshot.

Pre-2026-05-01 each consumer (4 mode coaches, vision_tracker, decision_detector)
hit http://127.0.0.1:8889/latest-liveclient on its own thread/cadence - ~6-8
HTTP polls per second, idle. This module collapses them into one background
poll at 0.5s; consumers call `get()` and read the cached Snapshot.

Design mirrors web_dashboard._STATE_CACHE_PAYLOAD: module-level reference
held by an immutable dataclass, atomic rebind under the GIL, no reader lock.

Thread safety: the poll thread is the sole writer. Readers grab the
`_snapshot` reference once and read fields off the local; even if the
writer rebinds mid-read, the reader's local still points at the prior
immutable instance.

Lazy auto-start: `get()` calls `start()` on first invocation so importers
don't need to worry about init order (main.py still calls `start()`
explicitly so the cache is warm before coaches launch).
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import threading
import time
import traceback
import types
from dataclasses import dataclass
from typing import Any, Callable, Optional
from urllib.error import HTTPError
from urllib.request import Request

from core.loopback_http import open_local as urlopen  # tests fake this name
from core.math_core import freshness, observation_age

_log = logging.getLogger("rc.liveclient_cache")

_RELAY_URL = "http://127.0.0.1:8889/latest-liveclient"
_RELAY_TIMEOUT = 2.0
_DEFAULT_POLL_S = 0.5

# start() accepts a poll interval in (0, _MAX_POLL_S]. A NaN, zero or negative
# interval made Event.wait() return at once - a busy loop hammering the relay -
# and an infinite one raised inside the poller thread (s144 true-audit,
# S144-T-2518). Every in-tree caller uses the default.
_MAX_POLL_S = 60.0

# Untrusted values (a relay `ts`, an exception message) reach a log line only
# through _brief(): a string is cut to _BRIEF_CHARS and ASCII-escaped, an int
# past _BRIEF_INT_LIMIT and any container are named by type (S144-T-2517).
_BRIEF_CHARS = 40
_BRIEF_INT_LIMIT = 10 ** 18

# An exception reaches a log line only through _exc_brief() and a listener only
# through _callable_name() (S144-T-2521): they echoed by %r with no bound, so a
# 100 KB message was a 100 KB log line and a raising repr() lost the WARNING.
# _EXC_CHARS keeps the gist of a real resolver message (120-250 characters).
_EXC_CHARS = 160
_NAME_CHARS = 80

# The relay body is read with a bound (S144-T-2520). An unbounded r.read() held
# whatever answered on :8889 wholly in memory, twice a second - a port squatter
# or a wedged relay while vision is down could hand it any size. A real
# /allgamedata envelope is a few hundred KB; a body past the cap is refused as
# failure "parse" (unreadable, so it never counts toward the recorder's
# consecutive transport-failure stop) and warned once per streak.
_MAX_BODY_BYTES = 16 * 1024 * 1024

# Reported age for a snapshot carrying data whose timestamp could not be
# established (absent, null, non-numeric, or implausibly far in the future).
# FAIL-CLOSED: an unknown age reads as stale, never as fresh. A finite value
# rather than float("inf") because the `_fetch_snapshot` methods of
# core/decision_detector.py and core/vision_tracker.py hand age_s back to
# callers and json.dumps emits a bare `Infinity`, which is not valid JSON. One
# day exceeds every consumer gate (the loosest is the 12.0s `RELAY_MAX_AGE_S`
# in game_reader/poller.py, mirrored by `_fetch_game_data` in
# coaches/_base_coach.py).
_UNKNOWN_AGE_S = 86400.0

# Tolerance for ordinary clock jitter before a future timestamp is treated as
# unusable. The relay is same-host (1-PC, ADR-011), so real skew is sub-second.
_MAX_CLOCK_SKEW_S = 5.0


@dataclass(frozen=True)
class Snapshot:
    """Immutable snapshot of the latest relay fetch.

    `data`     - parsed /allgamedata dict, or None if no game / fetch failed.
    `ts`       - unix time the relay claims its data was current (from wrap.ts).
    `fetched_at` - unix time the cache last attempted a fetch.
    `no_game`  - True iff the most recent fetch saw an authoritative 404 from
                 the relay (no game running - the vision server's in-process
                 :2999 self-read also came up empty, ADR-011). Distinct from a
                 transient network error so callers can skip wasteful
                 fallbacks (mirrors game_reader._relay_says_no_game).
    """

    data: Optional[dict] = None
    ts: float = 0.0
    fetched_at: float = 0.0
    no_game: bool = False
    # RM-637 (ADR-016): why `data` is None. "" on success, "transport" when
    # the relay could not be reached (refused, reset, timeout), "http" for an
    # error status (including the authoritative 404 and a relay-side error
    # envelope), "parse" for an unreadable or wrongly-shaped body. Only
    # "transport" counts toward the recorder's consecutive-failure stop.
    failure: str = ""

    @property
    def age_s(self) -> float:
        """Seconds since the relay's reported data timestamp.

        FAIL-CLOSED. If `data` is present but `ts` could not be established
        (absent, null, non-numeric, or implausibly far in the future) this
        returns `_UNKNOWN_AGE_S`, not 0.0. Returning 0.0 for an unknown
        timestamp reported unusable data as PERFECTLY FRESH to all eight
        consumers that gate on this number, which is the opposite of what a
        freshness check is for.

        `data is None` still reports 0.0: every consumer tests `snap.data is
        None` first, and the empty snapshot has no age to report.
        """
        if self.data is None:
            return 0.0
        # P1-5: the fail-closed rules live in the shared pure helper
        # (core.math_core.observation_age) so every live-data read judges age
        # the same way. Nothing enforces the `ts: float` annotation - a
        # Snapshot built directly (not via _fetch_once) can carry any object -
        # so the helper is TOTAL: an absent / malformed timestamp, or one from
        # the future by more than clock jitter allows, returns None and is
        # reported here as stale (_UNKNOWN_AGE_S), never raised.
        age = observation_age(self.ts, now=time.time(), max_skew_s=_MAX_CLOCK_SKEW_S)
        if age is None:
            return _UNKNOWN_AGE_S
        return age

    def is_fresh(self, max_age_s: float) -> bool:
        """True only when there is data and its age is known and within
        ``max_age_s`` (core.math_core.freshness rules; fails closed)."""
        if self.data is None:
            return False
        return freshness(self.ts, max_age_s, now=time.time(), max_skew_s=_MAX_CLOCK_SKEW_S).fresh


_EMPTY = Snapshot()
_snapshot: Snapshot = _EMPTY
_thread: Optional[threading.Thread] = None
_task: Optional[Any] = None  # asyncio.Task or concurrent.futures.Future
_stop = threading.Event()
_start_lock = threading.Lock()

# How long stop() waits for the thread poller to exit. A fetch can outlast it
# (2s socket timeout per operation, plus listeners), which is why each poller
# also carries a generation (below) instead of relying on _stop alone.
_STOP_JOIN_S = 3.0

# Poller generation. stop() bumps it and each poller exits once its own
# generation is no longer current, without publishing the fetch it was in.
# AUDIT 2026-10-27 (s144 true-audit): the shared _stop event alone was not
# enough - stop() then start() while the old thread was still inside a slow
# fetch (past the join timeout) cleared _stop again, and BOTH pollers ran for
# the life of the process, the stale one still rebinding _snapshot and firing
# every listener a second time.
_gen = 0

# Snapshot listeners (UX wave 1, ward-heat producer wire). Each listener is
# called after EVERY fetch with the new Snapshot, failed fetches included
# (RM-637's consecutive transport-failure stop counts on seeing them).
# Listeners must be cheap and fail-soft; an exception is swallowed so a noisy
# listener never stalls the poll loop, and is warned once per failure streak
# per listener (DEBUG for the repeats) so a broken tap is visible in logs/.
_listeners: list = []
_listeners_lock = threading.Lock()
_failing_listeners: set = set()  # id(fn) of listeners in a failure streak

# Once-per-streak warning flags for conditions that would otherwise repeat on
# every 0.5s poll: an unusable relay `ts` and an unresolvable vision token.
_ts_warned = False
_token_warned = False

# Set while the poll loop is in a streak of unexpected raises (S144-T-2519). An
# Event, not a bool, because the thread poller and the async poller (on the
# AppLoop thread) both read and write it.
_poll_failing = threading.Event()

# Set while the relay keeps sending bodies past _MAX_BODY_BYTES (S144-T-2520);
# a body read within the cap clears it. An Event for the same reason as above.
_body_oversized = threading.Event()


def _reset_log_streaks_for_tests() -> None:
    """Re-arm every once-per-streak warning. Test helper."""
    global _ts_warned, _token_warned
    _ts_warned = False
    _token_warned = False
    _poll_failing.clear()
    _body_oversized.clear()
    with _listeners_lock:
        _failing_listeners.clear()


# A relay field or an exception message can be any size and any script, and a
# log line is no place to echo it whole (S144-T-2517). _brief() never raises
# and returns ASCII of at most limit + 5 characters: None, a bool and a
# float print as themselves; an int prints only below _BRIEF_INT_LIMIT; a
# string is quoted with its non-ASCII and control characters escaped and its
# content cut to limit (default _BRIEF_CHARS); anything else is named by its
# type.
def _brief(value: object, limit: int = _BRIEF_CHARS) -> str:
    """Return a short ASCII description of an untrusted value for a log line."""
    if value is None or isinstance(value, (bool, float)):
        return repr(value)
    if isinstance(value, int):
        if -_BRIEF_INT_LIMIT < value < _BRIEF_INT_LIMIT:
            return repr(value)
        return "<int out of range>"
    if isinstance(value, str):
        head = value[:limit].encode("ascii", "backslashreplace")
        inner = repr(head.decode("ascii"))[1:-1]  # control chars escaped too
        text = "'" + inner[:limit] + "'"
        cut = len(value) > limit or len(inner) > limit
        return text + "..." if cut else text
    return f"<{type(value).__name__}>"


# A name fit for a log line: printable ASCII, 1.._NAME_CHARS long, else None.
def _plain_name(name: object) -> str | None:
    if (isinstance(name, str) and 0 < len(name) <= _NAME_CHARS
            and name.isascii() and name.isprintable()):
        return name
    return None


# Describe an exception as repr() shows a one-argument one, TypeName('msg'),
# with the message through _brief(limit=_EXC_CHARS) (S144-T-2521). Never
# raises: the message is read through traceback's own guard (the one
# logging.exception relies on), which gives "<exception str() failed>" for a
# __str__ that raises (S144-T-2522) instead of a new blind except here. A type
# name that is not plain ASCII reads as <exception>.
def _exc_brief(exc: BaseException) -> str:
    name = _plain_name(type(exc).__name__) or "<exception>"
    text = str(traceback.TracebackException.from_exception(
        exc, limit=0, lookup_lines=False, compact=True))
    return f"{name}({_brief(text, _EXC_CHARS)})" if text else f"{name}()"


# Name a listener by its __qualname__, never by repr(), which for a bound
# method or a callable object runs arbitrary code of any size (S144-T-2521).
# Only a plain function (a bound method by its function) is asked for a name:
# a callable object's attribute lookup can run its own __getattr__. Anything
# else, or a name that is not plain ASCII, reads as <TypeName>.
def _callable_name(fn: object) -> str:
    target = fn.__func__ if isinstance(fn, types.MethodType) else fn
    if isinstance(target, (types.FunctionType, types.BuiltinFunctionType)):
        plain = _plain_name(target.__qualname__)
        if plain is not None:
            return plain
    return f"<{_plain_name(type(fn).__name__) or 'callable'}>"


def add_listener(fn: Callable[..., object]) -> None:
    """Register a snapshot listener. Called after every fetch.

    The listener receives the new Snapshot. Idempotent: a listener
    already registered is not added again (compared by identity).
    """
    with _listeners_lock:
        for existing in _listeners:
            if existing is fn:
                return
        _listeners.append(fn)


def remove_listener(fn: Callable[..., object]) -> None:
    """Remove a listener if present. Idempotent."""
    with _listeners_lock:
        try:
            _listeners.remove(fn)
        except ValueError:
            pass
        _failing_listeners.discard(id(fn))


def clear_listeners() -> None:
    """Drop all listeners. Test helper."""
    with _listeners_lock:
        _listeners.clear()
        _failing_listeners.clear()


def _fire_listeners(snap: Snapshot) -> None:
    with _listeners_lock:
        listeners = list(_listeners)
    for fn in listeners:
        try:
            fn(snap)
        except Exception as exc:  # noqa: BLE001
            with _listeners_lock:
                first = id(fn) not in _failing_listeners
                _failing_listeners.add(id(fn))
            if first:
                _log.warning(
                    "liveclient_cache listener %s failed: %s "
                    "(further failures logged at debug until it succeeds)",
                    _callable_name(fn), _exc_brief(exc),
                )
            else:
                _log.debug("liveclient_cache listener %s: %s",
                           _callable_name(fn), _exc_brief(exc))
        else:
            if _failing_listeners:
                with _listeners_lock:
                    _failing_listeners.discard(id(fn))


def _auth_headers() -> dict:
    """Resolve the relay auth header via core.vision_token.

    AUDIT 2026-06-11 (deep-audit P2-W1-A): the previous fallback returned
    the retired hardcoded legacy token, silently un-retiring the constant
    that vision_token proposal 1.7 (2026-04-28) removed. A running relay
    server resolves its token through the same raising resolver
    (vision_server/_config.py), so the legacy constant could never
    authenticate against a live server anyway - it only masked a broken
    deploy. On resolver failure we now send an empty token: the request
    401s, the snapshot fails soft, and the 0.5s poll loop retries.

    The failure is warned once per streak (DEBUG for the repeats): it was
    DEBUG-only, so a broken token source left the cache 401ing on every poll
    with nothing in logs/. Only the exception is logged, never a token.
    """
    global _token_warned
    try:
        from core.vision_token import get_vision_token
        headers = {"X-RC-Token": get_vision_token()}
    except Exception as exc:  # noqa: BLE001
        if not _token_warned:
            _token_warned = True
            _log.warning(
                "liveclient_cache: vision token unresolved (%s); relay requests "
                "will 401 until it resolves", _exc_brief(exc),
            )
        else:
            _log.debug("liveclient_cache: vision token unresolved: %s",
                       _exc_brief(exc))
        return {"X-RC-Token": ""}
    _token_warned = False
    return headers


def _coerce_ts(raw: Any) -> Optional[float]:
    """Coerce a relay-supplied `ts` to a float, or None if it is unusable.

    Strict on purpose. `bool` is rejected explicitly because it is a subclass
    of `int`, so `float(True)` is 1.0 - a 1970 timestamp, which would read as
    an enormous but PLAUSIBLE age rather than as the malformed field it is.
    """
    if raw is None or isinstance(raw, bool):
        return None
    if not isinstance(raw, (int, float)):
        return None
    try:
        value = float(raw)
    except OverflowError:
        # An int past double range (json.loads builds one from a long integer
        # literal). Raising here froze the cache: _fetch_once raised, the poll
        # loop swallowed it and nothing was republished (S144-T-2516).
        return None
    if not math.isfinite(value):  # NaN / inf
        return None
    if value <= 0.0:
        return None
    return value


# True when a relay body read with the _MAX_BODY_BYTES + 1 bound is past the
# cap (S144-T-2520): warned once per streak, DEBUG for the repeats, and never
# echoing the body - only the cap reaches the log line. A body within the cap
# ends the streak.
def _body_over_cap(raw: bytes) -> bool:
    if len(raw) <= _MAX_BODY_BYTES:
        _body_oversized.clear()
        return False
    if _body_oversized.is_set():
        _log.debug("liveclient_cache: relay body over %d bytes", _MAX_BODY_BYTES)
    else:
        _body_oversized.set()
        _log.warning(
            "liveclient_cache: relay body exceeded %d bytes; snapshot "
            "dropped as unreadable (repeats logged at debug)",
            _MAX_BODY_BYTES,
        )
    return True


def _fetch_once() -> Snapshot:
    """One relay round-trip. Returns a Snapshot reflecting whatever happened."""
    global _ts_warned
    fetched_at = time.time()
    try:
        req = Request(_RELAY_URL, headers=_auth_headers())
        with urlopen(req, timeout=_RELAY_TIMEOUT) as r:
            # One byte past the cap tells an over-cap body from one exactly at it.
            raw = r.read(_MAX_BODY_BYTES + 1)
    except HTTPError as e:
        if e.code == 404:
            return Snapshot(data=None, ts=0.0, fetched_at=fetched_at, no_game=True,
                            failure="http")
        return Snapshot(data=None, ts=0.0, fetched_at=fetched_at, no_game=False,
                        failure="http")
    except Exception:  # noqa: BLE001
        return Snapshot(data=None, ts=0.0, fetched_at=fetched_at, no_game=False,
                        failure="transport")
    try:
        # An over-cap body reads as None, which the shape check below refuses
        # as failure "parse" (S144-T-2520).
        wrap = None if _body_over_cap(raw) else json.loads(raw)
    except Exception:  # noqa: BLE001
        return Snapshot(data=None, ts=0.0, fetched_at=fetched_at, no_game=False,
                        failure="parse")
    if not isinstance(wrap, dict):
        return Snapshot(data=None, ts=0.0, fetched_at=fetched_at, no_game=False,
                        failure="parse")
    if "error" in wrap:
        return Snapshot(data=None, ts=0.0, fetched_at=fetched_at, no_game=False,
                        failure="http")
    data = wrap.get("data")
    ts = _coerce_ts(wrap.get("ts"))
    if ts is None:
        # The relay is a separate process on its own release cadence, so a
        # renamed or retyped `ts` is a contract change, not an impossibility.
        # Logged at WARNING (not debug) so it is visible in logs/ - the
        # previous code raised here, OUTSIDE the try above, and the poll loop
        # swallowed it at debug level while _snapshot silently froze.
        # Once per streak (s144 true-audit): warning on every 0.5s poll wrote
        # about 7200 lines an hour for the rest of the game after one relay
        # contract change. A usable ts re-arms it.
        if not _ts_warned:
            _ts_warned = True
            _log.warning(
                "liveclient_cache: relay envelope carried an unusable ts (%s); "
                "snapshot will be reported stale (repeats logged at debug)",
                _brief(wrap.get("ts")),
            )
        else:
            _log.debug("liveclient_cache: unusable relay ts (%s)",
                       _brief(wrap.get("ts")))
        ts = 0.0
    else:
        _ts_warned = False
    if not isinstance(data, dict):
        return Snapshot(data=None, ts=ts, fetched_at=fetched_at, no_game=False,
                        failure="parse")
    return Snapshot(data=data, ts=ts, fetched_at=fetched_at, no_game=False)


def _current(gen: int) -> bool:
    """True while ``gen`` is the live poller generation and stop is not set."""
    return gen == _gen and not _stop.is_set()


def _publish(snap: Snapshot, gen: int) -> None:
    """Rebind _snapshot and fire listeners, unless the poller was superseded
    while its fetch was in flight (a stale fetch must never overwrite the
    current poller's snapshot or reach the listeners twice)."""
    global _snapshot
    if gen != _gen:
        return
    _snapshot = snap
    _fire_listeners(snap)


# WARNING for the first unexpected raise of a streak, DEBUG for the repeats
# (S144-T-2519): DEBUG-only on every 0.5s tick is how a fetch that always
# raised froze the cache with nothing in logs/ (S144-T-2516). The exception is
# described by _exc_brief(), which never raises: an unguarded str(exc) here
# raised out of the loops' except clause and ended the poller (S144-T-2522).
# A successful poll clears _poll_failing.
def _note_poll_failure(exc: Exception) -> None:
    """Log an unexpected raise out of one poll, once per failure streak."""
    text = _exc_brief(exc)
    if _poll_failing.is_set():
        _log.debug("liveclient_cache poll: %s", text)
        return
    _poll_failing.set()
    _log.warning(
        "liveclient_cache poll raised %s; snapshot not republished "
        "(repeats logged at debug until a poll succeeds)",
        text,
    )


def _loop(poll_s: float, gen: int) -> None:
    while _current(gen):
        try:
            _publish(_fetch_once(), gen)
        except Exception as exc:  # noqa: BLE001
            _note_poll_failure(exc)
        else:
            _poll_failing.clear()
        _stop.wait(poll_s)


async def _loop_async(poll_s: float, gen: int) -> None:
    """Async equivalent of _loop. Wraps blocking HTTP in asyncio.to_thread
    so a 2s urlopen timeout never stalls the event loop."""
    while _current(gen):
        try:
            _publish(await asyncio.to_thread(_fetch_once), gen)
        except Exception as exc:  # noqa: BLE001
            _note_poll_failure(exc)
        else:
            _poll_failing.clear()
        try:
            await asyncio.sleep(poll_s)
        except asyncio.CancelledError:
            return


def _task_alive() -> bool:
    """True iff the async poll task exists AND has not finished.

    A task that has ended (``done()`` -> True: cancelled during a mid-game RC
    restart transition, or an unexpected raise) is treated as DEAD so ``start()``
    / ``get()`` respawn it. Without this, a finished-but-non-None ``_task`` froze
    the idempotent guards forever: the cache stopped polling, ``Snapshot.age_s``
    grew past the 5s bound, ``liveclient_summary()`` collapsed to ``{}``, and the
    in-game overlay never left the dashboard (the recurring "overlay not showing"
    bug). An opaque handle without ``done()`` is assumed alive (prior behavior)."""
    t = _task
    if t is None:
        return False
    done = getattr(t, "done", None)
    if callable(done):
        try:
            return not done()
        except Exception:  # noqa: BLE001
            return True
    return True


def _on_task_done(fut: Any) -> None:
    """Clear ``_task`` when the async poll loop ends so ``get()`` / ``start()`` can
    respawn it. Runs on the loop thread when the task completes. Only nulls
    ``_task`` if ``fut`` is still the current task (a newer respawn must win). An
    unexpected exit (not a plain cancel) is logged so the crash-loop is visible."""
    global _task
    if _task is fut:
        _task = None
    try:
        cancelled_fn = getattr(fut, "cancelled", None)
        if callable(cancelled_fn) and cancelled_fn():
            return
        exc_fn = getattr(fut, "exception", None)
        exc = exc_fn() if callable(exc_fn) else None
    except Exception:  # noqa: BLE001
        return
    if exc is not None:
        _log.warning(
            "liveclient_cache poll task ended with %s; will respawn on next get()",
            _exc_brief(exc),
        )


def _install_optional_taps() -> None:
    """Flag-gated, default-OFF listeners that have no other non-frozen wiring
    point. RM-605: the live-session recorder (RC_SESSION_RECORDER). RM-606:
    the self ability-usage log (RC_SELF_CAST_LOG). RM-607: the item tape
    (RC_ITEM_TAPE). RM-608: the estimated death recap (RC_DEATH_RECAP). RM-637: the OBS
    match recorder (obs.record.enabled). Each tap has its own
    try-block. Fail-soft: a tap that cannot install never blocks the poll
    loop from starting, nor the other taps."""
    # A raise here is a real failure, not a flag that is off (every
    # install_if_enabled returns False when its flag is off), so it is a
    # WARNING: at debug an operator who set the flag got no tap and no log
    # line (s144 true-audit). start() runs this once per (re)spawn, not per poll.
    try:
        from core.live_session_recorder import install_if_enabled
        install_if_enabled()
    except Exception as exc:  # noqa: BLE001
        _warn_tap_failed("core.live_session_recorder", exc)
    try:
        from core.self_cast_log import install_if_enabled as _self_cast_install
        _self_cast_install()
    except Exception as exc:  # noqa: BLE001
        _warn_tap_failed("core.self_cast_log", exc)
    # RM-607: the live inventory tape (RC_ITEM_TAPE, default OFF). Own try so
    # one tap failing never stops another from installing.
    try:
        from core.live_item_tape import install_if_enabled as _tape_install
        _tape_install()
    except Exception as exc:  # noqa: BLE001
        _warn_tap_failed("core.live_item_tape", exc)
    # RM-608: the ESTIMATED death recap (RC_DEATH_RECAP, default OFF). Its own
    # try-block so one tap failing never disables the other.
    try:
        from core.death_recap import install_if_enabled as _recap_install
        _recap_install()
    except Exception as exc:  # noqa: BLE001
        _warn_tap_failed("core.death_recap", exc)
    # RM-637 (ADR-016): OBS match recorder, gated on obs.record.enabled
    # (default false) plus the default-off vod_record feature policy.
    try:
        from core.obs_recorder import install_if_enabled as _rec_install
        _rec_install()
    except Exception as exc:  # noqa: BLE001
        _warn_tap_failed("core.obs_recorder", exc)


def _warn_tap_failed(name: str, exc: BaseException) -> None:
    _log.warning("liveclient_cache optional tap %s failed to install: %s",
                 name, _exc_brief(exc))


# Refuse a poll interval start() cannot honour (S144-T-2518): TypeError for a
# bool or a non-number, ValueError for a NaN, an infinity or anything outside
# (0, _MAX_POLL_S]. No docstring on purpose: the ruff DOC501 production census
# (S144-P-889) carries no row for this module, and a Raises section would
# move the D213 one.
def _check_poll_s(poll_s: object) -> None:
    if isinstance(poll_s, bool) or not isinstance(poll_s, (int, float)):
        msg = f"poll_s must be a number, not {type(poll_s).__name__}"
        raise TypeError(msg)
    if not (0 < poll_s <= _MAX_POLL_S):  # also False for NaN
        msg = f"poll_s must be in (0, {_MAX_POLL_S}], got {_brief(poll_s)}"
        raise ValueError(msg)


def start(poll_s: float = _DEFAULT_POLL_S) -> None:
    """Launch the background fetcher (idempotent). Prefers spawning on the
    main AppLoop if one exists; falls back to a daemon thread otherwise.

    ``poll_s`` must be a real number (not a bool) in (0, _MAX_POLL_S]: a bool
    or a non-number raises TypeError, a NaN, an infinity, zero, a negative or
    an over-long interval raises ValueError, before anything is spawned
    (S144-T-2518)."""
    global _thread, _task, _gen
    _check_poll_s(poll_s)
    with _start_lock:
        if (_thread is not None and _thread.is_alive()) or _task_alive():
            return
        _gen += 1
        gen = _gen
        _stop.clear()
        _install_optional_taps()
        try:
            from app._loop import get_loop as _get_loop
            _sched = _get_loop()
        except Exception:  # noqa: BLE001
            _sched = None
        if _sched is not None:
            _task = _sched.spawn_task(_loop_async(poll_s, gen))
            # Self-heal: clear _task when the loop ends so a cancelled/exited task
            # never wedges the idempotent guard (the overlay-freeze regression).
            _add_cb = getattr(_task, "add_done_callback", None)
            if callable(_add_cb):
                _add_cb(_on_task_done)
            _log.info("liveclient_cache started (poll=%.2fs, async)", poll_s)
        else:
            _thread = threading.Thread(
                target=_loop, args=(poll_s, gen),
                daemon=True, name="liveclient-cache",
            )
            _thread.start()
            _log.info("liveclient_cache started (poll=%.2fs, thread)", poll_s)


def stop() -> None:
    """Stop the background fetcher (mostly for tests).

    Bumps the poller generation first, so a poller that outlives the join
    timeout (still inside a fetch) exits without publishing instead of
    resuming when a later start() clears _stop."""
    global _thread, _task, _gen
    with _start_lock:
        _gen += 1
    _stop.set()
    if _thread is not None:
        _thread.join(timeout=_STOP_JOIN_S)
        _thread = None
    if _task is not None:
        try: _task.cancel()
        except Exception: pass  # noqa: BLE001
        _task = None


def get() -> Snapshot:
    """Return the latest Snapshot. Auto-starts (or RE-starts) the fetcher.

    Respawns when the async task has finished (``not _task_alive()``), not just
    when it is None - so a cancelled/exited poll task self-heals on the next read
    instead of freezing the cache stale (the overlay-not-showing regression)."""
    if not _task_alive() and (_thread is None or not _thread.is_alive()):
        start()
    return _snapshot
