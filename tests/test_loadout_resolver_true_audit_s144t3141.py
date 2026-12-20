"""True-audit of coaches/loadout_resolver.py (s144 lane 8, S144-T-3141..3147).

Each test names the defect it pins:

* 3141: champ select asks by DDragon id; "MonkeyKing", "Nunu" and "Renata"
  found no builds, because the store keys are the display names and those three
  differ by more than punctuation.
* 3142: the auto-applied keystone was blank for a DDragon id such as "LeeSin";
  the rune file is keyed by display name, the name the rune writer uses.
* 3143: the item-set push carried champion_id 0 for a name in another case.
* 3144: an abbreviated ranged-only item ("Runaan's") passed the melee gate and
  then resolved to the banned id.
* 3145 (filed as S144-T-103): the build card and the push disagreed on a path
  with partial runes, short summoners or no items.
* 3146: one malformed variant cost the champion every build, and a broken hand
  edit of the file cost every champion theirs.
* 3147: queue id 2400 (ARAM Mayhem) and the Arena game mode "CHERRY" read as
  Summoner's Rift.
"""
from __future__ import annotations

import json
import os

import pytest

import coaches.loadout_resolver as lr

_RUNES = {"keystone": "Lethal Tempo", "primary": "Precision", "secondary": "Domination"}
_OTHER = {"keystone": "Electrocute", "primary": "Domination", "secondary": "Precision"}


def _variant(**over) -> dict:
    out = {
        "label": "Carry", "modes": ["sr", "aram"], "runes": dict(_RUNES),
        "items": ["Infinity Edge", "Bloodthirster"], "summoners": [4, 7],
    }
    out.update(over)
    return out


@pytest.fixture
def store(tmp_path, monkeypatch):
    """Return a writer for a private loadouts file; each write is seen."""
    path = tmp_path / "champion_loadouts.json"
    monkeypatch.setattr(lr, "_LOADOUTS_PATH", path)
    monkeypatch.setattr(lr, "_loadouts_cache", None)
    tick = [1_000_000_000]

    def write(body) -> None:
        text = body if isinstance(body, str) else json.dumps(body)
        path.write_bytes(text.encode("utf-8"))
        tick[0] += 10_000_000_000
        os.utime(path, ns=(tick[0], tick[0]))

    return write


def _one(variants, **champ) -> dict:
    return {"champions": {"Jinx": {"variants": variants, **champ}}}


def _ids(res: dict) -> list[str]:
    return [i["id"] for i in res["item_cmd"]["blocks"][0]["items"]]


# -- 3141: every DDragon id finds the champion's builds ------------------------

@pytest.mark.parametrize("mode", ["sr", "aram", "arena"])
@pytest.mark.parametrize(("slug", "name"), [
    ("MonkeyKing", "Wukong"), ("Nunu", "Nunu & Willump"), ("Renata", "Renata Glasc"),
])
def test_ddragon_id_finds_the_same_builds_as_the_name(slug, name, mode):
    by_name = lr.list_variants(name, mode)
    assert by_name
    assert lr.list_variants(slug, mode) == by_name
    key = lr.default_variant(slug, mode)
    assert key == lr.default_variant(name, mode) != ""
    got, want = lr.resolve(slug, key, mode), lr.resolve(name, key, mode)
    assert got["ok"] is True
    assert _ids(got) == _ids(want)
    assert got["item_cmd"]["champion_id"] == want["item_cmd"]["champion_id"] > 0


def test_every_stored_champion_is_found_by_its_ddragon_id():
    data = json.loads(lr._DDRAGON_CHAMPS.read_text(encoding="utf-8"))["data"]
    champs = lr._load_loadouts()["champions"]
    stored = {slug: info["name"] for slug, info in data.items() if info["name"] in champs}
    assert len(stored) > 160
    missed = [s for s, n in stored.items() if lr._lookup_champ(champs, s) is not champs[n]]
    assert missed == []


def test_an_unknown_champion_still_finds_nothing():
    champs = lr._load_loadouts()["champions"]
    for name in ("ZzzNotAChampion", "", "'", "Nun"):
        assert lr._lookup_champ(champs, name) == {}


def test_an_unknown_champion_never_matches_an_unknown_store_key(store):
    store({"champions": {"Nobody": {"variants": {"a": _variant()}}}})
    assert lr.list_variants("Somebody", "sr") == []
    assert len(lr.list_variants("Nobody", "sr")) == 1


