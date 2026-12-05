"""gated_g714_hp_curve.py - G7-14 corpus probe: victim current HP before death, by window.

G7-14 (docs/LIVE_GAME_GATED_SYNC.md GATE 7) asks to replace the 0.5 design
midpoint of ``core/ds_archetype_hp_pct.py`` (the SUSTAINED-archetype value of
the R55 ``target_current_hp_pct`` seam) with a measured average current HP over
a fight, from RC's own corpus. This tool is the one-command, read-only probe of
the only corpus store that holds HP at all.

WHERE THE HP IS. ``data/rewind_history.db`` ``timeline_frames`` keeps no HP
column (``scripts/rewind_scraper.py`` ``parse_frame`` drops ``championStats``).
The raw Match-V5 timelines cached by ``core/riot_api.py`` (key
``match:v5:timeline:<id>``) in ``data/riot_api_cache.db`` table
``cache_immutable`` do keep ``participantFrames.<n>.championStats.health`` and
``healthMax``, one snapshot per ``frameInterval`` (60000 ms).

WHY NOT THE PLAIN SNAPSHOT MEAN. A 60 s snapshot samples the whole game, most
of it out of combat, so its mean answers "how full is HP at minute marks", not
"what HP does a %-current-HP proc see across a fight" (the SUBSTITUTION trap).
It is printed as ``baseline`` only, to show the gap.

THE ESTIMATOR. For each ``CHAMPION_KILL`` at time t, take the victim's
``health / healthMax`` at the last frame T <= t (frame index >= 1; frame 0 is
the pre-spawn snapshot) and keep it when ``t - T <= W`` seconds and the victim
is alive at T. The kill's phase against the 60 s frame grid is independent of
the fight, so the mean over kills is the time-average of the victim's HP over
the last W seconds before death. For a fight of length L that ends in a kill,
the R55 quantity is this curve at W = L. Biases (stated, not corrected):
death-conditioned (fights the target survives are absent), every victim (not
only targets of BotRK 3153 / Hellfire 4017 / Fulmination 443055 holders),
every mode and queue in the cache mixed, shields ignored, patches as cached.

PREDICATE (stated in the G7-14 row before any calibration):
  ready  READY iff the cache exists, every parsed timeline has frameInterval
         60000 (the uniform-phase assumption), and the window W = --fight-length
         holds at least MIN_SAMPLES samples; THIN iff fewer; else INCOMPLETE.
  The tool never proposes a value: choosing L is a policy act, and moving the
  constant stays operator-gated (it re-ranks every SUSTAINED build when the
  DEFAULT-OFF ``assume_archetype_hp_pct`` flag is armed).

READ-ONLY: opens the cache with ``mode=ro``; prints aggregates only, never a
match id, game id or player id; never ticks a row. A cached timeline is bytes
RC did not author: a non-finite or out-of-range number is no reading (never a
dead or a full victim), a frame whose timestamp is not a real int in
0..MAX_TS_MS is off the time grid (the grid is read in time order), a row
json cannot parse (too deep included) is counted ``bad_json``, and a
``frameInterval`` is printed by value only when it is a real int in
1..MAX_TS_MS, else as its JSON type (never its content).

USAGE (from a worktree it reads the MAIN checkout's data/)
    python tools/gated_g714_hp_curve.py
    python tools/gated_g714_hp_curve.py --fight-length 8 --json
Exit 0 = READY, 1 = THIN or INCOMPLETE, 2 = cache absent or unreadable,
3 = REFUSED (a usage error, or a --fight-length that is not a finite number
above 0), before the cache is opened.
"""
from __future__ import annotations

import argparse
import bisect
import json
import math
import sqlite3
import statistics
import sys
from pathlib import Path
from typing import Any, Iterable, Iterator

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from tools.gated_frame_readback import main_checkout  # noqa: E402

CACHE_REL = Path("data") / "riot_api_cache.db"
TIMELINE_KEY_PREFIX = "match:v5:timeline:"
EXPECTED_FRAME_INTERVAL_MS = 60000
DEFAULT_WINDOWS = (5, 10, 20, 30, 45, 60)
MIN_SAMPLES = 1000
DESIGN_VALUE = 0.5  # core/ds_archetype_hp_pct.py SUSTAINED value (pinned by test)
EXIT_REFUSED = 3
# a timestamp / interval past this (about 11.6 days of ms) is junk, not a game
MAX_TS_MS = 10 ** 9
_TYPE_TAGS = ((bool, "<bool>"), ((int, float), "<number>"), (str, "<str>"),
              (list, "<list>"), (dict, "<object>"))


def _ms(v: object) -> int | None:
    # a real int (never a bool) in 0..MAX_TS_MS, else None
    if isinstance(v, bool) or not isinstance(v, int):
        return None
    return v if 0 <= v <= MAX_TS_MS else None


