"""Home-view builders for the dashboard home page.

Payload-boundary slice of the former monolithic `dashboard.builders`
(AUTONOMOUS_AUDIT spec 4.C, 2026-05-18). Holds the home summary cluster
(`_lcu_build_items`, `_build_home_summary`, `_home_tonight_pick`,
`_home_trends_14d`, `_home_streaks`).

`dashboard.builders` re-exports these names so existing call sites keep
working without churn. Function bodies were extracted byte-verbatim;
behavior is pinned by the dashboard panel snapshot + home tests.

Every reader here is fed bytes RC did not shape on this call: the LCU
end-of-game blob stored in ``matches.raw_data`` and SQLite's dynamically
typed columns. One junk row used to raise out of ``_build_home_summary``
(and ``_lcu_win`` out of the History loader), which the route turns into
a 500 for the WHOLE home page, so each reader now skips or zeroes the bad
cell instead (s144 true-audit, S144-T-2153..2157).
"""
import json
import math
import re
import sqlite3

from core.match_db import league_rows_sql
from dashboard._context import (
    APP_DIR as _APP_DIR,
    DB_CONN_LOCAL as _DB_CONN_LOCAL,
    ro_conn as _ro_conn,
)
from dashboard.builders_lcu_enrich import detail_is_later_game

# Largest id a League item / queue can carry here; past it the value is junk.
_MAX_ID = 2**31 - 1
# Longest digit string read as an id (int() of a 5000-digit one raises).
_MAX_ID_DIGITS = 10
# Longest numeric text cell parsed as a stat.
_MAX_NUM_TEXT = 32
# A stat cell whose magnitude passes this is not a real game number.
_MAX_STAT = 1e12
# Grade order for the week's best grade, S best; anything else ranks last.
_GRADE_RANK = {g: i for i, g in enumerate("SABCDF-")}


def _raw_blob(raw_data: object) -> dict:
    """Return a row's decoded ``raw_data`` blob when it is a JSON object, else {}."""
    if not raw_data or not isinstance(raw_data, (str, bytes, bytearray)):
        return {}
    try:
        rd = json.loads(raw_data)
    except (ValueError, TypeError, RecursionError):
        # ValueError covers a JSON syntax error and a non-UTF-8 blob.
        return {}
    return rd if isinstance(rd, dict) else {}


def _as_id(value: object) -> int:
    """Return ``value`` as a positive int id, or 0 (no id) for junk (S144-T-2154)."""
    if isinstance(value, bool):
        return 0
    if isinstance(value, float):
        if not value.is_integer():
            return 0
        value = int(value)
    elif isinstance(value, str):
        text = value.strip()
        if not (0 < len(text) <= _MAX_ID_DIGITS and text.isascii()
                and text.isdigit()):
            return 0
        value = int(text)
    if not isinstance(value, int) or not 0 <= value <= _MAX_ID:
        return 0
    return value


def _num(value: object) -> float:
    """Return a stat cell as a finite float, 0.0 for NULL or junk (S144-T-2156)."""
    if isinstance(value, str):
        text = value.strip()
        if len(text) > _MAX_NUM_TEXT:
            return 0.0
        try:
            value = float(text)
        except ValueError:
            return 0.0
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0.0
    try:
        out = float(value)
    except OverflowError:
        return 0.0
    if not math.isfinite(out) or abs(out) > _MAX_STAT:
        return 0.0
    return out


def _text(value: object, default: str) -> str:
    """Return a text cell when it is a non-empty str, else ``default`` (S144-T-2157)."""
    return value if isinstance(value, str) and value else default


