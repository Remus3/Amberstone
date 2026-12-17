"""S144-T-2188: one malformed DDragon row never empties a whole movespeed index.

core/champion_movespeed.py builds two lazy indexes from the local DDragon
mirrors. Before this slice each loader wrapped its WHOLE loop in one
``try``, so a single malformed row raised out of the loop and the loader
returned ``{}``:

  - a champion row whose ``stats`` is not a dict (``.get`` on a list), or
    whose ``movespeed`` is an int past float range (``float()`` raised
    OverflowError in ``_num``), sent EVERY champion to the 345.0 fallback -
    the MIA ring (core/mia_reachability.py ``est_ms(champion)``) lost every
    real base movespeed at once;
  - an item row with a non-dict ``stats`` or a past-float-range MS stat
    zeroed EVERY item's movespeed.

The contract after the fix: a malformed row is skipped (a champion row) or
read as granting no movespeed (an item row, which still owns its display
name so a same-name mirror cannot answer for it), the good rows still load,
and the loader logs ONE warning naming how many rows it skipped.

Also pinned: ``_num`` reads an int past float range as not-a-number (None)
instead of raising, and ``item_ms`` reads a bytes / bytearray argument as no
items instead of iterating it byte by byte.

Synthetic fixtures only. ASCII only.
"""
from __future__ import annotations

import json
import logging

import pytest

import core.champion_movespeed as cms

_FALLBACK = 345.0
_HUGE = 10 ** 400


@pytest.fixture(autouse=True)
def _fresh_caches():
    cms._reset_caches()
    yield
    cms._reset_caches()


def _write_champs(tmp_path, monkeypatch, extra):
    data = {
        "Ahri": {"id": "Ahri", "name": "Ahri", "stats": {"movespeed": 330}},
        "MissFortune": {
            "id": "MissFortune", "name": "Miss Fortune",
            "stats": {"movespeed": 325},
        },
    }
    data.update(extra)
    p = tmp_path / "champs.json"
    p.write_text(json.dumps({"data": data}), encoding="utf-8")
    monkeypatch.setattr(cms, "_CHAMPS_PATH", p)


def _write_items(tmp_path, monkeypatch, extra):
    data = {
        "1001": {"name": "Boots", "stats": {"FlatMovementSpeedMod": 25}},
        "3086": {"name": "Zeal", "stats": {"PercentMovementSpeedMod": 0.04}},
    }
    data.update(extra)
    p = tmp_path / "items.json"
    p.write_text(json.dumps({"data": data}), encoding="utf-8")
    monkeypatch.setattr(cms, "_ITEMS_PATH", p)


# -- _num ---------------------------------------------------------------------

class TestNumPastFloatRange:
    def test_huge_int_is_not_a_number(self):
        assert cms._num(_HUGE) is None

    def test_huge_negative_int_is_not_a_number(self):
        assert cms._num(-_HUGE) is None

    def test_ordinary_int_still_coerces(self):
        assert cms._num(330) == 330.0


# -- champion index -------------------------------------------------------------

class TestChampionJunkRow:
    @pytest.mark.parametrize("bad_entry", [
        {"id": "Zed", "name": "Zed", "stats": [345]},
        {"id": "Zed", "name": "Zed", "stats": "345"},
        {"id": "Zed", "name": "Zed", "stats": {"movespeed": _HUGE}},
    ], ids=["stats-list", "stats-str", "movespeed-past-float-range"])
    def test_good_rows_survive_one_bad_row(self, tmp_path, monkeypatch, bad_entry):
        _write_champs(tmp_path, monkeypatch, {"Zed": bad_entry})
        assert cms.base_ms("Ahri") == 330.0
        assert cms.base_ms("Miss Fortune") == 325.0
        # the junk row itself reads as unknown -> the conservative fallback
        assert cms.base_ms("Zed") == _FALLBACK

    def test_est_ms_keeps_real_base_past_a_bad_row(self, tmp_path, monkeypatch):
        _write_champs(tmp_path, monkeypatch, {"Zed": {"id": "Zed", "stats": [1]}})
        assert cms.est_ms("Ahri") == 330.0

    def test_skipped_rows_warn_once_with_count(self, tmp_path, monkeypatch, caplog):
        _write_champs(tmp_path, monkeypatch, {
            "Zed": {"id": "Zed", "name": "Zed", "stats": [1]},
            "Lux": {"id": "Lux", "name": "Lux", "stats": {"movespeed": _HUGE}},
        })
        with caplog.at_level(logging.WARNING, logger="rc.champion_movespeed"):
            cms.base_ms("Ahri")
            cms.base_ms("Ahri")
        recs = [r for r in caplog.records if r.name == "rc.champion_movespeed"]
        assert len(recs) == 1
        assert "2" in recs[0].getMessage()
        assert "champion" in recs[0].getMessage()

    def test_clean_file_logs_nothing(self, tmp_path, monkeypatch, caplog):
        _write_champs(tmp_path, monkeypatch, {})
        with caplog.at_level(logging.WARNING, logger="rc.champion_movespeed"):
            assert cms.base_ms("Ahri") == 330.0
        assert not [r for r in caplog.records if r.name == "rc.champion_movespeed"]

    def test_index_is_cached_after_a_partial_load(self, tmp_path, monkeypatch):
        _write_champs(tmp_path, monkeypatch, {"Zed": {"id": "Zed", "stats": [1]}})
        assert cms.base_ms("Ahri") == 330.0
        assert cms._CHAMP_MS is not None


