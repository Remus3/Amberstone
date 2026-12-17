"""item_advisor.py - true-audit S144-T-2195: recipe multiplicity and junk input.

Measured at the lane tip before any edit:

(a) MULTIPLICITY. ``get_purchase_advice`` built ``owned = set(current_items)``
    and ``_component_cost_remaining`` asked ``part in owned`` per recipe slot,
    so ONE owned Dagger filled BOTH Dagger slots of a Zeal and every Dagger
    slot of the item above it. Zeal with one Dagger read 450g (true 750g);
    Runaan's Hurricane with one Dagger read 1450g (true 2350g), so the
    frozen caller's panel said "BUY NOW" with 900g missing, and the part
    list offered nothing to buy toward it.
(b) EXCLUSION ROWS. ``_load_exclusions`` normalised each group's items OUTSIDE
    its try, so one non-str entry (or a non-list ``items``) raised out of
    every ``is_redundant`` call, uncached, every tick; a str ``items`` was
    read as its characters, and ``upgrade_chain: "false"`` read as true.
(c) JUNK INPUT. A non-str item name (a None displayName), a None enemy list,
    a dict champion, a None / NaN / Infinity gold or level raised
    AttributeError / TypeError / OverflowError out of get_purchase_advice,
    resolve_build, is_redundant, analyze_enemy_comp, boots_phase and
    endgame_boots_swap_target, or rendered "have nang"; a bare str item list
    was read one character per item.
(d) MATCHUP WEIGHTS. A non-object JSON was CACHED and raised on every call; a
    row without ``priority_item`` raised KeyError; a None item rendered
    "vs X: None"; a non-str reason raised.
"""
from __future__ import annotations

import json
import logging
import math

import pytest

import item_advisor as ia

_JINX_DONE_FIRST_TWO = ["Yun Tal Wildarrows", "Berserker's Greaves"]


@pytest.fixture
def fresh(monkeypatch):
    """Cold caches and an empty warn-once set, restored after the test."""
    monkeypatch.setattr(ia, "_EXCLUSIONS_CACHE", None)
    monkeypatch.setattr(ia, "_MATCHUP_WEIGHTS", None)
    monkeypatch.setattr(ia, "_WARNED_LOAD_PATHS", set())


# -- (a) one owned copy fills ONE recipe slot ---------------------------------


def test_one_owned_dagger_fills_one_zeal_slot():
    assert ia._component_cost_remaining("Zeal", ["Dagger"]) == 750
    assert ia._component_cost_remaining("Zeal", ["Dagger", "Dagger"]) == 450
    assert ia._component_cost_remaining("Zeal", []) == 1050


def test_one_owned_dagger_is_not_spent_twice_across_tiers():
    # Phantom Dancer = Zeal (Dagger, Dagger) + Dagger + Dagger + 1000 combine.
    assert ia._component_cost_remaining("Phantom Dancer", ["Zeal", "Dagger"]) == 1300
    assert ia._component_cost_remaining("Phantom Dancer", ["Dagger"]) == 2350
    four = ["Dagger"] * 4
    assert ia._component_cost_remaining("Phantom Dancer", four) == 1450


def test_purchase_advice_never_says_buy_now_with_gold_missing(fresh):
    items = [*_JINX_DONE_FIRST_TWO, "Dagger"]
    adv = ia.get_purchase_advice("Jinx", items, 1500, [])
    assert adv["next_item"] == "Runaan's Hurricane"
    assert adv["next_cost"] == 2350
    assert "BUY NOW" not in adv["display"]
    assert "Need 2350g" in adv["display"]


def test_part_list_offers_the_missing_second_dagger(fresh):
    items = [*_JINX_DONE_FIRST_TWO, "Dagger"]
    adv = ia.get_purchase_advice("Jinx", items, 400, [])
    assert adv["buy_now"] == [("Dagger", 300, False)]
    assert "-> Dagger (300g)" in adv["display"]


def test_part_list_never_offers_an_owned_sub_component(fresh):
    # Nilah opens Kraken Slayer = Noonquiver (Long Sword, Dagger) + Pickaxe +
    # Dagger. The owned Long Sword fills Noonquiver's slot, so the part list
    # must not offer a second Long Sword under it.
    adv = ia.get_purchase_advice("Nilah", ["Long Sword"], 400, [])
    assert adv["next_item"] == "Kraken Slayer"
    assert adv["buy_now"] == [("Dagger", 300, False)]
    names = [n for n, _ in ia._buyable_parts("Kraken Slayer", ["Long Sword"])]
    assert "Long Sword" not in names


