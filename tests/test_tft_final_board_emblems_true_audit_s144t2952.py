"""S144-R-85 / S144-T-2952: which trait an emblem item grants on a TFT final board.

The per-round file and the gameclient block name an item from its client id,
and that name can differ from the set's: DA_18_EmblemSlayer reads "Slayer
Emblem" although Set 18 calls it "Ravager Emblem". The trait comes from the
set's own extract, by item id; a name that is no trait of the set never counts.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tft import tft_final_board as fb
from tft import tft_placement as tp

REPO = Path(__file__).resolve().parent.parent
GID = 1000000001
SID = 4242


def _piece(champion, *items):
    return {"championName": champion, "starLevel": 1, "price": 1, "itemNames": list(items)}


def _final(*pieces, set_core="TFTSet18", root=REPO):
    """Rate a per-round document through the real parser and merge."""
    doc = {"gameId": GID, "queueId": 1090, "queueType": "NORMAL_TFT",
           "statsBlock": {"setCoreName": set_core, "gameLengthSeconds": 1800,
                          "players": [{"playerId": SID, "ffaStanding": 1, "health": 10,
                                       "boardPieces": list(pieces)}]}}
    rec = tp.merge(tp.parse_gameclient_eog(doc, now=1761400000.0, local_summoner_id=SID), None)
    fin = fb.final_from_record(rec, root=root)
    assert fin is not None
    return fin


def _units_of(trait, count, *, without=()):
    """`count` Set 18 champion ids that carry `trait` and none of `without`."""
    doc = json.loads((REPO / "data/meta/tft_set18_cdragon.json").read_text(encoding="utf-8"))
    table = doc["unit_traits"]
    out = []
    for unit in doc["units"]:
        api, name = unit["apiName"], unit["name"]
        traits = table.get(name) or []
        if tp.display_from_id(api) != name or set(without) & set(traits):
            continue
        if trait is None or trait in traits:
            out.append(api)
    assert len(out) >= count, (trait, out)
    return out[:count]


def _count(fin, trait):
    return next((int(t.rsplit(" ", 1)[1]) for t in fin["traits"] if t.rsplit(" ", 1)[0] == trait), 0)


def test_a_renamed_emblem_counts_toward_its_real_trait():
    ravagers = _units_of("Ravager", 3)
    holder = _units_of(None, 1, without=("Ravager",))[0]
    fin = _final(*[_piece(c) for c in ravagers], _piece(holder, "DA_18_EmblemSlayer"))
    assert _count(fin, "Ravager") == 4
    assert not any(t.startswith("Slayer") for t in fin["traits"])


def test_an_augment_emblem_counts_toward_its_trait():
    holders = _units_of(None, 2, without=("Flora Fatalis",))
    fin = _final(*[_piece(c, "DA_18_EmblemFloraFatalisAugment") for c in holders])
    assert _count(fin, "Flora Fatalis") == 2
    assert not any("Augment" in t for t in fin["traits"])


def test_an_emblem_on_a_native_unit_counts_once():
    ravagers = _units_of("Ravager", 2)
    fin = _final(_piece(ravagers[0], "DA_18_EmblemSlayer"), _piece(ravagers[1]))
    assert _count(fin, "Ravager") == 2


def test_phantom_emblems_grant_no_trait():
    holders = _units_of(None, 2)
    fin = _final(*[_piece(c, "DA_PhantomEmblem18") for c in holders])
    assert not any(t.startswith("Phantom") for t in fin["traits"])
    assert "Phantom" not in fin["comp"]


def test_a_set_without_an_extract_keeps_the_name_rule(tmp_path):
    fin = _final(_piece("TFT97_Ann", "TFT97_Item_EmblemLunar"),
                 _piece("TFT97_Bob", "TFT97_Item_EmblemLunar"),
                 set_core="TFTSet97", root=tmp_path)
    assert fin["traits"] == ["Lunar 2"]


def _stored(traits, board=(), set_core="TFTSet18", root=REPO):
    rec = {"game_id": GID, "local_placement": 2, "set_core_name": set_core,
           "players": [{"is_local": True, "board": list(board), "traits": traits}]}
    return fb.final_from_record(rec, root=root)["traits"]


def _eog_final(*pieces, set_core="TFTSet18", root=REPO):
    """Rate a tft-eog-stats document, whose units carry their own traits."""
    doc = {"gameId": GID, "players": [{"isLocalPlayer": True, "ffaStanding": 2,
                                       "setCoreName": set_core, "boardPieces": list(pieces)}]}
    rec = tp.merge(tp.parse_eog(doc, now=1761400000.0), None)
    return fb.final_from_record(rec, root=root)["traits"]


def _eog_piece(champion, trait, trait_id, *items):
    return {"championId": champion, "name": champion, "level": 1, "price": 1,
            "traits": [{"id": trait_id, "name": trait}],
            "items": [{"nameId": "X_" + i.replace(" ", ""), "name": i} for i in items]}


def test_a_stored_emblem_only_phantom_is_not_rated():
    # Records already in the store: tft_placement._eog_trait_counts counted the name.
    got = _eog_final(_eog_piece("A", "Lunar", "DA_18_Lunar", "Phantom Emblem"),
                     _eog_piece("B", "Lunar", "DA_18_Lunar", "Phantom Emblem"))
    assert got == ["Lunar 2"]


def test_a_stored_real_emblem_still_counts():
    got = _eog_final(_eog_piece("A", "Lunar", "DA_18_Lunar"),
                     _eog_piece("B", "Hunter", "DA_18_Hunter", "Lunar Emblem"))
    assert got == ["Lunar 2"]


def test_a_stored_real_trait_held_only_through_emblems_still_counts():
    got = _eog_final(_eog_piece("A", "Hunter", "DA_18_Hunter", "Lunar Emblem"),
                     _eog_piece("B", "Hunter", "DA_18_Hunter", "Lunar Emblem"))
    assert got == ["Hunter 2", "Lunar 2"]


@pytest.mark.parametrize("items", [(), ("Old Name Emblem",)])
def test_a_native_trait_without_an_id_is_kept_when_the_extract_lacks_it(items):
    # Verifier round 1: the client may send a trait with a name and no id.
    got = _eog_final(_eog_piece("A", "Old Name", "", *items), _eog_piece("B", "Old Name", ""))
    assert got == ["Old Name 2"]


_PHANTOM_BOARD = ({"name": "A", "items": [{"name": "New Trait Emblem"}]},)


@pytest.mark.parametrize("extra", [{"id": "DA_18_NewTrait"}, {"id": None, "tier": 1}])
def test_a_trait_with_an_id_or_a_tier_is_kept(extra):
    traits = [{"name": "New Trait", "units": 2, **extra}]
    assert _stored(traits, _PHANTOM_BOARD) == ["New Trait 2"]


def test_a_stored_emblem_name_is_kept_without_an_extract(tmp_path):
    traits = [{"name": "New Trait", "id": None, "units": 2}]
    assert _stored(traits, _PHANTOM_BOARD, "TFTSet97", tmp_path) == ["New Trait 2"]


def test_junk_trait_entries_and_names_do_not_raise():
    board = ({"name": "A", "items": [{"name": "Phantom Emblem"}], "traits": ["junk", {"name": []}]},)
    traits = ["junk", {"name": ["x"], "units": 2}, {"name": "Lunar", "units": 2}]
    assert _stored(traits, board) == ["Lunar 2"]


# -- a damaged extract or id costs that part, never the rating -----------------------

@pytest.fixture
def extract(monkeypatch):
    def _install(doc):
        monkeypatch.setattr(fb, "_cdragon", lambda *_a, **_k: doc)
    return _install


@pytest.mark.parametrize("junk", [5, True, "Lunar", {"name": "Lunar"}])
def test_a_wrong_typed_extract_section_reads_as_empty(extract, junk):
    extract({"traits": junk, "items": junk, "unit_traits": junk})
    assert _stored([{"name": "Lunar", "id": None, "units": 2}]) == ["Lunar 2"]
    assert fb.emblem_traits(18) == {}


@pytest.mark.parametrize("junk", [5, True, "23", {"2": 2}])
def test_wrong_typed_breakpoints_cost_only_that_trait(extract, junk):
    extract({"traits": [{"name": "Lunar", "breakpoints": junk},
                        {"name": "Hunter", "breakpoints": [2, 4]}]})
    assert fb.trait_breakpoints(18) == {"Hunter": [2, 4]}


def test_junk_extract_items_are_skipped(extract):
    extract({"traits": [{"name": "Lunar", "breakpoints": [2]}, {"name": 7}, "junk"],
             "items": ["junk", {"apiName": 5, "name": "Lunar Emblem"},
                       {"apiName": "X_EmblemA", "name": None},
                       {"apiName": "X_Sword", "name": "Lunar Emblem"},
                       {"apiName": "X_EmblemMoon", "name": "Lunar Emblem"}]})
    assert fb.emblem_traits(18) == {"X_EmblemMoon": "Lunar"}


def test_an_absurdly_long_digit_string_names_no_game():
    # int() refuses more than 4300 digits with ValueError.
    assert fb._game_id("9" * 5000) is None
