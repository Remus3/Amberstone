"""Build champion_benchmarks.json from match_metrics.db.

Aggregates the stored metrics by (champion, mode) and emits per-metric
percentile distributions (p25/p50/p75) so the coach can compare a value
against the user's own historical performance on that champion.

Output: data/coach_reference/champion_benchmarks.json, read by
core.benchmarks:

{
  "generated_at": "2026-04-24T03:00:00+00:00",
  "source_rows": 94598,
  "provenance_breakdown": {"source_truth": 94598},
  "provenance_weights": {"source_truth": 1.0, ...},
  "champions": {
    "Tristana|sr_ranked": {
      "games": 47,
      "metrics": {
        "cs_at_10": {"p25": 70, "p50": 78, "p75": 85, "avg": 77.8,
                     "n": 45, "weighted_n": 45.0},
        ...
      },
      "text_freq": {"game_sense_early": {"Composed": 27, ...}}
    },
    ...
  }
}

What counts as a sample:
  - One value per match and metric. The live recorder repeats a metric on
    every tick, so the game_end row wins, then the newest row.
  - A game is a match that contributes at least one value below. Readings of
    an arbitrary moment (gold_current and the like) are not benchmarks.
  - A remake (a finished match under REMAKE_MAX_S) is not a game.
  - A negative count or a percentage outside 0..100 is not a sample.
  - longest_alive_s 0 means the player never died (Match-V5 reports 0), so it
    reads as the length of the game.
  - Champions are keyed by DDragon id: the live rows hold display names
    ("Kai'Sa"), the retro-filled rows hold ids ("Kaisa").

Text metrics are counted, not averaged, so the coach can say "your most
common Game Sense early rating is Composed (58% of games)".

Usage:
  python scripts/build_champion_benchmarks.py [--db PATH] [--out PATH]

Exit codes: 0 written; 1 the write failed; 2 refused (bad arguments, or a
store that is missing, unreadable or holds no usable row). A refused run
leaves the existing output as it is.
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Run as `python scripts/build_champion_benchmarks.py`, sys.path[0] is scripts/
# and `core` is not importable without the repo root on the path.
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.archetype_picks import canonical_champion_id  # noqa: E402
from core.benchmarks import MATCH_V5_IDS  # noqa: E402
from core.polled_json import atomic_write_json  # noqa: E402

# Per-row weighting by provenance tier. Coach-confidence scaling - see
# memory feedback_metric_provenance_tagging. source_truth = 1.0 baseline,
# inferred rows contribute less to the aggregate.
PROVENANCE_WEIGHTS = {
    "source_truth":    1.00,
    "inferred_tight":  0.75,
    "inferred_wide":   0.40,
}
_UNKNOWN_WEIGHT = 0.40

METRICS_DB = ROOT / "data" / "match_metrics.db"
OUT = ROOT / "data" / "coach_reference" / "champion_benchmarks.json"

# Metrics whose first integer token is the numeric signal (e.g.
# "68% * 20/33 team" -> 68; "82 CS * +10 vs Ezreal" -> 82). For these we
# compute percentile distributions across matches.
NUMERIC_METRICS = {
    "kill_participation_pct",
    "time_alive_pct",
    "damage_share",
    "cs_at_10", "cs_at_15",
    "vision_score",
    "longest_alive_s",
    "cs_at_10_str", "csd_at_15_str",
    "level_at_10",
    "gold_at_10", "gold_at_15",
    "xp_at_10",
    "first_blood_time_s", "first_tower_time_s",
}

# The retrofill stores these two as a summary row only.
SUMMARY_KEYS = {
    "damage_share": "damage_share_summary",
    "vision_score": "vision_summary",
}

# Text metrics where frequency distribution is more useful than average.
TEXT_FREQ_METRICS = {
    "game_sense_early", "game_sense_mid", "game_sense_late",
    "digest_state", "tilt_meter",
    "build_deviation",
}

_PERCENT_METRICS = frozenset(
    {"kill_participation_pct", "time_alive_pct", "damage_share"})
_MAX_PERCENT = 100
_SIGNED_METRICS = frozenset({"csd_at_15_str"})

# Same line as core.aftergame_summary and scripts/build_carry_benchmarks.py.
REMAKE_MAX_S = 300
# A longer digit run is junk, not a metric.
_MAX_DIGITS = 18


def _first_int(s: object) -> int | None:
    """Return the first integer in a stored value, or None."""
    m = re.search(r"-?\d+", s) if isinstance(s, str) else None
    return int(m.group(0)) if m and len(m.group(0)) <= _MAX_DIGITS else None


def _percentiles(values: list[tuple[float, float]]) -> dict:
    """Return the percentiles and weighted mean of (value, weight) tuples.

    Percentiles are computed on raw values (unweighted - so p50 still reflects
    the true sample midpoint); avg is provenance-weighted.
    """
    if not values:
        return {}
    vs = sorted(v for v, _ in values)

    def _pct(p: float) -> float:
        k = (len(vs) - 1) * p
        lo = int(k)
        hi = min(lo + 1, len(vs) - 1)
        frac = k - lo
        return round(vs[lo] * (1 - frac) + vs[hi] * frac, 2)

    total_w = sum(w for _, w in values)
    return {
        "p25": _pct(0.25),
        "p50": _pct(0.50),
        "p75": _pct(0.75),
        "avg": round(sum(v * w for v, w in values) / total_w, 2),
        "n":   len(values),
        "weighted_n": round(total_w, 2),
    }


def _champion_id(name: object) -> str:
    """Return the DDragon id of a stored champion name, "" when it names none."""
    name = name.strip() if isinstance(name, str) else ""
    if not name or "|" in name or name.lower() == "unknown":
        return ""
    return MATCH_V5_IDS.get(name) or canonical_champion_id(name)


def _sample(key: str, value: object, length_s: object) -> float | None:
    """Return the metric's usable number, or None when the value holds none."""
    v = _first_int(value)
    if v is None or (v < 0 and key not in _SIGNED_METRICS):
        return None
    if key in _PERCENT_METRICS and v > _MAX_PERCENT:
        return None
    if key == "longest_alive_s" and v == 0:
        known = isinstance(length_s, (int, float)) and length_s > 0
        return float(length_s) if known else None
    return float(v)


