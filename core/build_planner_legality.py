# arch: DS item-legality adapter - builds the relax recommender HARD predicate | section=coaching | frozen=no
"""core.build_planner_legality - DS item legality as an injectable predicate.

Adapter for core/build_planner/relax.py (P2-10). The relax recommender must not
import the DS engine (build_planner split-brain guard), so it takes patch/mode
legality as an injected ``legal(candidate) -> bool``. This module builds that
predicate from the SINGLE source of item legality - the DS pool filter
``agents.daemon_slayer.rank._filter_candidates`` (purchasable, non-coachable /
Ornn-masterwork / SR- and ARAM-exclude denies, per-mode ``maps`` legality,
alias dedup) - so no legality rule is duplicated here. An unrecognised mode
string therefore keeps the DS rule that every item is legal.

The candidate contract: a single item ``{"item_id": "3031"}`` or a
combination ``{"item_ids": [...]}``; a combination is legal only when it is
non-empty and EVERY member is legal. When both keys are present,
``item_ids`` decides. Anything else is illegal, and the predicate answers
False rather than raising (s144 true-audit cycle 420):

* a candidate whose real type is not a Mapping (None, a str, a list, a
  Mock with a spoofed ``__class__``);
* an ``item_ids`` whose real type is not a list / tuple / set / frozenset
  (a str is NOT split per character, a dict is NOT read through its keys,
  an iterator or generator is never consumed, a non-iterable never raises;
  a container subclass is read through the base type's iterator, so its own
  ``__iter__`` never runs);
* a member that is not a str or a non-bool int. A str or int subclass is read
  by VALUE through the base-type slot, so its own ``__str__`` / ``__hash__``
  / ``__eq__`` never run; any other type (float, bytes, None, a spoofed
  ``__class__``) is illegal without its ``__str__`` being called. An int too
  large to render as a decimal string is illegal.

A Mapping subclass (or a virtual one, via ``Mapping.register``) whose own
``__contains__`` / ``__getitem__`` raises or is missing is outside this
contract: that exception propagates.

``mode`` must be a str (a str subclass is read by value); anything else is a
TypeError at this boundary. Before, None or an int raised AttributeError deep
in the DS filter and bytes passed through as an unrecognised (allow-all) mode.

Lives OUTSIDE core/build_planner/ on purpose: the package must reach DS only
through injected callables.

ASCII only - use " - " for a clause break (repo hard rule).
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Callable, Optional

from agents.daemon_slayer.data_loader import canonical_mode
from agents.daemon_slayer.rank import _filter_candidates

# Real container types a combination may arrive in (subclasses included).
_COMBINATION_TYPES = (list, tuple, set, frozenset)


def _mode_str(mode) -> str:
    """``mode`` as a plain str, or TypeError for any non-str."""
    if not issubclass(type(mode), str):
        raise TypeError(
            f"mode must be a str, not {type(mode).__name__}")
    return str.__str__(mode)


def _member_id(member) -> Optional[str]:
    """One combination member / item_id as a plain str id, or None (illegal).

    Dispatches on the REAL type (``type(member)``), never ``isinstance``, so a
    spoofed ``__class__`` cannot route an arbitrary object into a base-type
    slot.
    """
    kind = type(member)
    if issubclass(kind, str):
        return str.__str__(member)
    if issubclass(kind, bool) or not issubclass(kind, int):
        return None
    try:
        return int.__repr__(member)
    except ValueError:  # past sys.get_int_max_str_digits - never a legal id
        return None


def _combination_members(raw) -> Optional[list]:
    """The members of an ``item_ids`` value, or None when it is not a
    combination container. A subclass is read through its BASE type's
    iterator, so an overridden ``__iter__`` never runs."""
    kind = type(raw)
    for base in _COMBINATION_TYPES:
        if issubclass(kind, base):
            return list(base.__iter__(raw))
    return None


def legal_item_ids(snapshot, mode: str, *,
                   champion_is_melee: bool = False) -> frozenset:
    """Every item id the DS pool filter admits for ``mode`` (components
    included, no budget, nothing owned). Raises TypeError for a non-str
    ``mode``."""
    rows = _filter_candidates(
        snapshot, canonical_mode(_mode_str(mode)), set(), None, True, None,
        champion_is_melee=champion_is_melee,
    )
    return frozenset(str(item_id) for item_id, _rec in rows)


def item_legality(snapshot, mode: str, *,
                  champion_is_melee: bool = False
                  ) -> Callable[[Mapping], bool]:
    """Return the relax HARD legality predicate for ``snapshot`` + ``mode``.

    Raises TypeError for a non-str ``mode`` (at build time, not per call).
    """
    legal_ids = legal_item_ids(snapshot, mode,
                               champion_is_melee=champion_is_melee)

    def legal(candidate: Mapping) -> bool:
        if not issubclass(type(candidate), Mapping):
            return False
        if "item_ids" in candidate:
            members = _combination_members(candidate["item_ids"])
            if members is None:
                return False
        elif "item_id" in candidate:
            members = [candidate["item_id"]]
        else:
            return False
        if not members:
            return False
        for member in members:
            item_id = _member_id(member)
            if item_id is None or item_id not in legal_ids:
                return False
        return True

    return legal
