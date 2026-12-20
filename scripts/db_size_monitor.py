"""Track the growth of RC's local data.

Sizes the stores in TARGETS and writes the result to
data/coach_reference/db_sizes.json. A SQLite store includes its -wal, -shm
and -journal files.

Limits, each with its override:
  data/rewind_history.db    2 GB    --max-rewind-gb
  data/riot_api_cache.db    2 GB    --max-cache-gb  (core/data_retention.py's cap)
  logs/                     500 MB  --max-logs-mb
  data/spend/               50 MB   --max-spend-mb

The other stores are listed without a limit.

Exit codes:
  0  every limited store that exists was measured and is under its limit
  1  at least one limit is breached
  2  no verdict: a limited store could not be measured, none of them exists
     (a fresh clone), the JSON could not be written, or an argument is bad

Run:
  python scripts/db_size_monitor.py             human-readable
  python scripts/db_size_monitor.py --json      machine-readable
  python scripts/db_size_monitor.py --no-write  leave the JSON file alone
"""
from __future__ import annotations

import argparse
import json
import math
import os
import stat
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

ROOT = Path(__file__).resolve().parent.parent
# Run as `python scripts/db_size_monitor.py`, sys.path[0] is scripts/ and
# `core` is not importable without the repo root on the path.
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.data_retention import DEFAULT_MAX_CACHE_BYTES  # noqa: E402
from core.polled_json import atomic_write_json  # noqa: E402

OUT = ROOT / "data" / "coach_reference" / "db_sizes.json"

_MB = 1024**2
_GB = 1024**3

DEFAULT_THRESHOLDS = {
    "rewind_history.db": 2 * _GB,
    "riot_api_cache.db": DEFAULT_MAX_CACHE_BYTES,
    "logs": 500 * _MB,
    "data/spend": 50 * _MB,
}

# (label, path under ROOT, key in the thresholds or None)
TARGETS = (
    ("data/rewind_history.db", "data/rewind_history.db", "rewind_history.db"),
    ("data/riot_api_cache.db", "data/riot_api_cache.db", "riot_api_cache.db"),
    ("data/match_history.db", "data/match_history.db", None),
    ("data/match_metrics.db", "data/match_metrics.db", None),
    ("data/decisions.db", "data/decisions.db", None),
    ("data/db (per-mode)", "data/db", None),
    ("data/coach_trace.jsonl", "data/coach_trace.jsonl", None),
    ("data/spend", "data/spend", "data/spend"),
    ("logs", "logs", "logs"),
)

_SIDECARS = ("-wal", "-shm", "-journal")


def _file_size(path: Path, errors: list[OSError]) -> int:
    """Size one file; a file that is gone is 0, any other failure is 0 and kept in `errors`."""
    try:
        return path.stat().st_size
    except FileNotFoundError:
        return 0
    except OSError as exc:
        errors.append(exc)
        return 0


def _measure(path: Path) -> tuple[bool, int, str | None]:
    """Return (exists, bytes, error); with an error the bytes are only what could be read."""
    try:
        mode = path.stat().st_mode
    except FileNotFoundError:
        return False, 0, None
    except OSError as exc:
        return True, 0, str(exc)
    errors: list[OSError] = []
    if stat.S_ISDIR(mode):
        walk = os.walk(path, onerror=errors.append)
        total = sum(_file_size(Path(d, name), errors) for d, _, names in walk for name in names)
        errors = [e for e in errors if not isinstance(e, FileNotFoundError)]
    else:
        sidecars = _SIDECARS if path.suffix == ".db" else ()
        total = sum(_file_size(path.with_name(path.name + s), errors) for s in ("", *sidecars))
    return True, total, str(errors[0]) if errors else None


def collect() -> dict:
    """Measure every store in TARGETS."""
    rows = []
    for label, rel, _key in TARGETS:
        exists, size, error = _measure(ROOT / rel)
        rows.append({
            "label": label,
            "path": rel if exists else None,
            "exists": exists,
            "bytes": size,
            "error": error,
        })
    return {"generated_at": datetime.now(timezone.utc).isoformat(), "rows": rows}


