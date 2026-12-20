"""The served next build item is the first one the player does not have.

Three callers counted how many build-order items the player owned and used that
count as an index. Buying out of order therefore named the wrong item, and an item
owned in another form (a different pair of boots, Muramana, a mode copy) was not
counted, so the player could be told to buy something already in the bag.
"""
from __future__ import annotations

import pytest

import core.aram_deterministic_coach as adc
import core.precomputed_laning_coach as plc
from dashboard import _deterministic_coaching as dc

_COSTS = {
    "3153": ("Blade of The Ruined King", 3200),
    "3111": ("Mercury's Treads", 1250),
    "3047": ("Plated Steelcaps", 1200),
    "3004": ("Manamune", 2900),
    "3042": ("Muramana", 2900),
    "3036": ("Lord Dominik's Regards", 3300),
    "3072": ("Bloodthirster", 3400),
    "1001": ("Boots", 300),
    "3363": ("Farsight Alteration", 0),
}
_ORDER = ["3153", "3111", "3004", "3036", "3072"]

# (owned ids, the item to name next)
_CASES = [
    pytest.param([], "Blade of The Ruined King", id="nothing-owned"),
    pytest.param(["3153", "3111"], "Manamune", id="in-order"),
    pytest.param(["3111"], "Blade of The Ruined King", id="boots-first"),
    pytest.param(["3036", "3072"], "Blade of The Ruined King", id="last-two-first"),
    pytest.param(["3153", "3047"], "Manamune", id="another-pair-of-boots"),
    pytest.param(["3153", "1001"], "Mercury's Treads", id="basic-boots"),
    pytest.param(["3153", "3111", "3042"], "Lord Dominik's Regards", id="muramana"),
    pytest.param(["223153", "3363"], "Mercury's Treads", id="mode-copy-and-trinket"),
    pytest.param(["3153", "3047", "3042", "3036", "3072"], None, id="finished"),
]


@pytest.fixture(autouse=True)
def _tables(monkeypatch):
    orders = {"Viego": {"balanced": list(_ORDER)}}
    monkeypatch.setattr(dc, "_load_build_orders", lambda mode: orders)
    monkeypatch.setattr(dc, "_load_item_costs", lambda: _COSTS)
    monkeypatch.setattr(dc, "laning_choices", lambda gs, mode="SR", **kw: [])


def _name(item):
    return item[0] if item else None


@pytest.mark.parametrize(("owned", "expected"), _CASES)
def test_next_item_by_id(owned, expected):
    assert _name(dc._next_build_item("Viego", "sr", owned, [])) == expected


@pytest.mark.parametrize(("owned", "expected"), [
    (["blade of the ruined king ", "Plated Steelcaps", "Muramana"],
     "Lord Dominik's Regards"),
    (["Lord Dominik's Regards"], "Blade of The Ruined King"),
    (["Farsight Alteration", None, 7, ""], "Blade of The Ruined King"),
])
def test_next_item_by_name_when_ids_are_absent(owned, expected):
    assert _name(dc._next_build_item("Viego", "sr", None, owned)) == expected


def test_ids_win_over_names():
    item = dc._next_build_item("Viego", "sr", ["3153"], ["Mercury's Treads"])
    assert _name(item) == "Mercury's Treads"


@pytest.mark.parametrize("ids", [[None], [""], ["  "]])
def test_ids_with_nothing_readable_fall_back_to_names(ids):
    item = dc._next_build_item("Viego", "sr", ids, ["Blade of The Ruined King"])
    assert _name(item) == "Mercury's Treads"


@pytest.mark.parametrize(("ids", "names"), [
    (None, None), ("3153", "Muramana"), ({"3153": 1}, 5), ([[], {}], [[], {}]),
])
def test_junk_inventory_reads_as_nothing_owned(ids, names):
    assert _name(dc._next_build_item("Viego", "sr", ids, names)) == (
        "Blade of The Ruined King")


def test_one_pair_of_boots_covers_an_order_that_lists_two(monkeypatch):
    # The Arena tables really list two pairs for a few champions.
    orders = {"Teemo": {"balanced": ["223111", "223020", "3036"]}}
    monkeypatch.setattr(dc, "_load_build_orders", lambda mode: orders)
    assert _name(dc._next_build_item("Teemo", "arena", ["223111"], [])) == (
        "Lord Dominik's Regards")


# The three callers.

@pytest.mark.parametrize(("owned", "expected"), _CASES)
def test_recall_callout_gets_the_unowned_item(monkeypatch, owned, expected):
    seen = {}
    monkeypatch.setattr(dc, "next_callouts", lambda *a, **kw: seen.update(kw) or [])
    dc._compute_uncached({"my_champion": "Viego", "my_item_ids": owned,
                          "game_time_s": 1500.0, "level": 16, "gold": 6000}, "sr")
    assert seen["next_item_name"] == expected


@pytest.mark.parametrize(("owned", "expected"), _CASES)
def test_aram_reset_item_gets_the_unowned_item(monkeypatch, tmp_path, owned, expected):
    seen = {}
    monkeypatch.setattr(adc, "build_block", lambda **kw: seen.update(kw) or {})
    lc = {"champion": "Viego", "enemy_team": ["Darius"], "owned_item_ids": owned,
          "game_time_s": 900.0, "level": 12}
    dc.shadow_log_aram_coach({"champion": "Viego"}, lc, "aram",
                             path=tmp_path / "a.jsonl", live_path=tmp_path / "l.json")
    assert seen, "build_block was never reached"
    assert seen["next_item_name"] == expected


@pytest.mark.parametrize(("owned", "expected"), _CASES)
def test_laning_choices_get_the_unowned_item(monkeypatch, tmp_path, owned, expected):
    seen = {}
    monkeypatch.setattr(plc, "resolve_enemy",
                        lambda champ, comp, mode, payload=None: "Darius")
    monkeypatch.setattr(plc, "precomputed_choices",
                        lambda *a, **kw: seen.update(kw) or [])
    lc = {"champion": "Viego", "enemy_team": ["Darius"], "owned_item_ids": owned,
          "game_time_s": 900.0, "level": 12}
    dc.shadow_log_precomputed_choices({"champion": "Viego"}, lc, "sr",
                                      path=tmp_path / "c.jsonl")
    assert seen, "precomputed_choices was never reached"
    assert _name(seen["next_item"]) == expected
