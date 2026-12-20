"""recharge_ledger.py - time-step charge-availability ledger (item 232).

Answers: "how many casts of a charge-bearing ability are available over a
window of T seconds" using a greedy model.

Greedy model: enter the fight with a full charge pool (max_charges). As the
fight progresses each recharge_s seconds restores one charge. You cast
immediately whenever charges are available, so over window T you accumulate
charges_at_start + floor(T / recharge_s) total casts. The simultaneous-burst
cap (max_charges) binds only on a single instant, not on the running total.

Source resolution priority:
  1. CDragon spell_ammo (slot-keyed, authoritative: 24 slots on 22 champions).
  2. Wiki ability_recharge (name-keyed cross-source). At 16.24.1 it returns a
     per-rank list for 13 slots, all of which CDragon has; Taric Q, the one slot
     CDragon lacks, is a bare number the accessor refuses. No production caller
     passes ability_name, so this source is never reached live.
  3. "none" when neither source provides data for the given champion/slot.

The module is self-contained. Do NOT edit __init__.py or ENGINE_VERSION when
adding this file.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

# _DEFAULT_RANK_IS_MAX = True
# When rank is None or exceeds the array length, _clamp_rank returns the last
# index (fully-leveled max rank). This is the conservative model: max-rank
# gives the fastest recharge cadence and highest max charges, producing the
# most-favourable cast estimate. Callers can pass an explicit rank to get a
# rank-specific ledger.


def _clamp_rank(rank: int | None, length: int) -> int:
    """Clamp rank to a valid array index.

    rank=None or rank >= length -> last index (max rank, fully leveled).
    rank < 0 -> also last index (sentinel for fully-leveled).
    rank in [0, length-1] -> rank unchanged.
    Mirrors mana_sim._clamp_rank semantics (item 231).
    """
    if length <= 0:
        return 0
    if rank is None or rank < 0:
        return length - 1
    return max(0, min(rank, length - 1))


@dataclass(frozen=True)
class RechargeLedger:
    """Charge-availability ledger for one champion/slot over a fight window."""

    champion: str
    slot: str
    source: str           # "cdragon" | "wiki" | "none"
    recharge_s: float     # seconds per charge at the resolved rank
    max_charges: float    # maximum simultaneous charges at resolved rank
    charges_at_start: float  # charges entering the fight (== max_charges)
    window_s: float       # fight window in seconds
    recharges_in_window: int  # floor(window_s / recharge_s)
    total_casts_available: float  # charges_at_start + recharges_in_window


def _window(window_s) -> float:
    """Read a fight window: a finite number >= 0, else 0.0. Never raises.

    S144-D-531 / S144-D-532: a window that does not parse ("abc", None, an
    int too large for a float) used to raise out of this fail-soft module,
    and a NaN / +inf one turned a real charge slot into source "none". Each
    now gets the "no window" read a negative window always got. A bool is
    not a window.
    """
    if isinstance(window_s, bool):
        return 0.0
    try:
        value = float(window_s)
    except (TypeError, ValueError, OverflowError):
        return 0.0
    if not math.isfinite(value) or value < 0:
        return 0.0
    return value


def _none_ledger(champion: str, slot: str, window_s: float) -> RechargeLedger:
    """Return a zero ledger for when no charge data is available."""
    return RechargeLedger(
        champion=champion,
        slot=slot,
        source="none",
        recharge_s=0.0,
        max_charges=0.0,
        charges_at_start=0.0,
        window_s=round(_window(window_s), 3),
        recharges_in_window=0,
        total_casts_available=0.0,
    )


def compute_recharge_ledger(
    snapshot,
    champion: str,
    slot: str,
    window_s: float,
    rank: int | None = None,
    ability_name: str | None = None,
) -> RechargeLedger:
    """Compute a charge-availability ledger for champion/slot over window_s.

    Parameters
    ----------
    snapshot : DataSnapshot
        Live data snapshot (provides spell_ammo and ability_recharge).
    champion : str
        Champion ID (DDragon key, e.g. "Vi", "Caitlyn").
    slot : str
        Ability slot: "Q", "W", "E", or "R".
    window_s : float
        Fight window in seconds. Anything that is not a finite number >= 0
        (negative, NaN, inf, a bool, unparseable) reads as 0.0.
    rank : int | None
        0-based ability rank. None -> last index (max rank, fully leveled).
        Negative -> also last index. Any other type (a bool, a float, a
        string) returns the "none" ledger.
    ability_name : str | None
        Wiki ability name fragment (the part after "Champion/" in the page
        title key). Used only as a fallback when CDragon has no ammo data for
        this slot. Example: "Void Rift" for Vel'Koz W.

    Returns
    -------
    RechargeLedger
        Frozen dataclass with the resolved ledger. Returns a "none" ledger
        (source="none", all zeros) if no charge data is found, if the
        CDragon max at the resolved rank is a finite number <= 0 (no charge
        model at that rank - mana_sim._ammo_slot_state parity), if the
        recharge at the resolved rank is not a finite number above 0.000,
        or on any error. Every float in a returned ledger is finite: a
        window whose recharge count or total overflows a float reads as
        0.0, like an inf window.

    """
    window_s = _window(window_s)
    # S144-D-533: a bool is an int subclass, so True silently indexed rank 1
    # and a NaN rank fell through min/max to index 0.
    if rank is not None and (isinstance(rank, bool) or not isinstance(rank, int)):
        return _none_ledger(champion, slot, window_s)
    try:

        source: str = "none"
        recharge_arr: list | None = None
        max_charges: float = 0.0

        # Priority 1: CDragon spell_ammo (slot-keyed, authoritative).
        ammo = snapshot.spell_ammo(champion, slot)
        if ammo is not None:
            raw_recharge = ammo.get("recharge")
            if raw_recharge and isinstance(raw_recharge, list) and any(raw_recharge):
                source = "cdragon"
                recharge_arr = raw_recharge
                raw_max = ammo.get("max")
                if raw_max and isinstance(raw_max, list) and raw_max:
                    idx_m = _clamp_rank(rank, len(raw_max))
                    # S144-D-534: a NaN / inf / bool max reads as malformed
                    # (1.0); a finite max <= 0 is no charge model at all.
                    entry = raw_max[idx_m]
                    try:
                        max_charges = float(entry)
                    except (TypeError, ValueError, IndexError, OverflowError):
                        max_charges = 1.0
                    if isinstance(entry, bool) or not math.isfinite(max_charges):
                        max_charges = 1.0
                    elif round(max_charges, 2) <= 0:
                        return _none_ledger(champion, slot, window_s)
                else:
                    max_charges = 1.0

        # Priority 2: wiki ability_recharge (name-keyed, supplementary).
        if source == "none" and ability_name is not None:
            wiki_rr = snapshot.ability_recharge(champion, ability_name)
            if wiki_rr and isinstance(wiki_rr, list):
                source = "wiki"
                recharge_arr = wiki_rr
                max_charges = 1.0  # wiki has no max field

        if source == "none" or recharge_arr is None:
            return _none_ledger(champion, slot, window_s)

        # Resolve rank index into the chosen recharge array.
        idx = _clamp_rank(rank, len(recharge_arr))
        if isinstance(recharge_arr[idx], bool):
            return _none_ledger(champion, slot, window_s)
        try:
            recharge_s = float(recharge_arr[idx])
        except (TypeError, ValueError, IndexError, OverflowError):
            return _none_ledger(champion, slot, window_s)

        # S144-D-537: an inf entry ("inf" too) leaked recharge_s=inf into
        # the /v2/fight-report reply as a bare Infinity token; NaN, -inf and
        # an entry that rounds to 0.000 reached "none" only by raising.
        if not math.isfinite(recharge_s) or round(recharge_s, 3) <= 0:
            return _none_ledger(champion, slot, window_s)

        recharge_s = round(recharge_s, 3)
        max_charges = round(max_charges, 2)
        charges_at_start = max_charges

        recharge_count = window_s // recharge_s
        total = charges_at_start + recharge_count
        # S144-D-538 / S144-D-539: a count or total a float cannot hold is
        # an uncountable window, read like an inf window (S144-D-532), so
        # the slot keeps its source instead of raising into "none" or
        # summing to inf.
        if not math.isfinite(total):
            window_s = 0.0
            recharge_count = 0.0
            total = charges_at_start

        recharges_in_window: int = int(recharge_count)
        total_casts_available: float = round(total, 2)

        return RechargeLedger(
            champion=champion,
            slot=slot,
            source=source,
            recharge_s=recharge_s,
            max_charges=max_charges,
            charges_at_start=charges_at_start,
            window_s=round(window_s, 3),
            recharges_in_window=recharges_in_window,
            total_casts_available=total_casts_available,
        )

    except Exception:  # fail-soft: any error returns a zero ledger
        return _none_ledger(champion, slot, window_s)