def _lcu_build_items(raw_data: str | None) -> list[int]:
    """Resolve the operator's 6 build-slot item ids (slots 0-5, trinket
    slot 6 excluded) from a match row's ``raw_data`` blob.

    Deliberate lightweight subset of :func:`_enrich_from_lcu`'s
    puuid -> participantId -> ``stats.itemN`` walk - the home Recent-5
    strip only needs the build items, not the full 10-player roster.
    Returns ``[]`` for matches that predate the s219 LCU-ingest pipeline
    (no ``lcu_match_detail``) or on any structural mismatch - the
    frontend then renders empty placeholder slots. A slot whose value is
    not an item id (a bool, a fraction, a non-digit string, a negative)
    reads as 0, an empty slot (S144-T-2154).
    """
    stats = _lcu_match_stats(raw_data)
    if stats is None:
        return []
    return [_as_id(stats.get(f"item{i}")) for i in range(6)]


# S144-U-930: the match lists' half of S144-U-929. The pre-item-211 ingest
# race stamped the NEXT game's LCU detail on the previous row (measured
# 2026-12-16: 10 of 354 non-TFT rows), so History / Session tinted such a
# row with the other game's result and named it by the other game's mode,
# and Home's Recent strip would show that game's items. A row whose detail
# is a later game (builders_lcu_enrich.detail_is_later_game, the PGR's own
# rule) hands the readers None, so it renders like a pre-ingest row. Any
# other blob, unreadable ones included, comes back as the same object.
def _own_game_raw(raw_data: object, row_ts: object,
                  row_game_time_s: object) -> object:
    """Return a row's raw_data, or None when its LCU detail is a later game."""
    detail = _raw_blob(raw_data).get("lcu_match_detail")
    if detail_is_later_game(detail, row_ts, row_game_time_s):
        return None
    return raw_data


# queueId -> ARAM sub-variant label. The operator's A6 concern (HOME QA
# 2026-07-04) was distinguishing ARAM Classic (q450) from ARAM Mayhem
# (q2400 KIWI); modes with no Classic/Mayhem split (SR / Arena) stay None.
# Derived from the queueId already stored in each ingested row's
# lcu_match_detail blob (probed 2026-07-04: present on every LCU-ingested
# row - 98 Mayhem / 47 Ranked / 2 Draft / 1 event in the live DB), so no
# queue_id column / schema migration is needed. Canonical id list:
# lcu/snapshot_shape.py `_LOBBY_QUEUE_NAMES`.
_QUEUE_SUBTYPE = {
    450: "Classic",
    2400: "Mayhem",
}


def _lcu_queue_subtype(raw_data: str | None) -> str | None:
    """Derive the ARAM sub-variant (Classic vs Mayhem) from the queueId
    inside a row's stored ``lcu_match_detail`` blob. Returns None for
    pre-ingest rows (no blob) and for modes with no sub-variant split."""
    detail = _raw_blob(raw_data).get("lcu_match_detail")
    if not isinstance(detail, dict):
        return None
    return _QUEUE_SUBTYPE.get(_as_id(detail.get("queueId")))


# S144-U-896: a Riot gameMode token as the LCU match detail stores it
# ("CLASSIC", "ARAM", "KIWI", "URF", "CHERRY"): letters, digits and "_" only.
_GAME_MODE_TOKEN = re.compile(r"[A-Za-z0-9_]{1,32}")


def _lcu_game_mode(raw_data: object) -> "str | None":
    """Return the Riot gameMode in a row's LCU detail, trimmed, or None (S144-U-896)."""
    # None for a pre-ingest row, a blob that is not a JSON object, or a value
    # that is not a gameMode token. The match lists read it to name a game RC
    # folded into one of its own modes (KIWI under "ARAM", URF under "BRAWL");
    # the stored mode stays the row's mode.
    detail = _raw_blob(raw_data).get("lcu_match_detail")
    gm = detail.get("gameMode") if isinstance(detail, dict) else None
    if not isinstance(gm, str):
        return None
    gm = gm.strip()
    return gm if _GAME_MODE_TOKEN.fullmatch(gm) else None


