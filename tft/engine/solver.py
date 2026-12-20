"""tft/engine/solver.py - trait-breakpoint solver: UNTESTED comps from set data.

WHY
---
The Comp Book (tft/engine/compbook.py) must list comps on patch day, with no
operator comp file and no own history. This module computes them from game
data only - shop units (cost 1-5) with their traits, and trait breakpoints -
handed in as a comps.SetData. Trait math is not strength: every comp it
returns is labelled UNTESTED by the book, and nothing here claims a comp is
good.

ALGORITHM (deterministic, bounded; rulings s182 section 3.2)
------------------------------------------------------------
Roster = units with an int cost 1..5 and no `shop is False` flag, in apiName
order; a board holds one
api per unit-name family (a "Name (Variant)" row counts as Name) and at most
MAX_TOP_COST_UNITS units of the top cost. Tier weight = 1 per breakpoint of 2
or more reached (a one-unit unique trait adds no weight).

For each trait T with a breakpoint >= 2, in name order:
  1. seed the board with T's units (cost desc, api asc) until T reaches its
     highest breakpoint within min(board_size, T's unit families). The bound
     ignores the top-cost cap, so when the cap refuses a holder the seed may
     stop between breakpoints (the extra holder adds no tier of T);
  2. fill each free slot greedily with the unit of largest tier-weight gain;
     ties go to the unit that adds to more board traits that are still
     below their top breakpoint, then to the higher cost, then to the lower
     api;
  3. score = tier weights + PRIMARY_WEIGHT * the primary trait's own tiers
     + COST_WEIGHT * sum of costs (the seed trait is the comp's identity, so
     a deep vertical is not outranked by a board of many two-unit splashes).
Boards whose unit Jaccard with a better board is DEDUPE_JACCARD or more are
dropped and the rest is sorted by score desc, then units. Carry = the
highest-cost unit of the primary trait (ties api asc).

COMPLEXITY: with T traits, U roster units of at most k traits each and board
size B, the seeds cost O(T * B * U * k) and the dedupe O(T^2 * B). A
160-unit, 64-trait, six-tier set solves well under the time bound pinned by
tests/test_tft_engine_solver_s182.py. No clock, no randomness, no I/O: same
SetData in, same list out, whatever the order of the input rows.

INPUTS: the public readers never raise on a bad argument. An object that is
not a comps.SetData answers {} / [] / False; solve() answers [] unless
board_size and limit are positive ints (a bool is not one); trait_targets()
reads any iterable of apis except text and mappings (S144-T-2738..2740).
"""
from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from tft.engine import comps

SOLVER_LIMIT = 8
BOARD_SIZE = 8
MIN_COST = 1
MAX_COST = 5
MAX_TOP_COST_UNITS = 2
MIN_TIER = 2
COST_WEIGHT = 0.1
PRIMARY_WEIGHT = 1
DEDUPE_JACCARD = 0.7
SCORE_DIGITS = 3

_VARIANT_RE = re.compile(r"\s*\([^()]*\)\s*$")


@dataclass(frozen=True)
class _Cand:
    api: str
    family: str
    cost: int
    traits: frozenset


def _is_count(value: object) -> bool:
    """True for a positive int that is not a bool."""
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


def _is_api_iterable(units: object) -> bool:
    """True for an iterable of apis: not text, not a mapping (S144-T-2738)."""
    if isinstance(units, (str, bytes, bytearray, Mapping)):
        return False
    return isinstance(units, Iterable)


def unit_family(name: object) -> str:
    """Return a display name's unit family: lower case, "(Variant)" left out."""
    if not isinstance(name, str):
        return ""
    return _VARIANT_RE.sub("", name).strip().lower()


def trait_tiers(setdata: comps.SetData) -> dict:
    """Map each trait to its distinct breakpoints >= MIN_TIER, ascending.

    A trait with no such breakpoint is left out; {} for a non-SetData.
    """
    if not isinstance(setdata, comps.SetData):
        return {}
    out = {}
    for trait in sorted(setdata.trait_breakpoints):
        bps = setdata.trait_breakpoints[trait]
        tiers = tuple(sorted({b for b in bps if isinstance(b, int) and b >= MIN_TIER}))
        if tiers:
            out[trait] = tiers
    return out


def has_trait_data(setdata: comps.SetData) -> bool:
    """Return True when the set data has a breakpoint the solver can target."""
    return isinstance(setdata, comps.SetData) and bool(trait_tiers(setdata))


def _roster(setdata: comps.SetData) -> list:
    out = []
    for api in sorted(setdata.units):
        info = setdata.units[api]
        cost = info.cost
        if not isinstance(cost, int) or not MIN_COST <= cost <= MAX_COST:
            continue
        # s182 C4c: a unit the set data marks off the shop (a cost-7 unlock
        # unit, a form) is never placed; None (unknown) stays eligible, so
        # monster-type units that ARE bought (Set 18 Riftbeasts) stay in.
        if info.shop is False:
            continue
        family = unit_family(info.name) or api.lower()
        out.append(_Cand(api=api, family=family, cost=cost,
                         traits=frozenset(info.traits)))
    return out


def _reached(tiers: tuple, count: int) -> int:
    return sum(1 for b in tiers if b <= count)


