r"""Catch rewind_history.db up to the present through the official Riot Web API.

scripts/rewind_catchup.py
-------------------------
Catches rewind_history.db up to the present using the official Riot Web API
(via core/riot_api.py).

Why this exists: the original rewind.lol scraper (rewind_scraper.py) lost
the upstream feed mid-2025. FU04 (2026-05-09) approved a Personal-tier
Riot API key, so we can now pull our own match history straight from
Match-V5. This script paginates ``/lol/match/v5/matches/by-puuid/{puuid}/ids``
from the time up to which every match is known to be handled (see
window_start_ms), fetches detail + timeline for each missing match, and writes
into the existing 5-table schema (matches, participants, teams,
timeline_frames, timeline_events).

Idempotent + resumable:
  * INSERT OR IGNORE on all writes - existing rows survive.
  * Progress sentinel at ``data/rewind_catchup.state.json`` records, per
    account, where the next walk starts. Only a run that reached the end
    moves it, so an interrupted or a --limit run is finished by the next one.
  * A sentinel that is there but cannot be read ends the run with exit 5 and
    is left as it is: it holds the saved Riot ID. Repair it, or delete it and
    pass --riot-id once.
  * Token bucket from core.riot_api throttles to Personal-tier headline
    (20/s + 100/2min) with 429 cooldown.

Usage:
  $env:LOCALAPPDATA/Programs/Python/Python314/python.exe scripts\rewind_catchup.py                # full catch-up
  $env:LOCALAPPDATA/Programs/Python/Python314/python.exe scripts\rewind_catchup.py --limit 50     # ceiling on detail fetches
  $env:LOCALAPPDATA/Programs/Python/Python314/python.exe scripts\rewind_catchup.py --puuid X      # override operator PUUID
  $env:LOCALAPPDATA/Programs/Python/Python314/python.exe scripts\rewind_catchup.py --dry-run      # list IDs only, no writes
  $env:LOCALAPPDATA/Programs/Python/Python314/python.exe scripts\rewind_catchup.py --no-timeline  # skip timeline (faster)
  $env:LOCALAPPDATA/Programs/Python/Python314/python.exe scripts\rewind_catchup.py --retry-only   # drain 429-parked matches only

A Riot 429 or a failed call (no connection, a 5xx reply) is never recorded as
"no data": a match whose detail or timeline could not be fetched is parked in
the ``fetch_retry`` table and re-fetched by later runs (see drain_retry_queue).
"""

from __future__ import annotations

import argparse
import json
import logging
import sqlite3
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

# Make `core` importable when run as a script.
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import riot_api  # noqa: E402
from core.log_rotation import LFRotatingFileHandler  # noqa: E402
from core.polled_json import atomic_write_text  # noqa: E402
from scripts.rewind_scraper import (  # noqa: E402
    insert_rows,
    parse_event,
    parse_frame,
    parse_participant,
    parse_team,
)

_log = logging.getLogger("rc.scripts.rewind_catchup")

DB_PATH = ROOT / "data" / "rewind_history.db"
STATE_PATH = ROOT / "data" / "rewind_catchup.state.json"

# Resolved from __file__, never from cwd: the weekly scheduled task starts
# this script with an unspecified working directory.
LOG_PATH = ROOT / "logs" / "rewind_catchup.log"
LOG_MAX_BYTES = 1_000_000
LOG_BACKUP_COUNT = 3

REGION_REGIONAL = "americas"  # Match-V5 lives on the regional cluster

# How far back to look on first run if the DB has no rows at all.
# Cold-start should not happen (DB has 2846 rows); guardrail only.
COLD_START_DAYS = 30
COLD_START_SECS = COLD_START_DAYS * 86400

# How far before the start of a complete run the next walk begins. A game that
# is being played, or that Riot has not indexed yet, was created before the run
# but is not listed by it.
WINDOW_OVERLAP_S = 86400

# --- 429 handling ------------------------------------------------------
#
# Every Match-V5 helper returns a bare None for BOTH "Riot has no such
# resource" (404/403 - permanent) and "Riot rate-limited us" (429 - ask
# again later). Reading that None as "no data" wrote a 429 into the DB as
# has_timeline=0 for good, because nothing revisits a written match. The
# fix reads riot_api.track_outcomes().rate_limited to tell them apart,
# retries a 429 a bounded number of times in-call, and if it persists
# parks the match in the ``fetch_retry`` table, which drain_retry_queue()
# works off on later runs (bounded again, by MAX_RETRY_RUNS).
#
# Event-mode matches (ARAM Mayhem, queue 2400 / gameMode KIWI) have NO
# Match-V5 timeline: Riot answers 403/404, which is FETCH_ABSENT, so their
# has_timeline=0 stays - it is the correct, permanent answer.

FETCH_OK = "ok"
FETCH_ABSENT = "absent"
FETCH_RATE_LIMITED = "rate_limited"
FETCH_FAILED = "failed"

# Riot gave no answer about the match, so it is asked again by a later run.
RETRY_LATER = frozenset({FETCH_RATE_LIMITED, FETCH_FAILED})

# What the parsers raise on a reply that is not shaped like Match-V5. The
# reply is cached for good, so asking again would raise again: the match is
# logged and not stored, by the catch-up loop and by the retry drain alike.
MALFORMED_REPLY = (AttributeError, KeyError, TypeError, ValueError)

# core.riot_api outcomes that say nothing about the match: no reply, a 5xx or
# 401 reply, a body that is no JSON, or no key to ask with (S144-P-1396).
_NO_ANSWER_OUTCOMES = frozenset({"error", "no_key"})

# Seconds to wait before each in-call re-attempt after a 429. The bucket in
# core.riot_api already enforces the Retry-After cooldown; these waits keep
# the next attempt from spending itself inside that same cooldown.
DEFAULT_BACKOFF_S: tuple[float, ...] = (5.0, 20.0)

