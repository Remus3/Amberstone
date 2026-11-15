"""True-audit s144 cycle 483 - scripts/champion_drift_alerts.py.

The weekly RC-health audit runs this script and records "0 (clean)" from its
exit code and "No drift detected" from its stdout. Measured before this cycle,
the script could NEVER report a drift on real data, so every clean report it
ever produced was a false clean:

  F1 it read the benchmark file as champions[<Champion>][sr_ranked][<metric>],
     but scripts/build_champion_benchmarks.py writes
     champions["<Champion>|<mode>"]["metrics"][<metric>] - every lookup missed;
     and two of its three metrics (cs_per_min, gold_per_min) exist in no
     benchmark row at all (the builder emits cs_at_10 / gold_at_10 snapshots).
  F2 it compared EVERY mode's rows (ARAM, Arena, TFT) with SR benchmarks.
  F3 it matched champions by exact string, so a Live Client display name
     ("Kai'Sa") never met its DDragon-id benchmark row ("Kaisa"), and the
     "Unknown" sentinel champion was treated as a real champion.
  F4 a missing / unreadable / wrongly shaped DB or benchmark file printed
     "No drift detected" and exited 0 (and overwrote drift_alerts.json with an
     empty list), indistinguishable from a real clean week.
  F5 a non-numeric DB cell (SQLite is dynamically typed) raised TypeError out
     of _median; a bool benchmark p50 divided as 1.
  F6 --days 0 / -1 / 10**9, --min-games 0 and a NaN --drop-pct were accepted
     (10**9 raised OverflowError; NaN silently disabled every alert).
  F7 the DB was opened read-write with sqlite3.connect(path), never read-only.
  F8 run as documented (`python scripts/champion_drift_alerts.py`), sys.path[0]
     is scripts/, so the lazy `from core.polled_json import ...` raised
     ImportError on EVERY run: the write was reduced to a stderr warning, exit
     0, and drift_alerts.json was never written (it does not exist on the live
     box).

Tests marked RED were red against the pre-fix file; CHAR tests characterize
behaviour that held before and must keep holding.
"""
from __future__ import annotations

import ast
import importlib
import json
import math
import re
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
_SCRIPTS = _ROOT / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))


@pytest.fixture
def drift():
    mod = importlib.import_module("champion_drift_alerts")
    return importlib.reload(mod)


def _ts(days_ago: float = 1.0) -> str:
    return (datetime.now() - timedelta(days=days_ago)).strftime("%Y-%m-%d %H:%M:%S")


def _make_db(path: Path, rows: list[dict]) -> Path:
    conn = sqlite3.connect(str(path))
    try:
        conn.execute(
            "CREATE TABLE matches (id INTEGER PRIMARY KEY, timestamp TEXT NOT NULL,"
            " mode TEXT NOT NULL, champion TEXT DEFAULT '', kills INTEGER DEFAULT 0,"
            " assists INTEGER DEFAULT 0, cs_per_min REAL DEFAULT 0,"
            " gold_per_min REAL DEFAULT 0, kp_pct REAL DEFAULT 0)"
        )
        for r in rows:
            conn.execute(
                "INSERT INTO matches (timestamp, mode, champion, kills, assists, kp_pct)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (r.get("timestamp", _ts()), r.get("mode", "SR"), r["champion"],
                 r.get("kills", 3), r.get("assists", 5), r["kp_pct"]),
            )
        conn.commit()
    finally:
        conn.close()
    return path


def _bench_doc(**rows: float) -> dict:
    """rows: "Vayne|sr_ranked"=60.0 -> a real-schema benchmark document."""
    champions = {}
    for key, p50 in rows.items():
        champions[key.replace("__", "|")] = {
            "games": 9,
            "metrics": {"kill_participation_pct": {"p25": p50 - 5, "p50": p50, "p75": p50 + 5}},
        }
    return {"champions": champions}


def _wire(drift, monkeypatch, rows, doc):
    monkeypatch.setattr(drift, "_recent_rows", lambda days, champ="": rows)
    monkeypatch.setattr(drift, "_bench", lambda: doc)


