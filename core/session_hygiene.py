"""core/session_hygiene.py - deterministic session-hygiene analytics.

Serves the Haiku-to-ZERO north star (BACKLOG "Session-hygiene + tilt-nudge
cluster"): ZERO API, ZERO LLM. Pure local SQL + math over the tracked
player's OWN stored match history in data/rewind_history.db, one row per
game the player played (so the corpus is already player-scoped).

Every verdict is an ODDS-SHIFT phrased as "your WR is N pts higher/lower in
this context", never causal advice ("you play worse when tired"). We only
observe the player's own historical win-rate conditioned on context; we do
not claim causation.

WHY laplace everywhere: a 2-0 bucket must not outrank a 14-8 one and a
1-game bucket must never read 0% or 100%. Every rate is routed through
core.smoothed_rates.laplace_rate (shared Laplace/Beta primitive, CLAUDE.md
#90) and every bucket also carries a blend()-toward-baseline value so a
consumer can trust small samples less. Raw n rides on every bucket so the
UI can show/hide by confidence.

Read-only. Mirrors core.duration_winrate's _open_ro() seam (`_open_ro` in
core/duration_winrate.py): the read-only URI is built with Path.as_uri(), so
a '#', '?' or '%' in the checkout path names the right file (S144-T-249 /
S144-T-1086). Tests inject a synthetic tmp_path db and the suite stays
clean-checkout safe (the real db is gitignored). Never writes to the db.

Results follow the RM-610 resolved-WR rule (core.resolved_wr.classify): a
remake or an unknown result (NULL / junk tracked_win) still occupies its
slot in the session sequence - it was played - but never enters a WR
bucket, the baseline or the loss run, and is counted under "unresolved"
(S144-T-1090; it used to be a loss, and a remake a full WR sample).
A stored row whose timestamps are not plausible epoch ms, or that ends
before it starts, cannot be sequenced and is counted under "rows_skipped"
instead of raising (S144-T-1089).

Never raises. Three outcomes, told apart by "source" (S144-T-73):
  - "db": the corpus was read; ok True.
  - "absent": no db file yet; ok True, n=0, empty buckets and an UNKNOWN
    readiness (score None, state "unknown"): no evidence is not a neutral
    50 (Y-04, external reference O + Q).
  - "unavailable" (the db exists but could not be read: corrupt, locked, no
    matches table) or "invalid_argument" (a bad queue_ids / now_ms / tz /
    conn / db_path): ok False, a short fixed "error" and nothing else, so
    no caller can mistake it for an empty corpus. Raw error text goes to
    the log only, never into the payload.
"""
from __future__ import annotations

import logging
import math
import sqlite3
import time
from datetime import datetime, tzinfo
from itertools import islice
from pathlib import Path
from typing import Iterable, Optional

from core.resolved_wr import classify, resolution_select
from core.smoothed_rates import blend, laplace_rate, shrink

log = logging.getLogger("rc.session_hygiene")

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = _PROJECT_ROOT / "data" / "rewind_history.db"

_HOUR_MS = 3600 * 1000
_DAY_MS = 24 * _HOUR_MS

# A break longer than this between one game's end and the next game's start
# marks a new play session. 2h is the operator-tunable default.
SESSION_GAP_MS = 2 * _HOUR_MS

# A bucket below this many games does not surface a display WR (it stays a
# None sentinel); mirrors core.duration_winrate.MIN_BUCKET_N so thin cells
# read as "-" rather than a noisy extreme.
MIN_GAMES = 5

# Positions 1..POSITION_CAP; POSITION_CAP is the "Nth or later" tail bucket.
POSITION_CAP = 8

# (label, lo_ms inclusive, hi_ms exclusive | None) over gap-since-previous-game.
RUST_BUCKETS = (
    ("<6h", 0, 6 * _HOUR_MS),
    ("6-24h", 6 * _HOUR_MS, 24 * _HOUR_MS),
    ("1-2d", 24 * _HOUR_MS, 48 * _HOUR_MS),
    ("2d+", 48 * _HOUR_MS, None),
)

WEEKDAY_LABELS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")

# How many WR points (rate * this) one factor's shrink-blended delta moves the
# readiness score before clamping. 100 keeps a full 1.0-rate swing == 100 pts.
_READINESS_PTS = 100.0

