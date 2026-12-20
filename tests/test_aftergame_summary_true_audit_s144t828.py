"""Regression tests for core/aftergame_summary.py (true-audit cycle 828).

Every database here is built in tmp_path with synthetic ids; the metric value
shapes are the ones scripts/retrofill_match_metrics.py writes.
"""
from __future__ import annotations

import ast
import json
import re
import sqlite3
from pathlib import Path

import pytest

from core import aftergame_summary as ag
from core import benchmarks

MID = "TEST_1"
DOT = " \u00b7 "


@pytest.fixture
def store(tmp_path, monkeypatch, request):
    """Return a builder for the two databases (indirect param: their directory name)."""
    base = tmp_path / getattr(request, "param", "db")
    base.mkdir()
    monkeypatch.setattr(ag, "METRICS_DB", base / "match_metrics.db")
    monkeypatch.setattr(ag, "REWIND_DB", base / "rewind_history.db")
    monkeypatch.setattr(benchmarks, "BENCHMARKS_PATH", base / "bench.json")
    monkeypatch.setattr(benchmarks, "_cache", benchmarks._Cache())

    def build(metrics=(), *, queue=420, duration=1800, win=1, kda=(5, 4, 6), champ="Vayne", bench=None):
        conn = sqlite3.connect(ag.REWIND_DB)
        conn.execute("CREATE TABLE matches (match_id TEXT, tracked_champion_name TEXT, queue_id INTEGER, "
                     "game_duration_s INTEGER, tracked_win INTEGER, tracked_kills INTEGER, "
                     "tracked_deaths INTEGER, tracked_assists INTEGER)")
        conn.execute("INSERT INTO matches VALUES (?,?,?,?,?,?,?,?)", (MID, champ, queue, duration, win, *kda))
        conn.commit()
        conn.close()
        conn = sqlite3.connect(ag.METRICS_DB)
        conn.execute("CREATE TABLE match_metrics (id INTEGER PRIMARY KEY, match_id TEXT, metric_key TEXT, "
                     "metric_value TEXT, milestone_tag TEXT)")
        for row in metrics:
            key, value, tag = (*row, "game_end")[:3]
            conn.execute("INSERT INTO match_metrics (match_id, metric_key, metric_value, milestone_tag) "
                         "VALUES (?,?,?,?)", (MID, key, value, tag))
        conn.commit()
        conn.close()
        if bench is not None:
            benchmarks.BENCHMARKS_PATH.write_text(json.dumps({"champions": bench}), encoding="utf-8")
        return base

    return build


def _stats(p25, p50, p75):
    return {"p25": p25, "p50": p50, "p75": p75}


@pytest.mark.parametrize("store", ["a#b %41"], indirect=True)
def test_path_with_hash_and_percent_reads_the_real_files(store):
    base = store([("cs_at_10", "80 CS")])
    before = sorted(p.name for p in base.parent.iterdir())
    out = ag.build_summary(MID)
    assert out["champion"] == "Vayne"
    assert any(g.startswith("CS@10 80") for g in out["what_went_good"])
    assert sorted(p.name for p in base.parent.iterdir()) == before


def test_stored_damage_and_vision_summaries_are_read(store):
    store([("damage_share_summary", f"36%{DOT}26k to champs"),
           ("vision_summary", f"8 score{DOT}2 placed / 0 cleared")])
    out = ag.build_summary(MID)
    assert any(g.startswith("Damage share 36%") for g in out["what_went_good"])
    assert any(b.startswith("Vision score 8") for b in out["what_went_bad"])
    assert out["game_sense_mid"] == "Dominant"
    assert "vision" in out["key_points_review"].lower()


def test_a_direct_key_wins_over_its_summary(store):
    store([("damage_share_summary", "36%"), ("damage_share", "10%")])
    out = ag.build_summary(MID)
    assert not out["what_went_good"]
    assert out["what_went_bad"] == ["Damage share 10% (below threshold)"]


@pytest.mark.parametrize(("queue", "mode"), [(420, "sr_ranked"), (440, "sr_flex"), (400, "sr"), (450, "aram"),
                                        (2400, "aram"), (1700, "arena"), (None, ""), (99999, "")])
def test_mode_follows_the_queue(store, queue, mode):
    store(queue=queue)
    assert ag._match_meta(MID)["mode"] == mode


@pytest.mark.parametrize("queue", [450, 1700, None])
def test_cs_is_not_judged_off_summoners_rift(store, queue):
    # Vayne has an "sr" benchmark row an ARAM must not be ranked against.
    bench = {"Vayne|sr": {"games": 9, "metrics": {"cs_at_10": _stats(60, 70, 80)}}}
    store([("cs_at_10", "30 CS"), ("cs_at_15", "50 CS")], queue=queue, bench=bench)
    out = ag.build_summary(MID)
    assert out["what_went_bad"] == []
    assert out["game_sense_early"] == "Steady"
    assert "CS" not in out["key_points_review"]