def _lcu_match_stats(raw_data: str | None) -> dict | None:
    """Resolve the tracked player's ``stats`` dict from a match row's
    ``raw_data`` blob via the puuid -> participantId -> stats walk that
    :func:`_lcu_build_items` and :func:`_lcu_win` both read.

    Returns ``None`` for rows that predate the s219 LCU-ingest pipeline
    (no ``lcu_match_detail``) or on any structural mismatch, never raises
    (S144-U-897: the History / Session / Home builds catch only sqlite
    errors, so one bad blob used to blank the whole view). Centralises
    the walk so per-stat accessors (win, items, ...) stay consistent.
    A wrong-typed field (a non-object blob, detail, identity, player,
    participant or stats, a non-list roster, a non-str puuid) is a
    mismatch, never a raise (S144-T-2153); an absent stats reads as {}.
    """
    rd = _raw_blob(raw_data)
    lcu_detail = rd.get("lcu_match_detail")
    tracked_puuid = rd.get("tracked_puuid")
    if not isinstance(lcu_detail, dict) or not isinstance(tracked_puuid, str):
        return None
    tracked_puuid = tracked_puuid.strip()
    identities = lcu_detail.get("participantIdentities")
    participants = lcu_detail.get("participants")
    if (not tracked_puuid or not isinstance(identities, list)
            or not isinstance(participants, list)):
        return None
    # S144-U-897: a non-object entry (or player) is skipped, not fatal.
    me_pid = None
    for ident in identities:
        player = ident.get("player") if isinstance(ident, dict) else None
        puuid = player.get("puuid") if isinstance(player, dict) else None
        if isinstance(puuid, str) and puuid.strip() == tracked_puuid:
            me_pid = ident.get("participantId")
            break
    if me_pid is None:
        return None
    for p in participants:
        if isinstance(p, dict) and p.get("participantId") == me_pid:
            stats = p.get("stats")
            if isinstance(stats, dict):
                return stats
            return {} if stats is None else None
    return None


def _lcu_win(raw_data: str | None) -> bool | None:
    """Win/loss of the tracked player for a match row, read from the
    end-of-game ``lcu_match_detail`` already stored in ``raw_data``.

    This is the WIN-CAPTURE keystone source (TODO item 77): match_history.db
    has no win column, but the LCU ingest blob carries ``stats.win`` for
    the tracked player. Returns ``True``/``False`` when resolvable, or
    ``None`` for matches that predate the ingest pipeline (the row then
    renders with no win/loss tint - unknown, not a guessed result).
    Only a real JSON bool is a result: a truthy string such as "false" or
    "Fail" used to read as a WIN (S144-T-2155), so anything else is None.
    """
    stats = _lcu_match_stats(raw_data)
    if not stats:
        return None
    win = stats.get("win")
    return win if isinstance(win, bool) else None


# HOME mode tabs (HOME QA round 1): the only mode values the summary
# filter honors. Anything else (TFT, garbage, empty) -> unfiltered ALL.
_HOME_MODE_FILTERS = frozenset({"SR", "ARAM", "ARENA"})

# Per-tab rewind_history.db queue_id sets for the mode-aware last20
# strip - single source of truth for the BE policy, the FE slice, and
# tests. ARAM policy: auto-enables when rewind carries Mayhem (2400)
# rows; until then an ARAM-filtered L20 would show only classic games
# (Match-V5 403s event modes, so 2400 never lands in rewind today) and
# the strip is served empty instead.
_LAST20_QUEUES: dict[str, tuple[int, ...]] = {
    "SR":    (400, 420, 430, 440, 480, 490),
    "ARAM":  (450, 2400),
    "ARENA": (1700, 1710),
}


def _rewind_has_mayhem(rconn) -> bool:
    """Capability probe: does rewind_history.db carry any ARAM Mayhem
    (queue 2400) rows yet? One cheap SELECT EXISTS per home-summary
    call (20s poll cadence). Fail-soft: missing conn or sqlite error
    reads as False - the ARAM last20 strip stays empty."""
    if rconn is None:
        return False
    try:
        row = rconn.execute(
            "SELECT EXISTS(SELECT 1 FROM matches WHERE queue_id = 2400)"
        ).fetchone()
        return bool(row and row[0])
    except sqlite3.Error:
        return False