def _real(v: object) -> float | None:
    # a finite float of a real int / float (never a bool), else None
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    try:
        f = float(v)
    except OverflowError:
        return None
    return f if math.isfinite(f) else None


def _interval_label(v: object) -> str:
    # a ``frameInterval`` by value only when a sane int, else by JSON type: a
    # dict / list would print any string inside it (RM-906) and str() of a
    # huge int raises ValueError
    if v is None:
        return "None"
    if _ms(v) is not None and v > 0:
        return str(v)
    return next((tag for kind, tag in _TYPE_TAGS if isinstance(v, kind)),
                f"<{type(v).__name__}>")


def hp_fraction(participant_frame: Any) -> float | None:
    """``health / healthMax`` capped at 1.0, or None when either is missing."""
    if not isinstance(participant_frame, dict):
        return None
    cs = participant_frame.get("championStats")
    if not isinstance(cs, dict):
        return None
    # NaN read as 0.0 (dead), inf as 1.0 (full), a huge int raised OverflowError
    h, hm = _real(cs.get("health")), _real(cs.get("healthMax"))
    if h is None or hm is None or hm <= 0:
        return None
    x = h / hm
    return min(1.0, max(0.0, x)) if math.isfinite(x) else None


def _info(timeline: Any) -> dict:
    if not isinstance(timeline, dict):
        return {}
    info = timeline.get("info")
    return info if isinstance(info, dict) else {}


def _frames(timeline: Any) -> list:
    frames = _info(timeline).get("frames")
    return [f for f in frames if isinstance(f, dict)] if isinstance(frames, list) else []


def _grid(frames: list) -> tuple[list[int], list[dict]]:
    # frames after frame 0 with a usable timestamp, in time order: a junk
    # timestamp read as -1 sat mid-list and unsorted the bisect, a bool read
    # as 0 / 1 ms, and the list's own order is not trusted either
    keyed = [(ts, i, f) for i, f in enumerate(frames)
             if i >= 1 and (ts := _ms(f.get("timestamp"))) is not None]
    keyed.sort()  # (ts, index) is unique, so a dict is never compared
    return [r[0] for r in keyed], [r[2] for r in keyed]


def snapshot_fractions(timeline: Any) -> list[float]:
    """Every participant's HP fraction at every frame after frame 0."""
    out: list[float] = []
    for f in _frames(timeline):
        ts = _ms(f.get("timestamp"))
        if ts is None or ts <= 0:
            continue
        pfs = f.get("participantFrames")
        for pf in (pfs.values() if isinstance(pfs, dict) else ()):
            x = hp_fraction(pf)
            if x is not None:
                out.append(x)
    return out


def kill_window_samples(timeline: Any, windows: Iterable[float]) -> dict[str, Any]:
    """Victim HP fraction at the last frame before each kill, bucketed by window."""
    ws = sorted({float(w) for w in windows})
    samples: dict[float, list[float]] = {w: [] for w in ws}
    counts = {"kills": 0, "no_prior_frame": 0, "no_hp": 0, "dead_at_frame": 0}
    frames = _frames(timeline)
    stamps, grid = _grid(frames)
    for f in frames:
        events = f.get("events")
        for e in (events if isinstance(events, list) else ()):
            if not isinstance(e, dict) or e.get("type") != "CHAMPION_KILL":
                continue
            t, victim = _ms(e.get("timestamp")), e.get("victimId")
            if t is None or isinstance(victim, bool) or not isinstance(victim, int):
                continue
            counts["kills"] += 1
            i = bisect.bisect_right(stamps, t) - 1
            if i < 0:
                counts["no_prior_frame"] += 1
                continue
            pfs = grid[i].get("participantFrames")
            x = hp_fraction(pfs.get(str(victim)) if isinstance(pfs, dict) else None)
            if x is None:
                counts["no_hp"] += 1
                continue
            if x <= 0.0:
                counts["dead_at_frame"] += 1
                continue
            gap_s = (t - stamps[i]) / 1000.0
            for w in ws:
                if gap_s <= w:
                    samples[w].append(x)
    return {"samples": samples, "counts": counts}


def summarize(values: list[float]) -> dict[str, Any]:
    if not values:
        return {"n": 0}
    s = sorted(values)

    def q(p: float) -> float:
        return round(s[int(p * (len(s) - 1))], 4)

    return {"n": len(s), "mean": round(statistics.fmean(s), 4),
            "p25": q(0.25), "p50": q(0.5), "p75": q(0.75)}


def iter_cached_timelines(db_path: Path, stats: dict[str, int]) -> Iterator[dict]:
    """Parsed timelines from the cache, opened read-only; bad rows are counted."""
    uri = Path(db_path).resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    try:
        cur = conn.execute(
            "SELECT response_json FROM cache_immutable WHERE key LIKE ?",
            (TIMELINE_KEY_PREFIX + "%",))
        for (raw,) in cur:
            stats["rows"] += 1
            try:
                doc = json.loads(raw)
            except (TypeError, ValueError, RecursionError):
                # too deep for json is one bad row, not a dead probe
                stats["bad_json"] += 1
                continue
            if isinstance(doc, dict):
                yield doc
            else:
                stats["bad_json"] += 1
    finally:
        conn.close()


