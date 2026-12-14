"""S144-U-795: a DA_ item id reads the game's own name for it.

MEASURED before the fix (recorded EOG files, ops/runtime/tft_qa, read
only): of the 77 recorded DA_ item ids that have a row in the ingested set
data (data/meta/tft_set*_cdragon.json), that row's name equals the client's
own EOG display string for 77 of 77. clean_item_name served the recorded
string for 75: S144-U-792 took the set data's name only when it spelled the
id's letters, so the live board read "Slayer Emblem" and "Navori
Flickerblade" where the Post Game Review card of the same game read
"Ravager Emblem" and "Flickerblades". The same guard kept the "18" set
suffix and the client's category word on 313 more DA_ ids ("Lucky718",
"Abandon Ship18", "Consumable Champion Duplicator").

RULING (S144-U-795, reverses the two S144-U-792 "never renamed" pins): a
DA_ id's own set-data row wins whenever the set files agree on one usable
name (ASCII after the curly apostrophe fold, at most 40 chars). DA_ is the
client's live id form, the form the EOG evidence vouches for. Every other
prefix keeps S144-U-792's letters-only rule (the set data calls
TFT_Item_RapidFireCannon "Red Buff"), and an own-row name that does not
spell the split is never lent to another id through the split map.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from tft import tft_standalone as ts

_ROOT = Path(__file__).resolve().parents[1]
_META = _ROOT / "data" / "meta"


def _fold(s: str) -> str:
    return re.sub(r"[^0-9a-z]", "", s.casefold())


def _own_rows() -> dict:
    rows: dict = {}
    for path in sorted(_META.glob("tft_set*_cdragon.json")):
        items = json.loads(path.read_text(encoding="utf-8")).get("items")
        for it in items if isinstance(items, list) else []:
            if isinstance(it, dict) and isinstance(it.get("apiName"), str):
                rows.setdefault(it["apiName"], set()).add(it.get("name"))
    return rows


@pytest.mark.parametrize(("raw", "name"), [
    # the two recorded EOG strings the letters-only rule missed
    ("DA_18_EmblemSlayer", "Ravager Emblem"),
    ("DA_Artifact_NavoriFlickerblade", "Flickerblades"),
    # the set suffix and the client's category word are not the game's
    ("DA_Lucky718", "Lucky 7"),
    ("DA_AbandonShip18", "Abandon Ship"),
    ("DA_BunchOBelts18", "Bunch-o'-Belts"),
    ("DA_Consumable_ChampionDuplicator", "Champion Duplicator"),
    ("DA_Item_Artifact_TalismanOfAscension", "Talisman of Ascension"),
    ("DA_18_AfterShock_Upgrade", "Aftershock"),
    # the S144-U-792 restorations still hold
    ("DA_GuinsoosRageblade", "Guinsoo's Rageblade"),
    ("DA_Component_BFSword", "B.F. Sword"),
    ("DA_Component_TearOfTheGoddess", "Tear Of The Goddess"),
])
def test_da_id_reads_its_own_row(raw, name):
    assert ts.clean_item_name(raw) == name


@pytest.mark.parametrize(("raw", "split"), [
    # not the DA_ form: the letters-only rule still guards these
    ("TFT_Item_RapidFireCannon", "Rapid Fire Cannon"),
    ("TFT4_Item_OrnnMuramana", "Ornn Muramana"),
    # an id the set data lacks never borrows an own-row rename
    ("DA_NotARealItem", "Not A Real Item"),
    ("DA_Artifact_NavoriFlickerbladeRadiant", "Radiant Navori Flickerblade"),
])
def test_other_ids_keep_the_letters_only_rule(raw, split):
    assert ts.clean_item_name(raw) == split


def test_every_da_row_is_served_and_every_other_id_spells_its_split():
    """Over every item id in the set data: a DA_ id with one agreeing usable
    own name serves exactly that name; every other id serves a name with
    the letters and digits of its split; all are ASCII and fit 40."""
    served_own = 0
    for raw, names in _own_rows().items():
        got = ts.clean_item_name(raw)
        split = ts._split_item_name(raw)
        assert got.isascii() and len(got) <= 40, (raw, got)
        own = next(iter(names)) if len(names) == 1 else None
        if isinstance(own, str):
            own = " ".join(own.replace(chr(0x2019), "'").split())
        if (raw.startswith("DA_") and isinstance(own, str) and own
                and own.isascii() and len(own) <= 40):
            assert got == own, (raw, got, own)
            served_own += 1
        else:
            assert _fold(got) == _fold(split), (raw, got, split)
    assert served_own >= 300, served_own  # an empty index must not pass


def _set_files(tmp_path, monkeypatch, rows_by_set):
    for n, rows in rows_by_set.items():
        (tmp_path / f"tft_set{n}_cdragon.json").write_text(json.dumps(
            {"items": [{"apiName": a, "name": nm} for a, nm in rows]}),
            encoding="utf-8")
    monkeypatch.setattr(ts._tft_set, "meta_dir", lambda root=None: tmp_path)
    monkeypatch.setitem(ts._ITEM_NAMES, "map", None)


def test_unusable_own_rows_keep_the_split(tmp_path, monkeypatch):
    _set_files(tmp_path, monkeypatch, {18: [
        ("DA_18_EmblemSlayer", "R" * 41),
        ("DA_Lucky718", ""),
        ("DA_AbandonShip18", None),
    ]})
    try:
        assert ts.clean_item_name("DA_18_EmblemSlayer") == "Slayer Emblem"
        assert ts.clean_item_name("DA_Lucky718") == "Lucky718"
        assert ts.clean_item_name("DA_AbandonShip18") == "Abandon Ship18"
    finally:
        ts._ITEM_NAMES["map"] = None


def test_conflicting_own_rows_keep_the_split(tmp_path, monkeypatch):
    _set_files(tmp_path, monkeypatch, {
        17: [("DA_18_EmblemSlayer", "Slayer Emblem Prime")],
        18: [("DA_18_EmblemSlayer", "Ravager Emblem")],
    })
    try:
        assert ts.clean_item_name("DA_18_EmblemSlayer") == "Slayer Emblem"
    finally:
        ts._ITEM_NAMES["map"] = None


def test_an_own_row_rename_is_never_lent_through_the_split(tmp_path,
                                                           monkeypatch):
    _set_files(tmp_path, monkeypatch, {18: [
        ("DA_Artifact_NavoriFlickerblade", "Flickerblades"),
        ("TFT_Item_Artifact_NavoriFlickerblade", "Flickerblades"),
    ]})
    try:
        assert ts.clean_item_name("DA_Artifact_NavoriFlickerblade") == (
            "Flickerblades")
        # not DA_: the letters-only rule, and no loan from the DA_ row
        assert ts.clean_item_name("TFT_Item_Artifact_NavoriFlickerblade") == (
            "Navori Flickerblade")
        assert ts.clean_item_name("DA_NavoriFlickerblade") == (
            "Navori Flickerblade")
    finally:
        ts._ITEM_NAMES["map"] = None