def test_cs_is_still_judged_on_summoners_rift(store):
    store([("cs_at_10", "30 CS"), ("cs_at_15", "50 CS")], queue=400)
    out = ag.build_summary(MID)
    assert out["game_sense_early"] == "Hesitant"
    assert [b.split()[0] for b in out["what_went_bad"]] == ["CS@10", "CS@15"]
    # Two CS bullets are one action item, not the same sentence twice.
    assert out["key_points_review"].count("CS at each 5-minute") == 1


def test_benchmarked_metric_uses_the_players_own_quartiles(store):
    bench = {"Vayne|sr_ranked": {"games": 5, "metrics": {"cs_at_10": _stats(20, 30, 40)}}}
    store([("cs_at_10", "45 CS")], bench=bench)
    assert ag.build_summary(MID)["what_went_good"] == ["CS@10 45 (above your 40 p75)"]


def test_metric_missing_from_the_benchmarks_falls_back_to_the_threshold(store):
    bench = {"Vayne|sr_ranked": {"games": 50, "metrics": {"cs_at_10": _stats(20, 30, 40)}}}
    store([("vision_summary", "40 score"), ("cs_at_10", "35 CS")], bench=bench)
    out = ag.build_summary(MID)
    assert out["what_went_good"] == ["Vision score 40 (strong)"]
    assert out["what_went_bad"] == []  # 35 is mid-pack for this player, not a hard-threshold miss


def test_too_few_games_is_not_a_benchmark(store):
    bench = {"Vayne|sr_ranked": {"games": 4, "metrics": {"cs_at_10": _stats(20, 30, 40)}}}
    store([("cs_at_10", "45 CS")], bench=bench)
    out = ag.build_summary(MID)
    assert out["what_went_good"] == []
    assert out["what_went_bad"] == ["CS@10 45 (below threshold)"]


def test_impossible_and_unreadable_values_are_skipped(store):
    store([("time_alive_pct", "-1%"), ("cs_at_10", "9" * 5000), ("kill_participation_pct", b"\xff"),
           ("damage_share", "n/a")])
    out = ag.build_summary(MID)
    assert out["what_went_good"] == [] and out["what_went_bad"] == []


def test_zero_is_never_a_positive(store):
    bench = {"Vayne|sr_ranked": {"games": 9, "metrics": {"cs_at_10": _stats(0, 0, 0)}}}
    store([("cs_at_10", "0 CS")], bench=bench)
    assert ag.build_summary(MID)["what_went_good"] == []


def test_deaths_bullet_survives_the_cap(store):
    store([("kill_participation_pct", "10%"), ("damage_share", "5%"), ("cs_at_10", "10"), ("cs_at_15", "20"),
           ("vision_score", "1"), ("time_alive_pct", "50%")], kda=(0, 12, 1), win=0)
    bads = ag.build_summary(MID)["what_went_bad"]
    assert len(bads) == 5
    assert bads[-1].startswith("Died 12 times")


def test_game_end_row_wins_then_the_newest(store):
    store([("vision_score", "40", "game_end"), ("vision_score", "2", "15min_mark"),
           ("cs_at_10", "30", "10min_mark"), ("cs_at_10", "90", "10min_mark")])
    assert ag._metric_values_for_match(MID) == {"vision_score": "40", "cs_at_10": "90"}


def test_null_stats_do_not_raise(store):
    store(win=None, kda=(None, None, None), duration=None, champ=None)
    out = ag.build_summary(MID)
    assert out["kda"] == "-"
    assert "DEFEAT" not in out["action"] and "VICTORY" not in out["action"]
    assert "loss" not in out["advice_headline"].lower() and "win" not in out["advice_headline"].lower()


@pytest.mark.parametrize(("win", "outcome", "tail", "good"), [
    (1, None, "VICTORY", True), (0, None, "DEFEAT", False),
    (1, "win", "VICTORY", True), (0, "loss", "DEFEAT", False),
    (1, "DEFEAT", "VICTORY", True),      # the recorded result wins over a contradicting caller
    (None, "win", "VICTORY", True), (None, "Defeat", "DEFEAT", False),
    (None, None, "RESULT UNKNOWN", False), (0, "REMAKE", "REMAKE", False),
])
def test_action_marker_and_label_agree(store, win, outcome, tail, good):
    store(win=win)
    action = ag.build_summary(MID, outcome=outcome)["action"]
    assert action == ("\u2713 " if good else "\u26a0 ") + tail


@pytest.mark.parametrize(("duration", "word"), [(None, "Steady"), (899, "Chaotic"), (900, "Steady")])
def test_early_deaths_need_a_known_short_game(store, duration, word):
    store(duration=duration, kda=(1, 3, 1))
    assert ag.build_summary(MID)["game_sense_early"] == word


def test_caller_outcome_fills_an_unrecorded_result_everywhere(store):
    store(win=None, kda=(5, 1, 6))
    assert ag.build_summary(MID, outcome="win")["advice_headline"] == "Clean win - preserve the streak"