def _build_home_summary(mode_filter: str | None = None) -> dict:
    """Aggregate read-only data for the dashboard home view.

    Source of truth: data/match_history.db (live-captured per game,
    today's matches present). rewind_history.db is NOT used here -
    it's stale until the user runs a manual backfill pass.

    Win/loss is not stored on rows - we surface grade (S-F) instead
    as the per-game performance signal.

    ``mode_filter`` (HOME mode tabs, BE half): one of "SR"/"ARAM"/
    "ARENA" scopes recent/today/this_week (and therefore tonight_pick)
    plus trends + streaks to that mode. Anything else, including None,
    keeps today's exact unfiltered behavior. rank + last20 are identity
    reads and are NEVER filtered. The payload echoes the applied filter
    as ``mode_filter`` ("ALL" when unfiltered) for the FE + tests.
    """
    from datetime import datetime, timedelta
    if mode_filter not in _HOME_MODE_FILTERS:
        mode_filter = None
    # Parameterized mode predicate shared by the recent/today/this_week
    # queries below - empty when unfiltered so no-arg SQL stays identical.
    mode_pred = " AND mode = ?" if mode_filter else ""
    mode_args: tuple = (mode_filter,) if mode_filter else ()
    out = {"today": {}, "recent": [], "this_week": []}
    out["mode_filter"] = mode_filter or "ALL"
    # Rank header is assembled up front so it survives the missing-DB early
    # return below - a clean checkout / CI has no match_history.db, but the home
    # payload must always carry a rank field (graceful-unranked when no LCU).
    out["rank"] = _home_rank_identity(_get_lcu_for_rank())
    db_path = _APP_DIR / "data" / "match_history.db"
    conn = _ro_conn(db_path)
    if conn is None:
        out["error"] = "match_history.db missing"
        return out
    try:
        league = league_rows_sql(conn)
        # Recent 3 games (operator ruling 2026-07-04 round 2: 5 -> 3, all
        # mode tabs). TFT is excluded - those rows store the comp
        # name (e.g. "Dark Star Vertical") in the champion column, which
        # renders as a fake "champion" on the home view. Hidden at the
        # read layer; the rows still exist in match_history.db for any
        # downstream consumer that wants TFT-aware aggregation.
        # s218: surface cs + cs_per_min (already in matches schema).
        # `items` + `mode_subtype` come from the lcu_match_detail blob in
        # raw_data (_lcu_build_items, _lcu_queue_subtype; the queueId in
        # that blob splits ARAM Classic from ARAM Mayhem), so they are
        # filled per row below, empty / None for pre-ingest rows.
        cur = conn.execute(
            "SELECT timestamp, mode, champion, grade, kda_str, "
            "       game_time_s, kills, deaths, assists, cs, cs_per_min, "
            "       label, raw_data "
            f"FROM matches WHERE {league}" + mode_pred +
            " ORDER BY timestamp DESC LIMIT 3",
            mode_args
        )
        # Every cell goes through _num / _text: a junk TEXT in a numeric
        # column raised, a NaN / inf made the strict encoder 500, and a
        # BLOB text cell could not be JSON-encoded (S144-T-2156 / 2157).
        for (ts, mode, champ, grade, kda, dur, k, d, a, cs, cspm,
             label, raw_data) in cur:
            kills, deaths, assists = (int(_num(v)) for v in (k, d, a))
            own = _own_game_raw(raw_data, ts, dur)  # S144-U-930
            out["recent"].append({
                "timestamp": ts if isinstance(ts, str) else None,
                "mode": _text(mode, "?"),
                "champion": _text(champ, "?"),
                "grade": _text(grade, "-"), "kda": _text(kda, f"{kills}/{deaths}/{assists}"),
                "duration_s": int(_num(dur)), "label": _text(label, ""),
                "cs": int(_num(cs)), "cs_per_min": _num(cspm),
                # s219 LCU-ingest build items when present; [] for matches
                # that predate the ingest pipeline (frontend renders empty
                # slots). mode_subtype (A6, 2026-07-04) derives the ARAM
                # Classic/Mayhem split from the queueId already stored in
                # the lcu_match_detail blob - None for pre-ingest / SR /
                # Arena rows.
                "items": _lcu_build_items(own),
                "mode_subtype": _lcu_queue_subtype(own),
                # WIN-CAPTURE keystone (item 77): win/loss from the LCU
                # ingest blob already in raw_data; None for pre-ingest rows.
                "win": _lcu_win(own),
            })
        # Today's session - group all rows whose timestamp date == today.
        # TFT excluded for the same reason as Recent 3: keeps the "N
        # games today" header consistent with the row list below it.
        today = datetime.now().strftime("%Y-%m-%d")
        rows = conn.execute(
            "SELECT mode, champion, grade, kills, deaths, assists "
            "FROM matches WHERE timestamp LIKE ? || '%' "
            f"  AND {league}" + mode_pred,
            (today, *mode_args)
        ).fetchall()
        grades: dict[str, int] = {}
        modes:  dict[str, int] = {}
        tk = td = ta = 0
        for mode, _champ, g, k, d, a in rows:
            grade_key, mode_key = _text(g, "-"), _text(mode, "?")
            grades[grade_key] = grades.get(grade_key, 0) + 1
            modes[mode_key] = modes.get(mode_key, 0) + 1
            tk += int(_num(k)); td += int(_num(d)); ta += int(_num(a))
        out["today"] = {
            "games": len(rows),
            "grades": grades,
            "modes": modes,
            "total_kda": f"{tk}/{td}/{ta}",
            "avg_kda": round((tk + ta) / max(td, 1), 2) if rows else 0.0,
        }
        # This week (last 7 days) - top 3 most-played champions (operator
        # ruling 2026-07-04 round 2: 5 -> 3, matches the Recent-3 limit).
        # TFT rows excluded for the same reason as Recent 3: the
        # "champion" column carries a comp name, not a champion.
        # s218: aggregate cs + per-champion K/D/A totals so the home
        # view can render "1.8 22/10/18" KDA breakdowns + per-week CS.
        week_cutoff = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d")
        cur = conn.execute(
            "SELECT champion, mode, grade, kills, deaths, assists, cs, cs_per_min, game_time_s "
            "FROM matches WHERE timestamp >= ? AND champion != '' "
            f"  AND {league}" + mode_pred,
            (week_cutoff, *mode_args)
        )
        champ_agg: dict[str, dict] = {}
        for champ, mode, g, k, d, a, cs, _cspm, dur in cur:
            name = _text(champ, "")
            if not name:
                continue
            row = champ_agg.setdefault(name, {
                "games": 0, "k": 0, "d": 0, "a": 0,
                "cs_total": 0, "time_total_s": 0.0,
                "grades": [], "modes": set(),
            })
            row["games"] += 1
            row["k"] += int(_num(k)); row["d"] += int(_num(d)); row["a"] += int(_num(a))
            row["cs_total"] += int(_num(cs))
            row["time_total_s"] += _num(dur)
            row["grades"].append(_text(g, "-"))
            row["modes"].add(_text(mode, "?"))
        # Round 2 (5 -> 3): the PANEL shows the top 3 by games, but the
        # full week aggregate is kept (week_rows) so Tonight's Pick still
        # scouts every champion played this week - the display cap must
        # not shrink the pick's candidate pool (a 1-game best-KDA champ
        # can sit below the top-3 games cut).
        ranked = sorted(champ_agg.items(), key=lambda kv: -kv[1]["games"])
        week_rows: list[dict] = []
        for champ, r in ranked:
            # Exact grade lookup: the old substring test ranked a junk "SA"
            # as S and "AB" as A (S144-T-2157).
            best = min(r["grades"], key=lambda x: _GRADE_RANK.get(x, 99))
            mins = r["time_total_s"] / 60.0 if r["time_total_s"] else 0.0
            week_rows.append({
                "champion": champ, "games": r["games"],
                "avg_kda": round((r["k"] + r["a"]) / max(r["d"], 1), 2),
                "kills": r["k"], "deaths": r["d"], "assists": r["a"],
                "cs_total": r["cs_total"],
                "cs_per_min": round(r["cs_total"] / mins, 1) if mins > 0 else 0.0,
                "best_grade": best,
                "modes": sorted(r["modes"]),
            })
        out["this_week"] = week_rows[:3]
    except sqlite3.Error:
        # Evict poisoned conn so the next call reopens cleanly.
        getattr(_DB_CONN_LOCAL, "conns", {}).pop(str(db_path), None)
        raise

    # -- V3 home extras (2026-04-30): tonight_pick, trends, streaks --
    # tonight_pick derives from the FULL week aggregate (week_rows, not
    # the top-3 display slice) so it auto-inherits the mode filter but
    # never loses a candidate to the panel cap.
    out["tonight_pick"] = _home_tonight_pick(week_rows)
    out["trends"]       = _home_trends_14d(db_path, mode_filter)
    out["streaks"]      = _home_streaks(db_path, mode_filter)
    # LIFT 3: last-20 W/L pip strip + recent-form WR for the hero, read
    # from rewind_history.db.matches.tracked_win (the clean single-account
    # historical win column). Reuses the History builder's helper so the
    # two surfaces share one computation. Fail-soft: a missing DB / sqlite
    # error yields {} and the frontend hides the strip (never crashes the
    # home payload).
    # HOME mode tabs: last20 is mode-aware by queue_id. ALL stays the
    # global trail; SR/ARENA scope to their queue sets; ARAM is DATA-
    # DRIVEN - auto-enables when rewind carries Mayhem (2400) rows,
    # until then {} (a classic-450-only trail would misrepresent a
    # Mayhem-main's form; the FE hides the strip and falls back to the
    # mode-filtered KDA trend).
    from dashboard.builders import _compute_last20
    rdb = _APP_DIR / "data" / "rewind_history.db"
    rconn = _ro_conn(rdb)
    if mode_filter == "ARAM" and not _rewind_has_mayhem(rconn):
        out["last20"] = {}
    else:
        out["last20"] = _compute_last20(
            rconn, _LAST20_QUEUES.get(mode_filter))
    return out


