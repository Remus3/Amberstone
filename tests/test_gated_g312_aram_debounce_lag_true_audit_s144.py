# arch: s144 true-audit - tools/gated_g312_aram_debounce_lag.py hardening | section=tests | frozen=no
"""s144 lane 8 (true-audit) - `tools/gated_g312_aram_debounce_lag.py` hardening.

The G3-12 grader's contract is a VERDICT line and exit 0 / 1 / 2; the sampler's
is one JSON line per poll for the whole game. G3-12 imports its log parser and
wall reader from the G5-06 tool, so the G5-06 S144-T-2525 / 2526 fixes already
reach it; the defects below live in G3-12's OWN code and were each measured on
the pre-fix module by calling the real function:

  S144-T-2532  `grade` raised OverflowError on a finite but huge over-bound lag
               (a junk coach `game_time_s`): `end - timedelta(seconds=lag)`.
  S144-T-2533  `slow_calls` raised OverflowError on a trace `ts` no calendar
               date holds and on a huge `dur_ms`, for a coach AND a non-coach
               ARAM phase; such a slow record must also make the trace unusable.
  S144-T-2534  an unreadable `--samples` / `--trace` path (a directory) raised
               PermissionError out of `main`.
  S144-T-2535  the sampler caught OSError / ValueError only, so an
               http.client.IncompleteRead or a RecursionError ended it mid-game.
  S144-T-2536  `--interval` took 0, a negative, NaN (a busy GET loop) and inf.
  S144-T-2537  `--until` at or before `--since` graded an empty window as a bare
               NO_RESULT with no reason.
"""
from __future__ import annotations

import http.client
import json
from datetime import datetime, timedelta

import pytest

from tests.test_gated_g312_aram_debounce_lag import DAY, PROOF, SINCE, UNTIL, run
from tools import gated_g312_aram_debounce_lag as g

_ARGS_WIN = ["--since", "20:00:00", "--until", "20:10:00"]
_FIRST = datetime(1, 1, 1)  # the calendar's first instant
_T = datetime(2026, 11, 4, 20, 0).timestamp()


def _grade(rows, lines=(PROOF,), slow=(), budget_ok=True):
    return g.grade(rows, g.parse_log(list(lines), DAY), list(slow), SINCE, UNTIL, budget_ok)


def _files(tmp_path, rows):
    lp = tmp_path / "2026-11-04.log"
    lp.write_text(PROOF + "\n", encoding="utf-8")
    sp = tmp_path / "s.jsonl"
    sp.write_text("".join(json.dumps(s) + "\n" for s in rows), encoding="utf-8")
    tp = tmp_path / "trace.jsonl"
    tp.write_text("", encoding="utf-8")
    return lp, sp, tp


# -- characterization: valid input is unchanged --------------------------------

def test_ordinary_slow_calls_are_unchanged():
    rows = [{"ts": _T, "mode": "aram", "phase": "coach", "dur_ms": 25000},
            {"ts": _T, "mode": "aram", "phase": "tick", "dur_ms": 1500},
            {"ts": _T, "mode": "aram", "phase": "tick", "dur_ms": 900}]
    end = datetime.fromtimestamp(_T)
    assert g.slow_calls(rows) == [(end - timedelta(seconds=25), end),
                                  (end - timedelta(milliseconds=1500), end)]


def test_ordinary_lag_window_is_unchanged():
    early = "19:00:00.000 ERROR rc.aram ARAM coach error: boom"
    rep = _grade(run(spikes={20: 200}), lines=(PROOF, early))
    assert rep["over_bound"][0]["excuses"] == []
    assert rep["verdict"] == "FAIL"


# -- S144-T-2532: a huge lag is graded, never a traceback -----------------------

def test_huge_finite_lag_is_graded_not_raised():
    rep = _grade(run(spikes={20: 1e300}))
    assert rep["over_bound"][0]["lag_s"] == 1e300
    assert rep["verdict"] == "FAIL"


def test_back_floor_is_the_calendar_start():
    end = datetime(2026, 11, 4, 20, 8, 20, 5)
    assert g._back(end, 1e300) == _FIRST
    assert g._back(end, 1e12) == _FIRST
    assert g._back(end, 200) == end - timedelta(seconds=200)


def test_huge_lag_window_reaches_back_to_any_excuse():
    excuse = "19:00:00.000 ERROR rc.aram ARAM coach error: boom"
    rep = _grade(run(spikes={20: 1e12}), lines=(PROOF, excuse))
    assert rep["over_bound"][0]["excuses"] == [excuse]
    assert rep["over_bound"][0]["verdict"] == "INCONCLUSIVE"


# -- S144-T-2533: a trace row no calendar holds -------------------------------

# 1e17: OSError on Windows, ValueError (year past 9999) elsewhere; the others
# OverflowError, so every except branch of _from_ts is reached on Windows.
@pytest.mark.parametrize("ts", [1e17, 1e20, -1e20, 1e300])
@pytest.mark.parametrize(("phase", "dur"), [("coach", 25000), ("tick", 1500)])
def test_unplaceable_slow_trace_ts_is_skipped_not_raised(ts, phase, dur):
    rows = [{"ts": ts, "mode": "aram", "phase": phase, "dur_ms": dur},
            {"ts": _T, "mode": "aram", "phase": "coach", "dur_ms": 25000}]
    end = datetime.fromtimestamp(_T)
    assert g.slow_calls(rows) == [(end - timedelta(seconds=25), end)]


@pytest.mark.parametrize("phase", ["coach", "parse"])
def test_huge_slow_duration_reaches_back_to_the_calendar_start(phase):
    rows = [{"ts": _T, "mode": "aram", "phase": phase, "dur_ms": 1e300}]
    assert g.slow_calls(rows) == [(_FIRST, datetime.fromtimestamp(_T))]


