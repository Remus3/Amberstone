"""S144-U-796: a TFT<n>_ unit id reads the game's name, never "TFT".

MEASURED before the fix: tft/tft_standalone.py _split_unit_name strips a
DA_ prefix, then a set suffix `\\d+(?:_[A-Za-z0-9]+)?$`. Set 18 ids are DA_
ids ("DA_18_Yorick"), but every older set's CommunityDragon apiName is
TFT<n>_<Name> ("TFT17_TwistedFate"; the repo's own Set 17 tools use that
shape: scripts/team_planner_sync.py _UNIT_ID_RE, scripts/probe_missing_codes
.py, scripts/discover_champion_codes.py). The suffix rule read
"17_TwistedFate" as a set suffix and cut it, so EVERY such id reached the
live board as "TFT" (TFT17_TwistedFate, TFT17_Jhin, TFT9_Ahri ... all
"TFT"), nine identical chips on a Set 17 revival board (queue 6110, still
offered beside Set 18, tft/tft_set.py). Set 17 has no tft_set17_cdragon.json,
so the S144-U-793 own-row lookup could not catch it.

Ruling: a TFT<n>_ id drops its prefix and is never suffix-cut. Its name is
then looked up in set n's own roster (data/meta/tft_set<n>_meta.json
`champions_set<n>`, re-derived from CommunityDragon, the game's names) by a
letters-and-digits key, so "TFT17_TwistedFate" reads "Twisted Fate" and
"TFT17_KaiSa" "Kai'Sa". A roster is never lent to another set. A key two
roster names share is dropped. An id the roster lacks keeps the bare
suffix ("TFT17_Summon" -> "Summon"), never "TFT".
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tft import tft_standalone as ts

_ROOT = Path(__file__).resolve().parents[1]
_META17 = _ROOT / "data" / "meta" / "tft_set17_meta.json"


def _roster17() -> list:
    return json.loads(_META17.read_text(encoding="utf-8"))["champions_set17"]


@pytest.mark.parametrize(("raw", "name"), [
    # the ids the repo's own Set 17 tools send / probe
    ("TFT17_TwistedFate", "Twisted Fate"),
    ("TFT17_Jhin", "Jhin"),
    ("TFT17_Gnar", "Gnar"),
    ("TFT17_KaiSa", "Kai'Sa"),
    ("TFT17_Kaisa", "Kai'Sa"),
    ("TFT17_BelVeth", "Bel'Veth"),
    ("TFT17_LeBlanc", "LeBlanc"),
    ("TFT17_Chogath", "Cho'Gath"),
    ("TFT17_MissFortune", "Miss Fortune"),
    ("TFT17_AurelionSol", "Aurelion Sol"),
    ("TFT17_MasterYi", "Master Yi"),
    ("TFT17_TahmKench", "Tahm Kench"),
    # the two shapes discover_champion_codes tries for the Mech
    ("TFT17_TheMightyMech", "The Mighty Mech"),
    ("TFT17_MightyMech", "The Mighty Mech"),
    # the planner list calls it "Nunu"; the game's name is the roster's
    ("TFT17_Nunu", "Nunu & Willump"),
    ("TFT17_NunuWillump", "Nunu & Willump"),
])
def test_set17_id_reads_the_games_name(raw, name):
    assert ts.clean_unit_name(raw) == name


@pytest.mark.parametrize(("raw", "split"), [
    # no roster row: the bare suffix, never "TFT"
    ("TFT17_Summon", "Summon"),
    ("TFT17_NotAUnit", "NotAUnit"),
    # a set with no roster file
    ("TFT9_Ahri", "Ahri"),
    ("TFT13_Jinx", "Jinx"),
    # a variant tail is kept, not cut as a set suffix
    ("TFT16_Lux_Moonbeam", "Lux_Moonbeam"),
    ("TFT17_Summon2", "Summon2"),
    # over-long / non-ASCII
    ("TFT17_" + "Z" * 300, "Z" * 40),
    ("TFT17_Jhin\u00e9", "Jhin"),
])
def test_unknown_prefixed_id_keeps_the_bare_suffix(raw, split):
    assert ts.clean_unit_name(raw) == split


@pytest.mark.parametrize("raw", [
    "TFT17_TwistedFate", "TFT9_Ahri", "TFT13_Jinx", "TFT1_Garen",
    "TFT16_Jinx", "TFT17_Summon",
])
def test_no_prefixed_id_reads_tft(raw):
    assert ts.clean_unit_name(raw) not in ("", "TFT")


@pytest.mark.parametrize(("raw", "name"), [
    # Set 18 DA_ ids are untouched (S144-U-793)
    ("DA_18_KhaZix", "Kha'Zix"),
    ("DA_18_Yorick", "Yorick"),
    ("DA_Gromp18_AP", "Gromp"),
    ("DA_Krug18", "Krug"),
    # a bare "TFT17" (no unit part) is not a prefixed id
    ("TFT17", "TFT"),
])
def test_other_ids_are_unchanged(raw, name):
    assert ts.clean_unit_name(raw) == name


def test_every_set17_roster_name_is_reached_from_its_id():
    """Every name on the Set 17 roster is served for the id that spells it
    without punctuation (TFT17_ + its letters and digits)."""
    missed = []
    for name in _roster17():
        raw = "TFT17_" + "".join(c for c in name if c.isalnum())
        if ts.clean_unit_name(raw) != name:
            missed.append((raw, ts.clean_unit_name(raw), name))
    assert len(_roster17()) >= 60
    assert not missed, missed


def test_a_roster_is_never_lent_to_another_set():
    # Twisted Fate is on the Set 17 roster; a Set 16 id keeps its split.
    assert ts.clean_unit_name("TFT16_TwistedFate") == "TwistedFate"


def test_live_board_piece_carries_the_games_name():
    board = ts._board([
        {"championName": "TFT17_TwistedFate", "starLevel": 2,
         "itemNames": []},
        {"championName": "TFT17_KaiSa", "starLevel": 1, "itemNames": []},
    ])
    assert [b["name"] for b in board] == ["Twisted Fate", "Kai'Sa"]


def _reset():
    ts._ROSTER_NAMES.clear()


def _meta(tmp_path, n, roster):
    (tmp_path / f"tft_set{n}_meta.json").write_text(
        json.dumps({f"champions_set{n}": roster}), encoding="utf-8")


def test_a_missing_roster_file_keeps_the_split(tmp_path, monkeypatch):
    monkeypatch.setattr(ts._tft_set, "meta_dir", lambda root=None: tmp_path)
    _reset()
    try:
        assert ts.clean_unit_name("TFT17_TwistedFate") == "TwistedFate"
    finally:
        _reset()


def test_a_key_two_names_share_keeps_the_split(tmp_path, monkeypatch):
    _meta(tmp_path, 17, ["Kai'Sa", "Kaisa", "Jhin"])
    monkeypatch.setattr(ts._tft_set, "meta_dir", lambda root=None: tmp_path)
    _reset()
    try:
        assert ts.clean_unit_name("TFT17_KaiSa") == "KaiSa"
        assert ts.clean_unit_name("TFT17_Jhin") == "Jhin"
    finally:
        _reset()


@pytest.mark.parametrize("roster", [
    None, 7, "Twisted Fate", {"TwistedFate": "Twisted Fate"},
    ["", "   ", None, 7, ["Twisted Fate"], "T" * 41, "\u00e9\u00e9"],
])
def test_an_unusable_roster_never_raises(tmp_path, monkeypatch, roster):
    _meta(tmp_path, 17, roster)
    monkeypatch.setattr(ts._tft_set, "meta_dir", lambda root=None: tmp_path)
    _reset()
    try:
        assert ts.clean_unit_name("TFT17_TwistedFate") == "TwistedFate"
    finally:
        _reset()


def test_a_corrupt_roster_file_never_raises(tmp_path, monkeypatch):
    (tmp_path / "tft_set17_meta.json").write_text("{not json",
                                                  encoding="utf-8")
    monkeypatch.setattr(ts._tft_set, "meta_dir", lambda root=None: tmp_path)
    _reset()
    try:
        assert ts.clean_unit_name("TFT17_TwistedFate") == "TwistedFate"
    finally:
        _reset()


def test_a_curly_apostrophe_is_normalised(tmp_path, monkeypatch):
    _meta(tmp_path, 17, [" Kai\u2019Sa "])
    monkeypatch.setattr(ts._tft_set, "meta_dir", lambda root=None: tmp_path)
    _reset()
    try:
        assert ts.clean_unit_name("TFT17_KaiSa") == "Kai'Sa"
    finally:
        _reset()
