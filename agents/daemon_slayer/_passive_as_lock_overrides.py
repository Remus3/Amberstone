"""2026-07-12 - per-champion attack-speed LOCK + AS/crit -> AD conversion registry.

A tiny class of champions have an INNATE passive that LOCKS their attack speed
(item / rune attack speed grants nothing) and instead converts a portion of that
would-be bonus attack speed - plus a portion of critical strike chance - into
bonus ATTACK DAMAGE, scaled as a percentage of BASE AD. Jhin's ``Whisper`` is
the canonical (currently only) case: his attack speed is frozen at 0.625 and he
gains bonus AD = (level% + 0.30 per 1% bonus AS + 0.35 per 1% crit) of base AD.

The DS stat pipeline (``engine.build_champion``) resolves base + item + rune AS
into ``item_totals["as_pct"]`` and folds it into ``stats["as"]`` via the generic
AS rebuild. No structured DDragon / Meraki field carries Whisper: the snapshot's
Every Moment Matters prose states the 4% : 44% level endpoints and both
coefficients, but not the per-level table between them (that is wiki-only, see
GROUND TRUTH), and nothing in the stat pipeline reads prose. So without this
registry the engine (1) over-credits Jhin with item
attack speed he can never actually gain and (2) under-credits the AD his passive
converts that attack speed / crit into. Both errors compound in every scorer that
resolves stats (dps / burst / ability_dps / hybrid / ehp / rank / beam /
build_order), so the fix lives at the single load-time chokepoint
``engine.build_champion`` rather than in any one scorer.

CONSUMER: ``engine.build_champion`` unconditionally (DEFAULT-ON) - Whisper is a
permanent mechanic, not an opt-in seam. The consumer walk is guarded on
``as_lock_entry(champion_id) is not None``, so every champion WITHOUT an entry is
byte-identical to the prior engine version. A second reader,
``dps.compute_dps``, looks up the same entry in its rune attack-speed fold
(R155) and grants a locked champion ZERO rune attack speed, because that fold
runs downstream of the build_champion zeroing.

WHY AN EXPLICIT DICT, not an automatic "attackspeedperlevel == 0" rule: Belveth
shares Jhin's ``attackspeedperlevel == 0`` DDragon signature but has UNCAPPED
attack-speed scaling (item AS raises her AS normally). A perlevel-derived rule
would wrongly lock her. The lock is a bespoke champion mechanic and MUST be keyed
by champion id, verified per entry from the cited wiki fragment.

WHY HAND-AUTHORED, not parsed: same reasoning as the sibling
``_passive_as_overrides`` / ``_passive_damage_overrides`` registries - a text
parser mis-extracts the "X% (based on level)" endpoints and re-breaks on each
patch's prose rewrite. The exact coefficients + level table are authored from the
verbatim wiki fragment cited in the entry ``note``; a future patch re-extract
re-verifies the cited text rather than re-parsing it.

GROUND TRUTH: wiki.leagueoflegends.com Template:Data_Jhin/Whisper?action=raw,
re-verified 2026-07-12 (patch 16.13.1). Level% table
``4;5;6;7;8;9;10;11;12;14;16;20;24;28;32;36;40;44`` (L1-18); "0.3% per 1% bonus
attack speed"; "0.35% per 1% critical strike chance" (the crit coefficient was
0.4 historically, 0.35 as of this verification); "Jhin's attack speed cannot
increase except by leveling up".
"""
from __future__ import annotations

import sys
from dataclasses import dataclass
from decimal import Decimal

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


@dataclass(frozen=True)
class AsLockEntry:
    """One champion's attack-speed lock + AS/crit -> base-AD conversion.

    locks_as: when True the champion's item/rune bonus attack speed is zeroed
      before the AS rebuild, so resolved AS stays at the leveled base value.
    level_ad_pct: 18-tuple of the bonus-AD percentage of BASE AD granted purely
      by champion level (index ``level - 1``); e.g. Jhin 4% at level 1, 44% at 18.
    ad_per_bonus_as: bonus AD as a fraction of base AD, per 1.0 (=100%) of bonus
      attack speed. 0.30 means 40% bonus AS -> 0.30 * 0.40 = 12% of base AD.
    ad_per_crit: bonus AD as a fraction of base AD, per 1.0 (=100%) of crit
      chance. 0.35 means 25% crit -> 0.35 * 0.25 = 8.75% of base AD.
    note: provenance (verbatim wiki fragment + patch).
    """

    locks_as: bool
    level_ad_pct: tuple[float, ...]
    ad_per_bonus_as: float = 0.30
    ad_per_crit: float = 0.35
    note: str = ""

    def level_ad_fraction(self, level: int) -> float:
        """Innate bonus-AD fraction of base AD from champion level alone.

        S144-D-572: ``int(level)`` clamped to ``[1, 18]`` - +inf reads 18, -inf,
        NaN and anything ``int()`` refuses read 1, never raising (the
        ``rune_procs._clamp_level`` rule). Every comparable number reads as it
        did through the old ``1 if level < 1 else (18 if level > 18 else
        int(level))``.
        S144-D-608: a numeric text level ``int()`` refuses ("9.7", "18.0",
        "inf") reads as the float it spells; it read 1.
        """
        huge = _decimal_past_int_cap(level)  # S144-D-613: never int() it
        if huge is not None:
            return self.level_ad_fraction(huge)
        try:
            idx = max(1, min(18, int(level)))
        except OverflowError:
            try:
                idx = 18 if level > 0 else 1
            except Exception:  # noqa: BLE001 - a junk level reads 1
                idx = 1
        except Exception:  # noqa: BLE001 - a junk level reads 1
            if isinstance(level, (str, bytes, bytearray)):
                # S144-D-608: text int() refuses ("9.7", "1e400") reads as the
                # float it spells; text float() refuses too stays junk.
                try:
                    return self.level_ad_fraction(float(level))
                except Exception:  # noqa: BLE001 - junk text stays junk
                    pass
            idx = 1
        return self.level_ad_pct[idx - 1] / 100.0


# champion_id (canonical DDragon id) -> AsLockEntry. Exactly ONE entry (Jhin);
# no other live champion has an attack-speed-lock passive. Belveth is the
# deliberate NON-entry (see module docstring: same perlevel==0 signature, but
# her AS is uncapped so she must NOT be locked).
_AS_LOCK_OVERRIDES: dict[str, AsLockEntry] = {
    # Jhin Whisper: "Jhin's attack speed cannot increase except by leveling up"
    # and he gains bonus AD equal to (4% : 44% based on level, + 0.35% per 1%
    # critical strike chance, + 0.3% per 1% bonus attack speed) of his BASE
    # attack damage. Base AS is a flat 0.625 (attackspeedperlevel 0).
    "Jhin": AsLockEntry(
        locks_as=True,
        level_ad_pct=(4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0, 11.0, 12.0,
                      14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0),
        ad_per_bonus_as=0.30,
        ad_per_crit=0.35,
        note=(
            "Whisper (wiki raw 16.13.1): AS locked (base 0.625); bonus AD = "
            "(4%:44% by level + 0.35% per 1% crit + 0.3% per 1% bonus AS) of BASE AD."
        ),
    ),
}


def as_lock_entry(champion_id: str) -> AsLockEntry | None:
    """Return the AsLockEntry for ``champion_id`` or None (no AS-lock passive)."""
    return _AS_LOCK_OVERRIDES.get(champion_id)