def evaluate(report: dict, thresholds: dict) -> list[dict]:
    """Return one entry per store that is over its limit."""
    breaches = []
    by_label = {r["label"]: r for r in report["rows"]}
    for label, _rel, key in TARGETS:
        cap = thresholds.get(key)
        row = by_label.get(label)
        if cap is not None and row and row["bytes"] > cap:
            breaches.append({
                "label": label,
                "bytes": row["bytes"],
                "threshold": cap,
                "over_by": row["bytes"] - cap,
            })
    return breaches


def _problems(report: dict, breaches: list[dict]) -> list[str]:
    """Say why a report without these breaches would still not be a clean one."""
    limited = {label for label, _rel, key in TARGETS if key}
    rows = [r for r in report["rows"] if r["label"] in limited]
    if not any(r["exists"] for r in rows):
        return ["nothing to check: no store with a limit exists here"]
    over = {b["label"] for b in breaches}
    return [f"{r['label']} could not be measured: {r['error']}"
            for r in rows if r["error"] and r["label"] not in over]


def _fmt(b: float) -> str:
    units = ["B", "KB", "MB", "GB", "TB"]
    f = float(b)
    i = 0
    while f >= 1024 and i < len(units) - 1:
        f /= 1024
        i += 1
    return f"{f:6.2f} {units[i]}"


def _limit(unit: int) -> Callable[[str], int]:
    """Return an argparse type: a finite size of 0 or more in `unit`, as bytes."""
    def size(text: str) -> int:
        value = float(text) * unit
        if not math.isfinite(value) or value < 0:
            raise ValueError(text)
        return int(value)
    return size


def _text_report(report: dict, problems: list[str]) -> str:
    """Render the report as ASCII.

    The weekly agent6 health report captures this text and is asserted to be
    ASCII by tests/test_smart_quote_hygiene.py, and a cp1252 pipe cannot
    encode much else.
    """
    when = datetime.fromisoformat(report["generated_at"]).astimezone()
    lines = [f"DB / log sizes ({when:%Y-%m-%d %H:%M})", "-" * 60]
    for r in report["rows"]:
        mark = "?" if r["error"] else " " if r["exists"] else "x"
        lines.append(f"  {mark} {r['label']:<28} {_fmt(r['bytes'])}")
    lines.append("")
    if report["breaches"]:
        lines.append(f"WARNING: {len(report['breaches'])} threshold breach(es):")
        lines += [f"  {b['label']:<28} {_fmt(b['bytes'])} > {_fmt(b['threshold'])} (over by {_fmt(b['over_by'])})"
                  for b in report["breaches"]]
    lines += [f"WARNING: {p}" for p in problems]
    if not report["breaches"] and not problems:
        lines.append("ok all sizes under threshold.")
    return "\n".join(lines).encode("ascii", "backslashreplace").decode("ascii")


def main(argv: list[str] | None = None) -> int:
    """Measure, save and print; see the module docstring for the exit codes."""
    ap = argparse.ArgumentParser(description="Track the growth of RC's local data.")
    ap.add_argument("--json", action="store_true", help="print the report as JSON")
    ap.add_argument("--no-write", action="store_true", help=f"do not write {OUT.name}")
    for flag, key, unit in (("--max-rewind-gb", "rewind_history.db", _GB), ("--max-cache-gb", "riot_api_cache.db", _GB),
                            ("--max-logs-mb", "logs", _MB), ("--max-spend-mb", "data/spend", _MB)):
        ap.add_argument(flag, dest=key, type=_limit(unit), default=DEFAULT_THRESHOLDS[key], metavar="N")
    args = vars(ap.parse_args(argv))

    thresholds = {key: args[key] for key in DEFAULT_THRESHOLDS}
    report = collect()
    breaches = evaluate(report, thresholds)
    problems = _problems(report, breaches)
    report.update(breaches=breaches, thresholds=thresholds, problems=problems)

    write_failed = False
    if not args["no_write"]:
        try:
            atomic_write_json(OUT, report)
        except OSError as exc:
            write_failed = True
            print(f"warning: write {OUT}: {exc}", file=sys.stderr)

    print(json.dumps(report, indent=2) if args["json"] else _text_report(report, problems))
    if breaches:
        return 1
    return 2 if problems or write_failed else 0


if __name__ == "__main__":
    sys.exit(main())
