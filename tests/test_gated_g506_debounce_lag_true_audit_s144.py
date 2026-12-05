# arch: s144 true-audit - tools/gated_g506_debounce_lag.py hardening | section=tests | frozen=no
"""s144 lane 8 (true-audit) - `tools/gated_g506_debounce_lag.py` hardening.

The G5-06 grader's contract is a VERDICT line and exit 0 / 1 / 2; the sampler's
is one JSON line per poll for the whole game. Each defect below was measured on
the pre-fix module by calling the real function:

  S144-T-2523  `grade` raised OverflowError on a finite but huge over-bound lag
               (a junk coach `game_time_s`): `end - timedelta(seconds=lag)` left
               the calendar.
  S144-T-2524  `slow_calls` raised on a trace `ts` no calendar date holds
               (OverflowError / OSError / ValueError from `fromtimestamp`) and on
               a huge `dur_ms`, killing the grade with a traceback.
  S144-T-2525  `parse_log` raised ValueError on ONE timestamp-shaped line out of
               range ("99:99:99 ..."), which `main` turned into NO_RESULT for the
               whole game; non-ASCII digits were read as a timestamp.
  S144-T-2526  a tz-aware `wall` in the samples file raised TypeError (aware
               vs naive compare) out of `grade`.
  S144-T-2527  an unreadable `--samples` / `--trace` path (a directory) raised a
               traceback; an unreadable trace must also keep `trace_ok` False.
  S144-T-2528  the sampler caught OSError / ValueError only, so an
               http.client.IncompleteRead (a dashboard restart mid-body) or a
               RecursionError from a deeply nested body ended the sampler mid-game.
  S144-T-2529  `--interval` took 0, a negative, NaN (a busy loop of GETs) and
               inf (OverflowError in time.sleep).
  S144-T-2530  `--until` at or before `--since` (a game across midnight) graded
               an empty window as a bare NO_RESULT with no reason.
"""
from __future__ import annotations

import http.client
import json
from datetime import datetime, timedelta

import pytest

from tests.test_gated_g506_debounce_lag import DAY, PROOF, SINCE, UNTIL, run
from tools import gated_g506_debounce_lag as g

_ARGS_WIN = ["--since", "20:00:00", "--until", "20:10:00"]
_FIRST = datetime(1, 1, 1)  # the calendar's first instant


def _grade(rows, slow=(), budget_ok=True):
    return g.grade(rows, g.parse_log([PROOF], DAY), list(slow), SINCE, UNTIL, budget_ok)


def _files(tmp_path, rows):
    lp = tmp_path / "2026-10-27.log"
    lp.write_text(PROOF + "\n", encoding="utf-8")
    sp = tmp_path / "s.jsonl"
    sp.write_text("".join(json.dumps(s) + "\n" for s in rows), encoding="utf-8")
    tp = tmp_path / "trace.jsonl"
    tp.write_text("", encoding="utf-8")
    return lp, sp, tp


# -- S144-T-2523: a huge lag is graded, never a traceback ---------------------

def test_huge_finite_lag_is_graded_not_raised():
    rows = run(spikes={20: 1e300})
    rep = _grade(rows)
    assert rep["over_bound"][0]["lag_s"] == 1e300
    assert rep["verdict"] == "FAIL"


def test_back_floor_is_the_calendar_start():
    end = datetime(2026, 10, 27, 20, 8, 20, 5)
    assert g._back(end, 1e300) == _FIRST
    assert g._back(end, 1e12) == _FIRST
    assert g._back(end, 200) == end - timedelta(seconds=200)


def test_huge_lag_window_reaches_back_to_any_excuse():
    rows = run(spikes={20: 1e12})  # inside timedelta range, off the calendar
    excuse = "19:00:00.000 ERROR rc.arena Arena coach error: boom"
    rep = g.grade(rows, g.parse_log([PROOF, excuse], DAY), [], SINCE, UNTIL, True)
    assert rep["over_bound"][0]["excuses"] == [excuse]


def test_ordinary_lag_window_is_unchanged():
    rows = run(spikes={20: 200})
    early = "19:00:00.000 ERROR rc.arena Arena coach error: boom"
    rep = g.grade(rows, g.parse_log([PROOF, early], DAY), [], SINCE, UNTIL, True)
    assert rep["over_bound"][0]["excuses"] == []


# -- S144-T-2524: a trace row no calendar holds -------------------------------

@pytest.mark.parametrize("ts", [1e20, -1e20, 1e300])
def test_unplaceable_slow_trace_ts_is_skipped_not_raised(ts):
    t = datetime(2026, 10, 27, 20, 0).timestamp()
    rows = [{"ts": ts, "mode": "arena", "phase": "coach", "dur_ms": 25000},
            {"ts": t, "mode": "arena", "phase": "coach", "dur_ms": 25000}]
    end = datetime.fromtimestamp(t)
    assert g.slow_calls(rows) == [(end - timedelta(seconds=25), end)]


def test_unplaceable_slow_call_makes_the_trace_unusable(tmp_path, capsys):
    lp, sp, tp = _files(tmp_path, run(spikes={20: 200}))
    row = {"ts": 1e20, "mode": "arena", "phase": "coach", "dur_ms": 25000}
    tp.write_text(json.dumps(row) + "\n", encoding="utf-8")
    assert g._load_trace(tp) == ([row], False)
    args = ["grade", "--samples", str(sp), "--log", str(lp), "--trace", str(tp),
            "--budget-ok"]
    assert g.main(args + _ARGS_WIN) == 1
    assert "no usable --trace file" in capsys.readouterr().out


