"""
core/cost_tracker.py - central cost tracking + cost-control gates.

AUDIT 2026-04-28 (proposals 5.4, 5.5, 5.7, 5.8 + 2.1, 2.2):

  - record_call(model, input_tokens, output_tokens, cache_read, cache_write):
    daily spend ledger at data/spend/YYYY-MM-DD.json (atomic-written).
  - allow_call(): hard daily cap from ops/rc_config.json.
  - banner_state(): ok / warn (>= 75%) / over (>= 100%) for dashboard.
  - vision_dedupe_get/put(): 2-second TTL cache keyed by frame_ts + prompt
    hash so the same frame doesn't re-pay across two coach loops.
  - coach_disabled(mode): reads `disabled_coaches` from config; the
    dashboard ops tab writes this list via /api/coach/toggle.

The tracker is a process-wide singleton (`get_tracker()`); threads are
serialized by an internal lock. The daily ledger is ALSO written by the
separate vision server process, so each read-modify-write of it holds a
cross-process file lock too (`ledger_file_lock`, S144-Q-230). Spend file
writes use the shared atomic JSON helper from `core.polled_json`; reads go
through `_read_json_file`, which tells a missing file from one that exists
but cannot be read, so a failed read is never written back as an empty file.
"""
from __future__ import annotations

import contextlib
import json
import logging
import math
import threading
import time
from datetime import date
from pathlib import Path
from typing import Any, Dict, Generator, Optional

import portalocker

from core.polled_json import atomic_write_json
from core.prom_metrics import Counter, Histogram

_log = logging.getLogger("rc.cost_tracker")

# Prometheus instrumentation (T3 #12, 2026-05-01). Counters bumped from
# the singleton's chokepoints - every Anthropic API call lands at
# `record_call`, every dedup lookup at `vision_dedupe_get`.
_M_COACH_CALLS = Counter(
    "rc_coach_calls_total",
    "Anthropic API calls recorded by the cost tracker.",
    labelnames=("model", "purpose"),
)
_M_COACH_TOKENS = Counter(
    "rc_coach_tokens_total",
    "Tokens consumed by Anthropic API calls.",
    labelnames=("model", "kind"),
)
_M_COACH_COST_USD = Counter(
    "rc_coach_cost_usd_total",
    "Estimated USD spend on Anthropic API calls (per local pricing table).",
    labelnames=("model",),
)
# Per-call USD cost distribution (BACKLOG: per-call cost histogram). Observed
# once per record_call at the same chokepoint as the counters above so every
# Anthropic call lands in exactly one of these buckets, keyed by the cost
# "lane" (model x purpose). Lets a scrape compute median/p95 cost per lane and
# alert when p95 doubles week-over-week. USD buckets span a sub-tenth-cent
# Haiku tick up to a $1 Sonnet/vision call.
COST_PER_CALL_BUCKETS = (
    0.0005, 0.001, 0.005, 0.01, 0.05, 0.1, 0.5, 1.0,
)
_M_COACH_COST_PER_CALL = Histogram(
    "rc_coach_cost_usd_per_call",
    "Per-call estimated USD cost distribution, by model and purpose lane.",
    buckets=COST_PER_CALL_BUCKETS,
    labelnames=("model", "purpose"),
)
_M_VISION_DEDUPE_HITS = Counter(
    "rc_vision_dedupe_hits_total",
    "Frame-dedup cache hits (duplicate frame skipped).",
)
_M_VISION_DEDUPE_MISSES = Counter(
    "rc_vision_dedupe_misses_total",
    "Frame-dedup cache misses (frame submitted to vision).",
)

# Approximate per-model pricing (USD per 1M tokens). Conservative; used
# only for the dashboard ledger - real billing is whatever Anthropic
# charges. Update alongside model rollouts.
MODEL_PRICING: Dict[str, Dict[str, float]] = {
    # RM-2056: Haiku 4.5 lists at 1.00 / 5.00 (hit 0.10 = 0.10x); it was
    # booked at 0.80 / 4.00, 20 pct low. The undated alias gets the same row
    # so a call keyed by it no longer falls to DEFAULT_PRICING (3x over).
    "claude-haiku-4-5-20251001": {
        "input": 1.00, "output": 5.00,
        "cache_write_mult": 1.25, "cache_read_mult": 0.10,
    },
    "claude-haiku-4-5": {
        "input": 1.00, "output": 5.00,
        "cache_write_mult": 1.25, "cache_read_mult": 0.10,
    },
    # Previous-generation rows kept so ledger lines written under them
    # still price; RM-516 corrected opus-4-7 to its 5 / 25 list price.
    "claude-sonnet-4-6": {
        "input": 3.00, "output": 15.0,
        "cache_write_mult": 1.25, "cache_read_mult": 0.10,
    },
    "claude-opus-4-7": {
        "input": 5.00, "output": 25.0,
        "cache_write_mult": 1.25, "cache_read_mult": 0.10,
    },
    # RM-516: current ids. Cache reads list at 0.05x input on both
    # (Sonnet 5.5 hit 0.10 / MTok, Opus 5.5 hit 0.20 / MTok; RM-2056
    # corrected Sonnet 5.5 from 0.10x).
    "claude-sonnet-5-5": {
        "input": 2.00, "output": 10.0,
        "cache_write_mult": 1.25, "cache_read_mult": 0.05,
    },
    "claude-opus-5-5": {
        "input": 4.00, "output": 20.0,
        "cache_write_mult": 1.25, "cache_read_mult": 0.05,
    },
}
DEFAULT_PRICING = {
    "input": 3.00, "output": 15.0,
    "cache_write_mult": 1.25, "cache_read_mult": 0.10,
}