# -- RC 2.0 E9 rank-identity header -----------------------------------------

def _get_lcu_for_rank():
    """Construct + connect a short-lived LcuClient for the rank read.

    Fail-soft: any import / connect error returns None and the home
    builder renders the graceful "Unranked" placeholder. Kept tiny + at
    module scope so tests can monkeypatch it without a live client.
    """
    try:
        from lcu.lcu_client import LcuClient
        client = LcuClient()
        if not client.connect():
            return None
        return client
    except Exception:  # noqa: BLE001 - never fault the home payload
        return None


def _home_rank_identity(lcu) -> dict:
    """Solo-queue rank identity for the home header.

    Delegates the LCU read to :mod:`core.lcu_ranked`. A None result
    (client missing / not connected / error) is normalised to the
    graceful unranked placeholder so the payload always carries a
    well-formed ``rank`` dict - the header never has to guess.
    """
    from core import lcu_ranked
    identity = lcu_ranked.read_ranked_identity(lcu)
    if identity is None:
        # Could-not-read -> same shape as definitively-unranked so the
        # frontend renders one placeholder path. We do NOT fabricate rank.
        return lcu_ranked.parse_ranked_stats({"queueMap": {}})
    return identity


def _home_pick_tips(pick_row: dict) -> dict:
    """Deterministic Good/Bad/Ugly one-liners for the Tonight's Pick from
    the chosen this_week row's real metrics - no Claude, no Riot API.

    Three short 7-bit-ASCII strings: the headline strength (avg KDA over
    sample), the cost dimension (deaths per game), and a risk/variance
    flag that prefers a small-sample warning, then a CS sharpening cue,
    then the grade ceiling. At a 1-2 game sample Good + Bad are returned
    empty (the per-game rollups are noise); only the caveat is kept.
    """
    games = int(pick_row.get("games") or 0)
    avg_kda = float(pick_row.get("avg_kda") or 0.0)
    deaths = int(pick_row.get("deaths") or 0)
    cs_per_min = float(pick_row.get("cs_per_min") or 0.0)
    best_grade = pick_row.get("best_grade") or "-"

    game_word = "game" if games == 1 else "games"
    # R30 design review: a 1-2 game sample is too small to present per-game
    # rollups - a single strong game reads as great avg KDA AND terrible
    # deaths-per-game at the same time (the contradiction flagged live:
    # "3.7 avg KDA" next to "10 deaths per game" over 1 game). Suppress Good +
    # Bad (the pick `reason` line already carries the KDA justification) and
    # keep one honest caveat so Tonight's Pick never dresses up noise as a
    # finding. The frontend hides an empty tip row.
    if games <= 2:
        return {
            "good": "",
            "bad": "",
            "ugly": f"Small sample - {games} {game_word}, play more for tips",
        }
    good = f"{avg_kda:.1f} avg KDA over {games} {game_word}"
    deaths_pg = deaths / max(games, 1)
    bad = f"{deaths_pg:.1f} deaths per game"
    if cs_per_min > 0:
        ugly = f"{cs_per_min:.1f} CS/min to sharpen"
    else:
        ugly = f"Grade ceiling {best_grade}"
    return {"good": good, "bad": bad, "ugly": ugly}


