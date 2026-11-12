"""Live duo-synergy fetch primitive - Tencent 101.qq hero-rank-double (item 277).

The LIVE half of the item-199 pick/ban duo-synergy lane. Item 199 shipped
the consumer (`core/smoothed_rates_101qq` + `/api/duo-synergy` + the
champ-select bot/sup grid) on a STATIC May-25 capture seed. This module is
the on-demand refresh: it fetches Tencent's CN-official duo-synergy table
for a lane pair so `smoothed_rates_101qq` can run on live data, falling
back to the committed static seed when the CN endpoint is unreachable.

Endpoint (verified live from Legion 2026-06-02, see
docs/_archive/CAPTURE_101QQ_INSTRUCTIONS.md):

    https://faas-6831.native.qq.com/faas/6831/1371/getRankDouble
      ?championid=&date=<YYYYMMDD>&tier=200&lane1=<lane>&lane2=<lane>
      &pagesize=200&pageindex=0

Returns the raw `data` rows (schema-identical to the static seed:
championid1/2 DDragon numeric keys, doublewinrate, iwinrate1/2, itemp1,
irank, lane1/2). In-memory TTL cache (the data is daily-refreshed); never
written to disk (third-party redistributable - the consumer's static seed
is the only on-disk copy). Fail-soft: any failure returns None.

Lane 8 true-audit (S144-T-1241, 1243-1246) - what "any failure" covers:
  - A deeply nested body ("[" * N, far under the byte cap) makes json.loads
    raise RecursionError, a RuntimeError, not a ValueError; it is a bad
    document like any other (S144-T-1241).
  - Every non-finite number dies at the parse boundary: parse_constant
    catches the NaN / Infinity / -Infinity literals, parse_float an
    out-of-range literal such as 1e400 (standard grammar, but float() makes
    it inf; S144-T-1241), and parse_int an integer too large for a float
    (10**400), which every downstream float() / math.isfinite() turns into
    an OverflowError (S144-T-1243).
  - Every call returns its OWN deep copy of the rows, so a caller editing a
    returned row never rewrites the cache; a row nested past _MAX_ROW_DEPTH
    is dropped at validation so that copy cannot recurse out (S144-T-1244).
  - A lane that is not one of the five lane strings, or a tier that is not
    a positive int (bool excluded), is None with no request: the tier rides
    unencoded in the query string and both are cache-key parts
    (S144-T-1245).
  - Only the int 0 or the string "0" is a success envelope code; the JSON
    boolean false compared equal to 0 (S144-T-1246).
"""
from __future__ import annotations

import copy
import http.client
import math
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from json import JSONDecodeError, loads
from typing import Callable, Optional

# Every hop of the fetch, redirects included, asks the wiki consent gate
# (ruling 51; RM-1441). Bound as a module name so tests fake THIS module's
# opener only (RM-801), never the shared urllib.request.
from lib.wiki_consent import WikiFetchRefused, open_consented

_ENDPOINT = "https://faas-6831.native.qq.com/faas/6831/1371/getRankDouble"
_REFERER = "https://101.qq.com/"
_USER_AGENT = "Mozilla/5.0 (RC duo-synergy fetch)"
_TIER_DEFAULT = 200
_PAGESIZE = 200
_TTL_S = 6 * 3600.0          # daily-refreshed data; 6h in-memory cache
_TIMEOUT_S = 6.0             # PER-ATTEMPT socket timeout (not a deadline)
_DATE_LOOKBACK_DAYS = 3      # try yesterday, then back a couple days for data

# TOTAL wall-clock deadline for one fetch_rows call, across the whole date
# loop. _TIMEOUT_S is a per-socket-operation timeout, so without this the
# worst case is at least _DATE_LOOKBACK_DAYS * _TIMEOUT_S = 18s, and a
# slow-drip server (a byte every few seconds) resets the socket timer on
# every read and can stall the caller indefinitely. The deadline both stops
# new date attempts and shrinks the per-attempt timeout to what is left, so
# the LAST attempt cannot overrun the budget either.
_TOTAL_BUDGET_S = 10.0
# Do not start an attempt with less than this left - a sub-half-second
# connect+read has no realistic chance and only burns the tail of the budget.
_MIN_ATTEMPT_S = 0.5

# Negative-cache TTL. Only successes used to be cached, so while the CN
# endpoint was down EVERY call re-paid the whole timeout budget. A failure is
# remembered for 5 minutes - long enough that a down endpoint is cheap to ask
# about, far shorter than the 6h success TTL so a recovered endpoint is picked
# up quickly. force_refresh bypasses it; the entry is never served as data.
_NEG_TTL_S = 300.0

