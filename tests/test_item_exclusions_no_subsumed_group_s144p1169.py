"""Every multi-item exclusion group blocks a pair no other group blocks (S144-P-1169).

``item_advisor.is_redundant`` walks every group in ``data/item_exclusions.json``
and calls a candidate redundant when ANY group holding it also holds an owned
item, unless the owned item is in the candidate's hand-table recipe or sits
earlier in an ``upgrade_chain`` group. A pair is therefore redundant when the
union of the groups blocks it, so a group whose every blocked pair another
group also blocks changes no answer; only its rule text is read, by no code.

Measured on HEAD data before this slice: "tear_to_archangel_paths" (a
non-chain group of Archangel's Staff, Seraph's Embrace, Manamune and
Muramana) blocked 12 ordered pairs, and "tear_built" (a non-chain group of
those four plus Winter's Approach and Fimbulwinter) blocked all 12. Its rule
("Owning either AP variant makes AD variant redundant and vice versa") also
undersold what a non-chain group does (it blocks AP against AP too). Every
other multi-item group blocked at least one pair of its own.

Decision (S144-P-1169, adjudicated in the lane, alternatives in the cycle
report): the group goes, and this guard keeps any future group from being a
no-op. One-item groups block no pair by construction - ``is_redundant``
answers "already owned" before reading any group - so they are outside this
guard; S144-P-1170 dropped the three Doran's groups and
tests/test_item_exclusions_single_item_s144p1170.py refuses any new one.
"""
from __future__ import annotations

import itertools
import json
from pathlib import Path

import pytest

import item_advisor as ia

ROOT = Path(__file__).resolve().parents[1]
_EXCLUSIONS = ROOT / "data" / "item_exclusions.json"
_REMOVED = "tear_to_archangel_paths"
_TEAR_FOUR = ("Archangel's Staff", "Seraph's Embrace", "Manamune", "Muramana")
_TEAR = "Tear of the Goddess"


@pytest.fixture(autouse=True)
def _fresh_cache():
    ia._EXCLUSIONS_CACHE = None
    yield
    ia._EXCLUSIONS_CACHE = None


def _groups() -> dict:
    raw = json.loads(_EXCLUSIONS.read_text(encoding="utf-8"))
    return {k: v for k, v in raw.items()
            if not k.startswith("_") and isinstance(v, dict)}


def _recipe_parts(name: str) -> set:
    item_def = ia.ITEMS.get(name) or ia.COMPONENTS.get(name) or {}
    return {ia._norm(p) for p in item_def.get("from", [])}


def _blocked_pairs(group: dict) -> set:
    """(owned, candidate) display-name pairs this one group blocks."""
    items = list(group["items"])
    lowered = [ia._norm(n) for n in items]
    out = set()
    for owned, cand in itertools.permutations(items, 2):
        if ia._norm(owned) in _recipe_parts(cand):
            continue
        if (group.get("upgrade_chain")
                and lowered.index(ia._norm(cand)) > lowered.index(ia._norm(owned))):
            continue
        out.add((owned, cand))
    return out


def _per_group() -> dict:
    per = {k: _blocked_pairs(g) for k, g in _groups().items()
           if len(g.get("items", [])) >= 2}
    # Anchor: an empty or tiny table would make the guard vacuous.
    assert len(per) >= 20, sorted(per)
    return per


def test_the_per_group_reading_matches_is_redundant():
    """The guard's pair reading is is_redundant's own: over every ordered pair
    of names any group holds, a pair is redundant exactly when some group
    blocks it."""
    per = _per_group()
    union = set().union(*per.values())
    names = sorted({n for g in _groups().values() for n in g["items"]})
    checked = 0
    for owned, cand in itertools.permutations(names, 2):
        redundant, why = ia.is_redundant(cand, [owned])
        assert redundant == ((owned, cand) in union), (owned, cand, why)
        checked += 1
    assert checked > 1000, checked
    assert len(union) > 400, len(union)


def test_every_multi_item_group_blocks_a_pair_of_its_own():
    per = _per_group()
    subsumed = {}
    for key, pairs in per.items():
        others = set().union(*(p for k, p in per.items() if k != key))
        if not pairs - others:
            subsumed[key] = len(pairs)
    assert not subsumed, (
        f"groups whose every blocked pair another group already blocks "
        f"(group: pairs): {subsumed}")


def test_the_subsumed_tear_group_is_gone():
    assert _REMOVED not in _groups()


@pytest.mark.parametrize(("owned", "cand"), list(itertools.permutations(_TEAR_FOUR, 2)))
def test_a_second_tear_item_stays_redundant(owned, cand):
    redundant, why = ia.is_redundant(cand, [owned])
    assert redundant, (owned, cand)
    assert why.startswith("tear_built:"), why


@pytest.mark.parametrize("cand", ["Archangel's Staff", "Manamune"])
def test_an_owned_tear_still_upgrades(cand):
    assert ia.is_redundant(cand, [_TEAR]) == (False, "")
