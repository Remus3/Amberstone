"""Phase 4 - per-item conditional effects (thin slice + first expansion).

DDragon item ``stats`` blocks only carry the flat/percent stat lines
(AD, AS, crit, hp, ...). The DPS-relevant text - IE's crit-damage bump,
Kraken's every-3rd-attack proc, Stormrazor's Energized, Trinity Force's
Spellblade - lives in the description prose with the numbers stripped.
Those numbers are pinned as Python constants in ``_effects_data.py``
(``ITEM_EFFECTS``, re-exported here); this module holds the logic that
folds them so ``dps.py`` can layer them onto the rotation math.

Schema layers
~~~~~~~~~~~~~

* ``crit_damage_bonus`` - flat add to ``DEFAULT_CRIT_BONUS`` (IE).
* ``periodic`` - single ``PeriodicProc`` per item (every-N-attacks or
  every-N-seconds). ``bonus_damage`` is either a constant float OR a
  callable ``(CallContext) -> float`` for stat-scaling procs (TriForce
  spellblade off ``base_ad``, Wit's End off ``level``, etc.).
* ``armor_pen_pct`` / ``armor_pen_flat`` - physical penetration applied
  multiplicatively / additively after armor reduction.
* ``armor_reduction_pct`` - Black-Cleaver-style reduction applied BEFORE
  pen. Modeled at sustained-DPS values (full stacks); burst rotations
  see less.
* ``defensive_only`` - documents items whose effect is non-DPS (lifeline
  shields, executes, Grievous Wounds, anti-shield). Lives here so the
  schema is exercised end-to-end and "did we forget item X?" becomes a
  one-grep check.

The table was seeded at an early 16.x patch and rows re-verified since
carry their own source patch in a comment; no single patch covers the
whole table, so none is recited here. Values are honest patch-pinned
approximations; promote to callables when the first item demands it
(Phase 4 expansion 2026-05-03 promoted the schema for TriForce, Wit's
End, Runaan's, Voltaic, Sundered Sky, Guinsoo's). When the snapshot
bumps, the extractor manifest will diverge from the constant table
and a patch-notes diff re-pins the values.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Callable, Iterable, Union

from ._effects_data import ITEM_EFFECTS
from ._melee_ranged import attackrange_is_ranged
from ._item_variants import item_variant
from ._effects_types import (
    CallContext,
    DamageFn,
    ItemEffect,
    MAGICAL,
    PHYSICAL,
    PeriodicProc,
    TRUE,
    _DAMAGE_TYPES,
)

_LOG = logging.getLogger(__name__)

# RM-186 sentinel: a group member whose ``bonus_damage`` callable RAISED.
# Distinct from ``None`` ("this member exposes no comparable magnitude"),
# because a raise disqualifies the whole GROUP (we cannot know whether the
# broken member was the strongest), while a plain None only disqualifies that
# one member. Module-level singleton so identity comparison is cheap + exact.
_MAGNITUDE_ERROR = object()


def _comparable_periodic_magnitude(
    eff: ItemEffect, caster_ctx: CallContext
) -> "float | None | object":
    """Per-second RAW pre-mitigation periodic magnitude of one effect (RM-186).

    Sums ``proc.resolve_damage(caster_ctx) / proc.every_n_seconds`` over the
    effect's ``periodics``. Procs keyed on ``every_n_attacks`` are SKIPPED -
    their rate depends on the wielder's attack speed and rotation, which this
    function does not have, so they are not per-second comparable against a
    timer proc. An effect whose procs are all attack-keyed therefore exposes no
    comparable magnitude.

    Returns
    -------
    float
        The summed per-second magnitude (>= one usable timer proc).
    None
        No usable timer proc on this effect (no periodics at all, or
        attack-keyed only).
    ``_MAGNITUDE_ERROR``
        A ``bonus_damage`` callable raised. The exception is logged, never
        propagated, and never swallowed silently.

    RAW magnitude means PRE-mitigation and damage-type-blind: a TRUE-damage
    proc worth 20/s loses to a MAGICAL proc worth 40/s even though true damage
    is strictly better after resists. Folding resists in here would need a
    TARGET, which this call site does not have (and the s232 conditional
    target-state arc is operator-CLOSED). Pinned by
    ``test_unique_passive_strongest_wins.test_damage_type_is_not_a_tiebreak``.

    """
    total = 0.0
    usable = False
    for proc in eff.periodics:
        if proc.every_n_seconds <= 0:
            # every_n_attacks proc - no attack-rate signal here.
            continue
        try:
            value = proc.resolve_damage(caster_ctx)
        except Exception:
            _LOG.warning(
                "RM-186: item %s (%s) proc %r bonus_damage raised while ranking "
                "unique_passive_key=%r - falling back to first-seen-wins for "
                "that group",
                eff.item_id,
                eff.name,
                proc.name,
                eff.unique_passive_key,
                exc_info=True,
            )
            return _MAGNITUDE_ERROR
        total += value / proc.every_n_seconds
        usable = True
    return total if usable else None


def _strongest_index(
    ordered: list[ItemEffect], idxs: list[int], caster_ctx: CallContext
) -> int:
    """Index (into ``ordered``) of the strongest member of one unique-passive
    group at ``caster_ctx``; ties and unresolvable groups keep first-seen.

    ``idxs`` is already in first-seen order, so ``idxs[0]`` IS the first-seen
    fallback and a strict ``>`` comparison keeps the earliest member on a tie.
    """
    magnitudes = [_comparable_periodic_magnitude(ordered[i], caster_ctx) for i in idxs]
    if any(m is _MAGNITUDE_ERROR for m in magnitudes):
        return idxs[0]
    best_idx = None
    best_mag = 0.0
    for i, mag in zip(idxs, magnitudes):
        if mag is None:
            continue
        if best_idx is None or mag > best_mag:
            best_idx = i
            best_mag = mag
    return idxs[0] if best_idx is None else best_idx


def dedupe_context(
    stats: dict[str, float],
    base_stats: dict[str, float] | None,
    level: int,
    *,
    target_armor: float = 0.0,
    target_mr: float = 0.0,
    target_max_hp: float = 0.0,
    target_bonus_hp: float = 0.0,
    target_current_hp_pct: float = 1.0,
) -> CallContext:
    """Build the ``caster_ctx`` for ``collect_effects`` from DEDUPE-INDEPENDENT
    quantities only (RM-187, ENGINE 1.277.0).

    RM-187 flipped the RM-186 strongest-at-context dedup ON at every engine
    call site, which exposed a circularity: ``ehp.py`` has its ``CallContext``
    before it collects, but ``dps.py`` / ``ability_dps.py`` / ``ability_hps.py``
    / ``burst.py`` collect FIRST and then derive parts of their context FROM the
    collected effects. Feeding that context back into the dedup would be
    circular.

    The circularity is cut, not worked around: item STAT BLOCKS are aggregated
    by ``stats.aggregate_item_stats``, which lives OUTSIDE ``collect_effects``
    and is explicitly unaffected by the dedup (see ``collect_effects`` above -
    the dropped duplicate still contributes its whole stat block). So the
    resolved ``stats`` dict, the champion ``base_stats``, the level and the
    caller-supplied target assumptions are all knowable BEFORE collection and
    cannot move when the dedup changes its mind. This function uses those and
    nothing else, which makes the dedup context order-independent BY
    CONSTRUCTION rather than by a second pass.

    DOCUMENTED EXCLUSIONS - fields whose engine value is derived from the very
    effect list being deduped, and which are therefore NOT reconstructed here:

    * ``ap`` carries the RAW stat-block AP. EXCLUDED: ``total_bonus_ap_from_hp``
      (Riftmaker's Void Infusion), ``total_stacked_ap`` (Mejai's Glory),
      ``total_ap_amp_multiplier`` (Rabadon's), ``total_caster_hp_scaled_ap_amp``
      (Demonic Embrace) and the R145 rune adaptive AP grant. MEASURED
      CONSEQUENCE: the spellblade family is AP-sensitive - Lich Bane and Dusk
      and Dawn overtake Sheen as AP rises - so a very high-AP build can rank its
      spellblade at pre-amp AP. Accepted deliberately: no ap-amp / ap-from-hp /
      stacked-ap carrier holds a ``unique_passive_key`` today (guarded by
      ``ExclusionGuardTests``), so the excluded terms are additive-on-top rather
      than contested, and reconstructing them would require collecting first.
    * ``crit_chance`` carries the RAW stat-block crit. EXCLUDED:
      ``total_crit_chance_bonus`` (Yun Tal Wildarrows flat, Atma's Reckoning
      HP-scaled). Only Essence Reaver reads it, and it never wins its group at
      any crit value in the current registry.
    * ``bonus_ad`` is ``stats["ad"] - base_ad``. EXCLUDED: the DSV2 takedown
      (Hubris), R111 missing-HP (Overlord's Bloodmail) and R145 rune adaptive
      AD folds - all three are DEFAULT-OFF seams computed from the collected
      effect list.
    * ``caster_lethality`` is EXCLUDED ENTIRELY (left at 0.0). Its engine value
      is ``sum(e.lethality for e in item_effects)``, a sum over the DEDUPED
      list, and two lethality carriers DO hold a ``unique_passive_key``
      (Profane Hydra / hydra_cleave, Hellfire Hatchet / hellfire_char), so it is
      genuinely circular. No contested family member reads it.
    * ``target_armor`` / ``target_mr`` carry the caller's RAW values. EXCLUDED:
      ``effective_target_armor`` / ``effective_target_mr``, which fold
      ``armor_pen_pct`` + ``magic_pen_pct`` - carried by the ``last_whisper``
      and ``void_pen`` families themselves, so maximally circular. No periodic
      proc reads either field: the comparison is RAW PRE-MITIGATION by design
      (see ``_comparable_periodic_magnitude``).
    * ``targets_in_rotation`` is pinned at 1.0 (single target). Not
      dedupe-dependent, but not known until the per-rotation loop, which runs
      well after collection. Safe because it is an EXACTLY uniform multiplier
      across every ``immolate`` member, so it cannot move the argmax - pinned by
      ``ImmolateTargetsUniformityTests``.
    * ``ult_casts_per_sec`` stays at its default. It is not dedupe-dependent,
      and no contested family member reads it.

    ``is_melee`` (from the champion's ``attackrange``) is carried since S144-R-176.
    ``collect_effects`` reads it and ``mode``, which the caller sets on the result,
    to resolve ``item_variant``.

    The exclusion list is not left to this docstring: ``ExclusionGuardTests``
    walks the live registry, computes which ``CallContext`` fields each
    contested family's timer procs actually respond to, and fails if any of them
    reads a field this function does not carry.
    """
    base = base_stats or {}
    base_ad = float(base.get("ad", 0.0))
    total_ad = float(stats.get("ad", 0.0))
    caster_max_hp = float(stats.get("hp", 0.0))
    return CallContext(
        base_ad=base_ad,
        bonus_ad=max(0.0, total_ad - base_ad),
        level=level,
        target_armor=target_armor,
        target_mr=target_mr,
        ap=float(stats.get("ap", 0.0)),
        target_max_hp=target_max_hp,
        caster_max_hp=caster_max_hp,
        caster_bonus_hp=max(0.0, caster_max_hp - float(base.get("hp", 0.0))),
        crit_chance=float(stats.get("crit", 0.0)),
        target_bonus_hp=target_bonus_hp,
        caster_max_mp=float(stats.get("mp", 0.0)),
        caster_bonus_armor=max(
            0.0, float(stats.get("armor", 0.0)) - float(base.get("armor", 0.0))
        ),
        target_current_hp_pct=target_current_hp_pct,
        is_melee=not attackrange_is_ranged(base.get("attackrange", 0.0)),
    )


def effect_of(item: str | int | ItemEffect) -> ItemEffect | None:
    """Return the table row of an item id; a row that is already resolved passes through."""
    return item if isinstance(item, ItemEffect) else ITEM_EFFECTS.get(str(item))


def _owner_variant(eff: ItemEffect, caster_ctx: CallContext | None) -> ItemEffect:
    """Return ``eff`` for the mode, attack range and level of the context (S144-R-176)."""
    # A context without a mode is not an engine call; it keeps the table row, because
    # its ``is_melee`` is only the default.
    if caster_ctx is None or not caster_ctx.mode:
        return eff
    return item_variant(
        eff, caster_ctx.mode, is_melee=caster_ctx.is_melee, level=caster_ctx.level,
    )


def collect_effects(
    item_ids: Iterable[str | int | ItemEffect],
    caster_ctx: CallContext | None = None,
) -> list[ItemEffect]:
    """Return the ItemEffect entries that match the build's items, in order.

    Items without an entry in ``ITEM_EFFECTS`` are silently skipped - they
    contribute their stat-block to the engine via ``stats.aggregate_item_stats``
    but no conditional layer applies. Duplicate item IDs (e.g. two IEs)
    are kept so the engine's existing item-stack semantics carry through;
    the engine does not enforce per-item uniqueness.

    Phase 4 batch 10 (2026-05-04): items that share a non-empty
    ``unique_passive_key`` are de-duplicated first-seen-wins. The duplicate
    item still contributes its stat block via ``aggregate_item_stats``
    (which lives outside this function), so the AD/HP/etc. from the
    duplicate item is unaffected - only the proc / armor-pen effects
    are dropped. Default ``unique_passive_key=""`` skips dedup so every
    pre-batch-10 entry passes through unchanged.

    RM-186 (ENGINE 1.276.0) - ``caster_ctx``, a DEFAULT-OFF seam that makes the
    dedup ORDER-INDEPENDENT. First-seen-wins is only correct when the group's
    members are a component and its upgrade (Bami's Cinder -> Sunfire Aegis);
    it is WRONG when two FULL items legally co-owned share a key, because slot
    order alone then decides the score:

        collect_effects(['6664','3068']) -> ['6664']   # Immolate 15 + 1% kept
        collect_effects(['3068','6664']) -> ['3068']   # Immolate 20 + 1% kept

    Both are Immolate items and both are buyable together, so the same build
    scored two different numbers depending on how the caller happened to order
    the list. Operator decision (2026-08-08): model STRONGEST-AT-CONTEXT WINS.

    * ``caster_ctx is None`` (the default, and every call site in the engine
      today) - BYTE-IDENTICAL to the pre-RM-186 first-seen-wins behaviour.
    * ``caster_ctx`` supplied - each ``unique_passive_key`` group resolves to
      the member with the largest comparable per-second magnitude at that
      context (see ``_comparable_periodic_magnitude``). TIES keep first-seen so
      the result stays deterministic; a group where NO member exposes a usable
      magnitude (no periodics, or attack-keyed procs only) falls back to
      first-seen unchanged; a group where a ``bonus_damage`` callable RAISES
      falls back to first-seen and logs a warning.

    The winner is emitted at the position the group FIRST claimed, not at its
    own slot, so the whole returned list - not merely its membership - is
    invariant under re-ordering the input.

    Comparison is on RAW PRE-MITIGATION magnitude and deliberately does NOT use
    damage type as a tiebreak: a TRUE-damage proc does not beat a
    larger-magnitude MAGICAL one. Mitigation needs a TARGET, which this call
    site does not carry, and inventing one here would re-open the
    operator-CLOSED s232 conditional-target-state arc. The consumers that DO
    know the target (``dps._periodic_proc_dps`` and friends) apply resists,
    mode multiplier and amps downstream on whichever effect this returns.
    """
    ordered: list[ItemEffect] = []
    for iid in item_ids:
        eff = effect_of(iid)
        if eff is None:
            continue
        ordered.append(_owner_variant(eff, caster_ctx))

    if caster_ctx is None:
        out: list[ItemEffect] = []
        seen_keys: set[str] = set()
        for eff in ordered:
            if eff.unique_passive_key:
                if eff.unique_passive_key in seen_keys:
                    continue
                seen_keys.add(eff.unique_passive_key)
            out.append(eff)
        return out

    groups: dict[str, list[int]] = {}
    for idx, eff in enumerate(ordered):
        if eff.unique_passive_key:
            groups.setdefault(eff.unique_passive_key, []).append(idx)
    winners = {
        key: _strongest_index(ordered, idxs, caster_ctx)
        for key, idxs in groups.items()
    }
    out = []
    emitted: set[str] = set()
    for eff in ordered:
        key = eff.unique_passive_key
        if not key:
            out.append(eff)
            continue
        if key in emitted:
            continue
        emitted.add(key)
        out.append(ordered[winners[key]])
    return out


def total_crit_damage_bonus(effects: Iterable[ItemEffect]) -> float:
    """Sum ``crit_damage_bonus`` across the build's effects."""
    return sum(e.crit_damage_bonus for e in effects)


def total_bonus_ap_from_hp(effects: Iterable[ItemEffect], caster_bonus_hp: float) -> float:
    """Cross-derived AP from caster bonus HP (Phase 4 batch 15).

    Sums ``ap_per_bonus_hp_pct * caster_bonus_hp`` across the build.
    Riftmaker's Void Infusion (2% bonus HP -> AP) is the first user;
    additive across multiple cross-derivation items if any land later
    (sums commute, no buff-system multiplicative subtlety here - each
    item's contribution is its own independent stat add).

    Returns 0.0 when no item carries the field - pre-batch-15 callers
    pass through unchanged. Negative ``caster_bonus_hp`` (defensive
    paranoia: shouldn't happen - engine floors at zero) is clamped at
    the call site, not here.
    """
    if caster_bonus_hp <= 0:
        return 0.0
    return sum(e.ap_per_bonus_hp_pct * caster_bonus_hp for e in effects)


def total_crit_chance_bonus(
    effects: Iterable[ItemEffect],
    caster_bonus_hp: float,
) -> float:
    """Sum item-effect-contributed crit chance (Phase 4 batch 26).

    Two flavors compose additively, returning a single fraction (0.0-N)
    intended to be added to the build's ``stats["crit"]`` and clamped at
    1.0 by the caller (compute_dps). The clamp lives at the call site so
    intermediate sums are exposed faithfully - a build with 60% Yun Tal
    flat + 50% Atma scaled would *want* 1.10 here so the caller can
    decide what to do with it (currently: cap at 100% - League's ceiling).

    - ``crit_chance_bonus_flat`` contributes unconditionally.
    - HP-scaled contributes only when both ``crit_chance_bonus_max_pct``
      AND ``crit_chance_bonus_per_bonus_hp_cap`` are positive AND
      ``caster_bonus_hp`` is positive. Otherwise the linear ramp would
      either divide by zero or contribute negative values - defensive.
      Atma's Reckoning is the canonical example: max=0.30, cap=3000 ->
      ramp = min(1.0, caster_bonus_hp / 3000) -> 0.0 at 0 bonus HP, 0.15
      at 1500, 0.30 at 3000+, capped past the threshold.

    Returns 0.0 when no item carries either field (pre-batch-26 builds
    pass through unchanged). Same return-zero-on-no-contribution shape
    as ``total_bonus_ap_from_hp``.
    """
    total = 0.0
    for e in effects:
        total += e.crit_chance_bonus_flat
        max_pct = e.crit_chance_bonus_max_pct
        cap = e.crit_chance_bonus_per_bonus_hp_cap
        if max_pct > 0 and cap > 0 and caster_bonus_hp > 0:
            ramp = min(1.0, caster_bonus_hp / cap)
            total += max_pct * ramp
    return total


def total_damage_amp_multiplier(effects: Iterable[ItemEffect]) -> float:
    """Multiplicative damage-amp factor across the build (Phase 4 batch 14).

    League stacks combat-state damage amplifiers via the buff system -
    Riftmaker's 8% x Conqueror's 8% = 1.08 * 1.08 = 1.1664x, not 1.16x.
    Returns 1.0 when no item carries an amp (pre-batch-14 baseline) so
    every existing rotation calculation passes through unchanged.

    The 1.0 floor matters even when items are present - only items with
    a non-zero ``damage_amp_pct`` contribute. Stat-only / pen-only /
    proc-only items skip the multiplication entirely.
    """
    factor = 1.0
    for e in effects:
        if e.damage_amp_pct:
            factor *= (1.0 + e.damage_amp_pct)
    return factor


def total_ap_amp_multiplier(effects: Iterable[ItemEffect]) -> float:
    """Multiplicative AP amplifier across the build (Phase 4 batch 32).

    Rabadon's Deathcap "Magical Opus" multiplies total AP by 1.30.
    Applied at DPS time: ``compute_dps`` multiplies the effective AP used
    by proc scaling and pen formulas by this factor before building
    ``CallContext``. Raw stat block is unchanged - same separation as
    ``ap_per_bonus_hp_pct`` (batch 15).

    Returns 1.0 when no item carries the field (pre-batch-32 builds pass
    through unchanged). Stacks multiplicatively per League's buff-system
    semantics - current patch has only Rabadon's, so the product is
    either 1.0 or 1.30.
    """
    factor = 1.0
    for e in effects:
        if e.ap_amp_pct:
            factor *= (1.0 + e.ap_amp_pct)
    return factor


def total_magic_amp_multiplier(effects: Iterable[ItemEffect]) -> float:
    """Magic-only damage multiplier from target-debuff auras (Phase 4 batch 34).

    Abyssal Mask's "Unmake" causes nearby enemies to take 12% more magic
    damage from ALL sources. Modeled as a caster-side multiplier on
    magic-type proc DPS only - does NOT amplify physical auto-attack
    damage (unlike the general ``damage_amp_pct`` path). Applied inside
    ``_periodic_proc_dps`` per-proc when ``damage_type != PHYSICAL``.

    Returns 1.0 when no item carries the field. Stacks multiplicatively
    per League's buff-system semantics.
    """
    factor = 1.0
    for e in effects:
        if e.magic_amp_pct:
            factor *= (1.0 + e.magic_amp_pct)
    return factor


def total_target_bonus_hp_amp_multiplier(
    effects: Iterable[ItemEffect],
    target_bonus_hp: float,
) -> float:
    """Target-conditional multiplicative amp factor (Phase 4 batch 19).

    Each item with a non-zero ``target_bonus_hp_amp_max_pct`` contributes
    ``min(max_pct, max_pct * target_bonus_hp / cap)``: a linear ramp from
    0 to ``max_pct`` that caps once the target's bonus HP reaches
    ``cap``. LDR Giant Slayer is the canonical example - 0% at 0 bonus
    HP, 7.5% at 750, 15% at 1500, 15% past 1500.

    Stacks multiplicatively with ``total_damage_amp_multiplier`` per
    League's buff-system semantics (batch 14 doctrine). Returns 1.0
    when ``target_bonus_hp <= 0`` OR when no item carries the field -
    pre-batch-19 callers (no target_bonus_hp signal) and pre-batch-19
    builds (no Giant Slayer) both pass through unchanged.

    ``cap <= 0`` is treated as "no scaling defined" and contributes 0
    (defensive guard against partial item entries).
    """
    if target_bonus_hp <= 0:
        return 1.0
    factor = 1.0
    for e in effects:
        max_pct = e.target_bonus_hp_amp_max_pct
        cap = e.target_bonus_hp_amp_cap
        if max_pct <= 0 or cap <= 0:
            continue
        ramp = min(1.0, target_bonus_hp / cap)
        factor *= (1.0 + max_pct * ramp)
    return factor


def total_giant_slayer_multiplier(
    effects: Iterable[ItemEffect],
    target_max_hp: float,
    caster_max_hp: float,
) -> float:
    """Giant Slayer target HP advantage damage amp (Phase 4 batch 38).

    Perplexity's Giant Slayer deals 0-15% increased damage based on how
    much more max HP the target has vs the caster (0.6% per 100 HP diff,
    capped at 15%). Keyed off MAX HP difference - distinct from LDR's
    ``target_bonus_hp_amp`` which is keyed off target BONUS HP only.

    Returns 1.0 when the caster out-HPs the target OR when no item
    carries the schema. Stacks multiplicatively per League's buff-system
    semantics (batch 14 doctrine).
    """
    hp_diff = max(0.0, target_max_hp - caster_max_hp)
    if hp_diff == 0.0:
        return 1.0
    factor = 1.0
    for e in effects:
        if e.giant_slayer_pct_per_100hp:
            amp = min(e.giant_slayer_max_pct, hp_diff / 100.0 * e.giant_slayer_pct_per_100hp)
            factor *= (1.0 + amp)
    return factor


# Share of maximum health the caster is taken to miss when a scorer is asked for
# the low-health state (``assume_caster_lowhp``). There is no live health feed here;
# 0.35 is half of the 70% where Overlord's Bloodmail stops growing (R111).
ASSUMED_CASTER_MISSING_HP = 0.35


def total_caster_hp_scaled_ap_amp(
    effects: Iterable[ItemEffect],
    caster_max_hp: float,
    *,
    assume_caster_lowhp: bool = False,
) -> float:
    """Multiplicative AP amplifier that grows with the caster's MISSING health.

    Demonic Embrace (444637 Arena) Sinister Pact: +1.5% AP per 100 missing HP,
    capped at 45% (S144-R-178; it was read as maximum HP). It multiplies with
    Rabadon's ap_amp_pct. A caster at full health gets nothing, so the answer is
    1.0 unless ``assume_caster_lowhp`` is set, and then the caster is taken to
    miss ``ASSUMED_CASTER_MISSING_HP`` of ``caster_max_hp``. ``cap <= 0`` items
    are skipped.
    """
    if not assume_caster_lowhp or caster_max_hp <= 0:
        return 1.0
    missing_hp = ASSUMED_CASTER_MISSING_HP * caster_max_hp
    factor = 1.0
    for e in effects:
        rate = e.ap_amp_pct_per_100_missing_hp
        cap = e.ap_amp_pct_per_100_missing_hp_cap
        if rate <= 0 or cap <= 0:
            continue
        amp = min(cap, missing_hp / 100.0 * rate)
        factor *= (1.0 + amp)
    return factor


def total_stacked_ap(effects: Iterable[ItemEffect]) -> float:
    """Sum kill-stacking AP not captured in DDragon item stat blocks (batch 54).

    Mejai's Soulstealer Glory grants 5 AP per stack (max 25 = 125 AP).
    Engine pins at full stacks - same sustained-peak convention as Black
    Cleaver's full-stack armor reduction. Returns 0.0 when no item carries
    the field - pre-batch-54 builds pass through unchanged.
    """
    return sum(e.bonus_ap_stacked for e in effects)


def total_conditional_as(effects: Iterable[ItemEffect]) -> float:
    """Sum conditional bonus AS from uptime-weighted passives (batch 54).

    Yun Tal Wildarrows Flurry: 30% AS for 6s on-champion-attack (30s CD,
    attack-driven CD reduction). Sustained uptime ~ 27% at typical ADC AS
    with 25% crit -> effective contribution = 0.30 x 0.27 ~ 0.08 bonus AS.
    Added to stats_for_rotation["as"] in compute_dps so attack counts in
    each rotation reflect the conditional boost. Returns 0.0 when no item
    carries the field.
    """
    return sum(e.bonus_as_conditional for e in effects)


def total_takedown_bonus_ad(
    effects: Iterable[ItemEffect],
    assumed_stacks: float,
    caster_is_ranged: bool = False,
) -> float:
    """Sum on-takedown bonus AD across the build (DSV2, kill-state seam).

    Hubris Eminence grants ``base + per_stack * stacks`` bonus AD on a
    champion takedown. ``assumed_stacks`` is the consumer's kill-state
    assumption (``dps._ASSUMED_TAKEDOWN_STACKS`` = 1). RM-808 (a): the values
    come from the game's item data (CommunityDragon 16.21 items bin), which
    states a MELEE value per term plus a RANGED multiplier - SR 6697 melee
    15 + 3 per stack (18 AD at one stack), ranged x0.667 on both terms
    (12.006). ``caster_is_ranged`` picks the arm (default False = melee, the
    pre-RM-808 behavior for every caller that does not pass it). Returns 0.0
    when no item carries the field, so a build without Hubris contributes
    nothing even with the seam ON. Additive across items per the engine's
    stat-stacking convention (no current pair of takedown-AD items, but sums
    commute if one lands later).
    """
    if caster_is_ranged:
        return sum(
            e.takedown_bonus_ad_base * e.takedown_bonus_ad_ranged_base_mult
            + e.takedown_bonus_ad_per_stack
            * e.takedown_bonus_ad_ranged_per_stack_mult
            * assumed_stacks
            for e in effects
        )
    return sum(
        e.takedown_bonus_ad_base + e.takedown_bonus_ad_per_stack * assumed_stacks
        for e in effects
    )


def total_execute_max_hp_pct(effects: Iterable[ItemEffect]) -> float:
    """Sum the kill-state execute threshold across the build (DSV2 seam).

    The Collector's Death executes a champion left below 5% of their MAXIMUM
    health (Meraki 16.12.1). Returned as a fraction of target max HP; the burst
    scorer multiplies by ``target_max_hp`` for the finisher's true-damage worth.
    Returns 0.0 when no item carries the field. Summed additively (only one
    Collector exists today, so in practice this is 0.0 or 0.05).
    """
    return sum(e.execute_max_hp_pct for e in effects)


def total_takedown_eruption_damage(
    effects: Iterable[ItemEffect],
    caster_bonus_hp: float,
) -> float:
    """Sum the champion-takedown eruption magnitude across the build (R70).

    Hollow Radiance's Desolate erupts on a champion takedown within 3s of
    damaging them for 400% of Immolate's damage (Meraki 16.13.1: 15*4 = 60
    base + 1%*4 = 4% bonus health, magic, 500 units). Each contributing item
    adds ``takedown_eruption_base + takedown_eruption_bonus_hp_ratio *
    caster_bonus_hp`` PRE-mitigation magic damage; the burst consumer
    (compute_burst_damage) applies the MR factor + mode multiplier + magic
    amp on top (the same routing as the DSV6 magic-burst seam). Returns 0.0
    when no item carries the fields. Additive across items (only Hollow
    Radiance 6664/226664 carry them today; sums commute if another lands
    later).

    Read ONLY by the BURST scorer under ``assume_takedown=True`` (R59
    doctrine: a one-trigger payoff is not a sustained-DPS rate, so
    compute_dps does not credit it). No double-count with the Immolate
    PeriodicProc - that is the sustained aura tick, this is the separate
    on-takedown eruption. The 200% NON-champion eruption stays unmodeled.
    """
    return sum(
        e.takedown_eruption_base
        + e.takedown_eruption_bonus_hp_ratio * caster_bonus_hp
        for e in effects
        if (e.takedown_eruption_base or e.takedown_eruption_bonus_hp_ratio)
    )


def total_magic_burst_damage(
    effects: Iterable[ItemEffect],
    caster_ap: float,
) -> float:
    """Sum the on-cast magic burst-window magnitude across the build (DSV6 seam).

    Items like Luden's Echo (75 + 5% AP), Stormsurge Squall (125 + 10% AP), and
    Malignance Hatefog (180 + 15% AP) deal an on-cast magic proc the per-cast
    burst combo loop never credited. Each contributing item adds
    ``magic_burst_base + magic_burst_ap_ratio * caster_ap`` PRE-mitigation magic
    damage; the burst consumer (compute_burst_damage) applies the MR factor +
    mode multiplier + magic amp on top. Returns 0.0 when no item carries the
    field. Additive across items.

    Read ONLY by the BURST scorer. The same proc is modeled as a PeriodicProc
    for the sustained-DPS scorer (compute_dps values it at its periodic rate),
    so there is no double-count: this one-shot magnitude lives only in the burst
    window, the periodic rate only in compute_dps. compute_ability_dps (a single
    ability rotation) intentionally does NOT fold a one-shot magnitude into its
    per-second metric (see its assume_magic_burst docstring).
    """
    return sum(
        e.magic_burst_base + e.magic_burst_ap_ratio * caster_ap
        for e in effects
        if (e.magic_burst_base or e.magic_burst_ap_ratio)
    )


def total_physical_burst_damage(
    effects: Iterable[ItemEffect],
    caster_base_ad: float,
    caster_total_ad: float = 0.0,
) -> float:
    """Sum the item-active physical burst-window magnitude across the build (DSV8 seam).

    Two item-active shapes contribute (Meraki 16.13.1):

    - Goredrinker's Thirsting Slash (Arena 226630) deals "175% '''base''' AD
      physical damage" - the BASE-AD path
      (``physical_burst_base_ad_ratio * caster_base_ad``).
    - The four Tiamat-tree actives (Tiamat 3077 Crescent 75%, Ravenous 3074 /
      Profane 6698 / Stridebreaker 6631 + Arena mirrors 80%) deal plain
      "X% AD physical damage" = TOTAL AD - the TOTAL-AD path
      (``physical_burst_total_ad_ratio * caster_total_ad``), added R113.

    Each contributing item adds ``physical_burst_base +
    physical_burst_base_ad_ratio * caster_base_ad +
    physical_burst_total_ad_ratio * caster_total_ad`` PRE-mitigation physical
    damage; the burst consumer (compute_burst_damage) applies the armor factor
    + mode multiplier on top - NO amp layer, since the engine has no physical
    analogue of ``total_magic_amp_multiplier`` and the DSV6 item-proc block
    deliberately excludes build amps. Returns 0.0 when no item carries the
    fields. Additive across items.

    ``caster_total_ad`` defaults to 0.0 so 2-arg callers stay byte-identical:
    a Hydra item passes the widened guard but folds ratio * 0.0 = 0.0 for its
    total-AD term (crucial for the compute_ability_dps inert path, which calls
    this 2-arg). Goredrinker's base-AD term is unaffected by the new arg.

    Read ONLY by the BURST scorer under ``assume_physical_burst=True``. The
    actives have no PeriodicProc, so compute_dps sees nothing and there is no
    double-count; compute_ability_dps accepts the flag as a documented-inert
    kwarg for API symmetry only (see its assume_physical_burst comment). The
    Goredrinker heal side (20% AD + 8% missing HP per champion hit) stays
    UNMODELED - damage lane only.
    """
    return sum(
        e.physical_burst_base
        + e.physical_burst_base_ad_ratio * caster_base_ad
        + e.physical_burst_total_ad_ratio * caster_total_ad
        for e in effects
        if (e.physical_burst_base or e.physical_burst_base_ad_ratio
            or e.physical_burst_total_ad_ratio)
    )


def total_shield_cut_value(
    effects: Iterable[ItemEffect],
    caster_is_melee: bool,
    target_shield_hp: float,
) -> float:
    """Sum the one-time active-shield cut value across the build (DSV9 seam).

    Serpent's Fang's Shield Reaver (6695 / Arena 226695, Meraki 16.13.1)
    inflicts a 3-second venom that, on first affliction, reduces all of the
    target's ACTIVE shields by {{rd|50%|35%}} - melee 50% / ranged 35%. Each
    contributing item adds ``(shield_cut_melee_pct if caster_is_melee else
    shield_cut_ranged_pct) * target_shield_hp``; the caster's melee/ranged
    split picks the rd arm. Shield HP absorbs POST-mitigation damage, so
    removing X shield HP is worth X post-mitigation-equivalent damage - the
    burst consumer (compute_burst_damage) adds the value STRAIGHT to the
    burst total: NO armor/MR routing, NO mode multiplier, NO amp layer
    (stricter than the DSV8 physical-burst helper above: a shield cut is
    not damage dealt at all). Returns 0.0 when no item carries the fields
    or when ``target_shield_hp`` is not positive; ``None`` entries are
    skipped. Additive across items (only Serpent's Fang carries the fields
    today; sums commute if another lands later).

    Read ONLY by the BURST scorer under ``assume_shielded_target=True``
    against the consumer's assumed shield pool
    (``burst._ASSUMED_TARGET_SHIELD_PCT_OF_MAX_HP`` x target max HP). There
    is no PeriodicProc, so compute_dps sees nothing and there is no
    double-count; compute_ability_dps accepts the flag as a
    documented-inert kwarg for API symmetry only (see its
    assume_shielded_target comment). The sustained "shields gained within
    the duration" reduction stays UNMODELED - one-time cut only.
    """
    if target_shield_hp <= 0.0:
        return 0.0
    return sum(
        (
            e.shield_cut_melee_pct
            if caster_is_melee
            else e.shield_cut_ranged_pct
        )
        * target_shield_hp
        for e in effects
        if e is not None
        and (e.shield_cut_melee_pct or e.shield_cut_ranged_pct)
    )


def total_ability_damage_amp(
    effects: Iterable[ItemEffect],
    assumed_stacks: float,
) -> float:
    """Sum the stacking ability/passive damage amp across the build (DSV4).

    Spear of Shojin's Focused Will grants ``per_stack`` ability/passive damage
    amp per stack, capped at the item's ``max_stacks`` (Meraki 16.12.1: 3% per
    stack, 4 max = 12%). ``assumed_stacks`` is the consumer's fight-state
    assumption (``dps._ASSUMED_ABILITY_AMP_STACKS`` = 4 -> the full 0.12). Each
    item contributes ``per_stack * min(assumed_stacks, max_stacks)``; an item
    with no Focused Will field (``max_stacks == 0``) contributes nothing, so a
    build without Shojin is unchanged even with the seam ON. Additive across
    items (no current pair carries it, but sums commute if one lands later).
    Returns a damage-amp FRACTION (0.12 for full Shojin), NOT a multiplier.
    """
    return sum(
        e.ability_damage_amp_per_stack
        * min(assumed_stacks, e.ability_damage_amp_max_stacks)
        for e in effects
        if e.ability_damage_amp_max_stacks > 0
    )


def effective_target_armor(
    target_armor: float,
    effects: Iterable[ItemEffect],
    level: int | None = None,
    # R190: appended at the END per the no-mid-signature-insert convention,
    # and both defaulting to 0.0 so every pre-R190 call site is byte-identical.
    kit_pen_pct: float = 0.0,
    kit_pen_flat: float = 0.0,
) -> float:
    """Apply armor reduction -> % pen -> flat pen pipeline.

    Mirrors League's order: ``armor_reduction_flat`` then
    ``armor_reduction_pct`` (Black Cleaver stacks) reduce target armor
    first; then ``armor_pen_pct`` (LDR / Mortal Reminder / Serylda's)
    reduces what's left; then flat pen (``armor_pen_flat`` raw +
    ``lethality`` level-scaled) subtracts.

    League distinguishes the two rules: REDUCTION can take armor below
    zero (a negative resist amplifies incoming damage via
    ``dps._armor_factor``'s ``2 - 100/(100-R)`` branch); PENETRATION
    cannot push armor below zero and is a no-op on an already
    non-positive post-reduction value. Only the penetration tail floors
    at zero - physical damage against exactly-zero armor uses the
    ``armor=0`` factor (1.0).

    Phase 4 batch 30 (2026-05-04, original): ``level`` is the caster's
    champion level. When provided, lethality contributions are folded
    into the flat-pen sum. ENGINE_VERSION 1.10.0 (2026-05-19,
    audit-lethality): the Riot V14.1 (2024-01) change REMOVED the
    historical level-scaling on lethality - it now grants 1:1 flat armor
    pen at every champion level. The engine reflects that: when a
    ``level`` is supplied, lethality folds in at its full value (the
    factor is 1.0 at every level). The ``level`` parameter is kept on
    the signature for back-compat with the original Phase 4 batch 30
    contract and to honor the "level=None means lethality contributes
    nothing (non-DPS path)" invariant; production caller (compute_dps)
    always passes the resolved level. The pre-V14.1 scaling formula
    ``lethality * (0.6 + 0.4 * level / 18)`` is OBSOLETE - do not
    re-introduce it (it under-applied lethality at every level except
    18, max 37.78 pp under-pen at L1). See League wiki "Armor
    penetration" + V14.1 patch notes.

    Effects without armor modifiers contribute nothing here. Order
    among items in ``effects`` doesn't matter for the FLAT terms (sums
    commute), and for the percent terms because we compose them as the
    product ``Pi (1 - p_i)`` which is also order-independent. The four
    layers (flat-red, pct-red, pct-pen, flat-pen) are then applied in
    fixed order.

    Percent composition rule (ENGINE_VERSION 1.5.1, audit-multi-pen):
    multiple ``armor_pen_pct`` sources compose MULTIPLICATIVELY per
    League's documented mechanic, NOT additively. Two 35% pen items
    yield ``1 - 0.65*0.65 = 0.5775`` (57.75%), not 0.70. The same rule
    applies to multiple ``armor_reduction_pct`` sources. Single-source
    builds are unaffected (composition of one factor is the factor).

    R190 slice A - CHAMPION-KIT penetration (``kit_pen_pct`` /
    ``kit_pen_flat``). ``effects`` accepts ONLY ``ItemEffect`` objects, so a
    champion whose OWN KIT grants percent armor penetration (Darius E 40
    percent, Ambessa R 30, Pantheon R 30) had that penetration credited
    nowhere in the damage math. These two arguments are the seam.
    ``kit_pen_pct`` is a single already-composed penetration FRACTION that
    joins the percent-penetration stage MULTIPLICATIVELY - the same rule item
    percent pen obeys, and the rule Darius's own wiki notes state verbatim
    ("stacks multiplicatively with other forms of percentage armor
    penetration"). ``kit_pen_flat`` sums into the flat-penetration stage
    alongside item flat pen and lethality, and is therefore subject to the
    same zero floor. BOTH DEFAULT TO 0.0 and no existing call site passes
    either, so every pre-R190 result - including the passthrough and the
    negative-armor no-op - is byte-identical. Callers do not assemble these
    values by hand: ``_kit_penetration.apply_kit_penetration`` is the
    DEFAULT-OFF seam that resolves them from the registry.
    """
    eff_list = list(effects)
    red_flat = sum(e.armor_reduction_flat for e in eff_list)
    # Percent reduction composes MULTIPLICATIVELY across sources per
    # League rule (e.g. Black Cleaver + Obsidian Cleaver). The naive
    # sum would overshoot, e.g. 0.30 + 0.35 = 0.65 vs the real
    # 1 - 0.70*0.65 = 0.545.
    red_pct = 1.0 - _composed_keep_factor(
        e.armor_reduction_pct for e in eff_list
    )
    # Percent armor penetration also composes multiplicatively (LDR
    # 0.35 + Serylda 0.35 = 0.5775 effective pen, NOT 0.70). Pre-1.5.1
    # this was an additive sum which over-penetrated multi-pen builds.
    # R190: the kit fraction joins the SAME product, so item pen and kit pen
    # can never sum. Folding it here (rather than into the effect list) keeps
    # the item-side generator untouched and makes the zero default a literal
    # multiply-by-one no-op.
    pen_pct = 1.0 - _composed_keep_factor(
        e.armor_pen_pct for e in eff_list
    ) * (1.0 - kit_pen_pct)
    pen_flat = sum(e.armor_pen_flat for e in eff_list) + kit_pen_flat
    if level is not None:
        lethality_total = sum(e.lethality for e in eff_list)
        if lethality_total > 0:
            # Post-V14.1 (Riot 2024-01): lethality = flat pen 1:1 at all
            # caster levels. The historical (0.6 + 0.4*level/18) scaling
            # was removed in that patch. Engine is on patch 16.10.x so
            # the 1:1 rule is the correct math. ``level`` is retained
            # only as the "lethality contributes nothing" sentinel.
            pen_flat += lethality_total
    if not (red_flat or red_pct or pen_pct or pen_flat):
        # Passthrough - preserves negative armor inputs (external shred,
        # tests of the armor curve itself).
        return target_armor
    if target_armor < 0:
        # Pen / reduction is a no-op on already-negative armor - items
        # don't amplify beyond what the shred already gave.
        return target_armor
    # League rule: armor REDUCTION (flat then %) is applied first and
    # CAN take armor below zero - a negative resist amplifies incoming
    # damage via _armor_factor's ``2 - 100/(100-R)`` branch. Armor
    # PENETRATION (% then flat) is applied next and CANNOT push armor
    # below zero; on an already non-positive post-reduction value it is
    # a pure no-op (you neither penetrate negative armor further nor
    # heal it back toward 0). Flooring the WHOLE pipeline at zero would
    # discard the reduction-driven negative-resist amp (e.g. Flesheater
    # 30 flat armor reduction vs a ~27-armor squishy = -3 effective,
    # ~1.03x physical) - conflating the two distinct League rules.
    armor = target_armor - red_flat       # flat reduction (League order)
    if armor <= 0.0:
        # RM-595: once FLAT reduction reaches <= 0 the wiki skips every later
        # step, percent reduction included (Target B: 18 - 30 = -12, not
        # -12 * 0.7). Mirrors core.math_core.effective_resist.
        return armor
    armor = armor * (1.0 - red_pct)      # % reduction (Black Cleaver) - composed
    if armor <= 0.0:
        # Reduction alone already crossed zero - penetration is a no-op.
        return armor
    armor = armor * (1.0 - pen_pct)      # % penetration (LDR / Serylda's) - composed
    armor = armor - pen_flat             # flat penetration (lethality)
    return max(0.0, armor)               # pen cannot go below zero


def effective_target_mr(target_mr: float, effects: Iterable[ItemEffect]) -> float:
    """Apply MR reduction -> % magic pen -> flat magic pen pipeline.

    Mirrors League's order on the magic side: ``mr_reduction_flat``
    then ``mr_reduction_pct`` (Bloodletter's Curse Vile Decay -
    Phase 4 batch 39) reduce MR first; then ``magic_pen_pct`` (Void
    Staff, Cryptbloom) reduces what remains; then ``magic_pen_flat``
    (Sorcerer's Shoes, Shadowflame) subtracts. Same two-rule split as
    the armor side: REDUCTION can take MR below zero (negative MR
    amplifies magic damage via ``_armor_factor``'s negative branch);
    PENETRATION cannot and is a no-op on an already non-positive
    post-reduction value. Only the penetration tail floors at zero.

    Effects without magic-pen or MR-reduction modifiers contribute
    nothing here. Negative MR passes through unchanged - pen and
    reduction are no-ops on already-negative MR.

    Percent composition rule (ENGINE_VERSION 1.5.1, audit-multi-pen):
    multiple ``magic_pen_pct`` sources (Void Staff + Cryptbloom) and
    multiple ``mr_reduction_pct`` sources compose MULTIPLICATIVELY per
    League's documented mechanic, NOT additively. Mirrors the armor-side
    fix in ``effective_target_armor``.
    """
    eff_list = list(effects)
    red_flat = sum(e.mr_reduction_flat for e in eff_list)
    red_pct = 1.0 - _composed_keep_factor(
        e.mr_reduction_pct for e in eff_list
    )
    pen_pct = 1.0 - _composed_keep_factor(
        e.magic_pen_pct for e in eff_list
    )
    pen_flat = sum(e.magic_pen_flat for e in eff_list)
    if not (red_flat or red_pct or pen_pct or pen_flat):
        return target_mr
    if target_mr < 0:
        return target_mr
    # Symmetric to effective_target_armor: MR REDUCTION (flat then %)
    # is applied first and CAN take MR below zero (negative MR amplifies
    # magic damage via _armor_factor's negative branch). MR PENETRATION
    # (% then flat) cannot push MR below zero and is a no-op on an
    # already non-positive post-reduction value. Flesheater carries a
    # pure 30 flat MR reduction (no magic pen), so a low-MR squishy can
    # legitimately go negative.
    mr = target_mr - red_flat            # flat reduction (League order)
    if mr <= 0.0:
        # RM-595: flat reduction reached <= 0 - the wiki skips percent
        # reduction and all penetration (Target B: 18 - 20 = -2, not -1.4).
        return mr
    mr = mr * (1.0 - red_pct)           # % reduction (Bloodletter's Curse) - composed
    if mr <= 0.0:
        # Reduction alone already crossed zero - penetration is a no-op.
        return mr
    mr = mr * (1.0 - pen_pct)           # % penetration (Void Staff) - composed
    mr = mr - pen_flat                   # flat penetration (Sorcerer's Shoes)
    return max(0.0, mr)                  # pen cannot go below zero


def _composed_keep_factor(pcts: Iterable[float]) -> float:
    """Return the multiplicative product of ``(1 - p)`` over all sources.

    Empty iterable returns 1.0 (identity / no-op). Single source returns
    ``1 - p`` (unchanged from prior additive behavior for the common
    one-pen-item case). Multiple sources compose multiplicatively per
    League's percent-pen / percent-reduction rule.

    Examples
    --------
    LDR (35%) alone:          keep = 1 - 0.35 = 0.65; pen layer = 0.35
    LDR + Serylda (35%+35%):  keep = 0.65 * 0.65 = 0.4225;
                              effective pen = 0.5775 (NOT 0.70)
    Void + Cryptbloom (40%+30%):  keep = 0.60 * 0.70 = 0.42;
                                  effective pen = 0.58 (NOT 0.70)

    Negative or > 1.0 inputs are not expected from the registry (the
    schema documents pen as 0..1 fractions); they are passed through
    arithmetically so a bad data row produces a sane (if wrong) number
    rather than a divide-by-zero or NaN.

    """
    keep = 1.0
    for p in pcts:
        if p:
            keep *= (1.0 - p)
    return keep