def test_unplaceable_fast_or_other_mode_rows_stay_ignored():
    rows = [{"ts": 1e20, "mode": "aram", "phase": "coach", "dur_ms": 19000},
            {"ts": 1e20, "mode": "aram", "phase": "tick", "dur_ms": 900},
            {"ts": 1e20, "mode": "arena", "phase": "coach", "dur_ms": 25000}]
    assert g.slow_calls(rows) == []


@pytest.mark.parametrize(("phase", "dur"), [("coach", 25000), ("shadow", 1200)])
def test_unplaceable_slow_record_makes_the_trace_unusable(tmp_path, capsys, phase, dur):
    lp, sp, tp = _files(tmp_path, run(spikes={20: 200}))
    row = {"ts": 1e20, "mode": "aram", "phase": phase, "dur_ms": dur}
    tp.write_text(json.dumps(row) + "\n", encoding="utf-8")
    assert g._load_trace(tp) == ([row], False)
    args = ["grade", "--samples", str(sp), "--log", str(lp), "--trace", str(tp), "--budget-ok"]
    assert g.main(args + _ARGS_WIN) == 1
    assert "no usable --trace file" in capsys.readouterr().out


def test_unplaceable_fast_trace_rows_leave_the_trace_usable(tmp_path):
    tp = tmp_path / "trace.jsonl"
    rows = [{"ts": 1e20, "mode": "aram", "phase": "coach", "dur_ms": 19000},
            {"ts": 1e20, "mode": "aram", "phase": "tick", "dur_ms": 900},
            {"ts": 1e20, "mode": "arena", "phase": "coach", "dur_ms": 25000}]
    tp.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    assert g._load_trace(tp) == (rows, True)


# -- S144-T-2534: unreadable input paths -------------------------------------

def test_samples_path_that_is_a_directory_is_no_result(tmp_path, capsys):
    lp, _sp, tp = _files(tmp_path, run())
    args = ["grade", "--samples", str(tmp_path), "--log", str(lp), "--trace", str(tp)]
    assert g.main(args + _ARGS_WIN) == 1
    assert "G3-12 verdict: NO_RESULT" in capsys.readouterr().out


def test_trace_path_that_is_a_directory_cannot_rule_out_a_slow_call(tmp_path, capsys):
    lp, sp, _tp = _files(tmp_path, run(spikes={20: 200}))
    args = ["grade", "--samples", str(sp), "--log", str(lp), "--trace", str(tmp_path), "--budget-ok"]
    assert g.main(args + _ARGS_WIN) == 1
    assert "no usable --trace file" in capsys.readouterr().out


def test_load_trace_flags_a_missing_or_unreadable_file(tmp_path):
    tp = tmp_path / "t.jsonl"
    assert g._load_trace(tp) == ([], False)
    tp.write_text(json.dumps({"a": 1}) + "\n", encoding="utf-8")
    assert g._load_trace(tp) == ([{"a": 1}], True)
    assert g._load_trace(tmp_path) == ([], False)


# -- S144-T-2535: the sampler survives a bad poll ----------------------------

@pytest.mark.parametrize("exc", [http.client.IncompleteRead(b"x"), RecursionError("deep")])
def test_sampler_survives_a_poll_failure(monkeypatch, capsys, exc):
    monkeypatch.setattr(g, "_read_json", lambda p: {"game_time_s": 100})

    def boom(base):
        raise exc

    monkeypatch.setattr(g, "_get_state", boom)
    monkeypatch.setattr(g.time, "sleep", lambda s: None)
    assert g.main(["sample", "--count", "2"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert [json.loads(x)["error"] for x in lines] == [type(exc).__name__] * 2


# -- S144-T-2536: --interval -------------------------------------------------

@pytest.mark.parametrize("bad", ["0", "-5", "nan", "inf", "3601", "abc"])
def test_interval_out_of_range_is_refused(monkeypatch, bad):
    polls = []
    monkeypatch.setattr(g, "_read_json", lambda p: None)
    monkeypatch.setattr(g, "_get_state", lambda base: polls.append(base) or {})
    with pytest.raises(SystemExit) as excinfo:
        g.main(["sample", "--count", "1", "--interval", bad])
    assert excinfo.value.code == 2
    assert polls == []  # refused before the first poll


def test_interval_in_range_is_accepted(monkeypatch, capsys):
    monkeypatch.setattr(g, "_read_json", lambda p: None)
    monkeypatch.setattr(g, "_get_state", lambda base: {})
    assert g.main(["sample", "--count", "1", "--interval", "0.5"]) == 0
    assert g.main(["sample", "--count", "1", "--interval", "3600"]) == 0
    assert len(capsys.readouterr().out.splitlines()) == 2


# -- S144-T-2537: an empty window says why ------------------------------------

@pytest.mark.parametrize("until", ["20:00:00", "19:59:59", "00:10:00"])
def test_until_not_after_since_is_no_result_with_reason(tmp_path, capsys, until):
    lp, sp, tp = _files(tmp_path, run())
    args = ["grade", "--samples", str(sp), "--log", str(lp), "--trace", str(tp),
            "--since", "20:00:00", "--until", until]
    assert g.main(args) == 1
    out = capsys.readouterr().out
    assert "G3-12 verdict: NO_RESULT" in out and "--until" in out


def test_one_second_window_is_still_graded(tmp_path, capsys):
    lp, sp, tp = _files(tmp_path, run())
    args = ["grade", "--samples", str(sp), "--log", str(lp), "--trace", str(tp),
            "--since", "20:00:00", "--until", "20:00:01"]
    assert g.main(args) == 1
    assert "--until" not in capsys.readouterr().out
