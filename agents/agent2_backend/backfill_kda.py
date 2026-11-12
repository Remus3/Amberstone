"""Round 23 - backfill ``matches.kills/deaths/assists`` for rows
migrated from ``rewind_history.db``.

The rewind migration (see ``migration_rewind.py``) ran before the KDA
columns existed, so every pre-round-23 row has NULLs. Rewind's own
``matches`` table already stores the tracked player's KDA directly
on the row (``tracked_kills/tracked_deaths/tracked_assists``). This
script joins mode-DB rows to their source rewind rows via the
``_migration_state`` table and UPDATEs in bulk.

Contract (S144-T-1142..1149):

- Idempotent and never destructive: a row is a candidate while any of
  ``kills/deaths/assists`` is NULL, and only its NULL columns are filled.
  A populated value is never overwritten, never by a NULL rewind cell, and
  never when a live writer filled it after the candidate SELECT (the UPDATE
  re-checks each column with COALESCE).
- Only a non-negative whole number is written (an int, or a finite REAL
  with no fraction, stored as an int). TEXT, a BLOB, a negative, a
  fractional or a non-finite rewind cell is treated as absent.
- ``updated`` counts mode rows the UPDATE actually changed; ``candidates``
  counts mode rows, not join rows. A mode row linked to several rewind
  refs whose usable (k, d, a) triples are not identical is ``conflicting``
  and left alone - even when one triple only lacks a value the other has.
- ``--dry-run`` never writes: it opens the mode DB read-only, never runs
  the KDA column migration, and skips a mode whose ``matches`` table lacks
  a KDA column (the real run would add it first).
- One mode failing with a database or OS error never stops the others: its
  entry is ``{"mode", "error": <exception type>}``, the mode is listed in
  ``failed`` and ``main`` exits 1. Any other exception is a programming
  error and propagates.
- A mode DB is opened through a SQLite URI without create, so a file that
  vanished after the existence check is never re-created empty; every URI
  comes from ``Path.as_uri`` (percent-encoded). A UNC path, whose file: URI
  a default SQLite build refuses, falls back to a plain connect after the
  existence check (the ``db_migrate_kda`` precedent), read-only through
  ``PRAGMA query_only`` where the open must be read-only.

Usage:
  python -m agents.agent2_backend.backfill_kda
  python -m agents.agent2_backend.backfill_kda --mode aram
  python -m agents.agent2_backend.backfill_kda --dry-run
"""
from __future__ import annotations

import argparse
import contextlib
import json
import logging
import sqlite3
import sys
import time
from pathlib import Path, PurePath
from typing import Iterable

from agents.agent2_backend.db_migrate_kda import KDA_COLUMNS, ensure_kda_columns
from agents.agent2_backend.db_schema import MODE_DB_FILES, db_path
from agents.agent2_backend.migration_rewind import SOURCE_TAG

logger = logging.getLogger("agent2.backfill_kda")

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
REWIND_DB = _PROJECT_ROOT / "data" / "rewind_history.db"

BATCH_SIZE = 500

Kda = tuple[int | None, int | None, int | None]

_UNC_PREFIXES = ("\\\\", "//")

_CANDIDATES_SQL = """
    SELECT m.match_id AS local_id, ms.source_ref AS ref,
           m.kills AS kills, m.deaths AS deaths, m.assists AS assists
    FROM matches m
    JOIN _migration_state ms
      ON ms.local_match_id = m.match_id
     AND ms.source = ?
    WHERE (m.kills IS NULL OR m.deaths IS NULL OR m.assists IS NULL)
    ORDER BY m.match_id, ms.source_ref
"""

# Fills only the NULL columns, and only touches a row it would change, so
# the cursor's rowcount is the number of rows actually updated.
_UPDATE_SQL = """
    UPDATE matches
       SET kills = COALESCE(kills, :k),
           deaths = COALESCE(deaths, :d),
           assists = COALESCE(assists, :a)
     WHERE match_id = :id
       AND ((kills IS NULL AND :k IS NOT NULL)
         OR (deaths IS NULL AND :d IS NOT NULL)
         OR (assists IS NULL AND :a IS NOT NULL))
"""