# How many catchup runs may see a parked match rate-limited before it is
# abandoned (logged, removed from the queue, has_timeline left at 0).
MAX_RETRY_RUNS = 5

# Queues / modes whose Match-V5 timeline legitimately does not exist. Used
# by the backfill to avoid re-queueing rows whose has_timeline=0 is correct.
EVENT_MODE_NO_TIMELINE_QUEUES = frozenset({2400})
EVENT_MODE_NO_TIMELINE_GAME_MODES = frozenset({"KIWI"})

RETRY_TABLE_SQL = """
    CREATE TABLE IF NOT EXISTS fetch_retry (
        match_id        TEXT PRIMARY KEY,
        kind            TEXT NOT NULL,     -- 'timeline' | 'match'
        reason          TEXT,
        attempts        INTEGER NOT NULL DEFAULT 0,
        enqueued_at     TEXT,
        last_attempt_at TEXT
    )
"""


# --- Run outcomes -----------------------------------------------------
#
# The weekly task runs this script under pythonw.exe with no redirection, so
# every print() below goes nowhere. Until RM-4xx the ONLY durable trace a run
# left was the state sentinel, and that sentinel only recorded a run that
# HYDRATED something: a healthy "nothing new" run and a task that never fired
# left byte-identical evidence (a 16-week-stale last_run_at under a weekly
# mtime), which is what made a live, working task get declared dead.
#
# Every terminating path now records one of these, so a reader can always
# tell "ran, nothing to do" from "did not run". The pre-existing fields
# (last_run_done / last_run_errors / newest_creation_ts_ms) are UNCHANGED and
# still written only by the hydrate path - these are additive.

RUN_NO_API_KEY = "no_api_key"
RUN_RETRY_ONLY = "retry_only"
RUN_PAGINATION_RATE_LIMITED = "pagination_rate_limited"
RUN_API_FAILURE = "api_failure"
RUN_NO_NEW_MATCHES = "no_new_matches"
RUN_HYDRATED = "hydrated"


def setup_file_logging() -> None:
    """Attach a size-bounded file handler so a pythonw run leaves a trace.

    Never raises: a read-only or missing logs/ directory must degrade the
    diagnostics, never kill the catch-up itself.
    """
    try:
        path = Path(LOG_PATH)
        path.parent.mkdir(parents=True, exist_ok=True)
        for existing in _log.handlers:
            if getattr(existing, "baseFilename", None) == str(path.resolve()):
                return
        handler = LFRotatingFileHandler(
            str(path), maxBytes=LOG_MAX_BYTES,
            backupCount=LOG_BACKUP_COUNT, encoding="utf-8")
        handler.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)s %(message)s"))
        _log.addHandler(handler)
        _log.setLevel(logging.INFO)
        # The messages here are the run's own record; a root handler
        # elsewhere in the import chain must not double-file them.
        _log.propagate = False
    except Exception as exc:  # noqa: BLE001 - diagnostics must never abort work
        print(f"  (logging unavailable: {exc})")


class PaginationApiFailure(RuntimeError):
    """A match-id page came back None for a reason that is NOT a rate limit.

    ``get_recent_matches`` returns an EMPTY LIST for a 200 carrying no ids
    (core/riot_api.py `get_recent_matches`) and a bare None only for no_key / 401 / 403 /
    404 / 5xx / transport / parse failure. So None is never a statement that
    the window is empty - it is always a failed call, and the old code's
    ``break`` collapsed the two, then exited 0 through the no-op path. An
    expired Riot key would have read green forever.
    """

    def __init__(self, collected: list[str], outcome: str):
        super().__init__(
            f"match-id pagination failed ({outcome or 'unknown'}) after "
            f"{len(collected)} new id(s)")
        self.collected = collected
        self.outcome = outcome or "unknown"


class PaginationRateLimited(RuntimeError):
    """A match-id page stayed rate-limited after the bounded retries.

    Raised instead of treating the page as the end of the window: ids come
    newest-first, so hydrating what was collected would advance the DB's
    newest ``game_creation_ts`` past the older, never-listed matches, and
    the next run (which starts its window there) would never see them.
    """

    def __init__(self, collected: list[str]):
        super().__init__(f"match-id pagination rate-limited after "
                         f"{len(collected)} new id(s)")
        self.collected = collected


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def fetch_with_rate_limit_retry(
    call,
    *,
    backoff_s: tuple[float, ...] = DEFAULT_BACKOFF_S,
    sleep=time.sleep,
    outcomes_out: list[str] | None = None,
):
    """Run ``call()`` (a Riot helper returning data-or-None) with 429 retry.

    Returns ``(result, status)``; status is FETCH_OK, FETCH_ABSENT (Riot
    answered 404 or 403 - permanent), FETCH_RATE_LIMITED (still throttled after
    ``len(backoff_s) + 1`` attempts) or FETCH_FAILED (the call got no answer).

    ``outcomes_out``, when given, is extended with the raw ``track_outcomes``
    labels of the final attempt (``forbidden`` / ``error`` / ``not_found`` /
    ``no_key`` / ...). FETCH_ABSENT deliberately stays one status - callers
    that only need data-or-not are unaffected - but a caller that must tell a
    404 from a dead key can now read WHY. The 2-tuple return is unchanged so
    the other call sites need no edit.
    """
    attempts = len(backoff_s) + 1
    for i in range(attempts):
        with riot_api.track_outcomes() as scope:
            result = call()
        if outcomes_out is not None:
            outcomes_out.clear()
            outcomes_out.extend(scope.outcomes)
        if result is not None:
            return result, FETCH_OK
        if not scope.rate_limited:
            failed = scope.last in _NO_ANSWER_OUTCOMES
            return None, FETCH_FAILED if failed else FETCH_ABSENT
        if i < attempts - 1:
            sleep(backoff_s[i])
    return None, FETCH_RATE_LIMITED


