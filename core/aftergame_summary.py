"""Aftergame summary generator.

Queries `match_metrics.db` for a finished match's metrics and joins them
against `champion_benchmarks.json` to produce the aftergame payload fields:

  - advice_headline       - single line take on the match
  - advice_objective      - session/rank-goal framing
  - key_points_review     - up to 3 points for VOD review, " | " separated
  - clips_review          - clip line (generic: no timestamp is picked yet)
  - what_went_good        - list of 0-5 positives
  - what_went_bad         - list of 0-5 negatives
  - game_sense_early/mid/late   - one word each from GAME_SENSE_VOCAB
  - game_sense_*_blurb    - short why-this-word
  - game_sense_trend      - aggregate of last-N game_sense_* ratings
  - digest_state / digest_label / digest_tooltip - always "none" for now

This is a RULE-BASED generator (not LLM-driven). A metric is compared with
the player's own historical quartiles - above-p75 becomes a positive,
below-p25 a negative - or with a fixed threshold when that metric has no
benchmark yet. CS is judged on Summoner's Rift only. Game Sense words are
selected by heuristic on match patterns (CS, deaths, time dead, longest
time alive). A remake is not reviewed at all.

No production module imports this one: it runs through its own CLI.

    python -m core.aftergame_summary <match_id> [--write]

`--write` merges the summary into data/coaching_data.json.

Fail-soft: a missing or unreadable database is logged and reads as no data.
"""
from __future__ import annotations

import json
import logging
import re
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from typing import Any

from core.benchmarks import games_for, rank_value
from core.benchmarks import get as _bench_get
from core.polled_json import atomic_write_json
from core.queue_modes import mode_key_from_queue_id

_log = logging.getLogger("rc.aftergame_summary")

ROOT = Path(__file__).resolve().parent.parent
METRICS_DB = ROOT / "data" / "match_metrics.db"
REWIND_DB = ROOT / "data" / "rewind_history.db"

# A game that ended before this is a remake: nothing in it is worth a review.
_REMAKE_MAX_S = 300
# Quartiles over fewer games than this are noise, not a benchmark.
_MIN_BENCHMARK_GAMES = 5
_MAX_BULLETS = 5
_HEAVY_DEATHS = 8

# The two SR queues match_metrics labels finer than core.queue_modes does
# (scripts/retrofill_match_metrics.py writes the same labels).
_SR_QUEUE_MODES = {420: "sr_ranked", 440: "sr_flex"}

# The retrofill stores these two inside a summary row whose first number is
# the metric ("36% ... 26k to champs", "21 score ... 9 placed / 1 cleared").
_SUMMARY_KEYS = {
    "damage_share": "damage_share_summary",
    "vision_score": "vision_summary",
}

# Last-hitting is a Summoner's Rift skill: elsewhere a low CS is normal.
_SR_ONLY_METRICS = frozenset({"cs_at_10", "cs_at_15"})

_REMAKE_GAME_SENSE = {
    f"game_sense_{phase}{suffix}": text
    for phase in ("early", "mid", "late")
    for suffix, text in (("", "Steady"), ("_blurb", "Remake - too short to read."))
}

_OUTCOME_WIN = {"win": True, "victory": True, "loss": False, "defeat": False}

# metric_key -> (label, unit, strong at or above, weak at or below). The
# thresholds apply only to a metric the benchmarks cannot rank.
_FALLBACKS: dict[str, tuple[str, str, int, int | None]] = {
    "kill_participation_pct": ("Kill participation", "%", 65, 40),
    "damage_share": ("Damage share", "%", 28, 18),
    "cs_at_10": ("CS@10", "", 75, 55),
    "cs_at_15": ("CS@15", "", 115, 85),
    "longest_alive_s": ("Longest-alive streak", "s", 480, None),
    "time_alive_pct": ("Time alive", "%", 93, 85),
    "vision_score": ("Vision score", "", 30, 12),
}

