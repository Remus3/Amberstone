"""
tft/tft_roll_odds.py
Deterministic TFT shop-hit probability. No LLM, no network, no third-party
dependency - stdlib only.

WHY THIS EXISTS
---------------
"Should I roll?" is currently answered by formatting the tier-odds table into
prompt TEXT (the "Roll odds at Lv.." lines of tft_coach_engine._build_prompt)
and letting Haiku read it out loud. The table alone cannot answer the question: the number a player needs is
not "3-cost odds are 33 percent", it is "what are the odds I see my unit in
this shop, given how contested it is". That is arithmetic, so it belongs here
and not in a token budget.

THE MODEL
---------
A shop rolls SHOP_SLOTS independent slots. Each slot:
  1. picks a COST c with probability tier_odds[level][c];
  2. then picks uniformly at random from the copies of cost c still in the
     shared pool.

So for a single slot, with T copies of the target unit and C total copies of
that cost still in the pool:

    p_slot = tier_odds[level][cost] * T / C

and over independent slots:

    p_shop = 1 - (1 - p_slot) ** slots

Slots are treated as independent draws from the pool. That is the standard
model and the error is negligible while C >> slots (C is in the hundreds even
late); it is stated here rather than hidden because it IS an approximation.

Pool arithmetic:
    C = pool_sizes[cost] * units_per_cost[cost] - cost_copies_taken
    T = pool_sizes[cost]                        - target_copies_taken
where *_taken counts every copy removed from the shared pool by ANY player
(bought, benched, on a board, or upgraded), including your own.

STALENESS
---------
The constants this module reads may be WRONG - see constants_health() and
tests/test_tft_constants_staleness.py. The math here is correct for whatever
the constants say; it does not silently repair them. Source of truth for tier
odds and pool sizes is the in-client display, which is live-gated.

CONTRACT (s144 true-audit, S144-T-1406..1411)
---------------------------------------------
- A table entry the math cannot use (a tier-odds value that is not a finite
  number in [0, 1], a pool size or unit count that is not a non-negative int,
  a missing UNITS_PER_COST cost, a non-mapping table or row) is a ValueError
  naming the table and key - never a clamp to a fabricated 1.0 or 0.0, never
  a raw KeyError (tft/engine/recommend._odds catches ValueError only).
- A caller argument of the wrong TYPE (bool, float, None or str copies /
  slots, non-number confidence, bool level / cost) is a TypeError naming it;
  a negative count or an out-of-range confidence stays a ValueError.
- SetConstants holds read-only snapshots of its tables, so no caller can
  rewrite a data module's TIER_ODDS through it.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from types import MappingProxyType, ModuleType
from typing import Any, Mapping

__all__ = [
    "SHOP_SLOTS",
    "SetConstants",
    "constants_health",
    "default_constants",
    "expected_copies_per_shop",
    "load_constants",
    "remaining_pool",
    "rolls_for_confidence",
    "shop_hit_probability",
    "slot_probability",
]

SHOP_SLOTS = 5


@dataclass(frozen=True)
class SetConstants:
    """One TFT set's roll constants, plus how much they can be trusted."""

    source: str
    set_number: int
    verified_in_client: bool
    tier_odds: Mapping[int, Mapping[int, float]]
    pool_sizes: Mapping[int, int]
    units_per_cost: Mapping[int, int] | None

    def __post_init__(self) -> None:
        """Freeze every table into a read-only view."""
        # S144-T-1410: snapshot every table into a read-only view. A data
        # module's dicts used to be handed out by reference, so a caller that
        # mutated consts.tier_odds rewrote tft_data.TIER_ODDS process-wide.
        # A non-mapping value is left as is: _tables() reports it.
        for name in ("tier_odds", "pool_sizes", "units_per_cost"):
            value = getattr(self, name)
            if isinstance(value, Mapping):
                object.__setattr__(self, name, _frozen(value))

    # A mappingproxy cannot be pickled or deep-copied, which a plain-dict
    # SetConstants could. copy, deepcopy and pickle all go through
    # __reduce__, which rebuilds the bundle (and re-freezes it) from plain dicts.
    def __reduce__(self) -> tuple:
        """Rebuild the bundle from plain dicts for copy, deepcopy and pickle."""
        return (type(self), (self.source, self.set_number, self.verified_in_client,
                             _thawed(self.tier_odds), _thawed(self.pool_sizes),
                             _thawed(self.units_per_cost)))

    @property
    def complete(self) -> bool:
        """False when the module is missing a table the odds math needs."""
        return bool(self.tier_odds and self.pool_sizes and self.units_per_cost)