def build_report(timelines: Iterable[dict], windows: Iterable[float],
                 fight_length: float | None = None) -> dict[str, Any]:
    ws = sorted({float(w) for w in windows} | ({float(fight_length)} if fight_length else set()))
    pooled: dict[float, list[float]] = {w: [] for w in ws}
    counts = {"timelines": 0, "kills": 0, "no_prior_frame": 0, "no_hp": 0, "dead_at_frame": 0}
    intervals: dict[str, int] = {}
    baseline: list[float] = []
    for tl in timelines:
        counts["timelines"] += 1
        iv = _interval_label(_info(tl).get("frameInterval"))
        intervals[iv] = intervals.get(iv, 0) + 1
        baseline.extend(snapshot_fractions(tl))
        res = kill_window_samples(tl, ws)
        for k, v in res["counts"].items():
            counts[k] += v
        for w, vals in res["samples"].items():
            pooled[w].extend(vals)
    curve = [{"window_s": w, **summarize(pooled[w])} for w in ws]
    uniform = bool(intervals) and set(intervals) == {str(EXPECTED_FRAME_INTERVAL_MS)}
    report: dict[str, Any] = {
        "counts": counts, "frame_intervals": intervals, "uniform_phase": uniform,
        "baseline_all_snapshots": summarize(baseline), "curve": curve,
        "design_value": DESIGN_VALUE, "min_samples": MIN_SAMPLES,
    }
    if fight_length:
        at = next(row for row in curve if row["window_s"] == float(fight_length))
        report["at_fight_length"] = at
        if not counts["timelines"] or not uniform:
            report["ready"] = "INCOMPLETE"
        else:
            report["ready"] = "READY" if at["n"] >= MIN_SAMPLES else "THIN"
    else:
        report["ready"] = "INCOMPLETE"
    return report


def _text(report: dict[str, Any]) -> str:
    c = report["counts"]
    lines = [
        f"G7-14 corpus probe (read-only): {c['timelines']} cached timelines, "
        f"{c['kills']} CHAMPION_KILL events",
        f"skipped: no prior frame {c['no_prior_frame']}, no hp {c['no_hp']}, "
        f"victim dead at frame {c['dead_at_frame']}",
        f"frame intervals ms: {report['frame_intervals']} (uniform: {report['uniform_phase']})",
        f"baseline (all snapshots, NOT a fight average): {report['baseline_all_snapshots']}",
    ]
    for row in report["curve"]:
        lines.append(f"W<={row['window_s']:g}s before death: {row}")
    if "at_fight_length" in report:
        lines.append(f"at fight length: {report['at_fight_length']}")
    lines.append(f"design value {report['design_value']}; ready: {report['ready']}")
    return "\n".join(lines)


def _fight_length(text: str) -> float:
    # --fight-length is a finite number of seconds above 0: nan raised
    # StopIteration out of build_report, inf wrote a bare Infinity, 0 was
    # silently ignored and a negative graded THIN on no sample
    v = float(text)
    if not math.isfinite(v) or v <= 0:
        raise ValueError(text)
    return v


def main(argv: list[str] | None = None) -> int:
    doc = (__doc__ or "").strip()
    ap = argparse.ArgumentParser(description=doc.splitlines()[0] if doc else "G7-14 corpus probe")
    ap.add_argument("--data-root", help="root holding data/riot_api_cache.db")
    ap.add_argument("--fight-length", type=_fight_length, default=None,
                    help="seconds, finite and above 0; adds W = L to the curve and grades it")
    ap.add_argument("--json", action="store_true")
    try:
        a = ap.parse_args(argv)
    except SystemExit as exc:
        # --help exits 0; a usage error exits 2, which is the "cache absent"
        # code here, so it reads EXIT_REFUSED instead
        if not exc.code:
            return 0
        sys.stderr.write("REFUSED: usage error (see above)\n")
        return EXIT_REFUSED
    root = Path(a.data_root) if a.data_root else (main_checkout(_ROOT) or _ROOT)
    db = root / CACHE_REL
    if not db.is_file():
        print(f"cache absent: {CACHE_REL.as_posix()}", file=sys.stderr)
        return 2
    stats = {"rows": 0, "bad_json": 0}
    try:
        report = build_report(iter_cached_timelines(db, stats), DEFAULT_WINDOWS, a.fight_length)
    except sqlite3.Error as exc:
        print(f"cache unreadable: {type(exc).__name__}", file=sys.stderr)
        return 2
    report["cache_rows"] = stats
    print(json.dumps(report, indent=2, sort_keys=True) if a.json else _text(report))
    return 0 if report["ready"] == "READY" else 1


if __name__ == "__main__":
    raise SystemExit(main())