# Metrics we consider "signal-rich" for positive/negative surfacing.
# Each entry: (metric_key, friendly_label_template); higher is better for all
# Template gets .format(value=v, p25=p25, p50=p50, p75=p75) at the end.
_POSITIVE_CANDIDATES: list[tuple[str, str]] = [
    ("kill_participation_pct", "Kill participation {value}% (above your {p75}% p75)"),
    ("damage_share", "Damage share {value}% (above your {p75}% p75)"),
    ("cs_at_10", "CS@10 {value} (above your {p75} p75)"),
    ("cs_at_15", "CS@15 {value} (above your {p75} p75)"),
    ("longest_alive_s", "Longest-alive streak {value}s (above your {p75}s p75)"),
    ("time_alive_pct", "Time alive {value}% (above your {p75}% p75)"),
    ("vision_score", "Vision score {value} (above your {p75} p75)"),
]
_NEGATIVE_CANDIDATES: list[tuple[str, str]] = [
    ("kill_participation_pct", "Kill participation {value}% (below your {p25}% p25)"),
    ("damage_share", "Damage share {value}% (below your {p25}% p25)"),
    ("cs_at_10", "CS@10 {value} (below your {p25} p25)"),
    ("cs_at_15", "CS@15 {value} (below your {p25} p25)"),
    ("vision_score", "Vision score {value} - below your {p25} p25"),
    ("time_alive_pct", "Time alive {value}% (below your {p25}% p25)"),
]


def _query(db: Path, sql: str, params: tuple) -> list[tuple]:
    """Return the rows of a read-only query; a missing or broken store is []."""
    if not db.exists():
        return []
    try:
        # as_uri() quotes '#' and '%', which a hand-built URI would misread.
        with closing(sqlite3.connect(db.absolute().as_uri() + "?mode=ro", uri=True)) as conn:
            return conn.execute(sql, params).fetchall()
    except sqlite3.Error as exc:
        _log.warning("read failed on %s: %s", db.name, exc)
        return []


def _metric_values_for_match(match_id: str) -> dict[str, str]:
    """Return {metric_key: metric_value} from match_metrics for this match.

    When a key has several rows the game_end one wins, then the newest.
    """
    out: dict[str, str] = {}
    for key, value in _query(
        METRICS_DB,
        "SELECT metric_key, metric_value FROM match_metrics WHERE match_id=? "
        "ORDER BY CASE WHEN milestone_tag='game_end' THEN 0 ELSE 1 END, id DESC",
        (match_id,),
    ):
        out.setdefault(key, value)
    return out


def _first_int(s: object) -> int | None:
    """Return the first integer in a stored value, or None (also for a runaway digit run)."""
    m = re.search(r"-?\d+", s) if isinstance(s, str) else None
    return int(m.group(0)) if m and len(m.group(0)) <= 18 else None


def _metric_int(metrics: dict, key: str) -> int | None:
    """Return a metric as a non-negative int, reading its summary row if needed."""
    value = _first_int(metrics.get(key) or metrics.get(_SUMMARY_KEYS.get(key)))
    return value if value is not None and value >= 0 else None


def _mode_for_queue(queue_id: object) -> str:
    """Return the match_metrics mode label of a queue id, "" when unmapped."""
    return _SR_QUEUE_MODES.get(queue_id) or mode_key_from_queue_id(queue_id) or ""


def _is_sr(meta: dict) -> bool:
    return (meta.get("mode") or "").startswith("sr")


def _is_remake(meta: dict) -> bool:
    duration = meta.get("duration_s")
    return duration is not None and duration < _REMAKE_MAX_S


def _match_meta(match_id: str) -> dict:
    """Pull match-level facts from rewind_history (champion, mode, result).

    `win` is None when the store holds no result.
    """
    rows = _query(
        REWIND_DB,
        "SELECT tracked_champion_name, queue_id, game_duration_s, "
        "       tracked_win, tracked_kills, tracked_deaths, tracked_assists "
        "FROM matches WHERE match_id=?",
        (match_id,),
    )
    if not rows:
        return {}
    champion, queue_id, duration_s, win, kills, deaths, assists = rows[0]
    return {
        "champion": champion,
        "queue_id": queue_id,
        "duration_s": duration_s,
        "win": None if win is None else bool(win),
        "kills": kills,
        "deaths": deaths,
        "assists": assists,
        "mode": _mode_for_queue(queue_id),
    }


