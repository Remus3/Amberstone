"""tools/gated_g704_st_census.py - the G7-04 st-* census (s144 lane gated cycle 165).

Read-only plumbing; nothing here ticks a row. Source pins first (the renderStats
map parses to exactly the index.html st-* ids, the placeholder rule the tool
restates, the recorder map the db view leans on), then the parser on synthetic
JS, the read-only store view on a synthetic db, the state grader and the CLI.
All data is synthetic: match keys are placeholders and no Riot id appears.
"""
from __future__ import annotations

import ast
import json
import sqlite3
from pathlib import Path

import pytest

from tools import gated_g704_st_census as g

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / "tools" / "gated_g704_st_census.py"
JS = (ROOT / g.JS_REL).read_text(encoding="utf-8")


# ---- source pins ---------------------------------------------------------

def test_render_stats_map_matches_the_html_id_set():
    c = g.census(ROOT)
    assert c["row_count"] == len(g.html_stat_ids((ROOT / g.HTML_REL).read_text(encoding="utf-8")))
    assert c["row_count"] >= 80
    assert c["html_only"] == [] and c["js_only"] == []
    assert all(c["rows"][sid] for sid in c["rows"]), "every row resolves to at least one key"


@pytest.mark.parametrize("sid,keys", [
    ("st-level", ["level", "xp_to_next"]),
    ("st-level-lane", ["xp_to_next"]),
    ("st-level-jungle", ["xp_to_next"]),
    ("st-kp", ["kill_participation_pct"]),
    ("st-cs-at-10", ["cs_at_10"]),
    ("st-csd-15", ["csd_at_15"]),
    ("st-spike-status", ["next_spike", "powerspike_status"]),
    ("st-time-dead", ["time_alive_pct", "time_dead_summary"]),
    ("st-matchup", ["counter_warning", "matchup_history"]),
    ("st-session-delta", ["lp_session_delta", "session_duration"]),
    ("st-strength", ["strength_of_game", "weakness_of_game"]),
])
def test_known_rows_map_to_their_keys(sid, keys):
    assert g.stat_rows(JS)[sid] == keys


def test_placeholder_rule_is_still_the_shipped_js():
    # _levelBreakdowns returns "at level" for a null xp, which _STAT_EMPTY does not hide.
    assert 'if (xpNeeded == null || xpNeeded <= 0) {\n    return { lane: "at level", jungle: "at level" };' in JS
    assert 'const _STAT_EMPTY = new Set(["", "-", "- / -"]);' in JS
    assert frozenset({"", "-", "- / -"}) == g.EMPTY_TEXT
    assert set(g.PLACEHOLDER_ROWS) <= set(g.stat_rows(JS))


def test_payload_is_coach_or_state_as_main_js_hands_it():
    main_js = (ROOT / "web" / "js" / "main.js").read_text(encoding="utf-8")
    assert "const coachPayload = st.coach || st;" in main_js
    assert "renderStats(p);" in main_js


def test_recorder_map_covers_every_key_but_xp_to_next():
    rows = g.stat_rows(JS)
    keys = {k for ks in rows.values() for k in ks}
    mmap = g.metric_map()
    assert sorted(k for k in keys if k not in mmap) == ["xp_to_next"]
    assert g.LIVE_MARKER in mmap


# ---- parser on synthetic JS ---------------------------------------------

def _js(body: str) -> str:
    return "function renderStats(p) {\n" + body + "\n  _hideEmptyStatRows();\n}\n"


def test_parser_direct_window_and_local_resolution():
    js = _js(
        '  setv("st-a", p.alpha);\n'
        '  // p.not_a_key in a comment\n'
        '  const brk = helper(p.beta);\n'
        '  setv("st-b", brk.x);\n'
        '  setv("st-c", brk.y);\n'
        '  { const s1 = safe(p.gamma) || ""; const s2 = safe(p.delta) || "";\n'
        '    setv("st-d", s1 || "-"); }\n'
    )
    assert g.stat_rows(js) == {"st-a": ["alpha"], "st-b": ["beta"], "st-c": ["beta"],
                               "st-d": ["delta", "gamma"]}


