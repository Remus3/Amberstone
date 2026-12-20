"""core/player_gpi.py - longitudinal 8-axis player skill profile (GPI radar).

Closes competitor-lift #1 from docs/_archive/COMPETITOR_LIFT_2026-06-16.md (the
Aggregator C GPI radar, "best BACKLOG pickup"). RC already grades a SINGLE
match (Post Game Review) and labels per-champion metrics post-game
(core/benchmarks), but nothing aggregates a LONGITUDINAL multi-axis skill
profile across the operator's history. This module builds that profile from
the LOCAL rewind_history.db - no Riot API, no Claude, no DS schema lift.

Scoring is honest and self-relative: RC has no rank-cohort distributions for
arbitrary metrics, so each axis is scored against the operator's OWN history
(the same personal-percentile basis as LBAND1 / core.benchmarks), answering
"how does my recent form rank vs my own typical games". A relative axis is
the mean, over the recent window, of each game's percentile within the full
filtered history; 50 == typical, >50 == an above-baseline streak. Two axes
are window-level shape metrics scored absolutely (Versatility = champion-pool
entropy, Consistency = inverse KDA dispersion).

The 6 relative axes derive only from columns proven present + populated in
the operator participant row (the matches.tracked_kp / tracked_ttmga_t
summary columns are frequently empty strings in the live DB, so they are NOT
used - aggression and tempo come from participant damage + gold instead).

Each sufficient-history payload also carries ``this_match`` - the NEWEST
filtered game scored per relative axis (midrank percentile vs the FULL
history) so the radar can overlay "this game" on the longitudinal profile.
The champion drilldown composes for free: ``games`` is already
champion-filtered before the block is built.

It also carries ``reference`` - a second 8-axis polygon scored over the
operator's own WINNING games (the target profile drawn behind the recent-form
polygon). Not a global better-win-rate cohort: the local DB has no population
to rank win rates over (see ``_reference_block``). None below
MIN_REFERENCE_GAMES wins.

Bad rows: a game whose stat cell is not a finite number (text, bytes, inf)
is dropped and the drop logged, never raised - one corrupt row used to take
both GPI cards down for as long as it existed (S144-T-1439). A NULL cell
still reads as zero. A ``win`` that is not 0/1 reads as unknown.

Public API:
    compute_gpi(mode="sr", window=20, champion=None) -> dict   # the contract
    list_champions(mode="sr") -> [{champion_id, n_games}, ...] # drilldown pool
The dict is the /api/player-profile + radar-panel contract; see _empty().
"""
from __future__ import annotations

import bisect
import logging
import math
import sqlite3
from typing import Callable, Optional

from core import draft_elo_db
from core.corpus_hygiene import REMAKE_MAX_SECONDS
from core.resolved_wr import classify, resolution_select, resolved_wr, wr_pct

log = logging.getLogger(__name__)

# Rift map ids. The operator plays mostly ARAM (map 12) but SR (map 11) is the
# only mode where all 8 axes are individually meaningful (ARAM has no wards /
# lane CS / neutral objectives in the same sense), so SR is the default; the
# other modes still compute (self-relative) for callers that ask.
MODE_MAPS: dict[str, int] = {"sr": 11, "aram": 12, "arena": 30}

DEFAULT_WINDOW = 20
MIN_GAMES = 10            # below this the percentile baseline is too thin to trust
MIN_DURATION_S = REMAKE_MAX_SECONDS  # drop remakes (RM-610: one shared cutoff, 300 s)
MIN_REFERENCE_GAMES = 5   # below this the winning-games reference polygon is noise
TYPICAL_SCORE = 50.0      # a relative axis reads this at the operator's typical game

# Axes a mode's map gives the operator nothing to do about: they still draw,
# but are never named as a strength, a weakness or a tip. ARAM has no wards
# (S144-U-1081); Arena has no wards, minion waves, towers or neutral
# objectives (S144-U-1082).
_UNNAMED_AXES: dict[str, tuple[str, ...]] = {
    "aram": ("vision",),
    "arena": ("vision", "farming", "objectives"),
}

# (key, label, unit, higher_is_better, per-game metric selector)
_RELATIVE_AXES: tuple[tuple[str, str, str, bool, Callable[[dict], float]], ...] = (
    ("aggression", "Aggression", "dmg/min", True, lambda g: g["dpm"]),
    ("farming", "Farming", "cs/min", True, lambda g: g["cspm"]),
    ("vision", "Vision", "vis/min", True, lambda g: g["vspm"]),
    ("objectives", "Objectives", "obj/game", True, lambda g: g["obj"]),
    ("survival", "Survival", "deaths/min", False, lambda g: g["deaths_pm"]),
    ("tempo", "Tempo", "gold/min", True, lambda g: g["gpm"]),
)

