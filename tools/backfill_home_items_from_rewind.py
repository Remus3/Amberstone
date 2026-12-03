"""One-shot backfill: fill Home Recent build items into pre-ingest
match_history rows from rewind_history.db (A7, HOME_QA 2026-07-04).

Pre-LCU-ingest rows carry ``items == []`` and render hatched empty slots.
This stamps the operator's 6 build-slot items (+ queueId, so mode_subtype
also lights up) from rewind_history.db, which holds full per-participant
Match-V5 data for ~2954 tracked matches.

STRICT JOIN (safety). match_history gap rows have no match_id and mostly
game_id=0, so the only rewind key is fuzzy: (champion, timestamp-window).
The join-quality probe (2026-07-04) found a 10-min window gives 22
unambiguous vs 1 ambiguous; a 30-min window is WORSE (9 ambiguous). So this
tool stamps ONLY when EXACTLY ONE rewind match falls in the tight window;
ambiguous (>1) and no-match rows keep the honest empty placeholder. A
wrong-item backfill would be fabricated data - worse than an empty slot.

- Precise: stamps the KNOWN gap-row id (reuses the vetted
  dashboard.routes_last_match._stamp_row), not the ingest endpoint's
  timestamp-window row resolution.
- Idempotent: only rows lacking ``lcu_match_detail`` are discovered, so a
  re-run stamps nothing already done.
- WAL-safe: single UPDATE per row with busy_timeout=5000; SQLite serializes
  the commit against the running app's writer. All-or-nothing: the one
  commit is after the loop, so a failure mid-run stamps no row.
- One-to-one (S144-T-2053): a rewind match that is the unique candidate of
  TWO gap rows stamps neither ("contested"), and one whose game id is
  already on another match_history row stamps nothing ("already_claimed"),
  nor does a gap row whose own non-zero game_id names a different game
  ("id_mismatch").
  Uniqueness per gap row alone let one game's items land on two rows.
- A blank champion never joins (S144-T-2054): a gap row with no champion
  would otherwise match every rewind row whose tracked name is NULL.
- Read-only by construction: the rewind DB, and the match DB on a dry run,
  open through a percent-encoded file: URI with mode=ro (S144-T-2055,
  S144-T-2057), so a '#', '%' or '?' in the path cannot drop mode=ro.

CLI is DRY-RUN by default; pass --apply to write.

Usage:
    python tools/backfill_home_items_from_rewind.py            # dry run
    python tools/backfill_home_items_from_rewind.py --apply    # write
"""
from __future__ import annotations

import argparse
import contextlib
import math
import numbers
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


def _parse_ts(ts: str) -> float | None:
    try:
        return datetime.strptime(ts, "%Y-%m-%d %H:%M:%S").timestamp()
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _game_id_from_match_id(match_id: str) -> int:
    # rewind match_id shape "NA1_5592802194"
    try:
        return int(str(match_id).split("_")[-1])
    except (TypeError, ValueError):
        return 0


def _champ_key(name) -> str:
    """Join key for a champion name: stripped, lower-cased; "" = blank."""
    return name.strip().lower() if isinstance(name, str) else ""


def _ro_uri(path: Path) -> str:
    """Percent-encoded read-only URI: a '#', '%' or '?' in the path is data,
    never a fragment, an escape or a second query (S144-T-2055)."""
    return Path(path).absolute().as_uri() + "?mode=ro"


def _check_window(window_s) -> None:
    if isinstance(window_s, bool) or not isinstance(window_s, numbers.Real):
        raise TypeError(
            f"window_s must be a real number, not {type(window_s).__name__}")
    if not math.isfinite(window_s) or window_s < 0:
        raise ValueError(
            f"window_s must be finite and >= 0, got {window_s!r}")


def _coerce_item(value) -> int | None:
    """One item slot -> its id. NULL is an empty slot (0); a non-negative
    whole number is kept; anything else (text, a fraction, a negative, a
    bool, a non-finite float) is None, never truncated into a real id."""
    if value is None:
        return 0
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, float):
        if math.isfinite(value) and value >= 0 and value.is_integer():
            return int(value)
    return None


def _end_seconds(game_end_ts, game_creation_ts) -> float | None:
    """Epoch seconds of a rewind match (end, else creation); None when
    neither is a usable number."""
    for raw in (game_end_ts, game_creation_ts):
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            continue
        if raw and math.isfinite(raw):
            return raw / 1000.0
    return None


