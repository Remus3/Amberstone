"""Squishy-carry target profile for the burst-carry ranking scenario.

Pure leaf module - ZERO engine imports so it can be imported from
``core.daemon_slayer_client`` (the :8860 HTTP boundary) WITHOUT importing the
``agents.daemon_slayer`` engine package in-process. That import is structurally
forbidden by the split-brain guard (tests/test_ds_preview_e2e_p1l21.py
TestNoEngineSplitBrain): the client must reach the engine only over HTTP, never
run a second in-process copy at a possibly-different ENGINE_VERSION. The profile
is a caller-side POLICY value (the assumed defenses of the enemy carry a burst
ADC deletes), not engine math, so it lives here in ``core`` next to its only
consumer, the carry branch of ``rank_for_primary_archetype``. It is the exact
sibling of ``core.ds_champion_fight_length`` (the per-champion fight_length
allow-map) and ``core.ds_archetype_hp_pct`` (the archetype current-HP default) -
both carry-branch caller-side policy values.

WHY a squishy-carry target (lever L4)
-------------------------------------
The DS carry ranking is computed against a TARGET stat line. The default target
is ``coach_integration.enemy_stats.compute_enemy_stats`` - a per-mode, level-aware
TEAM AVERAGE (at SR L16: armor 133 / max_hp 2851). That average is pulled UP by
the enemy tank + bruiser, so it over-rewards front-loaded current-HP on-hit
(Blade of the Ruined King) and under-rewards crit / lethality-execute (Infinity
Edge / The Collector / Yun Tal) - the exact core a crit ADC uses to DELETE the
enemy CARRY. The operator does not auto-attack the tank down; the operator bursts
the squishy backline carry. So for the burst carries (the champions in
``core.ds_champion_fight_length``'s allow-map, where ``fight_length`` is engaged)
the ranking target should be that squishy carry, not the team average.

This is applied ONLY at the shared carry chokepoint and ONLY when the champion's
``fight_length`` is engaged (a mapped burst carry), so it auto-scopes to the
allow-map: a non-mapped champion (Vayne / Ashe / a clean scorer) keeps the
caller's target UNCHANGED (byte-identical). It covers BOTH the live per-tick
coach path and the offline build-order / loadout backfill (they share
``rank_for_primary_archetype``). Metric / stat-line only - no win-rate, no
blacklist, no name-gate beyond the existing fight_length allow-map.

THE TARGET (S144-R-191)
-----------------------
The enemy marksman measured in real Rift games
(``core.measured_enemy_stats.RIFT_MARKSMAN_BY_LEVEL``), on a straight line between
the measured levels:

    level:   armor    mr     hp    bonus hp
    L9         59     40   1500    199
    L11        70     44   1751    241
    L14        88     51   2169    314
    L16       105     58   2461    355

Below level 9 the line runs from the mean level 1 base stats, no items, of 19 enemy
backline champions a crit ADC deletes (DDragon 16.13.1; ADCs: Caitlyn, Jinx, Ashe,
Kai'Sa, Ezreal, Jhin, Zeri, Xayah, Aphelios, Lucian; mages: Lux, Syndra, Ziggs,
Xerath, Vex, Orianna, Zoe, Veigar, Brand). Above level 16 it continues the last
step. Both ends are NOT MEASURED.

Until S144-R-191 this was an L16 anchor of 70 armor / 50 mr / 2050 health, scaled
by level: a carry without an item. The low armor was a choice (what a carry has
in the L12-13 window in which it gets bursted), but the scaling delivered 53.6 and
57.5 there, where real marksmen have about 76 and 82. That undervalued armor
penetration. Bonus health was maximum health minus a flat 600, i.e. mostly level
growth (S144-R-190), which overvalued Giant Slayer.

Level contract: ``int(level)`` then clamp to [1, 18] - a fractional level
TRUNCATES exactly as the caller's ``rank_for`` request body does
(``"level": int(level)``), so the swapped target and the request describe the
same level; a level ``int()`` cannot coerce (None, NaN, inf, junk text) raises
the exception class ``int()`` raises - the class ``rank_for``'s own
``int(level)`` would raise, surfaced here first because the carry branch calls
this before ``rank_for`` - never a silent default target.

``mode`` is accepted for parity with the chokepoint (and future per-mode
calibration) but is currently unused: a squishy carry is squishy in every mode,
and the live validation is SR. ARAM / Arena / Brawl receive the same SR-derived
squishy profile until a mode-specific set is calibrated.
"""
from __future__ import annotations

from core.measured_enemy_stats import RIFT_MARKSMAN_BY_LEVEL, at_level

# Champion level range (DDragon clamp).
_MIN_LEVEL, _MAX_LEVEL = 1, 18


def squishy_carry_target(mode: str, level: int) -> dict:
    """Return the squishy-carry ranking target for a burst carry.

    Keys mirror the DS ``rank_for`` / ``rank_for_primary_archetype`` target
    kwargs: ``target_armor`` / ``target_mr`` / ``target_max_hp`` /
    ``target_bonus_hp``. The values are the measured enemy marksman at ``level``
    (see the module docstring). ``mode`` is accepted for parity but currently
    unused. This is a caller-side stat-line policy - no win-rate, no engine
    import.
    """
    _ = mode  # reserved for a per-mode marksman; see the module docstring
    lvl = max(_MIN_LEVEL, min(_MAX_LEVEL, int(level)))
    armor, mr, max_hp, bonus_hp = at_level(RIFT_MARKSMAN_BY_LEVEL, lvl)
    return {
        "target_armor": round(armor, 1),
        "target_mr": round(mr, 1),
        "target_max_hp": round(max_hp, 1),
        "target_bonus_hp": round(bonus_hp, 1),
    }
