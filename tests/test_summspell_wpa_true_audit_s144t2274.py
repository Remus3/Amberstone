"""s144 lane 8 (true-audit) cycle 570 - core/summoner_spell_wpa.py, second pass.

Cycle 95 (tests/test_summspell_wpa_audit_s144.py) closed F1-F11. This pass
found four more, each written RED against the pre-fix module. Synthetic
data only: hand-written match ids, an in-memory sqlite DB and tmp_path
catalogs (never the live corpus, never the tracked ddragon tree).

S144-T-2274  load_spell_catalog promises "a missing, unparseable or
             wrong-shape catalog returns {}", but a summoner.json nested
             deeper than the interpreter stack raised RecursionError (not a
             ValueError) straight out of it, and so out of
             compute_summoner_spell_wpa: /api/summspell-wpa answered a 500.
S144-T-2275  _latest_pulled_version promises "" when _index.json is
             absent or malformed, but the same deep nesting raised
             RecursionError out of it, and a non-string latest_pulled (a
             list, an object) was str()-ed into a junk directory name.
S144-T-2276  _default_summoner_json joined latest_pulled onto the ddragon
             directory unchecked, so a ".." or an absolute value made the
             spell catalog load from a summoner.json OUTSIDE that directory.
             The candidate is now resolved and contained (the
             dashboard/routes_static.py relative_to pattern); anything that
             escapes falls back to the pin.
S144-T-2277  a non-finite expected win-probability (a trained model file
             carrying a NaN or infinite weight) was summed into every spell
             row, so each row read NaN, the sort order was undefined and the
             route's strict-JSON body refused it - a 500 on every request
             until the model file changed. A non-finite expectation is now
             a data error of its match (_team_expectation raises
             ValueError), so the sweep skips that match whole and logs it,
             exactly as it does a malformed frame.
"""
from __future__ import annotations

import json
import logging
import math
from pathlib import Path
from unittest import mock

import pytest

from core import summoner_spell_wpa as ssw
from core.post_game_score import FEATURE_NAMES, WpaModel
from tests.test_summspell_wpa import FLASH, IGNITE, _add_match, _build_db

_DEEP = "[" * 200_000 + "]" * 200_000