def _load_rewind_by_champ(rconn: sqlite3.Connection) -> dict:
    """champion key -> list of (match_id, queue_id, end_ts_s,
    tracked_champion_id). A row with no usable timestamp is left out; a
    blank name lands under "", which backfill() never looks up."""
    out: dict[str, list] = {}
    cur = rconn.execute(
        "SELECT match_id, queue_id, game_creation_ts, game_end_ts, "
        "       tracked_champion_id, tracked_champion_name FROM matches"
    )
    for mid, qid, gc, ge, tcid, tcname in cur:
        key = _champ_key(tcname)
        end_s = _end_seconds(ge, gc)
        if end_s is None:
            continue
        out.setdefault(key, []).append((mid, qid, end_s, tcid))
    return out


def _rewind_items(rconn: sqlite3.Connection, match_id: str,
                  champion_id) -> dict | None:
    """The operator's participant row (by tracked champion_id) -> item ids
    + puuid + win. None if not uniquely resolvable or an item slot is not
    a whole non-negative number."""
    rows = rconn.execute(
        "SELECT puuid, champion_id, win, item0, item1, item2, item3, "
        "       item4, item5, item6 FROM participants "
        "WHERE match_id=? AND champion_id=?",
        (match_id, champion_id),
    ).fetchall()
    if len(rows) != 1:
        return None  # 0 or a mirror -> cannot disambiguate, skip
    puuid, cid, win, *raw_items = rows[0]
    items = [_coerce_item(x) for x in raw_items]  # item0..item6 (7)
    if any(i is None for i in items):
        return None
    return {
        "puuid": puuid,
        "champion_id": cid,
        "win": bool(win),
        "items": items,
    }


def _synth_detail(match_id: str, queue_id, rec: dict) -> dict:
    items = rec["items"]
    stats = {f"item{i}": items[i] for i in range(min(len(items), 7))}
    stats["win"] = rec["win"]
    return {
        "gameId": _game_id_from_match_id(match_id),
        "queueId": int(queue_id or 0),
        "participantIdentities": [
            {"participantId": 1, "player": {"puuid": rec["puuid"]}},
        ],
        "participants": [
            {"participantId": 1, "championId": rec["champion_id"],
             "stats": stats},
        ],
        "_source": "rewind_backfill",
    }


