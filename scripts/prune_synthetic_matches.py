r"""Prune synthetic test rows from the match-history database and the DS calibration log.

scripts/prune_synthetic_matches.py
----------------------------------
One-shot cleanup for synthetic test rows in `data/match_history.db` and
every generation of `data/ds_calibration.jsonl`. Run with --dry-run first
to see what would be removed; rerun without the flag to commit. Each target
that will change is backed up first to `<name>.bak-YYYY-MM-DD-prune-synthetic`
(a name already taken gets a `-<epoch>[-<n>]` tail; an earlier backup is
never overwritten).

What counts as synthetic (conservative - keeps anything ambiguous):
  * matches.champion IN SYNTHETIC_CHAMPION_NAMES ('Dark Star Vertical': a
    TFT comp name leaked into the champion field during a dev test pass -
    not a real champion).
  * matches.champion = '' AND matches.game_time_s = 0 (no champion AND
    no gameplay duration). A NULL in either column is ambiguous and kept.

DS calibration JSONL: an object line is synthetic when its `champion` is
absent, null, empty or blank, one of SYNTHETIC_CHAMPION_NAMES, or starts
(case-insensitively) with "test", "fake" or "sim". A line that is not JSON,
is JSON but not an object, or has a non-string `champion` is ambiguous and
kept verbatim. Blank lines are not entries and are not rewritten back.

The match DB is WAL (core/match_db.py), so its backup is taken with the
sqlite3 backup API - a byte copy of the .db alone misses every row still
in -wal while RC holds a connection. The prune holds the write lock
(BEGIN IMMEDIATE) from the counts through the backup to the commit, so the
backup is exactly the state the DELETEs start from; a backup whose row
count differs from the source is refused and rolled back.

Exit codes: 0 done (or nothing to do); 2 refused with one stderr line - a
DB that cannot be read as a match DB, a busy DB, a calibration file that is
not UTF-8, or a failed backup - with no change to the DB or the log (the
calibration files are read before the DB is touched); 1 an I/O failure
after a write began (for example a calibration rewrite that could not
replace the file), also one stderr line - the DB prune, if any, is
committed and its backup kept.

Usage:
  $env:LOCALAPPDATA/Programs/Python/Python314/python.exe scripts\prune_synthetic_matches.py --dry-run
  $env:LOCALAPPDATA/Programs/Python/Python314/python.exe scripts\prune_synthetic_matches.py
"""

from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.ds_calibration import log_generations  # noqa: E402
from core.polled_json import atomic_write_text  # noqa: E402

MATCH_DB = ROOT / "data" / "match_history.db"
DS_JSONL = ROOT / "data" / "ds_calibration.jsonl"

# Champions/comps that are NOT real League champions - when they appear
# in the matches.champion column they're test fixture leakage.
SYNTHETIC_CHAMPION_NAMES: set[str] = {
    "Dark Star Vertical",
}

_SYNTHETIC_PREFIXES = ("test", "fake", "sim")

# Seconds a connection waits on a lock held by RC before the prune refuses.
_BUSY_TIMEOUT_S = 5.0

# Literal SQL: the name list travels as one JSON parameter, never as text.
_COUNT_ALL = "SELECT COUNT(*) FROM matches"
_COUNT_NAMED = ("SELECT COUNT(*) FROM matches "
                "WHERE champion IN (SELECT value FROM json_each(?))")
_COUNT_EMPTY_ZERO = ("SELECT COUNT(*) FROM matches "
                     "WHERE champion = '' AND game_time_s = 0")
_DELETE_NAMED = ("DELETE FROM matches "
                 "WHERE champion IN (SELECT value FROM json_each(?))")
_DELETE_EMPTY_ZERO = ("DELETE FROM matches "
                      "WHERE champion = '' AND game_time_s = 0")


# A refusal: main prints the message as one stderr line and exits 2.
class _PruneError(Exception):
    pass


def backup_path(orig: Path, suffix: str) -> Path:
    today = time.strftime("%Y-%m-%d")
    return orig.with_suffix(orig.suffix + f".bak-{today}-{suffix}")


# A backup name no file holds yet, RESERVED by creating it empty.
# S144-T-2904: the old fallback name was the dated name plus one epoch
# second, so a second fallback in the same second reused it and the copy
# overwrote the earlier backup. The reservation is an exclusive create, so
# two runs racing for one name cannot both win it.
def _fresh_backup_path(orig: Path, suffix: str) -> Path:
    first = backup_path(orig, suffix)
    cand = first
    stamp = int(time.time())
    n = 0
    while True:
        try:
            with cand.open("xb"):
                pass
        except FileExistsError:
            cand = first.with_name(
                first.name + f"-{stamp}" + (f"-{n}" if n else ""),
            )
            n += 1
            continue
        return cand


