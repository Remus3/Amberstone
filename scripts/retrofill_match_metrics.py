"""
Retro-fill `match_metrics` from `rewind_history.db`.

Populates the new metrics DB (queue item #9) with values derivable from
REAL historical data in rewind_history.db. No fabrication - every value
maps to an actual column in `participants` / `timeline_frames` /
`timeline_events`. If a metric can't be inferred from real data, we skip
it rather than invent: a NULL source column skips the metric that reads
it (never a TypeError, never a written 0), and an unknown game duration
skips the percentages that divide by it.

Per-match output:
  - Final-state metrics (from participants, tagged `milestone_tag='game_end'`):
      kda_string, kill_participation_pct, damage_share_summary,
      damage_taken_summary, cc_score_summary, heal_shield_summary,
      time_dead_summary, time_alive_pct, vision_summary,
      pink_ward_uptime (partial), tower_kills, objective_dance
  - 10-minute snapshot (from timeline_frames nearest 600s, tagged
    `milestone_tag='10min_mark'`):
      cs_at_10, gold_at_10, xp_at_10, level_at_10
  - 15-minute snapshot (nearest 900s, tagged `milestone_tag='15min_mark'`):
      cs_at_15, gold_at_15
  - first_blood timestamp (from timeline_events, milestone_tag='first_blood')
  - first_tower timestamp (milestone_tag='first_tower'). Riot's
    BUILDING_KILL teamId is the team that LOST the structure, so the
    tracked team took the first tower when that team is the OTHER one.
  - `mode`: 420 -> sr_ranked, 440 -> sr_flex, every other queue through
    core.queue_modes (450 -> aram, 1700 -> arena, ...; unmapped -> NULL).

Safety:
  - Runs integrity_check() on the target DB before the run.
  - Skips matches already retro-filled (check match_id existence in
    match_metrics with milestone_tag='game_end').
  - A match's rows are staged locally and reach the recorder only when the
    whole match was read, so a match that fails part-way writes nothing
    and is retried by the next run. Transactional writes via
    Recorder.flush().
  - READONLY on rewind_history.db (a `mode=ro` URI built by Path.as_uri,
    so a missing file is refused, never created).

Usage:
  python scripts/retrofill_match_metrics.py               # all matches (resumable)
  python scripts/retrofill_match_metrics.py --limit 50    # first 50 unprocessed
  python scripts/retrofill_match_metrics.py --match NA1_0000000001   # one match
  python scripts/retrofill_match_metrics.py --repair      # re-derive old rows

`--repair` (S144-T-2892) re-derives, from the source DB, the two columns
earlier runs wrote wrong: `first_tower_self_team` (inverted) and the
`mode` of non-SR queues (written "sr"). It is idempotent.

Exit codes: 0 done; 1 a write failed; 2 refused (bad arguments, the target
failed its integrity check, or the source DB could not be opened).
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any, NoReturn

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import match_metrics as _mm, queue_modes as _qm  # noqa: E402

METRICS_DB = _mm.DB_PATH
integrity_check = _mm.integrity_check
recorder = _mm.recorder
row_count = _mm.row_count
mode_key_from_queue_id = _qm.mode_key_from_queue_id

REWIND_DB = ROOT / "data" / "rewind_history.db"

# Riot team ids. A BUILDING_KILL stamped with anything else is unresolvable.
_TEAMS = (100, 200)
# Queue labels the SR family uses; --repair never relabels a row to one.
_SR_MODES = frozenset({"sr", "sr_ranked", "sr_flex"})
# The two SR queues the retrofill labels finer than core.queue_modes does.
_SR_QUEUE_MODES = {420: "sr_ranked", 440: "sr_flex"}
_MIDDOT = "\xb7"


def _ro_uri(path: Path) -> str:
    """Build a read-only SQLite URI for `path`.

    `as_uri` percent-encodes '#', '?' and '%', which a raw f"file:{path}"
    would cut or decode.
    """
    return path.absolute().as_uri() + "?mode=ro"


def _mode_for_queue(queue_id: object) -> str | None:
    """Return the match_metrics `mode` label of a queue id."""
    if isinstance(queue_id, int) and queue_id in _SR_QUEUE_MODES:
        return _SR_QUEUE_MODES[queue_id]
    return mode_key_from_queue_id(queue_id)


def _took_first_tower(lost_team: object, team_id: object) -> int | None:
    """Return 1 when `team_id` took the tower `lost_team` lost, else 0.

    None when either id is not a Riot team id.
    """
    if lost_team not in _TEAMS or team_id not in _TEAMS:
        return None
    return 1 if lost_team != team_id else 0


def _nearest_frame(conn: sqlite3.Connection, match_id: str,
                   participant_id: int, target_ms: int) -> tuple | None:
    """Return the participant's timeline_frames row closest to target_ms.

    None if no frame exists within +/-90s of the target.
    """
    # Frames are minute-granular (typically 60000ms intervals).
    return conn.execute("""
        SELECT timestamp_ms, current_gold, total_gold, xp, level,
               minions_killed, jungle_minions, total_dmg_done, total_dmg_taken,
               pos_x, pos_y, time_enemy_cc
        FROM timeline_frames
        WHERE match_id=? AND participant_id=?
          AND timestamp_ms BETWEEN ? AND ?
        ORDER BY ABS(timestamp_ms - ?) ASC
        LIMIT 1
    """, (match_id, participant_id, target_ms - 90000, target_ms + 90000,
          target_ms)).fetchone()


def _find_tracked_pid(conn: sqlite3.Connection, match_id: str, champ: str,
                      team_id: int) -> int | None:
    """Return the tracked champion's participant id, None when unmapped."""
    row = conn.execute(
        "SELECT participant_id FROM participants "
        "WHERE match_id=? AND champion_name=? AND team_id=?",
        (match_id, champ, team_id),
    ).fetchone()
    return row[0] if row else None


