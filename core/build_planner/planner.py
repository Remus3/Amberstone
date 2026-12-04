"""core.build_planner.planner - candidate gen + beam search (WP-C2).

The core adaptive-build planner: staged candidate generation, beam search over
ordered partial builds, and a transparent per-build score (scoring.py). This is
the planner ABOVE Daemon Slayer - DS answers "which set maxes DPS"; this answers
"best coherent, ordered PLAN given kit + clock + owned".

Mirrors the beam STRUCTURE of agents/daemon_slayer/beam.py (state = ordered
partial build, transition = append a candidate, prune to beam_width, dedupe by
frozenset, width validation, builds_evaluated / depth_reached accounting) but
does NOT import it: the DS-engine ``compute_dps`` call is swapped for the
multi-term ``scoring.score_build`` (whose DPS term READS the seed deltas), and
DS is reached only through an injectable ``seed_fn`` HTTP boundary - never the
in-process engine (split-brain guard
``test_routes_state_has_no_in_process_engine_import`` in
tests/test_ds_preview_e2e_p1l21.py; the mirrored ast scan is in
tests/test_planner_beam_search.py).

None-contract mirrors the early returns at the top of ``plan_build_order`` in
core/build_order.py - ``seed_fn=None`` or a blank
champion yields an empty, seedless BuildPlan (the caller falls back to
"unavailable" without partial state).

Candidate generation = top-K of the seed ``ranked[]`` UNION the build-order
``order[]`` warm-start (the same {ranked[], order[]} the dashboard routes
expose). The unique-passive no-double rule is INHERITED from each row's
engine-supplied ``unique_passive_key`` (the no-double-rule item of the
core/build_order.py module docstring) - a candidate
whose family is already in the partial build is dropped, so the plan is
unique-passive-safe by construction with no family literal here.

Trust boundary (s144 true-audit, S144-T-1321..1325): the seed envelope is
data RC did not author, so ``_candidate_pool`` is where its shape is asserted.
A non-mapping seed, a non-list ranked[] / order[] and a non-dict row read as
absent; an item id is a non-blank str or a non-bool int (normalized to a
stripped str, so an int id and its str twin are ONE item); a junk or
non-finite delta_dps / gold reads as 0.0 / 0 and a junk dps_per_1k_gold is
dropped so the scorer derives it. Search knobs are the CALLER's: a junk
beam_width / depth / top_k / prune_threshold is a ValueError, never a silent
empty plan. Game inputs (owned / forced ids, clock_s) never raise.

ASCII only - use " - " for a clause break (repo hard rule).
"""
from __future__ import annotations

import logging
import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Callable, Optional

from core.build_planner.scoring import ScoreTerms, score_build, stage_for

logger = logging.getLogger("rc.build_planner.planner")

# Beam defaults. WHY these magnitudes: the master plan (WP-C2; see
# docs/specs/WP_C2_SPEC.md) specifies beam width 5-8 and depth 6; we clamp width to that band and default
# to 6 (the mid of the band, == a full SR build). depth 6 == 6 item slots.
DEFAULT_BEAM_WIDTH = 6
DEFAULT_DEPTH = 6
_WIDTH_MIN = 5
_WIDTH_MAX = 8

# Candidate-pool size: top-K of the seed ranked[]. WHY 15 (master plan says
# 12-15): the widest end keeps a strong-but-not-top situational item in reach
# while bounding the per-node branching factor.
DEFAULT_TOP_K = 15

# Relative-threshold prune (tau). An offspring whose total score is below
# tau * (best offspring at this depth) is culled before the width cut. WHY
# 0.85 (master plan tau~0.85): aggressive enough to cull clearly-dominated
# partials, loose enough to keep genuine alternatives for the width sort.
DEFAULT_PRUNE_THRESHOLD = 0.85

# Per-node offspring cap - at most this many children expand from one parent
# before the global prune. WHY: bounds builds_evaluated even when the pool is
# large; the width cut keeps only the best survivors anyway.
_OFFSPRING_CAP = 8