def _catalog(path: Path, data: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(json.dumps({"data": data}).encode("utf-8"))
    return path


def _flash_ignite() -> dict:
    return {
        "SummonerFlash": {"key": "4", "name": "Flash", "id": "SummonerFlash"},
        "SummonerDot": {"key": "14", "name": "Ignite", "id": "SummonerDot"},
    }


# -- S144-T-2274: a deeply nested catalog is unparseable, not a crash -------

def test_t2274_deeply_nested_catalog_is_fail_soft(tmp_path, caplog):
    p = tmp_path / "summoner.json"
    p.write_bytes(_DEEP.encode("ascii"))
    with caplog.at_level(logging.WARNING, logger="rc.summoner_spell_wpa"):
        assert ssw.load_spell_catalog(p) == {}
    assert any("load_spell_catalog" in r.getMessage() for r in caplog.records)


def test_t2274_deeply_nested_catalog_does_not_break_the_sweep(tmp_path):
    p = tmp_path / "summoner.json"
    p.write_bytes(_DEEP.encode("ascii"))
    conn = _build_db()
    _add_match(conn, "TEST_SS_2274", team100_gold=5000, team200_gold=0,
               team100_win=1, spells={1: (FLASH, IGNITE)})
    out = ssw.compute_summoner_spell_wpa(conn, min_n=1, summoner_json=p)
    assert out["ok"] is True
    assert out["items"] == []


# -- S144-T-2275: _latest_pulled_version never raises, never str()s junk ----

def test_t2275_deeply_nested_index_reads_as_absent(tmp_path):
    dd = tmp_path / "ddragon"
    dd.mkdir()
    (dd / "_index.json").write_bytes(
        ('{"latest_pulled": ' + _DEEP + "}").encode("ascii"))
    with mock.patch.object(ssw, "_DDRAGON_DIR", dd):
        assert ssw._latest_pulled_version() == ""
        assert ssw._default_summoner_json() == ssw._SUMMONER_JSON


@pytest.mark.parametrize("value", [["16.11.1"], {"v": "16.11.1"}, 16, True],
                         ids=["list", "object", "int", "bool"])
def test_t2275_non_string_latest_pulled_reads_as_absent(tmp_path, value):
    dd = tmp_path / "ddragon"
    dd.mkdir()
    (dd / "_index.json").write_bytes(
        json.dumps({"latest_pulled": value}).encode("utf-8"))
    with mock.patch.object(ssw, "_DDRAGON_DIR", dd):
        assert ssw._latest_pulled_version() == ""


def test_t2275_string_latest_pulled_still_reads_stripped(tmp_path):
    dd = tmp_path / "ddragon"
    dd.mkdir()
    (dd / "_index.json").write_bytes(b'{"latest_pulled": "  9.9.9 "}')
    with mock.patch.object(ssw, "_DDRAGON_DIR", dd):
        assert ssw._latest_pulled_version() == "9.9.9"


# -- S144-T-2276: the patch-current catalog stays inside the ddragon dir ----

def _escape_layout(tmp_path: Path) -> tuple[Path, Path]:
    dd = tmp_path / "ddragon"
    dd.mkdir()
    outside = tmp_path / "outside"
    _catalog(outside / "summoner.json",
             {"Evil": {"key": "4", "name": "Evil", "id": "Evil"}})
    return dd, outside


def test_t2276_dotdot_latest_pulled_falls_back_to_the_pin(tmp_path):
    dd, _outside = _escape_layout(tmp_path)
    (dd / "_index.json").write_bytes(b'{"latest_pulled": "../outside"}')
    with mock.patch.object(ssw, "_DDRAGON_DIR", dd):
        assert ssw._default_summoner_json() == ssw._SUMMONER_JSON


def test_t2276_absolute_latest_pulled_falls_back_to_the_pin(tmp_path):
    dd, outside = _escape_layout(tmp_path)
    (dd / "_index.json").write_bytes(
        json.dumps({"latest_pulled": str(outside.resolve())}).encode("utf-8"))
    with mock.patch.object(ssw, "_DDRAGON_DIR", dd):
        assert ssw._default_summoner_json() == ssw._SUMMONER_JSON


def test_t2276_escaped_catalog_never_names_a_spell(tmp_path):
    dd, _outside = _escape_layout(tmp_path)
    (dd / "_index.json").write_bytes(b'{"latest_pulled": "../outside"}')
    pin = _catalog(tmp_path / "pin" / "summoner.json", _flash_ignite())
    with mock.patch.object(ssw, "_DDRAGON_DIR", dd), \
            mock.patch.object(ssw, "_SUMMONER_JSON", pin):
        assert ssw.load_spell_catalog()[4] == ("Flash", "SummonerFlash")


def test_t2276_contained_nested_version_still_resolves(tmp_path):
    dd = tmp_path / "ddragon"
    cand = _catalog(dd / "9.9.9" / "summoner.json", _flash_ignite())
    (dd / "_index.json").write_bytes(b'{"latest_pulled": "9.9.9"}')
    with mock.patch.object(ssw, "_DDRAGON_DIR", dd):
        # The unresolved candidate is returned, as before the fix.
        assert ssw._default_summoner_json() == cand


# -- S144-T-2277: a non-finite expectation never reaches a row --------------

def _model(weight: float, index: int = 0) -> WpaModel:
    weights = [0.0] * len(FEATURE_NAMES)
    weights[index] = weight
    return WpaModel(weights=tuple(weights), feature_names=FEATURE_NAMES,
                    n_samples=50, version=1)


def _two_matches():
    conn = _build_db()
    for i in range(2):
        _add_match(conn, f"TEST_SS_2277{i}", team100_gold=5000,
                   team200_gold=0, team100_win=1,
                   spells={1: (FLASH, IGNITE), 6: (FLASH, IGNITE)})
    return conn


# A NaN weight poisons z outright. An infinite weight on gold_diff is
# harmless here (sigmoid(inf) is a finite 1.0), but on xp_diff - 0 at the
# fixture's baseline, both teams carry equal xp - it is inf * 0 = NaN.
_XP_DIFF = FEATURE_NAMES.index("xp_diff")


@pytest.mark.parametrize(("weight", "index"),
                         [(math.nan, 0), (math.inf, _XP_DIFF)],
                         ids=["nan-weight", "inf-weight-times-zero"])
def test_t2277_non_finite_model_yields_strict_json(weight, index, caplog):
    conn = _two_matches()
    with caplog.at_level(logging.WARNING, logger="rc.summoner_spell_wpa"):
        out = ssw.compute_summoner_spell_wpa(conn, min_n=1,
                                             model=_model(weight, index))
    json.dumps(out, allow_nan=False)  # raises on a NaN / Infinity
    assert out["ok"] is True
    for it in out["items"]:
        for key in ("observed_winrate", "expected_winrate", "wpa",
                    "wpa_shrunk"):
            assert math.isfinite(it[key]), (key, it)
    # Every match carried the poisoned expectation, so every match is
    # skipped whole, each with its own "skipped" warning naming the cause.
    assert out["items"] == []
    warned = [r for r in caplog.records
              if "skipped" in r.getMessage()
              and "non-finite" in r.getMessage()]
    assert len(warned) == 2, [r.getMessage() for r in caplog.records]


def test_t2277_non_finite_team_skips_its_match_whole():
    conn = _two_matches()
    # The clean match is told apart by its gold: 4000 / 5 = 800 a head,
    # against 5000 / 5 = 1000 in the two poisoned ones.
    _add_match(conn, "TEST_SS_2277_CLEAN", team100_gold=4000,
               team200_gold=0, team100_win=1,
               spells={1: (FLASH, IGNITE), 6: (FLASH, IGNITE)})
    real = ssw._expected_win_for_team

    def _poison(rows, t_s, team, model):
        # Team 200 of a poisoned match reads NaN. That match's team-100
        # samples were already gathered when it raised, and must be rolled
        # back with the rest of the match, never half-counted.
        team100_gold = {g for pid, g, _xp in rows if 1 <= pid <= 5}
        if team == 200 and team100_gold == {1000}:
            return math.nan
        return real(rows, t_s, team, model)

    with mock.patch.object(ssw, "_expected_win_for_team", _poison):
        out = ssw.compute_summoner_spell_wpa(conn, min_n=1)
    flash = next(it for it in out["items"] if it["spell_id"] == FLASH)
    # Only the clean match counts: one team-100 and one team-200 pick.
    assert flash["n"] == 2
    assert flash["observed_winrate"] == 0.5
    json.dumps(out, allow_nan=False)


def test_t2277_none_is_still_unknown_not_an_error():
    with mock.patch.object(ssw, "_expected_win_for_team",
                           return_value=None):
        assert ssw._team_expectation([], 0.0, 100, None) is None


def test_t2277_finite_model_is_unchanged():
    conn = _two_matches()
    out = ssw.compute_summoner_spell_wpa(conn, min_n=1, model=_model(0.0))
    flash = next(it for it in out["items"] if it["spell_id"] == FLASH)
    assert flash["n"] == 4
    assert flash["expected_winrate"] == 0.5
