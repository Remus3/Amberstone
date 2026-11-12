"""Retry a None-returning Riot helper while - and only while - it is THROTTLED.

RM-484, the offline-tool siblings of e1a1d13f7. Every public `core.riot_api`
helper returns a bare None for BOTH "Riot has no such resource" and "Riot
rate-limited us". The bulk ingest tools (timeline_ingest, ladder_role_scout,
replay_roster_pull, build_rank_baselines) read that None as absence: a
throttled ids page ended an account's history, a throttled timeline was
written to disk as a permanent `partial`, a throttled /replays listing was
recorded as an EMPTY rotation window, a throttled ladder call wrote an empty
role file.

`fetch_unthrottled` opens a `riot_api.track_outcomes()` scope around one call,
so the caller learns WHY it got None. A throttled call is retried after a
cooldown; any other outcome (ok, not_found, error) returns at once, because
retrying a real absence only burns the rate budget the throttle is about.

Limits the caller should know (s144 true-audit cycle 387):
- The scope is THREAD-LOCAL (`riot_api.OutcomeScope`): a call `fn` makes on
  another thread records nothing here and reads as not throttled.
- "Throttled" means ANY call inside one attempt was throttled. Every in-tree
  `fn` makes exactly one Riot call, so a throttled attempt returns None; a
  composite `fn` that returns data despite a throttled sub-call is retried,
  and on exhaustion its last result comes back with `throttled` True.
- The knobs are checked BEFORE `fn` runs. They are first used on the throttle
  path, so an unchecked bad value used to surface only after a real request
  had been spent and Riot had already answered 429 - mid-ingest, at the first
  throttle (S144-T-1290..1292).
"""
from __future__ import annotations

import math
import numbers
import operator
import threading
import time
from typing import Any, Callable, Optional, Tuple

from core import riot_api

# Long enough for Riot's short (1 s) bucket to refill and for a 429 cooldown
# (`Retry-After`, usually single-digit seconds) to clear. The COOLDOWN cost of
# one call is at most (attempts - 1) * wait_s = 90 s at the defaults. That is
# NOT the wall-clock bound: each attempt can also block inside riot_api's
# local bucket for the caller's `rate_limit_timeout_s` (5 s by default; some
# offline-tool call sites pass 30 s) and then wait on the HTTP request's own
# timeout (`riot_api._HTTP_TIMEOUT_S`).
DEFAULT_ATTEMPTS = 4
DEFAULT_WAIT_S = 30.0

# The largest wait accepted: the platform's own timed-wait ceiling (about 49.7
# days on Windows). `time.sleep` raises OverflowError somewhere above it, and
# only after a request has already been spent.
MAX_WAIT_S = threading.TIMEOUT_MAX

# Module seam so offline tests can neutralise the cooldown without touching
# the global `time.sleep`.
_sleep = time.sleep


def _check_attempts(attempts: Any) -> int:
    """Return *attempts* as an int >= 1, or raise TypeError / ValueError."""
    if isinstance(attempts, bool):
        raise TypeError("attempts must be an int, not bool")
    try:
        count = operator.index(attempts)
    except TypeError:
        raise TypeError(
            f"attempts must be an int, not {type(attempts).__name__}"
        ) from None
    if count < 1:
        raise ValueError(f"attempts must be at least 1, got {count}")
    return count


def _check_wait(wait_s: Any) -> float:
    """Return *wait_s* as a finite float in [0, MAX_WAIT_S], or raise."""
    if isinstance(wait_s, bool) or not isinstance(wait_s, numbers.Real):
        raise TypeError(
            f"wait_s must be a real number, not {type(wait_s).__name__}"
        )
    try:
        seconds = float(wait_s)
    except OverflowError:
        raise ValueError("wait_s is too large to be a float") from None
    if not math.isfinite(seconds):
        raise ValueError(f"wait_s must be finite, got {seconds!r}")
    if seconds < 0:
        raise ValueError(f"wait_s must not be negative, got {seconds!r}")
    if seconds > MAX_WAIT_S:
        raise ValueError(
            f"wait_s must be at most {MAX_WAIT_S!r} s, got {seconds!r}"
        )
    return seconds


def fetch_unthrottled(
    fn: Callable[[], Any],
    *,
    attempts: int = DEFAULT_ATTEMPTS,
    wait_s: float = DEFAULT_WAIT_S,
    sleep: Optional[Callable[[float], None]] = None,
) -> Tuple[Any, bool]:
    """Call *fn* until it is not rate limited. Returns `(result, throttled)`.

    `throttled` is True only when EVERY attempt was rate limited; the caller
    must then treat the None as "unknown - ask again later", never as absence.
    `throttled` False with a None result is the ordinary "no such data".

    `attempts` is an int >= 1 (bool refused); `wait_s` is a finite real in
    [0, MAX_WAIT_S] (bool refused), slept between attempts as a float;
    `sleep`, when given, is a callable that replaces the module's `_sleep`
    seam. A bad knob raises TypeError / ValueError before *fn* is called.
    An exception from *fn* propagates unchanged.
    """
    count = _check_attempts(attempts)
    seconds = _check_wait(wait_s)
    if sleep is not None and not callable(sleep):
        raise TypeError(
            f"sleep must be callable, not {type(sleep).__name__}"
        )
    nap = _sleep if sleep is None else sleep
    result = None
    for attempt in range(count):
        with riot_api.track_outcomes() as scope:
            result = fn()
        if not scope.rate_limited:
            return result, False
        if attempt < count - 1:
            nap(seconds)
    return result, True


__all__ = ["DEFAULT_ATTEMPTS", "DEFAULT_WAIT_S", "MAX_WAIT_S", "fetch_unthrottled"]
