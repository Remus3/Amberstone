# arch: fog-only macro snapshot for the deterministic decision tree | section=core | frozen=no
"""core.macro_context - frozen fog/objective snapshot for the macro tree.

ZOI Wave-2 agent-macro (docs/ZOI_DISTRICT_ORCHESTRATION_PLAN.md, spec D,
fog-only decision-tree v0). ``MacroContext`` is the ONE input shape the
rule registry in ``core.macro_decision_tree`` evaluates: a frozen snapshot
of the enemy fog/MIA state (the ``core.vision_tracker`` per-enemy track
shape - the ``out[key]`` rows of ``_compute_enemies`` in
core/vision_tracker.py), the SR objective schedule (imported
from ``core.event_callouts`` so the served callout path, the vision-gated
decision detector, and this macro tree can never drift on spawn math),
the lead-projection state, and the game clock/phase.

v0 is FOG-ONLY: NO district/CV dependency. The ``zoi`` kwarg on
``build_macro_context`` is a documented v1 seam - a later wave enriches
the context with district-weight fields from ``zoi.districts``; v0
accepts and IGNORES it so the call-site wiring lands now.

FAIL-SOFT CONTRACT: ``build_macro_context`` never raises on any input
(bad numerics, unknown mode, malformed enemies/events/lead) - it degrades
to defaults, matching the ``core.zoi_influence`` pure-module pattern.
Degradation is PER FIELD: one unusable value (a non-finite or oversize
number, a non-str name or zone) becomes that field's "no reading" and the
rest of the snapshot survives. Every number in the context is finite, so
it always serializes as strict JSON. The last-resort fallback names NO
mode (no rule registry can run on it) and logs one throttled WARNING
naming the exception class (S144-T-1054..1057, s144 true-audit cycle 349).
"""
from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass, field
from typing import Optional

# ONE cited source for SR epic spawn timings (the ``SR_*_S`` constants in core/event_callouts.py).
# _last_kill_t and the soul / Elder / clock readers are the ones the served
# dynamic-ETA path uses ({name, killer_team, down_at_s[, dragon_type]} rows
# from dashboard/_liveclient.py) - importing them keeps the respawn anchor
# math identical to the served callouts (same precedent as the private
# ``_sort_key as _callout_sort_key`` import in
# dashboard/_deterministic_coaching.py).
from core.event_callouts import (
    _SOUL_SECURED_STACKS,
    SR_BARON_FIRST_S,
    SR_BARON_RESPAWN_S,
    SR_DRAGON_FIRST_S,
    SR_DRAGON_RESPAWN_S,
    _after_clock,
    _elemental_drake_counts,
    _last_elder_kill_t,
    _last_kill_t,
)
from core.lead_projection import phase_for

_LEAD_STATES = ("ahead", "even", "behind")

_log = logging.getLogger(__name__)

# Throttle for the fallback WARNING: at most one per window. The builder runs
# on every live SR coaching tick, so an unthrottled log would flood logs/.
_WARN_EVERY_S = 300.0
_last_warn_at: Optional[float] = None


def _warn_fallback(where: str, exc: BaseException) -> None:
    """Throttled WARNING for a never-raises fallback (S144-T-1055).

    Names the exception CLASS only - never its message, which could carry
    payload text - and never raises (a broken log sink is swallowed).
    """
    global _last_warn_at  # noqa: PLW0603 - the one throttle stamp
    try:
        now = time.monotonic()
        if _last_warn_at is not None and now - _last_warn_at < _WARN_EVERY_S:
            return
        _last_warn_at = now
        _log.warning("macro context %s failed (%s); degraded to defaults",
                     where, type(exc).__name__)
    except Exception:  # noqa: BLE001, S110 - a log failure must not raise
        pass


@dataclass(frozen=True)
class EnemyFog:
    """One enemy's fog-of-war track (vision_tracker per-enemy subset)."""

    champion: str = ""
    visible: bool = False
    is_dead: bool = False
    missing_for_s: Optional[float] = None
    last_seen_zone: str = ""


@dataclass(frozen=True)
class MacroContext:
    """Frozen fog + objective + lead snapshot the macro rules read."""

    mode: str = "sr"
    game_time_s: float = 0.0
    phase: str = "early"
    lead_state: str = "even"
    enemies: tuple = field(default_factory=tuple)
    next_dragon_eta_s: Optional[float] = None
    next_baron_eta_s: Optional[float] = None

    def missing_enemies(self, min_missing_s: float = 0.0) -> tuple:
        """Enemies MIA for at least ``min_missing_s``: alive, not visible,
        with a numeric missing-duration. Fail-soft () on bad threshold.

        A bad threshold is anything but a finite real number (a string,
        None, bool, NaN, +/-Infinity, an int too large for a float): it
        claims NOBODY is missing rather than everybody. A string used to
        read as 0.0 (every MIA enemy) and an oversize int raised
        OverflowError (S144-T-1056).
        """
        floor = _coerce_float(min_missing_s)
        if floor is None:
            return ()
        return tuple(
            e for e in self.enemies
            if not e.is_dead and not e.visible
            and e.missing_for_s is not None and e.missing_for_s >= floor
        )


