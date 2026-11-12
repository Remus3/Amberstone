"""R59 (ENGINE 1.170.0, 2026-07-02) - target-side Lifeline shield magnitude.

Shared helper for the ``assume_lifeline_shield`` seam in ``burst.compute_burst
_damage`` and ``dps.compute_dps``. Where ``ehp.py`` already values the WIELDER's
own Lifeline shield (Phase 1.5, ENGINE 1.27.0), this closes the symmetric
OFFENSE-side omission: a modeled TARGET holding a Lifeline item first gains a
low-HP shield that absorbs part of the incoming burst, so the burst actually
delivered is smaller than the raw combo total.

Magnitude reuses the Phase-1.5 ``ItemShield`` already extracted from Meraki into
``_effects_data.ITEM_EFFECTS`` (no re-parse of wiki-template effect strings) for
the three lifeline items this helper models on the TARGET side:

  * Immortal Shieldbow 6673 - ANY shield, flat 400 (<=L9) lerp-> 700 (>=L18),
    ranged x0.80. Pure level-scaled flat, NO wielder-stat dependency -> the
    canonical representative a modeled target is assumed to hold (an exact
    magnitude that needs zero extra target-build assumptions; conservative -
    it never overshoots Sterak/Maw whose stat-scaling terms it omits).
  * Sterak's Gage 3053 - ANY shield, 60% of the target's bonus HP.
  * Maw of Malmortius 3156 - MAGICAL shield, flat 200 + 150% bonus AD, ranged
    x0.75.

Byte-identical when the seam is OFF: callers only invoke this helper inside the
``assume_lifeline_shield`` branch. Live default-ON flip is operator-gated
(docs/LIVE_GAME_GATED_SYNC.md).
"""
from __future__ import annotations

import math
import sys
from decimal import Decimal

from ._effects_data import ITEM_EFFECTS

# Target-side modeled subset, NOT a census of the family. The
# unique_passive_key="lifeline" family is 12 items today (measured 2026-09-03):
# 10 carry an ItemShield, and 2 - Protoplasm Harness 2525 / 222525 - grant
# maximum Health plus a heal instead, so their shield=None is correct. These
# three are the ones modeled here and each of the three does carry an
# ItemShield. Do NOT widen this tuple into a derived family census: pulling a
# shield-less member into a target-shield assumption would invent EHP that
# does not exist.
LIFELINE_ITEM_IDS: tuple[str, ...] = ("6673", "3053", "3156")

# Canonical representative Lifeline item a modeled target is assumed to hold.
# Shieldbow's shield is level-scaled flat with no wielder-stat dependency, so
# resolve_magnitude(level) alone is Meraki-exact with no target-build guess.
ASSUME_LIFELINE_TARGET_ITEM_ID = "6673"


# Python's default int-string limit; int() of a Decimal past it is quadratic.
_INT_DIGITS_CAP = sys.int_info.default_max_str_digits


def _decimal_past_int_cap(level: object) -> float | None:
    """+-inf for an exact Decimal too long for int(), else None (S144-D-613).

    ``int(Decimal("1e10000000"))`` builds every digit and hangs (quadratic in
    the exponent). An exact, finite, nonzero Decimal whose int would pass
    4300 digits reads as the float it spells, as a digit string that long
    already does; only exact, context-free Decimal methods are called.
    S144-D-615: a subclass whose ``int()`` still runs ``Decimal.__int__``
    hangs the same way, so it reads the same, through the UNBOUND methods (no
    override is read). Its ``__int__`` owner is found as ``int()`` finds it,
    in the real MRO's class dicts, so no metaclass hook runs. A subclass
    whose ``__int__`` is not Decimal's, an unreadable class, a non-finite or
    a zero Decimal is None.
    """
    cls = type(level)
    # S144-D-618: the plain level types skip the MRO walk; none owns
    # Decimal.__int__, so each is None as before. ``is`` runs no metaclass
    # ``__eq__``.
    if cls is int or cls is float or cls is bool or cls is str:
        return None
    if cls is not Decimal:
        try:
            mro = type.__dict__["__mro__"].__get__(cls)
            dict_of = type.__dict__["__dict__"].__get__
            owner = next(k for k in mro if "__int__" in dict_of(k))
        except Exception:  # noqa: BLE001 - an unreadable class keeps int()
            return None
        if owner is not Decimal:
            return None
    if not Decimal.is_finite(level) or Decimal.is_zero(level):
        return None
    if Decimal.adjusted(level) < _INT_DIGITS_CAP:
        return None
    return float("-inf") if Decimal.is_signed(level) else float("inf")


def _level_int(level) -> int:
    """``int(level)``, never raising (S144-D-570).

    +inf reads 18 and -inf reads 1 (``int(+-inf)`` raises OverflowError); NaN
    and anything ``int()`` refuses read 1 - the ``rune_procs._clamp_level`` rule
    (S144-D-115). An int-convertible level is passed through unchanged, since
    ``resolve_magnitude`` already pins an out-of-window level to its endpoint.
    S144-D-608: a numeric text level ``int()`` refuses ("9.7", "18.0",
    "inf", "1e400") reads as the float it spells, as in
    ``enemy_runes._clamp_level``; it read 1.
    """
    huge = _decimal_past_int_cap(level)  # S144-D-613: never int() it
    if huge is not None:
        return _level_int(huge)
    try:
        return int(level)
    except OverflowError:
        try:
            return 18 if level > 0 else 1
        except Exception:  # noqa: BLE001 - a junk level reads 1
            return 1
    except Exception:  # noqa: BLE001 - a junk level reads 1
        if isinstance(level, (str, bytes, bytearray)):
            # S144-D-608: text int() refuses ("9.7", "1e400") reads as the
            # float it spells; text float() refuses too stays junk.
            try:
                return _level_int(float(level))
            except Exception:  # noqa: BLE001 - junk text stays junk
                pass
        return 1


def _pool_float(value) -> float:
    """``float(value)``, never raising (S144-D-573).

    An int past the float range reads as the signed infinity (the inf pool's
    existing result); anything ``float()`` refuses reads NaN, an unusable pool
    that ``resolve_magnitude``'s ``max(0.0, ...)`` already drops.
    """
    try:
        return float(value)
    except OverflowError:
        try:
            return math.inf if value > 0 else -math.inf
        except Exception:  # noqa: BLE001 - a junk pool reads NaN
            return math.nan
    except Exception:  # noqa: BLE001 - a junk pool reads NaN
        return math.nan


def target_lifeline_shield(
    level: int,
    item_id: str = ASSUME_LIFELINE_TARGET_ITEM_ID,
    target_bonus_hp: float = 0.0,
    target_bonus_ad: float = 0.0,
    target_is_ranged: bool = False,
) -> float:
    """Meraki-exact one-shot Lifeline shield magnitude for ``item_id``.

    Delegates to ``ItemShield.resolve_magnitude`` (level lerp + bonus-HP / bonus
    -AD scaling + ranged modifier, floored at 0). Returns 0.0 for an unknown
    item id or an item that carries no ``shield`` (the 99% case).
    """
    eff = ITEM_EFFECTS.get(str(item_id))
    if eff is None or eff.shield is None:
        return 0.0
    return eff.shield.resolve_magnitude(
        level=_level_int(level),
        bonus_hp=_pool_float(target_bonus_hp),
        bonus_ad=_pool_float(target_bonus_ad),
        is_ranged=bool(target_is_ranged),
    )