def _frozen(table: Mapping) -> Mapping:
    """Return a read-only copy of a table, one level of mapping rows deep."""
    rows = {k: MappingProxyType(dict(v)) if isinstance(v, Mapping) else v for k, v in table.items()}
    return MappingProxyType(rows)


def _thawed(table: Any) -> Any:
    """Return plain-dict copies of a frozen table (anything else unchanged)."""
    if not isinstance(table, Mapping):
        return table
    return {k: dict(v) if isinstance(v, Mapping) else v for k, v in table.items()}


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _count_arg(name: str, value: Any) -> int:
    """Return a caller-supplied count: a plain int (never bool, float or None), >= 0."""
    if not _is_int(value):
        msg = f"{name} must be an int, got {type(value).__name__}"
        raise TypeError(msg)
    if value < 0:
        msg = "copies taken cannot be negative" if name.endswith("_taken") else f"{name} cannot be negative"
        raise ValueError(msg)
    return value


def load_constants(module: ModuleType) -> SetConstants:
    """Build a SetConstants from a TFT data module (tft_data / tft_pbe_data).

    A module missing UNITS_PER_COST yields units_per_cost=None rather than a
    guess; probability calls against it then raise. Inventing that table would
    be exactly the silent third-party correction this slice must not make.
    """
    return SetConstants(
        source=getattr(module, "__name__", repr(module)),
        set_number=getattr(module, "CONSTANTS_SET", -1),
        verified_in_client=bool(getattr(module, "CONSTANTS_SET_VERIFIED", False)),
        tier_odds=getattr(module, "TIER_ODDS", {}),
        pool_sizes=getattr(module, "POOL_SIZES", {}),
        units_per_cost=getattr(module, "UNITS_PER_COST", None),
    )


def default_constants() -> SetConstants:
    """The only COMPLETE bundle in the repo today, for tft_data.CONSTANTS_SET.

    That is not a preference, it is the measured state: tft_pbe_data.py (the
    Set 17 module) ships no UNITS_PER_COST, so it cannot answer a pool
    question at all. constants_health() reports this.
    """
    from tft import tft_data

    return load_constants(tft_data)


def _tables(consts: SetConstants | None) -> SetConstants:
    c = consts if consts is not None else default_constants()
    if not isinstance(c, SetConstants):
        msg = f"consts must be a SetConstants, got {type(c).__name__}"
        raise TypeError(msg)
    tables = (("TIER_ODDS", c.tier_odds), ("POOL_SIZES", c.pool_sizes), ("UNITS_PER_COST", c.units_per_cost))
    for name, table in tables:
        if table is not None and not isinstance(table, Mapping):
            msg = f"{c.source} {name} is a {type(table).__name__}, not a mapping"
            raise ValueError(msg)
    if not c.complete:
        raise ValueError(
            f"{c.source} cannot answer roll odds: missing "
            + ", ".join(
                n
                for n, v in (
                    ("TIER_ODDS", c.tier_odds),
                    ("POOL_SIZES", c.pool_sizes),
                    ("UNITS_PER_COST", c.units_per_cost),
                )
                if not v
            )
        )
    return c


def _validate(level: int, cost: int, consts: SetConstants) -> None:
    # bool hashes equal to 1 / 0, so True would silently read level 1.
    for name, value in (("level", level), ("cost", cost)):
        if isinstance(value, bool):
            msg = f"{name} must be an int, got bool"
            raise TypeError(msg)
    if level not in consts.tier_odds:
        raise ValueError(
            f"level {level} not in {consts.source} TIER_ODDS "
            f"(have {sorted(consts.tier_odds)})"
        )
    if cost not in consts.pool_sizes:
        raise ValueError(
            f"cost {cost} not in {consts.source} POOL_SIZES "
            f"(have {sorted(consts.pool_sizes)})"
        )


def _tier_odds(level: int, cost: int, consts: SetConstants) -> float:
    """Return TIER_ODDS[level][cost] as a probability, 0.0 when the row omits cost."""
    # S144-T-1406: a NaN, inf or percent-scaled (33) entry used to pass straight
    # into the final clamp, which turned it into a CERTAIN shop (1.0).
    row = consts.tier_odds[level]
    if not isinstance(row, Mapping):
        msg = f"{consts.source} TIER_ODDS[{level}] is a {type(row).__name__}, not a mapping"
        raise ValueError(msg)
    value = row.get(cost, 0.0)
    number = isinstance(value, (int, float)) and not isinstance(value, bool)
    if not number or not math.isfinite(value) or not 0.0 <= value <= 1.0:
        msg = f"{consts.source} TIER_ODDS[{level}][{cost}] = {value!r:.40} is not a probability in [0, 1]"
        raise ValueError(msg)
    return float(value)


