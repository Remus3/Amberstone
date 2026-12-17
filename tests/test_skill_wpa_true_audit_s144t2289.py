"""s144 lane 8 (true-audit) cycle 574 - core/skill_wpa.py, second pass.

tests/test_skill_wpa_audit_s144.py closed the first menu (F1-F10). Cycles
570-573 fixed, in the sibling WPA modules, a non-finite expectation
(S144-T-2279) and ids truncated onto real ones (S144-T-2287). This pass
ports both to the skill module (filed for it as S144-T-2289). Each test
was written RED against the pre-fix module. Synthetic data only:
hand-written match ids and an in-memory sqlite DB (never the live corpus).

S144-T-2279  (skill half) a non-finite expected win-probability (a model
             file carrying a NaN weight, or an infinite weight meeting a
             zero feature) was summed into the (champion, slot) row, so it
             read NaN: the strict-JSON /api/skill-wpa body refuses that
             row, and the NaN sort key leaves the order undefined. It is
             now a data error of its match: the match is skipped whole and
             logged.
S144-T-2287  (skill half) _opt_int truncated a fractional value onto a
             real one and read a BLOB cell (bytes) as a number: a 0.5
             outcome read as a LOSS, participant 1.5 as participant 1,
             champion 103.5 as Ahri, skill slot 1.5 as Q, and b"1" /
             b"103" / b"300000" as 1 / 103 / 300000. A finite fractional
             skill-up time is still a time (it truncates to the ms).
"""
from __future__ import annotations

import json
import logging
import math
from unittest import mock

import pytest

from core import skill_wpa
from core.post_game_score import FEATURE_NAMES, WpaModel
from tests.test_skill_wpa import AHRI, SYNDRA, _add_match, _build_db


def _row(result: dict, champ: int, slot: int = 1) -> dict | None:
    for it in result["items"]:
        if it["champion_id"] == champ and it["skill_slot"] == slot:
            return it
    return None


def _n(result: dict, champ: int, slot: int = 1) -> int:
    row = _row(result, champ, slot)
    return row["n"] if row else 0


# -- S144-T-2279 (skill half): a non-finite expectation never reaches a row

def _model(weight: float, index: int = 0) -> WpaModel:
    weights = [0.0] * len(FEATURE_NAMES)
    weights[index] = weight
    return WpaModel(weights=tuple(weights), feature_names=FEATURE_NAMES,
                    n_samples=50, version=1)


def _two_matches():
    conn = _build_db()
    for i in range(2):
        _add_match(conn, f"TEST_SK_2289{i}", team100_gold=5000,
                   team200_gold=0, team100_win=1,
                   maxes=[(1, AHRI, 1, 300_000), (6, SYNDRA, 2, 300_000)])
    return conn


# A NaN weight poisons z outright. An infinite weight on xp_diff - 0 in the
# fixture, every participant carries equal xp - is inf * 0 = NaN.
_XP_DIFF = FEATURE_NAMES.index("xp_diff")


@pytest.mark.parametrize(("weight", "index"),
                         [(math.nan, 0), (math.inf, _XP_DIFF)],
                         ids=["nan-weight", "inf-weight-times-zero"])