def _home_tonight_pick(this_week: list) -> dict | None:
    """Top of this_week by avg_kda; tie-broken by games-played. The
    coach-prompt-style "play this tonight" suggestion."""
    if not this_week:
        return None
    ranked = sorted(this_week,
                    key=lambda r: (-(r.get("avg_kda") or 0), -(r.get("games") or 0)))
    pick = ranked[0]
    return {
        "champion": pick.get("champion"),
        "avg_kda":  pick.get("avg_kda"),
        "games":    pick.get("games"),
        "grade":    pick.get("best_grade"),
        "modes":    pick.get("modes") or [],
        "reason":   f"{pick.get('avg_kda', 0):.1f} KDA over {pick.get('games', 0)} game"
                    + ("s" if (pick.get("games") or 0) != 1 else "")
                    + " this week",
        "tips":     _home_pick_tips(pick),
    }


def _home_trends_14d(db_path, mode_filter: str | None = None) -> dict:
    """14-day daily aggregates of cs_per_min, gold_per_min, KDA from
    match_history.db. Each metric is a list of {date, value} entries
    in chronological order, padded with None for days with no games.

    ``mode_filter`` (HOME mode tabs): when set, only rows of that mode
    feed the series; None feeds every League mode. A TFT game never feeds it:
    its 0/0/0 would pull the day's KDA down (RM-2239)."""
    from datetime import datetime, timedelta
    out = {"cs_per_min": [], "gold_per_min": [], "kda": []}
    conn = _ro_conn(db_path)
    if conn is None:
        return out
    days = [(datetime.now() - timedelta(days=i)).strftime("%Y-%m-%d")
            for i in range(13, -1, -1)]
    by_day_cs: dict[str, list] = {d: [] for d in days}
    by_day_gp: dict[str, list] = {d: [] for d in days}
    by_day_kda: dict[str, list] = {d: [] for d in days}
    try:
        cutoff = days[0]
        sql = ("SELECT timestamp, cs_per_min, gold_per_min, kills, deaths, assists "
               f"FROM matches WHERE timestamp >= ? AND {league_rows_sql(conn)}")
        params: tuple = (cutoff,)
        if mode_filter:
            sql += " AND mode = ?"
            params = (cutoff, mode_filter)
        cur = conn.execute(sql, params)
        for ts, csm, gpm, k, d, a in cur:
            day = (ts or "")[:10]
            if day not in by_day_cs:
                continue
            # A text stat cell raised and an inf one reached the strict
            # encoder through the day's mean (S144-T-2156).
            cs_v, gp_v = _num(csm), _num(gpm)
            if cs_v > 0:
                by_day_cs[day].append(cs_v)
            if gp_v > 0:
                by_day_gp[day].append(gp_v)
            kda_v = (int(_num(k)) + int(_num(a))) / max(int(_num(d)), 1)
            by_day_kda[day].append(kda_v)
    except sqlite3.Error:
        getattr(_DB_CONN_LOCAL, "conns", {}).pop(str(db_path), None)
        return out
    for d in days:
        out["cs_per_min"].append(
            {"date": d, "value": round(sum(by_day_cs[d]) / len(by_day_cs[d]), 2)
             if by_day_cs[d] else None})
        out["gold_per_min"].append(
            {"date": d, "value": round(sum(by_day_gp[d]) / len(by_day_gp[d]), 1)
             if by_day_gp[d] else None})
        out["kda"].append(
            {"date": d,
             # R30: a day whose games all logged 0 K+A (a K/A recording gap,
             # not genuine 0-KDA play) sums to 0 and would render a misleading
             # "0.0" on the hero KDA chip + sparkline. Treat it as no-data
             # (None), mirroring the cs/gold "> 0" insert guards above.
             "value": round(sum(by_day_kda[d]) / len(by_day_kda[d]), 2)
             if by_day_kda[d] and sum(by_day_kda[d]) > 0 else None})
    return out


