"""Tests for tools/gated_g245_spawn_stream.py (G2-45 PREP, s144 lane gated c47).

Every input is hand-built (RM-906: no real game, match or player id). The tool
is a read-only grader; these tests pin its verdicts, that its R221 schedule is
the production ``wave_timing`` walked forward, that its R124 schedule is the
G2-39 tool's (``wave_callout``), and the source facts the doc row cites.
"""
from __future__ import annotations

import json
from pathlib import Path

from dashboard import _wave_timing
from tools import gated_g239_wave_clock as g239
from tools import gated_g245_spawn_stream as g245

ROOT = Path(__file__).resolve().parent.parent


def _state(gt, spawns, anchors=None):
    anchors = spawns if anchors is None else anchors
    return {"liveclient": {
        "game_time_s": gt,
        "minion_spawn_events": [{"spawn_at_s": s, "event_id": i} for i, s in enumerate(spawns)],
        "minion_events": [{"at_s": s} for s in anchors],
    }}


def _grade(*states):
    return g245.grade_stream([g245.read_snapshot(s) for s in states])


def test_not_in_game_when_liveclient_empty_or_missing():
    assert g245.read_snapshot({"liveclient": {}}) is None
    assert g245.read_snapshot({}) is None
    assert g245.read_snapshot([]) is None
    assert _grade({"liveclient": {}})["verdict"] == "NOT_IN_GAME"


def test_once_needs_the_wait_after_the_single_event():
    assert _grade(_state(65.0 + g245.ONCE_MIN_WAIT_S, [65.0]))["verdict"] == "ONCE"
    assert _grade(_state(65.0 + g245.ONCE_MIN_WAIT_S - 1, [65.0]))["verdict"] == "TOO_EARLY"
    assert _grade(_state(None, [65.0]))["verdict"] == "TOO_EARLY"


def test_once_wait_covers_two_later_waves_at_the_longest_interval():
    assert g245.ONCE_MIN_WAIT_S > 2 * _wave_timing._DEFAULT_WAVE_INTERVAL_S


def test_repeats_reports_distinct_times_and_median_gap():
    r = _grade(_state(130.0, [65.0, 95.0, 125.0]))
    assert r["verdict"] == "REPEATS"
    assert r["spawn_times"] == [65.0, 95.0, 125.0]
    assert r["median_gap_s"] == 30.0


def test_duplicate_reads_of_one_event_are_not_repeats():
    r = _grade(_state(200.0, [65.0, 65.0]))
    assert r["verdict"] == "ONCE"
    assert r["spawn_times"] == [65.0]


def test_extracts_disagree_voids_the_read():
    r = _grade(_state(200.0, [65.0, 95.0], anchors=[65.0]))
    assert r["verdict"] == "EXTRACTS_DISAGREE"


def test_no_event_only_after_the_first_wave_is_due():
    assert _grade(_state(g245.FIRST_WAVE_BY_S, []))["verdict"] == "NO_EVENT"
    assert _grade(_state(g245.FIRST_WAVE_BY_S - 1, []))["verdict"] == "TOO_EARLY"


def test_missing_extract_keys_are_not_read_as_no_event():
    r = _grade({"liveclient": {"game_time_s": 200.0}})
    assert r["verdict"] == "FIELDS_MISSING"


def test_newest_snapshot_decides_in_any_order_and_cumulative_is_reported():
    early = _state(70.0, [65.0])
    late = _state(160.0, [65.0, 95.0, 125.0, 155.0])
    r = _grade(late, early)
    assert r["verdict"] == "REPEATS" and r["game_time_s"] == 160.0
    assert r["cumulative"] is True
    reset = _grade(_state(70.0, [65.0]), _state(160.0, [155.0]))
    assert reset["cumulative"] is False


def test_timing_schedule_is_production_wave_timing_walked_forward():
    spawns = [65.0]
    cannons = g245.timing_cannons(spawns, until_s=1700.0)
    assert cannons[:3] == [125.0, 215.0, 305.0]
    events = [{"spawn_at_s": 65.0, "event_id": None}]
    for spawn in cannons:
        r = _wave_timing.wave_timing(events, spawn - 1.0)
        assert r["next_spawn_s"] == spawn and r["next_is_cannon"] is True


def test_callouts_schedule_is_the_g239_tool_schedule():
    r = g245.grade_clocks(65.0, until_s=1800.0)
    assert r["callouts_cannons"] == [g239.clock(s) for s in g239.predicted_cannons(65.0, 1800.0)]