def _uri(path: PurePath, access: str) -> str | None:
    """SQLite URI opening ``path`` with ``mode=<access>`` (never create), or
    None for a UNC path. The UNC check runs on the RESOLVED path too: a
    local-looking path can resolve to a share."""
    if str(path).startswith(_UNC_PREFIXES):
        return None
    resolved = (path if isinstance(path, Path) else Path(path)).resolve()
    if str(resolved).startswith(_UNC_PREFIXES):
        return None
    return f"{resolved.as_uri()}?mode={access}"


def _ro_uri(path: PurePath) -> str | None:
    return _uri(path, "ro")


def _rw_uri(path: PurePath) -> str | None:
    return _uri(path, "rw")


def _open_rewind() -> sqlite3.Connection:
    """Read-only connection to the rewind DB; the caller closes it."""
    if not REWIND_DB.exists():
        raise FileNotFoundError(f"rewind DB missing: {REWIND_DB}")
    uri = _ro_uri(REWIND_DB)
    conn = sqlite3.connect(uri or REWIND_DB, uri=uri is not None)
    conn.row_factory = sqlite3.Row
    if uri is None:
        conn.execute("PRAGMA query_only = ON")
    return conn


def _count(value: object) -> int | None:
    """A non-negative whole number as an int, else None (absent)."""
    if type(value) is int:
        return value if value >= 0 else None
    # is_integer() is False for inf, -inf and nan, so this is finite too.
    if type(value) is float and value.is_integer() and value >= 0:
        return int(value)
    return None


def _fetch_kda_for_refs(rewind: sqlite3.Connection, refs: list[str]) -> dict[str, Kda]:
    """Pull {rewind_match_id: (k, d, a)} for the given source_refs, each
    value validated by ``_count``. Breaks the IN list into 500-row batches
    (SQLite's default cap is 999)."""
    out: dict[str, Kda] = {}
    for i in range(0, len(refs), BATCH_SIZE):
        chunk = refs[i : i + BATCH_SIZE]
        qs = ",".join("?" for _ in chunk)
        rows = rewind.execute(
            f"""
            SELECT match_id, tracked_kills, tracked_deaths, tracked_assists
            FROM matches
            WHERE match_id IN ({qs})
            """,
            chunk,
        ).fetchall()
        for r in rows:
            out[str(r["match_id"])] = (
                _count(r["tracked_kills"]),
                _count(r["tracked_deaths"]),
                _count(r["tracked_assists"]),
            )
    return out


def _has_kda_columns(conn: sqlite3.Connection) -> bool:
    cols = {str(r[1]).casefold() for r in conn.execute("PRAGMA table_info(matches)")}
    return all(c in cols for c in KDA_COLUMNS)


def _plan(rows: list[sqlite3.Row], kda_map: dict[str, Kda]) -> tuple[list[dict], dict[str, int]]:
    """Group candidate join rows by mode row and decide each row's fill.

    Returns the UPDATE parameters for the rows that would change, plus the
    counts: candidates, would_update, missing_in_rewind, conflicting."""
    by_local: dict[int, tuple[Kda, list[object]]] = {}
    for r in rows:
        local_id = int(r["local_id"])
        if local_id not in by_local:
            by_local[local_id] = ((r["kills"], r["deaths"], r["assists"]), [])
        by_local[local_id][1].append(r["ref"])

    updates: list[dict] = []
    missing = conflicting = 0
    for local_id, (current, refs) in by_local.items():
        found = [kda_map[str(ref)] for ref in refs if str(ref) in kda_map]
        if not found:
            missing += 1
            continue
        usable = {t for t in found if t != (None, None, None)}
        if len(usable) > 1:
            conflicting += 1
            continue
        if not usable:
            # Rewind has the row but no usable tracked_* value - skip, but
            # don't count it as missing (the row *was* findable).
            continue
        k, d, a = usable.pop()
        fills = [v is None and new is not None for v, new in zip(current, (k, d, a))]
        if any(fills):
            updates.append({"k": k, "d": d, "a": a, "id": local_id})
    counts = {
        "candidates": len(by_local),
        "would_update": len(updates),
        "missing_in_rewind": missing,
        "conflicting": conflicting,
    }
    return updates, counts


