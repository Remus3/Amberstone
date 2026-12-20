"""Item 269 L5 - pickban-DB counter-quality validation harness unit tests.

Hermetic: synthetic targets dict + an in-memory sqlite, no live DB, no network.
Covers the claim resolver, both ground-truth scorers, the Wilson math, the gate
verdict, and fail-soft loading.
"""
from __future__ import annotations

import json
import sqlite3
import sys
import unittest
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import tools.replay_pickban_validate as pv  # noqa: E402


def _targets():
    # Garen counters {Vex}; Garen good_against {Aatrox}. Symmetric agree case:
    # Teemo counters {Garen} AND Garen good_against omits Teemo -> single vote A.
    return {
        "Garen": {"counters": {"Vex"}, "good_against": {"Aatrox", "Teemo"}},
        "Vex": {"counters": set(), "good_against": {"Garen"}},
        "Aatrox": {"counters": {"Garen"}, "good_against": set()},
        # Conflict: Yone.counters has Zed (Zed favored=A-vs... ) AND
        # Zed.counters has Yone -> votes {A from Yone side? } craft an actual conflict.
        "Yone": {"counters": {"Zed"}, "good_against": set()},
        "Zed": {"counters": {"Yone"}, "good_against": set()},
    }


class DbClaimTests(unittest.TestCase):
    def setUp(self):
        self.t = _targets()

    def test_b_in_a_counters_favors_b(self):
        # Vex in Garen.counters -> B(=Vex) favored when A=Garen, B=Vex.
        self.assertEqual(pv.db_claim(self.t, "Garen", "Vex"), "B")

    def test_b_in_a_good_against_favors_a(self):
        # Aatrox in Garen.good_against -> A(=Garen) favored.
        self.assertEqual(pv.db_claim(self.t, "Garen", "Aatrox"), "A")

    def test_symmetric_agree_collapses(self):
        # Garen.good_against has Aatrox (A favored) AND Aatrox.counters has Garen
        # (A favored) -> single vote "A".
        self.assertEqual(pv.db_claim(self.t, "Garen", "Aatrox"), "A")

    def test_conflict_excluded(self):
        # Yone.counters{Zed} -> B favored; Zed.counters{Yone} -> A favored ->
        # two distinct votes -> None.
        self.assertIsNone(pv.db_claim(self.t, "Yone", "Zed"))

    def test_no_claim_returns_none(self):
        self.assertIsNone(pv.db_claim(self.t, "Garen", "Lux"))


class ScoreGoldTests(unittest.TestCase):
    def _pair(self, ga, gb):
        return pv.LanePair(match_id="m", lane="TOP", champ_a="A", champ_b="B", gold_a=ga, gold_b=gb)

    def test_no_claim(self):
        self.assertEqual(pv.score_gold(self._pair(100, 50), None), ("no_claim", False))

    def test_gold_tie(self):
        self.assertEqual(pv.score_gold(self._pair(100, 100), "A"), ("tie", False))

    def test_decisive_agree(self):
        self.assertEqual(pv.score_gold(self._pair(200, 100), "A"), ("decisive", True))

    def test_decisive_disagree(self):
        self.assertEqual(pv.score_gold(self._pair(100, 200), "A"), ("decisive", False))


class ScoreTradeTests(unittest.TestCase):
    def _pair(self):
        return pv.LanePair(match_id="m", lane="MID", champ_a="A", champ_b="B")

    def test_no_claim(self):
        self.assertEqual(pv.score_trade(self._pair(), None, 1, 0), ("no_claim", False))

    def test_no_duel(self):
        self.assertEqual(pv.score_trade(self._pair(), "A", 0, 0), ("no_duel", False))

    def test_kill_tie(self):
        self.assertEqual(pv.score_trade(self._pair(), "A", 2, 2), ("tie", False))

    def test_decisive(self):
        self.assertEqual(pv.score_trade(self._pair(), "A", 3, 1), ("decisive", True))
        self.assertEqual(pv.score_trade(self._pair(), "B", 3, 1), ("decisive", False))


class WilsonTests(unittest.TestCase):
    def test_zero_n(self):
        self.assertEqual(pv.wilson_interval(0, 0), (None, None))

    def test_half_brackets_point_five(self):
        lo, hi = pv.wilson_interval(50, 100)
        self.assertLess(lo, 0.5)
        self.assertGreater(hi, 0.5)

    def test_strong_signal_lower_bound_above_half(self):
        lo, _hi = pv.wilson_interval(900, 1000)
        self.assertGreater(lo, 0.5)


class VerdictTests(unittest.TestCase):
    def test_insufficient_when_no_decisive(self):
        self.assertEqual(pv._verdict({"gold": {"n_decisive": 0}}), "insufficient_data")

    def test_signal_when_gate_clears(self):
        self.assertEqual(
            pv._verdict({"gold": {"n_decisive": 1000, "gate_clears_coinflip": True}}),
            "signal",
        )

    def test_no_signal_when_coinflip(self):
        self.assertEqual(
            pv._verdict({"gold": {"n_decisive": 1000, "gate_clears_coinflip": False}}),
            "no_signal",
        )