def _counts(conn: sqlite3.Connection, names_json: str) -> tuple[int, int, int]:
    n_named = conn.execute(_COUNT_NAMED, (names_json,)).fetchone()[0]
    n_empty_zero = conn.execute(_COUNT_EMPTY_ZERO).fetchone()[0]
    n_total = conn.execute(_COUNT_ALL).fetchone()[0]
    return n_named, n_empty_zero, n_total


# Online-backup MATCH_DB into the reserved file ``bak``. A second
# connection reads: the prune's own connection holds the write lock, and a
# reader is never blocked by it in WAL mode, so the copy is the committed
# state the DELETEs start from, -wal rows included (S144-T-2900). The copy
# is re-counted; a mismatch is a refusal.
def _backup_db(bak: Path, n_total: int) -> None:
    src = sqlite3.connect(str(MATCH_DB), timeout=_BUSY_TIMEOUT_S)
    try:
        dst = sqlite3.connect(str(bak))
        try:
            src.backup(dst)
            n_bak = dst.execute(_COUNT_ALL).fetchone()[0]
        finally:
            dst.close()
    finally:
        src.close()
    if n_bak != n_total:
        msg = f"backup {bak.name} holds {n_bak} rows, source {n_total}"
        raise _PruneError(msg)


# Back up, delete, commit, on a connection already holding BEGIN IMMEDIATE.
# Returns the rows deleted. Any failure rolls back; a failed backup leaves no
# backup file.
def _backup_and_delete(conn: sqlite3.Connection, names_json: str,
                       n_total: int) -> int:
    bak = _fresh_backup_path(MATCH_DB, "prune-synthetic")
    print(f"  Backing up -> {bak.name}")
    try:
        _backup_db(bak, n_total)
    except _PruneError:
        conn.execute("ROLLBACK")
        bak.unlink(missing_ok=True)
        raise
    except (sqlite3.Error, OSError) as exc:
        conn.execute("ROLLBACK")
        bak.unlink(missing_ok=True)
        msg = f"{MATCH_DB.name}: backup failed, nothing deleted ({exc})"
        raise _PruneError(msg) from exc
    try:
        # S144-T-2903: the deletions are the statements' own row counts,
        # not total-before minus total-after.
        deleted = conn.execute(_DELETE_NAMED, (names_json,)).rowcount
        deleted += conn.execute(_DELETE_EMPTY_ZERO).rowcount
        conn.execute("COMMIT")
    except sqlite3.Error as exc:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        msg = (f"{MATCH_DB.name}: delete failed and was rolled back; "
               f"backup kept at {bak.name} ({exc})")
        raise _PruneError(msg) from exc
    return deleted


def _open_and_count(
    names_json: str, *, dry_run: bool,
) -> tuple[sqlite3.Connection, tuple[int, int, int]]:
    try:
        conn = sqlite3.connect(str(MATCH_DB), timeout=_BUSY_TIMEOUT_S,
                               isolation_level=None)
    except sqlite3.Error as exc:
        msg = f"{MATCH_DB.name}: cannot open ({exc})"
        raise _PruneError(msg) from exc
    try:
        if not dry_run:
            # Hold the write lock from the counts to the commit.
            conn.execute("BEGIN IMMEDIATE")
        return conn, _counts(conn, names_json)
    except sqlite3.Error as exc:
        conn.close()
        msg = f"{MATCH_DB.name}: cannot read the matches table ({exc})"
        raise _PruneError(msg) from exc


def prune_match_db(dry_run: bool) -> dict:
    if not MATCH_DB.exists():
        print(f"  {MATCH_DB} missing; skipping")
        return {}
    names_json = json.dumps(sorted(SYNTHETIC_CHAMPION_NAMES))
    conn, (n_named, n_empty_zero, n_total) = _open_and_count(
        names_json, dry_run=dry_run,
    )
    try:
        print(f"  match_history.db rows: {n_total}")
        print(f"    synthetic-named (champion IN {sorted(SYNTHETIC_CHAMPION_NAMES)}): {n_named}")
        print(f"    empty champion + zero duration: {n_empty_zero}")

        if dry_run:
            print("  --dry-run set; no writes performed")
            return {"named": n_named, "empty_zero": n_empty_zero, "deleted": 0}

        if n_named + n_empty_zero == 0:
            conn.execute("ROLLBACK")
            print("  nothing to prune")
            return {"named": 0, "empty_zero": 0, "deleted": 0}

        deleted = _backup_and_delete(conn, names_json, n_total)
        n_after = conn.execute(_COUNT_ALL).fetchone()[0]
    finally:
        conn.close()
    print(f"  Deleted: {deleted} rows ({n_total} -> {n_after})")
    return {"named": n_named, "empty_zero": n_empty_zero, "deleted": deleted}