@dataclass(frozen=True)
class PlannedItem:
    """One item in a planned (ordered) build, with its score breakdown."""

    item_id: str
    item_name: str
    gold: int
    delta_dps: float
    unique_passive_key: str
    terms: ScoreTerms  # the build's ScoreTerms at the step this item was added

    def to_dict(self) -> dict:
        return {
            "item_id": self.item_id,
            "item_name": self.item_name,
            "gold": self.gold,
            "delta_dps": round(self.delta_dps, 2),
            "unique_passive_key": self.unique_passive_key,
            "terms": self.terms.to_dict(),
        }


@dataclass(frozen=True)
class _Candidate:
    """An ordered partial build (a beam state) + its score."""

    items: tuple[PlannedItem, ...]
    total: float

    @property
    def id_set(self) -> frozenset:
        return frozenset(pi.item_id for pi in self.items)

    @property
    def families(self) -> frozenset:
        return frozenset(pi.unique_passive_key for pi in self.items
                         if pi.unique_passive_key)


@dataclass
class BuildPlan:
    """Result of a beam search - the chosen ordered build + the survivor beam.

    ``items`` is the best ordered build (the top beam survivor). ``beam`` is the
    full set of survivors (for lookahead / alternative display). Empty + zeroed
    counters when seedless (None-contract).
    """

    champion: str
    items: list[PlannedItem] = field(default_factory=list)
    beam: list[_Candidate] = field(default_factory=list)
    beam_width: int = DEFAULT_BEAM_WIDTH
    depth: int = DEFAULT_DEPTH
    depth_reached: int = 0
    candidate_pool_size: int = 0
    builds_evaluated: int = 0
    stage: str = ""
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "champion": self.champion,
            "items": [pi.to_dict() for pi in self.items],
            "beam": [[pi.to_dict() for pi in c.items] for c in self.beam],
            "beam_width": self.beam_width,
            "depth": self.depth,
            "depth_reached": self.depth_reached,
            "candidate_pool_size": self.candidate_pool_size,
            "builds_evaluated": self.builds_evaluated,
            "stage": self.stage,
            "notes": list(self.notes),
        }


def _clamp_width(beam_width: int) -> int:
    """Clamp the requested beam width into the master-plan 5-8 band."""
    return max(_WIDTH_MIN, min(_WIDTH_MAX, int(beam_width)))


def _int_knob(name: str, value) -> int:
    """A caller-supplied integer search knob (S144-T-1324).

    A non-bool int, or a finite integral float (6.0), is accepted; anything
    else (NaN, inf, 6.5, a bool, a str, None) is a ValueError naming the knob,
    never a bare conversion error or a silently-coerced value.
    """
    if isinstance(value, bool):
        raise ValueError(f"{name} must be an int, got a bool")
    if isinstance(value, int):
        return value
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        return int(value)
    raise ValueError(f"{name} must be an int, got {type(value).__name__}")


def _threshold_knob(value) -> float:
    """prune_threshold must be a finite number in (0, 1] (S144-T-1324).

    WHY the band: tau * best (best >= 0) and best / tau (best < 0) are both
    <= best only for 0 < tau <= 1, so the best offspring always survives the
    relative prune. Outside it the prune culled EVERY survivor (an empty
    plan) or divided by zero.
    """
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value) or not 0.0 < value <= 1.0):
        raise ValueError("prune_threshold must be a finite number in (0, 1]")
    return float(value)


def _norm_id(raw) -> Optional[str]:
    """Item id -> stripped non-blank str, or None (S144-T-1321).

    Only a str or a non-bool int is an id. An int and its str twin normalize
    to the SAME key, so one item can never sit in the pool twice; a bool, a
    float, a list or a blank string is not an item.
    """
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return str(raw)
    if isinstance(raw, str):
        return raw.strip() or None
    return None


def _id_list(raw, notes: list, label: str) -> list[str]:
    """Owned / forced id input -> list of normalized ids (S144-T-1325).

    None -> []. A bare str or int is ONE id (never read char by char). Any
    other iterable is read entry by entry, junk entries dropped, order and
    duplicates kept. A non-iterable or a raising iterable reads as [] with a
    note naming only the type, never the value.
    """
    if raw is None:
        return []
    if isinstance(raw, (str, int)):
        one = _norm_id(raw)
        return [one] if one is not None else []
    try:
        entries = list(raw)
    except Exception as exc:  # noqa: BLE001 - junk game input never raises
        notes.append(f"{label} unreadable ({type(exc).__name__}) - ignored")
        return []
    return [i for i in (_norm_id(e) for e in entries) if i is not None]