def _kp_rows(champ: str, values) -> list[dict]:
    return [{"champion": champ, "mode": "SR", "kills": 3, "assists": 5, "kp_pct": v}
            for v in values]


# ------------------------------------------------------------------- F1 schema
class TestRealBenchmarkSchema:
    def test_red_f1_real_schema_drift_is_reported(self, drift, monkeypatch):
        _wire(drift, monkeypatch, _kp_rows("Vayne", [40.0, 42.0, 44.0]),
              _bench_doc(Vayne__sr_ranked=60.0))
        alerts = drift.compute_drifts()
        assert len(alerts) == 1
        a = alerts[0]
        assert a["champion"] == "Vayne"
        assert a["metric"] == "kill_participation_pct"
        assert a["recent_p50"] == 42.0
        assert a["benchmark_p50"] == 60.0
        assert a["benchmark_mode"] == "sr_ranked"
        assert a["pct_below"] == 30.0
        assert a["samples"] == 3

    def test_red_f1_falls_back_to_sr_row(self, drift, monkeypatch):
        _wire(drift, monkeypatch, _kp_rows("Ashe", [50.0] * 3), _bench_doc(Ashe__sr=70.0))
        (a,) = drift.compute_drifts()
        assert a["benchmark_mode"] == "sr"
        assert a["benchmark_p50"] == 70.0

    def test_red_f1_sr_ranked_preferred_over_sr(self, drift, monkeypatch):
        _wire(drift, monkeypatch, _kp_rows("Ashe", [50.0] * 3),
              _bench_doc(Ashe__sr=90.0, Ashe__sr_ranked=70.0))
        (a,) = drift.compute_drifts()
        assert a["benchmark_mode"] == "sr_ranked"
        assert a["benchmark_p50"] == 70.0

    def test_char_no_alert_when_within_threshold(self, drift, monkeypatch):
        _wire(drift, monkeypatch, _kp_rows("Vayne", [57.0] * 3), _bench_doc(Vayne__sr_ranked=60.0))
        assert drift.compute_drifts() == []

    def test_red_f1_metric_pairs_exist_on_both_sides(self, drift):
        """Every compared pair names a real matches column and a metric the
        benchmark builder really emits - the defect class F1 was."""
        db_src = (_ROOT / "core" / "match_db.py").read_text(encoding="utf-8")
        m = re.search(r"CREATE TABLE IF NOT EXISTS matches \((.*?)\n\);", db_src, re.S)
        assert m, "matches DDL not found in core/match_db.py"
        columns = set(re.findall(r"^\s+([a-z_0-9]+)\s+[A-Z]", m.group(1), re.M))
        assert {"kp_pct", "timestamp", "mode", "champion"} <= columns

        builder = ast.parse((_SCRIPTS / "build_champion_benchmarks.py").read_text(encoding="utf-8"))
        emitted = None
        for node in builder.body:
            if isinstance(node, ast.Assign) and any(
                    isinstance(t, ast.Name) and t.id == "NUMERIC_METRICS" for t in node.targets):
                emitted = ast.literal_eval(node.value)
        assert emitted, "NUMERIC_METRICS not found in the benchmark builder"

        assert drift.METRICS, "no metric pairs at all would make every run a clean"
        for field, bm_key in drift.METRICS:
            assert field in columns, field
            assert bm_key in emitted, bm_key

    def test_red_f5_bool_p50_is_not_a_benchmark(self, drift, monkeypatch):
        doc = {"champions": {"Vayne|sr_ranked": {"metrics": {
            "kill_participation_pct": {"p50": True}}}}}
        _wire(drift, monkeypatch, _kp_rows("Vayne", [0.5] * 3), doc)
        report = drift.compute_report()
        assert report["alerts"] == []
        assert report["unbenchmarked"] == ["Vayne"]

    @pytest.mark.parametrize("p50", [0, -3.0, float("nan"), float("inf"), "60", None])
    def test_red_f5_unusable_p50_is_skipped(self, drift, monkeypatch, p50):
        doc = {"champions": {"Vayne|sr_ranked": {"metrics": {
            "kill_participation_pct": {"p50": p50}}}}}
        _wire(drift, monkeypatch, _kp_rows("Vayne", [10.0] * 3), doc)
        report = drift.compute_report()
        assert report["alerts"] == []
        assert report["unbenchmarked"] == ["Vayne"]

    @pytest.mark.parametrize("entry", [None, [], "x", {"metrics": None}, {"metrics": []},
                                       {"metrics": ["kill_participation_pct"]},
                                       {"metrics": "kill_participation_pct"},
                                       {"metrics": {"kill_participation_pct": 5}}])
    def test_red_f5_wrongly_shaped_row_costs_only_itself(self, drift, monkeypatch, entry):
        doc = {"champions": {"Vayne|sr_ranked": entry,
                             "Ashe|sr_ranked": {"metrics": {"kill_participation_pct": {"p50": 60.0}}}}}
        rows = _kp_rows("Vayne", [10.0] * 3) + _kp_rows("Ashe", [30.0] * 3)
        _wire(drift, monkeypatch, rows, doc)
        report = drift.compute_report()
        assert [a["champion"] for a in report["alerts"]] == ["Ashe"]
        assert report["unbenchmarked"] == ["Vayne"]


