"""S144-Q-257 (c): every tier-1 boot, rune-granted ones included, is boots.

Slightly Magical Footwear (2422) is what the Magical Footwear rune grants.
In the catalog it is a tier-1 boot: tagged Boots, no ``from``, and its
``into`` is tier-2 boots (most gold-bought), as for Boots (1001). Two
tier-1 lists named only 1001 / "Boots":

- ``item_advisor.boots_phase`` read a Slightly Magical Footwear holder as
  bootless ("buy_basic", and "skip" at level 1-2) and never as a holder who
  can upgrade to a tier-2 pair with gold;
- ``core.archetype_mismatch._NON_SIGNAL_ITEM_IDS`` took 2422 in an early
  slot as the first completed item, an archetype signal (the S144-Q-229
  rule is that a first boots of any form is not one).

The tier-1 set is derived from the catalog here, so a patch that adds a
second rune-granted tier-1 boot turns this file red instead of leaving the
advice silently wrong. 2422 stays out of ``core.build_order._BOOTS_IDS`` on
purpose: that set means "a tier-2 pair is held", and a tier-1 holder must
still be planned a tier-2 pair (S144-Q-228's verifier note).
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

import item_advisor as ia
from core import archetype_mismatch as am
from core.build_order import _BOOTS_IDS

ROOT = Path(__file__).resolve().parents[1]


def _catalog():
    patch = (ROOT / "data/daemon_slayer/current.txt").read_text(
        encoding="utf-8").strip()
    path = ROOT / f"data/daemon_slayer/{patch}/items.json"
    if not path.exists():
        pytest.skip(f"no items.json for {patch}")
    data = json.loads(path.read_text(encoding="utf-8"))
    return data.get("data", data)


@pytest.fixture(scope="module")
def tier1():
    """{id: name} of every boot whose into holds a tier-2 boot."""
    items = _catalog()
    tier2 = {iid for iid, it in items.items()
             if isinstance(it, dict) and "1001" in (it.get("from") or [])
             and "Boots" in (it.get("tags") or [])}
    out = {iid: it["name"] for iid, it in items.items()
           if isinstance(it, dict) and "Boots" in (it.get("tags") or [])
           and not it.get("from") and tier2 & set(it.get("into") or [])}
    assert {"1001", "2422"} <= set(out), (
        "anchor: Boots and Slightly Magical Footwear are tier-1 boots", out)
    return out


def test_tier1_boot_holder_is_not_bootless(tier1):
    wrong = {}
    for name in tier1.values():
        for lvl, gold in ((1, 0), (5, 0), (5, 1200)):
            got = ia.boots_phase(lvl, gold, 1, [name])
            if got in ("skip", "buy_basic"):
                wrong[(name, lvl, gold)] = got
    assert wrong == {}


def test_tier1_boot_holder_upgrades_on_gold(tier1):
    got = {name: ia.boots_phase(11, 750, 3, [name]) for name in tier1.values()}
    assert got == dict.fromkeys(tier1.values(), "upgrade")
    for name in tier1.values():
        assert ia.boots_phase(11, 749, 3, [name]) == "ok"
        assert ia.boots_phase(10, 750, 3, [name]) == "ok"


def test_rune_footwear_matches_tier1_boots_on_every_state():
    for lvl, gold, cnt in ((1, 0, 1), (5, 400, 2), (11, 750, 3), (18, 0, 6)):
        assert ia.boots_phase(lvl, gold, cnt, ["Slightly Magical Footwear"]) == (
            ia.boots_phase(lvl, gold, cnt, ["Boots"]))


def test_tier1_boots_are_never_an_archetype_signal(tier1):
    assert set(tier1) - am._NON_SIGNAL_ITEM_IDS == set()
    assert am._first_completed_item_id(["2422", "3031"]) == "3031"


def test_tier1_boots_stay_out_of_the_tier2_owned_set(tier1):
    """A tier-1 holder must still be planned a tier-2 pair."""
    assert set(tier1) & _BOOTS_IDS == set()