def _pool_entry(name: str, table: Mapping, cost: int, source: str) -> int:
    """Return POOL_SIZES / UNITS_PER_COST[cost] as a non-negative int (S144-T-1408)."""
    if cost not in table:
        msg = f"cost {cost} not in {source} {name} (have {sorted(table)})"
        raise ValueError(msg)
    value = table[cost]
    if not _is_int(value) or value < 0:
        msg = f"{source} {name}[{cost}] = {value!r:.40} is not a non-negative int"
        raise ValueError(msg)
    return value


def remaining_pool(
    cost: int,
    *,
    target_copies_taken: int = 0,
    cost_copies_taken: int = 0,
    consts: SetConstants | None = None,
) -> tuple[int, int]:
    """(copies of the target unit left, total copies of that cost left).

    Both are floored at 0. Over-reporting removals cannot make a pool
    negative, it just makes the odds zero.
    """
    target_copies_taken = _count_arg("target_copies_taken", target_copies_taken)
    cost_copies_taken = _count_arg("cost_copies_taken", cost_copies_taken)
    c = _tables(consts)
    if isinstance(cost, bool):
        msg = "cost must be an int, got bool"
        raise TypeError(msg)
    per_unit = _pool_entry("POOL_SIZES", c.pool_sizes, cost, c.source)
    assert c.units_per_cost is not None  # guaranteed by _tables
    units = _pool_entry("UNITS_PER_COST", c.units_per_cost, cost, c.source)
    total = per_unit * units
    return max(0, per_unit - target_copies_taken), max(0, total - cost_copies_taken)


def slot_probability(
    level: int,
    cost: int,
    *,
    target_copies_taken: int = 0,
    cost_copies_taken: int = 0,
    consts: SetConstants | None = None,
) -> float:
    """Probability that ONE shop slot shows the target unit. In [0, 1]."""
    # Counts first, so a bad count fails the same way on a 0-odds cost.
    _count_arg("target_copies_taken", target_copies_taken)
    _count_arg("cost_copies_taken", cost_copies_taken)
    c = _tables(consts)
    _validate(level, cost, c)
    odds = _tier_odds(level, cost, c)
    if odds <= 0.0:
        return 0.0
    target_left, cost_left = remaining_pool(
        cost,
        target_copies_taken=target_copies_taken,
        cost_copies_taken=cost_copies_taken,
        consts=c,
    )
    if cost_left <= 0 or target_left <= 0:
        return 0.0
    # A target copy is by definition still in the cost pool, so a caller who
    # under-reports cost removals cannot be allowed to push the share past 1.
    share = min(1.0, target_left / cost_left)
    return max(0.0, min(1.0, odds * share))


def shop_hit_probability(
    level: int,
    cost: int,
    *,
    target_copies_taken: int = 0,
    cost_copies_taken: int = 0,
    slots: int = SHOP_SLOTS,
    consts: SetConstants | None = None,
) -> float:
    """Probability of AT LEAST ONE copy of the target in a fresh shop."""
    slots = _count_arg("slots", slots)
    p = slot_probability(
        level,
        cost,
        target_copies_taken=target_copies_taken,
        cost_copies_taken=cost_copies_taken,
        consts=consts,
    )
    return _hit_within(p, slots)


def _hit_within(p: float, n: int) -> float:
    """Return 1 - (1 - p) ** n, computed without losing a small p."""
    # S144-T-1407: the naive form rounds 1 - p to 1.0 once p drops below about
    # 1e-16, so a reachable unit read 0.0 ("unreachable"). log1p / expm1 keep it.
    if p <= 0.0 or n == 0:
        return 0.0
    if p >= 1.0:
        return 1.0
    return max(0.0, min(1.0, -math.expm1(n * math.log1p(-p))))


def expected_copies_per_shop(
    level: int,
    cost: int,
    *,
    target_copies_taken: int = 0,
    cost_copies_taken: int = 0,
    slots: int = SHOP_SLOTS,
    consts: SetConstants | None = None,
) -> float:
    """Expected number of target copies in a fresh shop (may exceed 1)."""
    slots = _count_arg("slots", slots)
    return slots * slot_probability(
        level,
        cost,
        target_copies_taken=target_copies_taken,
        cost_copies_taken=cost_copies_taken,
        consts=consts,
    )