def _label(value: object) -> str:
    """Return a text metric's label, "" when the value holds none."""
    text = value.strip() if isinstance(value, str) else ""
    return "" if text == "-" else text


def _read_store(db: Path) -> tuple[dict[str, int], list[tuple]]:
    """Return (row count per provenance, the benchmark rows, preferred first)."""
    wanted = json.dumps(sorted(NUMERIC_METRICS | TEXT_FREQ_METRICS
                               | set(SUMMARY_KEYS.values())))
    # as_uri percent-encodes '#', '?' and '%', which a raw f"file:{path}"
    # would cut or decode.
    uri = db.absolute().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as conn:
        conn.execute("BEGIN")  # one snapshot for both reads
        provenance = dict(conn.execute(
            "SELECT provenance, COUNT(*) FROM match_metrics GROUP BY 1"))
        rows = conn.execute(
            "SELECT champion, mode, match_id, metric_key, metric_value, "
            "provenance, recorded_at_game_time_s FROM match_metrics "
            "WHERE metric_key IN (SELECT value FROM json_each(?)) "
            "AND match_id NOT IN ("
            "SELECT match_id FROM match_metrics WHERE milestone_tag='game_end' "
            "GROUP BY match_id HAVING MAX(recorded_at_game_time_s) < ?) "
            "ORDER BY CASE WHEN milestone_tag='game_end' THEN 0 ELSE 1 END, "
            "id DESC", (wanted, REMAKE_MAX_S)).fetchall()
    return provenance, rows


