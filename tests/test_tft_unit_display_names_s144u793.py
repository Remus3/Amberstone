"""S144-U-793: the live TFT board names a unit the way the game does.

MEASURED before the fix: tft/tft_standalone.py clean_unit_name strips the
client id's prefix and set suffix and nothing else, so 18 of the 74 Set 18
units in the tracked set data (data/meta/tft_set18_cdragon.json `units`)
reached the live board under a name the game never shows: "KhaZix",
"RekSai", "KogMaw", "Akali_AD", "MasterYi_AD", "GnarSmall", "ElderDragon",
"Sentry" (the game's "Pebbles"), "CrimsonRaptor" ("Mama Beak"), a bare
"Lux" for two Lux forms, and "Lux_Moonbeam" / "Lux_Sunbeam" / "Lux_Coven"
... for the rest. The Post Game Review reads the client's EOG names
("Kha'Zix", "Pebbles"), so one unit had two names one screen apart.

The coach engine reads the same board: tft/engine/comps.py
SetData.resolve_unit_api takes an apiName or the game's display name, and
resolved only 56 of the 74 split names to their own unit (Kha'Zix, Pebbles,
Master Yi and the Lux forms dropped out of every trait count; the two
"Lux" forms resolved to DA_Lux18_Base).

Evidence that the set data's name is the game's: over the 7 recorded EOG
files under the main checkout's gitignored ops/runtime/tft_qa/ (63 distinct
championId values), the EOG `name` equals the set data's `units[].name` for
the same apiName 63 of 63 times, 0 disagreeing, 0 missing. Unlike items
(S144-U-792, where an old id can carry another item's name), a unit row is
keyed by the id the client sends, so the id's own row wins whatever it
spells. An id the data lacks, an empty / non-text / over-long name, or set
files that disagree keep the old split.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tft import tft_standalone as ts
from tft.engine import comps

_ROOT = Path(__file__).resolve().parents[1]
_CDRAGON = _ROOT / "data" / "meta" / "tft_set18_cdragon.json"
_LAST_MATCH = _ROOT / "web" / "data" / "ui_mock" / "last_match_tft.json"


def _units() -> list:
    return json.loads(_CDRAGON.read_text(encoding="utf-8"))["units"]


@pytest.mark.parametrize(("raw", "name"), [
    # punctuation the id drops
    ("DA_18_KhaZix", "Kha'Zix"),
    ("DA_18_RekSai", "Rek'Sai"),
    ("DA_KogMaw18_AD", "Kog'Maw"),
    # a variant suffix the split kept
    ("DA_18_Akali_AD", "Akali"),
    ("DA_18_MasterYi_AD", "Master Yi"),
    ("DA_18_GnarSmall", "Gnar"),
    ("DA_18_ElderDragon", "Elder Dragon"),
    # an id that does not spell the game's name at all
    ("DA_18_Sentry", "Pebbles"),
    ("DA_CrimsonRaptor18", "Mama Beak"),
    # the Lux forms, each its own name (two used to read a bare "Lux")
    ("DA_Lux18_Blackthorn", "Lux (Blackthorn)"),
    ("DA_Lux18_Blossom", "Lux (Blossom)"),
    ("DA_18_Lux_Moonbeam", "Lux (Lunar)"),
    ("DA_18_Lux_Sunbeam", "Lux (Solar)"),
    # names the split already spelled are unchanged
    ("DA_18_Yorick", "Yorick"),
    ("DA_Gromp18_AP", "Gromp"),
    ("DA_Krug18", "Krug"),
])
def test_unit_reads_the_games_name(raw, name):
    assert ts.clean_unit_name(raw) == name


@pytest.mark.parametrize(("raw", "split"), [
    # ids the set data does not carry keep the split
    ("DA_18_NotAUnit", "NotAUnit"),
    ("DA_18_Yorick\u00e9", "Yorick"),
    ("DA_18", "DA_18"),
    ("DA_18_" + "Z" * 300, "Z" * 40),
])
def test_unit_the_set_data_does_not_know_keeps_the_split(raw, split):
    assert ts.clean_unit_name(raw) == split


@pytest.mark.parametrize("raw", ["", None, 7, ["DA_18_KhaZix"]])
def test_non_id_is_empty(raw):
    assert ts.clean_unit_name(raw) == ""


def test_every_set_unit_reads_its_own_row():
    """Over every unit row: the served name is that row's name (ASCII, at
    most 40 chars); none is left on the split."""
    units = _units()
    renamed = 0
    for u in units:
        got = ts.clean_unit_name(u["apiName"])
        assert got.isascii() and 0 < len(got) <= 40, (u["apiName"], got)
        assert got == u["name"].replace(chr(0x2019), "'"), (u["apiName"], got)
        renamed += got != ts._split_unit_name(u["apiName"])
    assert len(units) >= 70 and renamed >= 18, (len(units), renamed)


def test_the_engine_resolves_every_live_unit_name():
    """The live board's names feed the coach engine: each must resolve to
    the unit it names (it was 56 of 74)."""
    setdata = comps.load_set_data(18)
    units = _units()
    missed = [u["apiName"] for u in units
              if setdata.resolve_unit_api(ts.clean_unit_name(u["apiName"]))
              != u["apiName"]]
    assert len(units) >= 70 and not missed, missed


def test_live_board_matches_the_recorded_post_game_names():
    """The recorded Post Game Review fixture (the EOG payload RC served for
    a real game) pairs each board character_id with the client's name: the
    live board must read the same name for the same id."""
    board = json.loads(_LAST_MATCH.read_text(encoding="utf-8"))["match"]["board"]
    pairs = [(u["character_id"], u["name"]) for u in board]
    assert len(pairs) >= 8, pairs
    assert [ts.clean_unit_name(cid) for cid, _ in pairs] == [n for _, n in pairs]


def test_live_board_piece_carries_the_games_name():
    out = ts._board([{"championName": "DA_18_KhaZix", "starLevel": 2,
                      "itemNames": []},
                     {"championName": "DA_18_Sentry", "starLevel": 1,
                      "itemNames": []}])
    assert [u["name"] for u in out] == ["Kha'Zix", "Pebbles"]


def _reset():
    ts._UNIT_NAMES["map"] = None


def test_names_are_not_read_from_a_missing_set_file(tmp_path, monkeypatch):
    monkeypatch.setattr(ts._tft_set, "meta_dir", lambda root=None: tmp_path)
    monkeypatch.setitem(ts._UNIT_NAMES, "map", None)
    try:
        assert ts.clean_unit_name("DA_18_KhaZix") == "KhaZix"
    finally:
        _reset()


def test_conflicting_set_names_keep_the_split(tmp_path, monkeypatch):
    for n, name in ((17, "Kha'Zix"), (18, "Khazix")):
        (tmp_path / f"tft_set{n}_cdragon.json").write_text(json.dumps(
            {"units": [{"apiName": "DA_18_KhaZix", "name": name}]}),
            encoding="utf-8")
    monkeypatch.setattr(ts._tft_set, "meta_dir", lambda root=None: tmp_path)
    monkeypatch.setitem(ts._UNIT_NAMES, "map", None)
    try:
        assert ts.clean_unit_name("DA_18_KhaZix") == "KhaZix"
    finally:
        _reset()


@pytest.mark.parametrize("name", [
    "", "   ", None, 7, ["Kha'Zix"], "K" * 41, "\u00e9\u00e9",
])
def test_an_unusable_name_keeps_the_split(tmp_path, monkeypatch, name):
    (tmp_path / "tft_set18_cdragon.json").write_text(json.dumps(
        {"units": [{"apiName": "DA_18_KhaZix", "name": name}, "junk", 7]}),
        encoding="utf-8")
    monkeypatch.setattr(ts._tft_set, "meta_dir", lambda root=None: tmp_path)
    monkeypatch.setitem(ts._UNIT_NAMES, "map", None)
    try:
        assert ts.clean_unit_name("DA_18_KhaZix") == "KhaZix"
    finally:
        _reset()


def test_a_curly_apostrophe_and_extra_spaces_are_normalised(tmp_path,
                                                            monkeypatch):
    (tmp_path / "tft_set18_cdragon.json").write_text(json.dumps(
        {"units": [{"apiName": "DA_18_KhaZix",
                    "name": " Kha\u2019Zix  the\tHunter "}]}),
        encoding="utf-8")
    monkeypatch.setattr(ts._tft_set, "meta_dir", lambda root=None: tmp_path)
    monkeypatch.setitem(ts._UNIT_NAMES, "map", None)
    try:
        assert ts.clean_unit_name("DA_18_KhaZix") == "Kha'Zix the Hunter"
    finally:
        _reset()


def test_a_units_list_that_is_not_a_list_never_raises(tmp_path, monkeypatch):
    (tmp_path / "tft_set18_cdragon.json").write_text(
        json.dumps({"units": {"DA_18_KhaZix": "Kha'Zix"}}), encoding="utf-8")
    (tmp_path / "tft_set17_cdragon.json").write_text("{not json",
                                                     encoding="utf-8")
    monkeypatch.setattr(ts._tft_set, "meta_dir", lambda root=None: tmp_path)
    monkeypatch.setitem(ts._UNIT_NAMES, "map", None)
    try:
        assert ts.clean_unit_name("DA_18_KhaZix") == "KhaZix"
    finally:
        _reset()