# Config keys, each read by _read_config ONLY from its owner file (S144-P-1235
# owners, core/config_validator.py): the budget and warn keys from
# ops/rc_config.json, disabled_coaches from config/coach_settings.json. A copy
# in the other file is ignored (S144-P-1238): the validator type-checks a key
# in its owner only, so a shadowing copy reached float() unchecked.
CFG_DAILY_BUDGET_USD     = "daily_budget_usd"        # None / 0 = unlimited
CFG_WARN_FRAC            = "warn_at_fraction"        # default 0.75
CFG_COACH_DISABLED_MODES = "disabled_coaches"        # list[str], lowercase

_RC_CFG_KEYS = (CFG_DAILY_BUDGET_USD, CFG_WARN_FRAC)
_COACH_CFG_KEYS = (CFG_COACH_DISABLED_MODES,)

DEFAULT_WARN_FRAC    = 0.75
DEFAULT_DEDUPE_TTL_S = 2.0

_APP_DIR    = Path(__file__).parent.parent
_SPEND_DIR  = _APP_DIR / "data" / "spend"
_COACH_CFG  = _APP_DIR / "config" / "coach_settings.json"
# ops/rc_config.json is the canonical runtime config authority
# (CONFIG_AUTHORITY.md); a repo-root rc_config.json never existed, so the
# old path silently swallowed daily_budget_usd and the spend cap was never
# enforced (audit 2026-07-09, Lane 2.1).
_RC_CFG     = _APP_DIR / "ops" / "rc_config.json"

# --- API spend gates (settings-menu kill-switches + per-match cost) --------
# Each gate is an individually toggleable kill-switch surfaced in the dev
# Settings card. The disabled set is persisted in coach_settings.json under
# CFG_COACH_DISABLED_MODES (shared with the legacy per-mode switch). A gate
# maps to the cost_tracker `purpose` labels its calls record under, so the
# per-match cost panel can attribute spend back to the gate that produced it.
GATE_META = {
    "sr":           {"label": "SR coach",
                     "purposes": ["sr_coach"],
                     "explain": "Live Summoner's Rift text coaching (Haiku)."},
    "aram":         {"label": "ARAM coach",
                     "purposes": ["aram_coach", "aram_aug_select"],
                     "explain": "Live ARAM text coaching (Haiku)."},
    "arena":        {"label": "Arena coach",
                     "purposes": ["arena_coach", "arena_aug_select"],
                     "explain": "Live Arena text coaching (Haiku)."},
    "brawl":        {"label": "Brawl coach",
                     "purposes": ["brawl_coach"],
                     "explain": "Live Brawl text coaching (Haiku)."},
    "vision":       {"label": "Vision scans",
                     "purposes": ["vision_relay", "vision_direct"],
                     "explain": "Sonnet screen-vision escalation (all modes; the priciest call)."},
    "champ_select": {"label": "Champ select",
                     "purposes": ["champ_select_coach", "champ_select_brief",
                                  "aram_team_analyzer", "experimental_builder"],
                     "explain": "Champ-select brief, team analyzer, experimental builder."},
    "tft":          {"label": "TFT coach",
                     "purposes": ["tft_coach", "tft_pbe", "tft_live_analysis",
                                  "tft_live_aug_select", "tft_vision"],
                     "explain": "TFT live + PBE coaching and TFT board vision."},
}
GATES = list(GATE_META)
_MATCH_OPEN_PATH     = _SPEND_DIR / "_match_open.json"      # by_purpose snapshot @ last boundary
_RECENT_MATCHES_PATH = _SPEND_DIR / "recent_matches.json"   # rolling per-match cost (pruned)
_RECENT_MATCHES_KEEP = 2                                    # average over last N full matches


def _purpose_to_gate(purpose: str):
    """Map a cost_tracker `purpose` label to its owning gate, or None when
    the purpose is not gated (e.g. coach_relay / agent7_warm / replay)."""
    p = str(purpose or "").lower()
    if not p:
        return None
    if p.startswith("tft"):          # tft_vision stays under the TFT gate
        return "tft"
    if "vision" in p:                # vision_relay / vision_direct
        return "vision"
    for g, meta in GATE_META.items():
        if g in ("vision", "tft"):
            continue
        if p in meta["purposes"]:
            return g
    return None


def _local_today() -> date:
    """The one read of the LOCAL calendar day: spend ledgers are named by
    the operator's local day on purpose (a naive date is the point here)."""
    return date.today()


def _today_str() -> str:
    return _local_today().isoformat()