def test_two_owned_daggers_still_buy_the_zeal_combine(fresh):
    items = [*_JINX_DONE_FIRST_TWO, "Dagger", "Dagger"]
    adv = ia.get_purchase_advice("Jinx", items, 2050, [])
    assert adv["next_cost"] == 2050
    assert "BUY NOW (2050g)" in adv["display"]


# -- (b) exclusion rows are validated one by one ------------------------------


def _write(tmp_path, payload):
    path = tmp_path / "x.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_malformed_exclusion_rows_are_skipped_not_raised(fresh, monkeypatch, tmp_path, caplog):
    path = _write(tmp_path, {
        "_meta": {"x": 1},
        "boots": {"kind": "hard", "items": ["Boots", 5, None, " Berserker's Greaves "]},
        "as_chars": {"items": "Boots"},
        "no_items": {"kind": "hard"},
        "not_a_dict": 7,
        "chain": {"items": ["Long Sword", "Serrated Dirk"], "upgrade_chain": "false",
                  "kind": 3, "rule": ["x"]},
    })
    monkeypatch.setattr(ia, "_EXCLUSIONS_PATH", path)
    with caplog.at_level(logging.WARNING, logger="item_advisor"):
        groups = ia._load_exclusions()
        ia._load_exclusions()
    assert set(groups) == {"boots", "chain"}
    assert groups["boots"]["items"] == ["boots", "berserker's greaves"]
    assert groups["chain"]["upgrade_chain"] is False
    assert groups["chain"]["kind"] == "functional"
    assert groups["chain"]["rule"] == ""
    assert ia.is_redundant("Boots", ["Berserker's Greaves"]) == (
        True, "boots: owned berserker's greaves")
    # A non-chain group: owning the earlier item still makes the later one redundant.
    assert ia.is_redundant("Serrated Dirk", ["Long Sword"])[0] is True
    warned = [r for r in caplog.records if "malformed" in r.getMessage()]
    assert len(warned) == 1


def test_real_exclusion_table_loads_every_group_unchanged(fresh):
    raw = json.loads(ia._EXCLUSIONS_PATH.read_text(encoding="utf-8"))
    groups = ia._load_exclusions()
    expected = {k for k, v in raw.items() if not k.startswith("_") and isinstance(v, dict)}
    assert set(groups) == expected
    for key in expected:
        assert groups[key]["items"] == [s.lower().strip() for s in raw[key]["items"]]
        assert groups[key]["upgrade_chain"] is bool(raw[key].get("upgrade_chain"))


# -- (c) junk input never raises ----------------------------------------------


def test_non_str_item_names_are_dropped_not_raised(fresh):
    clean = ia.get_purchase_advice("Jinx", ["Dagger"], 500, ["Malphite"])
    junk = ia.get_purchase_advice("Jinx", ["Dagger", None, 5, {"a": 1}], 500,
                                  ["Malphite", None, {"a": 1}])
    assert junk == clean


def test_bare_str_item_list_is_not_read_per_character(fresh):
    assert ia.get_purchase_advice("Jinx", "Dagger", 500, []) == ia.get_purchase_advice(
        "Jinx", [], 500, [])
    assert ia.resolve_build("Jinx", "Zed", "Dagger") == ia.resolve_build("Jinx", [], [])


@pytest.mark.parametrize("seq", ["Dagger", b"Dagger", {"Dagger": 2}, 5, None, iter(["Dagger"])])
def test_only_a_list_tuple_or_set_is_a_name_list(seq):
    assert ia._names(seq) == []


def test_a_dict_of_items_is_not_read_by_its_keys(fresh):
    assert ia.get_purchase_advice("Jinx", {"Dagger": 1}, 400, []) == ia.get_purchase_advice(
        "Jinx", [], 400, [])


def test_list_tuple_and_set_name_lists_still_read():
    assert ia._names(["a", None, "b"]) == ["a", "b"]
    assert ia._names(("a",)) == ["a"]
    assert ia._names({"a"}) == ["a"]
    assert ia._names(frozenset({"a"})) == ["a"]


def test_unhashable_or_none_champion_reads_unknown(fresh):
    for champ in ({"a": 1}, ["Jinx"], None, 5):
        assert ia.get_purchase_advice(champ, [], 0, [])["display"] == "Unknown champion"
        assert ia.resolve_build(champ, [], []) == []


