# arch: ordered pure-rule registry for deterministic macro callouts | section=core | frozen=no
"""core.macro_decision_tree - fog-only deterministic macro callouts (v0).

ZOI Wave-2 agent-macro (docs/ZOI_DISTRICT_ORCHESTRATION_PLAN.md, spec D,
operator decision 3: fog-only v0). Mirrors the DECISION_REGISTRY
registry-of-pure-predicates doctrine (``DECISION_REGISTRY`` / ``register_detector`` in
core/decision_detector.py):
an ORDERED registry of pure rules per mode, each rule a
``(predicate(ctx) -> bool, emit(ctx) -> callout)`` pair. ``evaluate``
walks the mode's rules first-match-wins and returns at most ONE callout
in the canonical ``{tag, line, eta_s, kind}`` schema
(the callout rows core/event_callouts.py returns) with ``kind="macro"`` - deliberately
distinct from the WS4 ``kind="macro_response"`` row
(``macro_response_callout`` in core/macro_response.py), no naming collision.

MODE REGISTRY: SR carries the v0 rules. ARAM and ARENA are registered as
EMPTY-but-present modes (shared vision / no fog - no rule can ever apply)
and there is NO fallback to the SR rules for them or for unknown modes.

WARD GATE: action text says "ward" ONLY when
``core.mode_capabilities.has_capability(mode, "has_wards")`` is True
(fail-CLOSED); otherwise the action degrades to group/back off. The gate
reads the SAME canonical mode the registry lookup reads, so every spelling
that runs the SR rules ("client", "game", ...) also gets the SR ward text
(S144-T-1250).

v1 SEAM: ``evaluate(ctx, zoi=None, districts=None)`` accepts and IGNORES
the district kwargs in v0; a later wave adds district-weight predicates
without changing the call sites.

FAIL-SOFT CONTRACT: ``evaluate`` never raises - unknown mode or garbage
context degrades to None (no callout). A rule that raises, or whose emit
returns anything but a well-formed ``{tag, line, eta_s, kind="macro"}``
callout, is a BROKEN rule: it is skipped and the walk continues with the
next rule (S144-T-1248); it is logged as one throttled WARNING naming the
rule and the exception class, never the exception text (S144-T-1251). An
emit that returns None DECLINES (its predicate held but it has nothing true
to say): the walk continues and nothing is logged. A rule never fabricates
a callout it cannot back - the objective emit declines rather than invent a
"Drake UP now" (S144-T-1249).

NORTH-STAR: every macro read this tree precomputes is a read the coach
otherwise pays an LLM for. This module makes ZERO network/LLM calls.
"""
from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass
from typing import Callable, Optional

from core.mode_capabilities import has_capability

_log = logging.getLogger(__name__)

# Throttle for the broken-rule WARNING: at most one per rule per window.
# ``evaluate`` runs on every live SR coaching tick, so an unthrottled log
# would flood logs/ with one line per tick for a rule that stays broken.
_WARN_EVERY_S = 300.0
# Bound on the per-rule throttle table (the registry holds a handful of
# rules; the cap only stops an unbounded set of names from growing it).
_WARN_TABLE_MAX = 64
_last_warn_at: dict = {}

_CALLOUT_KEYS = frozenset(("tag", "line", "eta_s", "kind"))
_CALLOUT_KIND = "macro"

# MIA floors (seconds). A blip of fog is not a macro signal: the objective
# rule wants a real rotation (>= MIN_MIA_S), the gank warning wants the
# longer lane-roam-grade absence the decision detector also uses
# (``detect_lane_roam_window`` in core/decision_detector.py uses >= 12s).
MIN_MIA_S = 8.0
GANK_MIN_MIA_S = 12.0

# Objective-danger window: the spawn is "live" from OBJECTIVE_WINDOW_S out
# down to a short post-spawn grace (same -5..60 shape as
# ``detect_objective_contest_with_missing`` in core/decision_detector.py).
OBJECTIVE_WINDOW_S = 60.0
OBJECTIVE_GRACE_S = 5.0

# The gank warning is a LANING-phase read (core.lead_projection phase
# boundaries: early < 600s).
_LANING_PHASE = "early"

_OBJECTIVE_LABELS = {"dragon": "Drake", "baron": "Baron"}


@dataclass(frozen=True)
class MacroRule:
    """One pure rule: fires ``emit(ctx)`` when ``predicate(ctx)`` holds."""

    name: str
    predicate: Callable
    emit: Callable


