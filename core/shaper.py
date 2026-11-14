"""
core/shaper.py - Interactive Item Shaper backend primitive.

BACKEND-ONLY. No UI surface. Scoped from the BACKLOG entry
"Interactive Item Shaper (post-DS-100%)" - the underlying scorer surface
is solid (6 archetype scorers wired, 547/705 items, no fallbacks) so we
can ship the primitive ahead of DS 100% coverage. The UI layer remains
blocked on DS 100% per operator gate.

Surface (this module is the ONLY public boundary):

  ShaperState(damage_nudge, survivability_nudge, utility_nudge)
      Frozen dataclass; ints clamped to {-2, -1, 0, +1, +2}. Values
      outside the range raise ValueError at construction time so a bad
      caller fails loud, not silently.

  apply_shaper(weights: Mapping, shaper: ShaperState) -> dict
      Pure function. Takes an archetype scorer's weight mapping and
      returns a NEW dict (input never mutated) with each axis nudged by
      +/- 0.075 per knob step. After all 3 knobs apply, every NUDGED
      weight is clamped to [0.05, 0.90] and the whole dict is
      renormalized to sum to 1.0. An un-nudged weight is never clamped,
      so all-zero knobs are the identity (up to that renormalization).
      Each weight must be a finite, non-negative real number: a wrong
      type (a bool included) is a TypeError and a non-finite or negative
      value a ValueError, each naming the key; a non-mapping ``weights``
      or a non-ShaperState ``shaper`` is a TypeError.

Axis classification is by substring match on the dict keys:
  - "damage"        -> damage axis (e.g. Bruiser 'damage_alpha')
  - "survivability" -> survivability axis (e.g. Bruiser 'survivability_beta')
  - "utility"       -> utility axis (e.g. Bruiser 'utility_gamma')

Keys that match no axis (a non-str key included) are never nudged:
they keep their original value through the knob step and only the
renorm step scales them, so the FULL dict still sums to 1.0.

Degenerate guard: if after the per-axis math the weights collapse to
all-zero (no positive mass to renormalize), a copy of the original
dict is returned and a warning is logged. All-IDENTICAL weights are
NOT degenerate: they renormalize to the uniform distribution. Before
S144-T-1401 they snapped back to baseline, so a knob press that
happened to land on uniform was thrown away - 0.65 / 0.35 with damage
-2 and survivability +2 came back 0.65 / 0.35 while survivability +1
gave 0.46, so raising a knob LOWERED its own axis on /api/ds-shape.

Non-engine module. Does NOT alter the scorer weights at their source
in `agents/daemon_slayer/rank.py` - the shaper transforms a copy at
call-time only; the scorer dict is the source of truth. No
ENGINE_VERSION bump is owed.
"""
from __future__ import annotations

import logging
import math
from collections.abc import Mapping
from dataclasses import dataclass

logger = logging.getLogger(__name__)

# Tuning constants. NUDGE_STEP is the per-click shift applied to the
# raw axis weight BEFORE clamp + renorm; 0.075 was chosen so that the
# typical Bruiser baseline (0.65 / 0.35 / 0.0) shifts by roughly the
# +/- 0.10-0.15 range the BACKLOG note sketched (alpha 0.65 -> ~0.80
# with DAMAGE+1 after renorm, ~0.45 with SURVIVABILITY+1 after renorm).
NUDGE_STEP: float = 0.075
WEIGHT_MIN: float = 0.05
WEIGHT_MAX: float = 0.90
KNOB_MIN: int = -2
KNOB_MAX: int = 2

# Substring tags used to classify dict keys to axes. Lowercased compare.
_AXIS_TAGS = {
    "damage": "damage",
    "survivability": "survivability",
    "utility": "utility",
}


@dataclass(frozen=True)
class ShaperState:
    """Three knobs. Each in {-2, -1, 0, +1, +2}. Frozen, hashable."""

    damage_nudge: int = 0
    survivability_nudge: int = 0
    utility_nudge: int = 0

    def __post_init__(self) -> None:
        """Require every nudge to be an int inside the knob range."""
        for name, val in (
            ("damage_nudge", self.damage_nudge),
            ("survivability_nudge", self.survivability_nudge),
            ("utility_nudge", self.utility_nudge),
        ):
            if not isinstance(val, int) or isinstance(val, bool):
                raise ValueError(
                    f"ShaperState.{name} must be int, got {type(val).__name__}"
                )
            if val < KNOB_MIN or val > KNOB_MAX:
                raise ValueError(
                    f"ShaperState.{name}={val} out of range "
                    f"[{KNOB_MIN}, {KNOB_MAX}]"
                )


def _classify_axis(key: object) -> str | None:
    """Return 'damage' / 'survivability' / 'utility' / None for a key.

    A non-str key matches no axis (S144-T-1403: it used to raise
    AttributeError on ``key.lower()``).
    """
    if not isinstance(key, str):
        return None
    lk = key.lower()
    # Order matters only for disambiguation; substrings here are
    # disjoint in every archetype scorer dict we ship.
    for tag, axis in _AXIS_TAGS.items():
        if tag in lk:
            return axis
    return None


def _degenerate(values: list[float]) -> bool:
    """Report whether there is no positive mass to renormalize (all ~zero)."""
    return all(abs(v) < 1e-12 for v in values)