def test_unplaceable_fast_trace_row_leaves_the_trace_usable(tmp_path):
    tp = tmp_path / "trace.jsonl"
    rows = [{"ts": 1e20, "mode": "arena", "phase": "coach", "dur_ms": 19000},
            {"ts": 1e20, "mode": "aram", "phase": "coach", "dur_ms": 25000}]
    tp.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    assert g._load_trace(tp) == (rows, True)


def test_huge_slow_duration_reaches_back_to_the_calendar_start():
    t = datetime(2026, 10, 27, 20, 0).timestamp()
    rows = [{"ts": t, "mode": "arena", "phase": "coach", "dur_ms": 1e300}]
    assert g.slow_calls(rows) == [(_FIRST, datetime.fromtimestamp(t))]


def test_unplaceable_fast_or_other_mode_rows_stay_ignored():
    rows = [{"ts": 1e20, "mode": "arena", "phase": "coach", "dur_ms": 19000},
            {"ts": 1e20, "mode": "aram", "phase": "coach", "dur_ms": 25000}]
    assert g.slow_calls(rows) == []


# -- S144-T-2525: one bad log line degrades one line --------------------------

def test_out_of_range_timestamp_line_is_dropped_not_fatal():
    parsed = g.parse_log(["99:99:99 junk", "25:00:00.5 x", PROOF], DAY)
    assert [line for _, line in parsed] == [PROOF]


def test_main_grades_past_an_out_of_range_log_line(tmp_path, capsys):
    lp, sp, tp = _files(tmp_path, run())
    lp.write_text("99:99:99 continuation\n" + PROOF + "\n", encoding="utf-8")
    args = ["grade", "--samples", str(sp), "--log", str(lp), "--trace", str(tp)]
    assert g.main(args + _ARGS_WIN) == 0
    assert "PASS" in capsys.readouterr().out


def test_non_ascii_digits_are_not_a_timestamp():
    arabic = "\u0662\u0660:\u0660\u0661:\u0660\u0665 x"  # Arabic-Indic 20:01:05
    assert g.parse_log([arabic], DAY) == []


def test_non_ascii_digit_log_name_is_not_a_date(tmp_path):
    with pytest.raises(ValueError, match="pass --date"):
        g.log_date(tmp_path / "\uff12\uff10\uff12\uff16-10-27.log")


# -- S144-T-2526: a tz-aware wall --------------------------------------------

def test_tz_aware_wall_is_read_as_local_time():
    rows = run()
    local = datetime.fromisoformat(rows[3]["wall"])
    rows[3] = dict(rows[3], wall=local.astimezone().isoformat())
    assert g._wall(rows[3]) == local
    assert _grade(rows)["verdict"] == "PASS"


def test_tz_aware_wall_off_the_local_calendar_is_unknown():
    assert g._wall({"wall": "0001-01-01T00:00:00+14:00"}) is None
    assert g._wall({"wall": "9999-12-31T23:59:59-14:00"}) is None


# -- S144-T-2527: unreadable input paths -------------------------------------

def test_samples_path_that_is_a_directory_is_no_result(tmp_path, capsys):
    lp, _sp, tp = _files(tmp_path, run())
    args = ["grade", "--samples", str(tmp_path), "--log", str(lp), "--trace", str(tp)]
    assert g.main(args + _ARGS_WIN) == 1
    assert "NO_RESULT" in capsys.readouterr().out


def test_trace_path_that_is_a_directory_cannot_rule_out_a_slow_call(tmp_path, capsys):
    lp, sp, _tp = _files(tmp_path, run(spikes={20: 200}))
    args = ["grade", "--samples", str(sp), "--log", str(lp), "--trace", str(tmp_path),
            "--budget-ok"]
    assert g.main(args + _ARGS_WIN) == 1
    assert "no usable --trace file" in capsys.readouterr().out


def test_load_trace_flags_a_missing_or_unreadable_file(tmp_path):
    tp = tmp_path / "t.jsonl"
    assert g._load_trace(tp) == ([], False)
    tp.write_text(json.dumps({"a": 1}) + "\n", encoding="utf-8")
    assert g._load_trace(tp) == ([{"a": 1}], True)
    assert g._load_trace(tmp_path) == ([], False)


# -- S144-T-2528: the sampler survives a bad poll ----------------------------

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


def test_deeply_nested_coach_file_reads_as_none(tmp_path):
    p = tmp_path / "coach.json"
    p.write_text("[" * 200000, encoding="utf-8")
    assert g._read_json(p) is None


# -- S144-T-2529: --interval -------------------------------------------------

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


# -- S144-T-2530: an empty window says why ------------------------------------

@pytest.mark.parametrize("until", ["20:00:00", "19:59:59", "00:10:00"])
def test_until_not_after_since_is_no_result_with_reason(tmp_path, capsys, until):
    lp, sp, tp = _files(tmp_path, run())
    args = ["grade", "--samples", str(sp), "--log", str(lp), "--trace", str(tp),
            "--since", "20:00:00", "--until", until]
    assert g.main(args) == 1
    out = capsys.readouterr().out
    assert "NO_RESULT" in out and "--until" in out


def test_one_second_window_is_still_graded(tmp_path, capsys):
    lp, sp, tp = _files(tmp_path, run())
    args = ["grade", "--samples", str(sp), "--log", str(lp), "--trace", str(tp),
            "--since", "20:00:00", "--until", "20:00:01"]
    assert g.main(args) == 1
    assert "--until" not in capsys.readouterr().out