def test_the_two_models_agree_before_14_00_and_part_after_it_under_once():
    r = g245.grade_clocks(65.0, until_s=1800.0)
    pre = [c for c in r["callouts_cannons"] if g239.parse_clock(c) < 840.0]
    assert r["timing_cannons"][:len(pre)] == pre
    assert r["first_divergence"] == {"index": len(pre), "callouts": "14:30", "timing": "14:35"}


def test_observed_grading_names_which_clock_matched():
    both = g245.grade_clocks(65.0, observed=[125.0, 215.0])
    assert both["verdict"] == "BOTH_MATCH"
    callouts_only = g245.grade_clocks(65.0, observed=[125.0, 870.0])
    assert callouts_only["verdict"] == "CALLOUTS_ONLY"
    timing_only = g245.grade_clocks(65.0, observed=[125.0, 875.0], tolerance_s=2.0)
    assert timing_only["verdict"] == "TIMING_ONLY"
    assert g245.grade_clocks(65.0, observed=[100.0])["verdict"] == "NEITHER"
    assert g245.grade_clocks(65.0)["verdict"] == "SCHEDULE"


def test_source_still_states_both_answers_to_question_one():
    text = (ROOT / "dashboard" / "_liveclient.py").read_text(encoding="utf-8")
    assert "emits a single MinionsSpawning event at first-wave spawn" in text
    assert "emits it once per" in text
    assert 'out["minion_events"] = minion_events' in text
    assert 'out["minion_spawn_events"] = minion_spawn_events' in text
    g239_text = (ROOT / "tools" / "gated_g239_wave_clock.py").read_text(encoding="utf-8")
    assert '"ANCHOR_MULTI"' in g239_text


def test_wave_timing_still_has_no_production_caller():
    scanned = 0
    callers = []
    for sub in ("dashboard", "core", "coaches", "modes", "game_reader", "app", "web"):
        base = ROOT / sub
        if not base.is_dir():
            continue
        for path in base.rglob("*"):
            if path.suffix not in (".py", ".js", ".mjs") or not path.is_file():
                continue
            if path.name == "_wave_timing.py":
                continue
            scanned += 1
            if "_wave_timing" in path.read_text(encoding="utf-8", errors="replace"):
                callers.append(path.relative_to(ROOT).as_posix())
    assert scanned > 50
    assert callers == []


def test_cadence_table_the_row_grades_is_unchanged():
    assert _wave_timing._CANNON_CADENCE == ((0.0, 3), (840.0, 2), (1500.0, 1))


