"""S144-U-792: the live TFT board names an item the way the game does.

MEASURED before the fix (headless Chromium, ?ui_mock=1, 1920x920): the
Active Match TFT board of the recorded round row read "BF Sword / Guinsoos
Rageblade" while the Post Game Review card of a game from the same set read
"Guinsoo's Rageblade". The live name comes from tft/tft_standalone.py
clean_item_name, a camel split of the client id (DA_GuinsoosRageblade) that
cannot know the apostrophe or the dots; the post-game name is the client's
own EOG display string. One item, two spellings, one screen apart.

The tracked set data (data/meta/tft_set18_cdragon.json, the CDragon extract
the TFT engine already reads) carries the game's name for every id, and it
agrees with the recorded EOG strings (ops/runtime/tft_qa evidence: "Hand Of
Justice", "Tear Of The Goddess"). clean_item_name now takes that name when it
differs from the camel split ONLY in punctuation, spacing or case: it
restores what the id dropped and never renames an item (an Ornn artifact or
a set-renamed emblem keeps the split, so the board never shows a name the id
does not spell, and an id the data names otherwise never borrows another
id's name). An id the set data does not know takes the name every id with
its split agrees on, else keeps the split.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from tft import tft_standalone as ts

_ROOT = Path(__file__).resolve().parents[1]
_CDRAGON = _ROOT / "data" / "meta" / "tft_set18_cdragon.json"
_ROUND = _ROOT / "web" / "data" / "ui_mock" / "active_match_tft_round.json"
_SNAP_TFT = _ROOT / "tests" / "snapshot_panels" / "fixtures" / "tft.json"


def _fold(s: str) -> str:
    return re.sub(r"[^0-9a-z]", "", s.casefold())


@pytest.mark.parametrize(("raw", "name"), [
    # the recorded round row's two items
    ("DA_Component_BFSword", "B.F. Sword"),
    ("DA_GuinsoosRageblade", "Guinsoo's Rageblade"),
    # the same item under the older id prefix and as a Radiant
    ("TFT_Item_GuinsoosRageblade", "Guinsoo's Rageblade"),
    ("DA_GuinsoosRagebladeRadiant", "Radiant Guinsoo's Rageblade"),
    ("DA_KrakensFury_Radiant", "Radiant Kraken's Fury"),
    ("DA_ThiefsGlovesRadiant", "Radiant Thief's Gloves"),
    # the game's case, as the recorded EOG strings spell it
    ("DA_Component_TearOfTheGoddess", "Tear Of The Goddess"),
    ("DA_HandOfJustice", "Hand Of Justice"),
    ("DA_18_CircleofElders", "Circle of Elders"),
])
def test_item_reads_the_games_name(raw, name):
    assert ts.clean_item_name(raw) == name


@pytest.mark.parametrize(("raw", "split"), [
    # the set data names these something the id does not spell: never renamed
    # (S144-U-795 moved DA_18_EmblemSlayer and DA_Artifact_NavoriFlickerblade
    # to their own rows, the recorded EOG strings; a DA_ id's own row wins,
    # tests/test_tft_item_own_row_s144u795.py)
    ("TFT4_Item_OrnnMuramana", "Ornn Muramana"),
    # an id the data names otherwise never borrows another id's name: the
    # data calls TFT_Item_RapidFireCannon "Red Buff", and only
    # DA_Artifact_RapidFireCannon is "Rapid Firecannon"
    ("TFT_Item_RapidFireCannon", "Rapid Fire Cannon"),
    ("DA_Artifact_RapidFireCannon", "Rapid Firecannon"),
    # ids the set data does not carry keep the split
    ("DA_NotARealItem", "Not A Real Item"),
    ("DA_Component", "Component"),
    ("DA_Radiant", "Radiant"),
])
def test_item_the_set_data_cannot_vouch_for_keeps_the_split(raw, split):
    assert ts.clean_item_name(raw) == split


@pytest.mark.parametrize("raw", ["", None, 7, ["DA_InfinityEdge"]])
def test_non_id_is_empty(raw):
    assert ts.clean_item_name(raw) == ""


def test_every_restored_name_only_restores_punctuation_and_fits():
    """Every restored non-DA_ item name only restores punctuation and fits.

    Over every non-DA_ item id in the set data: the served name is ASCII,
    at most 40 chars, and spells the same letters and digits as the id's
    split. (A DA_ id takes its own row since S144-U-795; that file pins it.)
    """
    items = json.loads(_CDRAGON.read_text(encoding="utf-8"))["items"]
    restored = 0
    for it in items:
        raw = it.get("apiName")
        if isinstance(raw, str) and raw.startswith("DA_"):
            continue
        got = ts.clean_item_name(raw)
        split = ts._split_item_name(raw)
        assert got.isascii() and len(got) <= 40, (raw, got)
        assert _fold(got) == _fold(split), (raw, got, split)
        if got != split:
            restored += 1
            assert got == it["name"], (raw, got, it["name"])
    # an empty index must not pass (25 non-DA_ restorations measured in
    # S144-U-795; the DA_ ids moved to the own-row file)
    assert restored >= 20, restored


def test_names_are_not_restored_from_a_missing_set_file(tmp_path, monkeypatch):
    monkeypatch.setattr(ts._tft_set, "meta_dir", lambda root=None: tmp_path)
    monkeypatch.setitem(ts._ITEM_NAMES, "map", None)
    try:
        assert ts.clean_item_name("DA_GuinsoosRageblade") == "Guinsoos Rageblade"
    finally:
        ts._ITEM_NAMES["map"] = None


def test_conflicting_set_names_keep_the_split(tmp_path, monkeypatch):
    for n, name in ((17, "Guinsoo's Rageblade"), (18, "Guinsoos' Rageblade")):
        (tmp_path / f"tft_set{n}_cdragon.json").write_text(json.dumps(
            {"items": [{"apiName": "DA_GuinsoosRageblade", "name": name}]}),
            encoding="utf-8")
    monkeypatch.setattr(ts._tft_set, "meta_dir", lambda root=None: tmp_path)
    monkeypatch.setitem(ts._ITEM_NAMES, "map", None)
    try:
        assert ts.clean_item_name("DA_GuinsoosRageblade") == "Guinsoos Rageblade"
    finally:
        ts._ITEM_NAMES["map"] = None


@pytest.mark.parametrize("path", [_ROUND, _SNAP_TFT])
def test_recorded_round_fixtures_carry_the_producer_form(path):
    """The fixtures whose item names are clean_item_name output (their notes
    say so) carry what the producer emits now."""
    data = json.loads(path.read_text(encoding="utf-8"))
    names = [i for u in data["coach"]["tft_board"] for i in u["items"]]
    if "board" in (data.get("liveclient") or {}):
        names += [i for u in data["liveclient"]["board"] for i in u["items"]]
    assert "B.F. Sword" in names and "Guinsoo's Rageblade" in names, names
    assert not {"BF Sword", "Guinsoos Rageblade"} & set(names), names