def _tracked_row(conn: sqlite3.Connection, match_id: str,
                 participant_id: int) -> dict | None:
    """Return the tracked participant's full `participants` row as a dict.

    One statement: the cursor that fetches the row also carries its column
    names (`.description`), so the read never runs twice. None when the row
    is absent (the caller skips the match, as it does for an unmapped pid).
    """
    cur = conn.execute(
        "SELECT * FROM participants WHERE match_id=? AND participant_id=?",
        (match_id, participant_id),
    )
    row = cur.fetchone()
    if row is None:
        return None
    return dict(zip([d[0] for d in cur.description], row))


def _already_processed(match_id: str) -> bool:
    """Return True when the target already holds this match's game_end rows."""
    conn = sqlite3.connect(METRICS_DB)
    try:
        r = conn.execute(
            "SELECT 1 FROM match_metrics WHERE match_id=? "
            "AND milestone_tag='game_end' LIMIT 1",
            (match_id,),
        ).fetchone()
        return bool(r)
    finally:
        conn.close()


class _Rows:
    """One match's staged rows; nothing reaches the recorder until commit."""

    def __init__(self, duration_s: int | None) -> None:
        self.duration_s = duration_s
        self.rows: list[dict[str, Any]] = []

    def add(self, key: str, value: str, mtype: str = "text",
            milestone: str = "game_end",
            game_time_s: int | None = None) -> None:
        self.rows.append({
            "key": key, "value": value, "metric_type": mtype,
            "game_time_s": (game_time_s if game_time_s is not None
                            else self.duration_s),
            "milestone_tag": milestone,
        })

    def when(self, p: dict, cols: tuple[str, ...], key: str,
             value: Callable[[], str], mtype: str) -> None:
        """Add the row only when every source column in `cols` is non-NULL.

        `value` is a callable so a NULL never reaches the arithmetic.
        """
        if all(p.get(c) is not None for c in cols):
            self.add(key, value(), mtype)


