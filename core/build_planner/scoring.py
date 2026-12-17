"""core.build_planner.scoring - transparent weighted build scorer (WP-C2).

Implements the master-plan WP-C2 formula (WP-C2 work package; its spec is
docs/specs/WP_C2_SPEC.md):

    Score = w_dps  * DS_dps(set,target)
          + w_cohes* cohesion(set)
          + w_situ * situational_fit(set,enemy,ally)
          + w_spike* spike_value(prefix,clock)
          + w_gold * gold_efficiency(set)
          - penalties(legality,redundancy,overcap)

Every term is surfaced on the returned ScoreTerms so the planner can render a
per-build breakdown (the "scoring is explainable" acceptance criterion).

CRITICAL boundaries (verified against THIS worktree):

  * DPS term READS the seed rows' ``delta_dps`` and NEVER recomputes DPS - the
    in-process DS engine is off-limits (split-brain guard
    ``test_routes_state_has_no_in_process_engine_import`` in
    tests/test_ds_preview_e2e_p1l21.py; the mirrored ast scan lives in
    tests/test_planner_beam_search.py). The seed row shape is the
    /api/ds-preview ``ranked[]`` projection (``_serve_ds_preview_post`` in
    routes_state.py) which may
    DROP unique_passive_key / is_terminal / dps_per_1k_gold - every read here
    tolerates their absence.

  * cohesion REUSES the shipped C1 ``core.build_planner.kit_synergy.
    synergy_score`` - WP-C1 is DONE; we do NOT reimplement
    kit fit.

  * penalties = engine-supplied unique-collision only. The no-double rule is
    engine-authoritative (the no-double-rule item of the core/build_order.py
    module docstring); we INHERIT
    each row's ``unique_passive_key`` and never write a family literal (a guard
    test fails on any family literal).

  * situational_fit is delegated to core.build_planner.situational (WP-C3) and
    imported LAZILY inside score_build so this module's import stays light. It
    stays 0.0 when no ``enemy_profile`` is supplied (the stub-equivalent path).

  * score_build is a TRUST BOUNDARY. plan_build pre-cleans its pool, but the
    replan loop (``_seed_pool_rows`` in replan.py) passes the RAW ranked[]
    dicts and the raw game clock. Junk never raises and never yields a
    non-finite term (S144-T-1326..1331): a non-mapping row, a row without a
    usable id or a non-list seed is skipped; a NaN / inf / bool / unparsable
    number reads as the "no signal" 0; a junk clock / owned count reads as
    the opening; an unknown stage label is derived from the clock.

ASCII only - use " - " for a clause break (repo hard rule).
"""
from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Optional

from core.build_planner.kit_synergy import synergy_score

# --------------------------------------------------------------------------- #
# Stage definition.
#
# WHY these cutoffs: the master plan (WP-C2) only specifies "early vs late"
# weight shifts, not exact clocks. ~10 min / 2 completed items is the standard
# League laning->mid boundary; ~22 min / 4 items is the mid->late boundary
# (3-4 item powerspike). owned_count OR clock crossing the boundary advances
# the stage so a fast-fed game escalates on items even if the clock lags.
# --------------------------------------------------------------------------- #
_EARLY_CLOCK_S = 600.0     # 10:00
_LATE_CLOCK_S = 1320.0     # 22:00
_MID_OWNED = 2
_LATE_OWNED = 4

# --------------------------------------------------------------------------- #
# Stage-dependent weights. WHY these magnitudes (master plan leaves them to the
# implementer - R5 default): the DPS term is the dominant signal (DS is ground
# truth) so w_dps is largest; cohesion is the kit-fit tie-breaker; spike is up-
# weighted early (a powerspike timing matters most in the laning/mid game) and
# decays late; gold-efficiency matters early when gold is scarce and decays
# late. situational starts at 1.0 so WP-C3 can scale a real signal in without a
# weight change. The terms are pre-normalized to a comparable ~0..1 magnitude
# in their helpers below so these weights are the true relative emphasis.
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class StageWeights:
    dps: float
    cohesion: float
    situational: float
    spike: float
    gold: float


