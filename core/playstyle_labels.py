"""core/playstyle_labels.py - deterministic per-champion playstyle labels.

Serves the Haiku-to-ZERO north star (BACKLOG "Playstyle-inference
deterministic labels for the snapshot card"): ZERO API, ZERO LLM. Pure local
SQL + math over the tracked player's OWN stored match history in
data/rewind_history.db, one row per game the player played.

Every label is a SELF-RELATIVE observation - "on this champion you die more
than your own cross-champion norm" - never a global or causal claim. We only
compare a champion's per-game stat means to the player's own baseline; we do
not rank against other players and we do not assert causation ("you play
worse on X"). We report what the stored record shows.

Sibling of core.session_hygiene: same read-only _open_ro() seam (mirrors
``_open_ro`` in core/duration_winrate.py), same laplace/shrink/blend primitives
(core.smoothed_rates), same never-raises contract. The operator corpus is
ARAM-dominant (tracked_lane is 0 for ~all games) so we key on CHAMPION, not
lane; a lane/role split would degenerate to a single bucket. tracked_kp is
stored as an integer percent (0-100); a NULL kp drops that game from the kp
means only, never from the WR / KDA means.

Read-only. Never writes to the db. Never raises - an absent db or empty
corpus returns a well-formed ok payload with a null baseline and no champions.
A db that cannot be opened or queried, or a bad argument, returns the
degraded payload {"ok": False, "source": "unavailable" | "invalid_argument",
"error": <fixed reason>} - never raw exception text, and never an empty
corpus that would read as "no games yet".

Only RESOLVED games count (RM-610, core.resolved_wr.classify): a remake or a
game whose result is unknown is not a playstyle observation, so it enters
neither the WR nor the K/D/A means; "unresolved" counts them. A stored row
whose champion id or K/D/A cannot be read as a non-negative whole number is
skipped and counted in "rows_skipped" (it is never truncated onto a real
value). A kp that is not a finite percent in 0..100 is dropped from the kp
means only, like a NULL kp (S144-T-2291).
"""
from __future__ import annotations

import logging
import math
import os
import sqlite3
from itertools import islice
from pathlib import Path
from typing import Iterable, Optional

from core.resolved_wr import classify, resolution_select
from core.session_hygiene import MAX_QUEUE_IDS, _queue_filter
from core.smoothed_rates import blend, laplace_rate, shrink

log = logging.getLogger("rc.playstyle_labels")

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = _PROJECT_ROOT / "data" / "rewind_history.db"

# A champion below this many games does not surface display WR or labels (the
# fingerprint stays descriptive-only). Mirrors core.session_hygiene.MIN_GAMES.
MIN_GAMES = 5

# A champion mean must deviate from the player's own baseline by at least this
# RELATIVE fraction before a directional label fires. 0.20 == 20%.
REL_THRESHOLD = 0.20

# Coefficient-of-variation cutoffs for the per-champion consistency label,
# computed over the per-game (K+A)/max(1,D) ratio. Below LOW == "consistent",
# at/above HIGH == "high-variance". Between the two: no consistency label.
CV_LOW = 0.35
CV_HIGH = 0.70


def _degraded(source: str, error: str) -> dict:
    """Return the ok=False payload: a fixed reason, never exception text."""
    return {"ok": False, "source": source, "error": error}


# The top of the kill-participation percent scale (tracked_kp is 0..100).
_KP_MAX = 100.0


def _whole(value: object) -> int | None:
    """Return *value* as a non-negative int, else None."""
    # An int (never a bool) or an integral finite float reads; a fraction, a
    # negative, NaN / inf, text, a BLOB or NULL does not (S144-T-2291: int()
    # used to truncate 2.5 to 2 and raise on 'abc' or inf).
    if isinstance(value, bool):
        return None
    if isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            return None
        value = int(value)
    if not isinstance(value, int) or value < 0:
        return None
    return value


def _kp(value: object) -> float | None:
    """Return a kill-participation percent in 0..100 as a float, else None."""
    # None (dropped from the kp means only) for NULL, a bool, text, a BLOB,
    # NaN / inf or a value outside 0..100: one such row used to turn the
    # baseline kp into inf / a skewed mean for every champion (S144-T-2291).
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if not math.isfinite(number) or not 0.0 <= number <= _KP_MAX:
        return None
    return number