def _key_label(key: object) -> str:
    """Return ``repr(key)`` cut to 80 chars for an error message."""
    text = repr(key)
    return text if len(text) <= 80 else text[:77] + "..."


def _weight(key: object, val: object) -> float:
    """Return ``val`` as a float, or raise naming ``key``.

    TypeError for a value that is not an int / float (a bool included),
    ValueError for one that is non-finite, negative or too large.

    S144-T-1402: a weight used to go through a bare ``float()`` - a NaN
    or inf weight was clamped into WEIGHT_MAX (a fabricated 0.9), a
    negative one on an un-nudged key came back negative, a bool read as
    1.0 and a numeric string was silently accepted.
    """
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        kind = type(val).__name__
        msg = f"shaper weight {_key_label(key)} must be a real number, got {kind}"
        raise TypeError(msg)
    try:
        f = float(val)
    except OverflowError:
        msg = f"shaper weight {_key_label(key)} is too large for a float"
        raise ValueError(msg) from None
    if not math.isfinite(f) or f < 0.0:
        msg = f"shaper weight {_key_label(key)} must be finite and >= 0, got {f!r}"
        raise ValueError(msg)
    return f


def apply_shaper(weights: Mapping, shaper: ShaperState) -> dict:
    """
    Apply the three knobs to a weight mapping and return a NEW dict.

    The returned dict has the same keys as the input. Each NUDGED value
    is clamped to [WEIGHT_MIN, WEIGHT_MAX], an un-nudged value is left
    as it is, then the whole dict is renormalized so values sum to 1.0.
    If the result has no positive mass (all-zero) a copy of the ORIGINAL
    weights is returned. A weight that is not a real number is a
    TypeError and one that is non-finite or negative a ValueError, each
    naming the key; a non-mapping ``weights`` or a non-ShaperState
    ``shaper`` is a TypeError (S144-T-1405).

    `weights` is never mutated.
    """
    if not isinstance(weights, Mapping):
        msg = f"apply_shaper weights must be a mapping, got {type(weights).__name__}"
        raise TypeError(msg)
    if not isinstance(shaper, ShaperState):
        msg = f"apply_shaper shaper must be a ShaperState, got {type(shaper).__name__}"
        raise TypeError(msg)
    values = {key: _weight(key, val) for key, val in weights.items()}
    if not values:
        return {}

    # 1) Compute per-axis shift from knobs.
    shifts = {
        "damage": shaper.damage_nudge * NUDGE_STEP,
        "survivability": shaper.survivability_nudge * NUDGE_STEP,
        "utility": shaper.utility_nudge * NUDGE_STEP,
    }

    # 2) Apply shift per key (axis-classified), copy into a new dict.
    #    Track which keys were ACTUALLY nudged so the clamp only
    #    applies where a shift moved the weight - a baseline value of
    #    0.0 on a legitimately-disabled axis with zero knob must round
    #    -trip to 0.0 unchanged (identity invariant).
    nudged: dict = {}
    was_shifted: dict = {}
    for key, val in values.items():
        axis = _classify_axis(key)
        if axis is not None:
            shift = shifts[axis]
            nudged[key] = val + shift
            was_shifted[key] = abs(shift) > 1e-12
        else:
            nudged[key] = val
            was_shifted[key] = False

    # 3) Clamp each SHIFTED value to [WEIGHT_MIN, WEIGHT_MAX]. An
    #    un-shifted value is left alone at both ends: the floor would
    #    inflate a 0.0 baseline, and the ceiling broke the identity for
    #    a baseline above WEIGHT_MAX (S144-T-1404: 0.95 / 0.05 with zero
    #    knobs came back 0.947 / 0.053). The input validation above is
    #    the defence against pathological values now.
    clamped = {
        k: max(WEIGHT_MIN, min(WEIGHT_MAX, v)) if was_shifted[k] else v
        for k, v in nudged.items()
    }

    # 4) Degenerate guard. If the clamp left no positive mass (all-zero),
    #    snap back to baseline. Identical values are a valid (uniform)
    #    distribution and fall through to the renorm (S144-T-1401).
    clamp_values = list(clamped.values())
    if _degenerate(clamp_values):
        logger.warning(
            "shaper: degenerate post-clamp weight distribution "
            "(keys=%s clamp_values=%s knobs=%s) - returning baseline",
            list(values.keys()),
            clamp_values,
            (
                shaper.damage_nudge,
                shaper.survivability_nudge,
                shaper.utility_nudge,
            ),
        )
        return dict(weights)

    # 5) Renormalize to sum to 1.0. Every value is finite and >= 0 and
    #    the mass is positive (step 4), so the total is positive - but
    #    finite values near the float max can still SUM to inf, which
    #    would turn every share into 0.0. Scale by the peak first then.
    total = sum(clamp_values)
    if not math.isfinite(total):
        peak = max(clamp_values)
        clamped = {k: v / peak for k, v in clamped.items()}
        total = sum(clamped.values())
    return {k: v / total for k, v in clamped.items()}


__all__ = ["NUDGE_STEP", "WEIGHT_MAX", "WEIGHT_MIN", "ShaperState", "apply_shaper"]
