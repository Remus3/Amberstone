"""
scripts/champion_drift_alerts.py - weekly champion drift report.

Compares each champion's recent Summoner's Rift games (data/match_history.db,
table `matches`, mode 'SR', the last --days days) with that champion's
benchmark distribution in data/coach_reference/champion_benchmarks.json, and
flags a metric whose recent median sits at least --drop-pct percent below the
benchmark p50, given at least --min-games usable recent values.

Benchmark schema (written by scripts/build_champion_benchmarks.py, read the
same way by core/benchmarks.py):
    {"champions": {"<DDragonId>|<mode>": {"metrics": {"<metric>": {"p50": n}}}}}
The SR benchmark modes are tried in BENCH_MODES order; the first whose p50 for
the metric is a finite positive number wins, and the alert names it.

Only metrics present on BOTH sides are compared (METRICS): the match table's
kp_pct against the benchmark's kill_participation_pct, both percentages. The
match table's cs_per_min / gold_per_min have no benchmark counterpart (the
builder emits cs_at_10 / gold_at_10 snapshots, a different quantity), so they
are not compared. Champion names are matched across name forms: the match
table holds Live Client display names ("Kai'Sa", "Wukong") and the benchmark
keys hold DDragon ids ("Kaisa", "MonkeyKing"). A champion with recent games
but no usable benchmark is listed as unbenchmarked, never silently dropped.

Run by the agent6 weekly RC-health audit, which records the exit code and the
stdout. Exit codes: 0 = assessed (drifts found or not); 2 = cannot assess (a
bad argument, or a missing / unreadable / wrongly shaped DB or benchmark
file). A run that cannot assess prints the reason to stderr, never "No drift
detected", and leaves --out untouched. The DB is opened read-only;
drift_alerts.json is written atomically unless --no-write.

Run:
    $env:LOCALAPPDATA/Programs/Python/Python314/python.exe scripts/champion_drift_alerts.py
    $env:LOCALAPPDATA/Programs/Python/Python314/python.exe scripts/champion_drift_alerts.py --json
    $env:LOCALAPPDATA/Programs/Python/Python314/python.exe scripts/champion_drift_alerts.py --champ Vayne --days 14
"""
from __future__ import annotations

import argparse
import json
import math
import sqlite3
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Run as `python scripts/champion_drift_alerts.py`, sys.path[0] is scripts/ and
# `core` is not importable without the repo root on the path - the alerts
# write then failed on every documented run.
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.polled_json import atomic_write_json  # noqa: E402 - needs ROOT on sys.path

MATCH_DB     = ROOT / "data" / "match_history.db"
BENCHMARKS   = ROOT / "data" / "coach_reference" / "champion_benchmarks.json"
ALERTS_OUT   = ROOT / "data" / "coach_reference" / "drift_alerts.json"

DEFAULT_DAYS    = 7
DEFAULT_MIN_GAMES = 3
# Drift threshold: a metric has "drifted" when its recent p50 is at least this
# many percent below the benchmark p50.
DEFAULT_DROP_PCT = 10
MAX_DAYS = 3650

# The match-table mode compared, and the benchmark modes tried for it, in
# preference order (sr_ranked first: the canonical reference).
MATCH_MODE = "SR"
BENCH_MODES = ("sr_ranked", "sr", "sr_flex")

# (match-table column, benchmark metric key). Both sides are percentages 0-100.
METRICS = (
    ("kp_pct", "kill_participation_pct"),
)
_PERCENT_FIELDS = frozenset({"kp_pct"})

# Champion names that no punctuation / case folding can bridge: display name
# (folded) -> DDragon id (folded).
_NAME_ALIASES = {
    "wukong": "monkeyking",
    "nunuwillump": "nunu",
    "renataglasc": "renata",
}
# Placeholder champion values a writer stores when it could not resolve one.
_NOT_A_CHAMPION = frozenset({"", "unknown"})


class DriftInputError(RuntimeError):
    """The DB or the benchmark file cannot be used, so nothing was measured."""


def _fold(name) -> str:
    """Name-form-insensitive champion key: "Kai'Sa", "KaiSa", "kaisa" -> "kaisa";
    known display / id pairs (Wukong / MonkeyKing) fold to one key."""
    if not isinstance(name, str):
        return ""
    folded = "".join(ch for ch in name.casefold() if ch.isalnum())
    return _NAME_ALIASES.get(folded, folded)


def _ro_uri(path: Path) -> str:
    """A percent-encoded, read-only SQLite uri for ``path``."""
    return Path(path).resolve().as_uri() + "?mode=ro"


def _bench() -> dict:
    """The parsed benchmark document; raises DriftInputError when the
    file is missing, unreadable, not JSON or not an object with a champions
    object."""
    try:
        raw = BENCHMARKS.read_bytes()
    except FileNotFoundError:
        raise DriftInputError("benchmark file missing") from None
    except OSError as exc:
        raise DriftInputError(f"benchmark file unreadable ({type(exc).__name__})") from None
    try:
        doc = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, RecursionError) as exc:
        # ValueError covers JSONDecodeError and UnicodeDecodeError.
        raise DriftInputError(f"benchmark file is not JSON ({type(exc).__name__})") from None
    if not isinstance(doc, dict) or not isinstance(doc.get("champions"), dict):
        raise DriftInputError("benchmark file has no champions object")
    return doc