def _finite_float(raw) -> float:
    """A row number -> finite float, else 0.0 (S144-T-1323).

    A non-bool int / float or a numeric str (the scorer's own tolerance) that
    is finite is kept; NaN, inf, a bool, a list or an unparsable str is 0.0,
    the same "no signal" value a missing field reads as.
    """
    if isinstance(raw, bool):
        return 0.0
    if isinstance(raw, (int, float, str)):
        try:
            val = float(raw)
        except (ValueError, OverflowError):
            return 0.0
        return val if math.isfinite(val) else 0.0
    return 0.0


def _gold_int(raw) -> int:
    """A row gold value -> non-negative int, else 0 (S144-T-1323)."""
    val = _finite_float(raw)
    return int(val) if val > 0 else 0


def _as_rows(raw) -> list:
    """ranked[] / order[] -> a list, or [] for any non-list shape."""
    return list(raw) if isinstance(raw, (list, tuple)) else []


def _candidate_pool(seed: dict, owned_ids, top_k: int) -> list[dict]:
    """Build the candidate row pool: top-K ranked[] UNION order[] warm start.

    Rows are the /api/ds-preview ``ranked[]`` shape (+ the build-order
    ``order[]`` warm-start, normalized to the same row shape). Owned ids are
    excluded. Dedupe by item_id, preserving the ranked[] order then appending
    any order[] item not already present (the warm start seeds a known-good
    opening even if it sits outside the raw top-K).

    Every pool row carries a normalized str ``item_id`` and a finite
    ``delta_dps`` / non-negative int ``gold``; a non-finite or junk
    ``dps_per_1k_gold`` is dropped (the scorer then derives it from delta and
    gold). A non-dict row, or a row without a usable id, is skipped.
    """
    owned = {i for i in (_norm_id(o) for o in (owned_ids or ())) if i}
    pool: list[dict] = []
    seen: set[str] = set()

    for row in _as_rows(seed.get("ranked"))[:top_k]:
        if not isinstance(row, Mapping):
            continue
        iid = _norm_id(row.get("item_id"))
        if iid is None or iid in owned or iid in seen:
            continue
        seen.add(iid)
        clean = dict(row)
        clean["item_id"] = iid
        clean["delta_dps"] = _finite_float(row.get("delta_dps"))
        clean["gold"] = _gold_int(row.get("gold"))
        if "dps_per_1k_gold" in clean:
            per1k = clean["dps_per_1k_gold"]
            if (isinstance(per1k, bool) or not isinstance(per1k, (int, float))
                    or not math.isfinite(per1k)):
                del clean["dps_per_1k_gold"]
        pool.append(clean)

    # Warm start: build-order order[] (BuildStep.to_dict shape). Normalize the
    # 'delta' / 'locked_family' keys to the ranked-row keys the scorer reads.
    for step in _as_rows(seed.get("order")):
        if not isinstance(step, Mapping):
            continue
        iid = _norm_id(step.get("item_id"))
        if iid is None or iid in owned or iid in seen:
            continue
        seen.add(iid)
        pool.append({
            "item_id": iid,
            "item_name": step.get("item_name", ""),
            "delta_dps": _finite_float(step.get("delta")),
            "gold": _gold_int(step.get("gold")),
            "unique_passive_key": str(step.get("locked_family") or ""),
            "is_terminal": True,  # an order[] pick is a completed item.
        })

    return pool


def _resolve_forced(forced_item_ids, owned, rows_by_id: dict, depth: int,
                    notes: list) -> list[str]:
    """RM-483: normalize the forced (locked, not-yet-owned) item ids.

    Order is the caller's priority. Owned ids are already satisfied; ids
    outside the candidate pool are noted, never invented (the planner has no
    score row for them); a second forced id in an already-forced unique family
    is dropped (no-double-unique is engine-authoritative); the list is
    truncated to the planning depth.
    """
    owned_set = {i for i in (_norm_id(o) for o in (owned or ())) if i}
    kept: list[str] = []
    fams: dict[str, str] = {}
    for iid in _id_list(forced_item_ids, notes, "forced_item_ids"):
        if iid in kept or iid in owned_set:
            continue
        row = rows_by_id.get(iid)
        if row is None:
            notes.append(f"forced item {iid} not in candidate pool - ignored")
            continue
        fam = str(row.get("unique_passive_key") or "")
        if fam and fam in fams:
            notes.append(f"forced item {iid} shares unique family {fam} "
                         f"with forced {fams[fam]} - dropped")
            continue
        if fam:
            fams[fam] = iid
        kept.append(iid)
    if len(kept) > depth:
        notes.append(f"forced items exceed planning depth {depth} - kept "
                     f"the first {depth}")
        kept = kept[:depth]
    return kept