# ------------------------------------------------------------------- F2 mode
class TestModeFilter:
    def test_red_f2_only_sr_rows_are_read(self, drift, monkeypatch, tmp_path):
        db = _make_db(tmp_path / "m.db", [
            {"champion": "Vayne", "mode": "SR", "kp_pct": 50.0},
            {"champion": "Vayne", "mode": "ARAM", "kp_pct": 10.0},
            {"champion": "Vayne", "mode": "ARENA", "kp_pct": 0.0},
            {"champion": "", "mode": "TFT", "kp_pct": 0.0},
        ])
        monkeypatch.setattr(drift, "MATCH_DB", db)
        rows = drift._recent_rows(7)
        assert [r["mode"] for r in rows] == ["SR"]

    def test_char_window_excludes_old_rows(self, drift, monkeypatch, tmp_path):
        db = _make_db(tmp_path / "m.db", [
            {"champion": "Vayne", "kp_pct": 50.0, "timestamp": _ts(2)},
            {"champion": "Vayne", "kp_pct": 50.0, "timestamp": _ts(30)},
        ])
        monkeypatch.setattr(drift, "MATCH_DB", db)
        assert len(drift._recent_rows(7)) == 1

    def test_red_f7_db_opened_read_only(self, drift, monkeypatch, tmp_path):
        db = _make_db(tmp_path / "m.db", [{"champion": "Vayne", "kp_pct": 50.0}])
        monkeypatch.setattr(drift, "MATCH_DB", db)
        calls = []
        real = sqlite3.connect

        def spy(*a, **kw):
            calls.append((a, kw))
            return real(*a, **kw)

        monkeypatch.setattr(drift.sqlite3, "connect", spy)
        drift._recent_rows(7)
        assert len(calls) == 1
        (args, kw) = calls[0]
        assert kw.get("uri") is True
        assert str(args[0]).startswith("file:") and str(args[0]).endswith("?mode=ro")

    def test_red_f7_read_only_handle_refuses_writes(self, drift, monkeypatch, tmp_path):
        """The uri really is read-only: a write through the same string fails."""
        # A space and a '#' in the path: a hand-built "file:" string breaks on
        # both, so this also pins that the uri is percent-encoded.
        odd = tmp_path / "dir with space#x"
        odd.mkdir()
        db = _make_db(odd / "m.db", [{"champion": "Vayne", "kp_pct": 50.0}])
        monkeypatch.setattr(drift, "MATCH_DB", db)
        assert len(drift._recent_rows(7)) == 1
        conn = sqlite3.connect(drift._ro_uri(db), uri=True)
        try:
            with pytest.raises(sqlite3.OperationalError):
                conn.execute("DELETE FROM matches")
        finally:
            conn.close()