def test_cli_stream_exit_codes(tmp_path, capsys):
    once = tmp_path / "once.json"
    once.write_text(json.dumps(_state(200.0, [65.0])), encoding="utf-8")
    assert g245.main(["stream", str(once), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["verdict"] == "ONCE"
    early = tmp_path / "early.json"
    early.write_text(json.dumps(_state(80.0, [65.0])), encoding="utf-8")
    assert g245.main(["stream", str(early)]) == 3
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert g245.main(["stream", str(bad)]) == 2
    assert g245.main(["stream", str(tmp_path / "missing.json")]) == 2


def test_cli_clocks_exit_codes(capsys):
    assert g245.main(["clocks", "--anchor", "1:05"]) == 0
    assert g245.main(["clocks", "--anchor", "1:05", "--observed", "2:05,3:35"]) == 0
    assert g245.main(["clocks", "--anchor", "1:05", "--observed", "1:40"]) == 3
    assert g245.main(["clocks", "--anchor", "1:5"]) == 2
    capsys.readouterr()


# --- s144 true-audit (S144-T-2472..2478): junk input never raises and never
# reads as data, a partial build or a mixed series never grades as a pass, and
# a junk clock argument is REFUSED (exit 2) instead of read as a clock.

def _strict(text):
    def _no_constant(name):
        raise AssertionError(f"non-strict JSON constant {name}")
    return json.loads(text, parse_constant=_no_constant)


def test_int_past_float_range_is_no_reading_not_overflow(tmp_path, capsys):
    # S144-T-2472: float(10**400) raised OverflowError out of read_snapshot.
    big = 10 ** 400
    snap = g245.read_snapshot({"liveclient": {
        "game_time_s": big,
        "minion_spawn_events": [{"spawn_at_s": big}, {"spawn_at_s": 65}],
        "minion_events": [{"at_s": big}, {"at_s": 65}]}})
    assert snap["game_time_s"] is None
    assert snap["spawn_times"] == [65.0] and snap["anchor_times"] == [65.0]
    f = tmp_path / "big.json"
    body = ('{"liveclient": {"game_time_s": 200, "minion_spawn_events": '
            '[{"spawn_at_s": 65}, {"spawn_at_s": 1' + "0" * 400 + '}], '
            '"minion_events": [{"at_s": 65}]}}')
    f.write_text(body, encoding="utf-8")
    assert g245.main(["stream", str(f), "--json"]) == 0
    assert _strict(capsys.readouterr().out)["verdict"] == "ONCE"


def test_out_of_range_times_are_not_readings_and_json_stays_strict(tmp_path, capsys):
    # S144-T-2473: a negative or past-bound time was a spawn reading, and two
    # finite extremes made the median gap inf (a bare Infinity in --json).
    assert g245.MAX_CLOCK_S == 10 ** 6
    for junk in (-5.0, -1, g245.MAX_CLOCK_S + 1, float(g245.MAX_CLOCK_S) + 0.5,
                 -1e308, 1e308, float("nan"), float("inf"), True, "65", None):
        snap = g245.read_snapshot({"liveclient": {
            "game_time_s": junk,
            "minion_spawn_events": [{"spawn_at_s": junk}],
            "minion_events": [{"at_s": junk}]}})
        assert snap["game_time_s"] is None, junk
        assert snap["spawn_times"] == [] and snap["anchor_times"] == [], junk
    edge = g245.read_snapshot({"liveclient": {
        "game_time_s": g245.MAX_CLOCK_S,
        "minion_spawn_events": [{"spawn_at_s": 0}],
        "minion_events": [{"at_s": 0.0}]}})
    assert edge["game_time_s"] == float(g245.MAX_CLOCK_S)
    assert edge["spawn_times"] == [0.0]
    f = tmp_path / "extreme.json"
    f.write_text(json.dumps(_state(200.0, [-1e308, 1e308])), encoding="utf-8")
    assert g245.main(["stream", str(f), "--json"]) == 3
    r = _strict(capsys.readouterr().out)
    assert r["median_gap_s"] is None and r["verdict"] == "NO_EVENT"


def test_max_clock_mirrors_the_production_event_time_bound():
    import ast
    tree = ast.parse((ROOT / "dashboard" / "_liveclient.py").read_text(encoding="utf-8"))
    # The production literal is ``10 ** 6`` (a BinOp literal_eval refuses), so
    # the constant expression is evaluated with no builtins.
    vals = [eval(compile(ast.Expression(n.value), "_MAX_GAME_S", "eval"),
                 {"__builtins__": {}}) for n in tree.body
            if isinstance(n, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "_MAX_GAME_S" for t in n.targets)]
    assert vals == [g245.MAX_CLOCK_S]


def test_deeply_nested_snapshot_is_unreadable_not_a_traceback(tmp_path, capsys):
    # S144-T-2474: RecursionError escaped main's (OSError, ValueError) catch.
    f = tmp_path / "deep.json"
    f.write_text("[" * 100000 + "]" * 100000, encoding="utf-8")
    assert g245.main(["stream", str(f)]) == 2
    assert "unreadable" in capsys.readouterr().err


def test_bom_prefixed_snapshot_reads(tmp_path, capsys):
    # S144-T-2474: a UTF-8 BOM (PowerShell 5.1 Set-Content -Encoding UTF8)
    # made a valid snapshot "unreadable".
    f = tmp_path / "bom.json"
    f.write_bytes(b"\xef\xbb\xbf" + json.dumps(_state(200.0, [65.0])).encode("ascii"))
    assert g245.main(["stream", str(f), "--json"]) == 0
    assert _strict(capsys.readouterr().out)["verdict"] == "ONCE"


def test_one_extract_missing_is_fields_missing_not_disagree():
    # S144-T-2475: a build carrying only one extract graded EXTRACTS_DISAGREE
    # ("the times differ") when nothing was compared.
    only_anchor = {"liveclient": {"game_time_s": 200.0, "minion_events": [{"at_s": 65.0}]}}
    only_spawn = {"liveclient": {"game_time_s": 200.0,
                                 "minion_spawn_events": [{"spawn_at_s": 65.0}]}}
    for st in (only_anchor, only_spawn):
        r = _grade(st)
        assert r["verdict"] == "FIELDS_MISSING", st
    assert _grade(only_spawn)["fields_missing"] == ["minion_events"]
    assert _grade(only_anchor)["fields_missing"] == ["minion_spawn_events"]
    # An older snapshot from such a build also voids the series.
    assert _grade(only_anchor, _state(300.0, [65.0]))["verdict"] == "FIELDS_MISSING"
    # A real disagreement is still graded as one.
    assert _grade(_state(200.0, [65.0, 95.0], anchors=[65.0]))["verdict"] == "EXTRACTS_DISAGREE"


def test_non_cumulative_series_is_not_one_game(tmp_path):
    # S144-T-2476: an earlier snapshot's event missing from a later one means
    # the files are not one game's stream; it graded ONCE / REPEATS, exit 0.
    early = _state(70.0, [65.0])
    other = _state(400.0, [300.0])
    r = _grade(early, other)
    assert r["cumulative"] is False and r["verdict"] == "NOT_ONE_GAME"
    rep = _grade(_state(130.0, [65.0, 95.0, 125.0]), _state(400.0, [300.0, 330.0]))
    assert rep["verdict"] == "NOT_ONE_GAME"
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    a.write_text(json.dumps(early), encoding="utf-8")
    b.write_text(json.dumps(other), encoding="utf-8")
    assert g245.main(["stream", str(a), str(b)]) == 3
    # A cumulative series still grades.
    assert _grade(early, _state(160.0, [65.0, 95.0, 125.0, 155.0]))["verdict"] == "REPEATS"


def test_tolerance_must_be_finite_non_negative_and_below_half_a_wave():
    # S144-T-2477: tolerance inf matched every observation (BOTH_MATCH, exit 0)
    # and nan / negative matched none.
    import pytest
    for bad in (float("inf"), float("nan"), -1.0, g245.MAX_TOLERANCE_S, 1e9):
        with pytest.raises(ValueError, match="tolerance must be finite"):
            g245.grade_clocks(65.0, observed=[100.0], tolerance_s=bad)
    assert g245.grade_clocks(65.0, observed=[125.0], tolerance_s=0.0)["verdict"] == "BOTH_MATCH"
    for bad in ("inf", "nan", "-1", "10", "1e400"):
        assert g245.main(["clocks", "--anchor", "1:05", "--observed", "2:05",
                          "--tolerance-s", bad]) == 2, bad


def test_clock_arguments_are_ascii_bounded_and_ordered(capsys):
    # S144-T-2478: parse_clock read Arabic-Indic digits and "1_0" as clocks,
    # took any finite size, and an --until before the anchor printed an empty
    # schedule with exit 0.
    import pytest
    for bad in ("\u0661:\u0660\u0665", "1_0", "1e3", "1:5", "-1", "nan", "1:05,,1:35",
                "\u0661\u0660", "2000000", "99999999:00", "9" * 5000):
        assert g245.main(["clocks", "--anchor", bad]) == 2, ascii(bad)
        assert g245.main(["clocks", "--anchor", "1:05", "--observed", bad]) == 2, ascii(bad)
        assert g245.main(["clocks", "--anchor", "1:05", "--spawns", bad]) == 2, ascii(bad)
        assert g245.main(["clocks", "--anchor", "1:05", "--until", bad]) == 2, ascii(bad)
    assert g245.main(["clocks", "--anchor", " "]) == 2
    assert g245.main(["clocks", "--anchor", "1:05", "--until", " "]) == 2
    assert g245.main(["clocks", "--anchor", "1:05", "--until", "1:00"]) == 2
    assert g245.main(["clocks", "--anchor", "1:05", "--until", "1:05"]) == 2
    assert g245.main(["clocks", "--anchor", "65", "--until", "1800.5"]) == 0
    assert g245.main(["clocks", "--anchor", " 1:05 ", "--spawns", "1:05, 1:35"]) == 0
    capsys.readouterr()
    for kw in ({"anchor_s": float("nan")}, {"anchor_s": -1.0},
               {"anchor_s": 65.0, "until_s": 60.0},
               {"anchor_s": 65.0, "spawns": [65.0, float("inf")]},
               {"anchor_s": 65.0, "observed": [-3.0]},
               {"anchor_s": 65.0, "observed": [True]}):
        with pytest.raises(ValueError, match=r"must be (a number in|after the anchor)"):
            g245.grade_clocks(**kw)


def test_cli_builds_its_parser_under_optimize_oo():
    # S144-T-2479: ``__doc__`` is None under -OO, so main() raised
    # AttributeError before parsing any argument.
    import subprocess
    import sys
    tool = ROOT / "tools" / "gated_g245_spawn_stream.py"
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    for argv, rc in ((["--help"], 0), (["clocks", "--anchor", "1:05"], 0),
                     (["clocks", "--anchor", "1_0"], 2)):
        r = subprocess.run([sys.executable, "-OO", str(tool), *argv], cwd=str(ROOT),
                           capture_output=True, text=True, timeout=120,
                           creationflags=flags, check=False)
        assert r.returncode == rc, (argv, r.stderr[-400:])