_STAGE_WEIGHTS: dict[str, StageWeights] = {
    # early: spike + gold-efficiency emphasized (per master-plan "early:
    # spike/defense"); dps still dominant because it is ground truth.
    "early": StageWeights(dps=1.0, cohesion=0.5, situational=1.0, spike=0.6, gold=0.5),
    "mid":   StageWeights(dps=1.0, cohesion=0.5, situational=1.0, spike=0.4, gold=0.3),
    # late: pen-offense / dps emphasized (per master-plan "late: pen-offense/
    # dps"); spike + gold-efficiency decay.
    "late":  StageWeights(dps=1.2, cohesion=0.5, situational=1.0, spike=0.2, gold=0.1),
}

# WHY this penalty magnitude: a redundant unique passive is a hard waste (the
# proc is zeroed by the engine dedup) so each collision is a flat, dominant
# subtraction - large enough to sink any build that stacks a dead unique below
# a legal sibling of comparable DPS.
_UNIQUE_COLLISION_PENALTY = 5.0

# Normalization divisors (keep each term ~0..1.x so StageWeights are the true
# relative emphasis). WHY: a 6-item build sums ~6 rows of delta_dps (~80 each)
# -> ~480; /500 lands it near 1.0. Cohesion sums ~6 synergy_scores (~1-2 each);
# /6 lands the average near unity. The gold term normalizes inside
# ``_gold_term`` (mean dps-per-1k-gold over a literal 30), not here.
_DPS_NORM = 500.0
_COHESION_NORM = 6.0


def _clock(raw) -> float:
    """A game clock -> finite float seconds, else 0.0 (S144-T-1329).

    Mirrors plan_build: a bool, a non-number or a NaN / inf clock reads as the
    opening, never a TypeError and never "late" (NaN compares False everywhere).
    """
    if (isinstance(raw, bool) or not isinstance(raw, (int, float))
            or not math.isfinite(raw)):
        return 0.0
    return float(raw)


def _owned(raw) -> int:
    """An owned-item count -> int, else 0 (S144-T-1329; a bool is not a count)."""
    if isinstance(raw, bool) or not isinstance(raw, int):
        return 0
    return raw


def stage_for(clock_s: float, owned_count: int) -> str:
    """Return the stage label ('early'|'mid'|'late') for a game clock + owned.

    Stage advances on EITHER the clock OR the completed-item count crossing the
    boundary (whichever is further along) - a fed game powerspikes on items.
    A junk clock or count reads as the opening (``_clock`` / ``_owned``).
    """
    clock_s = _clock(clock_s)
    owned_count = _owned(owned_count)
    by_clock = (
        "early" if clock_s < _EARLY_CLOCK_S
        else "mid" if clock_s < _LATE_CLOCK_S
        else "late"
    )
    by_owned = (
        "early" if owned_count < _MID_OWNED
        else "mid" if owned_count < _LATE_OWNED
        else "late"
    )
    order = {"early": 0, "mid": 1, "late": 2}
    return by_clock if order[by_clock] >= order[by_owned] else by_owned


@dataclass(frozen=True)
class ScoreTerms:
    """Per-build weighted score breakdown - explainability surface."""

    stage: str
    dps: float
    cohesion: float
    situational_fit: float
    spike: float
    gold: float
    penalties: float
    total: float

    def to_dict(self) -> dict:
        return {
            "stage": self.stage,
            "dps": round(self.dps, 3),
            "cohesion": round(self.cohesion, 3),
            "situational_fit": round(self.situational_fit, 3),
            "spike": round(self.spike, 3),
            "gold": round(self.gold, 3),
            "penalties": round(self.penalties, 3),
            "total": round(self.total, 3),
        }


def _norm_id(raw) -> Optional[str]:
    """Item id -> stripped non-blank str, or None (S144-T-1327 / 1328).

    The same rule as plan_build's ``_norm_id``: only a str or a non-bool int
    is an id, so an int and its str twin are one key; a bool, a float, a list
    or a blank string is not an item.
    """
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return str(raw)
    if isinstance(raw, str):
        return raw.strip() or None
    return None


