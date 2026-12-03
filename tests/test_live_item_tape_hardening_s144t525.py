"""True-audit hardening of ``core/live_item_tape.py`` (lane 8, s144 cycle 525).

Each test pins one finding (S144-T-2049..2052); every fixture is SYNTHETIC
(players ``TapeH<n>#TST``, real DDragon ids from the tracked catalog).

* S144-T-2049 - a non-finite or bool game time was accepted. ``json.loads``
  (``core.liveclient_cache``) turns a ``NaN`` / ``Infinity`` literal into a
  float, so one torn payload could set the rewind detector's last time to NaN
  (every later comparison is False: the next game's clock rewind is never seen
  and two games share one segment, which the store files under ONE match_id)
  or to +inf (the next real tick reads as a rewind and discards the current
  game's whole tape).
* S144-T-2050 - an ``itemID`` of +/-inf raised OverflowError out of
  ``_inventory``; ``ingest`` had already advanced earlier players' state, so
  their events were lost for good and ``fold`` no longer reproduced the last
  snapshot. A bool itemID became item 1 and a fractional one was truncated
  into a real id (invented items).
* S144-T-2051 - one malformed DDragon row (unhashable tag, inf gold / recipe
  id, a non-ASCII digit specialRecipe) raised out of ``ItemCatalog`` and lost
  the whole catalog, or killed the tape for the process; a ``from`` string was
  split into per-character "components"; a missing or junk ``gold.base`` read
  as 0, which the diff treats as a zero-cost upgrade (an invented transform);
  a too-deep catalog file raised RecursionError out of ``load_default_catalog``.
* S144-T-2052 - ``install_liveclient_listener`` swallowed every failure with no
  log line, so a broken install left the tape silently off.
"""
from __future__ import annotations

import logging
import math
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest

from core import live_item_tape as lit
from core import liveclient_cache

LONG_SWORD, BOOTS, PICKAXE = 1036, 1001, 1037
STEALTH_TRINKET = 3340


@pytest.fixture(scope="module")
def catalog() -> lit.ItemCatalog:
    cat = lit.load_default_catalog()
    for iid in (LONG_SWORD, BOOTS, PICKAXE, STEALTH_TRINKET):
        assert cat.has(iid), f"catalog lost item {iid}"
    return cat


def _player(n: int, item_ids: list, team: str = "ORDER") -> dict:
    items = [{"itemID": iid, "count": 1, "slot": k} for k, iid in enumerate(item_ids)]
    return {"riotIdGameName": f"TapeH{n}", "riotIdTagLine": "TST",
            "team": team, "items": items}


def _key(n: int, team: str = "ORDER") -> tuple[str, str]:
    return (f"TapeH{n}#TST", team)


# --------------------------------------------------------------- S144-T-2049

@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf, True, False])
def test_s144t2049_non_finite_or_bool_game_time_is_refused(catalog, bad):
    tape = lit.LiveItemTape(catalog=catalog)
    tape.ingest([_player(0, [LONG_SWORD])], 600.0)
    before = list(tape.events)
    assert tape.ingest([_player(0, [LONG_SWORD, BOOTS])], bad) == []
    assert tape.events == before
    assert tape._last_time == 600.0
    assert tape._state[_key(0)][0] == Counter({LONG_SWORD: 1})


def test_s144t2049_nan_never_blinds_the_rewind_detector(catalog):
    tape = lit.LiveItemTape(catalog=catalog)
    tape.ingest([_player(0, [LONG_SWORD])], 600.0)
    tape.ingest([_player(0, [LONG_SWORD])], math.nan)
    # A NEW game restarts the clock near 0: the earlier game must be discarded
    # and the segment bumped, never merged into one segment.
    tape.ingest([_player(0, [BOOTS])], 5.0)
    assert tape.segment == 1
    assert all(e.segment == 1 for e in tape.events)
    assert [(e.event_type, e.item_id) for e in tape.events] == [
        (lit.EV_BASELINE, BOOTS)]


def test_s144t2049_infinity_never_discards_the_current_game(catalog):
    tape = lit.LiveItemTape(catalog=catalog)
    tape.ingest([_player(0, [LONG_SWORD])], 600.0)
    tape.ingest([_player(0, [LONG_SWORD])], math.inf)
    tape.ingest([_player(0, [LONG_SWORD, BOOTS])], 660.0)
    assert tape.segment == 0
    assert [(e.event_type, e.item_id) for e in tape.events] == [
        (lit.EV_BASELINE, LONG_SWORD), (lit.EV_PURCHASED, BOOTS)]


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf, 10 ** 400])
def test_s144t2049_tick_from_snapshot_refuses_non_finite_game_time(
        monkeypatch, catalog, bad):
    tape = lit.LiveItemTape(catalog=catalog)
    monkeypatch.setattr(lit, "_TAPE", tape)
    snap = SimpleNamespace(data={"allPlayers": [_player(0, [LONG_SWORD])],
                                 "gameData": {"gameTime": bad}})
    assert lit.tick_from_snapshot(snap) == 0
    assert tape.events == []
    assert tape._last_time is None


