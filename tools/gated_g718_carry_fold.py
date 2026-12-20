"""gated_g718_carry_fold.py - G7-18 read-only preview of the ORUN5 grade fold.

G7-18 (docs/LIVE_GAME_GATED_SYNC.md GATE 7) files the live default-ON flip of
``assume_carry_share_grade`` (``core/post_game_rubric.py`` ``compute_role_grade``)
as "pass True at the 3 callers", with the EYEBALL predicate "a high gold-share /
high-KP carry game shows a >= grade vs OFF".

WHY THE ROW AS FILED IS INERT. The fold reads ``gold_share_pct`` and ``kp_pct``
from ``stats`` (fail-soft 0.0), and ``_component_score`` returns 0.0 for a raw
0, so the fold adds 0.0. None of the 3 callers puts either key in its stats
dict (``dashboard/routes_post_game_rubric.py`` ``_build``,
``scripts/postmortem_analyze.py``, ``core/precomputed_replay_narrative.py``),
so passing True alone changes no total_score and no letter. The filed ">="
predicate then PASSES on equality - a vacuous pass. This tool measures it.

THREE GRADES PER GAME, from the stats dict the route itself builds
(``routes_post_game_rubric._fetch_match_and_row``, imported, not restated):
  off       compute_role_grade(stats, role)                         (live today)
  as_filed  same stats, assume_carry_share_grade=True               (the row)
  fed       stats + gold_share_pct + kp_pct, assume_carry_share_grade=True
gold_share_pct = 100 * operator gold_earned / team gold_earned; kp_pct =
100 * (kills + assists) / team kills (``scripts/build_carry_benchmarks.py``
definition), team = participants sharing the operator's team_id. Every
gold / kills / assists cell is read through the route's own ``_count`` and
floored at 0, so a TEXT, negative or infinite cell counts 0 (never a
traceback, a share past 100 percent or a NaN). Either share is None (and left
out of ``fed``) when its team total is 0 or the operator has no team_id.

PREDICATE (stated in the G7-18 row before any game):
  INERT       every graded game has as_filed == off (the row as filed moves
              nothing; expected until a caller feeds the two keys).
  LOWERED     some fed grade is BELOW off (monotonic contract broken) -> exit 3.
Exit 0 = report produced and no fed grade lowered; 1 = no gradable game (or
--match-id not found / no operator row); 2 = db or operator state absent, the
db unreadable (``DB_ERROR``: corrupt, wrong schema, or a lone WAL sidecar), or
a usage error (an empty ``--match-id``); 3 = LOWERED. Output is strict JSON.

READ-ONLY: sqlite ``mode=ro`` on a percent-encoded URI (a '#' or '%' in the
checkout path opens the right file), ``immutable=1`` when no sidecar is
present, because a plain read-only open of a WAL database (rewind_history.db
runs WAL) CREATES ``-wal`` / ``-shm`` beside it and leaves them. Corpus mode
prints aggregates only, never a match id or player id. ``--match-id`` (stripped
like the route strips it) prints that one game's three grades for the in-game
drain to hold against the rendered post-game dial.

USAGE (from a worktree it reads the MAIN checkout's data/)
    python tools/gated_g718_carry_fold.py
    python tools/gated_g718_carry_fold.py --all-modes --json
    python tools/gated_g718_carry_fold.py --match-id <id>
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import statistics
import sys
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core.post_game_rubric import compute_role_grade  # noqa: E402
from dashboard._context import _ro_uri as _encoded_ro_uri  # noqa: E402
from dashboard.routes_post_game_rubric import _count, _fetch_match_and_row  # noqa: E402
from tools.gated_frame_readback import main_checkout  # noqa: E402

DB_REL = Path("data") / "rewind_history.db"
STATE_REL = Path("data") / "rewind_catchup.state.json"
GRADE_ORDER = ("D", "C", "B", "A", "S", "S+")


def data_root(root: Path = _ROOT) -> Path:
    """The MAIN checkout when run from a linked worktree, else ``root``."""
    return main_checkout(root) or root


def ro_uri(db: Path) -> str | None:
    """Return a read-only sqlite URI for ``db`` that creates no file, or None.

    Percent-encoded by ``dashboard._context._ro_uri`` (an f-string
    ``file:{path}`` let a '#' end the path and a '%41' decode). With no
    ``-wal`` / ``-shm`` / ``-journal`` beside the db it is read
    ``immutable=1``: a plain ``mode=ro`` open of a WAL database CREATES both
    WAL sidecars and leaves them (measured). With both WAL sidecars (a live
    writer, or a crash) or a rollback journal present the plain read-only
    open is used, so it sees the WAL content and refuses a hot journal. A
    lone ``-wal`` or ``-shm`` would make the plain open create its partner,
    so it is refused (None) rather than written.
    """
    path = Path(db).resolve()
    wal, shm, journal = (Path(f"{path}{s}").exists() for s in ("-wal", "-shm", "-journal"))
    if wal != shm:
        return None
    uri = _encoded_ro_uri(path)
    return uri if (wal or journal) else uri + "&immutable=1"


def _dump(obj: object, indent: int | None = None) -> str:
    """Strict JSON: a NaN or inf raises instead of printing a non-JSON token."""
    return json.dumps(obj, indent=indent, allow_nan=False)


def load_puuids(state_path: Path) -> tuple[str, ...]:
    """Return (current, stale) operator ids from the rewind state file; () when absent.

    ValueError covers a JSONDecodeError and an int past the digit limit;
    RecursionError a too-deep document. Each reads as an absent state. A UTF-8
    byte order mark is dropped, as the rubric route drops it.
    """
    try:
        data = json.loads(state_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        return ()
    if not isinstance(data, dict):
        return ()
    cur = data.get("puuid") or data.get("current_puuid")
    stale = data.get("stale_puuid")
    return tuple(p for p in (cur, stale) if isinstance(p, str) and p)


def route_stats(row: dict) -> dict:
    """Return the exact stats dict the route's ``_build`` makes from its row."""
    return {
        "kills": row["kills"],
        "deaths": row["deaths"],
        "assists": row["assists"],
        "cs": row["cs"],
        "game_time_s": row["game_duration_s"],
        "vision_score": row["vision_score"],
        "damage_dealt_to_champions": row["damage_dealt_to_champions"],
        "obj_participation_pct": row["obj_participation_pct"],
    }