# Hard cap on the response body. This is untrusted third-party input (RC does
# not control the CN endpoint), and an uncapped read lets a hostile or
# malfunctioning server stream unbounded bytes into memory. A full 200-row
# getRankDouble page is well under 100 KB, so 4 MiB is generous.
_MAX_RESPONSE_BYTES = 4 * 1024 * 1024

_LANES = frozenset({"top", "jungle", "mid", "bottom", "support"})

# Deepest container nesting a kept row may carry (the row dict itself is 1).
# A getRankDouble row is a flat record of scalars; the bound exists so the
# deep copy every cache store and serve makes can never hit the recursion
# limit (measured on Python 3.14: copy.deepcopy of a 500-deep list raises
# RecursionError, while the C JSON scanner accepts it). S144-T-1244.
_MAX_ROW_DEPTH = 16

# Injectable clock + now so tests are deterministic.
_clock: Callable[[], float] = time.monotonic


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class SynergyError(RuntimeError):
    """Any fetch/parse failure - caught at the fetch_rows boundary."""


class SynergyRefused(SynergyError):
    """The wiki consent gate refused a hop (RM-1441, ruling 51): the url, or
    a redirect target, names the League wiki host and no consent record
    exists. A ruling, not a per-date data gap, so fetch_rows stops its date
    loop on it instead of asking again for the next date."""


# in-memory cache keyed (lane1, lane2, tier, date0) -> (fetched_monotonic, rows)
_lock = threading.Lock()
_cache: dict[tuple, tuple[float, list]] = {}
# negative cache: same key shape -> monotonic timestamp of the FAILURE. Held
# separately from _cache so the success path and its len()/prune semantics are
# untouched, and so a negative entry can never be mistaken for row data.
_neg_cache: dict[tuple, float] = {}


def _candidate_dates() -> list[str]:
    """Tencent stats lag ~1 day; try yesterday then a couple days back."""
    base = _utcnow().date()
    return [(base - timedelta(days=d)).strftime("%Y%m%d")
            for d in range(1, 1 + _DATE_LOOKBACK_DAYS)]


def _build_url(lane1: str, lane2: str, tier: int, date: str) -> str:
    return (
        f"{_ENDPOINT}?championid=&date={date}&tier={tier}"
        f"&lane1={lane1}&lane2={lane2}&pagesize={_PAGESIZE}&pageindex=0"
    )


def _reject_non_finite(token: str):
    """json.loads parse_constant hook - any NaN/Infinity/-Infinity in an
    untrusted CN payload fails the whole fetch (the date loop then tries the
    next date, and fetch_rows stays fail-soft)."""
    raise SynergyError(f"payload carries a non-finite JSON literal: {token}")


def _parse_finite_float(text: str) -> float:
    """json.loads parse_float hook (S144-T-1241). parse_constant never fires
    on an out-of-range literal such as 1e400 or -1e999 - that is standard
    JSON grammar - yet float() turns it into +/-inf, the class the parse
    boundary exists to kill. The message carries only the literal's length:
    it is untrusted bytes of unbounded size."""
    value = float(text)
    if not math.isfinite(value):
        raise SynergyError(
            f"payload carries a non-finite JSON number ({len(text)}-char literal)")
    return value


def _parse_float_safe_int(text: str) -> int:
    """json.loads parse_int hook (S144-T-1243): refuse a float-overflowing integer.

    An integer literal too large for a float (10**400) parses to a Python int, and the first float() or
    math.isfinite() on it - _validate_rows' rate check, the consumer's
    coercions - raises OverflowError, which no fail-soft boundary caught.
    No field of this feed is a number that large, so it is rejected here.
    (A literal past int_max_str_digits still raises ValueError in int(),
    which the parse site already maps to a bad document.)"""
    value = int(text)
    try:
        float(value)
    except OverflowError:
        raise SynergyError(
            f"payload carries an out-of-range JSON integer ({len(text)}-char literal)"
        ) from None
    return value


