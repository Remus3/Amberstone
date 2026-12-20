"""LAND DUE lines for the lane status file (MAIN ORDER 2026-11-14 0930 section 3, Fleet
Insights W46: 593 commits on seven lane branches; repo 158, uiux and true-audit 106).

For each lane: `git rev-list --count main..lane/<lane>` in the MAIN checkout, one line
"<lane> <n> ahead of main", and " LAND DUE" on any lane MORE than LAND_DUE_AT (100) ahead.
stamp() merges the block into ops/loop/control/progress/s144-lanes.json as "land_due".
The kit's write_progress rewrites that file whole and has no extra-key door, so the s144
rotator calls stamp() right after each write_progress (as it does RC-4's stamp_daily); the
counts are cached TTL_S seconds so a busy poll costs no git calls.

Hardening (s144 true-audit, S144-T-1595..1600):
- stamp() counts BEFORE it reads the status file, so a rewrite made while git runs is
  merged, never reverted by a stale read-modify-write.
- ahead_counts() spends ONE total budget (BUDGET_S) across all lanes: each call's timeout
  is the budget left, and once it is spent the remaining lanes read unavailable with no
  git call, so a wedged git stalls the rotator at most BUDGET_S, not lanes x 60 s.
- A count that is not a non-negative int (bool, str, float, negative, non-ASCII digits)
  reads as unavailable ("?"), never as a number and never as a TypeError.
- The cache treats a backward or non-finite clock as expired, so a clock step never pins
  stale counts.
- A bare str `lanes` is ONE lane, never one lane per character.
- The CLI prints its lines first; a --stamp failure is one stderr line and exit 1.
A failed count is cached like a good one, for TTL_S, so a wedged git is not re-run on
every poll.

CLI (read-only unless --stamp): python -m ops.loop.lane_status_landdue [--stamp]

Stdlib plus core/polled_json (atomic write), ASCII only.
"""
from __future__ import annotations

import argparse
import datetime
import json
import subprocess
import sys
import time
from pathlib import Path

LAND_DUE_AT = 100
TTL_S = 120.0
BUDGET_S = 60.0
STATUS_REL = Path("ops/loop/control/progress/s144-lanes.json")
LANES = ("gated", "queue", "uiux", "research", "ds", "repo", "true-audit")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_CACHE: dict = {}


def _lane_tuple(lanes) -> tuple:
    """A bare str is one lane name; anything else is iterated."""
    if isinstance(lanes, str):
        return (lanes,)
    return tuple(lanes)


def _count(n):
    """A non-negative int, or None for anything else (bool, str, float, negative)."""
    if isinstance(n, bool) or not isinstance(n, int) or n < 0:
        return None
    return n


def ahead_counts(root, lanes, *, main: str = "main", run=None, budget_s: float = BUDGET_S,
                 clock=None) -> dict:
    """{lane: commits on lane/<lane> not on `main`}; None when git cannot count it or
    the shared time budget is spent."""
    run = run or subprocess.run
    clock = clock or time.monotonic
    deadline = clock() + float(budget_s)
    out = {}
    for lane in _lane_tuple(lanes):
        left = deadline - clock()
        if not left > 0:
            out[lane] = None
            continue
        try:
            r = run(["git", "rev-list", "--count", f"{main}..lane/{lane}"], cwd=str(root),
                    capture_output=True, text=True, encoding="utf-8", errors="replace",
                    timeout=left, creationflags=NO_WINDOW)
            text = (r.stdout or "").strip()
            ok = r.returncode == 0 and text.isascii() and text.isdigit()
            out[lane] = int(text) if ok else None
        except subprocess.TimeoutExpired:
            out[lane] = None
            deadline = clock()  # git is wedged: the rest are not tried
        except (OSError, subprocess.SubprocessError, ValueError):
            out[lane] = None
    return out


def land_due_lines(counts: dict, threshold: int = LAND_DUE_AT) -> list:
    lines = []
    for lane, raw in counts.items():
        n = _count(raw)
        if n is None:
            lines.append(f"{lane} ? ahead of main (count unavailable)")
        else:
            lines.append(f"{lane} {n} ahead of main" + (" LAND DUE" if n > threshold else ""))
    return lines


def land_due_block(counts: dict, threshold: int = LAND_DUE_AT) -> dict:
    clean = {lane: _count(n) for lane, n in counts.items()}
    return {
        "at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "threshold": threshold,
        "lanes": {lane: {"ahead": n, "land_due": n is not None and n > threshold}
                  for lane, n in clean.items()},
        "due": [lane for lane, n in clean.items() if n is not None and n > threshold],
        "lines": land_due_lines(clean, threshold),
    }


def cached_counts(root, lanes, *, run=None, cache=None, now=None) -> dict:
    cache = _CACHE if cache is None else cache
    now = time.time() if now is None else float(now)
    lanes = _lane_tuple(lanes)
    key = (str(root), lanes)
    hit = cache.get(key)
    # 0 <= age: a backward step (or an inf stamp) is expired; a NaN fails both tests
    if hit is not None and 0 <= now - hit[0] < TTL_S:
        return dict(hit[1])
    counts = ahead_counts(root, lanes, run=run)
    cache[key] = (now, counts)
    return dict(counts)


def stamp(root, lanes=LANES, *, status_path=None, counts=None, run=None, cache=None,
          now=None) -> dict:
    """Merge the LAND DUE block into the lane status file as "land_due", atomically.
    The counts are taken FIRST, so the read-modify-write window holds no git call.
    Raises OSError / ValueError on an unreadable status file, a too-deep one included
    (its RecursionError on read or write-back becomes ValueError, S144-P-1304); the
    driver's caller swallows them. A UTF-8 BOM is read and not written back.
    Returns the block."""
    from core.polled_json import atomic_write_bytes  # noqa: PLC0415
    path = Path(status_path) if status_path else Path(root) / STATUS_REL
    if counts is None:
        counts = cached_counts(root, lanes, run=run, cache=cache, now=now)
    block = land_due_block(counts)
    try:
        doc = json.loads(path.read_text(encoding="utf-8-sig"))
    except RecursionError:
        msg = f"status file nests too deep: {path}"
        raise ValueError(msg) from None
    if not isinstance(doc, dict):
        raise ValueError(f"status file is not an object: {path}")
    doc["land_due"] = block
    try:
        body = json.dumps(doc).encode("ascii", "replace")
    except RecursionError:
        msg = f"status file nests too deep to write back: {path}"
        raise ValueError(msg) from None
    atomic_write_bytes(path, body)
    return block


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=str(Path(__file__).resolve().parents[2]))
    ap.add_argument("--stamp", action="store_true", help="also merge into the status file")
    args = ap.parse_args(argv)
    counts = ahead_counts(args.root, LANES)
    sys.stdout.write("\n".join(land_due_lines(counts)) + "\n")
    if args.stamp:
        try:
            stamp(args.root, LANES, counts=counts)
        except (OSError, ValueError) as exc:
            msg = f"stamp failed: {type(exc).__name__}: {exc}".replace("\n", " ")
            sys.stderr.write(msg[:400] + "\n")
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