def _empty_ledger() -> dict:
    return {
        "date":        _today_str(),
        "total_usd":   0.0,
        "calls":       0,
        "tokens_in":   0,
        "tokens_out":  0,
        "cache_in":    0,
        "cache_write": 0,
        "by_model":    {},
        "by_purpose":  {},
    }


# RM-718 (d): the earliest day a spend ledger may be named after. A clock
# reading before it is not a day RC ran, so no file is written for it.
# Measured trigger (2026-08-06): a test patched `time.time` to 1_000_000,
# `date.today()` reads the clock through `time.time`, and the tracker
# minted `data/spend/1970-01-12.json`. A CMOS reset reads the same way.
# The floor sits below the first real ledger (2026-04-28); the retention
# class for a ledger that already slipped through is
# `core.data_retention.CLASS_MISDATED_SPEND`, which reads this constant.
# While the clock reads before the floor, daily_spend() is empty, so the
# daily_budget_usd cap sees $0 - the same as the first call of any new day
# under the old behaviour, which also started a fresh (1970) ledger.
SPEND_LEDGER_MIN_DATE = date(2025, 1, 1)
_misdated_warned = False


def _ledger_day() -> Optional[str]:
    """Today's ledger day as YYYY-MM-DD, or None when the clock reads a
    day before SPEND_LEDGER_MIN_DATE (then nothing is booked to disk)."""
    global _misdated_warned
    today = _local_today()
    if today >= SPEND_LEDGER_MIN_DATE:
        return today.isoformat()
    if not _misdated_warned:
        _misdated_warned = True
        _log.warning(
            "cost_tracker: clock reads %s, before the %s spend-ledger floor;"
            " spend is not booked to disk until the clock is sane",
            today.isoformat(), SPEND_LEDGER_MIN_DATE.isoformat())
    return None


# S144-Q-230 (S144-R-34 (b)): the cross-process half of the ledger lock.
# RC main and the vision server (vision_server/_inference.py, purpose
# vision_relay) both read-modify-write <spend dir>/<day>.json. With only the
# per-process threading.Lock, two overlapping calls in two processes read the
# same old ledger and the later write drops the earlier call (measured: two
# processes x 120 calls booked 120), and a read that lands while the other
# process replaces the file returns the default, so the write books one call
# over an EMPTY ledger. The lock file is a sidecar in the spend dir; its name
# matches no day-ledger shape (tools/cost_health_watchdog.py
# iter_day_ledgers, core/data_retention.py _SPEND_DAY_RE).
#
# Fails OPEN like core/coaching_data_lock.py: a lock that cannot be taken
# within the timeout is counted and logged, and the call is still booked,
# because a lost update beats a coach thread blocked on telemetry. A holder
# keeps the lock for one JSON read plus one atomic write (milliseconds), so
# the timeout only fires on a wedged holder. The poll interval is short
# because two writers contend on every overlapping call.
LEDGER_LOCK_NAME = ".ledger.lock"
_LEDGER_LOCK_TIMEOUT_S = 2.0
_LEDGER_LOCK_POLL_S = 0.01
# One DEGRADED line per episode, and at most one per this many seconds, so
# a flapping lock cannot flood the log; the counters always move.
_LEDGER_LOCK_LOG_EVERY_S = 600.0

_ledger_lock_state = threading.Lock()
_ledger_lock_stats = {"failures": 0, "release_failures": 0}
_ledger_lock_degraded = False
_ledger_lock_episode_logged = False
_ledger_lock_last_log: Optional[float] = None


def ledger_lock_stats() -> dict:
    """Copy of the ledger file-lock counters (failures to acquire, failures
    to release)."""
    with _ledger_lock_state:
        return dict(_ledger_lock_stats)


def _reset_ledger_lock_state_for_tests() -> None:
    """Test hook only: clear the counters and the episode flags."""
    global _ledger_lock_degraded, _ledger_lock_episode_logged, _ledger_lock_last_log
    with _ledger_lock_state:
        for k in _ledger_lock_stats:
            _ledger_lock_stats[k] = 0
        _ledger_lock_degraded = False
        _ledger_lock_episode_logged = False
        _ledger_lock_last_log = None


def _note_ledger_lock_failure(exc: BaseException) -> None:
    global _ledger_lock_degraded, _ledger_lock_episode_logged, _ledger_lock_last_log
    now = time.monotonic()
    with _ledger_lock_state:
        _ledger_lock_stats["failures"] += 1
        n = _ledger_lock_stats["failures"]
        should_log = False
        if not _ledger_lock_degraded:
            _ledger_lock_degraded = True
            should_log = (_ledger_lock_last_log is None
                          or now - _ledger_lock_last_log >= _LEDGER_LOCK_LOG_EVERY_S)
            _ledger_lock_episode_logged = should_log
            if should_log:
                _ledger_lock_last_log = now
    if should_log:
        _log.warning(
            "cost_tracker: spend ledger lock NOT acquired (%s: %s); booking "
            "this call without the cross-process lock, so a concurrent writer "
            "may lose an update. Repeats are counted, not logged (failures "
            "now %d).", type(exc).__name__, exc, n)