def ensure_retry_table(conn: sqlite3.Connection) -> None:
    conn.execute(RETRY_TABLE_SQL)


def enqueue_retry(
    conn: sqlite3.Connection, match_id: str, kind: str, reason: str,
) -> None:
    """Park ``match_id`` for a later re-fetch. Idempotent (keeps an existing
    entry and its attempt count). Caller commits."""
    if kind not in ("timeline", "match"):
        raise ValueError(f"unknown retry kind: {kind!r}")
    ensure_retry_table(conn)
    conn.execute(
        "INSERT OR IGNORE INTO fetch_retry "
        "(match_id, kind, reason, attempts, enqueued_at) VALUES (?,?,?,0,?)",
        (match_id, kind, reason, _now_iso()),
    )


# --- DB helpers -------------------------------------------------------

def open_db() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH))
    # RM-413 (RM-233 shape): read the adopted mode; warn, never raise - a
    # hard failure here would turn a degraded DB into a dead batch job.
    jm_row = conn.execute("PRAGMA journal_mode=WAL").fetchone()
    journal_mode = str(jm_row[0]).lower() if jm_row else "unknown"
    if journal_mode != "wal":
        _log.warning(
            "rewind_catchup journal_mode fell back to %r (wanted wal): %s - "
            "concurrent readers WILL block writers on this database",
            journal_mode, DB_PATH)
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def open_db_readonly(db_path: Path | None = None) -> sqlite3.Connection:
    """Read-only connection (URI mode=ro) for --dry-run paths: no PRAGMA
    writes, no table creation, no journal-mode change."""
    path = Path(db_path or DB_PATH)
    return sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)


def pending_retry_counts(db_path: Path | None = None) -> dict[str, int]:
    """Read-only tally of the fetch_retry queue by kind; a missing DB or a
    missing table is an empty queue, never a reason to create one."""
    path = Path(db_path or DB_PATH)
    if not path.exists():
        return {}
    conn = open_db_readonly(path)
    try:
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                        "AND name='fetch_retry'").fetchone() is None:
            return {}
        return dict(conn.execute(
            "SELECT kind, COUNT(*) FROM fetch_retry GROUP BY kind").fetchall())
    finally:
        conn.close()


def existing_match_ids(conn: sqlite3.Connection) -> set[str]:
    return {row[0] for row in conn.execute("SELECT match_id FROM matches")}