def team_shares(conn: sqlite3.Connection, match_id: str,
                puuid: str) -> tuple[float | None, float | None]:
    """(gold_share_pct, kp_pct) for ``puuid`` in ``match_id``; None per axis on a 0 total.

    The team totals are summed HERE over the same per-cell reading as the
    operator's own cells (``_amount``), not by SQL ``SUM``, which would read a
    TEXT cell differently from the operator's own value. A NULL team_id joins
    no team, so both axes are None.
    """
    me = conn.execute(
        "SELECT team_id, gold_earned, kills, assists FROM participants "
        "WHERE match_id=? AND puuid=? LIMIT 1", (match_id, puuid)).fetchone()
    if me is None:
        return None, None
    team = conn.execute(
        "SELECT gold_earned, kills FROM participants WHERE match_id=? AND team_id=?",
        (match_id, me[0])).fetchall()
    team_gold = sum(_amount(r[0]) for r in team)
    team_kills = sum(_amount(r[1]) for r in team)
    gold = 100.0 * _amount(me[1]) / team_gold if team_gold else None
    kp = 100.0 * (_amount(me[2]) + _amount(me[3])) / team_kills if team_kills else None
    return gold, kp


def _amount(value: object) -> int:
    """One gold / kills / assists cell as the route counts it, floored at 0."""
    return max(0, _count(value))


def grade_three(stats: dict, role: str, gold_share: float | None,
                kp: float | None) -> dict[str, dict[str, Any]]:
    """The off / as_filed / fed grades of one game (total_score + letter)."""
    fed_stats = dict(stats)
    if gold_share is not None:
        fed_stats["gold_share_pct"] = gold_share
    if kp is not None:
        fed_stats["kp_pct"] = kp
    out = {}
    for name, s, flag in (("off", stats, False), ("as_filed", stats, True),
                          ("fed", fed_stats, True)):
        r = compute_role_grade(s, role, assume_carry_share_grade=flag)
        out[name] = {"total_score": round(r["total_score"], 3),
                     "grade": r["percentile_grade"]}
    return out


def grade_match(conn: sqlite3.Connection, match_id: str,
                puuids: tuple[str, ...]) -> dict | None:
    """Three grades for one match, or None when the match or operator row is absent."""
    exists, row = _fetch_match_and_row(conn, match_id, puuids)
    if not exists or row is None:
        return None
    gold, kp = team_shares(conn, match_id, row["puuid"])
    grades = grade_three(route_stats(row), row["team_position"], gold, kp)
    grades["role"] = row["team_position"] or ""
    grades["gold_share_pct"] = None if gold is None else round(gold, 1)
    grades["kp_pct"] = None if kp is None else round(kp, 1)
    return grades