def _final_state(out: _Rows, p: dict, team_kills: int, team_dmg: int) -> None:
    """Final-state metrics (milestone game_end) from the participant row."""
    k, d, a = p.get("kills"), p.get("deaths"), p.get("assists")
    if k is not None and d is not None and a is not None:
        out.add("kda_string", f"{k}/{d}/{a}", "text")
        kda_ratio = (k + a) / d if d > 0 else (k + a)
        out.add("kda_ratio", f"{kda_ratio:.2f}", "numeric")
        if team_kills > 0:
            kp_pct = round(100 * (k + a) / team_kills)
            out.add("kill_participation_pct",
                    f"{kp_pct}% {_MIDDOT} {k + a}/{team_kills} team", "pct")

    dealt = p.get("total_damage_dealt_to_champs")
    if team_dmg > 0 and dealt is not None:
        out.add("damage_share_summary",
                f"{round(100 * dealt / team_dmg)}% {_MIDDOT} "
                f"{dealt // 1000}k to champs", "pair")

    out.when(p, ("total_damage_taken", "damage_self_mitigated"),
             "damage_taken_summary",
             lambda: (f"{p['total_damage_taken'] // 1000}k taken {_MIDDOT} "
                      f"{p['damage_self_mitigated'] // 1000}k mitigated"),
             "pair")
    out.when(p, ("time_ccing_others", "total_time_cc_dealt"),
             "cc_score_summary",
             lambda: (f"{p['time_ccing_others']}s applied {_MIDDOT} "
                      f"{p['total_time_cc_dealt']}s total"), "pair")
    heals = p.get("total_heals_on_teammates")
    shields = p.get("total_damage_shielded_on_teammates")
    if heals is not None and shields is not None and (heals or shields) > 0:
        out.add("heal_shield_summary",
                f"{shields // 1000}k shields {_MIDDOT} {heals // 1000}k heals",
                "pair")

    td = p.get("time_spent_dead")
    if td is not None:
        dur = out.duration_s
        if isinstance(dur, (int, float)) and dur > 0:
            td_pct = round(100 * td / dur)
            out.add("time_dead_summary", f"{td}s {_MIDDOT} {td_pct}% of game",
                    "pair")
            out.add("time_alive_pct", f"{100 - td_pct}%", "pct")
        else:
            out.add("time_dead_summary", f"{td}s", "pair")

    out.when(p, ("vision_score", "wards_placed", "wards_killed"),
             "vision_summary",
             lambda: (f"{p['vision_score']} score {_MIDDOT} "
                      f"{p['wards_placed']} placed / "
                      f"{p['wards_killed']} cleared"), "pair")
    out.when(p, ("detector_wards_placed", "vision_wards_bought"),
             "pink_ward_uptime",
             lambda: (f"{p['detector_wards_placed']} placed {_MIDDOT} "
                      f"{p['vision_wards_bought']} bought"), "pair")
    out.when(p, ("turret_kills", "turret_takedowns"), "tower_kills",
             lambda: (f"{p['turret_kills']} kills {_MIDDOT} "
                      f"{p['turret_takedowns']} takedowns"), "pair")
    out.when(p, ("dragon_kills", "baron_kills"), "objective_dance",
             lambda: (f"drakes {p['dragon_kills']} {_MIDDOT} "
                      f"baron {p['baron_kills']}"), "pair")
    out.when(p, ("first_blood_kill",), "first_blood_flag",
             lambda: "1" if p["first_blood_kill"] else "0", "numeric")
    out.when(p, ("first_tower_kill",), "first_tower_flag",
             lambda: "1" if p["first_tower_kill"] else "0", "numeric")
    out.when(p, ("total_minions_killed", "neutral_minions_killed"), "cs_total",
             lambda: (f"{p['total_minions_killed']} + "
                      f"{p['neutral_minions_killed']} jg"), "pair")
    out.when(p, ("gold_earned",), "gold_earned_total",
             lambda: str(p["gold_earned"]), "numeric")
    out.when(p, ("longest_time_alive",), "longest_alive_s",
             lambda: str(p["longest_time_alive"]), "duration_s")

    # Item slots 0-6 - final build
    for slot in range(7):
        iid = p.get(f"item{slot}")
        if iid and iid > 0:
            out.add(f"item_slot_{slot}", str(iid), "numeric")
    for rune_key in ("rune_keystone_id", "rune_primary_style"):
        if p.get(rune_key):
            out.add(rune_key, str(p[rune_key]), "numeric")


