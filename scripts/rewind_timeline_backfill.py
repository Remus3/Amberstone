"""Re-fetch timelines for rewind_history.db rows a Riot 429 left at has_timeline=0.

scripts/rewind_timeline_backfill.py
-----------------------------------
One-shot recovery for rewind_history.db rows that a Riot 429 may have
written as a PERMANENT has_timeline=0.

Before the 2026-09-20 fix, lib/rewind_live_writer.py and
scripts/rewind_catchup.py read the None a rate-limited timeline fetch
returns as "this match has no timeline" and wrote has_timeline=0, which no
later run ever revisits. The fix parks such matches in the ``fetch_retry``
table; this script puts the ALREADY-WRITTEN suspects into that same queue so
the existing catchup drain (``rewind_catchup.py --retry-only``) re-fetches
them. It never flips has_timeline itself and never deletes timeline rows -
only a successful re-fetch does that, and a 404/403 on re-fetch leaves the
row exactly as it is.

Which rows are suspects. The logs from the write dates are gone, so a 429
cannot be proven per row; instead the script excludes every row whose
has_timeline=0 is known to be CORRECT or cannot be judged:

  * event-mode matches (queue 2400 / gameMode KIWI - ARAM Mayhem): Match-V5
    has no timeline for them, permanently (CLAUDE.md Settled);
  * rows with no queue id at all (the .rofl sidecar backfill inserts them;
    the replay tool cannot tell ARAM 450 from Mayhem 2400, so they may well
    be event-mode);
  * rows with has_stats=0 (never fetched from Match-V5 at all);
  * rows already queued.

Everything else with has_timeline=0 is a normal Match-V5 queue that DOES
carry a timeline, so a 0 there is a 429 casualty or some other transient -
either way, worth one bounded re-fetch.

Usage (from the repo root):
  python scripts/rewind_timeline_backfill.py --dry-run   # read-only report
  python scripts/rewind_timeline_backfill.py             # enqueue suspects
  python scripts/rewind_catchup.py --retry-only          # re-fetch them

Exit codes: 0 done; 2 when --db is not a file (missing or a directory);
1 when the DB cannot be read or written (not a database, no matches table,
a lock held past CONNECT_TIMEOUT_S) - one ERROR line on stderr, and the
apply run reads and enqueues in ONE write transaction, so nothing is
written on a failure.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import rewind_catchup as rc  # noqa: E402

BACKFILL_REASON = "backfill: has_timeline=0 on a non-event queue (suspected 429)"

# Seconds a connection waits on a lock the live writer or the catchup drain
# holds before the run gives up as one rolled-back ERROR line.
CONNECT_TIMEOUT_S = 5.0


def _retry_table_exists(conn: sqlite3.Connection) -> bool:
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='fetch_retry'"
    ).fetchone() is not None


def _queue_id(value: object) -> int | None:
    """The stored queue id as an int, or None when it cannot be judged.

    The column has INTEGER affinity, so a numeric text or an integral real
    is already an int here; anything else (junk TEXT, a fractional REAL, a
    BLOB) names no Match-V5 queue and is treated like a missing id.
    """
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return None


def _game_mode(value: object) -> str:
    """The stored game mode as text; a non-text cell reads as no mode."""
    return value if isinstance(value, str) else ""


def _has_stats(value: object) -> bool:
    """True only for a non-zero integer flag; junk reads as never fetched."""
    return isinstance(value, int) and not isinstance(value, bool) and value != 0


def classify(conn: sqlite3.Connection) -> dict:
    """Split every has_timeline=0 row into candidates and the named
    exclusion buckets.

    Read-only. Cells are validated, never trusted: a queue id that is not an
    integer is an unknown queue, a has_stats that is not a non-zero integer
    is "no stats", and a game mode that is not text is no mode.
    """
    queued: set[str] = set()
    if _retry_table_exists(conn):
        queued = {r[0] for r in conn.execute("SELECT match_id FROM fetch_retry")}
    report: dict = {
        "candidates": [],
        "excluded_event_mode": [],
        "excluded_unknown_queue": [],
        "excluded_no_stats": [],
        "excluded_already_queued": [],
    }
    rows = conn.execute(
        "SELECT m.match_id, m.queue_id, m.game_mode, m.has_stats, "
        "  (SELECT COUNT(*) FROM timeline_frames f WHERE f.match_id = m.match_id) "
        "FROM matches m WHERE m.has_timeline = 0 ORDER BY m.match_id"
    ).fetchall()
    for match_id, raw_queue, raw_mode, raw_stats, n_frames in rows:
        queue_id = _queue_id(raw_queue)
        game_mode = _game_mode(raw_mode)
        if match_id in queued:
            report["excluded_already_queued"].append(match_id)
        elif (queue_id in rc.EVENT_MODE_NO_TIMELINE_QUEUES
              or game_mode in rc.EVENT_MODE_NO_TIMELINE_GAME_MODES):
            report["excluded_event_mode"].append(match_id)
        elif queue_id is None:
            report["excluded_unknown_queue"].append(match_id)
        elif not _has_stats(raw_stats):
            report["excluded_no_stats"].append(match_id)
        else:
            report["candidates"].append({
                "match_id": match_id,
                "queue_id": queue_id,
                "game_mode": game_mode,
                "frames_present": int(n_frames),
            })
    return report


def _print_report(report: dict) -> None:
    cands = report["candidates"]
    by_queue = Counter((c["queue_id"], c["game_mode"]) for c in cands)
    print(f"candidates (re-fetch): {len(cands)}")
    for (queue_id, game_mode), n in sorted(by_queue.items()):
        print(f"  queue {queue_id} {game_mode}: {n}")
    for c in cands:
        note = (f"  ({c['frames_present']} frame rows already present - "
                f"replaced only on a successful re-fetch)"
                if c["frames_present"] else "")
        print(f"    {c['match_id']}{note}")
    for key in ("excluded_event_mode", "excluded_unknown_queue",
                "excluded_no_stats", "excluded_already_queued"):
        ids = report[key]
        print(f"{key}: {len(ids)}" + (f"  {ids}" if ids else ""))


def _connect_rw(db: Path) -> sqlite3.Connection:
    """Open an EXISTING database for writing; never create one.

    A plain sqlite3.connect creates an empty file when the DB vanished after
    the is_file() check, so the write path opens the URI with mode=rw (a
    missing file is a sqlite3.Error). A UNC path keeps the plain connect:
    SQLite rejects a file URI with a network authority.
    """
    resolved = db.resolve()
    if str(resolved).startswith("\\\\"):
        return sqlite3.connect(str(resolved), timeout=CONNECT_TIMEOUT_S)
    return sqlite3.connect(f"{resolved.as_uri()}?mode=rw", uri=True,
                           timeout=CONNECT_TIMEOUT_S)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument("--db", default=str(rc.DB_PATH),
                        help="Path to rewind_history.db "
                             "(default: data/rewind_history.db)")
    parser.add_argument("--dry-run", action="store_true",
                        help="Report only; opens the DB read-only")
    args = parser.parse_args(argv)

    db = Path(args.db)
    if not db.is_file():
        print(f"ERROR: no database at {db}", file=sys.stderr)
        return 2

    if args.dry_run:
        try:
            conn = rc.open_db_readonly(db)
            try:
                report = classify(conn)
            finally:
                conn.close()
        except sqlite3.Error as exc:
            print(f"ERROR: dry run failed, nothing written: {exc}",
                  file=sys.stderr)
            return 1
        _print_report(report)
        print("dry run: nothing written")
        return 0

    try:
        conn = _connect_rw(db)
    except sqlite3.Error as exc:
        print(f"ERROR: backfill failed, nothing written: {exc}", file=sys.stderr)
        return 1
    try:
        # One write transaction around the read AND the enqueue: the live
        # writer and the catchup drain write this DB too, so a row read in
        # autocommit could change before its enqueue.
        conn.execute("BEGIN IMMEDIATE")
        report = classify(conn)
        rc.ensure_retry_table(conn)
        for c in report["candidates"]:
            rc.enqueue_retry(conn, c["match_id"], "timeline", BACKFILL_REASON)
        conn.commit()
        n = conn.execute("SELECT COUNT(*) FROM fetch_retry").fetchone()[0]
    except sqlite3.Error as exc:
        conn.rollback()
        print(f"ERROR: backfill failed, rolled back: {exc}", file=sys.stderr)
        return 1
    finally:
        conn.close()
    _print_report(report)
    print(f"enqueued {len(report['candidates'])}; fetch_retry now holds {n}. "
          f"Next: python scripts/rewind_catchup.py --retry-only")
    return 0


if __name__ == "__main__":
    sys.exit(main())
