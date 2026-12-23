r"""Fill the operator's team and champion name in stored rewind games (S144-R-250).

scripts/repair_rewind_tracked_seat.py
-------------------------------------
``scripts/rewind_scraper.py`` found the operator by Riot ID only. Riot sent no
Riot ID for the games of June to November 2023, so those rows were stored
with ``tracked_team_id`` 0 and an empty ``tracked_champion_name``, and every
reader that joins the operator on (champion id, team id) left them out
(``core/player_gpi.py``, ``core/perf_curve.py`` and the others). The scraper
now falls back to the stat line (``find_tracked_player``); this script
repairs the rows it already stored.

For each game with team 0 (or NULL) that is not a bot game (queue 830), the
one player whose champion id, kills, deaths and assists equal the stored
``tracked_*`` values gives ``tracked_team_id`` and ``tracked_champion_name``.
A game where nobody or several players fit is left alone and counted. No
other column changes; ``tracked_win`` stays as stored.

Bot games of queue 830 are never filled: four of them store their length in
milliseconds and would enter the averages 1000 times too long.

Safety:
  * A dry run is the default. It opens the store read-only and prints the
    plan; it writes nothing, no backup either.
  * ``--apply`` takes ``BEGIN IMMEDIATE`` on the store, plans again inside
    that transaction, backs the store up (sqlite backup API, through a second
    connection that only reads) into ``<backup dir>/rewind-seat-<stamp>/``
    and re-reads the copy's row count, then writes every fix, reads every
    fixed row back and commits. Any error rolls the whole transaction back.
  * Nothing to fix writes nothing, so a second ``--apply`` changes nothing.

Usage:
  python scripts/repair_rewind_tracked_seat.py            (dry run)
  python scripts/repair_rewind_tracked_seat.py --apply
  python scripts/repair_rewind_tracked_seat.py --db <path> --backup-dir <dir>
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = ROOT / "data" / "rewind_history.db"
DEFAULT_BACKUP_DIR = ROOT / "ops" / "runtime" / "backups"
BOT_QUEUE = 830


@dataclass(frozen=True)
class SeatFix:
    """One game to fill: the team and champion name of its one fitting player."""

    match_id: str
    team_id: int
    champion_name: str


@dataclass
class RepairPlan:
    """What a run would do, by match id."""

    fixes: list[SeatFix] = field(default_factory=list)
    ambiguous: list[str] = field(default_factory=list)
    no_fit: list[str] = field(default_factory=list)
    bot_games: list[str] = field(default_factory=list)


def plan_repair(conn: sqlite3.Connection) -> RepairPlan:
    """Plan the repair over every stored game without a team."""
    plan = RepairPlan()
    plan.bot_games = [r[0] for r in conn.execute(
        "SELECT match_id FROM matches WHERE (tracked_team_id IS NULL "
        "OR tracked_team_id = 0) AND queue_id = ? ORDER BY match_id",
        (BOT_QUEUE,))]
    games = conn.execute(
        "SELECT match_id, tracked_champion_id, tracked_kills, "
        "tracked_deaths, tracked_assists FROM matches "
        "WHERE (tracked_team_id IS NULL OR tracked_team_id = 0) "
        "AND (queue_id IS NULL OR queue_id != ?) ORDER BY match_id",
        (BOT_QUEUE,)).fetchall()
    for match_id, cid, kills, deaths, assists in games:
        fits = conn.execute(
            "SELECT team_id, champion_name FROM participants "
            "WHERE match_id = ? AND champion_id = ? AND kills = ? "
            "AND deaths = ? AND assists = ?",
            (match_id, cid, kills, deaths, assists)).fetchall()
        if len(fits) > 1:
            plan.ambiguous.append(match_id)
            continue
        if not fits or fits[0][0] not in {100, 200} or not fits[0][1]:
            plan.no_fit.append(match_id)
            continue
        plan.fixes.append(SeatFix(match_id, int(fits[0][0]), str(fits[0][1])))
    return plan


def _write_seat(conn: sqlite3.Connection, fix: SeatFix) -> None:
    n = conn.execute(
        "UPDATE matches SET tracked_team_id = ?, tracked_champion_name = ? "
        "WHERE match_id = ? AND (tracked_team_id IS NULL "
        "OR tracked_team_id = 0)",
        (fix.team_id, fix.champion_name, fix.match_id)).rowcount
    if n != 1:
        msg = f"write of {fix.match_id} matched {n} rows"
        raise RuntimeError(msg)


def _read_back(conn: sqlite3.Connection, fixes: list[SeatFix]) -> None:
    for fix in fixes:
        row = conn.execute(
            "SELECT tracked_team_id, tracked_champion_name FROM matches "
            "WHERE match_id = ?", (fix.match_id,)).fetchone()
        if row is None or (row[0], row[1]) != (fix.team_id, fix.champion_name):
            msg = f"read-back of {fix.match_id} found {row}"
            raise RuntimeError(msg)


def _backup(db_path: Path, backup_dir: Path, n_fixes: int) -> Path:
    """Copy the store through a second, read-only connection.

    Called while the apply holds the write lock with nothing written yet, so
    the copy is the state the writes start from.

    Raises:
        RuntimeError: the copy holds another number of games than the store.

    """
    dest = backup_dir / f"rewind-seat-{datetime.now(UTC):%Y%m%d-%H%M%S-%f}"
    dest.mkdir(parents=True, exist_ok=False)
    src = sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)
    dst = sqlite3.connect(str(dest / db_path.name))
    try:
        src.execute("PRAGMA busy_timeout = 5000")
        src.backup(dst)
        n_src = src.execute("SELECT COUNT(*) FROM matches").fetchone()[0]
        n_bak = dst.execute("SELECT COUNT(*) FROM matches").fetchone()[0]
    finally:
        dst.close()
        src.close()
    if n_bak != n_src:
        msg = f"backup holds {n_bak} matches, the store {n_src}"
        raise RuntimeError(msg)
    manifest = {"created": datetime.now(UTC).isoformat(timespec="seconds"),
                "matches_rows": n_src, "fixes": n_fixes}
    # A new file in a new directory nobody polls: no tmp + rename needed.
    (dest / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n",
                                        encoding="utf-8", newline="\n")
    return dest


def _replan(conn: sqlite3.Connection, planned: RepairPlan) -> RepairPlan:
    """Plan again under the write lock; refuse when the store changed.

    Raises:
        RuntimeError: the fixes differ from the planned ones.

    """
    live = plan_repair(conn)
    if live.fixes != planned.fixes:
        msg = (f"the store changed since the plan ({len(live.fixes)} fixes "
               f"now, {len(planned.fixes)} planned)")
        raise RuntimeError(msg)
    return live


def _write_all(conn: sqlite3.Connection, db_path: Path, backup_dir: Path,
               planned: RepairPlan) -> tuple[int, Path | None]:
    """Inside the write transaction: re-plan, back up, write, read back, commit."""
    live = _replan(conn, planned)
    if not live.fixes:
        conn.rollback()
        return 0, None
    dest = _backup(db_path, backup_dir, len(live.fixes))
    for fix in live.fixes:
        _write_seat(conn, fix)
    _read_back(conn, live.fixes)
    conn.commit()
    return len(live.fixes), dest


def _apply(db_path: Path, backup_dir: Path,
           planned: RepairPlan) -> tuple[int, Path | None]:
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute("PRAGMA busy_timeout = 5000")
        conn.execute("BEGIN IMMEDIATE")
        try:
            return _write_all(conn, db_path, backup_dir, planned)
        except BaseException:
            if conn.in_transaction:
                conn.rollback()
            raise
    finally:
        conn.close()


def _summary(plan: RepairPlan) -> str:
    return (f"to fix {len(plan.fixes)}, ambiguous {len(plan.ambiguous)}, "
            f"no fit {len(plan.no_fit)}, bot games left alone {len(plan.bot_games)}")


def main(argv: list[str] | None = None) -> int:
    """Run the repair; a dry run unless ``--apply``. Returns the exit code."""
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", type=Path, default=DEFAULT_DB)
    ap.add_argument("--backup-dir", type=Path, default=DEFAULT_BACKUP_DIR)
    ap.add_argument("--apply", action="store_true",
                    help="write the fixes (default: dry run)")
    args = ap.parse_args(argv)
    if not args.db.is_file():
        print(f"refused: no store at {args.db}")
        return 2
    ro = sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        plan = plan_repair(ro)
    finally:
        ro.close()
    for fix in plan.fixes:
        print(f"{fix.match_id} -> team {fix.team_id} {fix.champion_name}")
    for mid in plan.ambiguous:
        print(f"{mid}: several players fit, left alone")
    for mid in plan.no_fit:
        print(f"{mid}: no player fits, left alone")
    print(_summary(plan))
    if not args.apply:
        print("dry run: nothing written (--apply writes)")
        return 0
    try:
        fixed, dest = _apply(args.db, args.backup_dir, plan)
    except (sqlite3.Error, RuntimeError, OSError) as exc:
        print(f"refused: {exc}; nothing was written")
        return 1
    if dest is not None:
        print(f"backup: {dest}")
    print(f"fixed {fixed}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
