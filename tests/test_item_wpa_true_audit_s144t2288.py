"""s144 lane 8 (true-audit) cycle 573 - core/item_wpa.py, second pass.

tests/test_item_wpa_audit_s144.py closed the first menu (F1-F10). Cycles
570 and 572 found, in the siblings core/summoner_spell_wpa.py and
core/rune_wpa.py, a non-finite expectation (S144-T-2279) and an unknown
outcome read as a loss (S144-T-2286, filed for this module as
S144-T-2287). This pass ports both and found the catalog-loader defects of
S144-T-2278 here too (S144-T-2288). Each test was written RED against the
pre-fix module. Synthetic data only: hand-written match ids, an in-memory
sqlite DB and tmp_path catalogs (never the live corpus, never the tracked
DS catalog tree).

S144-T-2279  (item half) a non-finite expected win-probability (a model
             file carrying a NaN weight, or an infinite weight meeting a
             zero feature) was summed into the item row, so it read NaN:
             the strict-JSON /api/item-wpa body refuses that row, and the
             NaN sort key leaves the order undefined. It is now a data
             error of its match: the match is skipped whole and logged.
S144-T-2287  (item half) _participant_team_win read a NULL win as 0, a
             LOSS, and counted an out-of-range win (2) as is, so
             observed_winrate could leave [0, 1]. _opt_int truncated a
             fractional id onto a real one (3031.5 read as Infinity Edge,
             participant 1.5 as participant 1) and read a BLOB cell
             (b"3031") as a number.
S144-T-2288  (a) load_legendary_ids promises {} for an unparseable catalog,
             but an items.json nested past the interpreter stack raised
             RecursionError (not a ValueError) out of it, and so out of
             compute_item_wpa and core.aram_item_interaction.
             (b) _default_items_json joined current.txt onto the DS
             directory unchecked, so a ".." or an absolute value loaded the
             legendary catalog from an items.json OUTSIDE that directory.
             (c) a non-string item name (a list, an object) was str()-ed
             into the panel as "['x']"; it now reads as the item id.
"""
from __future__ import annotations

import json
import logging
import math
from pathlib import Path
from unittest import mock

import pytest

from core import item_wpa
from core.post_game_score import FEATURE_NAMES, WpaModel
from tests.test_item_wpa import IE, _add_match, _build_db
from tests.test_item_wpa_audit_s144 import _GOOD_ITEM, _catalog, _ie

_DEEP = "[" * 200_000 + "]" * 200_000


@pytest.fixture
def cat(tmp_path):
    """A one-item catalog: IE (3031) is the only legendary."""
    return _catalog(tmp_path, {"data": {str(IE): dict(_GOOD_ITEM,
                                                       name="IE")}})


# -- S144-T-2279 (item half): a non-finite expectation never reaches a row -

def _model(weight: float, index: int = 0) -> WpaModel:
    weights = [0.0] * len(FEATURE_NAMES)
    weights[index] = weight
    return WpaModel(weights=tuple(weights), feature_names=FEATURE_NAMES,
                    n_samples=50, version=1)


def _two_matches():
    conn = _build_db()
    for i in range(2):
        _add_match(conn, f"TEST_IW_2279{i}", team100_gold=5000,
                   team200_gold=0, team100_win=1,
                   purchases=[(120_000, 1, IE), (120_000, 6, IE)])
    return conn


# A NaN weight poisons z outright. An infinite weight on xp_diff - 0 in the
# fixture, both teams carry equal xp - is inf * 0 = NaN.
_XP_DIFF = FEATURE_NAMES.index("xp_diff")


@pytest.mark.parametrize(("weight", "index"),
                         [(math.nan, 0), (math.inf, _XP_DIFF)],
                         ids=["nan-weight", "inf-weight-times-zero"])
def test_t2279_non_finite_model_yields_strict_json(cat, weight, index,
                                                   caplog):
    conn = _two_matches()
    with caplog.at_level(logging.WARNING, logger="rc.item_wpa"):
        out = item_wpa.compute_item_wpa(conn, min_n=1, items_json=cat,
                                        model=_model(weight, index))
    json.dumps(out, allow_nan=False)  # raises on a NaN / Infinity
    assert out["ok"] is True
    # Every match carried the poisoned expectation, so every match is
    # skipped whole, each with its own "skipped" warning naming the cause.
    assert out["items"] == []
    warned = [r for r in caplog.records
              if "skipped" in r.getMessage()
              and "non-finite" in r.getMessage()]
    assert len(warned) == 2, [r.getMessage() for r in caplog.records]