def _queue_ids(queue_ids: object) -> tuple[tuple | None, bool]:
    """Return (ids, valid) for the optional queue filter (S144-T-2293)."""
    # None = no filter. An explicit empty iterable stays the documented
    # "matches nothing" filter, (); anything else is validated by
    # core.session_hygiene._queue_filter (ints, never bools, in SQLite's
    # INTEGER range, at most MAX_QUEUE_IDS entries; a str / bytes / mapping
    # is refused rather than iterated one character at a time).
    if queue_ids is None:
        return (None, True)
    if isinstance(queue_ids, (str, bytes, bytearray, dict)):
        return (None, False)
    try:
        items = list(islice(iter(queue_ids), MAX_QUEUE_IDS + 1))
    except TypeError:
        return (None, False)
    if not items:
        return ((), True)
    return _queue_filter(items)


def _open_ro(db_path: Path) -> tuple[sqlite3.Connection | None, str]:
    """Return (conn, source): source is "absent", "unavailable" or "db"."""
    # The URI comes from Path.as_uri() so a '#', '?' or '%' in the path is
    # percent-encoded instead of ending the path or decoding to a different
    # file (S144-T-2290, sibling of S144-T-1086 / S144-T-2114).
    try:
        if not db_path.exists():
            return (None, "absent")
        uri = db_path.resolve().as_uri() + "?mode=ro"
        # The caller closes it (compute_playstyle_labels' finally).
        conn = sqlite3.connect(uri, uri=True)
        return (conn, "db")
    except (sqlite3.Error, OSError, ValueError) as exc:
        log.warning("playstyle_labels open: %s", type(exc).__name__)
        return (None, "unavailable")


def _load_rows(conn: sqlite3.Connection,
               queue_ids: tuple | None) -> tuple[list, int, int]:
    """Return (rows, skipped, unresolved) for the tracked player's games.

    Drops rows with a null kill/death/assist in SQL (cannot fingerprint).
    Each kept item: (champ_id, champ_name, win 1 / 0, kills, deaths,
    assists, kp | None). skipped = rows whose champion id or K/D/A is not a
    usable whole number; unresolved = remakes and unknown results (RM-610).
    queue_ids is a pre-validated tuple (_queue_ids) or None.
    """
    if queue_ids == ():
        return [], 0, 0
    where = ["m.tracked_kills IS NOT NULL", "m.tracked_deaths IS NOT NULL",
             "m.tracked_assists IS NOT NULL"]
    params: list = []
    if queue_ids is not None:
        placeholders = ",".join("?" for _ in queue_ids)
        where.append(f"m.queue_id IN ({placeholders})")
        params.extend(queue_ids)
    sql = ("SELECT m.tracked_champion_id, m.tracked_champion_name, "
           "m.tracked_win, m.tracked_kills, m.tracked_deaths, "
           "m.tracked_assists, m.tracked_kp" + resolution_select(conn, "m")
           + " FROM matches m WHERE " + " AND ".join(where))
    cur = conn.execute(sql, params)
    names = [d[0] for d in cur.description]
    out = []
    skipped = 0
    unresolved = 0
    for raw in cur.fetchall():
        cid = _whole(raw[0])
        k, d, a = _whole(raw[3]), _whole(raw[4]), _whole(raw[5])
        if cid is None or cid == 0 or k is None or d is None or a is None:
            skipped += 1
            continue
        kind = classify(dict(zip(names, raw)))
        if kind not in ("win", "loss"):
            unresolved += 1
            continue
        cname = raw[1] if isinstance(raw[1], str) else ""
        out.append((cid, cname, 1 if kind == "win" else 0, k, d, a,
                    _kp(raw[6])))
    return out, skipped, unresolved


def _mean(values: list) -> Optional[float]:
    return sum(values) / len(values) if values else None


def _kda_ratio(k: int, d: int, a: int) -> float:
    return (k + a) / max(1, d)


def _cv(values: list) -> Optional[float]:
    """Coefficient of variation (sample std / mean) over values.

    None when fewer than 2 values or a non-positive mean (CV is undefined /
    unstable there). Deterministic - not smoothed, it is a spread descriptor.
    """
    if len(values) < 2:
        return None
    m = sum(values) / len(values)
    if m <= 0:
        return None
    var = sum((v - m) ** 2 for v in values) / (len(values) - 1)
    return math.sqrt(var) / m


