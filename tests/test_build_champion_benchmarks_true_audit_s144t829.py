"""True-audit of scripts/build_champion_benchmarks.py (s144 cycle 829).

Every test drives the real main() on a synthetic store under tmp_path, so the
repo's own data/ is never read or written. Ids are synthetic (RM-906).
"""
from __future__ import annotations

import importlib.util
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_SCRIPTS = _ROOT / "scripts"
_DDL = (
    "CREATE TABLE match_metrics (id INTEGER PRIMARY KEY AUTOINCREMENT, "
    "match_id TEXT NOT NULL, champion TEXT, mode TEXT, metric_key TEXT NOT NULL, "
    "metric_value TEXT NOT NULL, recorded_at_game_time_s INTEGER, "
    "milestone_tag TEXT, provenance TEXT)"
)


def _row(match, key, value, champ="Vayne", mode="sr", t=1800,
         tag="game_end", prov="source_truth"):
    return (match, champ, mode, key, value, t, tag, prov)


def _store(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute(_DDL)
    conn.executemany(
        "INSERT INTO match_metrics (match_id, champion, mode, metric_key, "
        "metric_value, recorded_at_game_time_s, milestone_tag, provenance) "
        "VALUES (?,?,?,?,?,?,?,?)", rows)
    conn.commit()
    conn.close()


class _Bench:
    def __init__(self, tmp_path, monkeypatch):
        spec = importlib.util.spec_from_file_location(
            "bcb_s144t829", _SCRIPTS / "build_champion_benchmarks.py")
        self.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.mod)
        self.db = tmp_path / "match_metrics.db"
        self.out = tmp_path / "ref" / "bench.json"
        self._mp = monkeypatch

    def run(self, *args):
        self._mp.setattr(self.mod, "METRICS_DB", self.db)
        self._mp.setattr(self.mod, "OUT", self.out)
        self._mp.setattr(sys, "argv", ["build_champion_benchmarks.py", *args])
        return self.mod.main()

    def build(self, rows):
        _store(self.db, rows)
        assert self.run() == 0
        return json.loads(self.out.read_text(encoding="utf-8"))["champions"]


@pytest.fixture
def bench(tmp_path, monkeypatch):
    return _Bench(tmp_path, monkeypatch)


def test_char_percentiles_average_and_weight(bench):
    champs = bench.build([
        _row("T_1", "cs_at_10", "60 CS"),
        _row("T_2", "cs_at_10", "80 CS", prov="inferred_wide"),
        _row("T_3", "cs_at_10", "70 CS"),
    ])
    assert champs == {"Vayne|sr": {"games": 3, "metrics": {"cs_at_10": {
        "p25": 65.0, "p50": 70.0, "p75": 75.0, "avg": 67.5, "n": 3,
        "weighted_n": 2.4}}}}


def test_char_header_counts_every_row(bench):
    bench.build([_row("T_1", "cs_at_10", "60 CS"), _row("T_1", "hp_pct", "5"),
                 _row("T_1", "kda_ratio", "2.00", prov="inferred_tight")])
    doc = json.loads(bench.out.read_text(encoding="utf-8"))
    assert doc["source_rows"] == 3
    assert doc["provenance_breakdown"] == {"source_truth": 2, "inferred_tight": 1}
    assert doc["provenance_weights"]["inferred_tight"] == 0.75
    assert doc["generated_at"].endswith("+00:00")


