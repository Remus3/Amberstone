"""s144 true-audit cycle 387 - core/riot_retry.fetch_unthrottled.

The helper sits between five offline ingest tools and every public
`core.riot_api` helper (RM-484). Its knobs - `attempts`, `wait_s` and the
`sleep` seam - were taken unchecked, and every one of them is first USED on
the throttle path: a bad value surfaced only after a real Riot request had
already been spent and Riot had already answered 429, i.e. mid-ingest, at the
first throttle, which is exactly the moment the tool is built to survive.

  S144-T-1290  a negative, NaN, infinite or platform-oversized `wait_s`
                  raised ValueError / OverflowError from `time.sleep` only
                  after the first 429 (with the test seam, it was silently
                  passed through); a bool read as 1 s and a string raised
                  TypeError only on the throttle path.
  S144-T-1291  `attempts` of 0 or below was silently clamped to one call
                  (an asked-for "no call" made a request); a bool read as 1.
  S144-T-1292  a non-callable `sleep` was accepted and raised TypeError only
                  after the first throttled request.

Every refusal must happen BEFORE `fn` runs: the assertions count calls.
Fully offline: `fn` is a stub that records an outcome the way
`riot_api._call_ex` does; no network, no real sleep.
"""
from __future__ import annotations

import math
import threading
from fractions import Fraction

import pytest

from core import riot_api as RA
from core import riot_retry


class _Throttled:
    """A helper stub: the first *throttles* calls are 429s, then *value*."""

    def __init__(self, value=None, throttles: int = 99) -> None:
        self.value = value
        self.throttles = throttles
        self.calls = 0

    def __call__(self):
        self.calls += 1
        if self.calls <= self.throttles:
            RA._record_outcome("429")
            return None
        RA._record_outcome("ok")
        return self.value


@pytest.fixture
def naps(monkeypatch, fresh_bucket):
    # fresh_bucket: the nap reads riot_api's 429 cooldown (S144-T-2658),
    # so a cooldown another test left on the module bucket must not leak in.
    seen: list = []
    monkeypatch.setattr(riot_retry, "_sleep", seen.append)
    return seen


# ------------------------------------------------------- characterization

def test_defaults_are_four_attempts_thirty_seconds(naps):
    fn = _Throttled()
    assert riot_retry.fetch_unthrottled(fn) == (None, True)
    assert fn.calls == riot_retry.DEFAULT_ATTEMPTS == 4
    assert naps == [riot_retry.DEFAULT_WAIT_S] * 3
    assert riot_retry.DEFAULT_WAIT_S == 30.0


def test_attempts_one_never_sleeps(naps):
    fn = _Throttled()
    assert riot_retry.fetch_unthrottled(fn, attempts=1) == (None, True)
    assert fn.calls == 1 and naps == []


@pytest.mark.parametrize("wait", [0, 0.0, 2, 1.5, Fraction(1, 2)])
def test_a_finite_non_negative_real_wait_is_taken_as_float(naps, wait):
    fn = _Throttled("x", throttles=1)
    assert riot_retry.fetch_unthrottled(fn, wait_s=wait) == ("x", False)
    assert naps == [float(wait)]
    assert type(naps[0]) is float


def test_the_platform_ceiling_itself_is_accepted(naps):
    fn = _Throttled("x", throttles=1)
    got = riot_retry.fetch_unthrottled(fn, wait_s=threading.TIMEOUT_MAX)
    assert got == ("x", False)
    assert naps == [threading.TIMEOUT_MAX]


def test_an_explicit_sleep_wins_over_the_module_seam(naps):
    mine: list = []
    fn = _Throttled("x", throttles=1)
    assert riot_retry.fetch_unthrottled(fn, sleep=mine.append) == ("x", False)
    assert mine == [riot_retry.DEFAULT_WAIT_S] and naps == []


def test_an_exception_from_fn_propagates_and_closes_the_scope(naps):
    def boom():
        raise RuntimeError("upstream")

    with pytest.raises(RuntimeError, match="upstream"):
        riot_retry.fetch_unthrottled(boom)
    assert getattr(RA._OUTCOME_TLS, "stack", []) == []


# -------------------------------------------------- S144-T-1290  wait_s