def rolls_for_confidence(
    level: int,
    cost: int,
    *,
    confidence: float = 0.5,
    target_copies_taken: int = 0,
    cost_copies_taken: int = 0,
    slots: int = SHOP_SLOTS,
    consts: SetConstants | None = None,
) -> int | None:
    """Fewest shops to hit the target with probability >= confidence.

    None when the target is unreachable (odds 0), and when the odds are so
    small that the count overflows a float (no finite answer). Assumes the pool
    does not move between rolls, which is the optimistic direction: other
    players contest during a rolldown, so treat this as a floor.
    """
    if not isinstance(confidence, (int, float)) or isinstance(confidence, bool):
        msg = f"confidence must be a number, got {type(confidence).__name__}"
        raise TypeError(msg)
    if not 0.0 <= confidence < 1.0:
        raise ValueError("confidence must be in [0, 1)")
    p = shop_hit_probability(
        level,
        cost,
        target_copies_taken=target_copies_taken,
        cost_copies_taken=cost_copies_taken,
        slots=slots,
        consts=consts,
    )
    if p <= 0.0:
        return None
    if confidence <= 0.0:
        return 0
    if p >= 1.0:
        return 1
    # S144-T-1407: log1p keeps a small p nonzero (log(1 - p) was 0.0 there).
    estimate = math.log1p(-confidence) / math.log1p(-p)
    if not math.isfinite(estimate):
        return None
    n = max(1, math.ceil(estimate))
    # The float ratio can land one step off an exact boundary; settle it
    # against the same hit function shop_hit_probability uses.
    for _ in range(4):
        if _hit_within(p, n) < confidence:
            n += 1
        elif n > 1 and _hit_within(p, n - 1) >= confidence:
            n -= 1
        else:
            break
    return n


def constants_health(lane_set: int | None = None) -> dict:
    """Report how stale / unverifiable the TFT roll constants are.

    lane_set defaults to the set the TFT lane resolves to (tft/tft_set.py:
    live set id, then RC_TFT_SET, then the newest ingested set - RM-840;
    it was the "_set" of a hard-wired tft_set17_meta.json before).
    Returns a plain dict so a test can pin it and a caller can render it.
    """
    from tft import tft_data, tft_pbe_data, tft_set

    if lane_set is None:
        lane_set = tft_set.resolve_set()
    # S144-T-1411: "18" or 18.0 never equals a module's int CONSTANTS_SET, so
    # a non-int lane_set reported every module STALE against its own set.
    if not _is_int(lane_set):
        msg = f"lane_set must be an int, got {type(lane_set).__name__}"
        raise TypeError(msg)

    modules = [load_constants(m) for m in (tft_data, tft_pbe_data)]
    report = {
        "lane_set": lane_set,
        "modules": {},
        "problems": [],
    }
    for c in modules:
        report["modules"][c.source] = {
            "declared_set": c.set_number,
            "verified_in_client": c.verified_in_client,
            "complete": c.complete,
            "missing": [
                n
                for n, v in (
                    ("TIER_ODDS", c.tier_odds),
                    ("POOL_SIZES", c.pool_sizes),
                    ("UNITS_PER_COST", c.units_per_cost),
                )
                if not v
            ],
        }
        if c.set_number != lane_set:
            report["problems"].append(
                f"{c.source} declares set {c.set_number} but the lane is on "
                f"set {lane_set}: its constants are STALE"
            )
        if not c.verified_in_client:
            report["problems"].append(
                f"{c.source} is not in-client verified (live-gated)"
            )
        if not c.complete:
            report["problems"].append(
                f"{c.source} cannot answer roll odds, missing: "
                + ", ".join(report["modules"][c.source]["missing"])
            )

    a, b = modules
    # Two EMPTY tables are "missing" (reported above), not "copied".
    if a.set_number != b.set_number:
        if a.tier_odds and dict(a.tier_odds) == dict(b.tier_odds):
            report["problems"].append(
                f"{a.source} (set {a.set_number}) and {b.source} "
                f"(set {b.set_number}) ship IDENTICAL TIER_ODDS - copied, "
                "not re-derived"
            )
        if a.pool_sizes and dict(a.pool_sizes) == dict(b.pool_sizes):
            report["problems"].append(
                f"{a.source} (set {a.set_number}) and {b.source} "
                f"(set {b.set_number}) ship IDENTICAL POOL_SIZES - copied, "
                "not re-derived"
            )
    return report