def test_none_enemy_list_reads_as_no_enemies(fresh):
    assert ia.resolve_build("Jinx", None, None) == ia.resolve_build("Jinx", [], [])
    flags = ia.analyze_enemy_comp(None)
    assert flags["tags"]["tank"] == 0
    assert ia.analyze_enemy_comp([None, {"a": 1}, "Malphite"])["tags"]["tank"] == 1


def test_is_redundant_takes_junk_names(fresh):
    assert ia.is_redundant("Zeal", [None, 3, {"a": 1}]) == (False, "")
    assert ia.is_redundant(None, ["Zeal"])[0] is True
    assert ia.is_redundant({"a": 1}, [])[0] is True


@pytest.mark.parametrize("gold", [None, math.nan, math.inf, -math.inf, True, "500", -40])
def test_junk_gold_reads_zero(fresh, gold):
    adv = ia.get_purchase_advice("Jinx", [], gold, [])
    assert adv["gold"] == 0
    assert "nan" not in adv["display"]
    assert "inf" not in adv["display"]
    assert "have 0g" in adv["display"]


def test_float_gold_renders_whole(fresh):
    adv = ia.get_purchase_advice("Jinx", [], 784.53, [])
    assert adv["gold"] == 784
    assert "have 784g" in adv["display"]


@pytest.mark.parametrize(("timer", "rate"), [(math.inf, 2.0), (1e200, 1e200),
                                             (math.nan, 2.0), (None, None), (10, "x")])
def test_junk_respawn_projection_never_raises(fresh, timer, rate):
    adv = ia.get_purchase_advice("Jinx", [], 100, [], is_dead=True,
                                 death_timer=timer, gold_per_sec=rate)
    assert "Respawn gold" not in adv["display"]


def test_real_respawn_projection_still_renders(fresh):
    adv = ia.get_purchase_advice("Jinx", [], 100, [], is_dead=True,
                                 death_timer=10, gold_per_sec=2.5)
    assert "Respawn gold: ~125g" in adv["display"]


@pytest.mark.parametrize("bad", [None, math.nan, math.inf, "x", True])
def test_boots_phase_junk_numbers_never_raise(bad):
    assert ia.boots_phase(bad, bad, bad, [None, 5]) in {"skip", "buy_basic"}
    assert ia.boots_phase(bad, bad, bad, ["Berserker's Greaves", None]) == "ok"


def test_endgame_swap_target_takes_junk_lists():
    assert ia.endgame_boots_swap_target("Jinx", [None, "Syndra", 3], [5, None]) == (
        "Banshee's Veil", "AP burst threats, default defensive")
    assert ia.endgame_boots_swap_target("Jinx", None, None) == (
        "Guardian Angel", "default endgame survivability")


# -- (d) matchup weights -------------------------------------------------------


def test_non_object_weights_are_not_cached(fresh, monkeypatch, tmp_path):
    path = _write(tmp_path, ["not", "an", "object"])
    monkeypatch.setattr(ia, "_MATCHUP_WEIGHTS_PATH", path)
    assert ia.get_matchup_context(["Malphite"]) == ""
    assert ia._MATCHUP_WEIGHTS is None
    path.write_text(json.dumps({"enemy_item_overrides": {
        "Malphite": {"priority_item": "Lord Dominik's Regards", "reason": "armor"}}}),
        encoding="utf-8")
    assert ia.get_matchup_context(["Malphite"]) == "vs Malphite: Lord Dominik's Regards - armor"


def test_malformed_override_rows_are_skipped(fresh, monkeypatch, tmp_path):
    path = _write(tmp_path, {"enemy_item_overrides": {
        "Malphite": {"reason": "no item"},
        "Amumu": {"priority_item": None},
        "Zed": {"priority_item": ["x"]},
        "Soraka": "Mortal Reminder",
        "Warwick": {"priority_item": "Mortal Reminder", "reason": 7},
        "Yuumi": {"priority_item": "Mortal Reminder", "reason": "dup"},
    }})
    monkeypatch.setattr(ia, "_MATCHUP_WEIGHTS_PATH", path)
    champs = ["Malphite", "Amumu", "Zed", "Soraka", None, {"a": 1}, "Warwick", "Yuumi"]
    assert ia.get_matchup_context(champs) == "vs Warwick: Mortal Reminder - "


def test_non_dict_overrides_reads_empty(fresh, monkeypatch, tmp_path):
    path = _write(tmp_path, {"enemy_item_overrides": ["Malphite"]})
    monkeypatch.setattr(ia, "_MATCHUP_WEIGHTS_PATH", path)
    assert ia.get_matchup_context(["Malphite"]) == ""
    assert ia.get_matchup_context("Malphite") == ""