def summarize(results: list[dict]) -> dict[str, Any]:
    """Aggregate verdict over graded games (no ids)."""
    n = len(results)
    as_filed_moved = sum(1 for r in results
                         if r["as_filed"]["total_score"] != r["off"]["total_score"]
                         or r["as_filed"]["grade"] != r["off"]["grade"])
    deltas = [r["fed"]["total_score"] - r["off"]["total_score"] for r in results]
    lowered = sum(1 for d in deltas if d < 0)
    letter_up = sum(1 for r in results
                    if GRADE_ORDER.index(r["fed"]["grade"]) > GRADE_ORDER.index(r["off"]["grade"]))
    letters_off = {g: sum(1 for r in results if r["off"]["grade"] == g) for g in GRADE_ORDER}
    letters_fed = {g: sum(1 for r in results if r["fed"]["grade"] == g) for g in GRADE_ORDER}
    return {
        "games": n,
        "as_filed_moved": as_filed_moved,
        "inert": n > 0 and as_filed_moved == 0,
        "fed_raised": sum(1 for d in deltas if d > 0),
        "fed_unchanged": sum(1 for d in deltas if d == 0),
        "fed_lowered": lowered,
        "fed_letter_up": letter_up,
        "fed_delta_mean": round(statistics.fmean(deltas), 2) if deltas else None,
        "fed_delta_max": round(max(deltas), 2) if deltas else None,
        "letters_off": letters_off,
        "letters_fed": letters_fed,
        "no_gold_share": sum(1 for r in results if r["gold_share_pct"] is None),
        "no_kp": sum(1 for r in results if r["kp_pct"] is None),
    }


def corpus_match_ids(conn: sqlite3.Connection, all_modes: bool) -> list[str]:
    sql = "SELECT match_id FROM matches"
    if not all_modes:
        sql += " WHERE map_id = 11 AND game_mode = 'CLASSIC'"
    return [r[0] for r in conn.execute(sql + " ORDER BY match_id")]


def _verdict(summary: dict) -> str:
    if summary["fed_lowered"]:
        return "LOWERED"
    if not summary["games"]:
        return "EMPTY"
    return "INERT" if summary["inert"] else "MOVES_AS_FILED"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", type=Path, default=None,
                    help="checkout whose data/ is read (default: the main checkout)")
    ap.add_argument("--match-id", default=None, help="grade one game only")
    ap.add_argument("--all-modes", action="store_true",
                    help="include non-SR games (default: map 11 CLASSIC only)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    match_id = None
    if args.match_id is not None:
        # The route strips its match_id; an empty one is a usage error here,
        # never a silent fall-through into a corpus run.
        match_id = args.match_id.strip()
        if not match_id:
            ap.error("--match-id must name a game")

    root = args.root or data_root()
    db, state = root / DB_REL, root / STATE_REL
    puuids = load_puuids(state)
    if not db.is_file() or not puuids:
        print(_dump({"verdict": "ABSENT", "db": db.is_file(), "state": bool(puuids)}))
        return 2
    uri = ro_uri(db)
    if uri is None:
        print(_dump({"verdict": "DB_ERROR", "error": "lone WAL sidecar"}))
        return 2
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=2.0)
        try:
            if match_id is not None:
                one = grade_match(conn, match_id, puuids)
            else:
                results = [r for r in (grade_match(conn, m, puuids)
                                       for m in corpus_match_ids(conn, args.all_modes))
                           if r is not None]
        finally:
            conn.close()
    except sqlite3.Error as exc:
        # The type only: a sqlite message can carry a path or a column name.
        print(_dump({"verdict": "DB_ERROR", "error": type(exc).__name__}))
        return 2
    if match_id is not None:
        if one is None:
            print(_dump({"verdict": "NOT_FOUND"}))
            return 1
        lowered = one["fed"]["total_score"] < one["off"]["total_score"]
        one["verdict"] = "LOWERED" if lowered else (
            "INERT" if one["as_filed"] == one["off"] else "MOVES_AS_FILED")
        print(_dump(one, indent=None if args.json else 2))
        return 3 if lowered else 0
    summary = summarize(results)
    summary["verdict"] = _verdict(summary)
    summary["scope"] = "all modes" if args.all_modes else "map 11 CLASSIC"
    if args.json:
        print(_dump(summary))
    else:
        for k, v in summary.items():
            print(f"{k}: {v}")
    if summary["verdict"] == "LOWERED":
        return 3
    return 1 if summary["verdict"] == "EMPTY" else 0


if __name__ == "__main__":
    raise SystemExit(main())