# ------------------------------------------------------------------- F3 names
class TestChampionNames:
    def test_red_f3_display_name_meets_ddragon_id(self, drift, monkeypatch):
        _wire(drift, monkeypatch, _kp_rows("Kai'Sa", [30.0] * 3), _bench_doc(Kaisa__sr=60.0))
        (a,) = drift.compute_drifts()
        assert a["champion"] == "Kai'Sa"
        assert a["benchmark_p50"] == 60.0

    @pytest.mark.parametrize(("shown", "ddragon"), [
        ("Wukong", "MonkeyKing"), ("Nunu & Willump", "Nunu"), ("Renata Glasc", "Renata"),
        ("Dr. Mundo", "DrMundo"), ("LeBlanc", "Leblanc"), ("Bel'Veth", "Belveth"),
    ])
    def test_red_f3_known_name_forms(self, drift, monkeypatch, shown, ddragon):
        _wire(drift, monkeypatch, _kp_rows(shown, [30.0] * 3),
              {"champions": {f"{ddragon}|sr": {"metrics": {
                  "kill_participation_pct": {"p50": 60.0}}}}})
        assert [a["champion"] for a in drift.compute_drifts()] == [shown]

    def test_red_f3_unknown_sentinel_is_not_a_champion(self, drift, monkeypatch):
        # kills/assists 0, so 0.0 is a usable kp value: only the sentinel
        # rule can keep this row out of the alerts.
        rows = [{"champion": "Unknown", "kills": 0, "assists": 0, "kp_pct": 0.0}] * 5
        _wire(drift, monkeypatch, rows, _bench_doc(Unknown__sr=60.0))
        report = drift.compute_report()
        assert report["alerts"] == []
        assert report["unbenchmarked"] == []

    def test_red_f3_champ_filter_is_name_form_insensitive(self, drift, monkeypatch):
        rows = _kp_rows("Kai'Sa", [30.0] * 3) + _kp_rows("Vayne", [30.0] * 3)
        _wire(drift, monkeypatch, rows, _bench_doc(Kaisa__sr=60.0, Vayne__sr=60.0))
        assert [a["champion"] for a in drift.compute_drifts(champ="kaisa")] == ["Kai'Sa"]

    def test_red_f3_unbenchmarked_champions_are_named(self, drift, monkeypatch):
        rows = _kp_rows("Vayne", [30.0] * 3) + _kp_rows("Smolder", [30.0] * 3)
        _wire(drift, monkeypatch, rows, _bench_doc(Vayne__sr=60.0))
        report = drift.compute_report()
        assert [a["champion"] for a in report["alerts"]] == ["Vayne"]
        assert report["unbenchmarked"] == ["Smolder"]


# ------------------------------------------------------------------- F5 values
class TestRecentValues:
    def test_red_f5_non_numeric_cell_is_skipped_not_raised(self, drift, monkeypatch):
        rows = _kp_rows("Vayne", [30.0, 30.0, 30.0, "abc", b"\x00", True])
        _wire(drift, monkeypatch, rows, _bench_doc(Vayne__sr=60.0))
        (a,) = drift.compute_drifts()
        assert a["samples"] == 3

    def test_red_f5_out_of_range_percent_is_skipped(self, drift, monkeypatch):
        rows = _kp_rows("Vayne", [30.0, 30.0, 30.0, -5.0, 150.0])
        _wire(drift, monkeypatch, rows, _bench_doc(Vayne__sr=60.0))
        (a,) = drift.compute_drifts()
        assert a["samples"] == 3

    def test_guard_f5_zero_kp_with_takedowns_is_a_missing_value(self, drift, monkeypatch):
        """kp_pct DEFAULT 0 means "not recorded" when the row has a kill or
        assist - zero participation with a takedown is impossible."""
        rows = _kp_rows("Vayne", [58.0, 58.0, 58.0])
        rows += [{"champion": "Vayne", "kills": 4, "assists": 2, "kp_pct": 0.0}] * 4
        _wire(drift, monkeypatch, rows, _bench_doc(Vayne__sr=60.0))
        assert drift.compute_drifts() == []

    def test_char_zero_kp_without_takedowns_counts(self, drift, monkeypatch):
        rows = [{"champion": "Vayne", "kills": 0, "assists": 0, "kp_pct": 0.0}] * 3
        _wire(drift, monkeypatch, rows, _bench_doc(Vayne__sr=60.0))
        (a,) = drift.compute_drifts()
        assert a["recent_p50"] == 0.0 and a["pct_below"] == 100.0

    def test_guard_f5_min_games_counts_usable_values(self, drift, monkeypatch):
        rows = _kp_rows("Vayne", [30.0, 30.0, None, float("nan")])
        _wire(drift, monkeypatch, rows, _bench_doc(Vayne__sr=60.0))
        assert drift.compute_drifts() == []

    def test_char_ordering_is_total(self, drift, monkeypatch):
        rows = _kp_rows("Ashe", [30.0] * 3) + _kp_rows("Vayne", [30.0] * 3)
        rows += _kp_rows("Jinx", [10.0] * 3)
        _wire(drift, monkeypatch, list(reversed(rows)),
              _bench_doc(Ashe__sr=60.0, Vayne__sr=60.0, Jinx__sr=60.0))
        assert [a["champion"] for a in drift.compute_drifts()] == ["Jinx", "Ashe", "Vayne"]


