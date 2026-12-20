"""The BUILD A/B next item never names something the player already has.

``_next_item_str`` compared raw item ids, so three owned items read as unbought:
another pair of boots (the two variants list different pairs for nearly every
champion), a stacked item after it turned into its upgrade (Manamune into
Muramana), and the mode copy of an item (323004 for 3004).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from core import precomputed_build_coach as pbc
from core.build_order import _BOOTS_IDS
from core.build_order_variants import DS_MODE_KEYS, load_build_order_variants

_DS_DATA = Path(__file__).resolve().parent.parent / "data" / "daemon_slayer"


def _catalog() -> dict:
    patch = (_DS_DATA / "current.txt").read_text(encoding="utf-8").strip()
    raw = json.loads((_DS_DATA / patch / "items.json").read_text(encoding="utf-8"))
    return raw.get("data", raw)


@pytest.mark.parametrize("owned", ["3047", "3174", "223047", "3010"])
def test_any_finished_pair_of_boots_fills_the_boots_entry(owned):
    order = ["3153", "3111", "3036"]
    assert pbc._next_item_str(order, 0, None, ["3153", owned]) == "item 3036"


@pytest.mark.parametrize("owned", ["1001", "2422"])
def test_basic_boots_still_point_at_the_finished_pair(owned):
    order = ["3153", "3111", "3036"]
    assert pbc._next_item_str(order, 0, None, ["3153", owned]) == "item 3111"


@pytest.mark.parametrize(("base", "upgraded"), [
    ("3004", "3042"), ("3003", "3040"), ("3119", "3121"), ("2526", "2530"),
    ("223004", "223042"), ("223119", "223121"), ("3004", "323042"),
])
def test_an_upgraded_stacking_item_fills_its_base_entry(base, upgraded):
    assert pbc._next_item_str([base, "3036"], 0, None, [upgraded]) == "item 3036"


@pytest.mark.parametrize(("listed", "owned"), [("3004", "323004"), ("223153", "3153")])
def test_a_mode_copy_is_the_same_item(listed, owned):
    assert pbc._next_item_str([listed, "3036"], 0, None, [owned]) == "item 3036"


def test_the_named_item_keeps_its_own_mode_id():
    # Arena prices and names live under the 22xxxx id, so it must not be folded.
    costs = {"223036": ("Lord Dominik's Regards", 2500), "3036": ("wrong", 1)}
    assert (pbc._next_item_str(["223153", "223036"], 0, costs, ["223153"])
            == "Lord Dominik's Regards (2500g)")


def test_a_different_item_is_still_recommended():
    assert pbc._next_item_str(["3036", "3072"], 0, None, ["3033"]) == "item 3036"


def test_upgrade_table_matches_the_item_catalog():
    items = _catalog()
    catalog = {
        iid: str(row["specialRecipe"]) for iid, row in items.items()
        if row.get("specialRecipe") and len(iid) == 4
        and not items[str(row["specialRecipe"])].get("tags", []).count("GoldPer")
    }
    assert pbc._UPGRADED_FROM.items() <= catalog.items()
    listed = {
        pbc._canonical_id(iid)
        for mode in DS_MODE_KEYS
        for cells in load_build_order_variants(mode)["build_orders"].values()
        for cell in cells.values() for iid in cell["order"]
    }
    missing = {up: base for up, base in catalog.items()
               if base in listed and up not in pbc._UPGRADED_FROM}
    assert missing == {}


@pytest.mark.parametrize("mode", DS_MODE_KEYS)
def test_no_shipped_order_asks_a_boots_owner_for_boots(mode):
    table = load_build_order_variants(mode)["build_orders"]
    assert len(table) > 100
    checked = 0
    for champ, cells in table.items():
        worn = [i for c in cells.values() for i in c["order"] if i in _BOOTS_IDS]
        for pair in worn:
            for cell in cells.values():
                rest = [i for i in cell["order"] if i not in _BOOTS_IDS]
                if len(rest) == len(cell["order"]):
                    continue
                out = pbc._next_item_str(cell["order"], 0, None, [*rest, pair])
                assert out is None, (champ, pair, out)
                checked += 1
    assert checked > 300


def test_both_choices_skip_boots_end_to_end(monkeypatch):
    monkeypatch.setattr(pbc, "compute_factors",
                        lambda _c: {"n": 5, "frontline_count": 3})
    payload = {"build_orders": {"Viego": {
        "anti_tank": {"order": ["3111", "3036"], "antitank": {}},
        "anti_squishy": {"order": ["3047", "3072"], "antitank": {}},
    }}}
    a, b = pbc.build_choices("Viego", ["x"], payload=payload, owned_ids=[3047])
    nexts = [re.match(r"next item (\d+);", c.expected_outcome).group(1)
             for c in (a, b)]
    assert nexts == ["3036", "3072"]
