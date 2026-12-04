"""s144 lane 8 (true-audit) cycle 572 - core/rune_wpa.py, second pass.

Cycles 92/93 (tests/test_rune_wpa_audit_s144.py) closed the first menu.
Cycle 570 found, in the sibling core/summoner_spell_wpa.py, three loader
defects and a non-finite expectation, and filed rune_wpa.py's copies of
them as S144-T-2278 and the rune half of S144-T-2279. This pass ports those
and found one more (S144-T-2286). Each test was written RED against the
pre-fix module. Synthetic data only: hand-written match ids, an in-memory
sqlite DB and tmp_path catalogs (never the live corpus, never the tracked
ddragon tree).

S144-T-2278  (a) load_rune_catalog promises "a missing, unparseable or
             wrong-shape catalog returns {}", but a runesReforged.json
             nested deeper than the interpreter stack raised RecursionError
             (not a ValueError) out of it, and so out of compute_rune_wpa:
             /api/rune-wpa answered a 500.
             (b) _latest_pulled_version promises "" when _index.json is
             absent or malformed, but the same nesting raised RecursionError
             out of it, and a non-string latest_pulled (a list, an object, a
             number) was str()-ed into a junk directory name.
             (c) _default_runes_json joined latest_pulled onto the ddragon
             directory unchecked, so a ".." or an absolute value loaded the
             rune catalog from a runesReforged.json OUTSIDE that directory.
S144-T-2279  (rune half) a non-finite expected win-probability (a trained
             model file carrying a NaN weight, or an infinite weight meeting
             a zero feature) was summed into every rune row, so each row
             read NaN and the route's strict-JSON body refused it - a 500 on
             every request until the model file changed.
S144-T-2286  _participant_runes documents "a participant whose id / team /
             win is not a number is absent", but a NULL win was read as 0 (a
             LOSS), biasing every rune that participant ran toward a
             negative wpa, and an out-of-range win (2, -1) was counted as
             is, so observed_winrate could leave [0, 1]. A participant with
             an unknown outcome is now absent.
"""
from __future__ import annotations

import json
import logging
import math
from pathlib import Path
from unittest import mock

import pytest

from core import rune_wpa
from core.post_game_score import FEATURE_NAMES, WpaModel
from tests.test_rune_wpa import CHEAP_SHOT, ELECTROCUTE, _add_match, _build_db

_DEEP = "[" * 200_000 + "]" * 200_000