@pytest.mark.parametrize(
    "wait",
    [-1, -0.001, math.nan, math.inf, -math.inf, threading.TIMEOUT_MAX * 2,
     1e12],
)
def test_a_bad_wait_value_is_refused_before_any_request(naps, wait):
    fn = _Throttled()
    with pytest.raises(ValueError, match="wait_s"):
        riot_retry.fetch_unthrottled(fn, wait_s=wait)
    assert fn.calls == 0 and naps == []


@pytest.mark.parametrize("wait", [True, False, "30", None, b"1", [1]])
def test_a_non_number_wait_is_refused_before_any_request(naps, wait):
    fn = _Throttled()
    with pytest.raises(TypeError, match="wait_s"):
        riot_retry.fetch_unthrottled(fn, wait_s=wait)
    assert fn.calls == 0 and naps == []


def test_a_huge_int_wait_is_a_value_error_not_an_overflow(naps):
    fn = _Throttled()
    with pytest.raises(ValueError, match="wait_s"):
        riot_retry.fetch_unthrottled(fn, wait_s=10 ** 400)
    assert fn.calls == 0


# ------------------------------------------------ S144-T-1291  attempts

@pytest.mark.parametrize("attempts", [0, -1, -100])
def test_fewer_than_one_attempt_is_refused_not_clamped(naps, attempts):
    fn = _Throttled()
    with pytest.raises(ValueError, match="attempts"):
        riot_retry.fetch_unthrottled(fn, attempts=attempts)
    assert fn.calls == 0


@pytest.mark.parametrize("attempts", [True, False, 2.0, "3", None])
def test_a_non_int_attempts_is_refused_before_any_request(naps, attempts):
    fn = _Throttled()
    with pytest.raises(TypeError, match="attempts"):
        riot_retry.fetch_unthrottled(fn, attempts=attempts)
    assert fn.calls == 0


# --------------------------------------------------- S144-T-1292  sleep

@pytest.mark.parametrize("sleep", [5, "sleep", object()])
def test_a_non_callable_sleep_is_refused_before_any_request(naps, sleep):
    fn = _Throttled()
    with pytest.raises(TypeError, match="sleep"):
        riot_retry.fetch_unthrottled(fn, sleep=sleep)
    assert fn.calls == 0


# =========================================================================
# Second true-audit pass (s144 cycle 657).
#
#   S144-T-2658  the cooldown between attempts ignored riot_api's own 429
#                cooldown. A 429 sets `_BUCKET` to refuse every acquire for
#                the upstream Retry-After (60 s when the header is absent,
#                clamped at 600 s); with the default 30 s wait the next
#                attempt woke INSIDE that window, so it could never reach
#                the wire - it burned an attempt on a local refusal (after
#                blocking for the caller's rate_limit_timeout_s), and a
#                Retry-After past ~90 s exhausted all four attempts locally
#                and reported a throttle the very next call would have
#                cleared. The nap is now at least the remaining cooldown.
#   S144-T-2659  `attempts` had no upper bound: a config-sourced 10**9
#                retried a persistent throttle for decades of wall clock.
#                Bounded at MAX_ATTEMPTS, refused before any request.
# =========================================================================


@pytest.fixture
def fresh_bucket(monkeypatch):
    """A clean module bucket, restored after the test."""
    bucket = RA.DualBucket(short_n=20, short_window_s=1.0,
                           long_n=100, long_window_s=120.0)
    monkeypatch.setattr(RA, "_BUCKET", bucket)
    return bucket


def _cooldown(monkeypatch, value):
    monkeypatch.setattr(
        RA, "bucket_snapshot", lambda: {"cooldown_remaining_s": value},
    )


@pytest.mark.usefixtures("fresh_bucket")
def test_no_cooldown_pending_naps_exactly_wait_s(naps):
    fn = _Throttled("x", throttles=1)
    assert riot_retry.fetch_unthrottled(fn, wait_s=30) == ("x", False)
    assert naps == [30.0]


def test_a_real_429_cooldown_longer_than_wait_s_is_waited_out(
    naps, fresh_bucket,
):
    fresh_bucket.note_429(120)
    fn = _Throttled("x", throttles=1)
    assert riot_retry.fetch_unthrottled(fn, wait_s=30) == ("x", False)
    assert len(naps) == 1
    assert 110.0 < naps[0] <= 120.0


