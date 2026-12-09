"""Temporal-axis adaptation analytics.

Payload-boundary slice of the former monolithic `coaches.adaptation_hint`
(AUTONOMOUS_AUDIT spec 4.C, 2026-05-18). Holds the time-of-day /
day-of-week / duration breakdowns. `coaches.adaptation_hint` re-exports
these names so existing call sites keep working unchanged. Each mode DB
is held under contextlib.closing (S144-P-346: a bare `with
sqlite3.connect()` only commits, so it leaked one handle per mode).

Row rules (S144-T-1127..1133), shared by all three analyses:

* ``started_at`` is ISO-8601 text in UTC; a naive stamp is UTC (the
  ingest stores "+00:00"). The clock views bucket it by LOCAL wall-clock
  hour / weekday; a value that does not parse, is not text, or cannot be
  placed in local time (Windows refuses pre-1970 instants with OSError)
  skips the row.
* ``since_iso`` windows by INSTANT, never by string: an offset ``since``
  (``_parse_since`` returns local offset stamps) and the stored "+00:00"
  stamps compare correctly; a naive ``since`` is local wall-clock, as
  ``today`` is; an unparseable one admits no game.
* Results follow RM-610 (``core.resolved_wr.classify``): a remake is not
  a game, a win, a loss or a KDA sample; an unknown result is a game but
  not a win or a loss.
* Kills / deaths / assists are a KDA sample only when all three are
  non-negative whole numbers.
* The DB opens as a URI ``mode=rw`` so a file that vanished after
  ``_db``'s exists() check is never re-created empty.
"""
from __future__ import annotations

import math
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from coaches._adaptation_common import SUPPORTED_MODES, _db, logger
from core.resolved_wr import classify

_WEEKDAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")

_DURATION_TIERS = (
    ("stomp",    0,    15 * 60),
    ("quick",    15 * 60, 25 * 60),
    ("standard", 25 * 60, 35 * 60),
    ("long",     35 * 60, 10 ** 9),   # open-ended upper bound
)

# Columns read from ``matches`` when present; module constants only, so
# the one dynamic SELECT never carries a caller value into SQL text.
_COLUMNS = ("started_at", "win", "duration_sec", "champion",
            "kills", "deaths", "assists")

_DEFAULT_MIN_GAMES = 3


def _connect(path: Path) -> sqlite3.Connection:
    """Open an EXISTING mode DB (URI ``mode=rw``, never create).

    A UNC path keeps the plain connect: its file: URI carries an
    authority SQLite refuses (the same rule as the coach-mentor
    analyzer's opener). Path.as_uri() percent-encodes '#', '?', '%'.
    """
    unc = ("\\\\", "//")
    if not str(path).startswith(unc):
        resolved = Path(path).resolve()
        if not str(resolved).startswith(unc):
            return sqlite3.connect(f"{resolved.as_uri()}?mode=rw", uri=True)
    return sqlite3.connect(path)


def _read_mode(mode: str, label: str) -> list[dict]:
    """Every ``matches`` row of one mode DB as a dict over the present
    ``_COLUMNS``; [] when the DB is absent, unreadable or has no table.

    s185 C31b (CodeQL 127): the mode is allow-listed HERE too, at the sink,
    not only inside ``_db`` (a query-string mode reaches this function)."""
    if mode not in SUPPORTED_MODES:
        return []
    db = _db(mode)
    if db is None:
        return []
    try:
        with closing(_connect(db)) as conn:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(matches)")}
            names = [c for c in _COLUMNS if c in cols]
            if not names:
                return []
            select = ", ".join(names)
            return [dict(zip(names, row))
                    for row in conn.execute(f"SELECT {select} FROM matches")]
    except sqlite3.Error as e:
        logger.debug("%s err %s: %s", label, mode, e)
        return []


def _modes(mode: str | None) -> tuple:
    return (mode,) if mode else SUPPORTED_MODES


