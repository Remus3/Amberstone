"""
tests/test_pgr_mayhem_bench_s144u928.py
An ARAM Mayhem Post Game Review rates its KP / Gold% / Damage against the
ARAM corpus (session 144, lane uiux, S144-U-928).

THE GAP. dashboard/builders_last_match.py _carry_normalized benchmarks a
game on its enriched game mode. data/coach_reference/carry_benchmarks.json
(built by scripts/build_carry_benchmarks.py from rewind_history.db, the
Match-V5 store) has no KIWI group: Match-V5 does not serve event modes, and
the store holds ONE KIWI match (10 player rows, under the 50-row floor). So
every enriched ARAM Mayhem game resolved to bench_key None and painted no
band under its KP, Gold% and Damage stats, while an unenriched row of the
same store mode "ARAM" (save_rating stores Mayhem as ARAM) WAS rated
against the ARAM corpus. Measured read-only over data/match_history.db on
2026-12-16: 171 of the 243 ARAM-store games are enriched KIWI (queue 2400)
games and 0 of them carried a band; the other 69 rows all did.

THE FIX. When the game's own mode resolves no qualifying benchmark and the
mode is KIWI, the ARAM corpus is used (same Howling Abyss map, five a side,
the same store mode). A KIWI group that ever reaches the floor still wins,
because it is tried first. Only KIWI falls back: Poro King, URF, One for
All and every other mode keep their own group or no band. The cohort line
(web/js/lib/bench_cohort.js) names the ARAM cohort in words, so the page
never claims a Mayhem corpus it does not have.
"""
import json
import math
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BENCH = ROOT / "data" / "coach_reference" / "carry_benchmarks.json"
MAYHEM = ROOT / "web" / "data" / "ui_mock" / "last_match_mayhem.json"
METRICS = ("kp_pct", "gold_share_pct", "dmg_share_pct")
STANDOUT = "High team-fight participation"


def _groups():
    return json.loads(BENCH.read_text(encoding="utf-8"))["groups"]


def _row(duration_s, kp=55.0, gold=20.6, dmg=23.4):
    return {"mode": "ARAM", "duration_s": duration_s, "kp_pct": kp,
            "gold_share_pct": gold, "dmg_share_pct": dmg}


def _cn(row, game_mode):
    from dashboard.builders_last_match import _carry_normalized
    return _carry_normalized(row, {"game_mode": game_mode}, {})


def _band(v, p25, p75):
    if v < p25:
        return "low"
    if v > p75:
        return "high"
    return "avg"


def test_the_tracked_file_still_has_no_qualifying_kiwi_group():
    # Precondition of the fallback: if this fails, a KIWI group exists and
    # the fallback is no longer what serves Mayhem; re-measure.
    doc = json.loads(BENCH.read_text(encoding="utf-8"))
    floor = max(int(doc.get("min_n") or 0), 1)
    kiwi = {k: g for k, g in doc["groups"].items()
            if k.split("|")[0] == "KIWI"
            and g["metrics"]["kp_pct"]["n"] >= floor}
    assert kiwi == {}


@pytest.mark.parametrize(("duration_s", "bucket"), [
    (1033, "short"), (1199, "short"), (1200, "mid"), (1799, "mid"),
    (1800, "long"), (2400, "long")])
def test_a_kiwi_game_is_rated_against_the_aram_corpus(duration_s, bucket):
    cn = _cn(_row(duration_s), "KIWI")
    key = f"ARAM|{bucket}"
    assert cn["bench_key"] == key, cn
    want = _groups()[key]["metrics"]
    for metric in METRICS:
        got = cn[metric]
        bench = want[metric]
        assert (got["p25"], got["p50"], got["p75"], got["n"]) == (
            bench["p25"], bench["p50"], bench["p75"], bench["n"]), metric
        assert got["band"] == _band(got["value"], bench["p25"],
                                    bench["p75"]), (metric, got)


def test_the_kiwi_block_is_the_aram_block_byte_for_byte():
    for dur in (1033, 1500, 2000):
        assert _cn(_row(dur), "KIWI") == _cn(_row(dur), "ARAM")


@pytest.mark.parametrize("game_mode", [
    "KINGPORO", "URF", "ARURF", "ONEFORALL", "NEXUSBLITZ", "ULTBOOK",
    "CHERRY", "CLASSIC", "PRACTICETOOL", "DOOMBOTSTEEMO", "", "kiwi",
    "KIWI_JADE"])
