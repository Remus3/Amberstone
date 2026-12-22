# arch: enemy armor / mr / health measured in real games | section=core | frozen=no
"""Enemy armor, magic resist, health and bonus health MEASURED in real games.

One home for every "typical enemy" stat line RC plans against. Source: the local
match cache (BACKLOG S144-R-191 and S144-R-192): 3097 Rift
timelines, patches 15.2 to 16.14 and 94 percent from 16.13 and 16.14, and 27 Arena
timelines. Per minute, the average over the living enemies, grouped by their
average level, averaged per game and then over games. Bonus health is maximum
health minus the champion's base health at that level. No ARAM timeline is in that
cache; the ARAM classes are rebuilt from inventories instead (S144-R-176, see
``ARAM_CLASSES_AT_11``).

Every line is ``(armor, mr, max_hp, bonus_hp)``. A row the timelines do not hold is
marked NOT MEASURED with where it comes from; a level between two rows is
interpolated on a straight line by :func:`at_level`.

Pure leaf module: no import from ``agents`` (``core.ds_burst_target`` reads it on
the caller's side of the Daemon Slayer HTTP boundary).
"""
from __future__ import annotations

StatLine = tuple[float, float, float, float]

# All enemies of a team, by their average level. More than 2100 games at each
# level up to 15, 529 at 18.
RIFT_BY_LEVEL: dict[int, StatLine] = {
    1: (30.0, 31.0, 708.0, 93.0),
    6: (51.0, 39.0, 1241.0, 208.0),
    9: (69.0, 47.0, 1688.0, 363.0),
    11: (84.0, 54.0, 2017.0, 479.0),
    14: (112.0, 65.0, 2517.0, 633.0),
    16: (133.0, 74.0, 2851.0, 722.0),
    18: (155.0, 84.0, 3245.0, 866.0),
}

# All living players of the other Arena teams. 19 to 27 games.
ARENA_BY_LEVEL: dict[int, StatLine] = {
    # NOT MEASURED: the Rift line at level 1, where nobody has a finished item in
    # either mode. The Arena timelines start at level 5.
    1: RIFT_BY_LEVEL[1],
    5: (59.0, 54.0, 1448.0, 513.0),
    9: (90.0, 72.0, 2359.0, 1041.0),
    11: (104.0, 80.0, 2771.0, 1243.0),
    14: (133.0, 97.0, 3733.0, 1856.0),
    16: (160.0, 113.0, 4556.0, 2432.0),
    18: (195.0, 139.0, 5549.0, 3196.0),
}

# Enemy marksmen on the Rift, the target of a burst carry.
RIFT_MARKSMAN_BY_LEVEL: dict[int, StatLine] = {
    # NOT MEASURED: base stats at level 1 of the 19 backline champions in
    # core.ds_burst_target, no items.
    1: (23.7, 29.8, 604.5, 0.0),
    9: (59.0, 40.0, 1500.0, 199.0),
    11: (70.0, 44.0, 1751.0, 241.0),
    14: (88.0, 51.0, 2169.0, 314.0),
    16: (105.0, 58.0, 2461.0, 355.0),
    # NOT MEASURED: the line from level 14 to 16, continued.
    18: (122.0, 65.0, 2753.0, 396.0),
}

# The enemy team in the minute a player reaches level 11, by enemy class. The class
# names are core.build_order_precompute.COMP_ARCHETYPES: all enemies, tanks and
# bruisers, marksmen / assassins / mages, mages.
RIFT_CLASSES_AT_11: dict[str, StatLine] = {
    "mixed": (81.0, 53.0, 1948.0, 450.0),
    "frontline_heavy": (101.0, 63.0, 2170.0, 628.0),
    "burst_heavy": (68.0, 46.0, 1818.0, 314.0),
    "poke": (69.0, 46.0, 1941.0, 409.0),
}
ARENA_CLASSES_AT_11: dict[str, StatLine] = {
    "mixed": (102.0, 78.0, 2722.0, 1198.0),
    "frontline_heavy": (126.0, 99.0, 3037.0, 1476.0),
    "burst_heavy": (88.0, 65.0, 2547.0, 1026.0),
    "poke": (87.0, 65.0, 2711.0, 1192.0),
}
# All enemies in the minute a player reaches level 14.
RIFT_ALL_AT_14: StatLine = (101.0, 61.0, 2329.0, 575.0)

# The ARAM enemy team when a player reaches level 11 (S144-R-176). The history
# database has no ARAM stat frames, but it has every purchase, sale and level up of
# 2034 ARAM and 647 Rift games. Base stats at the enemy's level plus the items in the
# bag give an ARAM line and a Rift line that both miss runes and stacks alike, so
# their difference (frontline: 6 less armor, 5 more magic resist, 182 more health) is
# added to the measured Rift line above. The estimate before it had a frontline with
# 3200 health, which made a current-health on-hit the best item for a mage assassin.
ARAM_CLASSES_AT_11: dict[str, StatLine] = {
    "mixed": (77.0, 54.0, 2003.0, 491.0),
    "frontline_heavy": (95.0, 68.0, 2352.0, 840.0),
    "burst_heavy": (67.0, 46.0, 1785.0, 279.0),
    "poke": (67.0, 46.0, 1856.0, 362.0),
}
# NOT MEASURED: the ARAM estimates of the flat build-order table (level 11; the
# rebuilt "mixed" line above agrees) and of the level 14 loadout regen. Bonus health
# is the maximum minus the roster's average base health at that level, 1529.3 and 1874.3 on patch 16.24.1 (S144-R-190).
ARAM_FLAT_AT_11: StatLine = (80.0, 60.0, 2000.0, 470.7)
ARAM_FLAT_AT_14: StatLine = (80.0, 60.0, 2000.0, 125.7)


def at_level(table: dict[int, StatLine], level: float) -> StatLine:
    """Return ``table``'s line at ``level``, on a straight line between two rows."""
    # A level outside the table takes the nearest row.
    levels = sorted(table)
    level = min(max(level, levels[0]), levels[-1])
    low = max(lv for lv in levels if lv <= level)
    high = min(lv for lv in levels if lv >= level)
    if low == high:
        return table[low]
    share = (level - low) / (high - low)
    a, b = table[low], table[high]
    return (
        a[0] + (b[0] - a[0]) * share,
        a[1] + (b[1] - a[1]) * share,
        a[2] + (b[2] - a[2]) * share,
        a[3] + (b[3] - a[3]) * share,
    )