# -- item index -----------------------------------------------------------------

class TestItemJunkRow:
    @pytest.mark.parametrize("bad_entry", [
        {"name": "Swift", "stats": [55]},
        {"name": "Swift", "stats": {"FlatMovementSpeedMod": _HUGE}},
        {"name": "Swift", "stats": {"PercentMovementSpeedMod": -_HUGE}},
    ], ids=["stats-list", "flat-past-float-range", "pct-past-float-range"])
    def test_good_rows_survive_one_bad_row(self, tmp_path, monkeypatch, bad_entry):
        _write_items(tmp_path, monkeypatch, {"3009": bad_entry})
        assert cms.item_ms([1001, 3086]) == {"flat": 25.0, "pct": 0.04}
        # the junk row grants nothing
        assert cms.item_ms([3009]) == {"flat": 0.0, "pct": 0.0}

    def test_junk_canonical_row_still_owns_its_name(self, tmp_path, monkeypatch):
        # 3009 is junk; the 223009 mirror sharing the name must NOT answer a
        # bare-name lookup for it (the canonical-owns-its-name rule).
        _write_items(tmp_path, monkeypatch, {
            "3009": {"name": "Boots of Swiftness", "stats": [55]},
            "223009": {
                "name": "Boots of Swiftness",
                "stats": {"FlatMovementSpeedMod": 60},
            },
        })
        assert cms.item_ms(["Boots of Swiftness"]) == {"flat": 0.0, "pct": 0.0}
        assert cms.item_ms([223009]) == {"flat": 60.0, "pct": 0.0}

    def test_skipped_item_rows_warn_once_with_count(self, tmp_path, monkeypatch, caplog):
        _write_items(tmp_path, monkeypatch, {
            "3009": {"name": "Swift", "stats": [55]},
            "3047": {"name": "Caps", "stats": {"FlatMovementSpeedMod": _HUGE}},
            "3111": {"name": "Treads", "stats": {"FlatMovementSpeedMod": "45"}},
        })
        with caplog.at_level(logging.WARNING, logger="rc.champion_movespeed"):
            cms.item_ms([1001])
            cms.item_ms([1001])
        recs = [r for r in caplog.records if r.name == "rc.champion_movespeed"]
        assert len(recs) == 1
        assert "3" in recs[0].getMessage()
        assert "item" in recs[0].getMessage()

    def test_clean_item_file_logs_nothing(self, tmp_path, monkeypatch, caplog):
        _write_items(tmp_path, monkeypatch, {
            "2003": {"name": "Health Potion", "stats": {}},
            "3340": {"name": "Stealth Ward"},
        })
        with caplog.at_level(logging.WARNING, logger="rc.champion_movespeed"):
            assert cms.item_ms([1001]) == {"flat": 25.0, "pct": 0.0}
        assert not [r for r in caplog.records if r.name == "rc.champion_movespeed"]


# -- item_ms argument shape ----------------------------------------------------

class TestItemMsBytes:
    @pytest.mark.parametrize("arg", [b"1001", bytearray(b"1001")])
    def test_bytes_is_no_items(self, tmp_path, monkeypatch, arg):
        # A bytes payload was iterated byte by byte (ints 49, 48, ...) and each
        # byte looked up as an item id; a one-byte id that existed would have
        # been credited. Bytes are not an item list.
        _write_items(tmp_path, monkeypatch, {
            "49": {"name": "Byte Item", "stats": {"FlatMovementSpeedMod": 10}},
        })
        assert cms.item_ms(arg) == {"flat": 0.0, "pct": 0.0}


# -- the live mirrors (backfill check) ----------------------------------------

class TestLiveMirrorsLoadWhole:
    def test_every_champion_row_indexed(self, caplog):
        raw = json.loads(cms._CHAMPS_PATH.read_text(encoding="utf-8"))
        data = raw.get("data", raw)
        with caplog.at_level(logging.WARNING, logger="rc.champion_movespeed"):
            for entry in data.values():
                assert cms.base_ms(entry["id"]) == float(entry["stats"]["movespeed"])
        assert not [r for r in caplog.records if r.name == "rc.champion_movespeed"]

    def test_item_mirror_loads_without_skips(self, caplog):
        with caplog.at_level(logging.WARNING, logger="rc.champion_movespeed"):
            assert cms.item_ms([1001]) == {"flat": 25.0, "pct": 0.0}
        assert not [r for r in caplog.records if r.name == "rc.champion_movespeed"]