def _home_streaks(db_path, mode_filter: str | None = None) -> dict:
    """Active streak signals derived from match_history.db:
      - play_days: consecutive recent days (counting back from today) with >=1 game
      - good_grades: consecutive most-recent matches at S/A grade
    Both reset when the chain breaks.

    ``mode_filter`` (HOME mode tabs): when set, both streak queries only
    see rows of that mode; None keeps today's exact behavior (which is
    TFT-inclusive - pre-existing, deliberately unchanged)."""
    from datetime import datetime, timedelta
    out = {"play_days": 0, "good_grades": 0}
    conn = _ro_conn(db_path)
    if conn is None:
        return out
    try:
        # Distinct days with games, recent cutoff 30 days
        cutoff = (datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d")
        days_sql = "SELECT timestamp FROM matches WHERE timestamp >= ?"
        days_params: tuple = (cutoff,)
        if mode_filter:
            days_sql += " AND mode = ?"
            days_params = (cutoff, mode_filter)
        days_with_games = {
            (r[0] or "")[:10]
            for r in conn.execute(days_sql, days_params)
            if r[0]
        }
        today = datetime.now().date()
        streak = 0
        for i in range(30):
            d = (today - timedelta(days=i)).strftime("%Y-%m-%d")
            if d in days_with_games:
                streak += 1
            elif i == 0:
                continue   # allow today to be empty without breaking streak
            else:
                break
        out["play_days"] = streak
        # Latest run of S/A grades
        good = 0
        grades_sql = "SELECT grade FROM matches"
        grades_params: tuple = ()
        if mode_filter:
            grades_sql += " WHERE mode = ?"
            grades_params = (mode_filter,)
        grades_sql += " ORDER BY timestamp DESC LIMIT 50"
        for (g,) in conn.execute(grades_sql, grades_params):
            if (g or "").upper() in ("S", "A"):
                good += 1
            else:
                break
        out["good_grades"] = good
    except sqlite3.Error:
        getattr(_DB_CONN_LOCAL, "conns", {}).pop(str(db_path), None)
    return out