def test_late_phase_makes_no_claim_about_an_unknown_result(store):
    store(win=None)
    assert ag.build_summary(MID)["game_sense_late_blurb"] == "No recorded result for this match."


@pytest.mark.parametrize(("duration", "remake"), [(66, True), (299, True), (300, False), (None, False)])
def test_a_remake_is_not_reviewed(store, duration, remake):
    store([("kill_participation_pct", "0%"), ("time_alive_pct", "99%")], duration=duration, win=0)
    out = ag.build_summary(MID)
    assert ("remake" in out["advice_headline"].lower()) is remake
    assert (out["what_went_good"] == [] and out["what_went_bad"] == []) is remake
    if remake:
        assert {out[f"game_sense_{p}"] for p in ("early", "mid", "late")} == {"Steady"}
        assert "baseline" not in out["key_points_review"]


def test_no_metrics_is_not_reported_as_at_baseline(store):
    store()
    out = ag.build_summary(MID)
    assert out["key_points_review"] == "No metrics recorded for this match"
    assert out["game_sense_early_blurb"] == "No early-game data for this match."
    assert out["game_sense_mid_blurb"] == "No fight data for this match."


def test_average_metrics_still_report_baseline(store):
    store([("kill_participation_pct", "50%"), ("cs_at_10", "60")])
    out = ag.build_summary(MID)
    assert out["key_points_review"].startswith("Continue current approach")
    assert out["game_sense_early_blurb"].startswith("No early standout")
    assert out["game_sense_mid_blurb"].startswith("Arrived at most fights")


def test_database_error_is_logged_not_raised(store, caplog):
    store()
    ag.METRICS_DB.write_bytes(b"not a database" * 100)
    assert ag.build_summary(MID)["champion"] == "Vayne"
    ag.REWIND_DB.write_bytes(b"not a database" * 100)
    assert ag.build_summary(MID) == {}
    text = caplog.text
    assert "match_metrics" in text and "rewind_history" in text


def test_missing_database_and_unknown_match_are_empty(store, caplog):
    assert ag.build_summary(MID) == {}
    assert not caplog.records  # a store that was never built is normal, not a fault
    store()
    assert ag.build_summary("TEST_2") == {}


@pytest.mark.parametrize("raw", [b"[1, 2]", b"null", b"\xff\xfe", b"{broken"])
def test_unusable_target_is_replaced(tmp_path, raw):
    target = tmp_path / "coaching_data.json"
    target.write_bytes(raw)
    assert ag.write_to_client_coaching_data({"kda": "1/2/3"}, target=target) is True
    assert json.loads(target.read_text(encoding="utf-8")) == {"kda": "1/2/3", "mode": "client"}


def test_merge_keeps_unrelated_keys(tmp_path):
    target = tmp_path / "coaching_data.json"
    target.write_text('{"mode": "sr", "other": 1}', encoding="utf-8")
    assert ag.write_to_client_coaching_data({"kda": "1/2/3"}, target=target) is True
    assert json.loads(target.read_text(encoding="utf-8")) == {"mode": "sr", "other": 1, "kda": "1/2/3"}


def test_cli_needs_a_match_id_and_prints_ascii(store, capsys):
    assert ag.main([]) == 2
    assert ag.main(["TEST_2"]) == 1
    store()
    assert ag.main([MID]) == 0
    printed = capsys.readouterr().out
    assert printed.isascii()  # a cp1252 console cannot encode the status marker
    assert json.loads(printed)["action"] == "\u2713 VICTORY"


def test_cli_reports_a_failed_write(store, monkeypatch):
    store()
    monkeypatch.setattr(ag, "write_to_client_coaching_data", lambda s: False)
    assert ag.main([MID, "--write"]) == 1
    monkeypatch.setattr(ag, "write_to_client_coaching_data", lambda s: True)
    assert ag.main([MID, "--write"]) == 0


def test_source_carries_no_real_match_id():
    assert not re.search(r"\b[A-Z]{2,4}\d?_\d{6,}", Path(ag.__file__).read_text(encoding="utf-8"))


def test_docstring_lists_the_words_each_phase_emits():
    """S144-T-1627: the per-phase word lists match the code."""
    fn = next(n for n in ast.walk(ast.parse(Path(ag.__file__).read_text(encoding="utf-8")))
              if isinstance(n, ast.FunctionDef) and n.name == "_pick_game_sense")
    emitted = {"early": set(), "mid": set(), "late": set()}
    for node in ast.walk(fn):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Tuple):
            name, word = node.targets[0].elts[0].id, node.value.elts[0]
            if name in emitted and isinstance(word, ast.Constant):
                emitted[name].add(word.value)
    doc = ast.get_docstring(fn)
    for phase, words in emitted.items():
        assert len(words) >= 4
        listed = re.search(rf"{phase.upper()}\s+- picks from \{{([^}}]*)\}}", doc).group(1)
        assert {w.strip() for w in listed.split(",")} == words, phase