def _min_games(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        return _DEFAULT_MIN_GAMES
    return value


def _started_utc(value: Any) -> datetime | None:
    """``started_at`` as an aware UTC datetime; a naive stamp is UTC."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    try:
        return parsed.astimezone(timezone.utc)
    except (OverflowError, ValueError):
        return None


def _local(instant: datetime | None) -> datetime | None:
    """*instant* in local wall-clock time, or None when the platform
    cannot place it (Windows: OSError before 1970 / at the year edges)."""
    if instant is None:
        return None
    try:
        return instant.astimezone()
    except (OverflowError, OSError, ValueError):
        return None


def _window(since_iso: Any) -> Callable[[Any], bool]:
    """Predicate over a raw ``started_at``: inside the ``since`` window.

    No ``since`` (None / "") admits every row without reading the stamp.
    A naive ``since`` is local wall-clock; one that does not parse (or is
    not text) admits nothing.
    """
    if since_iso is None or since_iso == "":
        return lambda _raw: True
    start = None
    if isinstance(since_iso, str):
        try:
            parsed = datetime.fromisoformat(since_iso.strip())
        except ValueError:
            parsed = None
        if parsed is not None:
            try:
                # astimezone() on a naive value reads it as local time.
                start = parsed.astimezone(timezone.utc)
            except (OverflowError, OSError, ValueError):
                start = None
    if start is None:
        return lambda _raw: False

    def inside(raw: Any) -> bool:
        t = _started_utc(raw)
        return t is not None and t >= start
    return inside


def _count(value: Any) -> int | None:
    """A non-negative whole number from a stored column, else None.

    SQLite converts numeric text in an INTEGER column on insert, so a str
    or a blob reaching here is junk; a bool is not a count; a float
    counts only when integral and finite.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        number = value
    elif isinstance(value, float) and math.isfinite(value) and value.is_integer():
        number = int(value)
    else:
        return None
    return number if number >= 0 else None


def _duration(value: Any) -> int | None:
    """Whole seconds (truncated) of a positive finite int / float, else
    None. A str or blob is junk for the same reason as in ``_count``."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    seconds = int(value)
    return seconds if seconds >= 1 else None


def _new_bucket() -> dict:
    return {"games": 0, "wins": 0, "losses": 0,
            "k_sum": 0, "d_sum": 0, "a_sum": 0, "kda_sample": 0}


def _add(bucket: dict, row: dict) -> bool:
    """Count *row* into *bucket*; False (nothing counted) for a remake."""
    verdict = classify({"win": row.get("win"),
                        "duration_sec": row.get("duration_sec")})
    if verdict == "remake":
        return False
    bucket["games"] += 1
    if verdict == "win":
        bucket["wins"] += 1
    elif verdict == "loss":
        bucket["losses"] += 1
    k, d, a = (_count(row.get(c)) for c in ("kills", "deaths", "assists"))
    if k is not None and d is not None and a is not None:
        bucket["k_sum"] += k
        bucket["d_sum"] += d
        bucket["a_sum"] += a
        bucket["kda_sample"] += 1
    return True


def _stats(bucket: dict, min_games: int) -> dict:
    """The per-bucket tail every view shares, in its historical order."""
    reported = bucket["wins"] + bucket["losses"]
    wr = (bucket["wins"] / reported) if reported else None
    kda_ratio = None
    n = bucket["kda_sample"]
    if n:
        k = bucket["k_sum"] / n
        d = bucket["d_sum"] / n
        a = bucket["a_sum"] / n
        kda_ratio = round((k + a) / max(d, 1.0), 2)
    return {
        "games": bucket["games"],
        "wins": bucket["wins"],
        "losses": bucket["losses"],
        "win_rate": (round(wr, 3) if wr is not None else None),
        "kda_ratio": kda_ratio,
        "kda_sample": n,
        "insight": bucket["games"] >= min_games,
    }


def _best_worst(out_buckets: list[dict]) -> tuple[dict | None, dict | None]:
    """Best / worst by win rate, broken by KDA ratio, over insight-worthy
    buckets only, so a single-game outlier can't top the list."""
    insightful = [b for b in out_buckets
                  if b["insight"] and b["win_rate"] is not None]
    if not insightful:
        return None, None

    def key(b: dict) -> tuple:
        return (b["win_rate"], b["kda_ratio"] or 0)
    return max(insightful, key=key), min(insightful, key=key)


def _clock_buckets(mode: str | None, since_iso: Any, label: str,
                   axis: Callable[[datetime], int], size: int,
                   ) -> tuple[list[dict], int]:
    """Bucket every in-window game by ``axis(local start)``."""
    buckets = [_new_bucket() for _ in range(size)]
    inside = _window(since_iso)
    total = 0
    for m in _modes(mode):
        for row in _read_mode(m, label):
            raw = row.get("started_at")
            local = _local(_started_utc(raw))
            if local is None or not inside(raw):
                continue
            if _add(buckets[axis(local)], row):
                total += 1
    return buckets, total


def time_of_day_analysis(
    mode: str | None = None,
    since_iso: str | None = None,
    min_games: int = 3,
) -> dict:
    """Bucket matches by local hour-of-day and return per-hour stats.

    ``mode`` restricts to a single mode DB; ``None`` sums across all.
    ``since_iso`` clamps history (default: all time).
    ``min_games`` controls what counts as an insight-worthy bucket -
    buckets below threshold are still returned but flagged
    ``insight=False`` so callers can filter cheaply.

    Returns::

        {
          "mode": mode or "all",
          "since": since_iso or None,
          "buckets": [
            {"hour": 0, "games": N, "wins": W, "losses": L,
             "win_rate": 0.5 or None, "kda_ratio": 2.3 or None,
             "insight": True or False},
            ...
          ],
          "best": {"hour": 15, ...} or None,
          "worst": {"hour": 2, ...} or None,
          "total_games": M,
        }
    """
    floor = _min_games(min_games)
    buckets, total_games = _clock_buckets(
        mode, since_iso, "time_of_day", lambda dt: dt.hour, 24)
    out_buckets = [{"hour": h, **_stats(buckets[h], floor)}
                   for h in range(24)]
    best, worst = _best_worst(out_buckets)
    return {
        "mode": mode or "all",
        "since": since_iso,
        "total_games": total_games,
        "buckets": out_buckets,
        "best": best,
        "worst": worst,
    }


def duration_analysis(
    mode: str | None = None,
    champion: str | None = None,
    since_iso: str | None = None,
    min_games: int = 3,
) -> dict:
    """Bucket matches by game duration and return per-tier win-rate + KDA.

    Tiers: stomp (<15min), quick (15-25), standard (25-35), long (35+).
    ``champion`` filters to one champ (cross-mode if ``mode`` is None).
    Returns the same shape as time_of_day_analysis: per-tier buckets
    plus ``best`` / ``worst`` picked from insight-worthy tiers. A row
    without a positive finite numeric duration is not tiered.
    """
    floor = _min_games(min_games)
    buckets = {name: _new_bucket() for (name, _, _) in _DURATION_TIERS}
    inside = _window(since_iso)
    total_games = 0
    for m in _modes(mode):
        for row in _read_mode(m, "duration_analysis"):
            if champion and row.get("champion") != champion:
                continue
            dur = _duration(row.get("duration_sec"))
            if dur is None or not inside(row.get("started_at")):
                continue
            tier = next((name for (name, lo, hi) in _DURATION_TIERS
                         if lo <= dur < hi), None)
            if tier is not None and _add(buckets[tier], row):
                total_games += 1

    out_buckets = [
        {"tier": name, "lo_sec": lo, "hi_sec": hi if hi < 10 ** 8 else None,
         **_stats(buckets[name], floor)}
        for (name, lo, hi) in _DURATION_TIERS
    ]
    best, worst = _best_worst(out_buckets)
    return {
        "mode": mode or "all",
        "champion": champion,
        "since": since_iso,
        "total_games": total_games,
        "buckets": out_buckets,
        "best": best,
        "worst": worst,
    }


def day_of_week_analysis(
    mode: str | None = None,
    since_iso: str | None = None,
    min_games: int = 3,
) -> dict:
    """Bucket matches by local weekday (0=Mon .. 6=Sun).

    Same shape as :func:`time_of_day_analysis` but axis is weekday
    instead of hour. ``best``/``worst`` are picked only from buckets
    meeting ``min_games``.
    """
    floor = _min_games(min_games)
    buckets, total_games = _clock_buckets(
        mode, since_iso, "day_of_week", lambda dt: dt.weekday(), 7)
    out_buckets = [{"weekday": d, "name": _WEEKDAY_NAMES[d],
                    **_stats(buckets[d], floor)}
                   for d in range(7)]
    best, worst = _best_worst(out_buckets)
    return {
        "mode": mode or "all",
        "since": since_iso,
        "total_games": total_games,
        "buckets": out_buckets,
        "best": best,
        "worst": worst,
    }