def test_a_cooldown_shorter_than_wait_s_keeps_wait_s(naps, monkeypatch):
    _cooldown(monkeypatch, 5.0)
    fn = _Throttled("x", throttles=1)
    riot_retry.fetch_unthrottled(fn, wait_s=30)
    assert naps == [30.0]


def test_every_nap_rereads_the_cooldown(naps, monkeypatch):
    values = iter([90.0, 0.0, 200.0])
    monkeypatch.setattr(
        RA, "bucket_snapshot",
        lambda: {"cooldown_remaining_s": next(values)},
    )
    fn = _Throttled()
    assert riot_retry.fetch_unthrottled(fn, wait_s=30) == (None, True)
    assert naps == [90.0, 30.0, 200.0]


def test_the_cooldown_wait_is_capped_at_riot_apis_own_clamp(
    naps, monkeypatch,
):
    assert riot_retry.MAX_COOLDOWN_WAIT_S == RA._MAX_COOLDOWN_S
    _cooldown(monkeypatch, 1e300)
    fn = _Throttled("x", throttles=1)
    riot_retry.fetch_unthrottled(fn, wait_s=1)
    assert naps == [RA._MAX_COOLDOWN_S]


@pytest.mark.parametrize(
    "value",
    [math.nan, math.inf, -math.inf, -5.0, True, "120", None, [1]],
)
def test_a_garbage_cooldown_reading_falls_back_to_wait_s(
    naps, monkeypatch, value,
):
    _cooldown(monkeypatch, value)
    fn = _Throttled("x", throttles=1)
    assert riot_retry.fetch_unthrottled(fn, wait_s=7) == ("x", False)
    assert naps == [7.0]


@pytest.mark.parametrize(
    ("value", "expected"),
    [(0, 0.0), (0.0, 0.0), (-5.0, 0.0), (-(10 ** 400), 0.0),
     (True, 0.0), (False, 0.0), (math.nan, 0.0), (math.inf, 0.0),
     (-math.inf, 0.0), ("120", 0.0), (None, 0.0), (12, 12.0),
     (Fraction(3, 2), 1.5), (599.5, 599.5), (600.5, 600.0),
     (10 ** 400, 600.0)],
)
def test_cooldown_remaining_is_a_float_in_zero_to_the_cap(
    monkeypatch, value, expected,
):
    _cooldown(monkeypatch, value)
    got = riot_retry._cooldown_remaining()
    assert got == expected and type(got) is float


@pytest.mark.parametrize(
    "snapshot",
    [lambda: None, lambda: [], lambda: {}, lambda: 1 / 0,
     lambda: RA.no_such_attribute],
)
def test_an_unreadable_snapshot_falls_back_to_wait_s(
    naps, monkeypatch, snapshot,
):
    monkeypatch.setattr(RA, "bucket_snapshot", snapshot)
    fn = _Throttled("x", throttles=1)
    assert riot_retry.fetch_unthrottled(fn, wait_s=7) == ("x", False)
    assert naps == [7.0]


def test_the_cooldown_is_never_read_when_nothing_is_throttled(
    naps, monkeypatch,
):
    def boom():
        raise AssertionError("snapshot read on the fast path")

    monkeypatch.setattr(RA, "bucket_snapshot", boom)
    assert riot_retry.fetch_unthrottled(lambda: 3) == (3, False)
    fn = _Throttled()
    assert riot_retry.fetch_unthrottled(fn, attempts=1) == (None, True)
    assert naps == []


# ----------------------------------------------- S144-T-2659  attempts cap

def test_max_attempts_itself_is_accepted(naps, monkeypatch):
    _cooldown(monkeypatch, 0.0)
    fn = _Throttled(throttles=10 ** 6)
    got = riot_retry.fetch_unthrottled(
        fn, attempts=riot_retry.MAX_ATTEMPTS, wait_s=0,
    )
    assert got == (None, True)
    assert fn.calls == riot_retry.MAX_ATTEMPTS == 100


@pytest.mark.parametrize("extra", [1, 10 ** 9, 10 ** 400])
def test_more_than_max_attempts_is_refused_before_any_request(naps, extra):
    fn = _Throttled()
    with pytest.raises(ValueError, match="attempts"):
        riot_retry.fetch_unthrottled(
            fn, attempts=riot_retry.MAX_ATTEMPTS + extra,
        )
    assert fn.calls == 0 and naps == []