def _pick_game_sense(metrics: dict, meta: dict) -> dict:
    """Pick the Game Sense words. Returns {early, mid, late, *_blurb}.

    The heuristic is deliberately simple and rule-based - an LLM flavor
    pass can re-select words with richer context later. For now:
      EARLY - picks from {Composed, Opportunistic, Hesitant, Chaotic, Steady}
      MID   - picks from {Opportunistic, Tilted, Dominant, Scattered, Chaotic, Reactive}
      LATE  - picks from {Dominant, On Point, Drowning, Scattered, Steady, Hesitant}
    based on match features we can see: CS@10 (Summoner's Rift only), first
    blood, deaths, kill participation, time dead, damage share, longest time
    alive, turret kills. Only the early words come from early-game data; the
    rest read whole-game totals.
    """
    if _is_remake(meta):
        return dict(_REMAKE_GAME_SENSE)
    deaths = meta.get("deaths") or 0
    win = meta.get("win")

    # EARLY phase: look at CS@10, lane prio signals
    cs_at_10 = _metric_int(metrics, "cs_at_10") if _is_sr(meta) else None
    first_blood_self = _metric_int(metrics, "first_blood_self")
    if cs_at_10 is not None and cs_at_10 >= 75:
        early, early_blurb = "Composed", f"CS@10 {cs_at_10} - clean early execution."
    elif first_blood_self == 1:
        early, early_blurb = "Opportunistic", "You took first blood."
    elif cs_at_10 is not None and cs_at_10 < 55:
        early, early_blurb = "Hesitant", f"CS@10 {cs_at_10} - a slow early farm."
    elif deaths >= 3 and (meta.get("duration_s") or 900) < 900:
        early, early_blurb = "Chaotic", "Multiple deaths before 15min - lost early tempo."
    elif cs_at_10 is None and first_blood_self is None:
        early, early_blurb = "Steady", "No early-game data for this match."
    else:
        early, early_blurb = "Steady", "No early standout, no early mistakes."

    # MID phase: KP, time_dead, damage_share
    kp = _metric_int(metrics, "kill_participation_pct")
    time_dead = _metric_int(metrics, "time_dead_summary")
    dmg_share = _metric_int(metrics, "damage_share")
    if kp is not None and kp >= 65 and time_dead is not None and time_dead <= 60:
        mid, mid_blurb = "Opportunistic", f"KP {kp}% with only {time_dead}s dead - you showed up for fights."
    elif time_dead is not None and time_dead >= 180:
        mid, mid_blurb = "Tilted", f"Spent {time_dead}s dead this game - kept rolling into bad fights."
    elif dmg_share is not None and dmg_share >= 30:
        mid, mid_blurb = "Dominant", f"Carrying with a {dmg_share}% damage share."
    elif kp is not None and kp < 40:
        mid, mid_blurb = "Scattered", f"Low KP {kp}% - off-map for the fights."
    elif deaths >= 6:
        mid, mid_blurb = "Chaotic", f"{deaths} deaths compounded over the game."
    elif kp is None:
        mid, mid_blurb = "Reactive", "No fight data for this match."
    else:
        mid, mid_blurb = "Reactive", "Arrived at most fights, none decisively won or lost."

    # LATE phase: match outcome, longest_alive
    longest = _metric_int(metrics, "longest_alive_s")
    if win is None:
        late, late_blurb = "Steady", "No recorded result for this match."
    elif win and longest and longest >= 420:
        late, late_blurb = "Dominant", f"Held {longest}s alive in late - closed the game clean."
    elif win and (turret_kills := _metric_int(metrics, "tower_kills") or 0) >= 3:
        late, late_blurb = "On Point", f"{turret_kills} turret kills - read the siege window."
    elif not win and deaths >= 8:
        late, late_blurb = "Drowning", "Deaths piled up in late - tempo fully reset."
    elif not win and longest and longest < 180:
        late, late_blurb = "Scattered", "No long alive streaks in late - caught repeatedly."
    elif win:
        late, late_blurb = "Steady", "Closed the game without standout late plays."
    else:
        late, late_blurb = "Hesitant", "Late game stayed defensive; no reclamation attempt."

    return {
        "game_sense_early": early,
        "game_sense_early_blurb": early_blurb,
        "game_sense_mid": mid,
        "game_sense_mid_blurb": mid_blurb,
        "game_sense_late": late,
        "game_sense_late_blurb": late_blurb,
    }


def _judge(metrics: dict, meta: dict, metric_key: str, *, have_benchmarks: bool) -> tuple[int | None, str]:
    """Return (value, verdict); verdict is a rank_value label, or strong / weak / ""."""
    if metric_key in _SR_ONLY_METRICS and not _is_sr(meta):
        return None, ""
    value = _metric_int(metrics, metric_key)
    if value is None:
        return None, ""
    if have_benchmarks:
        rank = rank_value(meta["champion"], meta["mode"], metric_key, value)
        if rank != "no-data":
            # All-zero quartiles rank a zero as top quartile; it is no strength.
            return value, "" if rank == "above-p75" and value == 0 else rank
    _label, _unit, strong, weak = _FALLBACKS[metric_key]
    if value >= strong:
        return value, "strong"
    if weak is not None and value <= weak:
        return value, "weak"
    return value, ""