# --------------------------------------------------------------- S144-T-2050

@pytest.mark.parametrize("bad_id", [math.inf, -math.inf])
def test_s144t2050_overflowing_item_id_is_skipped_not_raised(catalog, bad_id):
    tape = lit.LiveItemTape(catalog=catalog)
    players = [_player(0, [LONG_SWORD]), _player(1, [BOOTS])]
    players[1]["items"].append({"itemID": bad_id, "count": 1, "slot": 3})
    tape.ingest(players, 60.0)
    assert lit.fold(tape.events) == {_key(0): Counter({LONG_SWORD: 1}),
                                     _key(1): Counter({BOOTS: 1})}


@pytest.mark.parametrize("bad_id", [True, False, 1001.5, "1001.5", "", None,
                                    "\u00b2", "\u0661\u0660\u0660\u0661", [1001],
                                    "9" * 5000, "+", "1_001"])
def test_s144t2050_non_integral_item_id_is_never_invented(catalog, bad_id):
    tape = lit.LiveItemTape(catalog=catalog)
    p = _player(0, [LONG_SWORD])
    p["items"].append({"itemID": bad_id, "count": 1, "slot": 2})
    tape.ingest([p], 60.0)
    assert lit.fold(tape.events) == {_key(0): Counter({LONG_SWORD: 1})}


@pytest.mark.parametrize("good", [1001, 1001.0, "1001", " 1001 "])
def test_s144t2050_integral_item_id_spellings_are_kept(catalog, good):
    tape = lit.LiveItemTape(catalog=catalog)
    p = _player(0, [])
    p["items"].append({"itemID": good, "count": 1, "slot": 0})
    tape.ingest([p], 60.0)
    assert lit.fold(tape.events) == {_key(0): Counter({BOOTS: 1})}


def test_s144t2050_a_raising_tick_leaves_the_tape_unchanged(monkeypatch, catalog):
    tape = lit.LiveItemTape(catalog=catalog)
    tape.ingest([_player(0, [LONG_SWORD]), _player(1, [BOOTS])], 60.0)
    state_before = {k: (Counter(v[0]), set(v[1])) for k, v in tape._state.items()}
    events_before = list(tape.events)
    real = lit._inventory
    calls = {"n": 0}

    def flaky(items):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("synthetic fault on the second player")
        return real(items)

    monkeypatch.setattr(lit, "_inventory", flaky)
    with pytest.raises(RuntimeError):
        tape.ingest([_player(0, [LONG_SWORD, PICKAXE]), _player(1, [BOOTS, PICKAXE])],
                    120.0)
    assert {k: (Counter(v[0]), set(v[1])) for k, v in tape._state.items()} \
        == state_before
    assert tape.events == events_before
    assert tape._last_time == 60.0
    monkeypatch.setattr(lit, "_inventory", real)
    tape.ingest([_player(0, [LONG_SWORD, PICKAXE]), _player(1, [BOOTS, PICKAXE])],
                120.0)
    assert lit.fold(tape.events) == {
        _key(0): Counter({LONG_SWORD: 1, PICKAXE: 1}),
        _key(1): Counter({BOOTS: 1, PICKAXE: 1})}


def test_s144t2050_a_raising_tick_never_half_applies_a_rewind(monkeypatch, catalog):
    tape = lit.LiveItemTape(catalog=catalog)
    tape.ingest([_player(0, [LONG_SWORD])], 600.0)
    events_before = list(tape.events)

    def boom(items):
        raise RuntimeError("synthetic fault")

    monkeypatch.setattr(lit, "_inventory", boom)
    with pytest.raises(RuntimeError):
        tape.ingest([_player(0, [BOOTS])], 5.0)
    assert tape.segment == 0
    assert tape.events == events_before
    assert tape._last_time == 600.0


# --------------------------------------------------------------- S144-T-2051

def _good_row() -> dict:
    return {"from": [], "gold": {"base": 300}, "tags": ["Boots"]}


@pytest.mark.parametrize("bad_row", [
    {"tags": [{"unhashable": 1}]},
    {"tags": [["nested"]]},
    {"gold": {"base": math.inf}},
    {"gold": {"base": math.nan}},
    {"from": [math.inf]},
    {"from": [{"x": 1}]},
    {"specialRecipe": "\u00b2"},
    {"specialRecipe": math.inf},
    {"description": {"x": 1}},
])
def test_s144t2051_one_bad_row_never_costs_the_catalog(bad_row):
    cat = lit.ItemCatalog({"1001": _good_row(), "9999": bad_row})
    assert cat.has(1001)
    assert cat.base_gold(1001) == 300


