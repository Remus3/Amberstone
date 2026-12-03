"""tools/gated_g718_carry_fold.py - the G7-18 grade-fold preview (s144 lane gated cycle 161).

Read-only plumbing; nothing here ticks a row or flips a flag. Source pins first
(the stats dict the tool restates must be the route's own, key for key), then
the pure grading on synthetic stats, then the CLI on a synthetic sqlite store.
All ids are placeholders; no Riot id appears.
"""
from __future__ import annotations

import ast
import inspect
import json
import sqlite3
from pathlib import Path

from core.post_game_rubric import compute_role_grade
from dashboard import routes_post_game_rubric as route
from tools import gated_g718_carry_fold as g

ROOT = Path(__file__).resolve().parent.parent
ME, ALLY, FOE = "puuid-me", "puuid-ally", "puuid-foe"


def _route_stats_keys() -> list[str]:
    """Keys of the `stats = {...}` literal inside route._build (moved out of the handler, S144-T-1204)."""
    tree = ast.parse(inspect.getsource(route._build))
    for node in ast.walk(tree):
        if (isinstance(node, ast.Assign) and isinstance(node.value, ast.Dict)
                and any(isinstance(t, ast.Name) and t.id == "stats" for t in node.targets)):
            return [k.value for k in node.value.keys]
    raise AssertionError("route stats literal not found")


def _stats(**over):
    base = {"kills": 8, "deaths": 3, "assists": 9, "cs": 210, "game_time_s": 1800,
            "vision_score": 20, "damage_dealt_to_champions": 24000,
            "obj_participation_pct": 0.3}
    base.update(over)
    return base


def _row(**over):
    row = {"kills": 1, "deaths": 2, "assists": 3, "cs": 4, "game_duration_s": 5,
           "vision_score": 6, "damage_dealt_to_champions": 7, "obj_participation_pct": 0.8}
    row.update(over)
    return row


# --- source pins ----------------------------------------------------------

def test_route_stats_mirrors_the_route_literal_key_for_key():
    keys = _route_stats_keys()
    assert list(g.route_stats(_row()).keys()) == keys
    assert len(keys) == 8


def test_route_literal_feeds_neither_carry_key():
    # The finding the G7-18 row records: the route passes neither key, so a
    # bare assume_carry_share_grade=True there adds 0.0. If a caller starts
    # feeding them, this pin fails and the row's INERT note must be revised.
    keys = _route_stats_keys()
    assert "gold_share_pct" not in keys and "kp_pct" not in keys


def test_flag_default_is_off():
    sig = inspect.signature(compute_role_grade)
    assert sig.parameters["assume_carry_share_grade"].default is False


# --- pure grading ---------------------------------------------------------

def test_as_filed_equals_off_without_the_two_keys():
    out = g.grade_three(_stats(), "BOTTOM", None, None)
    assert out["as_filed"] == out["off"]
    assert out["fed"] == out["off"]


def test_fed_raises_with_shares():
    out = g.grade_three(_stats(), "BOTTOM", 30.0, 70.0)
    assert out["as_filed"] == out["off"]
    assert out["fed"]["total_score"] > out["off"]["total_score"]


def test_fed_never_lowers_across_roles_and_shares():
    for role in ("TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY", ""):
        for gs, kp in ((0.1, 0.1), (20.0, 50.0), (60.0, 100.0)):
            out = g.grade_three(_stats(), role, gs, kp)
            assert out["fed"]["total_score"] >= out["off"]["total_score"]


def test_summarize_verdicts():
    def r(off, fed, asf=None, go="B", gf="B"):
        return {"off": {"total_score": off, "grade": go},
                "as_filed": {"total_score": off if asf is None else asf, "grade": go},
                "fed": {"total_score": fed, "grade": gf}, "gold_share_pct": 25.0, "kp_pct": None}
    s = g.summarize([r(50.0, 55.0, gf="B"), r(64.0, 66.0, go="B", gf="A")])
    assert s["inert"] and s["fed_raised"] == 2 and s["fed_letter_up"] == 1 and s["no_kp"] == 2
    assert g._verdict(s) == "INERT"
    assert g._verdict(g.summarize([r(50.0, 49.0)])) == "LOWERED"
    assert g._verdict(g.summarize([r(50.0, 50.0, asf=51.0)])) == "MOVES_AS_FILED"
    assert g._verdict(g.summarize([])) == "EMPTY"