class LoadTargetsTests(unittest.TestCase):
    def test_missing_path_fail_soft(self):
        self.assertEqual(pv.load_targets(Path("/no/such/file.json")), {})


class EndToEndInMemoryTests(unittest.TestCase):
    def _db(self):
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE matches(match_id TEXT, game_mode TEXT, has_timeline INT, game_creation_ts INT)")
        conn.execute("CREATE TABLE participants(match_id TEXT, participant_id INT, team_id INT, champion_name TEXT, team_position TEXT)")
        conn.execute("CREATE TABLE timeline_frames(match_id TEXT, participant_id INT, timestamp_ms INT, total_gold INT)")
        conn.execute("CREATE TABLE timeline_events(match_id TEXT, event_type TEXT, killer_id INT, victim_id INT, assisting_ids_json TEXT)")
        conn.execute("INSERT INTO matches VALUES('m1','CLASSIC',1,1)")
        # TOP lane: Garen (team100,pid1) vs Aatrox (team200,pid6). DB: Garen
        # good_against Aatrox -> claim A. Gold: Garen higher -> agree.
        conn.execute("INSERT INTO participants VALUES('m1',1,100,'Garen','TOP')")
        conn.execute("INSERT INTO participants VALUES('m1',6,200,'Aatrox','TOP')")
        conn.execute("INSERT INTO timeline_frames VALUES('m1',1,600000,5000)")
        conn.execute("INSERT INTO timeline_frames VALUES('m1',6,600000,3000)")
        conn.commit()
        return conn

    def test_full_pipeline_scores_a_decisive_agree(self):
        conn = self._db()
        try:
            pairs = pv.extract_lane_pairs(conn, "m1", 10)
            self.assertEqual(len(pairs), 1)
            p = pairs[0]
            self.assertEqual((p.champ_a, p.champ_b), ("Garen", "Aatrox"))
            claim = pv.db_claim(_targets(), p.champ_a, p.champ_b)
            self.assertEqual(claim, "A")
            self.assertEqual(pv.score_gold(p, claim), ("decisive", True))
        finally:
            conn.close()


# ------------------------------------- S144-R-134: only real, long enough SR lanes
_MIN = 60_000


def _corpus(path, matches):
    """Write a synthetic replay database, one TOP lane per match.

    matches: (match_id, queue_id, patch, frame_minutes, champ_a, champ_b). Side A
    leads on gold in every frame and solo-kills side B once.
    """
    conn = sqlite3.connect(str(path))
    conn.execute("CREATE TABLE matches(match_id TEXT, queue_id INT, game_mode TEXT, "
                 "has_timeline INT, game_creation_ts INT, patch TEXT)")
    conn.execute("CREATE TABLE participants(match_id TEXT, participant_id INT, team_id INT, "
                 "champion_name TEXT, team_position TEXT)")
    conn.execute("CREATE TABLE timeline_frames(match_id TEXT, participant_id INT, "
                 "timestamp_ms INT, total_gold INT)")
    conn.execute("CREATE TABLE timeline_events(match_id TEXT, event_type TEXT, killer_id INT, "
                 "victim_id INT, assisting_ids_json TEXT)")
    for i, (mid, queue, patch, minutes, champ_a, champ_b) in enumerate(matches):
        conn.execute("INSERT INTO matches VALUES(?,?,'CLASSIC',1,?,?)", (mid, queue, 1000 - i, patch))
        conn.execute("INSERT INTO participants VALUES(?,1,100,?,'TOP')", (mid, champ_a))
        conn.execute("INSERT INTO participants VALUES(?,6,200,?,'TOP')", (mid, champ_b))
        conn.execute("INSERT INTO timeline_events VALUES(?,'CHAMPION_KILL',1,6,'[]')", (mid,))
        for minute in minutes:
            ts = int(minute * _MIN)
            conn.execute("INSERT INTO timeline_frames VALUES(?,1,?,?)", (mid, ts, 900))
            conn.execute("INSERT INTO timeline_frames VALUES(?,6,?,?)", (mid, ts, 500))
    conn.commit()
    conn.close()
    return path


def _run(path, targets=None, **kwargs):
    return pv.run_validation(path, targets or _targets(), 0, 10, "both", **kwargs)


def _decisive(report):
    return tuple(report["buckets"][k]["n_decisive"] for k in ("gold", "trade"))


def test_a_match_that_ended_early_is_not_scored(tmp_path):
    # m0 is a remake; m10 reaches the gold minute.
    db = _corpus(tmp_path / "t.db", [
        ("m0", 420, "16.1", (0, 1), "Garen", "Aatrox"),
        ("m10", 420, "16.1", (0, 10), "Garen", "Aatrox"),
    ])
    report = _run(db)
    assert _decisive(report) == (1, 1)
    assert report["matches_used"] == 1
    assert report["matches_skipped"] == 1
    assert report["matches_skipped_short"] == 1
    assert report["pairs_total"] == 1


