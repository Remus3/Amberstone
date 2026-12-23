"""Item fields that differ by game mode, melee / ranged owner or level (S144-R-176).

``ITEM_EFFECTS`` holds one value per field: the Summoner's Rift, melee one.
Damage procs read the split themselves, through ``CallContext.pick``. The plain
number fields (a damage amp, a shield ratio, an active's AD ratio) cannot, so
their other values are listed here and folded in when the effects are collected.

Source: the CommunityDragon 16.24 item file (``items.cdtb.bin.json``), field
``mDataValues`` and its ``DataValuesModeOverride`` block ``ARAM``. DDragon prose
prints none of these numbers.

ARAM Mayhem (``KIWI``) has its own override block (``Kiwi``). It repeats the ARAM
numbers for every row below; Blade of The Ruined King and Liandry's Torment, which
it leaves at the Rift value, are split in ``CallContext.pick`` (RM-2272). A caller
that sends Mayhem as ``ARAM`` still gets the ARAM numbers.
"""

from __future__ import annotations

from dataclasses import replace
from functools import lru_cache
from typing import TYPE_CHECKING

from .data_loader import is_aram_family

if TYPE_CHECKING:
    from ._effects_types import ItemEffect

# item id -> field -> value. A dotted name reaches into the shield or the heal.
_ARAM_FIELDS: dict[str, dict[str, float]] = {
    "3053": {"shield.bonus_hp_scaling": 0.70},  # Sterak's Gage BaseShieldRatio
    "3074": {"physical_burst_total_ad_ratio": 1.0},  # Ravenous Hydra ActiveADRatio
    "3118": {  # Malignance: 40 + 2.8% AP per second, 3 seconds
        "magic_burst_base": 120.0,
        "magic_burst_ap_ratio": 0.084,
    },
    "6333": {"heal.bonus_ad_scaling": 1.0},  # Death's Dance BonusADRatio
    "6692": {"shield.bonus_ad_scaling": 0.50},  # Eclipse MeleeShieldADRatio
    "6631": {"physical_burst_total_ad_ratio": 1.0},  # Stridebreaker ADRatio
}

_RANGED_FIELDS: dict[str, dict[str, float]] = {
    "3161": {"ability_damage_amp_per_stack": 0.015},  # Spear of Shojin RangedMod 0.5
    "223161": {"ability_damage_amp_per_stack": 0.015},
    "446632": {"heal.flat": 56.0},  # Divine Sunderer RangedPercentHP 4%, not 6%
    "3877": {"damage_amp_pct": 0.05},  # Bloodsong RangedDamageAmp
}


# Innervating Locket (Arena) pays its 100 to 250 ability power only after 30
# charges, and the charges start at zero every round. ASSUMED: a player holds that
# power for this share of a round. "Any Ability cast within 800 range" is a charge
# (DDragon 16.24.1), so the four champions of the round fill it; each of them casts
# 15.4 abilities per round (2432 players of 162 recorded Arena games), and
# 1 - 30 / (4 x 15.4), averaged over the players, is 0.49.
LOCKET_CHARGED_SHARE: float = 0.49

# item id -> field -> (value at level 1, value at level 18), linear between.
_LEVEL_FIELDS: dict[str, dict[str, tuple[float, float]]] = {
    "447104": {  # Innervating Locket APAmount
        "bonus_ap_stacked": (100.0 * LOCKET_CHARGED_SHARE, 250.0 * LOCKET_CHARGED_SHARE),
    },
}


def _apply(eff: ItemEffect, fields: dict[str, float]) -> ItemEffect:
    plain: dict[str, object] = {}
    for name, value in fields.items():
        part, _, sub = name.partition(".")
        if sub:
            plain[part] = replace(plain.get(part, getattr(eff, part)), **{sub: value})
        else:
            plain[part] = value
    return replace(eff, **plain)


@lru_cache(maxsize=1024)
def _variant(eff: ItemEffect, *, is_aram: bool, is_melee: bool) -> ItemEffect:
    if is_aram and eff.item_id in _ARAM_FIELDS:
        eff = _apply(eff, _ARAM_FIELDS[eff.item_id])
    if not is_melee and eff.item_id in _RANGED_FIELDS:
        eff = _apply(eff, _RANGED_FIELDS[eff.item_id])
    return eff


def item_variant(
    eff: ItemEffect, mode: str, *, is_melee: bool, level: int = 0,
) -> ItemEffect:
    """Return ``eff`` with the values of this mode, owner and level."""
    # ``eff`` itself if none differ. A caller without a level (0) gets the table's
    # value for a field that grows with level.
    if level > 0 and eff.item_id in _LEVEL_FIELDS:
        share = (min(level, 18) - 1) / 17.0
        eff = _apply(eff, {
            name: low + (high - low) * share
            for name, (low, high) in _LEVEL_FIELDS[eff.item_id].items()
        })
    if eff.item_id not in _ARAM_FIELDS and eff.item_id not in _RANGED_FIELDS:
        return eff
    return _variant(eff, is_aram=is_aram_family(mode), is_melee=is_melee)