# Static improvement tip per relative skill axis (the Aggregator C weakest-axis
# call-out, finding 1.2). Only the 6 relative axes get tips - the two shape axes
# (versatility / consistency) are not skill deficits (a one-trick reads low on
# versatility by choice, not weakness), so they never drive the tip.
_AXIS_TIPS: dict[str, str] = {
    "aggression": "Look for more fights - your damage to champions trails your "
                  "norm; group and trade when your cooldowns are up.",
    "farming": "Farm tighter - your CS per minute is below your baseline; catch "
               "the side waves between objectives.",
    "vision": "Ward more - your vision per minute is low; carry a control ward "
              "and sweep before objectives.",
    "objectives": "Contest objectives - you take fewer dragons / towers than "
                  "usual; rotate with your team on spawns.",
    "survival": "Die less - your deaths per minute are up; respect enemy power "
                "spikes and ward your flanks.",
    "tempo": "Build a lead - your gold per minute is low; punish recalls and "
             "convert kills into plates and CS.",
}

# The lines above are the Rift's. A mode whose map has no dragon, side wave,
# ward, recall or plate says its own (S144-U-1082); an axis not listed here
# reads the same in every mode.
_MODE_AXIS_TIPS: dict[str, dict[str, str]] = {
    "aram": {
        "farming": "Farm tighter - your CS per minute is below your baseline; "
                   "last-hit the wave whenever no fight is on.",
        "objectives": "Hit the towers - you help take fewer towers / "
                      "inhibitors than usual; push with your team after a won "
                      "fight.",
        "survival": "Die less - your deaths per minute are up; respect enemy "
                    "power spikes and stay behind your front line.",
        "tempo": "Build a lead - your gold per minute is low; be there for "
                 "more kills and last-hit the wave between fights.",
    },
    "arena": {
        "survival": "Die less - your deaths per minute are up; respect enemy "
                    "power spikes and stay close to your team.",
        "tempo": "Build a lead - your gold per minute is low; be there for "
                 "more of your team's kills.",
    },
}


def unplayed_axes(mode: str) -> tuple[str, ...]:
    """Return the axes ``mode``'s map gives the operator nothing to do about."""
    return _UNNAMED_AXES.get(mode, ())


def _axis_tip(mode: str, key: str) -> str | None:
    """Return the tip for ``key``: the mode's own line, else the Rift's."""
    return _MODE_AXIS_TIPS.get(mode, {}).get(key) or _AXIS_TIPS.get(key)


def _empty(mode: str, window: int, n_games: int, champion: Optional[int],
           confidence: str) -> dict:
    return {
        "ok": True,
        "mode": mode,
        "champion": champion,
        "n_games": n_games,
        "window": window,
        "window_n": 0,
        "min_games": MIN_GAMES,
        "confidence": confidence,
        "axes": [],
        "overall": None,
        "weakest_axis": None,
        "tip": None,
        "this_match": None,
        "reference": None,
        "win_streak": None,
        "win_rate": None,
        "kp_pct": None,
        "kda_mean": None,
        "strongest_axis": None,
    }


def _cell(value) -> Optional[float]:
    """One stat cell as a float: NULL reads 0.0, a finite int / float is
    itself, anything else (text, bytes, bool, inf, NaN) is None = unusable.

    SQLite is dynamically typed, so an INTEGER column can hand back text,
    and text even passes the ``game_duration_s >= ?`` floor (TEXT sorts
    above every INTEGER).
    """
    if value is None:
        return 0.0
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _win_value(value) -> Optional[int]:
    """1 / 0 for a stored win / loss; None for NULL or any other value.

    ``int(win)`` raised on text and turned 2 or -1 into a truthy "win".
    """
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)) and value in (0, 1):
        return int(value)
    return None