# A board under construction: its units, families, trait counts and how many
# units of the top cost it holds.
class _Board:
    def __init__(self, tiers: Mapping) -> None:
        self.tiers = tiers
        self.units: list = []
        self.families: set = set()
        self.counts: Counter = Counter()
        self.top_cost = 0

    def admits(self, cand: _Cand) -> bool:
        if cand.family in self.families:
            return False
        return cand.cost < MAX_COST or self.top_cost < MAX_TOP_COST_UNITS

    def add(self, cand: _Cand) -> None:
        self.units.append(cand)
        self.families.add(cand.family)
        self.counts.update(t for t in cand.traits if t in self.tiers)
        self.top_cost += cand.cost >= MAX_COST

    def gain_key(self, cand: _Cand) -> tuple:
        mine = [t for t in cand.traits if t in self.tiers]
        counts, tiers = self.counts, self.tiers
        gain = sum(_reached(tiers[t], counts[t] + 1) - _reached(tiers[t], counts[t])
                   for t in mine)
        progress = sum(1 for t in mine if 0 < counts[t] < tiers[t][-1])
        return (-gain, -progress, -cand.cost, cand.api)

    def weight(self) -> int:
        return sum(_reached(self.tiers[t], n) for t, n in self.counts.items())


def _seed(trait: str, roster: list, board: _Board, board_size: int) -> None:
    holders = [c for c in roster if trait in c.traits]
    families = {c.family for c in holders}
    tiers = board.tiers[trait]
    reachable = [b for b in tiers if b <= min(board_size, len(families))]
    if not reachable:
        return
    for cand in sorted(holders, key=lambda c: (-c.cost, c.api)):
        if board.counts[trait] >= reachable[-1]:
            break
        if board.admits(cand):
            board.add(cand)


def _fill(board: _Board, roster: list, board_size: int) -> None:
    while len(board.units) < board_size:
        best, best_key = None, None
        for cand in roster:
            if not board.admits(cand):
                continue
            key = board.gain_key(cand)
            if best_key is None or key < best_key:
                best, best_key = cand, key
        if best is None:
            break
        board.add(best)


def trait_targets(units: Iterable, setdata: comps.SetData,
                  primary_trait: str | None = None) -> list:
    """Return [{trait, count, breakpoint}] for the traits a board reaches.

    Only breakpoints >= MIN_TIER count. count = distinct unit families holding
    the trait; breakpoint = the highest one reached. Order: the primary trait
    first, then count desc, breakpoint desc, name. units = any iterable of
    apis; text, a mapping, a non-iterable or a non-SetData answers [].
    """
    if not isinstance(setdata, comps.SetData) or not _is_api_iterable(units):
        return []
    tiers = trait_tiers(setdata)
    holders: dict = {}
    for api in units:
        info = setdata.units.get(api) if isinstance(api, str) else None
        if info is None:
            continue
        family = unit_family(info.name) or api.lower()
        for trait in info.traits:
            if trait in tiers:
                holders.setdefault(trait, set()).add(family)
    rows = []
    for trait, fams in holders.items():
        reached = [b for b in tiers[trait] if b <= len(fams)]
        if reached:
            rows.append({"trait": trait, "count": len(fams), "breakpoint": reached[-1]})
    rows.sort(key=lambda r: (r["trait"] != primary_trait, -r["count"],
                             -r["breakpoint"], r["trait"]))
    return rows


def _solve_trait(trait: str, roster: list, all_tiers: Mapping, board_size: int,
                 setdata: comps.SetData) -> dict | None:
    board = _Board(all_tiers)
    tiers = board.tiers[trait]
    _seed(trait, roster, board, board_size)
    primary_tiers = _reached(tiers, board.counts[trait])
    if primary_tiers == 0:
        return None
    _fill(board, roster, board_size)
    if len(board.units) != board_size:
        return None
    costs = sum(c.cost for c in board.units)
    score = board.weight() + PRIMARY_WEIGHT * primary_tiers + COST_WEIGHT * costs
    carry = min((c for c in board.units if trait in c.traits),
                key=lambda c: (-c.cost, c.api))
    units = [c.api for c in sorted(board.units, key=lambda c: (c.cost, c.api))]
    return {"units": units, "primary_trait": trait, "carry": carry.api,
            "trait_targets": trait_targets(units, setdata, trait),
            "score": float(round(score, SCORE_DIGITS))}


def solve(setdata: comps.SetData, *, board_size: int = BOARD_SIZE,
          limit: int = SOLVER_LIMIT) -> list[dict]:
    """Return up to `limit` UNTESTED comps of exactly `board_size` shop units.

    [] when the set data carries no breakpoint >= MIN_TIER, or when
    board_size or limit is not a positive int (a bool is not one).
    """
    if not (isinstance(setdata, comps.SetData) and _is_count(board_size)
            and _is_count(limit)):
        return []
    roster = _roster(setdata)
    all_tiers = trait_tiers(setdata)
    found = []
    for trait in all_tiers:  # name order
        comp = _solve_trait(trait, roster, all_tiers, board_size, setdata)
        if comp is not None:
            found.append(comp)
    found.sort(key=lambda c: (-c["score"], sorted(c["units"])))
    kept: list = []
    for comp in found:
        if all(comps.jaccard(comp["units"], k["units"]) < DEDUPE_JACCARD
               for k in kept):
            kept.append(comp)
        if len(kept) >= limit:
            break
    return kept
