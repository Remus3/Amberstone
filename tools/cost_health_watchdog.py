#!/usr/bin/env python3
"""tools/cost_health_watchdog.py - detect-and-propose cost + health watchdog.

Runs every 15 minutes (RC-CostHealthWatchdog scheduled task). Probes:

  - RC daemon health      (ops/runtime/health.json)
  - tracked API spend     (data/spend/YYYY-MM-DD.json) vs a trailing baseline
                          (day-ledgers ONLY - `iter_day_ledgers` keeps the
                          `_match_open.json` / `recent_matches.json` sidecars
                          that also live in that dir out of the baseline)

Detects a cost breach (today > 1.5x the trailing median of prior ACTIVE days,
with an absolute floor so an idle day cannot false-positive against a
near-zero baseline, and the same floor keeping idle days out of it), a
per-lane cost escalation (a purpose lane whose mean USD/call >= 2x its
trailing-baseline cost/call week-over-week - the disk proxy for the
rc_coach_cost_usd_per_call p95 doubling), or a daemon flap (>=3 pid changes
inside the rolling window, or alive=false, or last_reload_ok=false). On any of
these it CLASSIFIES the hot spend purpose to its tier and caller file (from
docs/COST_TRACE.md) and emits a concrete remediation proposal (debounce /
interval / pythonw / prompt-size+cache review).

It only detects + logs + proposes: it never restarts a process and never edits
code or config. RM-1302 removed the old opt-in config write. It lowered a
vision rate key that nothing acted on since b3f7939d5 dropped the token bucket's
last caller on the operator's directive, and it logged that as a remediation.
RM-1305 then removed the bucket and the key.

Exit 0 = healthy, 1 = breach/flap detected (so a wrapper can alert).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import statistics
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path

# Run as ``python tools/cost_health_watchdog.py`` (RC-CostHealthWatchdog), so
# sys.path[0] is tools/ and the repo's own packages are invisible.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import log_rotation  # noqa: E402
from core.polled_json import atomic_write_text  # noqa: E402

_APP = Path(__file__).parent.parent
_HEALTH = _APP / "ops" / "runtime" / "health.json"
_SPEND_DIR = _APP / "data" / "spend"
_STATE = _APP / "ops" / "runtime" / "cost_health_watchdog_state.json"
# S144-Q-124: a non-blank RC_COST_HEALTH_WATCHDOG_LOG replaces the default when
# this module EXECUTES, so every copy of it (one spec-loaded inside a test body
# included, which no attribute scan can reach) logs where the env says.
# tests/conftest.py sets it at import; production never does.
LOG_ENV = "RC_COST_HEALTH_WATCHDOG_LOG"
_LOG = Path((os.environ.get(LOG_ENV) or "").strip()
            or _APP / "logs" / "cost_health_watchdog.log")
# RM-718 (b). `_log_line` appended to this file forever (5.6 MB measured
# 2026-10-26). One process per fire makes this a one-shot writer, so it takes
# RM-718 (a)'s rotate-at-open shape (tools/replay_roster_pull.py
# `_open_log_sink`): about (1 + backups) * max_bytes on disk (each file may
# end one line past the cap; a refused rotation defers it to a later run).
_LOG_MAX_BYTES = log_rotation.DEFAULT_MAX_BYTES
_LOG_BACKUPS = log_rotation.DEFAULT_BACKUP_COUNT

BREACH_MULT = 1.5
FLOOR_ABS_USD = 0.50          # below this, never call it a breach (idle noise)
FLAP_WINDOW_S = 3600.0        # rolling window for pid-change counting
FLAP_PID_CHANGES = 3          # >=3 pid changes in window == flap. Two clean
                              # restarts in a dev/fix session (e.g. a
                              # restart_trigger.txt double-bounce) is benign;
                              # the supervisor relaunches a crashed daemon
                              # within ~5s so a genuine crash loop yields far
                              # more than two changes/hour. alive=false /
                              # last_reload_ok=false still flap immediately,
                              # independent of count.
P95_DOUBLE_MULT = 2.0         # per-lane p95-cost >= 2x trailing baseline == signal
P95_FLOOR_USD = 0.002         # ignore lanes whose p95 is below this (sub-cent noise)
P95_MIN_CALLS = 20            # need this many calls today for a stable p95

# A day-ledger stem is exactly YYYY-MM-DD in ASCII digits. Explicit [0-9]
# rather than \d: \d also matches non-ASCII decimal digits.
_DAY_STEM_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")

# purpose -> (tier, primary caller file: grep `purpose="<name>"` there, a line
# number here drifted). Every `purpose="..."` production literal needs a row, or
# a hot purpose classifies as "unmapped" and the proposal sends the reader to
# wire a call that is already wired (MAIN FIX 2026-10-25: tft_coach). Tiers per
# docs/COST_TRACE.md. Guards: tests/test_cost_health_watchdog_purposes_baseline.py,
# tests/test_cost_health_watchdog_vision_lever_s144p58.py.
PURPOSE_MAP = {
    # HAIKU, not SONNET: the relay bills the model its caller sends and
    # defaults to Haiku. Nothing live sends since S144-R-92 took the TFT reader
    # direct, as RM-868 / RM-869 did the coach readers; the row stays for old
    # ledgers and for an RC that predates the change.
    "vision_relay":   ("HAIKU",  "vision_server/_inference.py"),
    "vision_direct":  ("SONNET", "modes/shared_vision.py"),
    "coach_relay":    ("HAIKU",  "vision_server/_inference.py"),
    "sr_coach":       ("HAIKU",  "coach_integration/_coach.py"),
    "aram_coach":     ("HAIKU",  "coaches/aram_coach.py"),
    "arena_coach":    ("HAIKU",  "coaches/arena_coach.py"),
    "arena_aug_select": ("HAIKU", "coaches/arena_coach.py"),
    "arena_anvil":    ("HAIKU",  "coaches/arena_coach.py"),
    "brawl_coach":    ("HAIKU",  "coaches/brawl_coach.py"),
    "aram_team_analyzer": ("HAIKU", "coaches/aram_team_analyzer.py"),
    "champ_select_coach": ("HAIKU", "coaches/champ_select_coach.py"),
    "experimental_builder": ("HAIKU", "coaches/experimental_builder.py"),
    "replay_coach":   ("HAIKU",  "coaches/replay_coach.py"),
    "tft_coach":      ("HAIKU",  "tft/tft_coach_engine.py"),
    "tft_live_analysis": ("HAIKU", "tft/tft_live_analysis.py"),
    "tft_live_aug_select": ("HAIKU", "tft/tft_live_analysis.py"),
    # HAIKU, not SONNET: the reader's only construction site forwards a model
    # defaulting to claude-haiku-4-5 (tft/tft_vision_reader.py tier note).
    "tft_vision":     ("HAIKU",  "tft/tft_vision_reader.py"),
    "agent7_warm":    ("HAIKU",  "agents/agent7_context/warm_session.py"),
}

# Frame extraction is paced by its reader, not by a coach poll, so a hot vision
# purpose gets the lever that really paces that purpose.
_VISION_ADVICE = {
    "vision_relay": (
        "it has no live sender since S144-R-92, so spend here means the "
        "running RC is older than that fix: restart RC on current code"),
    "tft_vision": (
        "widen the TftLiveAnalysis._loop cadence in tft/tft_live_analysis.py "
        "(one planning scan a round, 20s on augment and god rounds)"),
    "vision_direct": (
        "widen the calling coach's _VISION_INTERVAL (coaches/aram_coach.py, "
        "coaches/arena_coach.py, coaches/brawl_coach.py; forced scans and "
        "ARAM's fast window bypass it)"),
}


def _read_json(p: Path, default):
    """Parsed JSON at `p`, or `default` when unreadable OR of the wrong type."""
    # S144-T-2860: every caller here reads a top-level OBJECT and calls `.get`
    # on it, so a valid document of another type (a list, a number, null) is
    # as unusable as a torn one. It used to raise AttributeError deep in a
    # probe, which ended the run in a traceback (exit 1, the breach code) with
    # no state written and no log line. A document whose type differs from
    # `default`'s is now read as absent.
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default
    if default is not None and not isinstance(doc, type(default)):
        return default
    return doc


def _as_dict(val: object) -> dict:
    """`val` when it is a dict, else an empty dict (S144-T-2861)."""
    return val if isinstance(val, dict) else {}


def _finite_or_none(val: object) -> int | float | None:
    """A finite int / float (never a bool) passed through, anything else None."""
    # S144-T-2863: json.loads accepts the bare NaN / Infinity tokens, so a pid
    # or stamp read from health.json or the state file could carry one into
    # the state this run writes, and json.dumps re-emits it as a non-strict
    # token.
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    if isinstance(val, float) and not math.isfinite(val):
        return None
    return val


def _finite(val, default: float = 0.0) -> float:
    """Coerce a ledger value to a FINITE float.

    A corrupt spend ledger can carry a non-finite ``total_usd`` / per-lane
    ``usd`` / ``calls`` (NaN or +/-Infinity - e.g. a divide-by-zero that leaked
    into the ledger writer). Left unguarded those poison this watchdog two ways:
    (1) every threshold comparison against a NaN is False, so a corrupt ledger
    silently DISABLES breach detection; and (2) ``json.dumps`` serializes them as
    the bare ``NaN`` / ``Infinity`` tokens, which are invalid JSON per RFC 8259 -
    so the watchdog's own stdout report and persisted state file would break any
    strict downstream parser (JS ``JSON.parse``, a Go/Rust cron wrapper). Coerce
    every ledger numeric through here so the math stays sound and the emitted
    JSON stays strict."""
    try:
        f = float(val)
    except (TypeError, ValueError):
        return default
    return f if math.isfinite(f) else default


def _strict(obj: object) -> object:
    """`obj` with every non-finite float replaced by None, at any depth."""
    # S144-T-2863: the state carries forward values read back from disk
    # (incidents, stamps), and json.loads accepts NaN / Infinity, so one bad
    # value would otherwise be re-emitted as a non-strict token on every run.
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {k: _strict(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_strict(v) for v in obj]
    return obj


def _dumps(obj: object, **kw: object) -> str:
    """Strict JSON: non-finite floats become null, never a bare NaN token."""
    return json.dumps(_strict(obj), allow_nan=False, **kw)


def _atomic_write_json(p: Path, obj) -> None:
    """RM-258: through core.polled_json (per-writer scratch name, bounded
    WinError 5 retry, LF bytes). Strict JSON (S144-T-2863)."""
    atomic_write_text(p, _dumps(obj, indent=2, sort_keys=True))


def _age_s(ts):
    if ts is None or isinstance(ts, bool):
        return None
    try:
        if isinstance(ts, (int, float)):
            if not math.isfinite(float(ts)):
                return None
            return max(0.0, time.time() - float(ts))
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return max(0.0, (datetime.now(timezone.utc) - dt).total_seconds())
    except (ValueError, TypeError):
        return None


def iter_day_ledgers(spend_dir: Path) -> list[Path]:
    """Sorted day-ledger FILES in `spend_dir` - sidecars EXCLUDED (RM-165).

    `data/spend/` is not a pure directory of day-files: `core/cost_tracker.py`
    also parks two per-match sidecars there, written at :461-462 off
    `self._spend_dir` (`_match_open.json`, a by_purpose snapshot taken at the
    last match boundary, and `recent_matches.json`, rolling per-match cost;
    the latter is read back at :514). Note the module-level
    `_MATCH_OPEN_PATH` / `_RECENT_MATCHES_PATH` constants at :160-161 are NOT
    the write sites - they are referenced nowhere in `core/`.

    A bare `glob("*.json")` reads both sidecars as if they were day-ledgers.
    `_match_open.json` carries a `by_purpose` block, so it passes every shape
    check downstream, and `_` (0x5F) sorts AFTER every digit (0x30-0x39), so a
    sidecar always lands at the END of the sorted list and is guaranteed to
    survive a `prior[-7:]` trailing window - displacing a genuine day out of
    the baseline and skewing both the daily-total median and the per-lane
    cost-per-call median.

    The filter is deliberately POSITIVE rather than a blacklist of the two
    known sidecars, so a future sidecar parked under any new name is excluded
    without a code change here. Four independent clauses, each one
    load-bearing and each pinned by its own test in
    `tests/test_cost_health_watchdog_glob_rm165.py`:

      is_file()        `glob` matches a DIRECTORY named `<date>.json` too.
      exact `.json`    `Path.glob` is case-INSENSITIVE on Windows (measured:
                       `glob("*.json")` returns `2026-05-01.JSON`), so the
                       suffix must be re-checked case-SENSITIVELY.
      _DAY_STEM_RE     `date.fromisoformat` is broader than YYYY-MM-DD on
                       3.11+: it also accepts the ISO week date
                       `2026-W01-1` (measured on 3.14.4 -> 2025-12-29), which
                       is likewise 10 chars, so a length check does not
                       exclude it. `cost_tracker._ledger_day()` (the day
                       `CostTracker._spend_path` names) only ever emits
                       `date.today().isoformat()`, and nothing before
                       `SPEND_LEDGER_MIN_DATE` (RM-718 (d)), so anything
                       else is a foreign file.
      fromisoformat    calendar validity, which the regex cannot judge
                       (`2026-02-30`, `2026-13-45`).
    """
    out = []
    for f in sorted(spend_dir.glob("*.json")):
        stem = f.stem
        if not f.is_file():
            continue
        if f.name != stem + ".json":
            continue
        if not _DAY_STEM_RE.fullmatch(stem):
            continue
        try:
            date.fromisoformat(stem)
        except ValueError:
            continue
        out.append(f)
    return out


def probe_health(path: Path | None = None) -> dict:
    """Summarize health.json; `path` None reads `_HEALTH` at CALL time."""
    # The old default was bound at import, so a patched `_HEALTH` was never
    # the file main read.
    h = _read_json(_HEALTH if path is None else path, {})
    return {
        "ok": bool(h),
        "pid": _finite_or_none(h.get("pid")),
        "alive": bool(h.get("alive")),
        "last_reload_ok": bool(h.get("last_reload_ok", True)),
        "mode": h.get("mode"),
        "age_s": _age_s(h.get("updated_at")),
    }


def spend_baseline(spend_dir: Path, today: str) -> dict:
    """today_usd, trailing median baseline (prior ACTIVE days, up to 7), breach.

    An ACTIVE day is one whose total clears FLOOR_ABS_USD - the same floor that
    already says TODAY is idle. Idle days (measured: only the warm session
    spends, about $0.002) never form the baseline, or every play day after an
    idle week reads as a breach (measured 2026-10-25: 1.80 against 0.002088,
    exit 1 on every run until local midnight). No prior active day = no
    baseline = no breach, the same rule as no history at all; a spend runaway
    on such a day is still bounded by cost_tracker's daily_budget_usd cap and
    seen by the per-lane cost-per-call signal below. MAIN FIX 2026-10-25 1930.
    """
    today_doc = _read_json(spend_dir / (today + ".json"), {})
    today_usd = _finite(today_doc.get("total_usd", 0.0) or 0.0)
    prior = []
    for f in iter_day_ledgers(spend_dir):
        if f.stem == today:
            continue
        v = _finite(_read_json(f, {}).get("total_usd", 0.0) or 0.0)
        if v > FLOOR_ABS_USD:
            prior.append(v)
    prior = prior[-7:]
    baseline = statistics.median(prior) if prior else 0.0
    breach = (
        today_usd > FLOOR_ABS_USD
        and baseline > 0
        and today_usd > BREACH_MULT * baseline
    )
    return {
        "today_usd": round(today_usd, 6),
        "baseline_usd": round(baseline, 6),
        "samples": len(prior),
        "breach": breach,
        "by_purpose": _as_dict(today_doc.get("by_purpose")),
    }


def percentile(samples: list[float] | tuple[float, ...], pct: float) -> float:
    """Nearest-rank percentile of `samples` (0 < pct <= 100).

    Pure, dependency-free. rank = ceil(pct/100 * N), 1-indexed into the
    sorted sample list (clamped to [1, N]). Hand-checkable: for the 20-value
    list 1..20, p95 -> ceil(0.95*20)=19 -> sorted[18] == 19; p50 ->
    ceil(0.50*20)=10 -> sorted[9] == 10. Empty -> 0.0.
    """
    if not math.isfinite(pct):
        raise ValueError("pct must be finite")
    # A NaN sample makes sorted() order-dependent; drop non-finite samples.
    vals = sorted(f for f in (float(s) for s in samples) if math.isfinite(f))
    n = len(vals)
    if n == 0:
        return 0.0
    if pct <= 0:
        return vals[0]
    if pct >= 100:
        return vals[-1]
    rank = math.ceil((pct / 100.0) * n)
    rank = max(1, min(rank, n))
    return vals[rank - 1]


def _lane_mean_cost(doc: dict) -> dict:
    """{purpose -> mean usd/call} for one day's ledger doc. Lanes with 0
    calls are skipped (no meaningful per-call cost); so is a non-dict block
    or entry (S144-T-2861)."""
    out = {}
    for name, pb in _as_dict(doc.get("by_purpose")).items():
        if not isinstance(pb, dict):
            continue
        calls = _finite(pb.get("calls", 0) or 0)
        usd = _finite(pb.get("usd", 0.0) or 0.0)
        if calls > 0:
            out[name] = usd / calls
    return out


def lane_cost_signals(spend_dir: Path, today: str) -> dict:
    """Per-lane week-over-week cost-per-call escalation.

    The ledger keeps per-day per-lane (usd, calls) aggregates, not per-call
    samples, so the stable available proxy for "p95 cost on this lane" is the
    lane's mean cost per call for the day; we compare today's per-lane mean
    against the trailing-median of prior days' per-lane means and flag any
    lane that has at least P95_MIN_CALLS calls today, a today-cost above
    P95_FLOOR_USD, a positive baseline, and today >= P95_DOUBLE_MULT x
    baseline. `percentile()` is exposed for callers that DO have a per-call
    sample (e.g. scraping the rc_coach_cost_usd_per_call histogram buckets);
    this aggregate path is what the cron can compute from disk.
    """
    today_doc = _read_json(spend_dir / (today + ".json"), {})
    today_means = _lane_mean_cost(today_doc)
    today_block = _as_dict(today_doc.get("by_purpose"))
    today_calls = {
        name: _finite(today_block[name].get("calls", 0) or 0)
        for name in today_means
    }
    prior_series: dict = {}
    for f in iter_day_ledgers(spend_dir):
        if f.stem == today:
            continue
        for name, mean in _lane_mean_cost(_read_json(f, {})).items():
            prior_series.setdefault(name, []).append(mean)
    flagged = []
    lanes = {}
    for name, today_mean in sorted(today_means.items()):
        prior = prior_series.get(name, [])[-7:]
        baseline = statistics.median(prior) if prior else 0.0
        doubled = (
            today_calls.get(name, 0) >= P95_MIN_CALLS
            and today_mean > P95_FLOOR_USD
            and baseline > 0
            and today_mean >= P95_DOUBLE_MULT * baseline
        )
        lanes[name] = {
            "today_cost_per_call": round(today_mean, 8),
            "baseline_cost_per_call": round(baseline, 8),
            "samples": len(prior),
            "calls_today": int(today_calls.get(name, 0)),
            "doubled": doubled,
        }
        if doubled:
            flagged.append(name)
    return {
        "p95_doubled": bool(flagged),
        "flagged_lanes": flagged,
        "lanes": lanes,
    }


def detect_flap(prev_state: dict, health: dict, now: float) -> dict:
    """Track pid changes in a rolling window. Flap = >=N changes, or
    alive=false, or last_reload_ok=false."""
    # S144-T-2862: the stamps come from a file. A non-list, a non-number, a
    # bool or a non-finite stamp is dropped, and so is a FUTURE stamp: one
    # written under a skewed clock stayed "inside" the window until the clock
    # caught up, pinning a flap count for as long as the skew lasted.
    raw = prev_state.get("pid_change_ts", [])
    changes = [
        t for t in (raw if isinstance(raw, list) else [])
        if _finite_or_none(t) is not None and 0 <= now - t <= FLAP_WINDOW_S
    ]
    last_pid = _finite_or_none(prev_state.get("last_pid"))
    cur_pid = _finite_or_none(health.get("pid"))
    if last_pid is not None and cur_pid is not None and cur_pid != last_pid:
        changes.append(now)
    flap = (
        len(changes) >= FLAP_PID_CHANGES
        or not health.get("alive", True)
        or not health.get("last_reload_ok", True)
    )
    return {
        "flap": flap,
        "pid_changes_in_window": len(changes),
        "pid_change_ts": changes,
        "last_pid": cur_pid if cur_pid is not None else last_pid,
    }


def classify(by_purpose: dict) -> dict:
    """Hottest purpose by usd -> tier, caller file, remediation proposal."""
    # S144-T-2861: only dict entries compete, and usd goes through _finite -
    # a non-numeric usd raised ValueError, and a NaN key made max() pick the
    # NaN entry whenever it came first (every compare against NaN is False).
    rows = [(k, v) for k, v in _as_dict(by_purpose).items()
            if isinstance(v, dict)]
    if not rows:
        return {"hot_purpose": None, "tier": None, "file": None,
                "proposal": "no per-purpose data; inspect data/spend"}
    hot = max(rows, key=lambda kv: _finite(kv[1].get("usd", 0.0) or 0.0))
    name = hot[0]
    tier, fil = PURPOSE_MAP.get(name, ("UNKNOWN", "unmapped"))
    if name in _VISION_ADVICE:
        prop = ("hot " + tier + " vision purpose '" + name + "' (" + fil + "); "
                + _VISION_ADVICE[name])
    elif tier == "HAIKU":
        prop = ("hot HAIKU purpose '" + name + "' (" + fil + "); widen the "
                "coach poll interval / add a same-state debounce so identical "
                "game snapshots do not re-pay a Haiku call")
    else:
        prop = ("unmapped purpose '" + name + "'; trace its messages.create "
                "and wire it through cost_tracker.record_call, then debounce")
    return {"hot_purpose": name, "tier": tier, "file": fil, "proposal": prop}


def _log_line(text: str) -> None:
    """Append one stamped line to `_LOG`, rotating it first when oversize.

    Recovers a crashed rotation's scratch even under the cap (this call is the
    writer's open). A refused rotation (another process holds the file)
    normally changes nothing on disk (core/log_rotation.try_rotate rolls back,
    best effort): the line is appended to the oversize file after a one-line
    refusal note. An OSError never escapes: the exit code is the alert.
    """
    try:
        _LOG.parent.mkdir(parents=True, exist_ok=True)
        log_rotation.recover_orphans(_LOG, _LOG_BACKUPS)
        try:
            oversize = _LOG.stat().st_size >= _LOG_MAX_BYTES
        except OSError:
            oversize = False
        err = log_rotation.try_rotate(_LOG, _LOG_BACKUPS) if oversize else None
        stamp = datetime.now(timezone.utc).isoformat()
        with _LOG.open("a", encoding="utf-8", newline="\n") as fh:
            if err is not None:
                fh.write(log_rotation.refusal_note(_LOG, err))
            fh.write(stamp + " " + text + "\n")
    except OSError:
        pass


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--spend-dir", default=str(_SPEND_DIR))
    ap.add_argument("--state", default=str(_STATE))
    args = ap.parse_args(argv)

    now = time.time()
    state_path = Path(args.state)
    prev = _read_json(state_path, {})
    health = probe_health()
    # S144-T-2865: ONE day per run, or a run straddling midnight compares one
    # day's total with the next day's lanes.
    today = date.today().isoformat()
    spend = spend_baseline(Path(args.spend_dir), today)
    lanes = lane_cost_signals(Path(args.spend_dir), today)
    flap = detect_flap(prev, health, now)
    if spend["breach"] or flap["flap"] or lanes["p95_doubled"]:
        cls = classify(spend["by_purpose"])
        if lanes["p95_doubled"]:
            ln = ", ".join(lanes["flagged_lanes"])
            tier, fil = next(
                (PURPOSE_MAP.get(p, ("UNKNOWN", "unmapped"))
                 for p in lanes["flagged_lanes"]
                 if p in PURPOSE_MAP),
                ("UNKNOWN", "unmapped"))
            cls["p95_proposal"] = (
                "per-call cost on lane(s) [" + ln + "] >= "
                + str(P95_DOUBLE_MULT) + "x the trailing baseline cost/call "
                "(week-over-week escalation; primary " + tier + " "
                + fil + "). Inspect prompt/token growth on that lane: a "
                "fatter system prompt, lost cache_control ephemeral marker, "
                "or larger context per call. Detect+log only; propose a "
                "prompt-size / cache-hit review, do not auto-restart")
    else:
        cls = {"hot_purpose": None, "tier": None, "file": None,
               "proposal": None}

    breached = bool(spend["breach"] or flap["flap"] or lanes["p95_doubled"])
    # S144-T-2864: list() of a string split it into characters, and of a
    # number raised; anything but a list of dicts starts a fresh history.
    raw_inc = prev.get("incidents", [])
    incidents = [i for i in (raw_inc if isinstance(raw_inc, list) else [])
                 if isinstance(i, dict)][-49:]
    if breached:
        incident = {
            "at": datetime.now(timezone.utc).isoformat(),
            "cost_breach": spend["breach"],
            "flap": flap["flap"],
            "p95_doubled": lanes["p95_doubled"],
            "p95_flagged_lanes": lanes["flagged_lanes"],
            "today_usd": spend["today_usd"],
            "baseline_usd": spend["baseline_usd"],
            "pid_changes_in_window": flap["pid_changes_in_window"],
            "health_alive": health["alive"],
            "last_reload_ok": health["last_reload_ok"],
            "classification": cls,
        }
        incidents.append(incident)
        _log_line("BREACH " + _dumps({
            "cost": spend["breach"], "flap": flap["flap"],
            "p95_doubled": lanes["p95_doubled"],
            "p95_flagged_lanes": lanes["flagged_lanes"],
            "today_usd": spend["today_usd"],
            "baseline_usd": spend["baseline_usd"],
            "proposal": cls["proposal"],
            "p95_proposal": cls.get("p95_proposal")}))

    state = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "last_pid": flap["last_pid"],
        "pid_change_ts": flap["pid_change_ts"],
        "health": health,
        "spend": {k: v for k, v in spend.items() if k != "by_purpose"},
        "lane_cost": lanes,
        "breached": breached,
        "incidents": incidents,
    }
    _atomic_write_json(state_path, state)

    print(_dumps({
        "breached": breached,
        "cost_breach": spend["breach"],
        "flap": flap["flap"],
        "p95_doubled": lanes["p95_doubled"],
        "p95_flagged_lanes": lanes["flagged_lanes"],
        "today_usd": spend["today_usd"],
        "baseline_usd": spend["baseline_usd"],
        "health_alive": health["alive"],
        "proposal": cls["proposal"],
        "p95_proposal": cls.get("p95_proposal"),
    }))
    return 1 if breached else 0


if __name__ == "__main__":
    sys.exit(main())