# True only for an object line the rules NAME as synthetic. S144-T-2901: a
# JSON value that is not an object, or a ``champion`` that is neither a
# string nor null, used to raise AttributeError and abort the whole prune;
# it is ambiguous, so it is kept.
def _is_synthetic(entry: object) -> bool:
    if not isinstance(entry, dict):
        return False
    champ = entry.get("champion")
    if champ is None:
        return True
    if not isinstance(champ, str):
        return False
    champ = champ.strip()
    return (not champ
            or champ in SYNTHETIC_CHAMPION_NAMES
            or champ.lower().startswith(_SYNTHETIC_PREFIXES))


def _split_synthetic(lines: list[str]) -> tuple[list[str], list[dict]]:
    """(lines to keep verbatim, synthetic rows to drop). A line that is not
    JSON, or not a JSON object, is kept: the prune only removes what it can
    name as synthetic. Blank lines are neither kept nor dropped."""
    keep: list[str] = []
    drop: list[dict] = []
    for line in lines:
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            keep.append(line)
            continue
        if _is_synthetic(entry):
            drop.append(entry)
        else:
            keep.append(line)
    return keep, drop


def _read_lines(part: Path) -> list[str]:
    try:
        return part.read_text(encoding="utf-8").splitlines()
    except UnicodeDecodeError as exc:
        msg = f"{part.name}: not UTF-8 at byte {exc.start}; nothing written"
        raise _PruneError(msg) from exc
    except OSError as exc:
        msg = f"{part.name}: cannot read ({exc})"
        raise _PruneError(msg) from exc


# Read every calibration generation before the match DB is touched, so a
# generation that cannot be read is a refusal with nothing written.
def _check_ds_calibration_readable() -> None:
    for part in log_generations(DS_JSONL):
        _read_lines(part)


def prune_ds_calibration(dry_run: bool) -> dict:
    """Drop synthetic rows from every generation of the calibration log.

    S144-Q-123: core/ds_calibration.py rotates the log at its size cap and
    core/ds_calibration_agreement.py reads the rotated generations too, so a
    synthetic row in ``.1`` / ``.2`` would still reach the agreement join.
    Each generation is pruned on its own; one with nothing to drop is not
    rewritten. Every generation is read before the first write. The counts
    are summed over the chain; ``in`` counts entries (non-blank lines).
    """
    parts = log_generations(DS_JSONL)
    if not parts:
        print(f"  {DS_JSONL} missing; skipping")
        return {}
    n_in = n_drop = n_kept = 0
    plans: list[tuple[Path, list[str], int]] = []
    for part in parts:
        keep, drop = _split_synthetic(_read_lines(part))
        n_in += len(keep) + len(drop)
        n_drop += len(drop)
        n_kept += len(keep)
        if drop:
            plans.append((part, keep, len(drop)))
    print(f"  ds_calibration.jsonl entries: {n_in} in {len(parts)} file(s)")
    print(f"    would drop: {n_drop}")

    if dry_run:
        return {"in": n_in, "would_drop": n_drop, "dropped": 0,
                "kept": n_kept}
    if not n_drop:
        return {"in": n_in, "dropped": 0, "kept": n_kept}

    for part, keep, dropped in plans:
        bak = _fresh_backup_path(part, "prune-synthetic")
        print(f"  Backing up -> {bak.name}")
        shutil.copy2(part, bak)
        # RM-1124: core/ds_calibration.py log_ds_run appends to the base file
        # on every coaching tick, so a prune run while RC is up can meet a
        # held handle. polled_json retries the rename, writes LF bytes and
        # never leaves its scratch file. An append (or a rotation) that lands
        # between the read above and this rename is still lost or misplaced:
        # run the prune with RC stopped.
        atomic_write_text(part, "\n".join(keep) + ("\n" if keep else ""))
        print(f"  {part.name}: dropped {dropped}, wrote {len(keep)} kept entries")
    return {"in": n_in, "dropped": n_drop, "kept": n_kept}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.strip())
    parser.add_argument("--dry-run", action="store_true",
                        help="Report what would be deleted; no writes")
    args = parser.parse_args(argv)

    try:
        _check_ds_calibration_readable()
        print("== match_history.db ==")
        mh = prune_match_db(args.dry_run)
        print("\n== ds_calibration.jsonl ==")
        ds = prune_ds_calibration(args.dry_run)
    except _PruneError as exc:
        sys.stderr.write(f"prune_synthetic_matches: refused: {exc}\n")
        return 2
    except OSError as exc:
        # A calibration rewrite or backup copy that failed after the DB
        # prune committed: say so in one line, not a traceback.
        sys.stderr.write(f"prune_synthetic_matches: failed part-way: {exc}\n")
        return 1

    print("\n== summary ==")
    print(f"  match_history.db: {mh}")
    print(f"  ds_calibration:   {ds}")
    if args.dry_run:
        print("\n  (dry-run) Re-run without --dry-run to commit.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