def _soonest_objective(ctx) -> Optional[tuple]:
    """(tag, eta_s) of the soonest dragon/baron inside the danger window,
    or None when neither is live."""
    candidates = []
    for tag, eta in (("dragon", ctx.next_dragon_eta_s),
                     ("baron", ctx.next_baron_eta_s)):
        if not isinstance(eta, (int, float)) or isinstance(eta, bool):
            continue
        if -OBJECTIVE_GRACE_S <= eta <= OBJECTIVE_WINDOW_S:
            candidates.append((float(eta), tag))
    if not candidates:
        return None
    eta, tag = min(candidates)
    return tag, eta


def _objective_action(mode: object) -> str:
    """The action clause: "ward" ONLY when the mode has wards (fail-CLOSED
    truth table); otherwise group/back off.

    The capability is read for the CANONICAL registry mode, not the raw
    spelling: "client" and "game" run the SR rules, but
    ``has_capability("client", "has_wards")`` is False, so they used to tell
    an SR player to "group up or back off" instead of warding (S144-T-1250).
    An unknown mode canonicalises to None, which has no wards.
    """
    if has_capability(_canonical_mode(mode), "has_wards"):
        return "ward the pit and group"
    return "group up or back off"


def _objective_danger_pred(ctx) -> bool:
    return (len(ctx.missing_enemies(MIN_MIA_S)) >= 2
            and _soonest_objective(ctx) is not None)


def _objective_danger_emit(ctx) -> Optional[dict]:
    """The objective-danger callout, or None when no objective is live.

    The emit re-reads the schedule; when nothing is in the window it
    DECLINES. It used to fall back to ``("dragon", 0.0)`` and so invented a
    "Drake UP now" callout whenever the predicate and the emit disagreed
    (S144-T-1249).
    """
    soonest = _soonest_objective(ctx)
    if soonest is None:
        return None
    tag, eta = soonest
    label = _OBJECTIVE_LABELS.get(tag, tag)
    n = len(ctx.missing_enemies(MIN_MIA_S))
    when = f"in {int(eta)}s" if eta > 0 else "UP now"
    action = _objective_action(ctx.mode)
    return {
        "tag": "macro_objective_danger",
        "line": f"{label} {when} - {n} missing, {action}",
        "eta_s": round(eta, 1),
        "kind": "macro",
    }


def _is_gank_zone(zone: str) -> bool:
    """River / jungle-adjacent last-seen zones (vision_tracker _sr_zone
    vocabulary: *_river, *_jungle, dragon_pit/baron_pit).

    A zone that is not a str is not a gank zone; a truthy non-str used to
    raise AttributeError and take the whole gank rule down (S144-T-1251).
    """
    if not isinstance(zone, str):
        return False
    z = zone.lower()
    return ("river" in z) or ("jungle" in z) or ("pit" in z)


def _gank_missing(ctx) -> tuple:
    return tuple(e for e in ctx.missing_enemies(GANK_MIN_MIA_S)
                 if _is_gank_zone(e.last_seen_zone))


def _gank_warning_pred(ctx) -> bool:
    return ctx.phase == _LANING_PHASE and len(_gank_missing(ctx)) >= 2


def _gank_warning_emit(ctx) -> dict:
    n = len(_gank_missing(ctx))
    return {
        "tag": "macro_gank_warning",
        "line": f"{n} missing near river/jungle - care ganks, hug tower",
        "eta_s": None,
        "kind": "macro",
    }


_OBJECTIVE_DANGER_RULE = MacroRule(
    name="objective_danger",
    predicate=_objective_danger_pred,
    emit=_objective_danger_emit,
)
_GANK_WARNING_RULE = MacroRule(
    name="gank_warning",
    predicate=_gank_warning_pred,
    emit=_gank_warning_emit,
)

# Ordered, per-mode. ARAM/ARENA are EMPTY-but-present (shared vision / no
# fog); adding a mode-specific rule later is purely additive. NO mode ever
# falls back to another mode's rules.
MACRO_RULE_REGISTRY: dict = {
    "sr": (_OBJECTIVE_DANGER_RULE, _GANK_WARNING_RULE),
    "aram": (),
    "arena": (),
}

# Mode-spelling map into the registry keyspace. Mirrors the dashboard
# resolver's _MODE_KEY_TO_LOWER (sr/client/game -> sr) plus the raw Riot
# strings core.mode_capabilities normalizes (CLASSIC/KIWI/CHERRY).
_MODE_SPELLINGS: dict = {
    "sr": "sr", "classic": "sr", "client": "sr", "game": "sr",
    "aram": "aram", "kiwi": "aram",
    "arena": "arena", "cherry": "arena",
}