def _rel_label(tag_hi: str, verdict_hi: str, tag_lo: str, verdict_lo: str,
               basis: str, champ_val: Optional[float],
               base_val: Optional[float], rel: float) -> Optional[dict]:
    """A signed self-relative label, or None when the deviation is within band.

    Fires the HIGH label when champ_val >= base*(1+rel), the LOW label when
    champ_val <= base*(1-rel). Returns None on missing / neutral / zero-base.
    """
    if champ_val is None or base_val is None or base_val <= 0:
        return None
    hi = base_val * (1.0 + rel)
    lo = base_val * (1.0 - rel)
    if champ_val >= hi:
        tag, verdict = tag_hi, verdict_hi
    elif champ_val <= lo:
        tag, verdict = tag_lo, verdict_lo
    else:
        return None
    return {
        "tag": tag,
        "verdict": verdict,
        "basis": basis,
        "value": round(champ_val, 3),
        "baseline": round(base_val, 3),
    }


def _labels_for(champ: dict, baseline: dict, rel: float) -> list:
    """Deterministic self-relative VERDICT labels for one champion bucket.

    Each label compares a champion mean to the player's own cross-champion
    baseline, so the whole set is honest observation, never causal advice.
    """
    labels = []

    death = _rel_label(
        "death-prone", "dies more than your own norm on this champ",
        "death-averse", "survives better than your own norm on this champ",
        "deaths", champ["means"]["deaths"], baseline["deaths"], rel)
    if death:
        labels.append(death)

    kills = _rel_label(
        "kill-focused", "takes more kills than your own norm on this champ",
        "low-kill", "takes fewer kills than your own norm on this champ",
        "kills", champ["means"]["kills"], baseline["kills"], rel)
    if kills:
        labels.append(kills)

    involve = _rel_label(
        "team-involved", "higher kill participation than your own norm here",
        "solo-leaning", "lower kill participation than your own norm here",
        "kp", champ["means"]["kp"], baseline["kp"], rel)
    if involve:
        labels.append(involve)

    cv = champ["kda_cv"]
    if cv is not None:
        if cv >= CV_HIGH:
            labels.append({
                "tag": "high-variance",
                "verdict": "coinflip games - your result swings hard on this champ",
                "basis": "kda_cv", "value": round(cv, 3), "baseline": None,
            })
        elif cv < CV_LOW:
            labels.append({
                "tag": "consistent",
                "verdict": "steady games - low swing in your result on this champ",
                "basis": "kda_cv", "value": round(cv, 3), "baseline": None,
            })
    return labels


def _arguments(db_path: object, min_games: object, rel_threshold: object,
               queue_ids: object,
               conn: object) -> tuple[tuple | None, dict | None]:
    """Return (queue filter, None), or (None, the degraded payload)."""
    # S144-T-2293: a str min_games used to raise, a NaN / negative
    # rel_threshold built a NaN payload or labelled every champion, and a
    # junk conn / db_path raised AttributeError / TypeError.
    bad = None
    if not isinstance(db_path, (str, os.PathLike)):
        bad = "db_path"
    elif (isinstance(min_games, bool) or not isinstance(min_games, int)
            or min_games < 0):
        bad = "min_games"
    elif (isinstance(rel_threshold, bool)
            or not isinstance(rel_threshold, (int, float))
            or not math.isfinite(rel_threshold) or rel_threshold < 0):
        bad = "rel_threshold"
    elif conn is not None and not isinstance(conn, sqlite3.Connection):
        bad = "conn"
    queue_filter, queue_ok = _queue_ids(queue_ids)
    if bad is None and not queue_ok:
        bad = "queue_ids"
    if bad is not None:
        return (None, _degraded("invalid_argument", bad))
    return (queue_filter, None)


def _read_corpus(db_path: Path, queue_ids: tuple | None,
                 conn: sqlite3.Connection | None) -> tuple[list, dict]:
    """Return (rows, counts), or ([], the degraded payload) on a db failure."""
    # counts = {"unresolved": n, "rows_skipped": n}. An injected conn is
    # never closed here; an own read-only handle always is.
    own = conn is None
    if own:
        conn, source = _open_ro(db_path)
        if source == "unavailable":
            return ([], _degraded("unavailable", "open"))
        if conn is None:
            return ([], {"unresolved": 0, "rows_skipped": 0})
    try:
        rows, skipped, unresolved = _load_rows(conn, queue_ids)
    except sqlite3.Error as exc:
        # A missing table, a non-sqlite file or a locked db is not an
        # empty corpus: say so instead of "no games yet".
        log.warning("playstyle_labels query: %s", type(exc).__name__)
        return ([], _degraded("unavailable", "query"))
    finally:
        if own:
            try:
                conn.close()
            except sqlite3.Error:
                pass
    return (rows, {"unresolved": unresolved, "rows_skipped": skipped})