def newest_creation_ts(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT MAX(game_creation_ts) FROM matches").fetchone()
    return int(row[0] or 0)


def window_start_ms(state: dict, puuid: str, newest_ms: int) -> int:
    """Return the time from which this account's matches are listed again.

    The newest row is not that time: the live writer adds the last game even
    when an earlier one was missed, and the walk writes newest first, so a run
    that ends early leaves older matches behind it (S144-P-1395). The state
    keeps the time up to which a complete run handled every match. A state
    from before that has the newest row of the last run that stored something.
    """
    marks = state.get("listed_through_ms")
    mark = marks.get(puuid) if isinstance(marks, dict) else None
    if mark is None:
        mark = state.get("newest_creation_ts_ms")
    if type(mark) is not int or mark <= 0:  # a bool is an int too
        return newest_ms
    return min(mark, newest_ms)


def set_window_mark(state: dict, puuid: str, mark_ms: int) -> None:
    """Record that every match of this account before ``mark_ms`` is handled."""
    marks = state.get("listed_through_ms")
    if not isinstance(marks, dict):
        marks = state["listed_through_ms"] = {}
    marks[puuid] = mark_ms


def operator_puuid_from_db(conn: sqlite3.Connection) -> str:
    """Pick the PUUID with the most rows in participants - the player the DB tracks.

    May be a STALE PUUID (Riot rotates PUUIDs on certain account events).
    Use ``resolve_current_puuid`` to refresh via Account-V1 before hitting
    Match-V5 endpoints.
    """
    row = conn.execute("""
        SELECT puuid FROM participants
        WHERE puuid IS NOT NULL AND puuid != ''
        GROUP BY puuid
        ORDER BY COUNT(*) DESC
        LIMIT 1
    """).fetchone()
    if not row or not row[0]:
        raise SystemExit(
            "rewind_history.db has no participants - cannot infer operator PUUID. "
            "Pass --puuid or --riot-id explicitly."
        )
    return row[0]


def operator_riot_id_from_db(conn: sqlite3.Connection) -> tuple[str, str] | None:
    """Try to pull the operator's Riot ID (gameName, tagLine) from the participants
    table by looking at the dominant PUUID's most-recent row. Returns None if
    the riot_id columns are blank for every row.
    """
    stale = operator_puuid_from_db(conn)
    row = conn.execute("""
        SELECT riot_id_game_name, riot_id_tagline
        FROM participants
        WHERE puuid = ? AND riot_id_game_name != ''
        ORDER BY id DESC LIMIT 1
    """, (stale,)).fetchone()
    if not row:
        return None
    name, tag = row
    if not name or not tag:
        return None
    return name, tag


def resolve_current_puuid(
    conn: sqlite3.Connection,
    *,
    explicit_puuid: str = "",
    explicit_riot_id: str = "",
    state_riot_id: str = "",
) -> str:
    """Resolve the operator's CURRENT PUUID for Match-V5 calls.

    Priority order:
      1) ``--puuid`` flag value.
      2) ``--riot-id NAME#TAG`` looked up via Account-V1.
      3) The Riot ID persisted in the state sentinel (set by a prior
         ``--riot-id`` run) via Account-V1 - an authoritative, sticky
         override that BEATS the DB-majority fallback.
      4) DB-derived Riot ID looked up via Account-V1 (and cross-checks the
         stale DB PUUID; if it differs, prints a warning).
      5) Stale DB PUUID as last-resort (likely fails on Match-V5; surfaced
         so the user knows what happened).

    Step 3 fixes the 2026-06-08 staleness (REPLAY1): when the operator
    switched Riot IDs, the DB stayed dominated by the OLD account's rows, so
    step 4 kept re-resolving the old account and the live writer never
    ingested the new one. A persisted current Riot ID breaks that
    self-reinforcing loop - the new account has zero DB rows yet, so it can
    only be discovered from an explicit/persisted identity, never the
    majority.
    """
    if explicit_puuid:
        return explicit_puuid

    if explicit_riot_id:
        if "#" not in explicit_riot_id:
            raise SystemExit(f"--riot-id must be NAME#TAG, got: {explicit_riot_id!r}")
        name, tag = explicit_riot_id.split("#", 1)
        acct = riot_api.get_account_by_riot_id(name, tag)
        if acct is None or not acct.get("puuid"):
            raise SystemExit(f"Account-V1 lookup failed for {explicit_riot_id!r}")
        return acct["puuid"]

    if state_riot_id and "#" in state_riot_id:
        name, tag = state_riot_id.split("#", 1)
        acct = riot_api.get_account_by_riot_id(name, tag)
        if acct is not None and acct.get("puuid"):
            print(f"Resolved PUUID from persisted Riot ID {state_riot_id} "
                  f"via Account-V1 (sticky current account)")
            return acct["puuid"]
        print(f"  Persisted Riot ID {state_riot_id} failed Account-V1; "
              f"falling back to DB-derived account")

    riot_id = operator_riot_id_from_db(conn)
    if riot_id is not None:
        name, tag = riot_id
        print(f"Resolving current PUUID for {name}#{tag} via Account-V1...")
        acct = riot_api.get_account_by_riot_id(name, tag)
        if acct is None or not acct.get("puuid"):
            stale = operator_puuid_from_db(conn)
            print(f"  Account-V1 lookup failed; falling back to DB PUUID {stale[:24]}...")
            return stale
        fresh = acct["puuid"]
        stale = operator_puuid_from_db(conn)
        if fresh != stale:
            print(f"  PUUID rotated: DB has {stale[:24]}..., current is {fresh[:24]}...")
        return fresh

    stale = operator_puuid_from_db(conn)
    print(f"  No Riot ID in DB - using stale DB PUUID {stale[:24]}... (may fail)")
    return stale


# --- State sentinel ---------------------------------------------------

class StateUnreadableError(Exception):
    """The state file is there but cannot be read, so it must not be rewritten."""


def load_state() -> dict:
    """Return the saved state; only an absent file reads as empty.

    The file holds the operator's saved Riot ID. Read as empty, it would be
    rewritten without that ID, and the walk would go to whichever account
    fills most of the DB (S144-P-1332).

    Raises:
        StateUnreadableError: the file is there but is not a readable object.

    """
    path = Path(STATE_PATH)
    try:
        data = json.loads(path.read_bytes().decode("utf-8-sig"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, RecursionError) as exc:
        msg = f"{path.name} cannot be read ({type(exc).__name__}); repair or delete it"
        raise StateUnreadableError(msg) from exc
    if not isinstance(data, dict):
        msg = f"{path.name} is not a JSON object; repair or delete it"
        raise StateUnreadableError(msg)
    return data


def save_state(state: dict) -> None:
    # core/ops_panels.py re-reads this file on every dashboard poll, so the
    # write goes through the shared writer: per-writer scratch, LF bytes and a
    # bounded WinError 5 retry (tests/test_rewind_catchup_state_writer_atomic_rm258.py).
    atomic_write_text(Path(STATE_PATH), json.dumps(state, indent=2))


def record_run(
    state: dict,
    outcome: str,
    rc_code: int,
    *,
    dry_run: bool = False,
    error: str = "",
) -> None:
    """Stamp the run fields and persist, atomically. Called on EVERY
    terminating path, so a reader can distinguish "ran, nothing to do" from
    "did not run at all".

    ``--dry-run`` is a no-op here by contract: that flag promises no writes.

    Only adds fields. ``last_run_done`` / ``last_run_errors`` /
    ``newest_creation_ts_ms`` keep exactly the meaning they have today and
    are still set only where they were before, so anything already reading
    them is unaffected.
    """
    if dry_run:
        return
    state["last_run_at"] = _now_iso()
    state["last_run_outcome"] = outcome
    state["last_run_rc"] = int(rc_code)
    if error:
        state["last_run_error"] = error
    else:
        state.pop("last_run_error", None)
    try:
        save_state(state)
    except OSError as exc:
        # The run itself already happened; losing the receipt must not turn
        # a successful catch-up into a failed one.
        _log.error("could not persist run state: %s", exc)
        print(f"  (state sentinel write failed: {exc})")
    _log.info("run finished: outcome=%s rc=%s%s",
              outcome, rc_code, f" error={error}" if error else "")


# --- Riot API -> DB writer ---------------------------------------------

def write_match(
    conn: sqlite3.Connection,
    match_id: str,
    detail: dict,
    timeline: dict | None,
) -> None:
    info = detail.get("info", {}) or {}
    participants = info.get("participants", []) or []

    # Tracked player resolution: match against the current operator PUUID
    # first; if not found, fall back to the legacy stale PUUID stored on
    # earlier rows (kept in state["stale_puuid"]) so cross-Match-V5/rewind
    # rows stay consistent. An unreadable state costs only the tracked_*
    # columns: dropping the match would lose it, because a later one moves
    # the catch-up window past it.
    try:
        state = load_state()
    except StateUnreadableError as exc:
        _log.warning("%s written without its tracked player: %s", match_id, exc)
        state = {}
    candidates = {
        (state.get("puuid") or "").lower(),
        (state.get("stale_puuid") or "").lower(),
    }
    candidates.discard("")
    tracked = None
    for p in participants:
        ppuuid = (p.get("puuid", "") or "").lower()
        if ppuuid in candidates:
            tracked = p
            break

    # Patch field: cdragon uses "16.9.1" style; Match-V5 gives "16.9.501"
    # (game_version). Normalize to "MAJOR.MINOR" so cross-source joins work.
    game_version = info.get("gameVersion", "") or ""
    parts = game_version.split(".")
    patch = f"{parts[0]}.{parts[1]}" if len(parts) >= 2 else game_version

    cur = conn.execute("""
        INSERT OR IGNORE INTO matches
        (match_id, platform, queue_id, game_mode, game_type, map_id,
         game_version, patch, game_duration_s, game_creation_ts,
         game_end_ts, end_of_game_result, tournament_code,
         tracked_champion_id, tracked_champion_name, tracked_team_id,
         tracked_win, tracked_kills, tracked_deaths, tracked_assists,
         tracked_kp, tracked_lane, tracked_side, tracked_ff,
         tracked_ttmga_t, has_stats, has_timeline, fetched_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
    """, (
        match_id,
        info.get("platformId", ""),
        info.get("queueId", 0),
        info.get("gameMode", ""),
        info.get("gameType", ""),
        info.get("mapId", 0),
        game_version,
        patch,
        info.get("gameDuration", 0),
        info.get("gameCreation", 0),
        info.get("gameEndTimestamp", 0),
        info.get("endOfGameResult", ""),
        info.get("tournamentCode", ""),
        tracked.get("championId", 0) if tracked else 0,
        tracked.get("championName", "") if tracked else "",
        tracked.get("teamId", 0) if tracked else 0,
        int(bool(tracked.get("win", False))) if tracked else 0,
        tracked.get("kills", 0) if tracked else 0,
        tracked.get("deaths", 0) if tracked else 0,
        tracked.get("assists", 0) if tracked else 0,
        0,  # tracked_kp - derived in the legacy DB from the history list;
            # not directly in Match-V5. Leave 0; the new column is a
            # convenience cache, not a source of truth.
        0,  # tracked_lane - same; legacy enum, not in V5 detail directly
        "100" if (tracked and tracked.get("teamId", 0) == 100)
              else ("200" if tracked else ""),
        "",  # tracked_ff
        "",  # tracked_ttmga_t
        1,   # has_stats - by definition true here, we just fetched detail
        1 if timeline else 0,
        time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    ))

    if cur.rowcount == 0:
        # The match row already existed. The child tables have no natural
        # unique key, so inserting again APPENDS a full copy - which is how
        # three matches reached 11-12 copies (concurrent live-writer Timers
        # all passing the pre-lock presence probe). Only attach a timeline
        # the existing row lacks; never re-insert participants / teams.
        if timeline:
            row = conn.execute(
                "SELECT has_timeline FROM matches WHERE match_id = ?",
                (match_id,)).fetchone()
            if row is not None and not row[0]:
                apply_timeline(conn, match_id, timeline)
        return

    part_rows = [parse_participant(p, match_id) for p in participants]
    insert_rows(conn, "participants", part_rows)
    team_rows = [parse_team(t, match_id) for t in (info.get("teams") or [])]
    insert_rows(conn, "teams", team_rows)

    if timeline:
        _insert_timeline_rows(conn, match_id, timeline)


def _insert_timeline_rows(
    conn: sqlite3.Connection, match_id: str, timeline: dict,
) -> None:
    tl_info = timeline.get("info", {}) or {}
    frames = tl_info.get("frames", []) or []
    frame_rows: list[dict] = []
    event_rows: list[dict] = []
    for frame in frames:
        frame_rows.extend(parse_frame(frame, match_id))
        for ev in (frame.get("events") or []):
            event_rows.append(parse_event(ev, match_id))
    insert_rows(conn, "timeline_frames", frame_rows)
    insert_rows(conn, "timeline_events", event_rows)
    # RM-607: Match-V5 rows win - drop any live-tape item rows this match now
    # supersedes, so readers that do not filter on `source` never double count.
    # A no-op (never ALTERs) while the `source` column is absent; a purge
    # failure must never cost the Match-V5 write.
    try:
        from core import live_item_tape_store as _tape_store
        _tape_store.purge_superseded_tape_rows(conn, match_id)
    except Exception as exc:  # noqa: BLE001
        _log.warning("rewind_catchup: tape purge skipped for %s: %s",
                     match_id, exc)


def apply_timeline(
    conn: sqlite3.Connection, match_id: str, timeline: dict,
) -> None:
    """Attach a late-fetched timeline to an already-written match.

    REPLACES any frame/event rows for the match (the two tables have no
    natural unique key, so INSERT OR IGNORE would append a second copy) and
    flips has_timeline to 1. Only call with a timeline actually in hand - a
    failed fetch must never delete what is there. Caller commits.
    """
    conn.execute("DELETE FROM timeline_frames WHERE match_id = ?", (match_id,))
    conn.execute("DELETE FROM timeline_events WHERE match_id = ?", (match_id,))
    _insert_timeline_rows(conn, match_id, timeline)
    conn.execute("UPDATE matches SET has_timeline = 1 WHERE match_id = ?",
                 (match_id,))


def record_hydrated(
    conn: sqlite3.Connection,
    match_id: str,
    detail: dict,
    timeline: dict | None,
    timeline_status: str,
) -> None:
    """write_match, plus parking the match for a timeline re-fetch when the
    timeline was rate-limited or its call failed (instead of leaving
    has_timeline=0 as if Riot had said "no timeline"). Caller commits, so both
    land in one txn."""
    write_match(conn, match_id, detail, timeline)
    if timeline is None and timeline_status in RETRY_LATER:
        enqueue_retry(conn, match_id, "timeline", f"timeline {timeline_status}")


def _refetch_parked(
    conn: sqlite3.Connection,
    match_id: str,
    kind: str,
    *,
    backoff_s: tuple[float, ...],
    sleep: Callable[[float], object],
) -> str:
    """Ask Riot again for one parked entry and write what came back.

    Returns "recovered", "permanent" (Riot answered 404 / 403), "owed" (the
    match landed but its timeline is still owed), "no_answer" (still 429, or
    the call failed) or "malformed": the parsers could not read the reply, so
    this entry's writes are rolled back. Its reply is cached for good, so a
    later run would raise on it again (S144-P-1398). The caller commits.
    """
    def fetch(get: Callable[..., dict | None]) -> tuple[dict | None, str]:
        return fetch_with_rate_limit_retry(
            lambda: get(match_id, region=REGION_REGIONAL),
            backoff_s=backoff_s, sleep=sleep)

    if kind == "match":
        detail, d_status = fetch(riot_api.get_match)
        if d_status != FETCH_OK:
            return "permanent" if d_status == FETCH_ABSENT else "no_answer"
        timeline, t_status = fetch(riot_api.get_match_timeline)
        store, args = write_match, (conn, match_id, detail, timeline)
    else:
        timeline, t_status = fetch(riot_api.get_match_timeline)
        if t_status != FETCH_OK:
            return "permanent" if t_status == FETCH_ABSENT else "no_answer"
        store, args = apply_timeline, (conn, match_id, timeline)
    try:
        store(*args)
    except MALFORMED_REPLY as exc:
        conn.rollback()
        _log.warning("rewind_catchup: %s has a malformed reply; it leaves the "
                     "retry queue and is not stored: %r", match_id, exc)
        return "malformed"
    return "owed" if t_status in RETRY_LATER else "recovered"


def drain_retry_queue(
    conn: sqlite3.Connection,
    *,
    max_runs: int = MAX_RETRY_RUNS,
    limit: int = 0,
    backoff_s: tuple[float, ...] = DEFAULT_BACKOFF_S,
    sleep=time.sleep,
) -> dict[str, int]:
    """Re-fetch every parked match. Commits per match.

    Per entry: success -> write / attach timeline, dequeue ("recovered");
    404/403 -> dequeue, has_timeline stays 0 ("permanent" - the event-mode
    case); still 429, or the call failed -> attempts += 1 and stop draining
    this run, because the next call would go the same way ("deferred"), or
    dequeue once attempts reaches ``max_runs`` ("abandoned"); a reply the
    parsers cannot read -> its writes are rolled back, dequeue and go on
    ("malformed", S144-P-1398). The entries with the fewest attempts go first,
    so one bad match cannot hold up the rest.
    """
    ensure_retry_table(conn)
    conn.commit()
    counts = {"recovered": 0, "permanent": 0, "deferred": 0, "abandoned": 0,
              "malformed": 0}
    sql = ("SELECT match_id, kind, attempts FROM fetch_retry "
           "ORDER BY attempts, enqueued_at, match_id")
    if limit:
        sql += f" LIMIT {int(limit)}"
    rows = conn.execute(sql).fetchall()
    for match_id, raw_kind, attempts in rows:
        kind = raw_kind
        if kind == "timeline" and conn.execute(
                "SELECT 1 FROM matches WHERE match_id = ?", (match_id,)
        ).fetchone() is None:
            kind = "match"

        outcome = _refetch_parked(conn, match_id, kind,
                                  backoff_s=backoff_s, sleep=sleep)
        if outcome == "owed":
            # Detail landed; only the timeline is still owed.
            conn.execute(
                "UPDATE fetch_retry SET kind='timeline', "
                "attempts=attempts+1, last_attempt_at=? WHERE match_id=?",
                (_now_iso(), match_id))
            conn.commit()
            counts["deferred"] += 1
            break
        if outcome == "no_answer":
            if attempts + 1 >= max_runs:
                conn.execute("DELETE FROM fetch_retry WHERE match_id=?", (match_id,))
                _log.warning("rewind_catchup: %s still not fetched after %d runs; "
                             "abandoned (has_timeline stays 0)", match_id, attempts + 1)
                counts["abandoned"] += 1
            else:
                conn.execute(
                    "UPDATE fetch_retry SET attempts=attempts+1, last_attempt_at=? "
                    "WHERE match_id=?", (_now_iso(), match_id))
                counts["deferred"] += 1
            conn.commit()
            break

        conn.execute("DELETE FROM fetch_retry WHERE match_id=?", (match_id,))
        conn.commit()
        counts[outcome] += 1
    return counts


# --- Catch-up loop ----------------------------------------------------

def collect_new_match_ids(
    puuid: str,
    start_time_unix_s: int,
    existing: set[str],
    *,
    page_size: int = 100,
    max_pages: int = 100,
    limit: int = 0,
    backoff_s: tuple[float, ...] = DEFAULT_BACKOFF_S,
    sleep=time.sleep,
    cut_out: list[str] | None = None,
) -> list[str]:
    """Walk Match-V5 pages forward from start_time_unix_s until we see an
    empty page or hit max_pages. Returns NEW match ids only.

    ``cut_out``, when given, gets the name of the cap that ended the walk
    (``limit`` / ``max_pages``); it stays empty when the window was walked to
    its end.

    Raises PaginationRateLimited when a page stays rate-limited after the
    bounded retries - see that class for why this must not end the window.
    """
    new_ids: list[str] = []
    outcomes: list[str] = []
    for page in range(max_pages):
        start = page * page_size
        ids, status = fetch_with_rate_limit_retry(
            lambda s=start: riot_api.get_recent_matches(
                puuid,
                count=page_size,
                region=REGION_REGIONAL,
                start=s,
                start_time_unix_s=start_time_unix_s,
            ),
            backoff_s=backoff_s, sleep=sleep, outcomes_out=outcomes,
        )
        if status == FETCH_RATE_LIMITED:
            print(f"    page {page}: still rate-limited after retries - "
                  f"aborting so the window does not skip older matches")
            _log.warning("pagination rate-limited at page %d", page)
            raise PaginationRateLimited(new_ids)
        if ids is None:
            # NOT an empty window - see PaginationApiFailure. An empty window
            # is an empty LIST and lands on the `not ids` branch below.
            outcome = outcomes[-1] if outcomes else ""
            print(f"    page {page}: API call FAILED ({outcome or 'unknown'}) "
                  f"- this is not an empty window")
            _log.error("pagination failed at page %d: outcome=%s",
                       page, outcome or "unknown")
            raise PaginationApiFailure(new_ids, outcome)
        if not ids:
            print(f"    page {page}: empty - end of window")
            break
        page_new = [m for m in ids if m not in existing]
        new_ids.extend(page_new)
        print(f"    page {page}: {len(ids)} ids, {len(page_new)} new "
              f"(total new={len(new_ids)})")
        if limit and len(new_ids) >= limit:
            new_ids = new_ids[:limit]
            print(f"    --limit {limit} reached, stopping pagination")
            if cut_out is not None:
                cut_out.append("limit")
            break
        if len(ids) < page_size:
            # Riot returns fewer than page_size on the last page.
            break
    else:
        if cut_out is not None:
            cut_out.append("max_pages")
    return new_ids


def hydrate_match(
    match_id: str,
    fetch_timeline: bool,
    *,
    backoff_s: tuple[float, ...] = DEFAULT_BACKOFF_S,
    sleep=time.sleep,
) -> tuple[dict | None, dict | None, str, str]:
    """Fetch detail (+ timeline). Returns ``(detail, timeline, detail_status,
    timeline_status)``; a skipped timeline (``fetch_timeline=False`` or no
    detail) reports FETCH_ABSENT, which never enqueues a retry."""
    detail, d_status = fetch_with_rate_limit_retry(
        lambda: riot_api.get_match(match_id, region=REGION_REGIONAL),
        backoff_s=backoff_s, sleep=sleep)
    timeline, t_status = None, FETCH_ABSENT
    if detail is not None and fetch_timeline:
        timeline, t_status = fetch_with_rate_limit_retry(
            lambda: riot_api.get_match_timeline(match_id, region=REGION_REGIONAL),
            backoff_s=backoff_s, sleep=sleep)
    return detail, timeline, d_status, t_status


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.strip())
    parser.add_argument("--limit", type=int, default=0,
                        help="Cap number of NEW matches hydrated this run (0 = unlimited)")
    parser.add_argument("--puuid", default="",
                        help="Override operator PUUID (default: inferred from DB)")
    parser.add_argument("--riot-id", default="",
                        help="Resolve PUUID from Riot ID (format: NAME#TAG)")
    parser.add_argument("--dry-run", action="store_true",
                        help="List the match ids that would be fetched; no writes")
    parser.add_argument("--no-timeline", action="store_true",
                        help="Skip the timeline fetch for each match")
    parser.add_argument("--max-pages", type=int, default=100,
                        help="Cap on Riot pagination depth (each page = 100 ids)")
    parser.add_argument("--retry-only", action="store_true",
                        help="Only drain the fetch_retry queue (429-parked "
                             "matches); skip the new-match walk")
    args = parser.parse_args(argv)

    setup_file_logging()
    _log.info("run start: argv=%s", argv if argv is not None else sys.argv[1:])

    if args.retry_only and args.dry_run:
        # Needs no API key and must not touch the DB (read-only open; a
        # missing fetch_retry table reads as an empty queue).
        print(f"fetch_retry pending: {pending_retry_counts(DB_PATH)}")
        return 0

    try:
        state = load_state()
    except StateUnreadableError as exc:
        # No receipt: it would replace the file this run must leave alone.
        print(f"ERROR: {exc}. No account was chosen and nothing was fetched.")
        _log.error("run refused: %s", exc)
        return 5

    if not riot_api.is_configured():
        print("ERROR: Riot API key not configured. "
              "Place RGAPI-... in 'API-Key-Riot.txt' at project root.")
        _log.error("Riot API key not configured")
        # is_configured() only checks the key file's SHAPE, never its
        # liveness (core/riot_api.py `is_configured`), so a dead-but-well-formed
        # key sails past here and is caught by PaginationApiFailure instead.
        record_run(state, RUN_NO_API_KEY, 2, dry_run=args.dry_run)
        return 2

    # --dry-run never writes: DB opened read-only, state sentinel not saved.
    conn = open_db_readonly() if args.dry_run else open_db()
    puuid = resolve_current_puuid(
        conn,
        explicit_puuid=args.puuid,
        explicit_riot_id=args.riot_id,
        state_riot_id=str(state.get("riot_id") or ""),
    )
    print(f"Operator PUUID: {puuid[:24]}...")

    state["puuid"] = puuid
    # Persist the explicit current account so it sticks across runs + keeps
    # the live-writer path anchored to the right account even while the DB
    # majority still lags a freshly-switched Riot ID (REPLAY1 fix).
    if args.riot_id and "#" in args.riot_id:
        state["riot_id"] = args.riot_id
    try:
        legacy = operator_puuid_from_db(conn)
        if legacy and legacy != puuid:
            state["stale_puuid"] = legacy
    except SystemExit:
        pass
    if not args.dry_run:
        save_state(state)

    if args.retry_only:
        drain_rc = _drain_and_report(conn)
        record_run(state, RUN_RETRY_ONLY, drain_rc, dry_run=args.dry_run)
        return drain_rc

    newest_ms = newest_creation_ts(conn)
    if newest_ms <= 0:
        start_ms = (int(time.time()) - COLD_START_SECS) * 1000
        print(f"Cold start (empty DB): starting {COLD_START_DAYS} days back")
    else:
        start_ms = window_start_ms(state, puuid, newest_ms)
        print(f"Listing matches from: {time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(start_ms // 1000))} UTC")
    start_unix_s = start_ms // 1000

    # Saved before the first write: a run that ends early must leave the window
    # where it was, whatever rows it added. A complete run moves it.
    set_window_mark(state, puuid, start_ms)
    if not args.dry_run:
        save_state(state)
    complete_mark_ms = (int(time.time()) - WINDOW_OVERLAP_S) * 1000

    existing = existing_match_ids(conn)
    print(f"Already in DB: {len(existing):,} matches")

    print("\nFetching new match ids...")
    cut: list[str] = []
    try:
        new_ids = collect_new_match_ids(
            puuid, start_unix_s, existing,
            max_pages=args.max_pages, limit=args.limit,
            # Read at CALL time, not bound as a def-time default, so the
            # backoff stays overridable.
            backoff_s=DEFAULT_BACKOFF_S, sleep=time.sleep, cut_out=cut,
        )
    except PaginationRateLimited as exc:
        print(f"Riot rate-limited the match-id walk ({exc}); nothing hydrated "
              f"so the next run's window still covers every unlisted match.")
        conn.close()
        record_run(state, RUN_PAGINATION_RATE_LIMITED, 3,
                   dry_run=args.dry_run)
        return 3
    except PaginationApiFailure as exc:
        print(f"Riot API FAILURE during the match-id walk ({exc}). This is "
              f"NOT 'up to date' - treat it as a dead key / dead route until "
              f"a later run pages cleanly.")
        conn.close()
        record_run(state, RUN_API_FAILURE, 4, dry_run=args.dry_run,
                   error=exc.outcome)
        return 4
    if not new_ids:
        print("No new matches.  DB is up to date.")
        if args.dry_run:
            conn.close()
            return 0
        if not cut:
            set_window_mark(state, puuid, complete_mark_ms)
        drain_rc = _drain_and_report(conn)
        record_run(state, RUN_NO_NEW_MATCHES, drain_rc, dry_run=args.dry_run)
        return drain_rc

    print(f"\n{len(new_ids)} match(es) to hydrate")
    if args.dry_run:
        for mid in new_ids[:20]:
            print(f"  {mid}")
        if len(new_ids) > 20:
            print(f"  ... and {len(new_ids) - 20} more")
        conn.close()
        return 0

    done = errs = 0
    complete = not cut
    t0 = time.time()
    for i, mid in enumerate(new_ids, 1):
        detail, timeline, d_status, t_status = hydrate_match(
            mid, not args.no_timeline)
        if detail is None:
            errs += 1
            if d_status in RETRY_LATER:
                # Park it: a complete run moves the window past it, so only
                # the retry queue can bring it back.
                enqueue_retry(conn, mid, "match", f"detail {d_status}")
                conn.commit()
                print(f"  [{i}/{len(new_ids)}] {mid}: detail {d_status} "
                      f"- parked in fetch_retry")
            else:
                print(f"  [{i}/{len(new_ids)}] {mid}: Riot has no detail")
            continue
        try:
            record_hydrated(conn, mid, detail, timeline, t_status)
            conn.commit()
            if t_status in RETRY_LATER:
                print(f"  [{i}/{len(new_ids)}] {mid}: timeline {t_status} "
                      f"- parked in fetch_retry")
            done += 1
            if done % 5 == 0 or done == 1:
                elapsed = time.time() - t0
                rate = done / max(elapsed, 1)
                eta = (len(new_ids) - done) / max(rate, 1e-6)
                print(f"  [{i}/{len(new_ids)}] {mid} hydrated "
                      f"(rate={rate:.2f}/s, ETA={int(eta // 60)}m)")
        except sqlite3.Error as e:
            errs += 1
            complete = False  # listed again by the next run
            print(f"  [{i}/{len(new_ids)}] {mid}: write failed: {e}")
            conn.rollback()
        except MALFORMED_REPLY as e:
            # The reply is cached for good, so a later run would raise on it
            # again, before it got to the older matches.
            errs += 1
            _log.warning("%s has a malformed reply and is not stored: %r", mid, e)
            print(f"  [{i}/{len(new_ids)}] {mid}: malformed reply: {e!r}")
            conn.rollback()

    # State checkpoint with the new max ts.
    new_newest = newest_creation_ts(conn)
    state["last_run_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    state["last_run_done"] = done
    state["last_run_errors"] = errs
    state["newest_creation_ts_ms"] = new_newest
    if complete:
        set_window_mark(state, puuid, complete_mark_ms)
    save_state(state)

    bucket = riot_api.bucket_snapshot()
    _log.info("hydrated=%d errors=%d newest_creation_ts_ms=%s",
              done, errs, new_newest)
    print(
        f"\n=== Done in {(time.time() - t0)/60:.1f} min ===\n"
        f"  hydrated:        {done}\n"
        f"  errors:          {errs}\n"
        f"  newest in DB:    {time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime((new_newest or 0)//1000))} UTC\n"
        f"  riot bucket:     {bucket}"
    )
    drain_rc = _drain_and_report(conn)
    final_rc = 0 if errs == 0 and drain_rc == 0 else 1
    # Re-stamp after the drain so last_run_rc matches what the caller sees.
    # The checkpoint save_state above still stands on its own if the drain
    # dies, which is why both writes exist.
    record_run(state, RUN_HYDRATED, final_rc, dry_run=args.dry_run,
               error="hydrate_errors" if errs else "")
    return final_rc


def _drain_and_report(conn: sqlite3.Connection) -> int:
    """Drain the 429 retry queue, print the tally, close ``conn``.

    Returns 1 when the drain failed or dropped a malformed reply (reported in
    the run that drops it, as the catch-up loop does), else 0.
    """
    try:
        counts = drain_retry_queue(conn)
    except sqlite3.Error as e:
        conn.rollback()
        conn.close()
        print(f"fetch_retry drain failed: {e}")
        return 1
    pending = conn.execute("SELECT COUNT(*) FROM fetch_retry").fetchone()[0]
    conn.close()
    print(f"fetch_retry drain: {counts}  (still pending: {pending})")
    return 1 if counts.get("malformed") else 0


if __name__ == "__main__":
    sys.exit(main())