def test_red_documented_command_finds_core(tmp_path):
    """A script run by path puts its own folder on sys.path, not the repo root."""
    db, out = tmp_path / "m.db", tmp_path / "o.json"
    _store(db, [_row("T_1", "cs_at_10", "60 CS")])
    code = (
        "import sys, pathlib; root, scripts, db, out = sys.argv[1:5]\n"
        "sys.path[:] = [scripts] + [p for p in sys.path if p and "
        "pathlib.Path(p).resolve() != pathlib.Path(root)]\n"
        "import build_champion_benchmarks as b\n"
        "b.METRICS_DB, b.OUT = pathlib.Path(db), pathlib.Path(out)\n"
        "sys.argv = ['x']; sys.exit(b.main())\n")
    res = subprocess.run(
        [sys.executable, "-c", code, str(_ROOT), str(_SCRIPTS), str(db), str(out)],
        cwd=tmp_path, capture_output=True, text=True, timeout=120, check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert res.returncode == 0, res.stderr
    assert "Vayne|sr" in json.loads(out.read_text(encoding="utf-8"))["champions"]


def test_red_summary_rows_feed_damage_share_and_vision(bench):
    bench.db = bench.db.parent / "a#b %41" / "m.db"
    champs = bench.build([
        _row(f"T_{i}", key, val) for i, (dmg, vis) in enumerate(((20, 10), (30, 20), (40, 30)))
        for key, val in (("damage_share_summary", f"{dmg}% \xb7 26k to champs"),
                         ("vision_summary", f"{vis} score \xb7 9 placed / 1 cleared"))])
    metrics = champs["Vayne|sr"]["metrics"]
    assert [metrics["damage_share"][p] for p in ("p25", "p50", "p75")] == [25, 30, 35]
    assert [metrics["vision_score"][p] for p in ("p25", "p50", "p75")] == [15, 20, 25]
    assert "damage_share_summary" not in metrics


def test_a_direct_row_beats_the_summary_row(bench):
    champs = bench.build([_row("T_1", "damage_share_summary", "20% x"),
                          _row("T_1", "damage_share", "25%")])
    stat = champs["Vayne|sr"]["metrics"]["damage_share"]
    assert (stat["p50"], stat["n"]) == (25, 1)


def test_red_a_match_counts_once_per_metric(bench):
    """Live ticks repeat a metric; the game_end row wins, then the newest."""
    champs = bench.build([
        _row("T_1", "kill_participation_pct", "10%", tag="6min"),
        _row("T_1", "kill_participation_pct", "50%"),
        _row("T_1", "kill_participation_pct", "90%", tag=None),
        _row("T_2", "kill_participation_pct", "20%", tag=None),
        _row("T_2", "kill_participation_pct", "70%", tag="6min"),
    ])
    stat = champs["Vayne|sr"]["metrics"]["kill_participation_pct"]
    assert (stat["n"], stat["avg"]) == (2, 60)


def test_red_text_metric_counts_once_per_match(bench):
    champs = bench.build([
        _row("T_1", "game_sense_early", "Composed", tag=None),
        _row("T_1", "game_sense_early", "Hesitant", tag=None),
        _row("T_2", "game_sense_early", " Hesitant "),
        _row("T_3", "game_sense_early", "-"),
        _row("T_3", "cs_at_10", "60"),
    ])
    assert champs["Vayne|sr"]["text_freq"] == {"game_sense_early": {"Hesitant": 2}}
    assert champs["Vayne|sr"]["games"] == 3


def test_red_text_only_champion_is_kept(bench):
    champs = bench.build([_row("T_1", "tilt_meter", "calm")])
    assert champs == {"Vayne|sr": {"games": 1, "metrics": {},
                                   "text_freq": {"tilt_meter": {"calm": 1}}}}


def test_red_live_tick_snapshots_are_not_games(bench):
    """An arbitrary-moment reading is no benchmark and must not pass a games gate."""
    champs = bench.build([
        *[_row(f"sess_{i}", key, "400", tag="game_start") for i in range(6)
          for key in ("gold_current", "cs_current", "level_current")],
        _row("sess_a", "gold_current", "400", champ="Ashe", mode="aram", tag=None),
        _row("T_1", "cs_at_10", "60"),
    ])
    assert list(champs) == ["Vayne|sr"]
    assert champs["Vayne|sr"]["games"] == 1
    assert list(champs["Vayne|sr"]["metrics"]) == ["cs_at_10"]


@pytest.mark.parametrize(("length", "games"), [(299, 1), (300, 2), (None, 2)])
def test_red_remake_is_not_a_game(bench, length, games):
    champs = bench.build([
        _row("T_1", "kill_participation_pct", "0%", t=length),
        _row("T_1", "first_blood_time_s", "90", t=90, tag="first_blood"),
        _row("T_2", "kill_participation_pct", "60%"),
        _row("T_2", "first_blood_time_s", "90", t=90, tag="first_blood"),
    ])
    entry = champs["Vayne|sr"]
    assert entry["games"] == games
    assert entry["metrics"]["first_blood_time_s"]["n"] == games


def test_red_deathless_game_lives_the_whole_game(bench):
    """Match-V5 reports longestTimeSpentLiving 0 for a player who never died."""
    champs = bench.build([
        _row("T_1", "longest_alive_s", "0", t=1500),
        _row("T_2", "longest_alive_s", "700", t=1800),
        _row("T_3", "longest_alive_s", "0", t=None),
        _row("T_3", "cs_at_10", "50", t=None),
    ])
    stat = champs["Vayne|sr"]["metrics"]["longest_alive_s"]
    assert (stat["n"], stat["avg"]) == (2, 1100)


@pytest.mark.parametrize(("key", "bad"), [
    ("time_alive_pct", "-63%"), ("time_alive_pct", "101%"),
    ("kill_participation_pct", "140%"), ("damage_share", "-1%"),
    ("cs_at_10", "-5 CS"), ("cs_at_10", "9" * 400), ("cs_at_10", "none"),
    ("cs_at_10", b"\xff60"),
])
def test_red_impossible_value_is_no_sample(bench, key, bad):
    champs = bench.build([_row("T_1", key, bad), _row("T_2", key, "50"),
                          _row("T_3", key, "0")])
    assert champs["Vayne|sr"]["metrics"][key]["n"] == 2
    assert champs["Vayne|sr"]["games"] == 2


def test_cs_difference_may_be_negative(bench):
    champs = bench.build([_row("T_1", "csd_at_15_str", "-12 vs x")])
    assert champs["Vayne|sr"]["metrics"]["csd_at_15_str"]["p50"] == -12


def test_red_one_champion_under_one_name(bench):
    champs = bench.build([
        _row("T_1", "cs_at_10", "60", champ="Kaisa"),
        _row("T_2", "cs_at_10", "70", champ="Kai'Sa"),
        _row("T_3", "cs_at_10", "50", champ="FiddleSticks"),
        _row("T_4", "cs_at_10", "50", champ="Fiddlesticks"),
        _row("T_5", "cs_at_10", "50", champ="Wukong"),
    ])
    assert {k: v["games"] for k, v in champs.items()} == {
        "Kaisa|sr": 2, "Fiddlesticks|sr": 2, "MonkeyKing|sr": 1}


@pytest.mark.parametrize("stored", ["FiddleSticks", "Fiddlesticks"])
def test_red_reader_finds_the_row_under_the_match_v5_name(bench, monkeypatch, stored):
    """core.aftergame_summary looks up the raw Match-V5 championName."""
    from core import benchmarks
    bench.build([_row("T_1", "cs_at_10", "60", champ=stored)])
    monkeypatch.setattr(benchmarks, "BENCHMARKS_PATH", bench.out)
    monkeypatch.setattr(benchmarks, "_cache", benchmarks._Cache())
    for name in ("FiddleSticks", "Fiddlesticks"):
        assert benchmarks.games_for(name, "sr") == 1
        assert benchmarks.get(name, "sr", "cs_at_10")["p50"] == 60


def test_reader_still_reads_a_file_keyed_by_the_match_v5_name(tmp_path, monkeypatch):
    """The file built before this change holds "FiddleSticks|sr"."""
    from core import benchmarks
    old = tmp_path / "old.json"
    old.write_text('{"champions": {"FiddleSticks|sr": {"games": 4}}}', encoding="utf-8")
    monkeypatch.setattr(benchmarks, "BENCHMARKS_PATH", old)
    monkeypatch.setattr(benchmarks, "_cache", benchmarks._Cache())
    assert benchmarks.games_for("FiddleSticks", "sr") == 4


@pytest.mark.parametrize("champ", ["Unknown", "unknown", "", "  ", None, "A|B", b"x"])
def test_red_row_without_a_champion_is_skipped(bench, champ):
    champs = bench.build([_row("T_1", "cs_at_10", "60"),
                          _row("T_2", "cs_at_10", "60", champ=champ)])
    assert list(champs) == ["Vayne|sr"]


@pytest.mark.parametrize("mode", ["", None, "sr|x", b"x"])
def test_row_without_a_mode_is_skipped(bench, mode):
    champs = bench.build([_row("T_1", "cs_at_10", "60"),
                          _row("T_2", "cs_at_10", "60", mode=mode)])
    assert list(champs) == ["Vayne|sr"]


def test_unknown_provenance_weighs_least(bench):
    champs = bench.build([_row("T_1", "cs_at_10", "60", prov="odd")])
    assert champs["Vayne|sr"]["metrics"]["cs_at_10"]["weighted_n"] == 0.4


def test_one_early_row_does_not_make_a_remake(bench):
    champs = bench.build([_row("T_1", "cs_at_10", "60", t=90),
                          _row("T_1", "kill_participation_pct", "60%")])
    assert champs["Vayne|sr"]["games"] == 1


def test_red_champion_without_a_usable_value_has_no_row(bench):
    champs = bench.build([_row("T_1", "cs_at_10", "60"),
                          _row("T_2", "cs_at_10", "none", champ="Ashe"),
                          _row("T_2", "tilt_meter", "-", champ="Ashe")])
    assert list(champs) == ["Vayne|sr"]


def _keeps_old(bench, code, capsys):
    bench.out.parent.mkdir(parents=True, exist_ok=True)
    bench.out.write_text("OLD", encoding="utf-8")
    assert bench.run() == code
    assert bench.out.read_text(encoding="utf-8") == "OLD"
    said = "".join(capsys.readouterr())
    assert "ERROR" in said
    return said


def test_red_empty_store_never_replaces_good_benchmarks(bench, capsys):
    _store(bench.db, [])
    _keeps_old(bench, 2, capsys)


def test_red_store_without_the_table_is_refused(bench, capsys):
    sqlite3.connect(bench.db).close()
    _keeps_old(bench, 2, capsys)


def test_red_corrupt_store_is_refused(bench, capsys):
    bench.db.write_bytes(b"not a database" * 100)
    _keeps_old(bench, 2, capsys)


def test_missing_store_is_refused_and_not_created(bench, capsys):
    assert "retrofill_match_metrics.py" in _keeps_old(bench, 2, capsys)
    assert not bench.db.exists()


def test_red_failed_write_is_exit_1(bench, capsys):
    _store(bench.db, [_row("T_1", "cs_at_10", "60")])
    bench.out.parent.write_text("a file, not a directory", encoding="utf-8")
    assert bench.run() == 1
    assert "ERROR" in "".join(capsys.readouterr())


def test_red_db_and_out_arguments(bench, tmp_path):
    other = tmp_path / "other.db"
    _store(other, [_row("T_1", "cs_at_10", "60")])
    assert bench.run("--db", str(other), "--out", str(tmp_path / "x.json")) == 0
    assert (tmp_path / "x.json").exists()
    assert not bench.out.exists()


def test_red_unknown_argument_does_not_build(bench):
    _store(bench.db, [_row("T_1", "cs_at_10", "60")])
    with pytest.raises(SystemExit) as exc:
        bench.run("--hlep")
    assert exc.value.code == 2
    assert not bench.out.exists()


def test_red_store_stays_unlocked_after_a_failed_read(bench, capsys):
    """The connection is closed on the error path too (Windows can delete it)."""
    bench.db.write_bytes(b"not a database" * 100)
    assert bench.run() == 2
    bench.db.unlink()
    assert not bench.db.exists()