def _recent_rows(days: int) -> list[dict]:
    """SR rows of the last ``days`` days. Raises DriftInputError when
    the DB is missing or unreadable; never creates or writes it."""
    if not MATCH_DB.is_file():
        raise DriftInputError("match database missing")
    # The writer (core/match_db.py) stamps local wall-clock "%Y-%m-%d %H:%M:%S",
    # so the cutoff is local wall clock in the same text form.
    cutoff = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    try:
        conn = sqlite3.connect(_ro_uri(MATCH_DB), uri=True)
    except sqlite3.Error as exc:
        raise DriftInputError(f"match database unreadable ({type(exc).__name__})") from None
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT * FROM matches WHERE mode = ? AND timestamp >= ?",
            (MATCH_MODE, cutoff),
        ).fetchall()
    except sqlite3.Error as exc:
        raise DriftInputError(f"match database unreadable ({exc})") from None
    finally:
        conn.close()
    return [dict(r) for r in rows]


def _median(values: list[float]) -> float:
    # Drop None AND non-finite (inf/nan): SQLite stores IEEE-754 doubles, so a
    # corrupt/computed metric column can hold inf/nan. A nan in the sort poisons
    # the midpoint and inf propagates into pct_below -> a bare Infinity/NaN JSON
    # token in drift_alerts.json.
    vs = sorted(v for v in values if v is not None and math.isfinite(v))
    if not vs:
        return 0.0
    n = len(vs)
    return vs[n // 2] if n % 2 else (vs[n // 2 - 1] + vs[n // 2]) / 2


def _number(val) -> float | None:
    """A finite real (not a bool, not a str / bytes) as float, else None."""
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    out = float(val)
    return out if math.isfinite(out) else None


def _recent_value(row: dict, field: str) -> float | None:
    """The row's usable value for ``field``, or None when it is missing."""
    val = _number(row.get(field))
    if val is None:
        return None
    if field in _PERCENT_FIELDS:
        if not 0.0 <= val <= 100.0:
            return None
        # kp_pct DEFAULT 0 is "never recorded" whenever the row has a kill or
        # an assist: zero participation with a takedown is impossible.
        if val == 0.0 and ((_number(row.get("kills")) or 0) + (_number(row.get("assists")) or 0)) > 0:
            return None
    return val


def _bench_index(champions: dict) -> dict[str, dict[str, dict]]:
    """folded champion -> mode -> metrics dict, from "<Champion>|<mode>" keys.
    A key or row of the wrong shape costs only itself."""
    index: dict[str, dict[str, dict]] = defaultdict(dict)
    for key, entry in champions.items():
        if not isinstance(key, str) or "|" not in key or not isinstance(entry, dict):
            continue
        metrics = entry.get("metrics")
        if not isinstance(metrics, dict):
            continue
        champ, mode = key.rsplit("|", 1)
        folded = _fold(champ)
        if folded and mode in BENCH_MODES:
            index[folded][mode] = metrics
    return index


def _bench_p50(by_mode: dict[str, dict], bm_key: str) -> tuple[float, str] | None:
    """(p50, mode) from the first BENCH_MODES row with a finite positive p50."""
    for mode in BENCH_MODES:
        stats = (by_mode.get(mode) or {}).get(bm_key)
        if not isinstance(stats, dict):
            continue
        p50 = _number(stats.get("p50"))
        if p50 is not None and p50 > 0:
            return p50, mode
    return None


def _validate(days, min_games, drop_pct) -> None:
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= MAX_DAYS:
        raise ValueError(f"days must be an int in 1..{MAX_DAYS}, got {days!r}")
    if isinstance(min_games, bool) or not isinstance(min_games, int) or min_games < 1:
        raise ValueError(f"min_games must be an int >= 1, got {min_games!r}")
    pct = _number(drop_pct)
    if pct is None or not 0.0 < pct <= 100.0:
        raise ValueError(f"drop_pct must be a finite number in (0, 100], got {drop_pct!r}")


def compute_report(*, days: int = DEFAULT_DAYS, min_games: int = DEFAULT_MIN_GAMES,
                   drop_pct: float = DEFAULT_DROP_PCT, champ: str = "") -> dict:
    """{"alerts": [...], "unbenchmarked": [champion, ...]}.

    Raises ValueError on a bad argument and DriftInputError when the
    inputs cannot be read. Alerts are ordered by pct_below (largest first),
    then champion, then metric.
    """
    _validate(days, min_games, drop_pct)
    champions = _bench().get("champions")
    if not isinstance(champions, dict):
        raise DriftInputError("benchmark file has no champions object")
    index = _bench_index(champions)
    if not index:
        raise DriftInputError("benchmark file has no SR champion rows")
    rows = _recent_rows(days)
    if champ:
        # --champ matches in any name form ("kaisa" finds "Kai'Sa").
        want = _fold(champ)
        rows = [r for r in rows if _fold(r.get("champion")) == want]

    by_champ: dict[str, list[dict]] = defaultdict(list)
    names: dict[str, str] = {}
    for r in rows:
        name = r.get("champion")
        folded = _fold(name)
        if not isinstance(name, str) or folded in _NOT_A_CHAMPION:
            continue
        by_champ[folded].append(r)
        names.setdefault(folded, name)

    alerts: list[dict] = []
    unbenchmarked: list[str] = []
    for folded, samples in by_champ.items():
        champ_name = names[folded]
        benchmarked = False
        for field, bm_key in METRICS:
            ref = _bench_p50(index.get(folded, {}), bm_key)
            if ref is None:
                continue
            benchmarked = True
            values = [v for v in (_recent_value(s, field) for s in samples) if v is not None]
            if len(values) < min_games:
                continue
            bm_p50, bm_mode = ref
            recent_p50 = _median(values)
            pct_below = (1.0 - recent_p50 / bm_p50) * 100.0
            if math.isfinite(pct_below) and pct_below >= drop_pct:
                alerts.append({
                    "champion":       champ_name,
                    "metric":         bm_key,
                    "recent_field":   field,
                    "recent_p50":     round(recent_p50, 2),
                    "benchmark_p50":  round(bm_p50, 2),
                    "benchmark_mode": bm_mode,
                    "pct_below":      round(pct_below, 1),
                    "samples":        len(values),
                    "window_days":    days,
                })
        if not benchmarked:
            unbenchmarked.append(champ_name)
    alerts.sort(key=lambda a: (-a["pct_below"], a["champion"], a["metric"]))
    unbenchmarked.sort()
    return {"alerts": alerts, "unbenchmarked": unbenchmarked}


def compute_drifts(*, days: int = DEFAULT_DAYS, min_games: int = DEFAULT_MIN_GAMES,
                   drop_pct: float = DEFAULT_DROP_PCT, champ: str = "") -> list[dict]:
    """The alerts of compute_report()."""
    return compute_report(days=days, min_games=min_games,
                          drop_pct=drop_pct, champ=champ)["alerts"]


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Weekly champion drift report (SR).")
    ap.add_argument("--days", type=int, default=DEFAULT_DAYS)
    ap.add_argument("--min-games", type=int, default=DEFAULT_MIN_GAMES)
    ap.add_argument("--drop-pct", type=float, default=DEFAULT_DROP_PCT)
    ap.add_argument("--champ", default="")
    ap.add_argument("--json", action="store_true",
                    help="Emit JSON only (machine-readable).")
    ap.add_argument("--out", type=Path, default=ALERTS_OUT,
                    help="Path to write JSON alerts (default: data/coach_reference/drift_alerts.json).")
    ap.add_argument("--no-write", action="store_true",
                    help="Don't persist alerts to --out.")
    ap.add_argument("--db", type=Path, default=None,
                    help="Match database to read (default: data/match_history.db).")
    ap.add_argument("--benchmarks", type=Path, default=None,
                    help="Benchmark file (default: data/coach_reference/champion_benchmarks.json).")
    return ap


def main(argv: list[str] | None = None) -> int:
    ap = _parser()
    args = ap.parse_args(argv)
    global MATCH_DB, BENCHMARKS
    if args.db is not None:
        MATCH_DB = args.db
    if args.benchmarks is not None:
        BENCHMARKS = args.benchmarks
    try:
        report = compute_report(
            days=args.days, min_games=args.min_games,
            drop_pct=args.drop_pct, champ=args.champ,
        )
    except ValueError as exc:
        ap.error(str(exc))  # exits 2
    except DriftInputError as exc:
        print(f"drift check unavailable: {exc}", file=sys.stderr)
        return 2

    alerts = report["alerts"]
    payload = {
        "alerts": alerts,
        "unbenchmarked": report["unbenchmarked"],
        "window_days": args.days,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
    if args.json:
        print(json.dumps(payload, indent=2, allow_nan=False))
    else:
        if not alerts:
            print(f"No drift detected in last {args.days} day(s).")
        else:
            print(f"Found {len(alerts)} drift(s) (>={args.drop_pct}% below benchmark p50):")
            for a in alerts:
                print(f"  {a['champion']:<14} {a['metric']:<23} "
                      f"recent={a['recent_p50']:>7.2f}  bench={a['benchmark_p50']:>7.2f} "
                      f"({a['benchmark_mode']})  -{a['pct_below']}%  ({a['samples']} games)")
        if report["unbenchmarked"]:
            print(f"No SR benchmark for: {', '.join(report['unbenchmarked'])}")

    if not args.no_write:
        try:
            atomic_write_json(args.out, payload)
        except (OSError, TypeError, ValueError) as exc:
            print(f"warning: write {args.out}: {type(exc).__name__}: {exc}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
