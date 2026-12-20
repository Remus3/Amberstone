"""USD per lane commit per lane, printed next to MAIN's baseline (RM-2205, W50-RC-4)."""
# MAIN ruling 2026-12-13 (docs/rulings/2026-12-13-mf5-lane-restart.md) item 2: true-audit
# re-arms only at opus effort medium (RM-2139); its first 20 runs after the restart are
# the trial, and RC prints USD per commit for them next to the 3.78 baseline.
#
# Read-only. Runs and USD: the kit usage rows (ops/loop/control/headless_usage.jsonl,
# note lane-s144-<lane>, cost_usd). Commits: the s144 driver's cycle rows
# (ops/loop/control/lane_prompts/s144_<lane>_cycles.jsonl, own_commits), the same
# lane-local count lane_run_ledger.daily_figures and _window use: made on lane/<lane>,
# not yet landed, and a merger may still drop them. A cycle is credited to the usage
# row of its lane whose ts falls inside [started, ended + JOIN_GRACE_S]; a run with no
# such cycle is counted as unattributed, so a broken join reads as a number, never as
# a silent zero. Measured 2026-12-13: 629 of 632 true-audit rows join, lag 0-4 s.
#
# Those files are gitignored and live only in the MAIN checkout, so the default --root
# is the main checkout of this one (core.claude_project.main_checkout), never a linked
# worktree's empty copy; a missing usage file is named on stderr (rc stays 0). A row
# whose cost_usd is not a finite number (the kit writes null for an unpriced, crashed
# run) still counts as a run, adds 0 USD and is counted as unpriced on the line. A junk
# row (bad time, junk own_commits, not a dict) is skipped or credits 0, never raises.
#
# Usage: python tools/rc_lane_cost.py --trial            (the MF-5 trial view)
#        python tools/rc_lane_cost.py --lane repo --last 50
#        python tools/rc_lane_cost.py --since 2026-12-14 [--first N] [--effort medium]
from __future__ import annotations

import argparse
import json
import math
import operator
import sys
from datetime import datetime, timedelta
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
try:
    from core.claude_project import main_checkout
    from ops.loop import lane_run_ledger as ledger
except ModuleNotFoundError:  # run as a script: the repo root is not on sys.path
    sys.path.insert(0, str(_ROOT))
    from core.claude_project import main_checkout
    from ops.loop import lane_run_ledger as ledger

# MAIN ORDER 2026-12-13-1546 (W50-RC-4) and the ruling's item 2 name 3.78 as the
# true-audit high-effort baseline; RC re-derives 3.77 USD per lane commit over
# 2026-11-01..2026-12-05 from the same rows (lane_run_ledger._window).
BASELINE_USD_PER_COMMIT = {"true-audit": 3.78}
JOIN_GRACE_S = 300.0


def default_root(base: Path | None = None) -> Path:
    """Return the main checkout of ``base`` (default: this checkout); never raises."""
    return main_checkout(_ROOT if base is None else base)


def _when(value: object) -> datetime | None:
    """Parse an ISO time or date as an aware datetime (naive reads as local), else None."""
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
        # astimezone() on a naive time outside the platform's range raises OSError
        # (Windows, year 1) or OverflowError; such a row has no usable time.
        return parsed if parsed.tzinfo else parsed.astimezone()
    except (ValueError, OverflowError, OSError):
        return None


def _since(value: str | None) -> datetime | None:
    """Parse a since bound; an unparseable one raises ValueError, never drops the filter."""
    if value is None:
        return None
    lo = _when(value)
    if lo is None:
        msg = f"since is not an ISO time or date: {value!r}"
        raise ValueError(msg)
    return lo


def _cost(row: dict) -> float | None:
    """Return a usage row's cost_usd as a finite float, None when unpriced or junk."""
    cost = row.get("cost_usd")
    if isinstance(cost, bool) or not isinstance(cost, (int, float)):
        return None
    cost = float(cost)
    return cost if math.isfinite(cost) else None


def _commit_count(value: object) -> int:
    """Return own_commits as a non-negative int; junk (bool, float, text, negative) is 0."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return 0
    return value


def _lane_rows(usage: list, lane: str, since: str | None, effort: str | None) -> list:
    """Return the lane's usage rows, oldest first, at/after since and on effort."""
    lo = _since(since)
    rows = []
    for row in usage:
        if not isinstance(row, dict) or row.get("note") != ledger.LANE_NOTE_PREFIX + lane:
            continue
        when = _when(row.get("ts"))
        if when is None:
            continue
        if (lo is None or when >= lo) and (effort is None or row.get("effort") == effort):
            rows.append((when, row))
    rows.sort(key=operator.itemgetter(0))
    return rows


def _commits_for(rows: list, cycles: list, lane: str) -> tuple[int, int]:
    """Return (commits, unattributed runs): each cycle credits the one run inside it."""
    grace = timedelta(seconds=JOIN_GRACE_S)
    spans = []
    for cyc in cycles:
        if not isinstance(cyc, dict) or cyc.get("lane") != lane:
            continue
        start, end = _when(cyc.get("started")), _when(cyc.get("ended"))
        if start is None or end is None:
            continue
        try:
            spans.append((start, end + grace, _commit_count(cyc.get("own_commits"))))
        except OverflowError:  # ended at the top of datetime's range: no usable span
            continue
    commits = unattributed = 0
    for when, _row in rows:
        hit = next((span for span in spans if span[0] <= when <= span[1]), None)
        if hit is None:
            unattributed += 1
            continue
        spans.remove(hit)
        commits += hit[2]
    return commits, unattributed


