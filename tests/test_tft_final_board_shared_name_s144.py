"""S144-R-79: units that share a display name on a TFT final board.

Set 19 has two units named "Akali" with different traits. A board unit is
looked up by its client id, and the name-keyed mirror of a runtime extract
holds only what every unit of a name has in common, so a reader that has a
name alone counts too few traits rather than one the board does not have.
"""
from __future__ import annotations

import pytest

from tft import setdata_cache as sc
from tft import tft_final_board as fb

KDA = {"apiName": "DA_AkaliKDA19", "name": "Akali", "cost": 2, "traits": ["K/DA"]}
TRUE = {"apiName": "DA_Akali_TrueDamage19", "name": "Akali", "cost": 4, "traits": ["True Damage"]}
KAISA = {"apiName": "DA_Kaisa19", "name": "Kai'Sa", "cost": 5, "traits": ["K/DA"]}
BY_API = {u["apiName"]: u["traits"] for u in (KDA, TRUE, KAISA)}
BY_NAME = {"Akali": [], "Kai'Sa": ["K/DA"]}


def _counts(*units, by_name=None):
    rows = fb.trait_counts_from_board(list(units), BY_NAME if by_name is None else by_name,
                                      traits_by_api=BY_API)
    return {r["name"]: r["units"] for r in rows}


def _unit(api, name):
    return {"character_id": api, "name": name, "items": []}


@pytest.mark.parametrize(("unit", "want"), [
    (_unit("DA_AkaliKDA19", "Akali KDA"), {"K/DA": 1}),
    (_unit("DA_Akali_TrueDamage19", "Akali"), {"True Damage": 1}),
    (_unit("DA_Kaisa19", "Kaisa"), {"K/DA": 1}),
], ids=["kda", "true-damage", "respelled"])
def test_a_unit_is_counted_by_its_id(unit, want):
    assert _counts(unit) == want


def test_two_units_of_one_name_both_count():
    assert _counts(_unit("DA_AkaliKDA19", "Akali"), _unit("DA_Akali_TrueDamage19", "Akali")) == {
        "K/DA": 1, "True Damage": 1}


def test_a_second_copy_of_a_unit_counts_once():
    assert _counts(_unit("DA_Kaisa19", "Kaisa"), _unit("DA_Kaisa19", "Kaisa")) == {"K/DA": 1}


def test_the_name_table_serves_only_a_unit_with_no_id():
    assert _counts({"name": "Kai'Sa"}) == {"K/DA": 1}
    # An id the set file does not hold is not read as another unit of its name.
    assert _counts(_unit("DA_Nobody19", "Kai'Sa")) == {}


def test_without_the_id_table_the_name_still_counts():
    rows = fb.trait_counts_from_board([_unit("DA_Kaisa19", "Kai'Sa")], BY_NAME)
    assert rows == [{"name": "K/DA", "units": 1}]


def test_final_from_record_counts_the_stored_board_by_id(tmp_path):
    meta = tmp_path / "data" / "meta"
    meta.mkdir(parents=True)
    import json
    doc = {"units": [KDA, TRUE, KAISA], "unit_traits": BY_NAME, "items": [],
           "traits": [{"name": "K/DA", "breakpoints": [2, 5]},
                      {"name": "True Damage", "breakpoints": [2]}]}
    (meta / "tft_set19_cdragon.json").write_text(json.dumps(doc), encoding="utf-8")
    rec = {"game_id": 1000000001, "local_placement": 2, "set_core_name": "TFTSet19",
           "players": [{"is_local": True, "traits": [],
                        "board": [_unit("DA_AkaliKDA19", "Akali KDA"),
                                  _unit("DA_Kaisa19", "Kaisa")]}]}
    assert fb.final_from_record(rec, root=tmp_path)["traits"] == ["K/DA 2"]


def _finish(*units):
    build = sc._Build(19, "ddragon", False, [], [], [], [])
    build.units.extend(dict(u) for u in units)
    return sc._finish(build)


def test_the_name_mirror_keeps_only_the_traits_a_name_shares():
    got = _finish(KDA, TRUE, KAISA)
    assert got["unit_traits"] == {"Akali": [], "Kai'Sa": ["K/DA"]}
    assert got["unit_costs"] == {"Akali": 2, "Kai'Sa": 5}


def test_the_same_unit_twice_keeps_its_traits():
    twin = {**KAISA, "apiName": "DA_Kaisa19_Alt", "traits": ["Slayer", "K/DA"]}
    assert _finish({**KAISA, "traits": ["K/DA", "Slayer"]}, twin)["unit_traits"] == {
        "Kai'Sa": ["K/DA", "Slayer"]}