def test_parser_merges_repeated_ids():
    js = _js('  if (p.a != null) {\n    setv("st-x", `L${p.a} ${p.b}`);\n  } else {\n    setv("st-x", "-");\n  }\n')
    assert g.stat_rows(js) == {"st-x": ["a", "b"]}


# ---- read-only store view -------------------------------------------------

def _store(path: Path, rows):
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE match_metrics (match_id TEXT, metric_key TEXT, metric_value TEXT,"
                " recorded_at_wall_time TEXT)")
    con.executemany("INSERT INTO match_metrics VALUES (?,?,?,?)", rows)
    con.commit()
    con.close()


def test_db_census_splits_live_streamed_from_other_matches(tmp_path):
    db = tmp_path / "match_metrics.db"
    _store(db, [
        ("LIVE-1", "hp_pct", "90", "2026-06-01T00:00:00"),
        ("LIVE-1", "level_current", "7", "2026-06-01T00:00:01"),
        ("LIVE-2", "hp_pct", "80", "2026-07-01T00:00:00"),
        ("POST-1", "level_current", "18", "2026-04-24T00:00:00"),
        ("POST-1", "cc_score", "x", "2026-04-24T00:00:00"),
    ])
    mmap = {"hp_pct": "hp_pct", "level": "level_current", "cc_score_summary": "cc_score"}
    before = db.read_bytes()
    out = g.db_census(db, ["level", "cc_score_summary", "xp_to_next"], mmap)
    assert db.read_bytes() == before
    assert out["live_streamed_matches"] == 2
    assert (out["first"], out["last"]) == ("2026-06-01T00:00:00", "2026-07-01T00:00:00")
    assert out["unmapped"] == ["xp_to_next"]
    assert out["keys"]["level"] == {"metric": "level_current", "live_matches": 1, "other_matches_same_name": 1}
    assert out["keys"]["cc_score_summary"] == {"metric": "cc_score", "live_matches": 0, "other_matches_same_name": 1}
    assert out["keys"]["xp_to_next"] == {"metric": None, "live_matches": 0, "other_matches_same_name": 0}


def test_db_census_absent_store_is_none(tmp_path):
    assert g.db_census(tmp_path / "nope.db", ["level"], {"level": "level_current"}) is None
    assert not (tmp_path / "nope.db").exists()


def test_store_connection_refuses_writes(tmp_path):
    db = tmp_path / "match_metrics.db"
    _store(db, [("LIVE-1", "hp_pct", "90", "t")])
    con = g._connect_ro(db)
    try:
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            con.execute("CREATE TABLE scribble (a)")
    finally:
        con.close()


def test_the_only_store_open_is_the_read_only_one():
    tree = ast.parse(TOOL.read_text(encoding="utf-8"))
    opens = []
    for fn in [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]:
        for call in [n for n in ast.walk(fn) if isinstance(n, ast.Call)]:
            f = call.func
            if isinstance(f, ast.Attribute) and f.attr == "connect":
                opens.append(fn.name)
    assert opens == ["_connect_ro"]
    census_fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "db_census")
    called = {c.func.id for c in ast.walk(census_fn) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)}
    assert "_connect_ro" in called


# ---- state grader -------------------------------------------------------

@pytest.mark.parametrize("v,text,is_sent", [
    (None, None, False), ("", "", False), ("-", "-", False), ("- / -", "- / -", False),
    (0, "0", True), (5.0, "5", True), (2.5, "2.5", True), (False, "false", True),
    ([], "", False), (["a", 1], "a,1", True), ({}, "[object Object]", True), ("50%", "50%", True),
])
def test_js_string_and_sent(v, text, is_sent):
    assert g.js_string(v) == text
    assert g.sent(v) is is_sent


ROWS = {"st-level": ["level", "xp_to_next"], "st-level-lane": ["xp_to_next"],
        "st-level-jungle": ["xp_to_next"], "st-kp": ["kill_participation_pct"],
        "st-cc": ["cc_score_summary"], "st-cs-at-10": ["cs_at_10"]}