def _pick_what_went(metrics: dict, meta: dict) -> tuple[list[str], list[str]]:
    """Return (what_went_good, what_went_bad) - each a list of 0-5 bullets.

    Rule: top quartile hits vs personal benchmark -> positives; bottom
    quartile -> negatives. A metric the benchmarks cannot rank falls back to
    its hard threshold. A remake gets no bullets.
    """
    if _is_remake(meta):
        return [], []
    champ, mode = meta.get("champion"), meta.get("mode")
    have_benchmarks = games_for(champ, mode) >= _MIN_BENCHMARK_GAMES

    def bullets(candidates: list, ranked: str, flat: str, suffix: str) -> list[str]:
        out = []
        for metric_key, template in candidates:
            value, verdict = _judge(metrics, meta, metric_key, have_benchmarks=have_benchmarks)
            if verdict == ranked:
                out.append(template.format(value=value, **_bench_get(champ, mode, metric_key)))
            elif verdict == flat:
                label, unit, _strong, _weak = _FALLBACKS[metric_key]
                out.append(f"{label} {value}{unit} ({suffix})")
        return out

    goods = bullets(_POSITIVE_CANDIDATES, "above-p75", "strong", "strong")
    bads = bullets(_NEGATIVE_CANDIDATES, "below-p25", "weak", "below threshold")[:_MAX_BULLETS]

    # Death-specific negative if heavy: it keeps a slot when the list is full.
    deaths = meta.get("deaths") or 0
    if deaths >= _HEAVY_DEATHS:
        bads = [*bads[:_MAX_BULLETS - 1], f"Died {deaths} times - position/discipline issue."]
    return goods[:_MAX_BULLETS], bads


def _pick_advice(metrics: dict, meta: dict, goods: list[str], bads: list[str]) -> dict:
    """Pick advice_headline + objective + key points + clips line."""
    win = meta.get("win")
    deaths = meta.get("deaths") or 0

    if _is_remake(meta):
        return {
            "advice_headline": "Remake - nothing to review",
            "advice_objective": "Next game: carry on as planned",
            "key_points_review": "Remake - no points to review",
            "clips_review": "Remake - no clips to review.",
        }
    if win is None:
        headline = "Result not recorded"
        objective = "Review: laning phase + mid-game rotations"
    elif win and deaths <= 3:
        headline = "Clean win - preserve the streak"
        objective = "Next game: same build, same map pace"
    elif win:
        headline = f"Won despite {deaths} deaths - cheese-it-out win"
        objective = "Next game: tighten death discipline, keep the aggression"
    elif deaths >= _HEAVY_DEATHS:
        headline = "Heavy loss - consider a break"
        objective = "Break 15min, single clip review, requeue only if calm"
    else:
        headline = "Close loss - fixable"
        objective = "Review: laning phase + mid-game rotations"

    # Key points: invert the bads into action items (two CS misses are one item)
    key_points = []
    for bad in bads[:3]:
        # Turn "Vision Score 12 - below your 22 p25" into
        # "Push vision to 20+ (you were 12)"
        if "Vision" in bad:
            key_points.append("Push vision score to match your personal p50 target")
        elif "CS" in bad:
            key_points.append("Target matching lane opponent's CS at each 5-minute checkpoint")
        elif "Kill participation" in bad:
            key_points.append("Roam and show up to fights more actively")
        elif "Died" in bad:
            key_points.append("Cut 2 deaths: identify repeated positional error in clips")
        else:
            key_points.append(f"Re-watch and address: {bad}")
    key_points = list(dict.fromkeys(key_points))
    if not key_points and not metrics:
        key_points = ["No metrics recorded for this match"]
    elif not key_points:
        key_points = ["Continue current approach - metrics are at your baseline"]

    clips_review = "Full match - no single clip flagged; review around each death cluster."
    # Try to find a death cluster from match_metrics timeline (if it has death events)
    # For MVP just keep the generic line.

    return {
        "advice_headline": headline,
        "advice_objective": objective,
        "key_points_review": " | ".join(key_points),
        "clips_review": clips_review,
    }


def _game_sense_trend(champ: str, mode: str, phase: str) -> str:
    """Aggregate text_freq for game_sense_<phase> from benchmarks."""
    try:
        from core.benchmarks import text_freq
        freq = text_freq(champ, mode, f"game_sense_{phase}")
    except Exception:  # noqa: BLE001
        freq = {}
    if not freq:
        return ""
    ordered = sorted(freq.items(), key=lambda kv: -kv[1])
    top = ordered[:4]
    total = sum(freq.values())
    return " | ".join(f"{n}x {w}" for w, n in top) + f" (of {total})"