def test_a_frame_within_a_minute_of_the_gold_minute_still_scores(tmp_path):
    db = _corpus(tmp_path / "t.db", [
        ("m9", 420, "16.1", (9,), "Garen", "Aatrox"),
        ("m11", 420, "16.1", (11,), "Garen", "Aatrox"),
        ("m8", 420, "16.1", (8.99,), "Garen", "Aatrox"),
        ("m12", 420, "16.1", (11.01,), "Garen", "Aatrox"),
    ])
    report = _run(db)
    assert report["matches_used"] == 2
    assert report["matches_skipped_short"] == 2


def test_a_lane_less_match_is_skipped_but_not_called_short(tmp_path):
    db = _corpus(tmp_path / "t.db", [("m1", 420, "16.1", (10,), "Garen", "")])
    report = _run(db)
    assert (report["matches_skipped"], report["matches_skipped_short"]) == (1, 0)


def test_only_pvp_rift_queues_are_selected_unless_asked(tmp_path):
    queues = (400, 420, 430, 440, 490, 700, 830, 870, 3140)
    db = _corpus(tmp_path / "t.db", [(f"q{q}", q, "16.1", (10,), "Garen", "Aatrox") for q in queues])
    conn = sqlite3.connect(str(db))
    assert pv.select_sr_match_ids(conn, 0) == ["q400", "q420", "q430", "q440", "q490", "q700"]
    assert pv.select_sr_match_ids(conn, 2) == ["q400", "q420"]
    conn.close()
    assert _run(db)["queues"] == [400, 420, 430, 440, 490, 700]
    bots = _run(db, queues=(830,))
    assert (bots["queues"], bots["matches_used"]) == ([830], 1)


def test_a_match_v5_spelling_finds_its_claim(tmp_path):
    targets = {"Fiddlesticks": {"counters": set(), "good_against": {"Aatrox"}},
               "Vex": {"counters": {"Fiddlesticks"}, "good_against": set()}}
    db = _corpus(tmp_path / "t.db", [
        ("m1", 420, "16.1", (10,), "FiddleSticks", "Aatrox"),
        ("m2", 420, "16.1", (10,), "Vex", "FiddleSticks"),
        ("m3", 420, "16.1", (10,), "Notachamp", "Aatrox"),  # an unknown name claims nothing
    ])
    report = _run(db, targets)
    assert _decisive(report) == (2, 2)
    assert report["buckets"]["gold"]["excluded"]["no_claim"] == 1


def test_the_report_says_which_patches_it_scored(tmp_path):
    db = _corpus(tmp_path / "t.db", [
        ("m1", 420, "16.9", (10,), "Garen", "Aatrox"),
        ("m2", 420, "16.10", (10,), "Garen", "Aatrox"),
        ("m3", 420, "9.24", (10,), "Garen", "Aatrox"),
        ("m4", 420, "16.10", (10,), "Garen", "Aatrox"),
        ("m5", 420, None, (10,), "Garen", "Aatrox"),
        ("short", 420, "16.14", (1,), "Garen", "Aatrox"),  # not scored, so not in the span
    ])
    span = _run(db)["patch_span"]
    assert (span["min"], span["max"]) == ("9.24", "16.10")
    assert span["matches"] == {"9.24": 1, "16.9": 1, "16.10": 2, "unknown": 1}
    assert list(span["matches"]) == ["9.24", "16.9", "16.10", "unknown"]


def test_the_span_is_empty_when_nothing_was_scored(tmp_path):
    span = _run(_corpus(tmp_path / "t.db", []))["patch_span"]
    assert span == {"min": None, "max": None, "matches": {}}


def test_the_queues_option_reaches_the_report(tmp_path, capsys):
    db = _corpus(tmp_path / "t.db", [
        ("m1", 420, "16.1", (10,), "Garen", "Aatrox"),
        ("m2", 830, "16.1", (10,), "Garen", "Aatrox"),
        ("m3", 830, "16.1", (1,), "Garen", "Aatrox"),
    ])
    targets = tmp_path / "targets.json"
    targets.write_text(json.dumps({"targets": {"Garen": {"good_against": [{"champion": "Aatrox"}]}}}),
                       encoding="utf-8")
    out = tmp_path / "out.json"
    argv = ["--db", str(db), "--targets", str(targets), "--out", str(out)]
    assert pv.main(argv) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["matches_used"] == 1
    assert pv.main([*argv, "--queues", "420, 830"]) == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert (report["queues"], report["matches_used"], report["matches_skipped_short"]) == ([420, 830], 2, 1)
    assert "short=1" in capsys.readouterr().out
    for bad in ("", "420,ranked"):
        with pytest.raises(SystemExit):
            pv.main([*argv, "--queues", bad])


class AsciiHygieneTests(unittest.TestCase):
    def test_tool_is_ascii(self):
        raw = Path(pv.__file__).read_bytes()
        self.assertEqual(raw.decode("ascii", "strict"), raw.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