def lane_cost(usage: list, cycles: list, lane: str, window: dict | None = None) -> dict:
    """Return one lane's runs, USD, commits, USD per commit; a bad window since is ValueError."""
    window = window or {}
    first, last, effort = window.get("first"), window.get("last"), window.get("effort")
    rows = _lane_rows(usage, lane, window.get("since"), effort)
    if first is not None:
        rows = rows[:max(first, 0)]
    if last is not None:
        rows = rows[-last:] if last > 0 else []
    costs = [_cost(row) for _when_, row in rows]
    usd = sum(cost for cost in costs if cost is not None)
    commits, unattributed = _commits_for(rows, cycles, lane)
    return {
        "lane": lane, "effort": effort, "runs": len(rows), "usd": round(usd, 2),
        "commits": commits, "unattributed_runs": unattributed,
        "unpriced_runs": sum(cost is None for cost in costs),
        "usd_per_run": round(usd / len(rows), 2) if rows else None,
        "usd_per_commit": round(usd / commits, 2) if commits else None,
        "baseline_usd_per_commit": BASELINE_USD_PER_COMMIT.get(lane),
        "from": rows[0][1].get("ts") if rows else None,
        "to": rows[-1][1].get("ts") if rows else None,
    }


def trial(usage: list, cycles: list, since: str | None = None) -> dict:
    """Return each run-counted trial lane: its first N runs at the trial effort."""
    out = {}
    for lane, runs in sorted(ledger.EFFORT_TRIAL_RUNS.items()):
        doc = lane_cost(usage, cycles, lane, {"since": since, "first": runs,
                                              "effort": ledger.EFFORT_TRIAL[lane]})
        doc["trial_runs"] = runs
        doc["trial_complete"] = doc["runs"] >= runs
        out[lane] = doc
    return out


def _money(value: float | None) -> str:
    """Format USD to cents, or n/a."""
    return "n/a" if value is None else f"{value:.2f}"


def _ascii(text: object) -> str:
    """Return text with every non-ASCII character backslash-escaped."""
    return str(text).encode("ascii", "backslashreplace").decode("ascii")


def format_line(doc: dict) -> str:
    """Render one lane as a single ASCII line, baseline included when one is known."""
    runs = f"{doc['runs']}/{doc['trial_runs']}" if "trial_runs" in doc else str(doc["runs"])
    parts = [f"{_ascii(doc['lane'])}: runs {runs}", f"usd {doc['usd']:.2f}",
             f"commits {doc['commits']}", f"usd/run {_money(doc['usd_per_run'])}",
             f"usd/commit {_money(doc['usd_per_commit'])}"]
    if doc.get("baseline_usd_per_commit") is not None:
        parts.append(f"baseline {doc['baseline_usd_per_commit']:.2f}")
    tail = f"effort {_ascii(doc['effort'] or 'any')}, unattributed {doc['unattributed_runs']}"
    if doc.get("unpriced_runs"):
        tail += f", unpriced {doc['unpriced_runs']}"
    return " ".join(parts) + f" ({tail})"


def parse_args(argv: list | None = None) -> argparse.Namespace:
    """Parse the CLI; --root stays None unless given (resolved in collect)."""
    ap = argparse.ArgumentParser(description="Read-only USD per lane commit per lane.")
    ap.add_argument("--root", help="checkout holding ops/loop/control; default: the main "
                                   "checkout of this one")
    ap.add_argument("--trial", action="store_true",
                    help="each EFFORT_TRIAL_RUNS lane, first N runs at its trial effort")
    ap.add_argument("--lane", action="append", help="lane name (repeatable); default all")
    ap.add_argument("--since", help="ISO time or date; naive reads as local")
    ap.add_argument("--first", type=int, help="first N runs from --since")
    ap.add_argument("--last", type=int, help="latest N runs")
    ap.add_argument("--effort", help="only runs the kit logged at this effort")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    if args.since is not None and _when(args.since) is None:
        # Reject (rc 2) rather than run unfiltered: a dropped bound reads as a real figure.
        ap.error(f"--since is not an ISO time or date: {args.since!r}")
    return args


def collect(args: argparse.Namespace) -> dict:
    """Read the usage and cycle rows under the resolved root and return the lane docs."""
    root = Path(args.root) if args.root else default_root()
    upath = root / ledger.USAGE_REL
    if not upath.is_file():
        sys.stderr.write(f"rc_lane_cost: no usage file at {_ascii(upath)}\n")
    usage, cycles = ledger.usage_rows(root), ledger.cycle_rows(root)
    if args.trial:
        return trial(usage, cycles, since=args.since)
    prefix = ledger.LANE_NOTE_PREFIX
    lanes = args.lane or sorted({str(r.get("note"))[len(prefix):] for r in usage
                                 if isinstance(r, dict)
                                 and str(r.get("note") or "").startswith(prefix)})
    window = {"since": args.since, "first": args.first, "last": args.last,
              "effort": args.effort}
    return {lane: lane_cost(usage, cycles, lane, window) for lane in lanes}


def main(argv: list | None = None) -> int:
    """Print the per-lane cost lines (or --json) and return 0."""
    args = parse_args(argv)
    docs = collect(args)
    if args.json:
        sys.stdout.write(json.dumps(docs, indent=2, sort_keys=True) + "\n")
    else:
        for doc in docs.values():
            sys.stdout.write(format_line(doc) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
