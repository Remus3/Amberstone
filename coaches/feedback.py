"""
coaches/feedback.py - close the adaptation feedback loop.

After a match ends, performance_tracker assigns the user a grade
(S/A/B/C/D/F). This module translates that grade into a confidence
multiplier and applies it to the cache entry for the final coach state
of that match. Future cache hits for similar states are weighted by
past success.

Design rules:
- The live caller, performance_tracker.save_rating, uses
  `apply_served_grade(grade, champion, game_seconds)`, which grades the
  last advice the cache stored or served in that game (S144-T-832: the
  raw rating game_state it used to pass never matched a cached row).
- `apply_grade(grade, last_state)` grades a given state. The state is
  keyed by `modules.cache_engine.make_cache_key`, so it only reaches a
  cached row when it has the coach-state shape (`CoachIntegration._convert`).
- Non-fatal: apply_grade never raises. A skipped call (no state, unknown
  or non-text grade) is logged at debug level; an UNEXPECTED error (cache
  init or update raising) is logged at WARNING with its type and a capped,
  control-char-scrubbed message, because the caller swallows anything this
  raises at debug level and a broken loop would otherwise be invisible.
- Lazy import of `cache_engine` (and of the log scrubber) so this module
  is cheap to import even where the cache DB does not exist yet. A B
  grade (the no-op) never opens or creates the DB.

Grade -> multiplier table (chosen so a long S-streak quickly saturates
confidence at 1.0, while a B/C run is roughly stable):

    S  -> 1.5  (capped at 1.0)
    A  -> 1.2
    B  -> 1.0  (no-op - neutral grade keeps things steady)
    C  -> 0.95 (mild down-weight)
    D  -> 0.8
    F  -> flag_bad (existing path; halves confidence + records feedback row)

The multipliers are calibrated so:
- 3 consecutive A grades take a fresh 1.0 entry -> still 1.0 (capped)
- 3 consecutive D grades take 1.0 -> 0.512 (still cached, weighted down)
- 1 F grade takes 1.0 -> 0.5 (matches existing flag_bad behavior)
- An S after a streak of D's recovers 50% of the value per win
  (0.512 -> 0.768), capped at 1.0
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from types import ModuleType

    from modules.cache_engine import CacheEngine

_log = logging.getLogger("rc.coaches.feedback")

# Grade -> confidence multiplier. F is handled separately via flag_bad().
_GRADE_MULT = {
    "S": 1.5,
    "A": 1.2,
    "B": 1.0,
    "C": 0.95,
    "D": 0.8,
}

# Longest piece of caller- or exception-supplied text one log line carries.
_LOG_CAP = 200


def _cap(text: str) -> str:
    if len(text) <= _LOG_CAP:
        return text
    return f"{text[:_LOG_CAP]} ...[+{len(text) - _LOG_CAP} chars]"


def _describe(exc: BaseException) -> str:
    """`Type: message` for a log line - capped, control chars escaped, and
    safe for an exception whose __str__ itself raises."""
    try:
        text = str(exc)
    except Exception:  # noqa: BLE001 - __str__ may raise anything; never re-raise here
        text = "<str() raised>"
    try:
        from core.log_scrub import scrub_log
    except ImportError:
        return f"{type(exc).__name__}: {_cap(text)!r}"
    return f"{type(exc).__name__}: {scrub_log(_cap(text))}"


def _cache_module() -> ModuleType:
    """Import modules.cache_engine on first use (see the design rules)."""
    from modules import cache_engine
    return cache_engine


def apply_served_grade(grade: str, champion: str, game_seconds: float) -> bool:
    """Apply a grade to the last advice served in the game just rated.

    Returns apply_grade's result, so False when this game was served no
    advice.
    """
    state = _cache_module().take_served_state(champion, game_seconds)
    return apply_grade(grade, state)


def apply_grade(grade: str, last_state: Optional[dict],
                cache: CacheEngine | None = None,
                db_path: Optional[str] = None) -> bool:
    """Apply post-match grade to the cache entry for `last_state`.

    `cache`     - optional CacheEngine instance (use existing handle from
                  the SR coach when available)
    `db_path`   - optional path to the cache DB; constructs a fresh
                  CacheEngine if `cache` not given (ignored when it is)

    Returns True when the update was made or needed none (a B grade), and
    False when it was skipped (missing state, unknown or non-text grade),
    when the cache could not be built, when the cache reported the write
    refused (`flag_bad` / `bump_confidence` returned False) or when the
    update raised. The real `bump_confidence` is fail-soft and returns
    None on every path, so its own DB failures still read as True here;
    they are logged by CacheEngine itself. Never raises.
    """
    if not isinstance(last_state, dict) or not last_state:
        _log.debug("apply_grade: skipped (no last_state)")
        return False
    if not isinstance(grade, str):
        _log.debug("apply_grade: skipped (non-text grade %s)", type(grade).__name__)
        return False
    g = grade.strip().upper()
    if g not in _GRADE_MULT and g != "F":
        _log.debug("apply_grade: skipped (unknown grade %s)", _cap(repr(grade)))
        return False
    if _GRADE_MULT.get(g) == 1.0:
        # B grade - the neutral multiplier; no write, so no cache either.
        _log.debug("feedback: grade %s (mult=1.0) -> no-op", g)
        return True

    if cache is None:
        try:
            engine = _cache_module()
            if db_path is None:
                db_path = str(engine.decisions_db_path())
            cache = engine.CacheEngine(db_path)
        except Exception as exc:  # noqa: BLE001 - never crash the rating save
            _log.warning("apply_grade: cache init failed (%s) - grade %s not applied",
                         _describe(exc), g)
            return False

    try:
        if g == "F":
            ok = cache.flag_bad(last_state)
        else:
            ok = cache.bump_confidence(last_state, _GRADE_MULT[g], flag=f"grade_{g}")
    except Exception as exc:  # noqa: BLE001 - never crash the rating save
        _log.warning("apply_grade: cache update raised (%s) - grade %s not applied",
                     _describe(exc), g)
        return False
    if ok is False:
        _log.info("feedback: grade %s -> not applied (cache refused the write)", g)
        return False
    if g == "F":
        _log.info("feedback: grade F -> flag_bad applied to last state")
    else:
        _log.info("feedback: grade %s -> confidence x %.2f applied", g, _GRADE_MULT[g])
    return True