def _snapshots(out: _Rows, src_conn: sqlite3.Connection, mid: str,
               pid: int) -> None:
    """Add the 10- and 15-minute frame snapshots."""
    # (milestone, target ms, ((key, frame column, value suffix), ...))
    want = (
        ("10min_mark", 600_000, (("cs_at_10", 5, " CS"), ("gold_at_10", 2, ""),
                                 ("xp_at_10", 3, ""), ("level_at_10", 4, ""))),
        ("15min_mark", 900_000, (("cs_at_15", 5, " CS"), ("gold_at_15", 2, ""))),
    )
    for milestone, target_ms, keys in want:
        frame = _nearest_frame(src_conn, mid, pid, target_ms)
        if not frame or frame[0] is None:
            continue
        for key, col, suffix in keys:
            if frame[col] is not None:
                out.add(key, f"{frame[col]}{suffix}", "numeric", milestone,
                        frame[0] // 1000)


def _first_events(out: _Rows, src_conn: sqlite3.Connection, mid: str,
                  pid: int, team_id: int) -> None:
    """Add the first blood and first tower timestamps and ownership."""
    fb = src_conn.execute(
        "SELECT timestamp_ms, killer_id, victim_id FROM timeline_events "
        "WHERE match_id=? AND event_type='CHAMPION_KILL' "
        "AND timestamp_ms IS NOT NULL "
        "ORDER BY timestamp_ms ASC LIMIT 1",
        (mid,),
    ).fetchone()
    if fb:
        fb_s = fb[0] // 1000
        out.add("first_blood_time_s", str(fb_s), "duration_s", "first_blood",
                fb_s)
        out.add("first_blood_self", "1" if fb[1] == pid else "0", "numeric",
                "first_blood", fb_s)

    ft = src_conn.execute(
        "SELECT timestamp_ms, team_id FROM timeline_events "
        "WHERE match_id=? AND event_type='BUILDING_KILL' "
        "AND building_type='TOWER_BUILDING' AND timestamp_ms IS NOT NULL "
        "ORDER BY timestamp_ms ASC LIMIT 1",
        (mid,),
    ).fetchone()
    if ft:
        ft_s = ft[0] // 1000
        out.add("first_tower_time_s", str(ft_s), "duration_s", "first_tower",
                ft_s)
        took = _took_first_tower(ft[1], team_id)
        if took is not None:
            out.add("first_tower_self_team", str(took), "numeric",
                    "first_tower", ft_s)


def retrofill_match(src_conn: sqlite3.Connection, match: dict) -> int:
    """Emit metrics for a single match. Returns the rows recorded for it.

    Every row is staged first; the recorder sees them only after the whole
    match was read, so an exception part-way records nothing (S144-T-2888).
    """
    mid = match["match_id"]
    champ = match["tracked_champion_name"]
    team_id = match["tracked_team_id"]
    if not isinstance(mid, str) or not mid:
        return 0

    pid = _find_tracked_pid(src_conn, mid, champ, team_id)
    if pid is None:
        return 0
    p = _tracked_row(src_conn, mid, pid)
    if p is None:
        return 0

    # Team totals (kills + dmg) - needed for KP + dmg share
    team_kills, team_dmg = src_conn.execute(
        "SELECT SUM(kills), SUM(total_damage_dealt_to_champs) FROM participants "
        "WHERE match_id=? AND team_id=?",
        (mid, team_id),
    ).fetchone()

    out = _Rows(match["game_duration_s"])
    _final_state(out, p, team_kills or 0, team_dmg or 0)
    _snapshots(out, src_conn, mid, pid)
    _first_events(out, src_conn, mid, pid, team_id)

    base = {"match_id": mid, "session_id": None, "champion": champ,
            "mode": _mode_for_queue(match["queue_id"])}
    for row in out.rows:
        recorder.record(**base, **row)
    return len(out.rows)


def iter_matches(conn: sqlite3.Connection, limit: int | None,
                 match_id: str | None) -> Iterator[dict]:
    """Yield the source matches the retrofill can read, newest first.

    Yields:
        One dict per match: match_id, tracked champion and team, duration,
        queue id.

    """
    q = (
        "SELECT match_id, tracked_champion_name, tracked_team_id, "
        "game_duration_s, queue_id FROM matches WHERE has_stats=1 AND has_timeline=1 "
        "AND tracked_champion_name IS NOT NULL AND tracked_team_id IS NOT NULL"
    )
    params: list = []
    if match_id:
        q += " AND match_id=?"
        params.append(match_id)
    q += " ORDER BY game_end_ts DESC"
    if limit is not None:
        q += " LIMIT ?"
        params.append(limit)
    for row in conn.execute(q, params):
        yield {
            "match_id": row[0],
            "tracked_champion_name": row[1],
            "tracked_team_id": row[2],
            "game_duration_s": row[3],
            "queue_id": row[4],
        }


def repair(src_conn: sqlite3.Connection) -> tuple[int, int]:
    """Re-derive the columns earlier runs wrote wrong (S144-T-2892).

    first_tower_self_team is recomputed from the source event; `mode` "sr"
    is relabelled only when the match's queue maps outside the SR family.
    A match absent from the source is left alone. Returns (flags fixed,
    rows relabelled); a second run returns (0, 0).
    """
    dst = sqlite3.connect(METRICS_DB)
    fixed = relabelled = 0
    try:
        with dst:
            for (mid,) in dst.execute(
                    "SELECT DISTINCT match_id FROM match_metrics "
                    "WHERE metric_key='first_tower_self_team'").fetchall():
                want = _repaired_flag(src_conn, mid)
                if want is None:
                    continue
                fixed += dst.execute(
                    "UPDATE match_metrics SET metric_value=? WHERE match_id=? "
                    "AND metric_key='first_tower_self_team' AND metric_value<>?",
                    (want, mid, want)).rowcount
            for (mid,) in dst.execute(
                    "SELECT DISTINCT match_id FROM match_metrics "
                    "WHERE mode='sr'").fetchall():
                row = src_conn.execute(
                    "SELECT queue_id FROM matches WHERE match_id=?",
                    (mid,)).fetchone()
                if row is None:
                    continue
                mode = _mode_for_queue(row[0])
                if mode in _SR_MODES:
                    continue
                relabelled += dst.execute(
                    "UPDATE match_metrics SET mode=? WHERE match_id=? AND mode='sr'",
                    (mode, mid)).rowcount
    finally:
        dst.close()
    return fixed, relabelled


def _repaired_flag(src_conn: sqlite3.Connection, mid: str) -> str | None:
    """Return the correct first_tower_self_team value, None if unknown."""
    team = src_conn.execute(
        "SELECT tracked_team_id FROM matches WHERE match_id=?", (mid,)).fetchone()
    ft = src_conn.execute(
        "SELECT team_id FROM timeline_events WHERE match_id=? "
        "AND event_type='BUILDING_KILL' AND building_type='TOWER_BUILDING' "
        "AND timestamp_ms IS NOT NULL ORDER BY timestamp_ms ASC LIMIT 1",
        (mid,)).fetchone()
    if team is None or ft is None:
        return None
    took = _took_first_tower(ft[0], team[0])
    return None if took is None else str(took)


def _positive_int(text: str) -> int:
    """Parse a --limit value: a whole number of at least 1 (S144-T-2890).

    Raises:
        argparse.ArgumentTypeError: the text is not a whole number >= 1.

    """
    try:
        value = int(text)
    except ValueError:
        msg = f"not a whole number: {text!r}"
        raise argparse.ArgumentTypeError(msg) from None
    if value < 1:
        msg = f"must be at least 1, got {value}"
        raise argparse.ArgumentTypeError(msg)
    return value


def _open_source() -> sqlite3.Connection:
    """Open the source DB read-only; exit 2 when it cannot be read."""
    if not REWIND_DB.is_file():
        _abort(f"source DB not found: {REWIND_DB}", 2)
    try:
        src = sqlite3.connect(_ro_uri(REWIND_DB), uri=True)
    except sqlite3.Error as exc:
        _abort(f"source DB unreadable: {type(exc).__name__}: {exc}", 2)
    try:
        src.execute("SELECT 1 FROM matches LIMIT 1").fetchall()
    except sqlite3.Error as exc:
        src.close()
        _abort(f"source DB unreadable: {type(exc).__name__}: {exc}", 2)
    return src


def _abort(message: str, code: int) -> NoReturn:
    """Print one ABORT line on stderr and exit with `code`."""
    print(f"ABORT: {message}", file=sys.stderr)
    sys.exit(code)


def _fill(src: sqlite3.Connection, args: argparse.Namespace) -> tuple[int, int, int]:
    """Run the fill loop; return (processed, skipped, rows written)."""
    processed = skipped = total_rows = 0
    for m in iter_matches(src, args.limit, args.match):
        if not args.force and _already_processed(m["match_id"]):
            skipped += 1
            continue
        try:
            retrofill_match(src, m)
            total_rows += recorder.flush()
            processed += 1
            if processed % 25 == 0:
                print(f"  ...processed {processed}  (+{total_rows} rows so far)")
        except Exception as exc:  # noqa: BLE001
            print(f"  ! {m['match_id']}: {type(exc).__name__}: {exc}")
    return processed, skipped, total_rows


def main() -> None:
    """CLI entry point; see the module docstring for flags and exit codes."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=_positive_int, default=None)
    ap.add_argument("--match", type=str, default=None)
    ap.add_argument("--force", action="store_true",
                    help="Re-process already-filled matches.")
    ap.add_argument("--repair", action="store_true",
                    help="Re-derive first_tower_self_team and mode of rows "
                         "earlier runs wrote, then exit.")
    args = ap.parse_args()

    print(f"Source: {REWIND_DB}")
    print(f"Target: {METRICS_DB}")

    ok, msg = integrity_check()
    print(f"target integrity: {ok} ({msg})")
    if not ok:
        _abort("target DB failed integrity check", 2)
    print(f"target rows before: {row_count()}\n")

    src = _open_source()
    try:
        if args.repair:
            fixed, relabelled = repair(src)
            print(f"first_tower_self_team fixed: {fixed}\n"
                  f"mode relabelled: {relabelled}")
            return
        processed, skipped, total_rows = _fill(src, args)
    finally:
        src.close()

    try:
        total_rows += recorder.flush()  # rows a failed flush re-queued
    except sqlite3.Error as exc:
        _abort(f"final flush failed: {type(exc).__name__}: {exc}", 1)

    print()
    print(f"processed: {processed}")
    print(f"skipped (already filled): {skipped}")
    print(f"rows written: {total_rows}")
    print(f"target rows after: {row_count()}")


if __name__ == "__main__":
    main()