# ------------------------------------------------------------------- F6 args
class TestArguments:
    @pytest.mark.parametrize("kw", [
        {"days": 0}, {"days": -1}, {"days": 10 ** 9}, {"days": True}, {"days": 2.5},
        {"min_games": 0}, {"min_games": True},
        {"drop_pct": float("nan")}, {"drop_pct": float("inf")}, {"drop_pct": 0},
        {"drop_pct": -10}, {"drop_pct": 101}, {"drop_pct": "10"},
    ])
    def test_red_f6_bad_argument_is_refused(self, drift, monkeypatch, kw):
        _wire(drift, monkeypatch, [], _bench_doc())
        with pytest.raises(ValueError):
            drift.compute_drifts(**kw)

    @pytest.mark.parametrize("argv", [["--days", "0"], ["--days", "1000000000"],
                                      ["--min-games", "0"], ["--drop-pct", "nan"]])
    def test_red_f6_bad_cli_argument_exits_2(self, drift, monkeypatch, tmp_path, argv):
        _wire(drift, monkeypatch, [], _bench_doc())
        with pytest.raises(SystemExit) as exc:
            drift.main([*argv, "--out", str(tmp_path / "a.json")])
        assert exc.value.code == 2
        assert not (tmp_path / "a.json").exists()


# ------------------------------------------------------------------- F4 false clean
class TestUnavailableInputs:
    def test_red_f4_missing_db_is_not_a_clean_week(self, drift, monkeypatch, tmp_path, capsys):
        monkeypatch.setattr(drift, "MATCH_DB", tmp_path / "absent.db")
        monkeypatch.setattr(drift, "_bench", lambda: _bench_doc(Vayne__sr=60.0))
        out = tmp_path / "alerts.json"
        rc = drift.main(["--out", str(out)])
        cap = capsys.readouterr()
        assert rc == 2
        assert "No drift detected" not in cap.out
        assert "unavailable" in cap.err
        assert not out.exists()
        assert not (tmp_path / "absent.db").exists(), "a read must never create the DB"

    @pytest.mark.parametrize("payload", [b"{not json", b"[]", b'{"champions": []}',
                                         b"\xff\xfe\x00", b'{"champions": {}}'])
    def test_red_f4_unusable_benchmark_file_is_unavailable(self, drift, monkeypatch, tmp_path,
                                                           capsys, payload):
        bench = tmp_path / "bench.json"
        bench.write_bytes(payload)
        monkeypatch.setattr(drift, "BENCHMARKS", bench)
        monkeypatch.setattr(drift, "_recent_rows", lambda days, champ="": [])
        out = tmp_path / "alerts.json"
        out.write_bytes(b'{"keep": 1}')
        rc = drift.main(["--out", str(out)])
        cap = capsys.readouterr()
        assert rc == 2
        assert "No drift detected" not in cap.out
        assert out.read_bytes() == b'{"keep": 1}', "a run that measured nothing overwrote the file"

    @pytest.mark.parametrize(("payload", "reason"), [
        (b"{not json", "not JSON"), (b"\xff\xfe\x00", "not JSON"),
        (b"[]", "no champions object"), (b'{"champions": []}', "no champions object"),
    ])
    def test_red_f4_bench_reader_names_the_reason(self, drift, monkeypatch, tmp_path,
                                                  payload, reason):
        bench = tmp_path / "bench.json"
        bench.write_bytes(payload)
        monkeypatch.setattr(drift, "BENCHMARKS", bench)
        with pytest.raises(drift.DriftInputError, match=reason):
            drift._bench()

    def test_red_f4_missing_benchmark_file_is_unavailable(self, drift, monkeypatch, tmp_path):
        monkeypatch.setattr(drift, "BENCHMARKS", tmp_path / "absent.json")
        with pytest.raises(drift.DriftInputError):
            drift._bench()

    def test_red_f4_db_without_matches_table_is_unavailable(self, drift, monkeypatch, tmp_path):
        db = tmp_path / "empty.db"
        sqlite3.connect(str(db)).close()
        monkeypatch.setattr(drift, "MATCH_DB", db)
        with pytest.raises(drift.DriftInputError):
            drift._recent_rows(7)

    def test_char_real_files_clean_week_exits_0(self, drift, monkeypatch, tmp_path, capsys):
        db = _make_db(tmp_path / "m.db", [{"champion": "Vayne", "kp_pct": 59.0}] * 3)
        bench = tmp_path / "b.json"
        bench.write_text(json.dumps(_bench_doc(Vayne__sr=60.0)), encoding="utf-8")
        monkeypatch.setattr(drift, "MATCH_DB", db)
        monkeypatch.setattr(drift, "BENCHMARKS", bench)
        out = tmp_path / "alerts.json"
        assert drift.main(["--out", str(out)]) == 0
        assert "No drift detected" in capsys.readouterr().out
        assert json.loads(out.read_bytes())["alerts"] == []

    def test_red_end_to_end_drift_on_real_shaped_files(self, drift, monkeypatch, tmp_path, capsys):
        db = _make_db(tmp_path / "m.db",
                      [{"champion": "Kai'Sa", "kp_pct": 30.0}] * 3
                      + [{"champion": "Kai'Sa", "mode": "ARAM", "kp_pct": 90.0}] * 9)
        bench = tmp_path / "b.json"
        bench.write_text(json.dumps(_bench_doc(Kaisa__sr_ranked=60.0)), encoding="utf-8")
        monkeypatch.setattr(drift, "MATCH_DB", db)
        monkeypatch.setattr(drift, "BENCHMARKS", bench)
        out = tmp_path / "alerts.json"
        assert drift.main(["--out", str(out), "--json"]) == 0
        printed = json.loads(capsys.readouterr().out)
        written = json.loads(out.read_bytes())
        assert printed == written
        (a,) = written["alerts"]
        assert a["champion"] == "Kai'Sa" and a["pct_below"] == 50.0 and a["samples"] == 3
        stamp = datetime.fromisoformat(written["generated_at"])
        assert stamp.tzinfo is not None
        assert all(math.isfinite(a[k]) for k in ("recent_p50", "benchmark_p50", "pct_below"))