def _fetch_operator_games(conn: sqlite3.Connection, mode: str,
                          champion: Optional[int]) -> list[dict]:
    """Return the operator's per-game rows newest-first for ``mode``.

    The operator participant row is the one whose (champion_id, team_id)
    matches the match's tracked_* keys. A handful of rows in the live DB
    multi-match that join (sentinel tracked ids), so we dedupe to one row per
    match_id keeping the first (newest) seen.

    A game whose first row carries an unusable stat cell (see ``_cell``) is
    dropped, counted, and logged once per call; a junk timestamp reads as
    None (the game stays, outside any since_ts window).
    """
    map_id = MODE_MAPS.get(mode)
    params: list = []
    where = ["m.has_stats = 1", "m.game_duration_s >= ?"]
    params.append(MIN_DURATION_S)
    if map_id is not None:
        where.append("m.map_id = ?")
        params.append(map_id)
    if champion is not None:
        where.append("p.champion_id = ?")
        params.append(champion)
    sql = (
        "SELECT m.match_id, m.game_duration_s, m.game_creation_ts, "
        "p.champion_id, "
        "p.total_minions_killed, p.neutral_minions_killed, p.vision_score, "
        "p.gold_earned, p.total_damage_dealt_to_champs, p.deaths, p.kills, "
        "p.assists, p.dragon_kills, p.baron_kills, p.turret_takedowns, "
        "p.inhibitor_takedowns, p.win, "
        "(SELECT SUM(p2.kills) FROM participants p2 "
        " WHERE p2.match_id = m.match_id AND p2.team_id = m.tracked_team_id) "
        "AS team_kills "
        "FROM matches m JOIN participants p ON p.match_id = m.match_id "
        "AND p.champion_id = m.tracked_champion_id "
        "AND p.team_id = m.tracked_team_id "
        "WHERE " + " AND ".join(where) + " "
        "ORDER BY m.game_creation_ts DESC"
    )
    # RM-610: the remake signals ride along (column-tolerant) so the window
    # win rate is judged by core.resolved_wr; the SQL duration floor above
    # already equals corpus_hygiene.REMAKE_MAX_SECONDS.
    extra = resolution_select(conn, "m")
    if extra:
        sql = sql.replace(" AS team_kills ", " AS team_kills" + extra + " ", 1)
    seen: set[str] = set()
    games: list[dict] = []
    skipped = 0
    for row in conn.execute(sql, params):
        (mid, dur_s, ts, champ, minions, neutral, vis, gold, dmg, deaths,
         kills, assists, drag, baron, turret, inhib, win, team_kills) = row[:18]
        surrender = row[-1] if "early_surrender" in extra else 0
        if mid in seen:
            continue
        seen.add(mid)
        cells = [_cell(v) for v in (dur_s, minions, neutral, vis, gold, dmg,
                                    deaths, kills, assists, drag, baron,
                                    turret, inhib)]
        if any(c is None for c in cells):
            skipped += 1
            continue
        (f_dur, f_minions, f_neutral, f_vis, f_gold, f_dmg, f_deaths, f_kills,
         f_assists, f_drag, f_baron, f_turret, f_inhib) = cells
        dur_min = max(f_dur, 1.0) / 60.0
        team_k = _cell(team_kills) or 0.0
        games.append({
            "match_id": mid,
            "champion_id": champ,
            "ts": ts if _cell(ts) else None,
            "dpm": f_dmg / dur_min,
            "cspm": (f_minions + f_neutral) / dur_min,
            "vspm": f_vis / dur_min,
            "obj": f_drag + f_baron + f_turret + f_inhib,
            "deaths_pm": f_deaths / dur_min,
            "gpm": f_gold / dur_min,
            "kda": (f_kills + f_assists) / max(1.0, f_deaths),
            # RM-610: an unknown result stays None (was int(win or 0), which
            # read every unknown game as a loss); S144-T-1440: so does any
            # value that is not 0 / 1.
            "win": _win_value(win),
            "game_duration_s": dur_s,
            "game_ended_in_early_surrender": surrender,
            "kp": (f_kills + f_assists) / team_k if team_k > 0 else 0.0,
        })
    if skipped:
        log.warning("player_gpi: skipped %d game(s) with a stat cell that is "
                    "not a finite number", skipped)
    return games


def _percentile(sorted_vals: list[float], x: float) -> float:
    """Midrank percentile of ``x`` within ``sorted_vals`` -> 0..1.

    Averages the strictly-below and at-or-below ranks so a value equal to the
    whole baseline lands at 0.5, not 1.0 (ties do not over-credit).
    """
    n = len(sorted_vals)
    if n == 0:
        return 0.5
    lo = bisect.bisect_left(sorted_vals, x)
    hi = bisect.bisect_right(sorted_vals, x)
    return (lo + hi) / (2.0 * n)