def test_a_store_key_with_no_letters_is_never_a_match(store):
    store({"champions": {"-": {"variants": {"a": _variant()}}}})
    assert lr.list_variants("'", "sr") == []


# -- 3142: the auto keystone is the one the writer applies ---------------------

@pytest.mark.parametrize(("slug", "name"), [
    ("LeeSin", "Lee Sin"), ("Kaisa", "Kai'Sa"), ("MonkeyKing", "Wukong"),
])
def test_auto_keystone_is_found_by_ddragon_id(slug, name):
    want = lr.load_rune_rec(name, "ARAM")
    assert want
    row = lr.list_variants(slug, "aram")[0]
    assert (row["auto_keystone"], row["auto_primary"], row["auto_secondary"]) == want


# -- 3143: the item set is tied to the champion in any name form ---------------

@pytest.mark.parametrize("form", ["Kai'Sa", "Kaisa", "kaisa", "KAI'SA"])
def test_champion_id_in_any_name_form(form):
    res = lr.resolve(form, lr.default_variant(form, "sr"), "sr")
    assert res["item_cmd"]["champion_id"] == 145


# -- 3144: the melee gate reads a name the way the resolver does ---------------

@pytest.mark.parametrize("name", ["Runaan's Hurricane", "Runaan's", "runaans"])
def test_melee_gate_covers_abbreviated_names(name):
    assert lr._resolve_item_ids([name], "sr") == ["3085"]
    assert lr._strip_ranged_only([name, "Terminus"], is_melee=True) == ["Terminus"]
    assert lr._strip_ranged_only([name], is_melee=False) == [name]


def test_melee_gate_keeps_a_name_that_resolves_to_nothing():
    assert lr._strip_ranged_only(["Run", "Not An Item"], is_melee=True) == ["Run", "Not An Item"]


def test_an_abbreviation_needs_five_characters_and_takes_the_shortest_name(tmp_path, monkeypatch):
    path = tmp_path / "items.json"
    path.write_bytes(json.dumps({"data": {
        "2": {"name": "Deathcap of the Ancients"}, "1": {"name": "Old Deathcap"},
    }}).encode("utf-8"))
    monkeypatch.setattr(lr, "_DDRAGON_ITEMS", path)
    monkeypatch.setattr(lr, "_items_by_name_cache", None)
    monkeypatch.setattr(lr, "_item_ids_by_name_cache", None)
    assert lr._resolve_item_ids(["Death", "deathcap"]) == ["1", "1"]
    assert lr._resolve_item_ids(["Deat", ""]) == []


# -- 3145: the card shows what the push sends ----------------------------------

@pytest.mark.parametrize(("path", "keystone", "spells", "items"), [
    ({"runes": {"keystone": "Electrocute"}}, "Lethal Tempo", [4, 7], 2),
    ({"runes": _OTHER}, "Electrocute", [4, 7], 2),
    ({"summoners": [4]}, "Lethal Tempo", [4, 7], 2),
    ({"summoners": ["x", 4]}, "Lethal Tempo", [4, 7], 2),
    ({"summoners": [4, 14]}, "Lethal Tempo", [4, 14], 2),
    ({"items": []}, "Lethal Tempo", [4, 7], 2),
    ({"items": ["Infinity Edge"]}, "Lethal Tempo", [4, 7], 1),
])
def test_path_card_matches_the_push(store, path, keystone, spells, items):
    store(_one({"v": _variant(build_paths=[{"key": "p", **path}])}))
    card = lr.list_variants("Jinx", "sr")[0]["build_paths"][0]
    res = lr.resolve("Jinx", "v:p", "sr")
    assert card["keystone"] == keystone
    runes = _OTHER if keystone == "Electrocute" else _RUNES
    assert (card["primary"], card["secondary"]) == (runes["primary"], runes["secondary"])
    assert res["rune_cmd"]["perk_ids"] == lr.build_perk_ids(
        runes["keystone"], runes["primary"], runes["secondary"], False)
    assert card["summoners"] == spells
    assert [res["summ_cmd"]["d"], res["summ_cmd"]["f"]] == spells
    assert card["item_ids"] == _ids(res)
    assert len(card["item_ids"]) == items
    assert card["items"] == res["raw_items"]


