"""True-audit s144 (S144-T-1042, S144-T-1043): tft/tft_data.py set-id input.

The four set-keyed accessors in tft/tft_data.py (`tier_odds_for_set`,
`odds_level_verified`, `xp_table_verified`, `xp_to_next_level`) took the
caller's set_number RAW:

- S144-T-1042: an unhashable explicit set (a list, a dict) raised TypeError
  out of `tier_odds_for_set` and `xp_to_next_level`, whose docstrings promise
  a table or None (`x in dict` / `dict.get(x)` hash the key).
- S144-T-1043: the set id was read by dict-key equality, not by the lane's
  own set-id reader tft/tft_set.py `parse_set_id` (which every other
  set-keyed reader in the lane uses through `_explicit_or_resolved`). So a
  float 18.0 or 17.0 was served the Set 18 / Set 17 table AND the
  "read in client" verified tag, though `parse_set_id` says a float is no
  set id; while "18" and "TFTSet18" (set ids `parse_set_id` reads) got no
  table, and `xp_table_verified("18")` said unverified for the one
  client-read table.

Contract pinned here: None means "the resolved set" (tft_set.resolve_set)
for the three accessors that default to it; an explicit value is read by
`tft_set.parse_set_id`, and a value that is no set id gets None / False -
never the resolved set's table, never another set's. Never raises.
`xp_table_verified(None)` stays False (pinned by
tests/test_tft_set18_pools_s156.py `test_only_set18_xp_is_client_measured`).
"""
from __future__ import annotations

import pytest

from tft import tft_data, tft_pbe_data, tft_set

_NOT_A_SET = [
    [18], {18: 1}, {18}, (18,), bytearray(b"18"),
    18.0, 17.0, 14.0, True, False, 0, -18, 1000, "", "  ", "x", "18.0",
    object(), float("nan"),
]


def _id(value) -> str:
    """A stable test id (repr(object()) carries an address)."""
    return type(value).__name__


@pytest.fixture
def resolved_18(monkeypatch):
    """The resolver answers 18, so a fallback to it would be visible."""
    monkeypatch.setattr(tft_set, "resolve_set", lambda *a, **k: 18)


# -- S144-T-1042: never raises ---------------------------------------------------

@pytest.mark.parametrize("bad", [[18], {18: 1}, {18}, bytearray(b"18")])
def test_unhashable_set_gives_no_odds_table_instead_of_raising(bad, resolved_18):
    assert tft_data.tier_odds_for_set(bad) is None


@pytest.mark.parametrize("bad", [[18], {18: 1}, {18}, bytearray(b"18")])
def test_unhashable_set_gives_no_xp_instead_of_raising(bad, resolved_18):
    assert tft_data.xp_to_next_level(8, bad) is None


@pytest.mark.parametrize("bad", [[18], {18: 1}, {18}, bytearray(b"18")])
def test_unhashable_set_is_never_verified(bad, resolved_18):
    assert tft_data.odds_level_verified(7, bad) is False
    assert tft_data.xp_table_verified(bad) is False


# -- S144-T-1043: an explicit value is a set id or nothing -----------------------

@pytest.mark.parametrize("bad", _NOT_A_SET, ids=_id)
def test_a_value_that_is_no_set_id_gets_no_odds_table(bad, resolved_18):
    assert tft_data.tier_odds_for_set(bad) is None


@pytest.mark.parametrize("bad", _NOT_A_SET, ids=_id)
def test_a_value_that_is_no_set_id_gets_no_xp(bad, resolved_18):
    assert tft_data.xp_to_next_level(8, bad) is None


@pytest.mark.parametrize("bad", _NOT_A_SET, ids=_id)
def test_a_value_that_is_no_set_id_is_never_verified(bad, resolved_18):
    for level in range(4, 10):
        assert tft_data.odds_level_verified(level, bad) is False, level
    assert tft_data.xp_table_verified(bad) is False


@pytest.mark.parametrize("spelling", [18, "18", " 18 ", "TFTSet18", "Set18"])
def test_set18_spellings_read_the_set18_tables(spelling, monkeypatch):
    monkeypatch.setattr(tft_set, "resolve_set", lambda *a, **k: 14)
    assert tft_data.tier_odds_for_set(spelling) is tft_data.TIER_ODDS
    assert tft_data.xp_to_next_level(8, spelling) == 68
    assert tft_data.odds_level_verified(7, spelling) is True
    assert tft_data.odds_level_verified(3, spelling) is False
    assert tft_data.xp_table_verified(spelling) is True