def test_s144t2051_from_string_is_not_split_into_characters():
    cat = lit.ItemCatalog({"3006": {"from": "1001", "gold": {"base": 300}}})
    assert cat.recipe(3006) == ()


def test_s144t2051_tags_must_be_a_list_of_strings():
    cat = lit.ItemCatalog({"3340": {"tags": "Trinket", "gold": {"base": 0}},
                           "2003": {"tags": ["Consumable", 7, None],
                                    "gold": {"base": 50}}})
    assert cat.is_trinket(3340) is False
    assert cat.is_consumable(2003) is True


@pytest.mark.parametrize("gold", [None, {}, {"base": None}, {"base": "abc"},
                                  {"base": True}, {"base": -5}, {"base": 1.5},
                                  {"base": math.nan}])
def test_s144t2051_missing_or_junk_gold_is_unknown_not_zero(gold):
    row = {"from": [], "tags": []}
    if gold is not None:
        row["gold"] = gold
    cat = lit.ItemCatalog({"3999": row})
    assert cat.base_gold(3999) is None


def test_s144t2051_junk_gold_never_invents_a_transform():
    # 3999 lists 1001 as a component; with junk gold it must not read as a
    # zero-cost upgrade, so 1001 -> 3999 is a COMBINE (a real recipe use),
    # never an ITEM_TRANSFORMED.
    cat = lit.ItemCatalog({"1001": _good_row(),
                           "3999": {"from": [1001], "gold": {"base": "junk"}}})
    tape = lit.LiveItemTape(catalog=cat)
    tape.ingest([_player(0, [1001])], 60.0)
    new = tape.ingest([_player(0, [3999])], 120.0)
    assert [(e.event_type, e.item_id) for e in new] == [(lit.EV_COMBINED, 3999)]


def test_s144t2051_real_zero_gold_still_transforms():
    cat = lit.ItemCatalog({"1001": _good_row(),
                           "3999": {"from": [1001], "gold": {"base": 0}}})
    tape = lit.LiveItemTape(catalog=cat)
    tape.ingest([_player(0, [1001])], 60.0)
    new = tape.ingest([_player(0, [3999])], 120.0)
    assert [(e.event_type, e.item_id) for e in new] == [(lit.EV_TRANSFORMED, 3999)]


def test_s144t2051_tracked_catalog_zero_gold_set_is_unchanged(catalog):
    # Characterization on the tracked DDragon file: every row there carries an
    # int gold.base, so the hardening changes no tracked item's reading.
    zero = sorted(i for i in catalog.ids() if catalog.base_gold(i) == 0)
    unknown = sorted(i for i in catalog.ids() if catalog.base_gold(i) is None)
    assert len(zero) == 141
    assert unknown == []


def test_s144t2051_too_deep_catalog_file_degrades_to_empty(tmp_path: Path, caplog):
    p = tmp_path / "deep.json"
    p.write_bytes(b"[" * 200000 + b"]" * 200000)
    with caplog.at_level(logging.WARNING, logger=lit.__name__):
        cat = lit.load_default_catalog(p)
    assert list(cat.ids()) == []
    assert "catalog load failed" in caplog.text


# --------------------------------------------------------------- S144-T-2052

def test_s144t2052_failed_install_is_logged_not_silent(monkeypatch, caplog):
    monkeypatch.setattr(lit, "_LISTENER_INSTALLED", False)

    def boom(fn):
        raise RuntimeError("synthetic add_listener fault")

    monkeypatch.setattr(liveclient_cache, "add_listener", boom)
    with caplog.at_level(logging.WARNING, logger=lit.__name__):
        assert lit.install_liveclient_listener() is False
    assert lit._LISTENER_INSTALLED is False
    assert "synthetic add_listener fault" in caplog.text
    assert any(r.levelno == logging.WARNING for r in caplog.records)


@pytest.mark.parametrize("sr", [0, -3042, "0", "-3042", 3042.5, True])
def test_s144t2051_special_recipe_must_be_a_positive_whole_id(sr):
    cat = lit.ItemCatalog({"3042": {"specialRecipe": sr, "gold": {"base": 0}}})
    assert cat.special_recipe(3042) is None


@pytest.mark.parametrize("sr", [3004, "3004", 3004.0])
def test_s144t2051_special_recipe_whole_spellings_are_kept(sr):
    cat = lit.ItemCatalog({"3042": {"specialRecipe": sr, "gold": {"base": 0}}})
    assert cat.special_recipe(3042) == 3004