def backfill(match_db_path, rewind_db_path, window_s: float = 600,
             dry_run: bool = False) -> dict:
    """Stamp rewind build items into unambiguous pre-ingest gap rows.

    Returns a report: stamped / ambiguous / contested / already_claimed /
    id_mismatch / no_match / unparseable_ts counts + a per-row ``details`` list
    (champion, timestamp, verdict, match_id). ``window_s`` must be a
    finite real >= 0 (TypeError / ValueError otherwise). A sqlite error
    propagates after both connections are closed; nothing is committed."""
    from dashboard.routes_last_match import _stamp_row

    _check_window(window_s)
    match_db_path = Path(match_db_path)
    rewind_db_path = Path(rewind_db_path)
    report = {"stamped": 0, "ambiguous": 0, "contested": 0,
              "already_claimed": 0, "id_mismatch": 0, "no_match": 0,
              "unparseable_ts": 0, "details": []}
    if not match_db_path.exists() or not rewind_db_path.exists():
        report["error"] = "missing db"
        return report

    with contextlib.ExitStack() as stack:
        rconn = sqlite3.connect(_ro_uri(rewind_db_path), uri=True)
        stack.callback(rconn.close)
        if dry_run:
            mconn = sqlite3.connect(_ro_uri(match_db_path), uri=True)
        else:
            mconn = sqlite3.connect(str(match_db_path))
        stack.callback(mconn.close)
        mconn.execute("PRAGMA busy_timeout = 5000")

        by_champ = _load_rewind_by_champ(rconn)
        gap = mconn.execute(
            "SELECT id, timestamp, mode, champion, raw_data, game_id "
            "FROM matches "
            "WHERE mode != 'TFT' AND (raw_data IS NULL OR "
            "raw_data NOT LIKE '%lcu_match_detail%')"
        ).fetchall()
        # game id -> the row ids already carrying it
        claimed: dict = {}
        for row_id, gid in mconn.execute(
                "SELECT id, game_id FROM matches WHERE game_id > 0"):
            claimed.setdefault(gid, set()).add(row_id)

        # Pass 1: each gap row's verdict from its own window.
        pending = []
        for rid, ts, _mode, champ, raw, own_gid in gap:
            t = _parse_ts(ts)
            if t is None:
                report["unparseable_ts"] += 1
                continue
            key = _champ_key(champ)
            if not key:
                report["no_match"] += 1
                report["details"].append(
                    {"id": rid, "champion": champ, "timestamp": ts,
                     "verdict": "no_champion", "candidates": 0})
                continue
            cands = [c for c in by_champ.get(key, [])
                     if abs(c[2] - t) <= window_s]
            if len(cands) != 1:
                verdict = "ambiguous" if len(cands) > 1 else "no_match"
                report[verdict] += 1
                report["details"].append(
                    {"id": rid, "champion": champ, "timestamp": ts,
                     "verdict": verdict, "candidates": len(cands)})
                continue
            pending.append((rid, ts, champ, raw, own_gid, cands[0]))

        # Pass 2: one rewind match -> at most one row (S144-T-2053).
        uses: dict = {}
        for *_row, cand in pending:
            uses[cand[0]] = uses.get(cand[0], 0) + 1
        for rid, ts, champ, raw, own_gid, cand in pending:
            match_id, queue_id, _end_s, tcid = cand
            gid = _game_id_from_match_id(match_id)
            verdict = None
            if uses[match_id] > 1:
                verdict = "contested"
            elif gid > 0 and claimed.get(gid, set()) - {rid}:
                verdict = "already_claimed"
            elif (isinstance(own_gid, int) and own_gid > 0
                  and own_gid != gid):
                verdict = "id_mismatch"
            if verdict is not None:
                report[verdict] += 1
                report["details"].append(
                    {"id": rid, "champion": champ, "timestamp": ts,
                     "verdict": verdict, "match_id": match_id})
                continue
            rec = _rewind_items(rconn, match_id, tcid)
            if rec is None or not any(rec["items"][:6]):
                report["no_match"] += 1
                report["details"].append(
                    {"id": rid, "champion": champ, "timestamp": ts,
                     "verdict": "no_items", "match_id": match_id})
                continue
            report["stamped"] += 1
            report["details"].append(
                {"id": rid, "champion": champ, "timestamp": ts,
                 "verdict": "stamp", "match_id": match_id,
                 "items": rec["items"][:6]})
            if not dry_run:
                detail = _synth_detail(match_id, queue_id, rec)
                _stamp_row(mconn, rid, raw or "", detail, rec["puuid"])
        if not dry_run:
            mconn.commit()
    return report


def _window_arg(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"not a whole number of seconds: {text!r}") from None
    if value < 0:
        raise argparse.ArgumentTypeError(f"must be >= 0, got {value}")
    return value


def _main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--match-db", default=str(_ROOT / "data" / "match_history.db"))
    ap.add_argument("--rewind-db", default=str(_ROOT / "data" / "rewind_history.db"))
    ap.add_argument("--window", type=_window_arg, default=600,
                    help="timestamp match window in seconds (default 600)")
    ap.add_argument("--apply", action="store_true",
                    help="write the backfill (default is a dry run)")
    args = ap.parse_args(argv)
    mode = "APPLY" if args.apply else "DRY-RUN"
    try:
        report = backfill(args.match_db, args.rewind_db,
                          window_s=args.window, dry_run=not args.apply)
    except (sqlite3.Error, OSError) as exc:
        # One line, no traceback; nothing was committed (S144-T-2057).
        print(f"[{mode}] ERROR: {type(exc).__name__}: {exc}"
              " - nothing written")
        return 1
    print(f"[{mode}] window={args.window}s  stamped={report['stamped']}  "
          f"ambiguous={report['ambiguous']}  "
          f"contested={report['contested']}  "
          f"already_claimed={report['already_claimed']}  "
          f"id_mismatch={report['id_mismatch']}  "
          f"no_match={report['no_match']}  "
          f"unparseable_ts={report['unparseable_ts']}")
    for d in report["details"]:
        if d["verdict"] == "stamp":
            print(f"  STAMP id={d['id']:>5} {d['champion']:<14} {d['timestamp']}"
                  f"  <- {d.get('match_id')}  items={d.get('items')}")
    if report.get("error"):
        print(f"  ERROR: {report['error']}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