@pytest.mark.parametrize("spelling", [17, "17", "TFTSet17", "TFTSet17_PAIRS"])
def test_set17_spellings_read_the_set17_tables(spelling, resolved_18):
    assert tft_data.tier_odds_for_set(spelling) is tft_pbe_data.TIER_ODDS
    assert tft_data.xp_to_next_level(8, spelling) == tft_data.XP_TO_LEVEL[8]
    assert tft_data.odds_level_verified(7, spelling) is False
    assert tft_data.xp_table_verified(spelling) is False


def test_set14_reads_its_own_tables(resolved_18):
    assert tft_data.tier_odds_for_set(14) is tft_data.TIER_ODDS_SET14
    assert tft_data.tier_odds_for_set("TFTSet14") is tft_data.TIER_ODDS_SET14
    assert tft_data.xp_to_next_level(8, "14") == tft_data.XP_TO_LEVEL[8]


def test_unknown_set_ids_get_nothing(resolved_18):
    for n in (1, 13, 15, 16, 19, 999, "19", "TFTSet19"):
        assert tft_data.tier_odds_for_set(n) is None, n
        assert tft_data.xp_to_next_level(8, n) is None, n
        assert tft_data.odds_level_verified(7, n) is False, n
        assert tft_data.xp_table_verified(n) is False, n


# -- None keeps its existing meaning ----------------------------------------------

def test_none_still_means_the_resolved_set(monkeypatch):
    monkeypatch.setattr(tft_set, "resolve_set", lambda *a, **k: 18)
    assert tft_data.tier_odds_for_set() is tft_data.TIER_ODDS
    assert tft_data.tier_odds_for_set(None) is tft_data.TIER_ODDS
    assert tft_data.xp_to_next_level(8) == 68
    assert tft_data.odds_level_verified(7) is True
    monkeypatch.setattr(tft_set, "resolve_set", lambda *a, **k: 17)
    assert tft_data.tier_odds_for_set() is tft_pbe_data.TIER_ODDS
    assert tft_data.xp_to_next_level(8) == tft_data.XP_TO_LEVEL[8]
    assert tft_data.odds_level_verified(7) is False


def test_xp_table_verified_none_stays_false(resolved_18):
    assert tft_data.xp_table_verified(None) is False


def test_an_explicit_bad_set_never_consults_the_resolver(monkeypatch):
    def _boom(*a, **k):
        raise AssertionError("resolver consulted for an explicit value")
    monkeypatch.setattr(tft_set, "resolve_set", _boom)
    for bad in ([18], 18.0, "x", True):
        assert tft_data.tier_odds_for_set(bad) is None
        assert tft_data.xp_to_next_level(8, bad) is None
        assert tft_data.odds_level_verified(7, bad) is False
        assert tft_data.xp_table_verified(bad) is False


# -- the tables themselves (characterization) -------------------------------------

@pytest.mark.parametrize("table", [tft_data.TIER_ODDS, tft_data.TIER_ODDS_SET14])
def test_odds_rows_cover_costs_one_to_five_and_sum_to_one(table):
    assert sorted(table) == list(range(1, len(table) + 1))
    for level, row in table.items():
        assert sorted(row) == [1, 2, 3, 4, 5], level
        assert all(0.0 <= p <= 1.0 for p in row.values()), level
        assert abs(sum(row.values()) - 1.0) < 1e-9, level


def test_pool_tables_cover_costs_one_to_five():
    for table in (tft_data.POOL_SIZES, tft_data.UNITS_PER_COST,
                  tft_data.POOL_SIZES_SET14, tft_data.UNITS_PER_COST_SET14):
        assert sorted(table) == [1, 2, 3, 4, 5]
        assert all(isinstance(v, int) and v > 0 for v in table.values())


def test_xp_tables_are_positive_ints_keyed_by_level():
    for table in tft_data.XP_TO_NEXT_BY_SET.values():
        for level, xp in table.items():
            assert isinstance(level, int) and 1 <= level <= 10, level
            assert isinstance(xp, int) and xp > 0, level