def _median(vals: list[float]) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    n = len(s)
    mid = n // 2
    if n % 2:
        return s[mid]
    return (s[mid - 1] + s[mid]) / 2.0


def _relative_axis(spec, games: list[dict], window: int, recent=None) -> dict:
    key, label, unit, higher, sel = spec
    sign = 1.0 if higher else -1.0
    # Directional baseline (negated for lower-is-better) drives the percentile;
    # the human-readable value + median stay in raw units.
    baseline = sorted(sign * sel(g) for g in games)
    recent = games[:window] if recent is None else recent
    pcts = [_percentile(baseline, sign * sel(g)) for g in recent]
    score = 100.0 * sum(pcts) / len(pcts) if pcts else 50.0
    recent_raw = [sel(g) for g in recent]
    return {
        "key": key,
        "label": label,
        "unit": unit,
        "scoring": "relative",
        "higher_is_better": higher,
        "score": round(score, 1),
        "recent_value": round(sum(recent_raw) / len(recent_raw), 2) if recent_raw else 0.0,
        "baseline_p50": round(_median([sel(g) for g in games]), 2),
        "sample_n": len(recent),
    }


def _versatility_axis(games: list[dict], window: int, recent=None) -> dict:
    """Champion-pool diversity over the recent window via normalized Shannon
    entropy. 1 champion -> 0; an even spread across N distinct champs over N
    games -> 100. A one-trick reads low, a flex-everything player reads high.
    """
    recent = games[:window] if recent is None else recent
    n = len(recent)
    counts: dict[int, int] = {}
    for g in recent:
        counts[g["champion_id"]] = counts.get(g["champion_id"], 0) + 1
    if n <= 1:
        score = 0.0
    else:
        ent = -sum((c / n) * math.log(c / n) for c in counts.values())
        score = 100.0 * ent / math.log(n)   # log(n) == max entropy (all distinct)
    return {
        "key": "versatility",
        "label": "Versatility",
        "unit": "champ pool",
        "scoring": "absolute",
        "higher_is_better": True,
        "score": round(min(100.0, max(0.0, score)), 1),
        "recent_value": len(counts),
        "baseline_p50": None,
        "sample_n": n,
    }


def _consistency_axis(games: list[dict], window: int, recent=None) -> dict:
    """Inverse KDA dispersion over the recent window. Steady KDA game to game
    reads high; boom-or-bust reads low. score = 100*(1 - clamp(cv,0,1)) where
    cv = stdev(kda)/mean(kda).
    """
    recent = games[:window] if recent is None else recent
    kdas = [g["kda"] for g in recent]
    n = len(kdas)
    if n <= 1:
        score = 50.0
        cv = 0.0
    else:
        mean = sum(kdas) / n
        if mean <= 0:
            cv = 1.0
        else:
            var = sum((k - mean) ** 2 for k in kdas) / n
            cv = math.sqrt(var) / mean
        score = 100.0 * (1.0 - min(1.0, max(0.0, cv)))
    return {
        "key": "consistency",
        "label": "Consistency",
        "unit": "KDA cv",
        "scoring": "absolute",
        "higher_is_better": True,
        "score": round(score, 1),
        "recent_value": round(cv, 2),
        "baseline_p50": None,
        "sample_n": n,
    }


def _this_match_block(games: list[dict]) -> Optional[dict]:
    """Score the NEWEST filtered game per axis vs the FULL history.

    The 6 relative axes get a midrank percentile of games[0] within the same
    directional baseline _relative_axis uses, plus the raw single-game value.
    The two window-shape axes (versatility / consistency) have no single-game
    meaning, so they ride along with score/value None purely to keep the
    block positionally aligned with the payload ``axes`` list.
    """
    if not games:
        return None
    newest = games[0]
    axes: list[dict] = []
    for key, _label, _unit, higher, sel in _RELATIVE_AXES:
        sign = 1.0 if higher else -1.0
        baseline = sorted(sign * sel(g) for g in games)
        axes.append({
            "key": key,
            "score": round(100.0 * _percentile(baseline, sign * sel(newest)), 1),
            "value": round(sel(newest), 2),
        })
    for key in ("versatility", "consistency"):
        axes.append({"key": key, "score": None, "value": None})
    return {
        "match_id": newest["match_id"],
        "champion_id": newest["champion_id"],
        "game_creation_ts": newest["ts"],
        "axes": axes,
    }