# shrink() confidence thresholds -> tier. With DEFAULT_K=5: shrink(20)=0.8,
# shrink(5)=0.5.
_CONF_HIGH = 0.8
_CONF_MED = 0.5

# ---- Y-04 readiness light + override/flag table (external reference O + Q) --
# Thresholds are MEASURED on the operator's own corpus (read-only, 2026-10-04,
# data/rewind_history.db: 2963 games, 529 sessions, baseline laplace WR
# 0.5157), never copied from anywhere.
#
# LOSS_STREAK_K: WR of the next game given the CURRENT in-session loss run is
# >= k, pooled: k>=1 -0.4 pts (n=1178), k>=2 -1.4 (n=484), k>=3 -4.4 (n=206),
# k>=4 -8.4 (n=93), k>=5 -12.4 (n=44). The knee is at 3: below it the shift is
# inside noise, from it on it is several pts and grows.
LOSS_STREAK_K = 3
# FACTOR_FLAG_PTS: a contributing factor whose shrink-blended delta is at or
# below this raises a signal flag. Measured: of 43 buckets with n >= MIN_GAMES,
# 13 sit at <= -2, 11 at <= -3, 6 at <= -5; -3 is the first level that
# separates the loss-run knee (-4.4) from the k>=2 noise (-1.4).
FACTOR_FLAG_PTS = -3.0
# deep_session fires at position POSITION_CAP when that bucket's blended WR is
# below baseline (measured: the 8+ bucket runs -1.6 pts, n=811). It is a
# SIGNAL (counts toward the 2/3 rule), not an override: -1.6 sits inside the
# same noise band as the k>=2 loss run, and as a hard cap it turned 23% of
# replayed queue instants yellow on its own. Only loss_streak, whose knee is
# measured at -4.4, is a hard override.
# No dedicated rust override: the longest rust bucket (2d+) runs +6.0 pts
# (n=100) and every gap >= N days tail through 30d is ABOVE baseline here, so a
# "long break" override would contradict this operator's own data. A rust
# bucket that does run below baseline (1-2d: -4.1, n=70) is caught by the
# generic factor rule instead.
#
# Composite light from the score: at or below this reads yellow (matches the
# panel's existing <=45 "unfavorable" band in session_hygiene.js), else green.
_LIGHT_LOW_SCORE = 45.0
_LIGHT_RANK = {"green": 0, "yellow": 1, "red": 2}


# ---- input bounds (s144 true-audit cycle 355) -------------------------------
# At most this many queue ids per filter (Riot has a few dozen live queues);
# a longer iterable is refused after reading MAX_QUEUE_IDS + 1 entries, so an
# endless one cannot hang the call, and the bound list stays far below
# SQLite's host-parameter limit (an over-limit list used to read as an empty
# corpus).
MAX_QUEUE_IDS = 64
# SQLite binds a signed 64-bit INTEGER; a larger Python int raised
# OverflowError (not sqlite3.Error) past the old catch.
_SQLITE_INT_MAX = 2 ** 63 - 1
# A plausible epoch-ms timestamp: after 1970-01-02 UTC (a negative or
# near-zero local time raises OSError in Windows localtime) and before
# 3000-01-01 UTC (the Windows localtime ceiling; far past it fromtimestamp
# raises OverflowError / ValueError). Out-of-range = cannot be sequenced.
_TS_MIN_MS = 86_400_000
_TS_MAX_MS = 32_503_680_000_000