# ------------------------------------------------------------------- F8 entry point
def test_red_f8_documented_invocation_writes_the_alerts_file(tmp_path):
    """`python scripts/champion_drift_alerts.py` in an isolated interpreter (no
    PYTHONPATH, no cwd on sys.path) must import its writer and write --out."""
    import subprocess

    db = _make_db(tmp_path / "m.db", [{"champion": "Vayne", "kp_pct": 30.0}] * 3)
    bench = tmp_path / "b.json"
    bench.write_text(json.dumps(_bench_doc(Vayne__sr=60.0)), encoding="utf-8")
    out = tmp_path / "alerts.json"
    kwargs = {"creationflags": 0x08000000} if sys.platform == "win32" else {}
    proc = subprocess.run(
        [sys.executable, "-I", str(_SCRIPTS / "champion_drift_alerts.py"),
         "--db", str(db), "--benchmarks", str(bench), "--out", str(out)],
        cwd=str(tmp_path), capture_output=True, text=True, timeout=120, check=False, **kwargs,
    )
    assert proc.returncode == 0, proc.stderr
    assert "warning" not in proc.stderr, proc.stderr
    assert "Vayne" in proc.stdout
    (a,) = json.loads(out.read_bytes())["alerts"]
    assert a["champion"] == "Vayne" and a["pct_below"] == 50.0