def _reference_block(games: list[dict], window: int) -> Optional[dict]:
    """Target-profile polygon: the same 8 axes scored over the operator's own
    WINNING games, drawn behind the recent-form polygon on the radar.

    Why the operator's own wins and not a better-win-rate cohort: the local
    rewind DB is tracked-player-only for longitudinal purposes (23441 distinct
    puuids over 30928 participant rows; only 20 puuids reach 20 games, the
    operator plus a few premades). There is no population to rank win rates
    over, so a "better-WR cohort" would have to be invented. The operator's own
    wins are real, deterministic, and answer the same question - "what does my
    game look like when I win".

    Parity with the player polygon is deliberate and total:
      - the percentile baseline is the FULL filtered history, exactly the
        baseline ``axes`` uses, so a reference vertex and a player vertex at
        the same radius mean the same thing;
      - the reference "recent" set is the most recent ``window`` wins, so the
        two window-shape axes (versatility = normalized Shannon entropy,
        consistency = inverse KDA dispersion) compare at EQUAL n. Scoring
        versatility over all 300 wins against a 20-game window would read
        artificially low - entropy saturates at log(pool) while the log(n)
        normalizer keeps growing.

    A "win" is a RESOLVED win (core.resolved_wr.classify, RM-610), so an
    early-surrender remake that cleared the 300 s floor is not one
    (S144-T-1441).

    Returns None below MIN_REFERENCE_GAMES wins (never a partial polygon).
    """
    wins = [g for g in games if classify(g) == "win"]
    if len(wins) < MIN_REFERENCE_GAMES:
        return None
    recent = wins[:window]
    axes = [_relative_axis(spec, games, window, recent)
            for spec in _RELATIVE_AXES]
    axes.append(_versatility_axis(games, window, recent))
    axes.append(_consistency_axis(games, window, recent))
    return {
        "kind": "own_wins",
        "label": "winning games",
        "n": len(recent),
        "min_games": MIN_REFERENCE_GAMES,
        "axes": [{"key": a["key"], "score": a["score"]} for a in axes],
    }


def _unique_extreme(axes: list[dict], pick) -> Optional[dict]:
    """The one axis holding the ``pick`` (min / max) score, or None when
    the axes are empty or 2+ share it (S144-T-118: the old tie-break named
    the first tied axis by tuple order, so a flat profile read
    "Aggressive" and got the aggression tip).
    """
    if not axes:
        return None
    best = pick(a["score"] for a in axes)
    holders = [a for a in axes if a["score"] == best]
    return holders[0] if len(holders) == 1 else None