# --- synthetic store + CLI ------------------------------------------------

def _make_root(tmp_path: Path, team_kills_zero: bool = False) -> Path:
    data = tmp_path / "data"
    data.mkdir()
    (data / "rewind_catchup.state.json").write_text(json.dumps({"puuid": ME}), encoding="utf-8")
    conn = sqlite3.connect(data / "rewind_history.db")
    conn.execute("CREATE TABLE matches (match_id TEXT, map_id INT, game_mode TEXT, "
                 "game_duration_s INT)")
    conn.execute("CREATE TABLE participants (match_id TEXT, puuid TEXT, team_id INT, "
                 "team_position TEXT, kills INT, deaths INT, assists INT, "
                 "total_minions_killed INT, neutral_minions_killed INT, vision_score INT, "
                 "total_damage_dealt_to_champs INT, gold_earned INT)")
    conn.executemany("INSERT INTO matches VALUES (?,?,?,?)", [
        ("TEST_SR_1", 11, "CLASSIC", 1800), ("TEST_ARAM_1", 12, "ARAM", 1200)])
    k = 0 if team_kills_zero else 6
    for mid in ("TEST_SR_1", "TEST_ARAM_1"):
        conn.executemany("INSERT INTO participants VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", [
            (mid, ME, 100, "BOTTOM", k, 2, 3, 200, 10, 18, 22000, 12000),
            (mid, ALLY, 100, "UTILITY", k, 4, 9, 30, 0, 50, 8000, 8000),
            (mid, FOE, 200, "BOTTOM", 9, 1, 1, 220, 0, 10, 30000, 20000),
        ])
    conn.commit()
    conn.close()
    return tmp_path


def test_team_shares_on_synthetic_store(tmp_path):
    root = _make_root(tmp_path)
    conn = sqlite3.connect(root / g.DB_REL)
    try:
        gold, kp = g.team_shares(conn, "TEST_SR_1", ME)
        assert abs(gold - 60.0) < 1e-9          # 12000 / 20000
        assert abs(kp - 75.0) < 1e-9            # (6 + 3) / 12
        assert g.team_shares(conn, "TEST_SR_1", "nobody") == (None, None)
    finally:
        conn.close()


def test_team_shares_zero_team_kills_is_none(tmp_path):
    root = _make_root(tmp_path, team_kills_zero=True)
    conn = sqlite3.connect(root / g.DB_REL)
    try:
        gold, kp = g.team_shares(conn, "TEST_SR_1", ME)
        assert gold is not None and kp is None
    finally:
        conn.close()


def test_cli_corpus_sr_only_prints_no_ids(tmp_path, capsys):
    root = _make_root(tmp_path)
    assert g.main(["--root", str(root), "--json"]) == 0
    out = capsys.readouterr().out
    s = json.loads(out)
    assert s["games"] == 1 and s["verdict"] == "INERT" and s["fed_raised"] == 1
    assert "TEST_" not in out and ME not in out
    assert g.main(["--root", str(root), "--json", "--all-modes"]) == 0
    assert json.loads(capsys.readouterr().out)["games"] == 2


def test_cli_one_match_and_not_found(tmp_path, capsys):
    root = _make_root(tmp_path)
    assert g.main(["--root", str(root), "--json", "--match-id", "TEST_SR_1"]) == 0
    one = json.loads(capsys.readouterr().out)
    assert one["verdict"] == "INERT" and one["gold_share_pct"] == 60.0
    assert one["fed"]["total_score"] > one["off"]["total_score"]
    assert g.main(["--root", str(root), "--match-id", "TEST_NONE"]) == 1


def test_cli_absent_store_exits_2(tmp_path, capsys):
    assert g.main(["--root", str(tmp_path)]) == 2
    assert json.loads(capsys.readouterr().out)["verdict"] == "ABSENT"


def test_tool_opens_the_store_read_only():
    src = (ROOT / "tools" / "gated_g718_carry_fold.py").read_text(encoding="utf-8")
    assert "mode=ro" in src
    assert "INSERT" not in src and "UPDATE " not in src and "DELETE" not in src