def test_grade_in_game_sample():
    st = {"mode_key": "sr", "liveclient": {"game_time_s": 912.0},
          "coach": {"level": 9, "kill_participation_pct": "40%", "cc_score_summary": "-", "cs_at_10": 71}}
    out = g.grade_state(st, ROWS)
    assert out["in_game"] is True and out["game_time_s"] == 912.0
    assert out["sent"] == ["st-cs-at-10", "st-kp", "st-level"]
    assert out["placeholder"] == ["st-level-jungle", "st-level-lane"]
    assert out["dash_count"] == 1 and out["rows"]["st-cc"] == "DASH"


def test_grade_xp_present_turns_placeholder_into_sent():
    st = {"mode_key": "aram", "liveclient": {"game_time_s": 700}, "coach": {"xp_to_next": 120}}
    out = g.grade_state(st, ROWS)
    assert {"st-level-lane", "st-level-jungle"} <= set(out["sent"])
    assert out["placeholder"] == []
    # renderStats paints "-" for st-level unless p.level != null, xp or not.
    assert out["rows"]["st-level"] == "DASH"


def test_st_level_gate_is_still_the_shipped_js():
    assert "if (p.level != null && p.xp_to_next != null) {" in JS
    assert "} else if (p.level != null) {" in JS
    assert 'setv("st-level", "-");' in JS
    assert g.GATE_KEY == {"st-level": "level"}


def test_st_level_sent_on_any_non_null_level():
    for level in (0, 1, 18):
        st = {"mode_key": "sr", "liveclient": {"x": 1}, "coach": {"level": level}}
        assert g.grade_state(st, ROWS)["rows"]["st-level"] == "SENT"


@pytest.mark.parametrize("st", [
    {"mode_key": "client", "liveclient": {"game_time_s": 5}, "coach": {}},
    {"mode_key": "sr", "liveclient": {}, "coach": {}},
    {"mode_key": "sr", "liveclient": None},
    None, [], "x",
])
def test_grade_not_in_game(st):
    assert g.grade_state(st, ROWS)["in_game"] is False


def test_grade_falls_back_to_state_when_coach_is_null():
    out = g.grade_state({"mode_key": "sr", "liveclient": {"x": 1}, "coach": None, "level": 3}, ROWS)
    assert "st-level" in out["sent"]


# ---- CLI ------------------------------------------------------------------

def _root_with_store(tmp_path: Path) -> Path:
    (tmp_path / "data").mkdir()
    _store(tmp_path / "data" / "match_metrics.db", [("LIVE-1", "hp_pct", "90", "t"),
                                                   ("LIVE-1", "level_current", "5", "t")])
    return tmp_path


def test_cli_rows_and_db(tmp_path, capsys):
    root = _root_with_store(tmp_path)
    assert g.main(["--data-root", str(root), "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["db"]["live_streamed_matches"] == 1
    assert out["db"]["keys"]["level"]["live_matches"] == 1
    assert "state" not in out


def test_cli_absent_store_exits_2(tmp_path, capsys):
    assert g.main(["--data-root", str(tmp_path)]) == 2
    assert "db: ABSENT" in capsys.readouterr().out


def test_cli_state_file(tmp_path, capsys):
    root = _root_with_store(tmp_path)
    sf = tmp_path / "state.json"
    sf.write_text(json.dumps({"mode_key": "arena", "liveclient": {"game_time_s": 650},
                              "coach": {"level": 11}}), encoding="utf-8")
    assert g.main(["--data-root", str(root), "--state", str(sf)]) == 0
    text = capsys.readouterr().out
    assert "state: in_game True mode arena" in text and "'st-level'" in text
    sf.write_text(json.dumps({"mode_key": "client", "liveclient": {}}), encoding="utf-8")
    assert g.main(["--data-root", str(root), "--state", str(sf)]) == 1
    sf.write_text("not json", encoding="utf-8")
    assert g.main(["--data-root", str(root), "--state", str(sf)]) == 1