def compute_gpi(mode: str = "sr", window: int = DEFAULT_WINDOW,
                champion: Optional[int] = None,
                conn: Optional[sqlite3.Connection] = None,
                since_ts: Optional[int] = None) -> dict:
    """Build the 8-axis GPI profile. The returned dict is the API/panel
    contract. Never raises on empty/thin history - returns an ok payload with
    ``confidence`` in {high, low, insufficient} and an empty ``axes`` when
    below MIN_GAMES.

    ``since_ts`` (epoch ms), when given, filters the "recent" set that axes
    are scored over to games at or after that timestamp; the percentile
    baseline stays the full ``games`` history. When ``since_ts`` is None,
    behavior is byte-identical to the pre-window-filter code path
    (``games[:window]``).

    ``confidence`` grades the SCORED set: "high" only when ``window_n`` (the
    games the axes were scored over) reaches MIN_GAMES (S144-T-119; it used
    to grade min(window, n_games), so a 1-game since_ts window read "high").
    ``weakest_axis`` / ``tip`` / ``strongest_axis`` are None when the
    extreme relative-axis score is shared (S144-T-118), and when no axis
    reads below (above, for the strongest) ``TYPICAL_SCORE``: an axis at or
    over the operator's norm is not a weakness (S144-U-1081). An axis the
    mode's map has no use for is never named (``_UNNAMED_AXES``), and the tip
    speaks of that map (``_MODE_AXIS_TIPS``, S144-U-1082).
    """
    if mode not in MODE_MAPS:
        mode = "sr"
    window = max(1, int(window))
    own = conn is None
    if own:
        conn = draft_elo_db.open_ro()
    try:
        games = _fetch_operator_games(conn, mode, champion)
    finally:
        if own:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass

    n_games = len(games)
    if n_games < MIN_GAMES:
        return _empty(mode, window, n_games, champion, "insufficient")

    if since_ts is not None:
        recent = [g for g in games if g["ts"] and g["ts"] >= since_ts]
    else:
        recent = games[:window]

    axes = [_relative_axis(spec, games, window, recent) for spec in _RELATIVE_AXES]
    axes.append(_versatility_axis(games, window, recent))
    axes.append(_consistency_axis(games, window, recent))

    overall = round(sum(a["score"] for a in axes) / len(axes), 1)
    confidence = "high" if len(recent) >= MIN_GAMES else "low"
    out = _empty(mode, window, n_games, champion, confidence)
    out["axes"] = axes
    out["overall"] = overall
    out["window_n"] = len(recent)
    out["this_match"] = _this_match_block(games)
    out["reference"] = _reference_block(games, window)

    # Weakest-axis call-out drives the single improvement tip. Only the relative
    # skill axes are eligible (see _AXIS_TIPS); a shared minimum names none, and
    # neither does one at or above the operator's typical game (S144-U-1081).
    tip_axes = [a for a in axes if a["key"] in _AXIS_TIPS
                and a["key"] not in unplayed_axes(mode)]
    weakest = _unique_extreme(
        [a for a in tip_axes if a["score"] < TYPICAL_SCORE], min)
    out["weakest_axis"] = weakest["key"] if weakest else None
    out["tip"] = _axis_tip(mode, weakest["key"]) if weakest else None

    # Current streak from the newest game backward (full history).
    # RM-610: unknown-result and remake games neither extend nor break it.
    streak = None
    decided = [g for g in games if classify(g) in ("win", "loss")]
    if decided:
        want = decided[0]["win"]
        kind = "win" if want else "loss"
        n = 0
        for g in decided:
            if g["win"] == want:
                n += 1
            else:
                break
        streak = {"kind": kind, "n": n}
    out["win_streak"] = streak
    # RM-610: resolved games only (shared helper); None -> the '-' sentinel
    # at the snapshot tile.
    r_wins, r_resolved, _ = resolved_wr(recent)
    pct = wr_pct(r_wins, r_resolved, None)
    out["win_rate"] = None if pct is None else pct / 100.0
    out["kp_pct"] = round(100.0 * sum(g["kp"] for g in recent) / len(recent), 1) if recent else None
    out["kda_mean"] = round(sum(g["kda"] for g in recent) / len(recent), 2) if recent else None

    # Strongest relative axis (symmetric to weakest_axis; relative axes only).
    strongest = _unique_extreme(
        [a for a in tip_axes if a["score"] > TYPICAL_SCORE], max)
    out["strongest_axis"] = strongest["key"] if strongest else None
    return out


def list_champions(mode: str = "sr",
                   conn: Optional[sqlite3.Connection] = None) -> list[dict]:
    """Return the operator's played champions for ``mode`` as
    ``[{"champion_id": int, "n_games": int}, ...]`` ordered by games desc.

    Powers the GPI per-champion drilldown selector. Reuses the SAME operator-row
    JOIN + has_stats / MIN_DURATION_S / map_id filter as ``_fetch_operator_games``
    grouped by champion; COUNT(DISTINCT match_id) mirrors that function's
    per-match dedupe (sentinel tracked ids can multi-match). Never raises on
    empty/missing history - returns ``[]``. A champion id that is not an
    integer (text, a fraction, a bool) is skipped, never raised on
    (S144-T-1442).
    """
    if mode not in MODE_MAPS:
        mode = "sr"
    map_id = MODE_MAPS.get(mode)
    where = ["m.has_stats = 1", "m.game_duration_s >= ?"]
    params: list = [MIN_DURATION_S]
    if map_id is not None:
        where.append("m.map_id = ?")
        params.append(map_id)
    sql = (
        "SELECT p.champion_id, COUNT(DISTINCT m.match_id) AS n "
        "FROM matches m JOIN participants p ON p.match_id = m.match_id "
        "AND p.champion_id = m.tracked_champion_id "
        "AND p.team_id = m.tracked_team_id "
        "WHERE " + " AND ".join(where) + " "
        "GROUP BY p.champion_id ORDER BY n DESC, p.champion_id ASC"
    )
    own = conn is None
    if own:
        conn = draft_elo_db.open_ro()
    try:
        rows = list(conn.execute(sql, params))
    finally:
        if own:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass
    return [{"champion_id": cid, "n_games": int(n)}
            for cid, n in rows
            if isinstance(cid, int) and not isinstance(cid, bool)]