def test_t2279_non_finite_team_skips_its_match_whole(cat):
    conn = _two_matches()
    # The clean match is told apart by its gold: 4000 / 5 = 800 a head,
    # against 5000 / 5 = 1000 in the two poisoned ones.
    _add_match(conn, "TEST_IW_2279_CLEAN", team100_gold=4000,
               team200_gold=0, team100_win=1,
               purchases=[(120_000, 1, IE), (120_000, 6, IE)])
    real = item_wpa._expected_win_for_team

    def _poison(rows, t_s, team, model):
        # Team 200 of a poisoned match reads NaN. That match's team-100
        # purchase was already gathered when it raised, and must be rolled
        # back with the rest of the match, never half-counted.
        team100_gold = {g for pid, g, _xp in rows if 1 <= pid <= 5}
        if team == 200 and team100_gold == {1000}:
            return math.inf
        return real(rows, t_s, team, model)

    with mock.patch.object(item_wpa, "_expected_win_for_team", _poison):
        out = item_wpa.compute_item_wpa(conn, min_n=1, items_json=cat)
    got = _ie(out)
    # Only the clean match counts: one team-100 and one team-200 purchase.
    assert got["n"] == 2
    assert got["observed_winrate"] == 0.5
    json.dumps(out, allow_nan=False)


def test_t2279_none_is_still_unknown_not_an_error():
    with mock.patch.object(item_wpa, "_expected_win_for_team",
                           return_value=None):
        assert item_wpa._team_expectation([], 0.0, 100, None) is None


def test_t2279_finite_model_is_unchanged(cat):
    conn = _two_matches()
    out = item_wpa.compute_item_wpa(conn, min_n=1, items_json=cat,
                                    model=_model(0.0))
    got = _ie(out)
    assert got["n"] == 4
    assert got["expected_winrate"] == 0.5


# -- S144-T-2287 (item half): an unknown outcome is absent, never a loss ----

def _one_match_with_win(win_value: object):
    conn = _build_db()
    _add_match(conn, "TEST_IW_2287", team100_gold=0, team200_gold=0,
               team100_win=1, purchases=[(120_000, 1, IE),
                                         (120_000, 2, IE)])
    # Participant 2's outcome is overwritten with the value under test;
    # participant 1 keeps a clean win.
    conn.execute("UPDATE participants SET win=? WHERE match_id=? AND "
                 "participant_id=2", (win_value, "TEST_IW_2287"))
    conn.commit()
    return conn


@pytest.mark.parametrize("win_value", [None, 2, -1, 0.5, "yes", b"1"],
                         ids=["null", "two", "minus-one", "fraction",
                              "text", "blob"])
def test_t2287_unknown_outcome_is_absent(cat, win_value):
    conn = _one_match_with_win(win_value)
    got = _ie(item_wpa.compute_item_wpa(conn, min_n=1, items_json=cat))
    # Only participant 1's clean win counts.
    assert got["n"] == 1
    assert got["observed_winrate"] == 1.0


@pytest.mark.parametrize(("win_value", "expected"),
                         [(0, 0.5), (1, 1.0), (1.0, 1.0), ("0", 0.5)],
                         ids=["int-0", "int-1", "float-1", "text-0"])
def test_t2287_known_outcome_still_counts(cat, win_value, expected):
    conn = _one_match_with_win(win_value)
    got = _ie(item_wpa.compute_item_wpa(conn, min_n=1, items_json=cat))
    assert got["n"] == 2
    assert got["observed_winrate"] == expected


def test_t2287_participant_table_reads_only_known_outcomes():
    conn = _one_match_with_win(None)
    pt = item_wpa._participant_team_win(conn, "TEST_IW_2287")
    assert 2 not in pt
    assert pt[1] == (100, 1)
    assert all(win in {0, 1} for _team, win in pt.values())


@pytest.mark.parametrize("purchase", [
    (120_000, 1, IE + 0.5),
    (120_000, 1.5, IE),
    (120_000, 1, str(IE).encode("ascii")),
    (120_000, str(1).encode("ascii"), IE),
], ids=["fractional-item", "fractional-participant", "blob-item",
        "blob-participant"])
def test_t2287_fractional_or_blob_id_is_not_truncated_onto_a_real_one(
        cat, purchase):
    conn = _build_db()
    _add_match(conn, "TEST_IW_2287_ID", team100_gold=0, team200_gold=0,
               team100_win=1, purchases=[purchase, (120_000, 2, IE)])
    got = _ie(item_wpa.compute_item_wpa(conn, min_n=1, items_json=cat))
    assert got["n"] == 1


@pytest.mark.parametrize(("value", "expected"), [
    (3031, 3031), (3031.0, 3031), ("3031", 3031), (" 3031 ", 3031),
    (None, None), (True, None), (3031.5, None), (math.nan, None),
    (math.inf, None), (b"3031", None), ("x", None),
])
def test_t2287_opt_int_reads_only_integral_numbers(value, expected):
    assert item_wpa._opt_int(value) == expected


@pytest.mark.parametrize("ts", [120_000, 120_000.0, 120_000.7, "120000"],
                         ids=["int", "float", "fractional", "text"])
def test_t2287_numeric_timestamp_still_places_the_purchase(cat, ts):
    conn = _build_db()
    _add_match(conn, "TEST_IW_2287_TS", team100_gold=0, team200_gold=0,
               team100_win=1, purchases=[(ts, 1, IE)])
    got = _ie(item_wpa.compute_item_wpa(conn, min_n=1, items_json=cat))
    assert got["n"] == 1
    assert got["avg_purchase_time_s"] == 120.0