def test_the_old_tree_field_names_still_read(store):
    old = {"keystone": "Electrocute", "primary_tree": "Domination", "secondary_tree": "Precision"}
    store(_one({"v": _variant(build_paths=[{"key": "p", "runes": old}])}))
    card = lr.list_variants("Jinx", "sr")[0]["build_paths"][0]
    assert (card["keystone"], card["primary"], card["secondary"]) == tuple(_OTHER.values())


@pytest.mark.parametrize("field", ["keystone", "primary", "secondary"])
def test_a_rune_name_that_is_not_text_is_blank(store, field):
    store(_one({"v": _variant(runes={**_RUNES, field: 5})}))
    assert lr.list_variants("Jinx", "sr")[0][field] == ""
    assert lr.resolve("Jinx", "v", "sr")["rune_cmd"] is None


@pytest.mark.parametrize("spells", [[0, 0], [4], [], None, "47", ["a", "b"], [4, -1], [True, 4]])
def test_no_summoner_push_without_a_real_pair(store, spells):
    store(_one({"v": _variant(summoners=spells)}))
    assert lr.list_variants("Jinx", "sr")[0]["summoners"] == [0, 0]
    assert lr.resolve("Jinx", "v", "sr")["summ_cmd"] is None


# -- 3146: a malformed row costs only itself -----------------------------------

@pytest.mark.parametrize("bad", [
    None, "text", 7, [], {"modes": 5}, {"modes": "sr"},
])
def test_a_malformed_variant_costs_only_itself(store, bad):
    store(_one({"bad": bad, "good": _variant()}, default_per_mode={"sr": "bad"}))
    assert [r["key"] for r in lr.list_variants("Jinx", "sr")] == ["good"]
    assert lr.default_variant("Jinx", "sr") == "good"
    assert lr.resolve("Jinx", "bad", "sr")["ok"] is False
    assert lr.resolve("Jinx", "good", "sr")["ok"] is True


def test_the_declared_default_wins_over_the_first_variant(store):
    store(_one({"a": _variant(), "b": _variant()}, default_per_mode={"sr": "b", "aram": "gone"}))
    assert lr.default_variant("Jinx", "sr") == "b"
    assert lr.default_variant("Jinx", "aram") == "a"


@pytest.mark.parametrize("field", ["runes", "items", "summoners", "build_paths"])
@pytest.mark.parametrize("junk", [5, "Infinity Edge", {"a": 1}, [None, 3]])
def test_a_malformed_field_never_raises(store, field, junk):
    store(_one({"v": _variant(**{field: junk})}))
    row = lr.list_variants("Jinx", "sr")[0]
    assert lr.resolve("Jinx", "v", "sr")["ok"] is True
    assert lr.resolve("Jinx", "v:p", "sr")["ok"] is False
    if field == "items":
        assert row["item_names"] == row["item_ids"] == []
    else:
        assert row["item_names"] == ["Infinity Edge", "Bloodthirster"]


@pytest.mark.parametrize("champ", [5, "x", [1], {"variants": [1]}, {"variants": {}, "default_per_mode": 3}])
@pytest.mark.parametrize("asked", ["Jinx", "jinx"])
def test_a_malformed_champion_has_no_builds(store, champ, asked):
    store({"champions": {"Jinx": champ}})
    assert lr.list_variants(asked, "sr") == []
    assert lr.default_variant(asked, "sr") == ""
    assert lr.resolve(asked, "v", "sr")["ok"] is False


@pytest.mark.parametrize("broken", ['{"champions": {', "[]", '{"champions": []}', "{}"])
def test_a_broken_edit_keeps_the_last_good_builds(store, broken):
    store(_one({"v": _variant()}))
    assert len(lr.list_variants("Jinx", "sr")) == 1
    store(broken)
    assert len(lr.list_variants("Jinx", "sr")) == 1
    store(_one({"v": _variant(), "w": _variant(label="New")}))
    assert len(lr.list_variants("Jinx", "sr")) == 2


def test_a_broken_first_read_is_empty(store):
    store("{")
    assert lr.list_variants("Jinx", "sr") == []


# -- 3147: the mode table ------------------------------------------------------

@pytest.mark.parametrize(("mode", "key"), [
    ("2400", "aram"), (2400, "aram"), ("KIWI", "aram"), ("CHERRY", "arena"),
    ("1700", "arena"), ("TFT", "tft"), ("CLASSIC", "sr"), ("420", "sr"), (None, "sr"),
])
def test_mode_names_and_queue_ids(mode, key):
    assert lr._normalize_mode(mode) == key