def test_no_other_mode_borrows_the_aram_corpus(game_mode):
    cn = _cn(_row(1033), game_mode)
    key = cn["bench_key"]
    assert key is None or key.split("|")[0] in (game_mode, "CLASSIC"), cn
    if game_mode not in ("CLASSIC",):
        assert key is None or not key.startswith("ARAM|"), cn


def test_a_qualifying_kiwi_group_wins_over_the_fallback(tmp_path,
                                                        monkeypatch):
    from core import carry_benchmarks as cb
    doc = json.loads(BENCH.read_text(encoding="utf-8"))
    kiwi = json.loads(json.dumps(doc["groups"]["ARAM|short"]))
    kiwi["metrics"]["kp_pct"].update({"p25": 50.0, "p50": 55.0,
                                      "p75": 60.0, "n": 60})
    doc["groups"]["KIWI|short"] = kiwi
    path = tmp_path / "carry_benchmarks.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    monkeypatch.setattr(cb, "CARRY_BENCHMARKS_PATH", path)
    cn = _cn(_row(1033), "KIWI")
    assert cn["bench_key"] == "KIWI|short", cn
    assert cn["kp_pct"]["p50"] == 55.0
    assert cn["kp_pct"]["band"] == "avg"


def test_a_thin_kiwi_group_still_falls_back(tmp_path, monkeypatch):
    from core import carry_benchmarks as cb
    doc = json.loads(BENCH.read_text(encoding="utf-8"))
    thin = json.loads(json.dumps(doc["groups"]["ARAM|short"]))
    thin["metrics"]["kp_pct"]["n"] = 10
    doc["groups"]["KIWI|short"] = thin
    doc["groups"]["KIWI|all"] = thin
    path = tmp_path / "carry_benchmarks.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    monkeypatch.setattr(cb, "CARRY_BENCHMARKS_PATH", path)
    assert _cn(_row(1033), "KIWI")["bench_key"] == "ARAM|short"


def test_no_benchmark_file_keeps_the_all_null_block(tmp_path, monkeypatch):
    from core import carry_benchmarks as cb
    monkeypatch.setattr(cb, "CARRY_BENCHMARKS_PATH",
                        tmp_path / "absent.json")
    cn = _cn(_row(1033), "KIWI")
    assert cn["bench_key"] is None
    for metric in METRICS:
        assert cn[metric]["band"] is None and cn[metric]["p50"] is None


@pytest.mark.parametrize(("game_mode", "prefix"), [
    ("ARAM", "ARAM|"), ("CHERRY", "CHERRY|"), ("URF", "URF|")])
def test_modes_with_their_own_group_are_unchanged(game_mode, prefix):
    if not any(k.startswith(prefix) for k in _groups()):
        pytest.skip(f"no {prefix} group in the tracked file")
    assert _cn(_row(1033), game_mode)["bench_key"].startswith(prefix)


def test_the_mayhem_mock_paints_the_aram_short_bands():
    m = json.loads(MAYHEM.read_text(encoding="utf-8"))["match"]
    assert m["enriched"]["game_mode"] == "KIWI"
    assert m["duration_s"] < 1200
    cn = m["carry_normalized"]
    assert cn["bench_key"] == "ARAM|short", cn
    assert [cn[x]["band"] for x in METRICS] == ["low", "avg", "avg"], cn
    want = _groups()["ARAM|short"]["metrics"]
    for metric in METRICS:
        assert cn[metric]["p50"] == want[metric]["p50"]
        assert math.isfinite(cn[metric]["value"])


@pytest.mark.parametrize(("kp", "standout"), [
    (74.0, False),   # ARAM|short p75 77.1 -> avg -> vetoed (S144-U-927)
    (77.1, False),   # at p75 is still avg
    (80.0, True),    # above p75 -> high -> the standout stands
    (69.0, False)])  # under the 70 floor
def test_a_kiwi_standout_follows_its_painted_band(kp, standout):
    from dashboard.builders_last_match import _compute_quick_review
    row = _row(1033, kp=kp)
    row["carry_normalized"] = _cn(row, "KIWI")
    row.update({"kills": 2, "deaths": 6, "assists": 3, "grade": "C",
                "cs": 50, "cs_per_min": 2.9})
    texts = [r["text"] for r in _compute_quick_review(row, [])["right"]]
    assert any(t.startswith(STANDOUT) for t in texts) is standout, texts