def _pick_digest(meta: dict, metrics: dict) -> dict:
    """Detect cold-streak / slump patterns from session state. Returns
    a digest_* dict. For MVP: leave as 'none' unless obvious signal.
    Real detection logic will query session-scope rows from
    match_metrics (session_id joins) in a future pass."""
    # MVP - no session_id threading yet; leave neutral.
    return {
        "digest_state": "none",
        "digest_label": "-",
        "digest_tooltip": "cross-session digest",
    }


def _action_line(meta: dict, outcome: str | None) -> str:
    """Return the status marker plus the result; an unrecognised outcome text shows as given."""
    if meta["win"] is None:
        label = "RESULT UNKNOWN"
    else:
        label = "VICTORY" if meta["win"] else "DEFEAT"
    if outcome and outcome.strip().lower() not in _OUTCOME_WIN:
        label = outcome
    marker = "\u2713" if meta["win"] else "\u26a0"
    return f"{marker} {label}"


def build_summary(match_id: str, *, puuid: str | None = None,
                  outcome: str | None = None) -> dict:
    """Produce the aftergame payload dict for a given match_id.

    Joins match_metrics + champion_benchmarks + match meta into a
    coherent summary. Safe to call repeatedly; deterministic given the
    same inputs. Returns {} when the match is unknown or unreadable.

    `outcome` ("win" / "victory" / "loss" / "defeat") fills in a result the
    store does not hold; a recorded result always wins. Any other text, such
    as "REMAKE", replaces the label on the action line.
    """
    meta = _match_meta(match_id)
    if not meta:
        return {}
    if meta["win"] is None and outcome:
        meta["win"] = _OUTCOME_WIN.get(outcome.strip().lower())
    metrics = _metric_values_for_match(match_id)
    champ, mode = meta["champion"], meta["mode"]

    goods, bads = _pick_what_went(metrics, meta)

    # Trend (across champion history)
    trend = (_game_sense_trend(champ, mode, "early")
             or _game_sense_trend(champ, mode, "mid")
             or _game_sense_trend(champ, mode, "late"))

    kda = (meta["kills"], meta["deaths"], meta["assists"])
    return {
        **_pick_advice(metrics, meta, goods, bads),
        **_pick_game_sense(metrics, meta),
        **_pick_digest(meta, metrics),
        "what_went_good": goods,
        "what_went_bad": bads,
        "game_sense_trend": f"Last N games: {trend}" if trend else "no trend data yet",
        "kda": "-" if None in kda else "/".join(map(str, kda)),
        "champion": champ,
        "action": _action_line(meta, outcome),
    }


def write_to_client_coaching_data(summary: dict,
                                   target: Path | None = None) -> bool:
    """Merge the summary dict into data/coaching_data.json (client mode).

    Preserves any existing unrelated keys; a target that does not hold a
    JSON object is replaced. Atomic write via tmp.replace.
    Returns True if the file was written.
    """
    if not summary:
        return False
    target = target or (ROOT / "data" / "coaching_data.json")
    try:
        current: Any = {}
        if target.exists():
            try:
                current = json.loads(target.read_text(encoding="utf-8"))
            except ValueError:  # JSONDecodeError and UnicodeDecodeError
                current = {}
        if not isinstance(current, dict):
            current = {}
        # Client-mode payload - merge summary fields in
        current.update(summary)
        current["mode"] = current.get("mode") or "client"
        atomic_write_json(target, current, indent=2)
        return True
    except Exception as exc:  # noqa: BLE001
        # Fail-soft boundary (caller treats False as "not written") but the
        # error must not vanish silently - log it for the ops trail.
        _log.warning("write_to_client_coaching_data failed for %s: %s",
                     target, exc)
        return False


def main(argv: list[str]) -> int:
    """Run the CLI: print one match's summary, and with --write store it."""
    ids = [a for a in argv if not a.startswith("--")]
    if len(ids) != 1:
        _log.error("usage: python -m core.aftergame_summary <match_id> [--write]")
        return 2
    summary = build_summary(ids[0])
    if not summary:
        _log.error("no summary produced for match_id=%s", ids[0])
        return 1
    ok = True
    if "--write" in argv:
        ok = write_to_client_coaching_data(summary)
        _log.info("wrote data/coaching_data.json: %s", ok)
    # ASCII on purpose: a cp1252 console cannot encode the status marker.
    print(json.dumps(summary, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")  # RM-1722: show the INFO lines
    sys.exit(main(sys.argv[1:]))