def _entries(raw) -> list:
    """An iterable of rows / ids -> a list, [] when unreadable.

    A str, bytes or mapping is NOT a sequence of entries here (a str would be
    read char by char, a mapping key by key); a non-iterable or an iterable
    that raises mid-read is [].
    """
    if raw is None or isinstance(raw, (str, bytes, bytearray, Mapping)):
        return []
    try:
        return list(raw)
    except Exception:  # noqa: BLE001 - junk caller input never raises
        return []


def _build_ids(raw) -> list[str]:
    """build_ids -> ordered list of normalized ids (S144-T-1328).

    A bare str or int is ONE id; any other iterable is read entry by entry
    with junk entries dropped (order and duplicates kept - a duplicate is a
    real double buy the penalty term must see).
    """
    if isinstance(raw, (str, int)):
        one = _norm_id(raw)
        return [one] if one is not None else []
    return [i for i in (_norm_id(e) for e in _entries(raw)) if i is not None]


def _row_index(seed_rows) -> dict[str, Mapping]:
    """Map item_id (str) -> seed row for O(1) lookup (S144-T-1327).

    Only mapping rows with a usable id are indexed; the FIRST row of an id
    wins (ranked[] order is DS's order - a later twin never overwrites it).
    """
    out: dict[str, Mapping] = {}
    for r in _entries(seed_rows):
        if not isinstance(r, Mapping):
            continue
        iid = _norm_id(r.get("item_id"))
        if iid is not None and iid not in out:
            out[iid] = r
    return out


def _finite(raw) -> float:
    """A row number -> finite float, else 0.0 (S144-T-1326).

    A non-bool int / float or a numeric str that is finite is kept; NaN, inf,
    an overflowing literal, a bool, a list or an unparsable str is 0.0 - the
    same "no signal" value a missing field reads as (plan_build's rule).
    """
    if isinstance(raw, bool) or not isinstance(raw, (int, float, str)):
        return 0.0
    try:
        val = float(raw)
    except (ValueError, OverflowError):
        return 0.0
    return val if math.isfinite(val) else 0.0


def _seed_delta(row: Mapping) -> float:
    """delta_dps from a seed row - tolerant of the thin ds-preview projection.

    The projection emits ``delta_dps``; the raw RankedItem also carries it
    (``RankedItem.delta_dps`` in rank.py). Missing or junk -> 0.0 (the item
    contributes no DPS signal).
    """
    return _finite(row.get("delta_dps"))


def _seed_gold(row: Mapping) -> int:
    """Gold from a seed row -> non-negative int; missing or junk -> 0."""
    val = _finite(row.get("gold"))
    return int(val) if val > 0 else 0


def _seed_family(row: Mapping) -> str:
    """Engine-supplied unique_passive_key - '' when absent (S144-T-1330).

    Never a planner-side literal (the no-double rule is engine-authoritative).
    Only a non-blank str is a family: a bool / list / number is not an engine
    key and must not cost a phantom collision penalty.
    """
    fam = row.get("unique_passive_key")
    return fam.strip() if isinstance(fam, str) else ""


def _dps_term(build_ids, rows_by_id) -> float:
    """Sum of seed delta_dps over the build, normalized. READ-ONLY - no recompute."""
    total = sum(_seed_delta(rows_by_id[i]) for i in build_ids if i in rows_by_id)
    return total / _DPS_NORM


def _cohesion_term(build_ids, champ) -> float:
    """Summed C1 kit-synergy over the build, over ``_COHESION_NORM``.

    Reuses kit_synergy.synergy_score, called with the item ID: it resolves the
    items.json entry itself (``_resolve_item`` in kit_synergy.py), and a seed
    row is a ranker row, not an entry. The
    divisor is the constant ``_COHESION_NORM`` (6, a full build), not the
    build length - every beam depth compares partials of equal length, so the
    ranking matches a per-item mean. A missing kit entry, a raise or a
    non-finite result contributes 0 (S144-T-1331).
    """
    if not build_ids:
        return 0.0
    total = 0.0
    for iid in build_ids:
        try:
            val = float(synergy_score(iid, champ))
        except Exception:  # noqa: BLE001 - kit data missing -> 0 contribution
            continue
        if math.isfinite(val):
            total += val
    return total / _COHESION_NORM