def _http_get_json(url: str, timeout_s: float = _TIMEOUT_S) -> dict:
    """One-shot GET -> JSON object. Monkey-patchable seam for tests
    (augment_external_source pattern). Raises SynergyError on any failure.

    Opens through ``lib.wiki_consent.open_consented`` (RM-1441): a url
    naming the League wiki host, or an endpoint answering with a redirect
    into it, raises SynergyRefused before any wiki socket opens unless a
    consent record exists. The bare urlopen this replaced followed that 3xx."""
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": _USER_AGENT,
            "Referer": _REFERER,
        },
        method="GET",
    )
    try:
        with open_consented(req, timeout=timeout_s) as r:
            if r.status != 200:
                raise SynergyError(f"{url} -> HTTP {r.status}")
            # Read at most the cap plus one byte: that one extra byte is what
            # makes an overflow DETECTABLE without ever buffering the whole
            # stream. A Content-Length header is not trusted for this - it is
            # attacker-controlled and may be absent under chunked encoding.
            body = r.read(_MAX_RESPONSE_BYTES + 1)
        if len(body) > _MAX_RESPONSE_BYTES:
            raise SynergyError(
                f"{url} response too large (> {_MAX_RESPONSE_BYTES} bytes)")
    except SynergyError:
        raise
    except WikiFetchRefused as exc:
        # A RuntimeError, so without this it escaped fetch_rows' fail-soft
        # boundary (which catches SynergyError only).
        raise SynergyRefused(f"{url} refused: {exc}") from exc
    except (urllib.error.URLError, http.client.HTTPException, OSError,
            TimeoutError, ValueError) as exc:
        # RM-1442: urllib lets getresponse() and read() errors through
        # unwrapped, and BadStatusLine / LineTooLong / IncompleteRead are
        # HTTPException, NOT OSError; a read on a closed response raises
        # ValueError. Either escaped fetch_rows' SynergyError-only boundary.
        raise SynergyError(f"{url} fetch failed: {exc}") from exc
    try:
        # parse_constant fires on exactly the three NON-STANDARD literals
        # json.loads accepts by default - NaN, Infinity, -Infinity. They must
        # die at the door: isinstance(float("nan"), float) is True so a
        # non-finite survives every downstream type check, gets sorted on by
        # core.smoothed_rates_101qq, and json.dumps re-emits it as a bare NaN
        # token (allow_nan defaults True). That token is not valid JSON, so a
        # browser JSON.parse rejects the WHOLE /api/duo-synergy response over
        # one poisoned row.
        data = loads(body, parse_constant=_reject_non_finite,
                     parse_float=_parse_finite_float,
                     parse_int=_parse_float_safe_int)
    except SynergyError:
        raise
    except (JSONDecodeError, ValueError, RecursionError) as exc:
        # RecursionError (S144-T-1241): a deeply nested body exhausts the C
        # scanner's stack guard; it is a bad document, not a crash that
        # escapes fetch_rows' SynergyError-only boundary.
        raise SynergyError(
            f"{url} bad JSON: {type(exc).__name__}: {exc}") from exc
    if not isinstance(data, dict):
        raise SynergyError(f"{url} top-level is {type(data).__name__}, want dict")
    return data


def _nesting_within(value, limit: int) -> bool:
    """True when `value` nests containers (dict / list) at most `limit` deep.

    ITERATIVE on purpose: it guards the recursive copy.deepcopy in
    _copy_rows, so it must not itself recurse. Linear in the payload, which
    the body cap bounds."""
    stack = [(value, 1)]
    while stack:
        node, depth = stack.pop()
        if isinstance(node, dict):
            children = node.values()
        elif isinstance(node, list):
            children = node
        else:
            continue
        if depth > limit:
            return False
        stack.extend((child, depth + 1) for child in children)
    return True


def _finite_rate(rate) -> bool:
    """A usable doublewinrate: a real int / float (bool excluded) that is
    finite. math.isfinite raises OverflowError on an int too large for a
    float (S144-T-1243) - reachable from a caller-supplied envelope that
    skipped the parse boundary - so that is not finite either."""
    if isinstance(rate, bool) or not isinstance(rate, (int, float)):
        return False
    try:
        return math.isfinite(rate)
    except OverflowError:
        return False


def _validate_rows(raw: dict) -> list:
    """Tencent envelope -> the raw `data` row list, validated for the keys
    the consumer's indexer needs. Raises SynergyError on a bad/empty envelope
    so the date-loop tries the next date.

    Success is the int 0 or the string "0" only (S144-T-1246): the old
    `code in (0, "0")` test let the JSON boolean false (False == 0) and 0.0
    through. A row nested deeper than _MAX_ROW_DEPTH is dropped like any
    other non-row (S144-T-1244), so the copies fetch_rows makes are safe."""
    if not isinstance(raw, dict):
        raise SynergyError(f"payload top-level is {type(raw).__name__}, want dict")
    code = raw.get("code")
    if not ((type(code) is int and code == 0) or code == "0"):
        raise SynergyError(f"payload code={code!r} msg={raw.get('message')!r}")
    rows = raw.get("data")
    if not isinstance(rows, list) or not rows:
        raise SynergyError("payload.data empty or not a list")
    out: list = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        if r.get("championid1") is None or r.get("championid2") is None:
            continue
        rate = r.get("doublewinrate")
        # bool is a subclass of int, so a literal `true` passed the plain
        # isinstance check as a win rate. Non-finite values can also arrive by
        # a route that skipped the parse boundary (a caller-supplied envelope),
        # and one of them poisons the whole serialized response.
        if not _finite_rate(rate):
            continue
        if not _nesting_within(r, _MAX_ROW_DEPTH):
            continue
        out.append(r)
    if not out:
        raise SynergyError("payload yielded zero usable pair rows")
    return out


