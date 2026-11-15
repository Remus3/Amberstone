"""True-audit cycle 422 (s144t422) - core.champion_info_overrides.merged_info.

S144-T-1467: a non-str ``name`` reached ``CHAMPION_INFO_OVERRIDES.get(name)``
directly, so an unhashable name (a list / dict out of a junk DDragon row)
raised TypeError. dashboard.routes_pickban._load_champ_id_to_info calls
merged_info OUTSIDE its per-row try and only catches OSError /
JSONDecodeError around the loop, so one junk name row raised out of the whole
loader and blanked the team damage-mix meter. A str subclass is looked up by
its plain value, never through an overridden __hash__ / __eq__.

S144-T-1468: the "DDragon has no signal" test was ``not base.get(field)``, so
a bool, a string, a NaN / inf, a negative or a sub-1 fraction counted as a
real DDragon value and BLOCKED the curated fill. None of them is a usable
rating (DDragon ships ints 0-10): routes_dictionary._rating reads every one as
0, so the chip kept the very 0 / 0 tie the module exists to break, while
routes_pickban's int() reads True / "8" / -3 as numbers and raises on NaN /
inf. A value is now a signal only when it is a finite non-bool int / float
whose int() truncation is at least 1; the curated rating wins over the rest.
"""
from __future__ import annotations

import math

import pytest

import dashboard.routes_pickban as rp
from core import champion_info_overrides as cio


# ---------------------------------------------------------------- S144-T-1467


@pytest.mark.parametrize("name", [["Vex"], {"n": "Vex"}, {"Vex"}, bytearray(b"Vex")])
def test_unhashable_name_returns_copy_without_raising(name):
    raw = {"attack": 0, "magic": 0}
    out = cio.merged_info(name, raw)
    assert out == {"attack": 0, "magic": 0}
    assert out is not raw


@pytest.mark.parametrize("name", [None, 7, 7.5, b"Vex", ("Vex",)])
def test_hashable_non_str_name_gets_no_override(name):
    assert cio.merged_info(name, {"attack": 0}) == {"attack": 0}


class _HashBomb(str):
    __slots__ = ()

    def __hash__(self):
        raise RuntimeError("hash called")

    def __eq__(self, other):
        raise RuntimeError("eq called")


class _Liar(str):
    """Hashes / compares as a different champion than its value."""

    __slots__ = ()

    def __hash__(self):
        return hash("Akshan")

    def __eq__(self, other):
        return other == "Akshan"


def test_str_subclass_is_looked_up_by_value_not_overrides():
    out = cio.merged_info(_HashBomb("Vex"), {})
    assert out["magic"] == 9 and out["attack"] == 2
    liar = cio.merged_info(_Liar("Vex"), {})
    assert liar == cio.CHAMPION_INFO_OVERRIDES["Vex"]


def test_pickban_loader_survives_one_unhashable_name_row(monkeypatch):
    rows = {
        "Junk": {"key": "9001", "name": ["Vex"], "info": {"attack": 3, "magic": 1}},
        "Vex": {"key": "711", "name": "Vex", "info": {"attack": 0, "magic": 0}},
    }
    monkeypatch.setattr(rp, "_ddragon_champ_entries", lambda: rows)
    monkeypatch.setattr(rp, "_CHAMP_ID_TO_INFO", None)
    out = rp._load_champ_id_to_info()
    assert out[711] == (2, 9)
    assert out[9001] == (3, 1)


# ---------------------------------------------------------------- S144-T-1468


@pytest.mark.parametrize(
    "junk",
    [True, False, "8", "0", "", None, math.nan, math.inf, -math.inf, -3, -0.5, 0.5, 0.0, [], {}],
)
def test_non_signal_value_is_filled(junk):
    out = cio.merged_info("Vex", {"attack": junk, "magic": junk})
    assert out["attack"] == 2 and out["magic"] == 9


@pytest.mark.parametrize("real", [1, 7, 10, 1.0, 9.9, 12])
def test_real_ddragon_value_is_respected(real):
    out = cio.merged_info("Vex", {"attack": real})
    assert out["attack"] == real and out["magic"] == 9


def test_qiyana_documented_example_still_holds():
    out = cio.merged_info("Qiyana", {"attack": 0, "defense": 2, "magic": 4, "difficulty": 8})
    assert out == {"attack": 8, "defense": 2, "magic": 4, "difficulty": 8}


def test_non_override_fields_and_input_untouched():
    raw = {"attack": "8", "magic": True, "extra": [1]}
    out = cio.merged_info("Vex", raw)
    assert raw == {"attack": "8", "magic": True, "extra": [1]}
    assert out["extra"] is raw["extra"]
    assert out["attack"] == 2 and out["magic"] == 9


def test_bool_junk_no_longer_flips_dictionary_chip_to_fallback():
    """End to end through routes_dictionary: Vex with bool / str junk ratings
    must read AP from the curated fill, not the 0 / 0 degraded fallback."""
    import dashboard.routes_dictionary as rd

    entry = {"name": "Vex", "tags": ["Mage"], "info": {"attack": "8", "magic": True}}
    tag = rd._champion_tag_entry(entry)
    assert tag is not None
    assert tag.get("attack") == 2 and tag.get("magic") == 9