def _by_match(rows: list[tuple]) -> dict[tuple[str, str], dict]:
    """Return {(champion, mode): {match id: {metric key: first row seen}}}."""
    groups: dict = defaultdict(lambda: defaultdict(dict))
    for name, mode, match_id, key, value, provenance, length_s in rows:
        champ = _champion_id(name)
        if not champ or not isinstance(mode, str) or not mode or "|" in mode:
            continue
        weight = PROVENANCE_WEIGHTS.get(provenance, _UNKNOWN_WEIGHT)
        groups[champ, mode][match_id].setdefault(key, (value, weight, length_s))
    return groups


def _match_samples(stored: dict) -> tuple[dict[str, tuple], dict[str, str]]:
    """Return one match's usable (value, weight) numbers and text labels."""
    numbers: dict[str, tuple] = {}
    for key in NUMERIC_METRICS:
        row = stored.get(key) or stored.get(SUMMARY_KEYS.get(key))
        v = _sample(key, row[0], row[2]) if row else None
        if v is not None:
            numbers[key] = (v, row[1])
    labels = {key: _label(stored[key][0])
              for key in TEXT_FREQ_METRICS & stored.keys()}
    return numbers, {key: text for key, text in labels.items() if text}


def _aggregate(rows: list[tuple]) -> dict[str, dict]:
    """Return the "champions" mapping built from rows, preferred first."""
    out: dict[str, dict] = {}
    for (champ, mode), matches in sorted(_by_match(rows).items()):
        numbers: dict[str, list] = defaultdict(list)
        texts: dict[str, Counter] = defaultdict(Counter)
        games = 0
        for stored in matches.values():
            match_numbers, match_texts = _match_samples(stored)
            for key, sample in match_numbers.items():
                numbers[key].append(sample)
            for key, text in match_texts.items():
                texts[key][text] += 1
            games += bool(match_numbers or match_texts)
        if not games:
            continue
        entry: dict = {
            "games": games,
            "metrics": {k: _percentiles(v) for k, v in sorted(numbers.items())},
        }
        if texts:
            entry["text_freq"] = {k: dict(c) for k, c in sorted(texts.items())}
        out[f"{champ}|{mode}"] = entry
    return out


def main(argv: list[str] | None = None) -> int:
    """Build the benchmark file. Returns the exit code."""
    parser = argparse.ArgumentParser(
        description="Build champion_benchmarks.json from match_metrics.db")
    parser.add_argument("--db", type=Path, default=METRICS_DB,
                        help="path to match_metrics.db (default: repo data/)")
    parser.add_argument("--out", type=Path, default=OUT,
                        help="output JSON (default: data/coach_reference/)")
    args = parser.parse_args(argv)

    if not args.db.exists():
        print(f"ERROR: {args.db} doesn't exist - run "
              "retrofill_match_metrics.py first", file=sys.stderr)
        return 2
    try:
        provenance, rows = _read_store(args.db)
    except sqlite3.Error as exc:
        print(f"ERROR: cannot read {args.db}: {exc}", file=sys.stderr)
        return 2

    champions = _aggregate(rows)
    if not champions:
        print(f"ERROR: {args.db} holds no usable metric - {args.out} is left "
              "as it is", file=sys.stderr)
        return 2

    total_rows = sum(provenance.values())
    try:
        # core.benchmarks reads this file at runtime, hence the atomic write.
        atomic_write_json(args.out, {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "source_rows": total_rows,
            "provenance_breakdown": provenance,
            "provenance_weights": PROVENANCE_WEIGHTS,
            "champions": champions,
        })
    except OSError as exc:
        print(f"ERROR: cannot write {args.out}: {exc}", file=sys.stderr)
        return 1

    print(f"wrote {args.out}: {len(champions)} champion rows from "
          f"{total_rows} metric rows")
    return 0


if __name__ == "__main__":
    sys.exit(main())