def _note_ledger_lock_ok() -> None:
    global _ledger_lock_degraded, _ledger_lock_episode_logged
    with _ledger_lock_state:
        was_logged = _ledger_lock_degraded and _ledger_lock_episode_logged
        _ledger_lock_degraded = False
        _ledger_lock_episode_logged = False
        n = _ledger_lock_stats["failures"]
    if was_logged:
        _log.warning(
            "cost_tracker: spend ledger lock RECOVERED after %d cumulative "
            "failure(s).", n)


def _release_ledger_lock(fl: Any) -> None:
    try:
        fl.release()
    except Exception as exc:  # noqa: BLE001
        with _ledger_lock_state:
            _ledger_lock_stats["release_failures"] += 1
        _log.warning("cost_tracker: spend ledger lock release failed (%s); "
                     "closing the handle", exc)
        # Closing the handle drops the OS lock on win32 and POSIX alike, so
        # a failed unlock cannot strand the lock until this process exits.
        try:
            fh = getattr(fl, "fh", None)
            if fh is not None:
                fh.close()
                fl.fh = None
        except Exception:  # noqa: BLE001
            _log.warning("cost_tracker: closing the spend ledger lock handle "
                         "also failed", exc_info=True)


@contextlib.contextmanager
def ledger_file_lock(spend_dir: Path) -> Generator[bool, None, None]:
    """Hold the cross-process spend-ledger lock for the `with` body. Yields
    True when the lock is held, False when it failed open (see above)."""
    fl: Any = None
    try:
        fl = portalocker.Lock(
            str(Path(spend_dir) / LEDGER_LOCK_NAME), mode="a+b",
            timeout=_LEDGER_LOCK_TIMEOUT_S,
            check_interval=_LEDGER_LOCK_POLL_S)
        fl.acquire()
    except Exception as exc:  # noqa: BLE001
        # AlreadyLocked (timeout), LockException (no locking support) and a
        # raw OSError from opening the file all land here; each fails open.
        fl = None
        _note_ledger_lock_failure(exc)
    try:
        # The success note runs inside the releasing try (S144-Q-232): a
        # raise from its WARNING must not leave the acquired lock held.
        if fl is not None:
            _note_ledger_lock_ok()
        yield fl is not None
    finally:
        if fl is not None:
            _release_ledger_lock(fl)


def _finite_number(raw: object) -> float | None:
    """Return raw as a finite float, or None for a bool, junk or NaN / inf."""
    if isinstance(raw, bool):
        return None
    try:
        value = float(raw)  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        # OverflowError: a JSON integer too large for a float.
        return None
    return value if math.isfinite(value) else None


# S144-T-3238: a share violation (another process holds or replaces the file)
# clears within milliseconds on Windows, so only PermissionError is retried.
_READ_RETRY_DELAYS_S = (0.01, 0.025, 0.05)


def _read_json_file(path: Path) -> dict:
    """Return the JSON object in path, or {} when the file does not exist.

    A read-modify-write must not take an unreadable file for an empty one,
    because its write would replace the content. So this is used here in place
    of core.polled_json.read_json_dict, which answers every failure with the
    default.

    Raises:
        PermissionError: the file is still locked after the retries (any other
            OSError from opening it is raised as it comes).
        ValueError: the file holds anything but a JSON object.

    """
    raw = b""
    for delay in (*_READ_RETRY_DELAYS_S, None):
        try:
            raw = path.read_bytes()
            break
        except FileNotFoundError:
            return {}
        except PermissionError:
            if delay is None:
                raise
            time.sleep(delay)
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, RecursionError) as exc:
        msg = f"{path.name} is not readable JSON ({type(exc).__name__})"
        raise ValueError(msg) from exc
    if isinstance(data, dict):
        return data
    msg = f"{path.name} holds a {type(data).__name__}, not an object"
    raise ValueError(msg)


def _read_or_empty(path: Path) -> dict:
    """Read path for a caller that only reads: any failure is logged, then {}."""
    try:
        return _read_json_file(path)
    except (OSError, ValueError) as exc:
        _log.warning("cost_tracker: %s unreadable, reading it as empty: %s",
                     path.name, exc)
        return {}


def _read_or_reset(path: Path) -> dict:
    """Read path for a read-modify-write that rebuilds a broken file.

    Broken content is logged and reads as {}; an OSError is raised, because
    the content may be fine and the write that follows would destroy it.
    """
    try:
        return _read_json_file(path)
    except ValueError as exc:
        _log.warning("cost_tracker: starting %s afresh: %s", path.name, exc)
        return {}


# S144-T-3237: ledger field -> the by_model field it is the sum of.
_LEDGER_TOTALS = {
    "total_usd": "usd", "calls": "calls", "tokens_in": "tokens_in",
    "tokens_out": "tokens_out", "cache_in": "cache_in",
    "cache_write": "cache_write",
}


def _is_amount(raw: object) -> bool:
    """Report whether raw is a usable stored amount: a finite number >= 0."""
    if not isinstance(raw, (int, float)):
        return False
    value = _finite_number(raw)
    return value is not None and value >= 0