def _copy_rows(rows: list) -> list:
    """An independent copy of a row list (S144-T-1244). list() alone copies
    the LIST, so every caller and the cache shared one set of row dicts and a
    caller's edit rewrote the cached rows for the rest of the TTL. Deep, so a
    nested value is not shared either. Safe to recurse: every row reaching
    the cache passed _validate_rows, which bounds its nesting at
    _MAX_ROW_DEPTH (the body cap bounds size, NOT depth)."""
    return copy.deepcopy(rows)


def _args_valid(lane1, lane2, tier) -> bool:
    """fetch_rows' argument gate (S144-T-1245). Lanes must be lane STRINGS
    (a list raised TypeError on the set lookup); the tier must be a positive
    int, bool excluded - it is written into the query string unencoded and
    is part of the cache key, so a str could inject query parameters and a
    list raised TypeError building the key."""
    if not (isinstance(lane1, str) and isinstance(lane2, str)):
        return False
    if lane1 not in _LANES or lane2 not in _LANES:
        return False
    return type(tier) is int and tier > 0


def _prune_locked(now: float) -> None:
    """Drop expired entries from both caches. Caller holds _lock.

    The cache key embeds the lookup date, so yesterday's keys are never read
    again and would otherwise accumulate forever (one unreachable entry per
    day per lane pair) in a long-running process. Expired entries can never be
    served, so the prune is behavior-preserving.
    """
    stale = [k for k, (ts, _r) in _cache.items() if (now - ts) >= _TTL_S]
    for k in stale:
        _cache.pop(k, None)
    stale_neg = [k for k, ts in _neg_cache.items() if (now - ts) >= _NEG_TTL_S]
    for k in stale_neg:
        _neg_cache.pop(k, None)


def fetch_rows(
    lane1: str, lane2: str, *,
    tier: int = _TIER_DEFAULT,
    force_refresh: bool = False,
) -> Optional[list]:
    """Live raw duo-synergy rows for a lane pair (the `data` list), or None
    on any failure (fail-soft). In-memory TTL cached; tries recent dates
    until one has data, under a total wall-clock budget (_TOTAL_BUDGET_S).
    A failure is negative-cached for _NEG_TTL_S so a down endpoint stops
    costing the caller the whole budget on every call. Bad arguments (see
    _args_valid) are None with no request. Every call returns its own copy
    of the rows: editing it never touches the cache."""
    if not _args_valid(lane1, lane2, tier):
        return None
    dates = _candidate_dates()
    ckey = (lane1, lane2, tier, dates[0])
    now = _clock()
    if not force_refresh:
        with _lock:
            cached = _cache.get(ckey)
            if cached is not None and (now - cached[0]) < _TTL_S:
                return _copy_rows(cached[1])
            failed_at = _neg_cache.get(ckey)
            if failed_at is not None and (now - failed_at) < _NEG_TTL_S:
                # Remembered failure: still None (the negative entry is never
                # served as data), just None FAST.
                return None
    deadline = now + _TOTAL_BUDGET_S
    rows: Optional[list] = None
    for date in dates:
        remaining = deadline - _clock()
        if remaining < _MIN_ATTEMPT_S:
            break
        try:
            raw = _http_get_json(_build_url(lane1, lane2, tier, date),
                                 timeout_s=min(_TIMEOUT_S, remaining))
            rows = _validate_rows(raw)
        except SynergyRefused:
            break
        except SynergyError:
            continue
        if rows:
            break
    if not rows:
        with _lock:
            now = _clock()
            _prune_locked(now)
            _neg_cache[ckey] = now
        return None
    with _lock:
        now = _clock()
        _prune_locked(now)
        # `rows` was parsed by THIS call and nothing else holds it, so the
        # cache takes it as is; every caller (this one included) gets a copy.
        _cache[ckey] = (now, rows)
        _neg_cache.pop(ckey, None)
    return _copy_rows(rows)


def _reset_cache_for_tests() -> None:
    with _lock:
        _cache.clear()
        _neg_cache.clear()