def test_t2279_non_finite_model_yields_strict_json(weight, index, caplog):
    conn = _two_matches()
    with caplog.at_level(logging.WARNING, logger="rc.skill_wpa"):
        out = skill_wpa.compute_skill_wpa(conn, min_n=1,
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
    _add_match(conn, "TEST_SK_2289_CLEAN", team100_gold=4000,
               team200_gold=0, team100_win=1,
               maxes=[(1, AHRI, 1, 300_000), (6, SYNDRA, 2, 300_000)])
    real = skill_wpa._expected_win_for_team

    def _poison(rows, t_s, team, model):
        # Team 200 of a poisoned match reads inf. That match's team-100 max
        # may already be gathered when it raises, and must be rolled back
        # with the rest of the match, never half-counted.
        team100_gold = {g for pid, g, _xp in rows if 1 <= pid <= 5}
        if team == 200 and team100_gold == {1000}:
            return math.inf
        return real(rows, t_s, team, model)

    with mock.patch.object(skill_wpa, "_expected_win_for_team", _poison):
        out = skill_wpa.compute_skill_wpa(conn, min_n=1)
    # Only the clean match counts: one Ahri Q max and one Syndra W max.
    assert _n(out, AHRI, 1) == 1
    assert _n(out, SYNDRA, 2) == 1
    json.dumps(out, allow_nan=False)


def test_t2279_none_is_still_unknown_not_an_error():
    with mock.patch.object(skill_wpa, "_expected_win_for_team",
                           return_value=None):
        assert skill_wpa._team_expectation([], 0.0, 100, None) is None


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
def test_t2279_team_expectation_raises_a_match_data_error(value):
    with mock.patch.object(skill_wpa, "_expected_win_for_team",
                           return_value=value), \
         pytest.raises(skill_wpa._MATCH_DATA_ERRORS, match="non-finite"):
        skill_wpa._team_expectation([], 0.0, 100, None)


def test_t2279_finite_model_is_unchanged():
    conn = _two_matches()
    out = skill_wpa.compute_skill_wpa(conn, min_n=1, model=_model(0.0))
    row = _row(out, AHRI, 1)
    assert row is not None
    assert row["n"] == 2
    assert row["expected_winrate"] == 0.5


# -- S144-T-2287 (skill half): no truncation, no BLOB read as a number -----

def _one_match():
    conn = _build_db()
    _add_match(conn, "TEST_SK_2287", team100_gold=0, team200_gold=0,
               team100_win=1,
               maxes=[(1, AHRI, 1, 300_000), (2, AHRI, 1, 300_000)])
    return conn


# One literal statement per (table, column) under test: no SQL is built
# from a string at run time.
_UPDATE_SQL = {
    ("participants", "win"):
        "UPDATE participants SET win=? WHERE match_id='TEST_SK_2287' "
        "AND participant_id=?",
    ("participants", "participant_id"):
        "UPDATE participants SET participant_id=? WHERE "
        "match_id='TEST_SK_2287' AND participant_id=?",
    ("participants", "champion_id"):
        "UPDATE participants SET champion_id=? WHERE "
        "match_id='TEST_SK_2287' AND participant_id=?",
    ("timeline_events", "participant_id"):
        "UPDATE timeline_events SET participant_id=? WHERE "
        "match_id='TEST_SK_2287' AND participant_id=?",
    ("timeline_events", "skill_slot"):
        "UPDATE timeline_events SET skill_slot=? WHERE "
        "match_id='TEST_SK_2287' AND participant_id=?",
}


def _set_participant(conn, column: str, value: object, pid: int = 2):
    conn.execute(_UPDATE_SQL["participants", column], (value, pid))
    conn.commit()


def _set_events(conn, column: str, value: object, pid: int = 2):
    conn.execute(_UPDATE_SQL["timeline_events", column], (value, pid))
    conn.commit()


@pytest.mark.parametrize("win_value", [0.5, 1.5, b"1", b"0"],
                         ids=["half", "one-and-a-half", "blob-1", "blob-0"])
def test_t2287_fractional_or_blob_outcome_is_absent(win_value):
    conn = _one_match()
    _set_participant(conn, "win", win_value)
    out = skill_wpa.compute_skill_wpa(conn, min_n=1)
    # Only participant 1's clean win counts.
    assert _n(out, AHRI) == 1
    assert _row(out, AHRI)["observed_winrate"] == 1.0


@pytest.mark.parametrize(("win_value", "expected"),
                         [(0, 0.5), (1, 1.0), (1.0, 1.0), ("0", 0.5)],
                         ids=["int-0", "int-1", "float-1", "text-0"])
def test_t2287_known_outcome_still_counts(win_value, expected):
    conn = _one_match()
    _set_participant(conn, "win", win_value)
    out = skill_wpa.compute_skill_wpa(conn, min_n=1)
    assert _n(out, AHRI) == 2
    assert _row(out, AHRI)["observed_winrate"] == expected


@pytest.mark.parametrize("pid_value", [2.5, b"2"],
                         ids=["fractional", "blob"])
def test_t2287_participant_id_is_not_truncated_onto_a_real_one(pid_value):
    conn = _one_match()
    _set_participant(conn, "participant_id", pid_value)
    meta = skill_wpa._participant_meta(conn, "TEST_SK_2287")
    assert 2 not in meta
    assert meta[1] == (100, 1, AHRI)
    out = skill_wpa.compute_skill_wpa(conn, min_n=1)
    assert _n(out, AHRI) == 1


@pytest.mark.parametrize("champ_value", [AHRI + 0.5, str(AHRI).encode()],
                         ids=["fractional", "blob"])
def test_t2287_champion_id_is_not_truncated_onto_a_real_one(champ_value):
    conn = _one_match()
    _set_participant(conn, "champion_id", champ_value)
    out = skill_wpa.compute_skill_wpa(conn, min_n=1)
    # 103.5 is not Ahri; b"103" is not a number.
    assert _n(out, AHRI) == 1


@pytest.mark.parametrize("pid_value", [2.5, b"2"],
                         ids=["fractional", "blob"])
def test_t2287_event_participant_is_not_truncated_onto_a_real_one(pid_value):
    conn = _one_match()
    # Participant 2's five Q points now name participant 2.5 / b"2":
    # nobody's points, so participant 2 never maxes.
    _set_events(conn, "participant_id", pid_value)
    maxed = skill_wpa._first_maxed_basics(conn, "TEST_SK_2287")
    assert 2 not in maxed
    assert maxed[1] == (1, 300_000)
    assert _n(skill_wpa.compute_skill_wpa(conn, min_n=1), AHRI) == 1


@pytest.mark.parametrize("slot_value", [1.5, b"1"],
                         ids=["fractional", "blob"])
def test_t2287_skill_slot_is_not_truncated_onto_a_basic(slot_value):
    conn = _one_match()
    _set_events(conn, "skill_slot", slot_value)
    maxed = skill_wpa._first_maxed_basics(conn, "TEST_SK_2287")
    # 1.5 is not Q and b"1" is not a number: participant 2 has no point.
    assert 2 not in maxed
    assert maxed[1] == (1, 300_000)


@pytest.mark.parametrize("ts", [300_000.7, "300000", 300_000.0],
                         ids=["fractional", "text", "integral-float"])
def test_t2287_numeric_timestamp_still_places_the_max(ts):
    conn = _one_match()
    conn.execute("UPDATE timeline_events SET timestamp_ms=? WHERE "
                 "match_id='TEST_SK_2287' AND participant_id=2 AND "
                 "timestamp_ms=300000", (ts,))
    conn.commit()
    maxed = skill_wpa._first_maxed_basics(conn, "TEST_SK_2287")
    assert maxed[2] == (1, 300_000)
    out = skill_wpa.compute_skill_wpa(conn, min_n=1)
    assert _n(out, AHRI) == 2
    assert _row(out, AHRI)["avg_max_time_s"] == 300.0


@pytest.mark.parametrize("ts", [b"300000", math.inf, "soon"],
                         ids=["blob", "infinite", "text"])
def test_t2287_unplaceable_timestamp_drops_only_that_participant(ts):
    conn = _one_match()
    conn.execute("UPDATE timeline_events SET timestamp_ms=? WHERE "
                 "match_id='TEST_SK_2287' AND participant_id=2 AND "
                 "timestamp_ms=300000", (ts,))
    conn.commit()
    maxed = skill_wpa._first_maxed_basics(conn, "TEST_SK_2287")
    assert 2 not in maxed
    assert maxed[1] == (1, 300_000)


@pytest.mark.parametrize(("value", "expected"), [
    (103, 103), (103.0, 103), ("103", 103), (" 103 ", 103), (0, 0),
    (None, None), (True, None), (False, None), (103.5, None),
    (math.nan, None), (math.inf, None), (b"103", None), ("x", None),
    (bytearray(b"1"), None),
])
def test_t2287_opt_int_reads_only_integral_numbers(value, expected):
    assert skill_wpa._opt_int(value) == expected