def _catalog(path: Path, runes: list[dict]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = [{"id": 8100, "key": "Domination",
            "slots": [{"runes": runes}]}]
    path.write_bytes(json.dumps(doc).encode("utf-8"))
    return path


def _electrocute() -> list[dict]:
    return [{"id": ELECTROCUTE, "name": "Electrocute",
             "icon": "perk-images/Electrocute.png"},
            {"id": CHEAP_SHOT, "name": "Cheap Shot", "icon": ""}]


# -- S144-T-2278 (a): a deeply nested catalog is unparseable, not a crash ---

def test_t2278_deeply_nested_catalog_is_fail_soft(tmp_path, caplog):
    p = tmp_path / "runesReforged.json"
    p.write_bytes(_DEEP.encode("ascii"))
    with caplog.at_level(logging.WARNING, logger="rc.rune_wpa"):
        assert rune_wpa.load_rune_catalog(p) == {}
    assert any("load_rune_catalog" in r.getMessage() for r in caplog.records)


def test_t2278_deeply_nested_catalog_does_not_break_the_sweep(tmp_path):
    p = tmp_path / "runesReforged.json"
    p.write_bytes(_DEEP.encode("ascii"))
    conn = _build_db()
    _add_match(conn, "TEST_RW_2278", team100_gold=5000, team200_gold=0,
               team100_win=1, runes={1: {"keystone": ELECTROCUTE}})
    out = rune_wpa.compute_rune_wpa(conn, min_n=1, runes_json=p)
    assert out["ok"] is True
    assert out["items"] == []


# -- S144-T-2278 (b): _latest_pulled_version never raises, never str()s junk

def test_t2278_deeply_nested_index_reads_as_absent(tmp_path):
    dd = tmp_path / "ddragon"
    dd.mkdir()
    (dd / "_index.json").write_bytes(
        ('{"latest_pulled": ' + _DEEP + "}").encode("ascii"))
    with mock.patch.object(rune_wpa, "_DDRAGON_DIR", dd):
        assert rune_wpa._latest_pulled_version() == ""
        assert rune_wpa._default_runes_json() == rune_wpa._RUNES_JSON


@pytest.mark.parametrize("value", [["16.11.1"], {"v": "16.11.1"}, 16, True],
                         ids=["list", "object", "int", "bool"])
def test_t2278_non_string_latest_pulled_reads_as_absent(tmp_path, value):
    dd = tmp_path / "ddragon"
    dd.mkdir()
    (dd / "_index.json").write_bytes(
        json.dumps({"latest_pulled": value}).encode("utf-8"))
    with mock.patch.object(rune_wpa, "_DDRAGON_DIR", dd):
        assert rune_wpa._latest_pulled_version() == ""


def test_t2278_string_latest_pulled_still_reads_stripped(tmp_path):
    dd = tmp_path / "ddragon"
    dd.mkdir()
    (dd / "_index.json").write_bytes(b'{"latest_pulled": "  9.9.9 "}')
    with mock.patch.object(rune_wpa, "_DDRAGON_DIR", dd):
        assert rune_wpa._latest_pulled_version() == "9.9.9"


# -- S144-T-2278 (c): the patch-current catalog stays inside the ddragon dir

def _escape_layout(tmp_path: Path) -> tuple[Path, Path]:
    dd = tmp_path / "ddragon"
    dd.mkdir()
    outside = tmp_path / "outside"
    _catalog(outside / "runesReforged.json",
             [{"id": ELECTROCUTE, "name": "Evil", "icon": "evil.png"}])
    return dd, outside


def test_t2278_dotdot_latest_pulled_falls_back_to_the_pin(tmp_path):
    dd, _outside = _escape_layout(tmp_path)
    (dd / "_index.json").write_bytes(b'{"latest_pulled": "../outside"}')
    with mock.patch.object(rune_wpa, "_DDRAGON_DIR", dd):
        assert rune_wpa._default_runes_json() == rune_wpa._RUNES_JSON


def test_t2278_absolute_latest_pulled_falls_back_to_the_pin(tmp_path):
    dd, outside = _escape_layout(tmp_path)
    (dd / "_index.json").write_bytes(
        json.dumps({"latest_pulled": str(outside.resolve())}).encode("utf-8"))
    with mock.patch.object(rune_wpa, "_DDRAGON_DIR", dd):
        assert rune_wpa._default_runes_json() == rune_wpa._RUNES_JSON


def test_t2278_escaped_catalog_never_names_a_rune(tmp_path):
    dd, _outside = _escape_layout(tmp_path)
    (dd / "_index.json").write_bytes(b'{"latest_pulled": "../outside"}')
    pin = _catalog(tmp_path / "pin" / "runesReforged.json", _electrocute())
    with mock.patch.object(rune_wpa, "_DDRAGON_DIR", dd), \
            mock.patch.object(rune_wpa, "_RUNES_JSON", pin):
        assert rune_wpa.load_rune_catalog()[ELECTROCUTE][0] == "Electrocute"


def test_t2278_contained_nested_version_still_resolves(tmp_path):
    dd = tmp_path / "ddragon"
    cand = _catalog(dd / "9.9.9" / "runesReforged.json", _electrocute())
    (dd / "_index.json").write_bytes(b'{"latest_pulled": "9.9.9"}')
    with mock.patch.object(rune_wpa, "_DDRAGON_DIR", dd):
        # The unresolved candidate is returned, as before the fix.
        assert rune_wpa._default_runes_json() == cand


# -- S144-T-2279 (rune half): a non-finite expectation never reaches a row -

def _model(weight: float, index: int = 0) -> WpaModel:
    weights = [0.0] * len(FEATURE_NAMES)
    weights[index] = weight
    return WpaModel(weights=tuple(weights), feature_names=FEATURE_NAMES,
                    n_samples=50, version=1)


_BOTH = {1: {"keystone": ELECTROCUTE}, 6: {"keystone": ELECTROCUTE}}


def _two_matches():
    conn = _build_db()
    for i in range(2):
        _add_match(conn, f"TEST_RW_2279{i}", team100_gold=5000,
                   team200_gold=0, team100_win=1, runes=_BOTH)
    return conn


# A NaN weight poisons z outright. An infinite weight on xp_diff - 0 at the
# fixture's baseline, both teams carry equal xp - is inf * 0 = NaN.
_XP_DIFF = FEATURE_NAMES.index("xp_diff")


@pytest.mark.parametrize(("weight", "index"),
                         [(math.nan, 0), (math.inf, _XP_DIFF)],
                         ids=["nan-weight", "inf-weight-times-zero"])
def test_t2279_non_finite_model_yields_strict_json(weight, index, caplog):
    conn = _two_matches()
    with caplog.at_level(logging.WARNING, logger="rc.rune_wpa"):
        out = rune_wpa.compute_rune_wpa(conn, min_n=1,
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


def test_t2279_non_finite_team_skips_its_match_whole():
    conn = _two_matches()
    # The clean match is told apart by its gold: 4000 / 5 = 800 a head,
    # against 5000 / 5 = 1000 in the two poisoned ones.
    _add_match(conn, "TEST_RW_2279_CLEAN", team100_gold=4000,
               team200_gold=0, team100_win=1, runes=_BOTH)
    real = rune_wpa._expected_win_for_team

    def _poison(rows, t_s, team, model):
        # Team 200 of a poisoned match reads NaN. That match's team-100
        # sample was already gathered when it raised, and must be rolled
        # back with the rest of the match, never half-counted.
        team100_gold = {g for pid, g, _xp in rows if 1 <= pid <= 5}
        if team == 200 and team100_gold == {1000}:
            return math.nan
        return real(rows, t_s, team, model)

    with mock.patch.object(rune_wpa, "_expected_win_for_team", _poison):
        out = rune_wpa.compute_rune_wpa(conn, min_n=1)
    ks = next(it for it in out["items"] if it["rune_id"] == ELECTROCUTE)
    # Only the clean match counts: one team-100 and one team-200 pick.
    assert ks["n"] == 2
    assert ks["observed_winrate"] == 0.5
    json.dumps(out, allow_nan=False)


def test_t2279_none_is_still_unknown_not_an_error():
    with mock.patch.object(rune_wpa, "_expected_win_for_team",
                           return_value=None):
        assert rune_wpa._team_expectation([], 0.0, 100, None) is None


def test_t2279_finite_model_is_unchanged():
    conn = _two_matches()
    out = rune_wpa.compute_rune_wpa(conn, min_n=1, model=_model(0.0))
    ks = next(it for it in out["items"] if it["rune_id"] == ELECTROCUTE)
    assert ks["n"] == 4
    assert ks["expected_winrate"] == 0.5


# -- S144-T-2286: an unknown outcome is absent, never a loss -----------------

def _one_match_with_win(win_value: object):
    conn = _build_db()
    _add_match(conn, "TEST_RW_2286", team100_gold=0, team200_gold=0,
               team100_win=1, runes={1: {"keystone": ELECTROCUTE},
                                     2: {"keystone": ELECTROCUTE}})
    # Participant 2's outcome is overwritten with the value under test;
    # participant 1 keeps a clean win.
    conn.execute("UPDATE participants SET win=? WHERE match_id=? AND "
                 "participant_id=2", (win_value, "TEST_RW_2286"))
    conn.commit()
    return conn


@pytest.mark.parametrize("win_value", [None, 2, -1, "yes", 0.5],
                         ids=["null", "two", "minus-one", "text", "half"])
def test_t2286_unknown_outcome_participant_is_absent(win_value):
    conn = _one_match_with_win(win_value)
    runes = rune_wpa._participant_runes(conn, "TEST_RW_2286")
    assert 2 not in runes
    assert runes[1][1] == 1
    out = rune_wpa.compute_rune_wpa(conn, min_n=1)
    ks = next(it for it in out["items"] if it["rune_id"] == ELECTROCUTE)
    # Only participant 1's clean win counts; the unknown outcome is neither
    # a loss (observed 0.5) nor an out-of-range sample (observed 1.5).
    assert ks["n"] == 1
    assert ks["observed_winrate"] == 1.0


@pytest.mark.parametrize("win_value", [0, 1, "1", 1.0],
                         ids=["zero", "one", "text-one", "float-one"])
def test_t2286_known_outcome_still_counts(win_value):
    conn = _one_match_with_win(win_value)
    runes = rune_wpa._participant_runes(conn, "TEST_RW_2286")
    assert runes[2][1] == int(win_value)


def test_t2286_fractional_rune_id_is_not_truncated_onto_a_real_rune():
    conn = _one_match_with_win(1)
    # 8112.5 is no rune; truncating it would credit Electrocute.
    conn.execute("UPDATE participants SET rune_keystone_id=? WHERE "
                 "match_id=? AND participant_id=2",
                 (ELECTROCUTE + 0.5, "TEST_RW_2286"))
    conn.commit()
    runes = rune_wpa._participant_runes(conn, "TEST_RW_2286")
    assert runes[2][2][0] == 0
    out = rune_wpa.compute_rune_wpa(conn, min_n=1)
    ks = next(it for it in out["items"] if it["rune_id"] == ELECTROCUTE)
    assert ks["n"] == 1


@pytest.mark.parametrize(("raw", "want"),
                         [(8112, 8112), (8112.0, 8112), (" 8112 ", 8112),
                          (8112.5, None), (True, None), (None, None),
                          ("x", None), (b"8112", None)],
                         ids=["int", "integral-float", "padded-text",
                              "fraction", "bool", "none", "junk", "bytes"])
def test_t2286_opt_int_contract(raw, want):
    assert rune_wpa._opt_int(raw) == want


def test_t2286_null_team_reads_as_unknown_team():
    conn = _one_match_with_win(1)
    conn.execute("UPDATE participants SET team_id=NULL WHERE match_id=? "
                 "AND participant_id=2", ("TEST_RW_2286",))
    conn.commit()
    runes = rune_wpa._participant_runes(conn, "TEST_RW_2286")
    # Team 0 is the "unknown team" the sweep skips (no expectation).
    assert runes[2][0] == 0
    out = rune_wpa.compute_rune_wpa(conn, min_n=1)
    ks = next(it for it in out["items"] if it["rune_id"] == ELECTROCUTE)
    assert ks["n"] == 1