def _to_planned(row: dict, terms: ScoreTerms) -> PlannedItem:
    return PlannedItem(
        item_id=str(row.get("item_id")),
        item_name=str(row.get("item_name", "")),
        gold=_gold_int(row.get("gold")),
        delta_dps=_finite_float(row.get("delta_dps")),
        unique_passive_key=str(row.get("unique_passive_key") or ""),
        terms=terms,
    )


def plan_build(
    champion: str,
    *,
    seed_fn: Optional[Callable[..., Optional[dict]]] = None,
    owned_item_ids=None,
    beam_width: int = DEFAULT_BEAM_WIDTH,
    depth: int = DEFAULT_DEPTH,
    clock_s: float = 0.0,
    top_k: int = DEFAULT_TOP_K,
    prune_threshold: float = DEFAULT_PRUNE_THRESHOLD,
    mode: str = "SR",
    forced_item_ids=None,
) -> BuildPlan:
    """Plan an ordered build via beam search over the seed candidate pool.

    ``forced_item_ids`` (RM-483) are locked items the player does NOT own yet
    but has committed to: every one that is in the candidate pool appears in
    every surviving beam, enforced by feasibility pruning during the search
    (a partial build is dropped once the remaining slots cannot fit its
    missing forced items, and a forced item's unique family is reserved).
    Exclusions are recorded in ``notes``. None / empty = unchanged behaviour.

    ``seed_fn(champion, owned_ids, mode=...)`` returns the {ranked[], order[]}
    envelope (the HTTP boundary to DS - injectable, defaults to None). When it
    is None, or returns no rows, or ``champion`` is blank, an empty seedless
    BuildPlan is returned (None-contract, mirrors core/build_order.py).

    The score is the multi-term ``scoring.score_build`` (DPS term READ from the
    seed deltas - never recomputed). The unique-passive no-double rule is
    inherited from each row's ``unique_passive_key``.

    Raises ValueError ONLY for a junk caller knob (beam_width < 1 or not an
    int, depth / top_k not an int, top_k < 0, prune_threshold outside
    (0, 1]). Junk game data - the seed envelope, owned / forced ids, a
    non-str champion, a non-finite clock_s - never raises (S144-T-1321..1325).
    """
    beam_width = _int_knob("beam_width", beam_width)
    if beam_width < 1:
        raise ValueError(f"beam_width must be >= 1, got {beam_width}")
    width = _clamp_width(beam_width)
    depth = max(0, _int_knob("depth", depth))
    top_k = _int_knob("top_k", top_k)
    if top_k < 0:
        raise ValueError(f"top_k must be >= 0, got {top_k}")
    prune_threshold = _threshold_knob(prune_threshold)

    champ = champion.strip() if isinstance(champion, str) else ""
    plan = BuildPlan(champion=champ, beam_width=width, depth=depth)

    # None-contract: no seed boundary, or blank / non-str champion ->
    # seedless result (a None champion used to reach DS as "None").
    if seed_fn is None or not champ:
        plan.notes.append("seedless - no seed_fn or blank champion")
        return plan

    owned = _id_list(owned_item_ids, plan.notes, "owned_item_ids")
    if (isinstance(clock_s, bool) or not isinstance(clock_s, (int, float))
            or not math.isfinite(clock_s)):
        clock_s = 0.0  # junk game clock reads as the opening, never raises.
    plan.stage = stage_for(clock_s, len(owned))

    try:
        seed = seed_fn(champ, owned, mode=mode)
    except Exception as exc:  # noqa: BLE001 - boundary down -> seedless
        logger.debug("plan_build: seed_fn raised %s", type(exc).__name__)
        plan.notes.append("seedless - seed_fn raised")
        return plan
    if not isinstance(seed, Mapping) or (
            not _as_rows(seed.get("ranked")) and not _as_rows(seed.get("order"))):
        plan.notes.append("seedless - seed_fn returned no candidates")
        return plan

    pool = _candidate_pool(seed, owned, top_k)
    plan.candidate_pool_size = len(pool)
    if not pool:
        plan.notes.append("seedless - candidate pool empty after owned filter")
        return plan

    rows_by_id = {r["item_id"]: r for r in pool}
    owned_count = len(owned)
    forced = _resolve_forced(forced_item_ids, owned, rows_by_id, depth,
                             plan.notes)
    forced_set = frozenset(forced)
    forced_fams = {str(rows_by_id[i].get("unique_passive_key") or "")
                   for i in forced} - {""}

    def _score(id_seq: list[str]) -> ScoreTerms:
        return score_build(
            id_seq, champ, pool,
            clock_s=clock_s, owned_count=owned_count, stage=plan.stage,
        )

    # Seed beam = the single empty partial build (score 0).
    empty_terms = _score([])
    beams: list[_Candidate] = [_Candidate(items=(), total=empty_terms.total)]
    seen: set[frozenset] = {frozenset()}
    builds_evaluated = 0
    depth_reached = 0
    nonfinite = 0

    for d in range(1, depth + 1):
        offspring: list[_Candidate] = []
        for parent in beams:
            parent_ids = parent.id_set
            parent_fams = parent.families
            children_here = 0
            for row in pool:
                if children_here >= _OFFSPRING_CAP:
                    break
                iid = row["item_id"]
                if iid in parent_ids:
                    continue
                # Unique-passive-safe BY CONSTRUCTION: drop a candidate whose
                # engine-supplied family is already locked in this partial
                # build (inherited rule - no family literal here).
                fam = str(row.get("unique_passive_key") or "")
                if fam and fam in parent_fams:
                    continue
                if forced_set:
                    # RM-483: a forced item's unique family is reserved for it.
                    if iid not in forced_set and fam and fam in forced_fams:
                        continue
                    # Feasibility: the slots left after this one must fit
                    # every forced item this partial build still lacks.
                    missing = len(forced_set - parent_ids - {iid})
                    if missing > depth - d:
                        continue
                new_seq = [pi.item_id for pi in parent.items] + [iid]
                key = frozenset(new_seq)
                if key in seen:  # dedupe-by-set (order-invariant).
                    continue
                seen.add(key)
                terms = _score(new_seq)
                builds_evaluated += 1
                if not math.isfinite(terms.total):
                    # A non-finite total poisons max() and the prune floor
                    # (NaN compares False, so EVERY offspring was culled and
                    # the plan came back empty). Drop only that partial.
                    nonfinite += 1
                    continue
                children_here += 1
                new_items = (*parent.items, _to_planned(row, terms))
                offspring.append(_Candidate(items=new_items, total=terms.total))

        if not offspring:
            break  # search exhausted (pool consumed / all families locked).

        # Relative-threshold prune: cull offspring below tau * best, THEN take
        # the top ``width`` survivors. WHY this order: the threshold removes
        # clearly-dominated partials cheaply before the width sort.
        best = max(c.total for c in offspring)
        # WHY two forms: a negative best (penalty-dominated) would invert the
        # multiply (tau * best > best), so the floor divides instead. With tau
        # in (0, 1] (``_threshold_knob``) both forms are <= best, so the best
        # offspring always survives.
        floor = prune_threshold * best if best >= 0 else best / prune_threshold
        kept = [c for c in offspring if c.total >= floor]
        kept.sort(key=lambda c: c.total, reverse=True)
        beams = kept[:width]
        depth_reached = d

    if nonfinite:
        plan.notes.append(f"{nonfinite} partial build(s) with a non-finite "
                          "score dropped")
        logger.warning("plan_build: dropped %d non-finite partial score(s)",
                       nonfinite)
    plan.builds_evaluated = builds_evaluated
    plan.depth_reached = depth_reached
    plan.beam = sorted(beams, key=lambda c: c.total, reverse=True)
    plan.items = list(plan.beam[0].items) if plan.beam else []
    return plan