def _zero(field: str) -> float:
    return 0.0 if field == "usd" else 0


def _clean_rows(raw: object, fields: tuple[str, ...]) -> dict:
    """Return the usable rows of a by_model / by_purpose / by_gate section.

    A row that is no object is dropped. Each of `fields` is present in every
    row returned, and a malformed amount in any field reads as zero.
    """
    if not isinstance(raw, dict):
        return {}
    return {
        key: {**{f: v if _is_amount(v) else _zero(f) for f, v in row.items()},
              **{f: _zero(f) for f in fields if f not in row}}
        for key, row in raw.items() if isinstance(row, dict)
    }


def _clean_ledger(raw: dict) -> dict:
    """Return a day ledger whose every amount can be added to and compared.

    A well-formed ledger comes back as it was, key order included, so a
    rewrite changes only what the call adds. A malformed or absent
    total is rebuilt from the by_model rows, so the daily cap keeps the spend
    that is still on record instead of restarting at zero.
    """
    out = {**raw, **{k: v for k, v in _empty_ledger().items() if k not in raw}}
    out["by_model"] = _clean_rows(
        raw.get("by_model"), tuple(_LEDGER_TOTALS.values()))
    out["by_purpose"] = _clean_rows(raw.get("by_purpose"), ("calls", "usd"))
    for field, source in _LEDGER_TOTALS.items():
        if not _is_amount(raw.get(field)):
            total = sum(row[source] for row in out["by_model"].values())
            out[field] = round(total, 6)
    return out


def _clean_matches(raw: object) -> list:
    """Return the usable per-match records of recent_matches.json."""
    if not isinstance(raw, list):
        return []
    return [{**m, "by_gate": _clean_rows(m.get("by_gate"), ("usd", "tokens"))}
            for m in raw if isinstance(m, dict)]


# S144-P-1260: an int raised TypeError out of every kill-switch read (the
# callers swallow it and coach anyway), and a string was iterated as its
# characters and persisted that way by set_coach_disabled. The boot validator
# types disabled_coaches "array", so only a JSON list is honoured.
def _disabled_list(raw: object) -> list:
    """Return a copy of the disabled_coaches list; any non-list reads as empty."""
    if raw is None or isinstance(raw, list):
        return list(raw or [])
    _log.warning("cost_tracker: malformed %s=%r - reading it as empty",
                 CFG_COACH_DISABLED_MODES, raw)
    return []


def _read_config() -> dict:
    """Read each config key from its owner file only (S144-P-1238)."""
    merged: dict = {}
    for p, keys in ((_RC_CFG, _RC_CFG_KEYS), (_COACH_CFG, _COACH_CFG_KEYS)):
        data = _read_or_empty(p)
        merged.update((k, data[k]) for k in keys if k in data)
    return merged