def _as_ts(value) -> Optional[int]:
    """*value* as integer epoch ms inside the plausible window, else None.

    Accepts an int (never a bool) or a finite float; anything else - text,
    bytes, None, NaN, inf, a container - is None.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        number = value
    elif isinstance(value, float):
        if not math.isfinite(value):
            return None
        number = int(value)
    else:
        return None
    if not _TS_MIN_MS <= number <= _TS_MAX_MS:
        return None
    return number


def _queue_filter(queue_ids) -> tuple[Optional[tuple], bool]:
    """(ids, valid). (None, True) = no filter; (ids, True) = a non-empty
    tuple of distinct ids in first-seen order; (None, False) = refused.

    An id is an int (never a bool) in 0..2**63-1. A str / bytes / mapping is
    refused rather than iterated (a str was filtered one character at a
    time); so is an explicit empty filter and one longer than
    MAX_QUEUE_IDS entries (counted before de-duplication).
    """
    if queue_ids is None:
        return (None, True)
    if isinstance(queue_ids, (str, bytes, bytearray, dict)):
        return (None, False)
    try:
        items = list(islice(iter(queue_ids), MAX_QUEUE_IDS + 1))
    except TypeError:
        return (None, False)
    if not items or len(items) > MAX_QUEUE_IDS:
        return (None, False)
    ids: list = []
    for q in items:
        if (isinstance(q, bool) or not isinstance(q, int)
                or not 0 <= q <= _SQLITE_INT_MAX):
            return (None, False)
        if q not in ids:
            ids.append(int(q))
    return (tuple(ids), True)


def _open_ro(db_path: Path) -> tuple[Optional[sqlite3.Connection], str]:
    """(conn, source): (None, "absent") when there is no db file,
    (None, "unavailable") when it cannot be opened, else (conn, "db").

    The URI comes from Path.as_uri() so a '#', '?' or '%' in the path is
    percent-encoded instead of ending the path (S144-T-1086)."""
    try:
        if not db_path.exists():
            return (None, "absent")
        uri = db_path.resolve().as_uri() + "?mode=ro"
        # The caller closes it (compute_session_hygiene's finally).
        conn = sqlite3.connect(uri, uri=True)
        return (conn, "db")
    except (sqlite3.Error, OSError, ValueError) as exc:
        log.warning("session_hygiene open: %s", exc)
        return (None, "unavailable")


def _load_rows(conn: sqlite3.Connection,
               queue_ids: Optional[tuple]) -> tuple[list, int]:
    """(rows, skipped): the tracked player's games sorted by creation time
    ascending, and how many stored rows could not be sequenced.

    Each item: (creation_ms, end_ms, win, champ_id), win 1 / 0 for a
    resolved result and None for a remake or an unknown one (RM-610,
    core.resolved_wr.classify). A row with a null, non-numeric or
    implausible timestamp, or one that ends before it starts, is skipped.
    queue_ids is a pre-validated tuple (_queue_filter) or None.
    """
    where = ["game_creation_ts IS NOT NULL", "game_end_ts IS NOT NULL"]
    params: list = []
    if queue_ids is not None:
        placeholders = ",".join("?" for _ in queue_ids)
        where.append(f"queue_id IN ({placeholders})")
        params.extend(queue_ids)
    sql = ("SELECT m.game_creation_ts, m.game_end_ts, m.tracked_win, "
           "m.tracked_champion_id" + resolution_select(conn, "m")
           + " FROM matches m WHERE " + " AND ".join(where)
           + " ORDER BY m.game_creation_ts ASC")
    cur = conn.execute(sql, params)
    names = [d[0] for d in cur.description]
    out = []
    skipped = 0
    for raw in cur.fetchall():
        row = dict(zip(names, raw))
        creation = _as_ts(raw[0])
        end = _as_ts(raw[1])
        if creation is None or end is None or end < creation:
            skipped += 1
            continue
        kind = classify(row)
        win = 1 if kind == "win" else 0 if kind == "loss" else None
        out.append((creation, end, win, raw[3]))
    # SQLite orders INTEGER and REAL values numerically together and sorts
    # text / blobs after them; those are skipped above, so the order holds.
    return out, skipped


def _degraded(source: str, error: str) -> dict:
    """The ok=False payload: a fixed reason, never raw exception text."""
    return {"ok": False, "source": source, "error": error}


def _sessionize(rows: list):
    """Annotate each row with (session_id, position_in_session, prev_champ).

    prev_champ is the champion of the immediately preceding game IN THE SAME
    session, or None at a session boundary. Returns a list of dicts.
    """
    annotated = []
    session_id = -1
    position = 0
    prev_end = None
    prev_champ = None
    for creation, end, win, champ in rows:
        new_session = prev_end is None or (creation - prev_end) > SESSION_GAP_MS
        if new_session:
            session_id += 1
            position = 1
            in_session_prev_champ = None
        else:
            position += 1
            in_session_prev_champ = prev_champ
        annotated.append({
            "creation": creation, "end": end, "win": win, "champ": champ,
            "session_id": session_id, "position": position,
            "prev_champ": in_session_prev_champ,
            # gap since the previous game overall (None for the very first).
            "gap_ms": None if prev_end is None else (creation - prev_end),
        })
        prev_end = end
        prev_champ = champ
    return annotated


def _bucket(wins: int, games: int, overall_wr: float, **extra) -> dict:
    """A WR bucket carrying raw n, a display wr (None when thin), and a
    shrink-toward-baseline blended wr (always interior for real inputs)."""
    rate = laplace_rate(wins, games)
    d = {
        "wins": wins,
        "games": games,
        # display: shrunk laplace when the sample is trustworthy, else omitted.
        "wr": round(rate, 4) if games >= MIN_GAMES else None,
        # always present: pulled toward the player's baseline by confidence.
        "wr_blended": round(blend(rate, overall_wr, shrink(games)), 4),
    }
    d.update(extra)
    return d


def _rust_index(gap_ms: int) -> Optional[int]:
    for i, (_label, lo, hi) in enumerate(RUST_BUCKETS):
        if gap_ms >= lo and (hi is None or gap_ms < hi):
            return i
    return None


def compute_session_hygiene(db_path: Path = DEFAULT_DB,
                            now_ms: Optional[int] = None,
                            tz: Optional[tzinfo] = None,
                            queue_ids: Optional[Iterable[int]] = None,
                            conn: Optional[sqlite3.Connection] = None) -> dict:
    """Deterministic session-hygiene verdicts over the player's own corpus.

    now_ms: current epoch ms, injectable for determinism (tests always pass
        it). Only when None do we read the wall clock. tz: timezone for
        hour/weekday bucketing, injectable (default local naive). queue_ids:
        optional queue filter (default: all games). conn: optional injected
        sqlite handle (else a read-only handle to db_path is opened + closed).

    Never raises. An absent db / empty corpus yields ok=True, n=0, empty
    buckets, and an unknown readiness (score None, state "unknown"). A db
    that cannot be read, or a bad argument, yields the ok=False payload
    (source "unavailable" / "invalid_argument", see the module docstring).
    n / overall_wins count RESOLVED games only; "unresolved" counts remakes
    and unknown results, "rows_skipped" rows that could not be sequenced.
    """
    if now_ms is None:
        now_ms = int(time.time() * 1000)
    now_ms = _as_ts(now_ms)
    if now_ms is None:
        return _degraded("invalid_argument", "now_ms")
    if tz is not None and not isinstance(tz, tzinfo):
        return _degraded("invalid_argument", "tz")
    try:
        datetime.fromtimestamp(now_ms / 1000.0, tz)
    except (TypeError, ValueError, ArithmeticError, OSError, RuntimeError,
            AttributeError) as exc:
        # tzinfo.utcoffset of a caller's class: the base tzinfo raises
        # NotImplementedError (a RuntimeError), a wrong return type
        # TypeError, an out-of-range offset ValueError.
        log.warning("session_hygiene tz: %s", type(exc).__name__)
        return _degraded("invalid_argument", "tz")
    queue_filter, queue_ok = _queue_filter(queue_ids)
    if not queue_ok:
        return _degraded("invalid_argument", "queue_ids")
    if conn is not None and not isinstance(conn, sqlite3.Connection):
        return _degraded("invalid_argument", "conn")

    own = conn is None
    source = "db"
    if own:
        if not isinstance(db_path, (str, Path)):
            return _degraded("invalid_argument", "db_path")
        conn, source = _open_ro(Path(db_path))

    rows: list = []
    skipped = 0
    if conn is not None:
        try:
            rows, skipped = _load_rows(conn, queue_filter)
        except sqlite3.Error as exc:
            log.warning("session_hygiene query: %s", exc)
            source = "unavailable"
        finally:
            if own:
                try:
                    conn.close()
                except sqlite3.Error as exc:
                    log.debug("session_hygiene close: %s", exc)
    if source == "unavailable":
        return _degraded("unavailable", "session history unavailable")
    if skipped:
        log.warning("session_hygiene: %d stored row(s) could not be "
                    "sequenced and were skipped", skipped)

    # A game that has not started yet cannot be "played" relative to now. In
    # production now_ms is after every stored game so this is a no-op; it only
    # matters when a caller simulates a now_ms mid-corpus (tests do this).
    rows = [r for r in rows if r[0] <= now_ms]

    annotated = _sessionize(rows)
    resolved = [a for a in annotated if a["win"] is not None]
    total_games = len(resolved)
    total_wins = sum(a["win"] for a in resolved)
    unresolved = len(annotated) - total_games
    overall_wr = laplace_rate(total_wins, total_games)

    # ---- session detection ------------------------------------------------
    session_ids = {a["session_id"] for a in annotated}
    session_count = len(session_ids)
    last_end = annotated[-1]["end"] if annotated else None
    gap_since_last = None if last_end is None else max(0, now_ms - last_end)
    in_session = bool(last_end is not None and gap_since_last <= SESSION_GAP_MS)
    if in_session:
        last_sid = annotated[-1]["session_id"]
        current_session_games = sum(1 for a in annotated if a["session_id"] == last_sid)
    else:
        current_session_games = 0

    # ---- wr by session position ------------------------------------------
    # Every WR tally below reads RESOLVED games only; an unresolved one still
    # shaped the session (position, gap, previous champion) above.
    pos_tally = {p: [0, 0] for p in range(1, POSITION_CAP + 1)}
    for a in resolved:
        p = min(a["position"], POSITION_CAP)
        pos_tally[p][1] += 1
        pos_tally[p][0] += a["win"]
    wr_by_position = []
    for p in range(1, POSITION_CAP + 1):
        w, g = pos_tally[p]
        label = f"{p}+" if p == POSITION_CAP else str(p)
        wr_by_position.append(_bucket(w, g, overall_wr, position=p, label=label))

    # ---- wr by hour / weekday --------------------------------------------
    hour_tally = {h: [0, 0] for h in range(24)}
    wd_tally = {d: [0, 0] for d in range(7)}
    for a in resolved:
        dt = datetime.fromtimestamp(a["creation"] / 1000.0, tz)
        hour_tally[dt.hour][1] += 1
        hour_tally[dt.hour][0] += a["win"]
        wd_tally[dt.weekday()][1] += 1
        wd_tally[dt.weekday()][0] += a["win"]
    wr_by_hour = [
        _bucket(hour_tally[h][0], hour_tally[h][1], overall_wr, hour=h)
        for h in range(24)
    ]
    wr_by_weekday = [
        _bucket(wd_tally[d][0], wd_tally[d][1], overall_wr,
                weekday=d, label=WEEKDAY_LABELS[d])
        for d in range(7)
    ]

    # ---- rust (gap since previous game) ----------------------------------
    rust_tally = [[0, 0] for _ in RUST_BUCKETS]
    for a in resolved:
        if a["gap_ms"] is None:
            continue
        bi = _rust_index(a["gap_ms"])
        if bi is None:
            continue
        rust_tally[bi][1] += 1
        rust_tally[bi][0] += a["win"]
    rust = [
        _bucket(rust_tally[i][0], rust_tally[i][1], overall_wr, label=label)
        for i, (label, _lo, _hi) in enumerate(RUST_BUCKETS)
    ]

    # ---- same-champ requeue (within session only) ------------------------
    same = [0, 0]
    diff = [0, 0]
    for a in resolved:
        if a["prev_champ"] is None:
            continue  # position 1 of a session has no in-session predecessor
        bucket = same if a["champ"] == a["prev_champ"] else diff
        bucket[1] += 1
        bucket[0] += a["win"]
    same_champ_requeue = {
        "same_champ": _bucket(same[0], same[1], overall_wr),
        "diff_champ": _bucket(diff[0], diff[1], overall_wr),
    }

    # ---- in-session loss run (Y-04 loss_streak override) ------------------
    # Corpus tally: games played while the in-session loss run before them was
    # >= LOSS_STREAK_K. Current: the open session's trailing loss run. An
    # unresolved game neither extends nor breaks the run.
    streak = [0, 0]
    run = 0
    prev_sid = None
    for a in annotated:
        if a["session_id"] != prev_sid:
            run = 0
        prev_sid = a["session_id"]
        if a["win"] is None:
            continue
        if run >= LOSS_STREAK_K:
            streak[1] += 1
            streak[0] += a["win"]
        run = 0 if a["win"] else run + 1
    current_loss_run = run if in_session else 0
    loss_run_bucket = _bucket(streak[0], streak[1], overall_wr)

    # ---- readiness --------------------------------------------------------
    readiness = _readiness(
        now_ms, tz, overall_wr, in_session, current_session_games,
        gap_since_last, wr_by_position, wr_by_hour, wr_by_weekday, rust,
        current_loss_run=current_loss_run, loss_run_bucket=loss_run_bucket,
    )

    return {
        "ok": True,
        "n": total_games,
        "now_ms": now_ms,
        "session_gap_ms": SESSION_GAP_MS,
        "min_games": MIN_GAMES,
        "overall_wr": round(overall_wr, 4),
        "overall_wins": total_wins,
        "session_detection": {
            "session_count": session_count,
            "current_session_games": current_session_games,
            "gap_since_last_ms": gap_since_last,
            "in_session": in_session,
        },
        "wr_by_session_position": wr_by_position,
        "wr_by_hour": wr_by_hour,
        "wr_by_weekday": wr_by_weekday,
        "rust": rust,
        "same_champ_requeue": same_champ_requeue,
        "readiness": readiness,
        # s144 true-audit cycle 355, appended at the END (additive keys).
        "source": source,
        "unresolved": unresolved,
        "rows_skipped": skipped,
    }


def _base_light(score) -> str:
    """Composite light before any flag: unknown without a score."""
    if score is None:
        return "unknown"
    return "yellow" if score <= _LIGHT_LOW_SCORE else "green"


def _light(base: str, flags: list) -> str:
    """Apply the deterministic flag rules to a base light.

    An "override" flag caps the light at yellow (it never lifts one). Two
    flags turn green to yellow; the rule applies ONLY when currently green,
    so unknown stays unknown. Three or more flags are red.
    """
    state = base
    if len(flags) >= 3:
        return "red"
    if state == "unknown":
        return state
    if any(f.get("kind") == "override" for f in flags) and _LIGHT_RANK[state] < _LIGHT_RANK["yellow"]:
        state = "yellow"
    if len(flags) == 2 and state == "green":
        state = "yellow"
    return state


def _shift_words(delta_pts: float) -> str:
    """Odds-shift wording - "N pts lower/higher", never a cause."""
    word = "lower" if delta_pts < 0 else "higher"
    return f"{abs(delta_pts):.1f} pts {word}"


def _flags(overall_wr, factors, pos_bucket, next_position, in_session,
           current_loss_run, loss_run_bucket) -> list:
    """The deterministic override/flag table. Each flag is
    {flag, kind, n, delta_pts, note}; kind "override" caps the light."""
    flags = []
    if current_loss_run >= LOSS_STREAK_K:
        n = loss_run_bucket["games"] if loss_run_bucket else 0
        if n >= MIN_GAMES:
            d = round((loss_run_bucket["wr_blended"] - overall_wr) * _READINESS_PTS, 2)
            tail = (f"your WR after {LOSS_STREAK_K}+ straight losses in a session "
                    f"has been {_shift_words(d)} (n={n})")
        else:
            d = None
            tail = (f"too few past games after {LOSS_STREAK_K}+ straight losses "
                    f"in a session to measure (n={n})")
        flags.append({"flag": "loss_streak", "kind": "override", "n": n,
                      "delta_pts": d,
                      "note": f"{current_loss_run} straight losses this session; {tail}"})

    deep = False
    if (in_session and next_position == POSITION_CAP and pos_bucket is not None
            and pos_bucket["games"] >= MIN_GAMES
            and pos_bucket["wr_blended"] < overall_wr):
        deep = True
        d = round((pos_bucket["wr_blended"] - overall_wr) * _READINESS_PTS, 2)
        flags.append({"flag": "deep_session", "kind": "signal",
                      "n": pos_bucket["games"], "delta_pts": d,
                      "note": (f"game #{POSITION_CAP}+ this session; your WR at "
                               f"that depth has been {_shift_words(d)} "
                               f"(n={pos_bucket['games']})")})

    for f in factors:
        if not f["contributed"] or f["delta_pts"] > FACTOR_FLAG_PTS:
            continue
        if deep and f["factor"] == "session_position":
            continue  # same bucket as deep_session; never count it twice
        flags.append({"flag": f"{f['factor']}_below", "kind": "signal",
                      "n": f["n"], "delta_pts": f["delta_pts"],
                      "note": (f"{f['note']}: your WR in this context has been "
                               f"{_shift_words(f['delta_pts'])} (n={f['n']})")})
    return flags


def _readiness(now_ms, tz, overall_wr, in_session, current_session_games,
               gap_since_last, wr_by_position, wr_by_hour, wr_by_weekday, rust,
               current_loss_run=0, loss_run_bucket=None):
    """Bounded 0-100 "Should I Queue" odds-shift for the CURRENT context.

    Centered at 50. Each contributing factor moves it by its shrink-blended
    WR delta vs the player's own baseline, so thin buckets barely nudge it.
    Clamped to [0, 100]. NOT a prediction - an odds-shift.

    Y-04: with NO contributing factor there is no composite - score None,
    state "unknown" and a basis sentence, never a neutral-looking 50. The
    flag table then sets state green / yellow / red (see _light).
    """
    now_dt = datetime.fromtimestamp(now_ms / 1000.0, tz)
    next_position = min(current_session_games + 1, POSITION_CAP) if in_session else 1
    hours_since_last = None if gap_since_last is None else gap_since_last / _HOUR_MS

    factors = []

    def add(name, bucket, note):
        # Only contribute when the bucket cleared the trust threshold.
        if bucket is None or bucket["games"] < MIN_GAMES:
            factors.append({"factor": name, "n": bucket["games"] if bucket else 0,
                            "delta_pts": 0.0, "contributed": False, "note": note})
            return
        delta = (bucket["wr_blended"] - overall_wr) * _READINESS_PTS
        factors.append({"factor": name, "n": bucket["games"],
                        "delta_pts": round(delta, 2), "contributed": True,
                        "note": note})

    pos_bucket = next(
        (b for b in wr_by_position if b["position"] == next_position), None)
    add("session_position", pos_bucket, f"next game is #{next_position} this session")

    if gap_since_last is not None:
        ri = _rust_index(int(gap_since_last))
        add("rust", rust[ri] if ri is not None else None,
            f"{hours_since_last:.1f}h since last game")
    else:
        add("rust", None, "no prior game")

    add("hour", wr_by_hour[now_dt.hour], f"local hour {now_dt.hour}")
    add("weekday", wr_by_weekday[now_dt.weekday()], WEEKDAY_LABELS[now_dt.weekday()])

    contributing = [f for f in factors if f["contributed"]]
    if contributing:
        adj = sum(f["delta_pts"] for f in contributing)
        score = round(max(0.0, min(100.0, 50.0 + adj)), 1)
        basis = (f"Based on {len(contributing)} of {len(factors)} context "
                 f"factors with >= {MIN_GAMES} games.")
    else:
        score = None
        basis = (f"Unknown: no context bucket has >= {MIN_GAMES} games yet, "
                 f"so there is no readiness read.")

    flags = _flags(overall_wr, factors, pos_bucket, next_position, in_session,
                   current_loss_run, loss_run_bucket)
    state = _light(_base_light(score), flags)

    if contributing:
        min_n = min(f["n"] for f in contributing)
        conf_w = shrink(min_n)
        if conf_w >= _CONF_HIGH:
            confidence = "HIGH"
        elif conf_w >= _CONF_MED:
            confidence = "MED"
        else:
            confidence = "LOW"
    else:
        confidence = "LOW"

    return {
        "score": score,
        "confidence": confidence,
        "factors": factors,
        "context": {
            "in_session": in_session,
            "current_session_games": current_session_games,
            "next_position": next_position,
            "hours_since_last": (None if hours_since_last is None
                                 else round(hours_since_last, 2)),
            "local_hour": now_dt.hour,
            "local_weekday": now_dt.weekday(),
        },
        # Y-04 keys, appended at the END so the old contract keeps its order.
        "state": state,
        "flags": flags,
        "basis": basis,
    }