def _coerce_float(value: object) -> Optional[float]:
    """Finite real number -> float; everything else -> None.

    None for a non-number, a bool (an int subclass, never a reading), NaN,
    +/-Infinity, and an int too large for a float. Only NaN used to be
    rejected: Infinity passed straight through, and ``float(10 ** 400)``
    raised OverflowError out of the builder so the catch-all dropped the
    WHOLE context for one bad field (S144-T-1054, S144-T-1055).
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        f = float(value)
    except OverflowError:
        return None
    if not math.isfinite(f):
        return None
    return f


def _missing_s(value: object) -> Optional[float]:
    """A missing-for duration: a finite, NON-NEGATIVE number of seconds, or
    None. A negative duration is not a fog state; it used to be stored and
    then counted as MIA under any negative threshold (S144-T-1054)."""
    f = _coerce_float(value)
    if f is None or f < 0.0:
        return None
    return f


def _text(value: object) -> str:
    """A str field verbatim, anything else -> "". ``str()`` of a list or a
    dict is its repr, and the gank-zone test is a substring match, so a
    ``["river"]`` zone used to read as the river zone "['river']"
    (S144-T-1057)."""
    return value if isinstance(value, str) else ""


def _enemy_fog(entry: object) -> Optional[EnemyFog]:
    """One vision-tracker enemy dict -> EnemyFog, or None when malformed."""
    if not isinstance(entry, dict):
        return None
    return EnemyFog(
        champion=_text(entry.get("champion")),
        visible=bool(entry.get("visible")),
        is_dead=bool(entry.get("is_dead")),
        missing_for_s=_missing_s(entry.get("missing_for_s")),
        last_seen_zone=_text(entry.get("last_seen_zone")),
    )


def _fog_enemies(enemies: object) -> tuple:
    """Accept the vision_state ``enemies`` dict-of-dicts OR a list of the
    compact fog dicts; skip malformed entries."""
    if isinstance(enemies, dict):
        rows = list(enemies.values())
    elif isinstance(enemies, (list, tuple)):
        rows = list(enemies)
    else:
        return ()
    out = []
    for row in rows:
        fog = _enemy_fog(row)
        if fog is not None:
            out.append(fog)
    return tuple(out)


def _drakes_are_over(objective_events: object) -> bool:
    """Return True once the pit spawns Elder, so no elemental drake is coming."""
    # Same rule as ``_dynamic_epic_callouts`` in core/event_callouts.py: any
    # Elder take, or four elemental drakes for one side. A take whose killer
    # resolves to no side is credited to neither, so an unattributed soul
    # keeps the drake rather than hiding a real one.
    return (_last_elder_kill_t(objective_events) is not None
            or max(_elemental_drake_counts(objective_events).values())
            >= _SOUL_SECURED_STACKS)


def _next_spawn_eta(objective_events: object, game_time_s: float, *,
                    name: str, first_at: float, respawn: float,
                    elemental_only: bool = False) -> Optional[float]:
    """Seconds until the next spawn of ``name`` (same last-kill + respawn
    math as event_callouts._dynamic_epic_callouts / the decision detector).
    Negative = the spawn time is already past. None when no such spawn is
    coming (``elemental_only`` after a Dragon Soul or an Elder take), when
    the last take is stamped after the clock (the ETA is unknown), on
    internal error (logged once per throttle window) or a non-finite result."""
    try:
        if elemental_only and _drakes_are_over(objective_events):
            return None
        last = _last_kill_t(objective_events, name=name,
                            elemental_only=elemental_only)
        if last is not None and _after_clock(last, game_time_s):
            return None
        base = first_at if last is None else last + respawn
        return _coerce_float(base - game_time_s)
    except Exception as exc:  # noqa: BLE001 - fail-soft contract
        _warn_fallback("spawn eta", exc)
        return None


def build_macro_context(mode: object, game_time_s: object, *,
                        enemies: object = None,
                        objective_events: object = None,
                        lead: object = None,
                        zoi: object = None) -> MacroContext:
    """Assemble the frozen fog-only MacroContext. NEVER raises.

    Args:
        mode: mode spelling ("sr"/"SR"/"CLASSIC"/"aram"/...); coerced str.
        game_time_s: game clock seconds; bad input (non-number, bool,
            negative, non-finite, too large for a float) -> 0.0.
        enemies: vision_state["enemies"] dict OR the compact fog list the
            dashboard resolver stamps (gs["fog_enemies"]).
        objective_events: dashboard/_liveclient objective_events rows
            ({name, killer_team, down_at_s[, dragon_type]}).
        lead: core.lead_projection.project_lead dict ({"state": ...}).
        zoi: v1 district seam - ACCEPTED AND IGNORED in fog-only v0.

    """
    del zoi  # v0 is fog-only; the kwarg is the documented v1 seam.
    try:
        mode_str = mode.strip() if isinstance(mode, str) else ""
        gt = _coerce_float(game_time_s)
        if gt is None or gt < 0.0:
            gt = 0.0
        lead_state = "even"
        if isinstance(lead, dict):
            raw_state = lead.get("state")
            if isinstance(raw_state, str) and raw_state in _LEAD_STATES:
                lead_state = raw_state
        return MacroContext(
            mode=mode_str,
            game_time_s=gt,
            phase=phase_for(gt),
            lead_state=lead_state,
            enemies=_fog_enemies(enemies),
            next_dragon_eta_s=_next_spawn_eta(
                objective_events, gt, name="dragon",
                first_at=SR_DRAGON_FIRST_S, respawn=SR_DRAGON_RESPAWN_S,
                elemental_only=True),
            next_baron_eta_s=_next_spawn_eta(
                objective_events, gt, name="baron",
                first_at=SR_BARON_FIRST_S, respawn=SR_BARON_RESPAWN_S),
        )
    except Exception as exc:  # noqa: BLE001 - fail-soft contract, never raise
        # Mode "" names no registry, so no macro rule can run on a snapshot
        # this builder could not read. The bare MacroContext() default used
        # to claim mode "sr" whatever mode was asked for (S144-T-1055).
        _warn_fallback("build", exc)
        return MacroContext(mode="")
