"""No exclusion group holds fewer than two items (S144-P-1170).

``item_advisor.is_redundant`` answers "already owned" for a candidate the
player owns BEFORE it reads any group, and inside the group walk it skips an
owned item equal to the candidate. A one-item group can therefore never block
anything: its only member is the candidate, so no other owned member exists.

Measured on HEAD data before this slice: "doran_blade", "doran_ring" and
"doran_shield" each held one item under kind "soft", and their rule text
("Stacking 2x Doran's ... is rare") described a duplicate-copy rule that the
"already owned" branch already applies to every item. No code reads a group
key, a group's kind or its rule text outside ``item_advisor`` (which reads
kind into its cache and never consults it), so "soft" had no reader.

Decision (S144-P-1170, adjudicated in the lane, alternatives in the cycle
report): the three groups go, every group keeps two or more distinct items,
and every kind is one of the two the table's ``_meta`` documents. Not taken:
giving "soft" a reader (no consumer asks for one, and a second Doran's is
already never suggested), or keeping the groups as documentation (data that
reads as a rule and changes no answer is the drift S144-P-1169 removed).
"""
from __future__ import annotations

import itertools
import json
from pathlib import Path

import pytest

import item_advisor as ia

ROOT = Path(__file__).resolve().parents[1]
_EXCLUSIONS = ROOT / "data" / "item_exclusions.json"
_REMOVED = ("doran_blade", "doran_ring", "doran_shield")
_DORANS = ("Doran's Blade", "Doran's Ring", "Doran's Shield")
# The two kinds data/item_exclusions.json _meta.categories describes.
_KINDS = {"hard", "functional"}


@pytest.fixture(autouse=True)
def _fresh_cache():
    ia._EXCLUSIONS_CACHE = None
    yield
    ia._EXCLUSIONS_CACHE = None


def _raw() -> dict:
    return json.loads(_EXCLUSIONS.read_text(encoding="utf-8"))


def _groups() -> dict:
    return {k: v for k, v in _raw().items()
            if not k.startswith("_") and isinstance(v, dict)}


def test_every_group_holds_two_or_more_distinct_items():
    groups = _groups()
    # Anchor: an empty or tiny table would pass vacuously.
    assert len(groups) >= 20, sorted(groups)
    short = {k: g.get("items") for k, g in groups.items()
             if len({ia._norm(n) for n in g.get("items", [])}) < 2}
    assert not short, f"one-item groups block nothing in is_redundant: {short}"


def test_the_dropped_doran_groups_stay_gone():
    groups = _groups()
    assert not [k for k in _REMOVED if k in groups]
    held = {n for g in groups.values() for n in g.get("items", [])}
    assert not [d for d in _DORANS if d in held]


def test_every_kind_is_one_the_meta_documents():
    raw = _raw()
    cats = raw["_meta"]["categories"]
    # S144-P-1173 keyed _meta.categories by the kind values themselves.
    assert set(cats) == _KINDS
    kinds = {g.get("kind") for g in _groups().values()}
    assert kinds <= _KINDS, kinds - _KINDS


def test_a_one_item_group_changes_no_answer():
    """Positive control for the guard's premise: put each dropped group back
    into the loaded table and every verdict and reason is unchanged, over
    every ordered pair of the names any group holds plus the three Doran's
    items, and over each item against itself."""
    loaded = ia._load_exclusions()
    assert loaded, "exclusion table failed to load"
    # Read without any one-item group, whatever the data file holds, so the
    # control compares a table without them against one with them.
    base = {k: g for k, g in loaded.items() if len(set(g["items"])) >= 2}
    ia._EXCLUSIONS_CACHE = base
    names = sorted({n for g in _groups().values() for n in g["items"]}
                   | set(_DORANS))
    assert len(names) >= 60, len(names)
    pairs = list(itertools.permutations(names, 2)) + [(n, n) for n in names]

    def _answers():
        return {(o, c): ia.is_redundant(c, [o]) for o, c in pairs}

    before = _answers()
    widened = dict(base)
    for key, name in zip(_REMOVED, _DORANS):
        widened[key] = {"kind": "soft", "rule": "", "items": [ia._norm(name)],
                        "upgrade_chain": False}
    ia._EXCLUSIONS_CACHE = widened
    after = _answers()
    assert before == after


@pytest.mark.parametrize("name", _DORANS)
def test_a_second_copy_of_a_doran_item_is_still_redundant(name):
    assert ia.is_redundant(name, [name]) == (True, "already owned")


@pytest.mark.parametrize(("owned", "cand"), list(itertools.permutations(_DORANS, 2)))
def test_two_different_doran_items_stay_allowed(owned, cand):
    assert ia.is_redundant(cand, [owned]) == (False, "")