def backfill_mode(mode: str, rewind: sqlite3.Connection, dry_run: bool = False) -> dict:
    """Backfill KDA for one mode DB. Returns summary dict."""
    mpath = db_path(mode)
    if not mpath.exists():
        return {"mode": mode, "skipped": True, "reason": "DB missing"}

    if not dry_run:
        # Ensure columns exist before any SELECT/UPDATE references them.
        ensure_kda_columns(mpath)
    uri = _ro_uri(mpath) if dry_run else _rw_uri(mpath)
    with contextlib.closing(sqlite3.connect(uri or mpath, uri=uri is not None)) as conn:
        if dry_run and uri is None:
            conn.execute("PRAGMA query_only = ON")
        conn.row_factory = sqlite3.Row
        if dry_run and not _has_kda_columns(conn):
            return {
                "mode": mode,
                "skipped": True,
                "reason": "KDA columns missing (a dry run never adds them)",
                "dry_run": True,
            }
        # Find rewind-sourced rows that still have a NULL KDA column.
        rows = conn.execute(_CANDIDATES_SQL, (SOURCE_TAG,)).fetchall()
        refs = list(dict.fromkeys(r["ref"] for r in rows))
        kda_map = _fetch_kda_for_refs(rewind, refs) if refs else {}
        updates, counts = _plan(rows, kda_map)
        would_update = counts.pop("would_update")

        if dry_run:
            return {"mode": mode, **counts, "would_update": would_update, "dry_run": True}

        updated = 0
        if updates:
            with conn:  # one transaction: all of this mode's fills or none
                updated = conn.executemany(_UPDATE_SQL, updates).rowcount
        return {
            "mode": mode,
            "candidates": counts["candidates"],
            "updated": updated,
            "missing_in_rewind": counts["missing_in_rewind"],
            "conflicting": counts["conflicting"],
        }


def _resolve_modes(modes: Iterable[str] | str | None) -> tuple[str, ...]:
    """None -> every mode; a str -> that one mode; an iterable -> its modes
    in order, each once. An unknown mode raises ValueError."""
    if modes is None:
        return tuple(MODE_DB_FILES)
    picked = (modes,) if isinstance(modes, str) else tuple(modes)
    for m in picked:
        db_path(m)  # raises ValueError on an unknown mode
    return tuple(dict.fromkeys(picked))


def backfill_all(dry_run: bool = False, modes: Iterable[str] | str | None = None) -> dict:
    target_modes = _resolve_modes(modes)
    per_mode: dict[str, dict] = {}
    failed: list[str] = []
    with contextlib.closing(_open_rewind()) as rewind:
        for m in target_modes:
            try:
                per_mode[m] = backfill_mode(m, rewind, dry_run=dry_run)
            except (sqlite3.Error, OSError) as e:
                per_mode[m] = {"mode": m, "error": type(e).__name__}
                failed.append(m)
                logger.warning("KDA backfill failed for mode %s: %s", m, type(e).__name__)
    total_updated = sum(v.get("updated", 0) for v in per_mode.values())
    return {
        "per_mode": per_mode,
        "total_updated": total_updated,
        "dry_run": dry_run,
        "failed": failed,
    }


def main(argv: Iterable[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Backfill rewind KDA into mode DBs")
    p.add_argument("--mode", choices=tuple(MODE_DB_FILES),
                   help="Backfill one mode (default: all)")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args(list(argv) if argv is not None else None)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
    )
    t0 = time.perf_counter()
    modes = (args.mode,) if args.mode else None
    try:
        summary = backfill_all(dry_run=args.dry_run, modes=modes)
    except FileNotFoundError:
        print("[backfill_kda] rewind DB missing - nothing to backfill", file=sys.stderr)
        return 1
    except sqlite3.Error as e:
        print(f"[backfill_kda] rewind DB unreadable: {type(e).__name__}", file=sys.stderr)
        return 1
    print(json.dumps(summary, indent=2))
    print(f"[backfill_kda] elapsed {time.perf_counter() - t0:.1f}s")
    return 1 if summary["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