def _spike_term(build_ids, rows_by_id, stage: str) -> float:
    """Local ordinal spike heuristic - rewards terminal, high-delta items.

    WHY this proxy (master plan leaves the exact spike formula to the
    implementer - R5 default): a "powerspike" is a completed (terminal),
    high-DPS item landing on curve. We reward the fraction of the build that is
    terminal AND carries above-median delta, scaled down as the game advances
    (spikes matter most early). is_terminal is read from the seed row when
    present; the thin projection drops it -> treated as terminal (a ds-preview
    row is already terminal-filtered upstream, by the ``_is_terminal`` filter in
    ``_filter_candidates``, rank.py).
    """
    if not build_ids:
        return 0.0
    rows = [rows_by_id[i] for i in build_ids if i in rows_by_id]
    if not rows:
        return 0.0
    deltas = sorted(_seed_delta(r) for r in rows)
    median = deltas[len(deltas) // 2]
    spiky = 0
    for r in rows:
        is_term = r.get("is_terminal")
        terminal = True if is_term is None else bool(is_term)
        if terminal and _seed_delta(r) >= median:
            spiky += 1
    frac = spiky / len(build_ids)
    decay = {"early": 1.0, "mid": 0.6, "late": 0.3}.get(stage, 0.6)
    return frac * decay


# Curated conditional-snowball items (task-A1, 2026-07-16): Mejai's
# Soulstealer (3041) + Dark Seal (1082) are so CHEAP that their delta_dps-per-
# 1k-gold ratio is inflated far above the value-rank leaders even though their
# raw DPS + kit-cohesion (kit_synergy.synergy_score) are both lower - the gold
# term alone was enough to hoist a snowball-first prefix to the FRONT of the
# beam-searched plan (confirmed via a pre-fix diagnostic probe: subtracting
# only the gold term from a Mejai's-first single-item build flips it below
# Void Staff/Rabadon's/Lich Bane; subtracting the spike term does NOT flip
# it, so spike is untouched - see .superpowers/sdd/task-A1-report.md for the
# probe output, and tests/test_planner_snowball_ordering.py for the
# committed regression coverage of this mechanism).
# Skipped from the gold-efficiency AVERAGE only - never excluded from the
# candidate pool, dps term, or cohesion term - so they remain fully rankable
# by real merit at a later slot; they just earn no artificial gold-efficiency
# reward for being cheap.
#
# CORRECTION: the originating task brief named Dark Seal's id as 2033 - that
# id is actually Corrupting Potion (a starting consumable), confirmed against
# data/meta/ddragon_items.json (patch 16.14.1) and the curated Consumables block
# of ``_NON_SIGNAL_ITEM_IDS`` in core/archetype_mismatch.py. (The note once
# also cited an agents/daemon_slayer/_effects_data.py line; that file carries
# no 2033 row at ENGINE 1.290.0.) Dark Seal's real
# id is 1082 - that is what is curated here.
_SNOWBALL_ITEM_IDS = frozenset({"3041", "1082"})


def _gold_term(build_ids, rows_by_id) -> float:
    """Gold-efficiency proxy: delta_dps per 1k gold, averaged + normalized.

    Uses the row's ``dps_per_1k_gold`` when it is a finite number
    (``RankedItem.dps_per_1k_gold`` in rank.py); otherwise derives it from
    delta_dps / gold. Normalized into the same ~0..1 band as
    the other terms. WHY a local heuristic (not a true gold-value table): the
    master plan defers the full EHP/pen gold formulas to WP-C3; here gold is
    only an ordinal tie-breaker favouring cost-effective rows.

    ``_SNOWBALL_ITEM_IDS`` rows are SKIPPED from this average (not zeroed
    in-place) - a curated conditional-snowball item's inflated per-gold ratio
    must not reward a build prefix that leads with it (see module comment).
    """
    if not build_ids:
        return 0.0
    vals: list[float] = []
    for iid in build_ids:
        if iid in _SNOWBALL_ITEM_IDS:
            continue
        row = rows_by_id.get(iid)
        if row is None:
            continue
        per1k = row.get("dps_per_1k_gold")
        if (isinstance(per1k, bool) or not isinstance(per1k, (int, float))
                or not math.isfinite(per1k)):
            # Absent or junk (S144-T-1326) -> derive from delta / gold.
            gold = _seed_gold(row)
            per1k = (_seed_delta(row) / (gold / 1000.0)) if gold > 0 else 0.0
        vals.append(float(per1k))
    if not vals:
        return 0.0
    # Median dps-per-1k is ~25-30 for a strong row; /30 normalizes to ~1.0.
    return (sum(vals) / len(vals)) / 30.0


def _penalty_term(build_ids, rows_by_id) -> float:
    """Engine-supplied unique-collision penalty ONLY (legality/redundancy).

    Counts every unique_passive_key that appears more than once in the build
    (each extra occurrence is a dead, zeroed proc). Inherited from the seed
    rows - no family literal, no planner-side family map.
    """
    seen: dict[str, int] = {}
    for iid in build_ids:
        row = rows_by_id.get(iid)
        if row is None:
            continue
        fam = _seed_family(row)
        if not fam:
            continue
        seen[fam] = seen.get(fam, 0) + 1
    collisions = sum(c - 1 for c in seen.values() if c > 1)
    return _UNIQUE_COLLISION_PENALTY * collisions


def score_build(
    build_ids,
    champ,
    seed_rows,
    *,
    clock_s: float = 0.0,
    owned_count: int = 0,
    stage: Optional[str] = None,
    enemy_profile=None,
    ally_state=None,
) -> ScoreTerms:
    """Score an (ordered) partial build - PURE, no I/O, no DS-engine call.

    ``build_ids`` is the ordered list of item-id strings. ``seed_rows`` is the
    /api/ds-preview ``ranked[]`` projection (or the richer raw RankedItem
    rows). ``champ`` is the champion display name (or id) - resolved by C1.

    Returns a ScoreTerms with every weighted term + the total, so the planner
    can both rank by ``total`` and render the breakdown. Junk input never
    raises and every term is finite (the module docstring's trust boundary).
    """
    ids = _build_ids(build_ids)
    rows_by_id = _row_index(seed_rows)
    # An unknown stage label is derived, so the reported stage is always the
    # one whose weights were applied (S144-T-1329).
    stg = (stage if isinstance(stage, str) and stage in _STAGE_WEIGHTS
           else stage_for(clock_s, owned_count))
    w = _STAGE_WEIGHTS[stg]

    dps = _dps_term(ids, rows_by_id)
    cohesion = _cohesion_term(ids, champ)
    spike = _spike_term(ids, rows_by_id, stg)
    gold = _gold_term(ids, rows_by_id)
    if enemy_profile is None:
        situational = 0.0  # stub-equivalent: no enemy comp -> no counter signal.
    else:
        # Lazy import keeps this module's import light (situational reads the
        # item catalog on first use). WP-C3 counter-build fit.
        from core.build_planner.situational import situational_fit
        situational = situational_fit(ids, enemy_profile, ally_state, stage=stg)
        if (isinstance(situational, bool)
                or not isinstance(situational, (int, float))
                or not math.isfinite(situational)):
            situational = 0.0  # S144-T-1331: never a NaN or raising total.
    penalties = _penalty_term(ids, rows_by_id)

    total = (
        w.dps * dps
        + w.cohesion * cohesion
        + w.situational * situational
        + w.spike * spike
        + w.gold * gold
        - penalties
    )
    return ScoreTerms(
        stage=stg,
        dps=w.dps * dps,
        cohesion=w.cohesion * cohesion,
        situational_fit=w.situational * situational,
        spike=w.spike * spike,
        gold=w.gold * gold,
        penalties=penalties,
        total=total,
    )