@pytest.mark.parametrize("ts", [math.inf, b"120000", "soon"],
                         ids=["infinite", "blob", "text"])
def test_t2287_unplaceable_timestamp_skips_only_that_purchase(cat, ts):
    conn = _build_db()
    _add_match(conn, "TEST_IW_2287_TSBAD", team100_gold=0, team200_gold=0,
               team100_win=1, purchases=[(ts, 1, IE), (120_000, 2, IE)])
    got = _ie(item_wpa.compute_item_wpa(conn, min_n=1, items_json=cat))
    assert got["n"] == 1


# -- S144-T-2288 (a): a deeply nested catalog is unparseable, not a crash ---

def test_t2288_deeply_nested_catalog_is_fail_soft(tmp_path, caplog):
    p = tmp_path / "items.json"
    p.write_bytes(_DEEP.encode("ascii"))
    with caplog.at_level(logging.WARNING, logger="rc.item_wpa"):
        assert item_wpa.load_legendary_ids(p) == {}
    assert any("load_legendary_ids" in r.getMessage()
               for r in caplog.records)


def test_t2288_deeply_nested_catalog_does_not_break_the_sweep(tmp_path):
    p = tmp_path / "items.json"
    p.write_bytes(('{"data": ' + _DEEP + "}").encode("ascii"))
    conn = _build_db()
    _add_match(conn, "TEST_IW_2288", team100_gold=5000, team200_gold=0,
               team100_win=1, purchases=[(120_000, 1, IE)])
    out = item_wpa.compute_item_wpa(conn, min_n=1, items_json=p)
    assert out["ok"] is True
    assert out["items"] == []


# -- S144-T-2288 (b): the patch-current catalog stays inside the DS dir -----

def _escape_layout(tmp_path: Path) -> tuple[Path, Path]:
    ds = tmp_path / "daemon_slayer"
    ds.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    _catalog(outside, {"data": {str(IE): dict(_GOOD_ITEM, name="Evil")}})
    return ds, outside


def test_t2288_dotdot_current_falls_back_to_the_pin(tmp_path):
    ds, _outside = _escape_layout(tmp_path)
    (ds / "current.txt").write_bytes(b"../outside\n")
    with mock.patch.object(item_wpa, "_DS_DIR", ds):
        assert item_wpa._default_items_json() == item_wpa._ITEMS_JSON


def test_t2288_absolute_current_falls_back_to_the_pin(tmp_path):
    ds, outside = _escape_layout(tmp_path)
    (ds / "current.txt").write_bytes(str(outside.resolve()).encode("utf-8"))
    with mock.patch.object(item_wpa, "_DS_DIR", ds):
        assert item_wpa._default_items_json() == item_wpa._ITEMS_JSON


def test_t2288_escaped_catalog_never_names_an_item(tmp_path):
    ds, _outside = _escape_layout(tmp_path)
    (ds / "current.txt").write_bytes(b"../outside")
    pin_dir = tmp_path / "pin"
    pin_dir.mkdir()
    pin = _catalog(pin_dir, {"data": {str(IE): dict(_GOOD_ITEM,
                                                     name="IE")}})
    with mock.patch.object(item_wpa, "_DS_DIR", ds), \
            mock.patch.object(item_wpa, "_ITEMS_JSON", pin):
        assert item_wpa.load_legendary_ids() == {IE: "IE"}


def test_t2288_nul_byte_current_falls_back_to_the_pin(tmp_path):
    ds, _outside = _escape_layout(tmp_path)
    (ds / "current.txt").write_bytes(b"16.11\x001")
    with mock.patch.object(item_wpa, "_DS_DIR", ds):
        assert item_wpa._default_items_json() == item_wpa._ITEMS_JSON


def test_t2288_contained_patch_still_resolves(tmp_path):
    ds = tmp_path / "daemon_slayer"
    (ds / "9.9.9").mkdir(parents=True)
    cand = _catalog(ds / "9.9.9", {"data": {}})
    (ds / "current.txt").write_bytes(b" 9.9.9 \n")
    with mock.patch.object(item_wpa, "_DS_DIR", ds):
        # The unresolved candidate is returned, as before the fix.
        assert item_wpa._default_items_json() == cand


# -- S144-T-2288 (c): a non-string name reads as the item id ----------------

@pytest.mark.parametrize("name", [["x"], {"a": 1}, 7, True],
                         ids=["list", "object", "int", "bool"])
def test_t2288_non_string_name_reads_as_the_id(tmp_path, name):
    p = _catalog(tmp_path, {"data": {"9001": dict(_GOOD_ITEM, name=name)}})
    assert item_wpa.load_legendary_ids(p) == {9001: "9001"}


def test_t2288_string_name_is_kept(tmp_path):
    p = _catalog(tmp_path, {"data": {"9001": _GOOD_ITEM,
                                     "9002": dict(_GOOD_ITEM, name="")}})
    assert item_wpa.load_legendary_ids(p) == {9001: "Audit Blade",
                                              9002: "9002"}