def compute_playstyle_labels(db_path: Path = DEFAULT_DB,
                             min_games: int = MIN_GAMES,
                             rel_threshold: float = REL_THRESHOLD,
                             queue_ids: Optional[Iterable[int]] = None,
                             conn: Optional[sqlite3.Connection] = None) -> dict:
    """Deterministic per-champion playstyle fingerprint over the own corpus.

    min_games: a champion under this games this many games surfaces no display
        WR and no labels (means stay for transparency). rel_threshold: the
        relative deviation from the player's baseline a champion mean must
        clear before a directional label fires. queue_ids: optional queue
        filter (default all; an empty iterable matches nothing). conn:
        optional injected sqlite handle (else a read-only handle to db_path
        is opened + closed; an injected handle is never closed here).

    Never raises. An absent db / empty corpus yields ok=True, n=0, a null
    baseline, and no champions. A bad argument yields the ok=False payload
    with source "invalid_argument" and the argument's name as error; a db
    that cannot be opened or queried yields source "unavailable" (error
    "open" / "query"). n / overall_wins count RESOLVED games only.
    """
    queue_ids, status = _arguments(db_path, min_games, rel_threshold,
                                   queue_ids, conn)
    if status is None:
        rows, status = _read_corpus(Path(db_path), queue_ids, conn)
    if status.get("ok") is False:
        return status

    total_games = len(rows)
    total_wins = sum(r[2] for r in rows)
    overall_wr = laplace_rate(total_wins, total_games)

    # ---- player baseline (cross-champion means) --------------------------
    all_k = [r[3] for r in rows]
    all_d = [r[4] for r in rows]
    all_a = [r[5] for r in rows]
    all_kp = [r[6] for r in rows if r[6] is not None]
    baseline = {
        "kills": _mean(all_k),
        "deaths": _mean(all_d),
        "assists": _mean(all_a),
        "kp": _mean(all_kp),
        "kda_ratio": _mean(list(map(_kda_ratio, all_k, all_d, all_a))),
    }

    # ---- per-champion buckets --------------------------------------------
    buckets: dict = {}
    for cid, cname, win, k, d, a, kp in rows:
        b = buckets.get(cid)
        if b is None:
            b = buckets[cid] = {
                "champion_id": cid, "champion_name": cname,
                "games": 0, "wins": 0,
                "_k": [], "_d": [], "_a": [], "_kp": [], "_ratio": [],
            }
        # Prefer a non-empty name if a later row carries one.
        if not b["champion_name"] and cname:
            b["champion_name"] = cname
        b["games"] += 1
        b["wins"] += win
        b["_k"].append(k)
        b["_d"].append(d)
        b["_a"].append(a)
        if kp is not None:
            b["_kp"].append(kp)
        b["_ratio"].append(_kda_ratio(k, d, a))

    champions = []
    for b in buckets.values():
        g = b["games"]
        w = b["wins"]
        rate = laplace_rate(w, g)
        champ = {
            "champion_id": b["champion_id"],
            "champion_name": b["champion_name"],
            "games": g,
            "wins": w,
            "wr": round(rate, 4) if g >= min_games else None,
            "wr_blended": round(blend(rate, overall_wr, shrink(g)), 4),
            "means": {
                "kills": round(_mean(b["_k"]), 3),
                "deaths": round(_mean(b["_d"]), 3),
                "assists": round(_mean(b["_a"]), 3),
                "kp": (None if not b["_kp"] else round(_mean(b["_kp"]), 3)),
                "kda_ratio": round(_mean(b["_ratio"]), 3),
            },
            "kda_cv": (None if _cv(b["_ratio"]) is None
                       else round(_cv(b["_ratio"]), 3)),
            "labels": [],
        }
        if g >= min_games:
            champ["labels"] = _labels_for(champ, baseline, rel_threshold)
        champions.append(champ)

    # Widest evidence first; stable tie-break on champion id.
    champions.sort(key=lambda c: (-c["games"], c["champion_id"]))

    rounded_baseline = {
        key: (None if val is None else round(val, 3))
        for key, val in baseline.items()
    }

    return {
        "ok": True,
        "n": total_games,
        "min_games": min_games,
        "rel_threshold": rel_threshold,
        "overall_wr": round(overall_wr, 4),
        "overall_wins": total_wins,
        **status,
        "baseline": rounded_baseline,
        "champions": champions,
    }