def _canonical_mode(mode: object) -> Optional[str]:
    """The registry key for ``mode`` ("sr" / "aram" / "arena"), or None for
    a non-str or unknown spelling. Never raises."""
    try:
        if not isinstance(mode, str):
            return None
        return _MODE_SPELLINGS.get(mode.strip().lower())
    except Exception:  # noqa: BLE001 - fail-soft contract (str subclass)
        return None


def rules_for(mode: object) -> tuple:
    """The ordered rule tuple for ``mode``; () for empty/unknown modes
    (fail-CLOSED, no SR fallback). Never raises."""
    try:
        key = _canonical_mode(mode)
        if key is None:
            return ()
        rules = MACRO_RULE_REGISTRY.get(key)
        return rules if isinstance(rules, tuple) else ()
    except Exception:  # noqa: BLE001 - fail-soft contract
        return ()


def _rule_name(rule: object) -> str:
    """A loggable rule name: the rule's str name, else "<unnamed>" (a
    non-str name is never formatted into the log). Never raises, so a
    hostile rule object cannot stop the walk from its except arm."""
    try:
        name = getattr(rule, "name", None)
        if isinstance(name, str) and name:
            return name[:80]
    except Exception:  # noqa: BLE001 - a hostile rule is just unnamed
        pass
    return "<unnamed>"


def _warn_rule(name: str, reason: str) -> None:
    """One throttled WARNING per rule per ``_WARN_EVERY_S`` (S144-T-1251).

    ``reason`` is an exception CLASS name or a fixed phrase - never an
    exception message, which could carry payload text. Never raises (a
    broken log sink is swallowed).
    """
    try:
        now = time.monotonic()
        last = _last_warn_at.get(name)
        if last is not None and now - last < _WARN_EVERY_S:
            return
        if name not in _last_warn_at and len(_last_warn_at) >= _WARN_TABLE_MAX:
            _last_warn_at.clear()
        _last_warn_at[name] = now
        _log.warning("macro rule %s skipped (%s)", name, reason)
    except Exception:  # noqa: BLE001, S110 - a log failure must not raise
        pass


def _is_eta(value: object) -> bool:
    """None or a finite real number (never a bool)."""
    if value is None:
        return True
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(float(value))
    except OverflowError:
        return False


def _valid_callout(out: object) -> bool:
    """True for exactly the canonical ``{tag, line, eta_s, kind="macro"}``
    row: tag and line non-blank str, eta_s None or a finite real number.
    Anything else is a malformed emit (S144-T-1248). Never raises."""
    try:
        return bool(
            isinstance(out, dict)
            and set(out) == _CALLOUT_KEYS
            and isinstance(out["tag"], str) and out["tag"].strip()
            and isinstance(out["line"], str) and out["line"].strip()
            and _is_eta(out["eta_s"])
            and isinstance(out["kind"], str)
            and out["kind"] == _CALLOUT_KIND
        )
    except Exception:  # noqa: BLE001 - a hostile dict is malformed
        return False


def evaluate(ctx, *, zoi: object = None,
             districts: object = None) -> Optional[dict]:
    """Walk the mode's ordered rules first-match-wins; return at most ONE
    ``{tag, line, eta_s, kind="macro"}`` callout, else None.

    ``zoi`` / ``districts`` are the documented district-enrichment seam
    for v1 - accepted and IGNORED in fog-only v0. NEVER raises: garbage
    context or unknown mode -> None. A broken rule (raises, or emits a
    malformed callout) is skipped with a throttled WARNING and the rest of
    the registry still runs; an emit that returns None declines and the
    walk continues. It used to RETURN None on any non-dict emit, so the
    rules after it never ran, and returned a malformed dict verbatim
    (S144-T-1248). The returned row is a fresh dict.
    """
    del zoi, districts  # v0 is fog-only; kwargs are the v1 seam.
    try:
        mode = getattr(ctx, "mode", None)
        for rule in rules_for(mode):
            try:
                if not rule.predicate(ctx):
                    continue
                out = rule.emit(ctx)
            except Exception as exc:  # noqa: BLE001 - skip the broken rule
                _warn_rule(_rule_name(rule), type(exc).__name__)
                continue
            if out is None:
                continue
            if not _valid_callout(out):
                _warn_rule(_rule_name(rule), "malformed callout")
                continue
            return dict(out)
        return None
    except Exception as exc:  # noqa: BLE001 - fail-soft contract, never raise
        _warn_rule("<evaluate>", type(exc).__name__)
        return None