class CostTracker:
    def __init__(
        self,
        *,
        config_provider=_read_config,
        spend_dir: Optional[Path] = None,
    ) -> None:
        self._cfg_provider = config_provider
        self._spend_dir = Path(spend_dir) if spend_dir else _SPEND_DIR
        self._spend_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        # Frame-dedup cache: key -> (result, expires_monotonic_s)
        self._dedupe: Dict[str, tuple] = {}

    # --- Config -----------------------------------------------------------

    def _cfg(self) -> dict:
        try:
            return self._cfg_provider() or {}
        except Exception as exc:  # noqa: BLE001
            _log.debug("cost_tracker config load: %s", exc)
            return {}

    def _spend_path(self, day: Optional[str] = None) -> Optional[Path]:
        """Today's ledger path; None when the clock is before the floor."""
        day = day or _ledger_day()
        if day is None:
            return None
        return self._spend_dir / f"{day}.json"

    # --- Recording (5.8) --------------------------------------------------

    def record_call(
        self,
        *,
        model: str,
        input_tokens: int = 0,
        output_tokens: int = 0,
        cache_read: int = 0,
        cache_write: int = 0,
        purpose: str = "",
    ) -> dict:
        """Append an API call to today's ledger. Returns the call's USD
        cost + running total. Safe to call from any thread."""
        price = MODEL_PRICING.get(model, DEFAULT_PRICING)
        usd_input  = (input_tokens  / 1_000_000) * price["input"]
        usd_output = (output_tokens / 1_000_000) * price["output"]
        usd_cw     = (cache_write   / 1_000_000) * price["input"] * price["cache_write_mult"]
        usd_cr     = (cache_read    / 1_000_000) * price["input"] * price["cache_read_mult"]
        total_usd  = usd_input + usd_output + usd_cw + usd_cr
        try:
            purpose_lbl = purpose or "_unspecified"
            _M_COACH_CALLS.inc(model=model, purpose=purpose_lbl)
            if input_tokens:
                _M_COACH_TOKENS.inc(input_tokens, model=model, kind="input")
            if output_tokens:
                _M_COACH_TOKENS.inc(output_tokens, model=model, kind="output")
            if cache_read:
                _M_COACH_TOKENS.inc(cache_read, model=model, kind="cache_read")
            if cache_write:
                _M_COACH_TOKENS.inc(cache_write, model=model, kind="cache_write")
            if total_usd > 0:
                _M_COACH_COST_USD.inc(total_usd, model=model)
            # Every call (including $0 ones) lands in the per-call cost
            # histogram so p50/p95-per-lane are computed over the full call
            # population, not just the billed subset.
            _M_COACH_COST_PER_CALL.observe(
                total_usd, model=model, purpose=purpose_lbl)
        except Exception as exc:  # noqa: BLE001
            _log.debug("prom_metrics record_call: %s", exc)
        with self._lock:
            # One day for the read, the check and the write, so a call
            # straddling midnight cannot read one day and write another.
            day = _ledger_day()
            if day is None:
                # RM-718 (d): a clock before the floor books nothing to
                # disk; the caller still gets this call's own cost.
                return {"usd": round(total_usd, 6), "total_usd": 0.0}
            path = self._spend_path(day)
            # S144-Q-230: the vision server process writes this ledger too.
            with ledger_file_lock(self._spend_dir):
                try:
                    raw = _read_or_reset(path)
                except OSError as exc:
                    # S144-T-3238: losing one call beats replacing the day.
                    _log.warning("cost_tracker: %s cannot be read, this call "
                                 "is not booked: %s", path.name, exc)
                    return {"usd": round(total_usd, 6), "total_usd": 0.0}
                cur = _clean_ledger(raw if raw.get("date") == day else {})
                cur["date"] = day
                cur["total_usd"]   = round(cur["total_usd"] + total_usd, 6)
                cur["calls"]       += 1
                cur["tokens_in"]   += input_tokens
                cur["tokens_out"]  += output_tokens
                cur["cache_in"]    += cache_read
                cur["cache_write"] += cache_write
                mb = cur["by_model"].setdefault(model, {
                    "calls": 0, "usd": 0.0,
                    "tokens_in": 0, "tokens_out": 0,
                    "cache_in": 0, "cache_write": 0,
                })
                mb["calls"]       += 1
                mb["usd"]         = round(mb["usd"] + total_usd, 6)
                mb["tokens_in"]   += input_tokens
                mb["tokens_out"]  += output_tokens
                mb["cache_in"]    += cache_read
                mb["cache_write"] += cache_write
                if purpose:
                    pb = cur["by_purpose"].setdefault(purpose, {
                        "calls": 0, "usd": 0.0,
                    })
                    pb["calls"] += 1
                    pb["usd"]    = round(pb["usd"] + total_usd, 6)
                    pb["tokens"] = (pb.get("tokens", 0) + input_tokens
                                    + output_tokens + cache_read + cache_write)
                atomic_write_json(path, cur)
        return {"usd": round(total_usd, 6), "total_usd": cur["total_usd"]}

    def daily_spend(self) -> dict:
        path = self._spend_path()
        if path is None:
            return _empty_ledger()
        return _clean_ledger(_read_or_empty(path))

    # --- Spend cap (5.4) --------------------------------------------------

    def _budget_usd(self, cfg: Optional[dict] = None) -> float:
        """Parse the configured daily budget; 0.0 means unlimited.

        A malformed value used to raise ValueError straight out of
        allow_call()/banner_state(); every caller swallows exceptions, so
        the cap silently stopped being enforced and /api/cost 500'd.
        Now it is logged once per call and treated as unlimited (the same
        effective outcome the swallowed exception produced, made visible).

        S144-P-1260: a JSON boolean (float(True) was a 1.0 USD cap) and a
        non-finite value are malformed too.
        """
        cfg = cfg if cfg is not None else self._cfg()
        raw = cfg.get(CFG_DAILY_BUDGET_USD)
        if not raw:
            return 0.0
        budget = _finite_number(raw)
        if budget is None:
            _log.warning("cost_tracker: malformed %s=%r - treating as "
                         "unlimited", CFG_DAILY_BUDGET_USD, raw)
            return 0.0
        return max(0.0, budget)

    def allow_call(self) -> bool:
        budget = self._budget_usd()
        if budget <= 0:
            return True
        return self.daily_spend().get("total_usd", 0.0) < budget

    def banner_state(self) -> str:
        cfg = self._cfg()
        budget = self._budget_usd(cfg)
        if budget <= 0:
            return "ok"
        cur = self.daily_spend().get("total_usd", 0.0)
        warn_frac = DEFAULT_WARN_FRAC
        if CFG_WARN_FRAC in cfg:
            raw = cfg.get(CFG_WARN_FRAC)
            parsed = _finite_number(raw)
            if parsed is None:
                # S144-P-1260: true read as 1.0 and NaN / Infinity read as
                # themselves, so the banner silently never turned warn.
                _log.warning("cost_tracker: malformed %s=%r - using default "
                             "%.2f", CFG_WARN_FRAC, raw, DEFAULT_WARN_FRAC)
            else:
                warn_frac = parsed
        if cur >= budget:
            return "over"
        if cur >= budget * warn_frac:
            return "warn"
        return "ok"

    # --- Frame dedupe (5.5) -----------------------------------------------

    def vision_dedupe_get(self, key: str) -> Any:
        if not key:
            return None
        result: Any = None
        hit = False
        with self._lock:
            entry = self._dedupe.get(key)
            if entry:
                cached, expires = entry
                if time.monotonic() < expires:
                    result = cached
                    hit = True
                else:
                    self._dedupe.pop(key, None)
        try:
            (_M_VISION_DEDUPE_HITS if hit
             else _M_VISION_DEDUPE_MISSES).inc()
        except Exception as exc:  # noqa: BLE001
            _log.debug("prom_metrics vision_dedupe_get: %s", exc)
        return result

    def vision_dedupe_put(self, key: str, result: Any,
                          ttl_s: float = DEFAULT_DEDUPE_TTL_S) -> None:
        if not key or result is None:
            return
        expires = time.monotonic() + ttl_s
        with self._lock:
            self._dedupe[key] = (result, expires)
            if len(self._dedupe) > 100:
                now = time.monotonic()
                self._dedupe = {k: v for k, v in self._dedupe.items() if v[1] > now}

    # --- Coach kill-switches (2.2) ----------------------------------------

    def coach_disabled(self, mode: str) -> bool:
        modes = _disabled_list(self._cfg().get(CFG_COACH_DISABLED_MODES))
        return str(mode).lower() in {str(m).lower() for m in modes}

    def set_coach_disabled(self, mode: str, disabled: bool) -> list:
        """Persist a mode-toggle into coach_settings.json. Returns the new
        full list. Caller must read coach_disabled() afterwards (the
        config-provider re-reads from disk on each call).

        S144-T-3240: raises OSError / ValueError and writes nothing when the
        file exists but cannot be read, because the write would drop every
        other setting in it."""
        m = str(mode).lower()
        with self._lock:
            cfg = _read_json_file(_COACH_CFG)
            cur = _disabled_list(cfg.get(CFG_COACH_DISABLED_MODES))
            cur_lower = [str(x).lower() for x in cur]
            if disabled and m not in cur_lower:
                cur.append(m)
            elif not disabled and m in cur_lower:
                cur = [x for x in cur if str(x).lower() != m]
            cfg[CFG_COACH_DISABLED_MODES] = cur
            atomic_write_json(_COACH_CFG, cfg)
        return cur

    # --- API spend gates + per-match cost ---------------------------------

    def gate_disabled(self, gate: str) -> bool:
        """True when `gate` is in the persisted disabled set. Generalizes
        coach_disabled() across the full gate registry (text coaches +
        vision + champ_select + tft). Re-reads disk each call so a toggle
        applies live across processes (RC main + the vision server)."""
        return self.coach_disabled(gate)

    def note_match_boundary(self) -> None:
        """Close the current per-match cost segment - call once per full
        match (core.match_db.save_match). Diffs the SHARED daily ledger's
        by_purpose since the last boundary, attributes the delta per gate,
        appends a record to recent_matches.json (kept to the last N), then
        re-snapshots. Cross-process safe: the vision server writes the same
        daily ledger, so its vision spend is captured here. Best-effort -
        a telemetry hiccup never breaks the match-save path."""
        try:
            _open_path   = self._spend_dir / "_match_open.json"
            _recent_path = self._spend_dir / "recent_matches.json"
            # S144-Q-230: the file lock makes the ledger read and the two
            # sidecar writes one step against the vision server's writes.
            with self._lock, ledger_file_lock(self._spend_dir):
                day = _ledger_day()
                if day is None:
                    return
                # All three reads come before any write, and an OSError from
                # one of them leaves the segment open for the next boundary.
                now_bp = _clean_ledger(
                    _read_or_reset(self._spend_path(day)))["by_purpose"]
                opened = _read_or_reset(_open_path)
                matches = _clean_matches(
                    _read_or_reset(_recent_path).get("matches"))
                # S144-T-3239: the ledger restarts at midnight, so a snapshot
                # of another day is no baseline. One without a date (written
                # before the stamp existed) is taken as today's.
                if opened.get("date", day) != day:
                    opened = {}
                open_bp = _clean_rows(
                    opened.get("by_purpose"), ("usd", "tokens"))
                by_gate: dict = {}
                for purpose, cur in now_bp.items():
                    gate = _purpose_to_gate(purpose)
                    if gate is None:
                        continue
                    prev = open_bp.get(purpose, {"usd": 0.0, "tokens": 0})
                    d_usd = cur["usd"] - prev["usd"]
                    d_tok = int(cur.get("tokens", 0)) - int(prev["tokens"])
                    if d_usd < 0 or d_tok < 0:   # undated snapshot, ledger rolled
                        d_usd = cur["usd"]
                        d_tok = int(cur.get("tokens", 0))
                    g = by_gate.setdefault(gate, {"usd": 0.0, "tokens": 0})
                    g["usd"] = round(g["usd"] + d_usd, 6)
                    g["tokens"] += d_tok
                matches.append({"ts": time.time(), "by_gate": by_gate})
                matches = matches[-_RECENT_MATCHES_KEEP:]          # prune
                atomic_write_json(_recent_path, {"matches": matches})
                atomic_write_json(_open_path, {
                    "date": day, "by_purpose": now_bp, "ts": time.time()})
        # Narrowed 2026-07-19; re-checked by S144-T-3237 / 3238. Raise surface
        # of the block above:
        #   _read_or_reset -> OSError for a file that exists but cannot be
        #     read. It absorbs broken content itself: UnicodeDecodeError and
        #     JSONDecodeError are ValueErrors, and RecursionError becomes one.
        #   _clean_ledger / _clean_rows / _clean_matches drop or zero every
        #     malformed value, so the arithmetic has only numbers to work on.
        #   core.polled_json.atomic_write_json -> OSError from
        #     mkdir/write_bytes/os.replace, TypeError/ValueError from json.dumps.
        # TypeError, ValueError and AttributeError stay as a backstop: this
        # runs inside the match-save path, which telemetry must not break.
        # ledger_file_lock catches every acquire and release failure (it
        # fails open, S144-Q-230), so it adds no raise type here.
        # _purpose_to_gate is pure str/dict work over the GATE_META literal
        # (every entry has "purposes"), so it cannot raise.
        # CostTracker.__init__ does raise OSError via mkdir, but construction
        # has already completed before this instance method is enterable, so
        # that path is not reachable here.
        # COUPLING: this narrowing depends on the current internals of
        # _read_or_reset and core.polled_json.atomic_write_json. If either grows a
        # new raise type, widen this handler with it.
        except (OSError, TypeError, ValueError, AttributeError) as exc:
            _log.debug("note_match_boundary: %s", exc)

    def recent_match_avg(self) -> dict:
        """Per-gate cost averaged over the last N full matches. Returns
        {gate: {usd, tokens, n}} for EVERY gate (zeros when no data)."""
        rec = _read_or_empty(self._spend_dir / "recent_matches.json")
        matches = _clean_matches(rec.get("matches"))
        out = {g: {"usd": 0.0, "tokens": 0, "n": 0} for g in GATES}
        if not matches:
            return out
        n = len(matches)
        for g in GATES:
            rows = [m["by_gate"][g] for m in matches if g in m["by_gate"]]
            usd = sum(row["usd"] for row in rows)
            tok = sum(row["tokens"] for row in rows)
            out[g] = {"usd": round(usd / n, 6), "tokens": int(tok / n), "n": n}
        return out

    def gates_state(self) -> dict:
        """Full gate registry for the Settings UI: per gate label, explain,
        and disabled flag (enabled = not disabled)."""
        return {g: {"label": GATE_META[g]["label"],
                    "explain": GATE_META[g]["explain"],
                    "disabled": self.coach_disabled(g)}
                for g in GATES}


# --- Singleton ------------------------------------------------------------

_singleton: Optional[CostTracker] = None
_singleton_lock = threading.Lock()


def get_tracker() -> CostTracker:
    global _singleton
    if _singleton is None:
        with _singleton_lock:
            if _singleton is None:
                _singleton = CostTracker()
    return _singleton


# --- Shared response-recording helper -------------------------------------
# Mirror of vision_server/_inference.py:_record_to_cost_tracker and
# coaches/_base_coach.py:_record_coach_call. Lifted to a public module-level
# helper so the 11 untracked call sites (tft/*, agent7, dashboard/_champ_select,
# coaches/{aram_team_analyzer, experimental_builder, champ_select_coach,
# replay_coach}) all funnel through ONE pricing-table + Prometheus path. Audit
# 2026-05-23 (3rd cost-trace gap audit: 2026-04-29 gap A, gap B, 2026-05-23).
#
# Best-effort: a telemetry hiccup never breaks the caller. Returns the per-call
# spend dict on success, None on any failure.

def record_anthropic_response(
    resp: Any,
    *,
    model: str,
    purpose: str,
) -> Optional[dict]:
    """Extract usage from an anthropic.types.Message and feed cost_tracker.

    Single chokepoint for any call site that does NOT already use
    `coaches/_base_coach._BaseCoach._record_coach_call`. Pulls
    `input_tokens / output_tokens / cache_read_input_tokens /
    cache_creation_input_tokens` defensively (each defaults to 0 if missing
    or None). Falls back to `getattr(resp, "model", "")` only if `model` is
    blank.
    """
    try:
        u = getattr(resp, "usage", None)
        tin  = int(getattr(u, "input_tokens", 0) or 0) if u else 0
        tout = int(getattr(u, "output_tokens", 0) or 0) if u else 0
        cr   = int(getattr(u, "cache_read_input_tokens", 0) or 0) if u else 0
        cw   = int(getattr(u, "cache_creation_input_tokens", 0) or 0) if u else 0
        mdl  = model or getattr(resp, "model", "") or ""
        return get_tracker().record_call(
            model=mdl,
            input_tokens=tin, output_tokens=tout,
            cache_read=cr, cache_write=cw,
            purpose=purpose or "_unspecified",
        )
    except Exception as exc:  # noqa: BLE001
        _log.debug("record_anthropic_response swallowed: %s", exc)
        return None
