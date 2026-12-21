"""Tests for tools/gated_g242_zoi_check.py (G2-42 PREP, s144 lane gated c46).

Every input is hand-built (RM-906: no real game, match or player id; the
summoner names below are synthetic). The tool is a read-only grader; these
tests pin its verdicts AND the three source facts its docstring cites (dead
SR fog feed, unwired DMZ, blanked live callouts), so a change that fixes one
of them turns a test red on purpose and the READY block gets re-read.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

import pytest

from core.minimap_districts import load_grid
from core.vision_tracker import VisionTracker
from core.zoi_influence import compute_zoi
from tools import gated_g242_zoi_check as g242

ROOT = Path(__file__).resolve().parent.parent
SR_IDS = sorted(d.id for d in load_grid("sr").districts)


def _rows(ids):
    return [{"district": i, "ally": 0, "enemy": 0} for i in ids]


def _state(zoi=None, mode="sr", lc=None, callouts=None):
    st = {"mode_key": mode, "liveclient": {"game_time_s": 300.0} if lc is None else lc,
          "callouts": callouts or []}
    if zoi is not None:
        st["zoi"] = zoi
    return st


def _head_zoi(**over):
    zoi = {"bubbles": [{"team": "ally"}, {"team": "enemy"}], "demarcation": {},
           "map_control": {}, "champion_dots": [], "districts": _rows(SR_IDS),
           "districts_fused": _rows(SR_IDS), "mia": {"rings": [], "count": 0}}
    zoi.update(over)
    return zoi


def test_sr_grid_has_thirteen_districts():
    assert len(g242.sr_district_ids()) == 13
    assert g242.sr_district_ids() == frozenset(SR_IDS)


def test_idle_and_non_sr_states_are_not_in_game():
    res = g242.grade_states([_state(mode="client", lc={}), _state(_head_zoi(), mode="aram")])
    assert res["in_game_sr"] == 0
    assert {res[k] for k in ("districts", "bubbles", "mia", "dmz")} == {"NOT_IN_GAME"}


def test_head_shaped_payload_grades_b_ok_and_dmz_not_wired():
    res = g242.grade_states([_state(_head_zoi())])
    assert res["districts"] == "B_OK"
    assert res["bubbles"] == "BUBBLES_PRESENT" and res["bubbles_max"] == 2
    assert res["mia"] == "MIA_EMPTY"
    assert res["dmz"] == "DMZ_NOT_WIRED"


def test_one_missing_district_or_fused_vector_is_b_missing():
    short = _head_zoi(districts=_rows(SR_IDS[1:]))
    assert g242.grade_states([_state(short)])["districts"] == "B_MISSING"
    nofuse = _head_zoi()
    del nofuse["districts_fused"]
    assert g242.grade_states([_state(nofuse)])["districts"] == "B_MISSING"


def test_rings_and_dmz_path_grade_present_and_none_dmz_is_degenerate():
    zoi = _head_zoi(mia={"rings": [{"x": 0.1}, {"x": 0.2}], "count": 2},
                    dmz={"path": [[0.1, 0.9], [0.9, 0.1]], "band_w_frac": 0.02})
    res = g242.grade_states([_state(_head_zoi()), _state(zoi)])
    assert res["mia"] == "MIA_RINGS" and res["mia_rings_max"] == 2
    assert res["dmz"] == "DMZ_PRESENT"
    assert g242.grade_states([_state(_head_zoi(dmz=None))])["dmz"] == "DMZ_DEGENERATE"
    nomia = _head_zoi()
    del nomia["mia"]
    assert g242.grade_states([_state(nomia)])["mia"] == "MIA_ABSENT"


def test_sr_game_without_zoi_is_zoi_absent_not_not_in_game():
    res = g242.grade_states([_state(None, mode="client")])
    assert res["in_game_sr"] == 1
    assert res["districts"] == "ZOI_ABSENT"


def test_served_macro_rows_are_counted():
    st = _state(_head_zoi(), callouts=[{"kind": "macro"}, {"kind": "wave"}])
    assert g242.grade_states([st])["served_macro_rows"] == 1


def _enemy(champ, missing=None, dead=False):
    return {"champion": champ, "summoner_name": "SyntheticName#TAG1", "team": "CHAOS",
            "is_dead": dead, "visible": missing is None, "missing_for_s": missing,
            "last_seen_t": None if missing is None else 100.0, "last_seen_zone": None}


def _vs(enemies, mode="CLASSIC"):
    return {"game_mode": mode, "enemies": enemies}


def test_fog_dead_live_and_empty():
    dead = _vs({c: _enemy(c) for c in ("Ahri", "Garen", "Jinx")})
    assert g242.grade_fog([dead])["verdict"] == "FEED_DEAD"
    live = _vs({"Ahri": _enemy("Ahri", 9.0), "Garen": _enemy("Garen", 12.5),
                "Jinx": _enemy("Jinx", 3.0), "Thresh": _enemy("Thresh", 20.0, dead=True)})
    res = g242.grade_fog([dead, live])
    assert res["verdict"] == "FEED_LIVE"
    assert res["mia_ge_min_max"] == 2
    assert res["champions_mia"] == ["Ahri", "Garen"]
    assert g242.grade_fog([_vs({})])["verdict"] == "NO_ENEMIES"


def test_fog_a_dead_enemy_alone_never_makes_the_feed_live():
    only_dead = _vs({"Ahri": _enemy("Ahri"), "Thresh": _enemy("Thresh", 30.0, dead=True)})
    res = g242.grade_fog([only_dead])
    assert res["verdict"] == "FEED_DEAD" and res["numeric_missing"] == 0


def test_fog_skips_non_sr_copies():
    aram = _vs({"Ahri": _enemy("Ahri", 9.0), "Garen": _enemy("Garen", 9.0)}, mode="ARAM")
    res = g242.grade_fog([aram, {"enemies": {"Ahri": _enemy("Ahri", 9.0)}}])
    assert res["verdict"] == "NOT_SR" and res["sr_files"] == 0
    assert res["skipped_modes"] == ["ARAM", ""]


def test_sr_game_modes_restate_production_gate():
    src = (ROOT / "core" / "sr_aram_worker.py").read_text(encoding="utf-8")
    m = re.search(r"is_sr_mode = gm_upper in \(([^)]*)\)", src)
    assert m, "sr_aram_worker SR gate moved; re-pin SR_GAME_MODES"
    assert set(re.findall(r'"([A-Z]+)"', m.group(1))) == g242.SR_GAME_MODES


def test_fog_output_never_carries_a_summoner_name():
    live = _vs({"Ahri": _enemy("Ahri", 9.0), "Garen": _enemy("Garen", 12.0)})
    assert "SyntheticName" not in json.dumps(g242.grade_fog([live]))


def _players(pos_a, pos_b):
    me = {"championName": "Lux", "team": "ORDER", "summonerName": "Me#TAG1",
          "position": "MIDDLE"}
    return [me,
            {"championName": "Ahri", "team": "CHAOS", "position": pos_a, "isDead": False},
            {"championName": "Garen", "team": "CHAOS", "position": pos_b, "isDead": False}]


def _tracker_rows(seq, mode="CLASSIC"):
    vt = VisionTracker(output_path=Path("unused.json"))
    vt._active_team = "ORDER"
    rows = {}
    for gt, players in seq:
        rows = vt._compute_enemies(players, gt, mode)
    return {"game_mode": mode, "enemies": rows}


def test_aram_dead_enemy_from_the_real_tracker_is_not_read_as_a_live_sr_feed():
    alive = _players("NONE", "NONE")
    dead = [dict(p) for p in alive]
    dead[1]["isDead"] = True
    doc = _tracker_rows([(100.0, alive), (130.0, dead)], mode="ARAM")
    # The tracker does give the dead ARAM enemy a numeric clock ...
    assert doc["enemies"]["Ahri"]["missing_for_s"] is not None
    # ... which the grader skips by mode and would also skip as dead.
    assert g242.grade_fog([doc])["verdict"] == "NOT_SR"
    doc["game_mode"] = "CLASSIC"
    assert g242.grade_fog([doc])["verdict"] == "FEED_DEAD"


def test_source_fact_role_string_position_keeps_the_sr_feed_dead():
    # The client sends position as a ROLE string on SR: the fog clock never starts.
    doc = _tracker_rows([(t, _players("MIDDLE", "TOP")) for t in (100.0, 110.0, 130.0)])
    assert g242.grade_fog([doc])["verdict"] == "FEED_DEAD"


def test_positive_control_coordinate_positions_make_the_feed_live():
    a, b = {"x": 7000.0, "z": 7000.0}, {"x": 2000.0, "z": 12000.0}
    doc = _tracker_rows([(100.0, _players(a, b)), (120.0, _players(a, b))])
    res = g242.grade_fog([doc])
    assert res["verdict"] == "FEED_LIVE" and res["mia_ge_min_max"] == 2


def test_source_fact_state_builder_passes_no_roster_so_no_dmz_key():
    src = (ROOT / "dashboard" / "_state_builder.py").read_text(encoding="utf-8")
    calls = re.findall(r"compute_zoi\((.*?)\)\n", src, flags=re.S)
    assert calls, "compute_zoi call site moved; re-read G2-42 READY"
    assert not any("roster" in c for c in calls)
    dots = [{"team": "blue", "x_frac": 0.3, "y_frac": 0.7, "px": 20, "confidence": 0.9},
            {"team": "red", "x_frac": 0.7, "y_frac": 0.3, "px": 20, "confidence": 0.9}]
    out = compute_zoi(dots, my_level=6, game_time_s=400.0)
    assert out is not None and "dmz" not in out
    # Positive control: the same dots WITH a roster carry the key, so the
    # absence above is the missing roster, not a malformed input.
    wired = compute_zoi(dots, my_level=6, game_time_s=400.0,
                        ally_roster=["Lux"], enemy_roster=["Ahri"])
    assert wired is not None and "dmz" in wired


def test_source_fact_live_envelope_blanks_served_callouts():
    from dashboard import _state_builder as sb
    assert "callouts" in sb.LIVE_SUPPRESSED_ENVELOPE_FIELDS


def _rec(ts, mode="sr", callouts=None, gt=250.0):
    return {"ts": ts, "mode": mode, "game_time_s": gt, "callouts": callouts or []}


def test_shadow_verdicts():
    since = datetime(2026, 1, 2, 18, 0, tzinfo=timezone.utc)
    old = _rec("2026-01-02T17:00:00+00:00", callouts=[{"kind": "macro", "tag": "dragon"}])
    assert g242.grade_shadow([old], since)["verdict"] == "NO_RESULT"
    aram = _rec("2026-01-02T18:05:00+00:00", mode="aram", callouts=[{"kind": "macro"}])
    assert g242.grade_shadow([aram], since)["verdict"] == "NO_RESULT"
    plain = _rec("2026-01-02T18:05:00+00:00", callouts=[{"kind": "wave"}])
    assert g242.grade_shadow([old, plain], since)["verdict"] == "NO_MACRO"
    gank = _rec("2026-01-02T18:05:30+00:00", callouts=[{"kind": "macro", "tag": "macro_gank_warning"}])
    res = g242.grade_shadow([plain, gank], since)
    assert res["verdict"] == "NO_MACRO" and res["other_macro_rows"] == 1
    hit = _rec("2026-01-02T18:06:00+00:00", mode="client",
               callouts=[{"kind": "macro", "tag": g242.OBJECTIVE_TAG, "line": "2 MIA - group"}])
    res = g242.grade_shadow([plain, gank, hit], since)
    assert res["verdict"] == "MACRO_SEEN" and res["macro_rows"] == 1
    assert res["first_macro"]["game_time_s"] == 250.0
    until = datetime(2026, 1, 2, 18, 5, 45, tzinfo=timezone.utc)
    assert g242.grade_shadow([plain, gank, hit], since, until)["verdict"] == "NO_MACRO"


def test_objective_tag_is_what_the_production_tree_emits():
    from core.macro_context import build_macro_context
    from core.macro_decision_tree import evaluate
    fog = {n: {"champion": n, "visible": False, "is_dead": False, "missing_for_s": 20.0,
               "last_seen_zone": "mid_lane"} for n in ("Ahri", "Garen")}
    row = evaluate(build_macro_context("sr", 260.0, enemies=fog, objective_events=[]))
    assert row is not None and row["kind"] == "macro"
    assert row["tag"] == g242.OBJECTIVE_TAG


def test_main_exit_codes(tmp_path, capsys):
    assert g242.main(["state", str(tmp_path / "missing.json")]) == 2
    idle = tmp_path / "idle.json"
    idle.write_text(json.dumps(_state(mode="client", lc={})), encoding="utf-8")
    assert g242.main(["state", str(idle), "--json"]) == 3
    good = tmp_path / "good.json"
    good.write_text(json.dumps(_state(_head_zoi())), encoding="utf-8")
    assert g242.main(["state", str(good)]) == 0
    fog = tmp_path / "vs.json"
    fog.write_text(json.dumps(_vs({"Ahri": _enemy("Ahri", 9.0)})), encoding="utf-8")
    assert g242.main(["fog", str(fog), "--json"]) == 0
    log = tmp_path / "shadow.jsonl"
    log.write_text(json.dumps(_rec("2026-01-02T18:05:00+00:00")) + "\nnot json\n",
                   encoding="utf-8")
    assert g242.main(["shadow", str(log), "--since", "2026-01-02T13:00:00-05:00"]) == 3
    # A naive --since is a usage error (REFUSED, 4), not an unreadable file (2).
    assert g242.main(["shadow", str(log), "--since", "2026-01-02T13:00:00"]) == 4
    capsys.readouterr()


# --- s144 true-audit cycle 607 (S144-T-2488..2496) ---------------------------

_SINCE = datetime(2026, 1, 2, 18, 0, tzinfo=timezone.utc)
_IN = "2026-01-02T18:05:00+00:00"
_CJK = chr(0x4E2D) + chr(0x6587)


def _hit(**over):
    rec = _rec(_IN, callouts=[{"kind": "macro", "tag": g242.OBJECTIVE_TAG,
                               "line": "2 missing - group"}])
    rec.update(over)
    return rec


def _alive(champ="Ahri", missing=9.0, **over):
    row = _enemy(champ, missing)
    row.update(over)
    return row


@pytest.mark.parametrize("junk", [["sr"], {"sr": 1}, {"sr"}])
def test_unhashable_mode_is_skipped_never_raised(junk):
    # S144-T-2488: `x not in frozenset` raised TypeError on a list / dict mode.
    st = _state(_head_zoi())
    st["mode_key"] = junk
    res = g242.grade_states([st, _state(_head_zoi())])
    assert res["in_game_sr"] == 1 and res["districts"] == "B_OK"
    res = g242.grade_shadow([_hit(mode=junk), _hit()], _SINCE)
    assert res["sr_records"] == 1 and res["verdict"] == "MACRO_SEEN"


def test_int_past_float_range_is_no_reading_never_raised():
    # S144-T-2489: float(10**400) raised OverflowError out of grade_fog / grade_shadow.
    res = g242.grade_fog([_vs({"Ahri": _alive(missing=10 ** 400)})])
    assert res["verdict"] == "FEED_DEAD" and res["numeric_missing"] == 0
    res = g242.grade_shadow([_hit(game_time_s=10 ** 400)], _SINCE)
    assert res["verdict"] == "MACRO_SEEN" and res["first_macro"]["game_time_s"] is None


@pytest.mark.parametrize("junk", [-5.0, -0.1, 1e308, 10 ** 6 + 1])
def test_an_out_of_range_fog_clock_never_makes_the_feed_live(junk):
    # S144-T-2490: the tracker writes max(0.0, ...) rounded; a negative or
    # absurd clock is junk, not proof the SR fog feed is live.
    res = g242.grade_fog([_vs({"Ahri": _alive(missing=junk)})])
    assert res["verdict"] == "FEED_DEAD" and res["numeric_missing"] == 0
    res = g242.grade_shadow([_hit(game_time_s=junk)], _SINCE)
    assert res["first_macro"]["game_time_s"] is None


@pytest.mark.parametrize("ok", [0.0, 0, 7.5, float(10 ** 6)])
def test_an_in_range_fog_clock_still_counts(ok):
    assert g242.MAX_CLOCK_S == 10 ** 6
    res = g242.grade_fog([_vs({"Ahri": _alive(missing=ok)})])
    assert res["verdict"] == "FEED_LIVE" and res["numeric_missing"] == 1
    assert g242.grade_shadow([_hit(game_time_s=ok)], _SINCE)["first_macro"]["game_time_s"] == ok


@pytest.mark.parametrize("liveness", ["absent", "false", 0, None, []])
def test_only_an_explicitly_alive_row_proves_the_fog_clock(liveness):
    # S144-T-2491: a row with no is_dead (or a non-bool one) read as ALIVE and
    # graded FEED_LIVE; the tracker always writes a bool (core/vision_tracker.py).
    row = _alive()
    if liveness == "absent":
        del row["is_dead"]
    else:
        row["is_dead"] = liveness
    res = g242.grade_fog([_vs({"Ahri": row})])
    assert res["verdict"] == "FEED_DEAD" and res["numeric_missing"] == 0


@pytest.mark.parametrize("champ", ["Kai'Sa", "Nunu & Willump", "Dr. Mundo", "Ahri"])
def test_real_champion_names_are_printed(champ):
    res = g242.grade_fog([_vs({"x": _alive(champ, 9.0), "y": _alive("Garen", 9.0)})])
    assert res["champions_mia"] == [champ, "Garen"]


@pytest.mark.parametrize(("junk", "shown"), [
    ("Someone#EUW1", "<str>"), (_CJK, "<str>"), ("x" * 65, "<str>"),
    ("<script>", "<str>"), ({"summoner_name": "Someone#EUW1"}, "<dict>"),
    (["Ahri"], "<list>"), (12345, "<int>"), (None, "?"), ("", "?"),
])
def test_a_junk_champion_is_shown_by_type_never_echoed(junk, shown):
    # S144-T-2492: str() echoed any value - a Riot-ID-shaped string (RM-906),
    # a dict repr, any size and any script.
    res = g242.grade_fog([_vs({"x": _alive(junk, 9.0)})])
    assert res["champions_mia"] == [shown]
    assert "Someone" not in json.dumps(res)


@pytest.mark.parametrize(("junk", "shown"), [
    ("Someone#EUW1", "<str>"), (["CLASSIC"], "<list>"), (5, "<int>"),
    (_CJK, "<str>"), ("x" * 65, "<str>"), (None, ""), ("aram", "ARAM"),
])
def test_a_skipped_mode_is_shown_by_type_never_echoed(junk, shown):
    res = g242.grade_fog([{"game_mode": junk, "enemies": {"Ahri": _alive()}}])
    assert res["verdict"] == "NOT_SR" and res["skipped_modes"] == [shown]


def test_a_lowercase_sr_mode_still_counts_like_production():
    # core/sr_aram_worker.py upper-cases the wire value before its SR test.
    assert g242.grade_fog([_vs({"Ahri": _alive()}, mode="classic")])["verdict"] == "FEED_LIVE"


@pytest.mark.parametrize(("line", "shown"), [
    ("2 missing - group", "2 missing - group"),
    ("Dragon in 0:45 - 2 missing, group/ward", "Dragon in 0:45 - 2 missing, group/ward"),
    ("a" * 200, "a" * 120),
    ("ping Someone#EUW1", "<str>"), (_CJK, "<str>"),
    ({"x": "Someone#EUW1"}, "<dict>"), (["a"], "<list>"), (None, ""),
])
def test_the_first_macro_line_is_printable_ascii_or_a_type_tag(line, shown):
    rec = _hit()
    rec["callouts"][0]["line"] = line
    res = g242.grade_shadow([rec], _SINCE)
    assert res["first_macro"]["line"] == shown


def test_a_junk_dmz_path_or_ring_list_is_not_a_render():
    # S144-T-2493: any 2-item list read as a DMZ path and any non-empty list as
    # MIA rings; field_dmz emits [[x, y], ...] and mia_reachability dict rings.
    for path in (["a", "b"], [[0.1], [0.2]], [[0.1, "y"], [0.2, 0.3]],
                 [[0.1, float("nan")], [0.2, 0.3]], [[True, 0.1], [0.2, 0.3]],
                 [[0.1, 0.2, 0.3], [0.2, 0.3]]):
        res = g242.grade_states([_state(_head_zoi(dmz={"path": path}))])
        assert res["dmz"] == "DMZ_DEGENERATE", path
    good = g242.grade_states([_state(_head_zoi(dmz={"path": [[0.1, 0.9], (0.9, 0.1)]}))])
    assert good["dmz"] == "DMZ_PRESENT"
    res = g242.grade_states([_state(_head_zoi(mia={"rings": [None, "x", 3], "count": 3}))])
    assert res["mia"] == "MIA_EMPTY" and res["mia_rings_max"] == 0
    res = g242.grade_states([_state(_head_zoi(mia={"rings": [{"cx": 0.1}, None], "count": 2}))])
    assert res["mia"] == "MIA_RINGS" and res["mia_rings_max"] == 1


def _deep(n=100000):
    return "[" * n + "]" * n


def test_a_deeply_nested_file_is_unreadable_exit_2(tmp_path, capsys):
    # S144-T-2494: RecursionError escaped main as a traceback (exit 1).
    deep = tmp_path / "deep.json"
    deep.write_text(_deep(), encoding="utf-8")
    assert g242.main(["fog", str(deep)]) == 2
    assert g242.main(["state", str(deep)]) == 2
    capsys.readouterr()


def test_a_deeply_nested_shadow_line_is_one_unparseable_line(tmp_path, capsys):
    log = tmp_path / "shadow.jsonl"
    log.write_text(_deep() + "\n" + json.dumps(_hit()) + "\n", encoding="utf-8")
    assert g242.main(["shadow", str(log), "--since", "2026-01-02T18:00:00+00:00"]) == 0
    capsys.readouterr()


def test_a_utf8_bom_copy_is_read(tmp_path, capsys):
    # S144-T-2495: a PowerShell 5.1 save carries a BOM; the JSON copy was
    # "unreadable" and the shadow log silently lost its first record.
    vs = tmp_path / "vs.json"
    vs.write_bytes(b"\xef\xbb\xbf" + json.dumps(_vs({"Ahri": _alive()})).encode("ascii"))
    assert g242.main(["fog", str(vs)]) == 0
    log = tmp_path / "shadow.jsonl"
    log.write_bytes(b"\xef\xbb\xbf" + json.dumps(_hit()).encode("ascii") + b"\n")
    assert g242.main(["shadow", str(log), "--since", "2026-01-02T18:00:00+00:00"]) == 0
    capsys.readouterr()


def test_a_record_ends_only_at_a_line_feed(tmp_path):
    # A raw CR is JSON whitespace; the universal-newline reader split the record there.
    log = tmp_path / "shadow.jsonl"
    body = json.dumps(_hit()).replace(', "mode"', ',\r"mode"', 1)
    log.write_bytes(body.encode("ascii") + b"\r\n")
    rows = g242._read_jsonl(log)
    assert len(rows) == 1 and rows[0]["mode"] == "sr"


@pytest.mark.parametrize("argv", [
    [], ["nope"], ["fog"], ["shadow", "x.jsonl"],
    ["shadow", "x.jsonl", "--since", "not a time"],
    ["shadow", "x.jsonl", "--since", "2026-01-02T18:00:00+00:00", "--until", "2026-01-02T18:00:00"],
    ["shadow", "x.jsonl", "--since", "2026-01-02T18:00:00+00:00", "--until", "2026-01-02T17:59:59+00:00"],
])
def test_a_usage_error_is_refused_exit_4_never_the_unreadable_code(argv, capsys):
    # S144-T-2496: argparse exits 2, which is this tool's "input unreadable" code.
    assert g242.main(argv) == 4
    capsys.readouterr()


def test_help_still_exits_0(capsys):
    assert g242.main(["--help"]) == 0
    capsys.readouterr()


def test_grade_shadow_refuses_a_naive_or_inverted_window():
    with pytest.raises(ValueError, match="UTC offset"):
        g242.grade_shadow([_hit()], datetime(2026, 1, 2, 18, 0))
    with pytest.raises(ValueError, match="UTC offset"):
        g242.grade_shadow([_hit()], _SINCE, datetime(2026, 1, 2, 19, 0))
    with pytest.raises(ValueError, match="--until is before --since"):
        g242.grade_shadow([_hit()], _SINCE, datetime(2026, 1, 2, 17, 0, tzinfo=timezone.utc))
    with pytest.raises(ValueError, match="UTC offset"):
        g242.grade_shadow([_hit()], "2026-01-02T18:00:00+00:00")
    assert g242.grade_shadow([_hit()], _SINCE, _SINCE.replace(minute=5))["verdict"] == "MACRO_SEEN"


def _run_cli(*args):
    import os
    import subprocess
    import sys
    env = dict(os.environ, PYTHONIOENCODING="cp1252:strict")
    return subprocess.run(
        [sys.executable, *args], cwd=ROOT, env=env, capture_output=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False, timeout=120,
    )


def test_text_report_survives_a_cp1252_console_and_python_oo(tmp_path):
    # The text report printed raw values (UnicodeEncodeError, exit 1, on a
    # cp1252 console); __doc__.split raised AttributeError under python -OO.
    vs = tmp_path / "vs.json"
    vs.write_text(json.dumps(_vs({"x": _alive(_CJK), "y": _alive("Ahri")}), ensure_ascii=False),
                  encoding="utf-8")
    for pre in ([], ["-OO"]):
        out = _run_cli(*pre, "tools/gated_g242_zoi_check.py", "fog", str(vs))
        assert out.returncode == 0, out.stderr
        out.stdout.decode("ascii")
        assert b"champions_mia: ['<str>', 'Ahri']" in out.stdout


@pytest.mark.parametrize("rel", ["tools/gated_g242_zoi_check.py",
                                 "tests/test_gated_g242_zoi_check.py"])
def test_files_are_ascii_lf(rel):
    data = (ROOT / rel).read_bytes()
    assert b"\r" not in data
    data.decode("ascii")


def test_line_re_accepts_exactly_printable_ascii_minus_hash_and_angles():
    refused = set("#<>")
    for cp in range(0x300):
        ch = chr(cp)
        want = 0x20 <= cp <= 0x7E and ch not in refused
        assert bool(g242._LINE_RE.fullmatch(ch)) is want, hex(cp)
        assert g242._line(ch) == (ch if want else "<str>"), hex(cp)
    assert g242._line("a" * 121) == "a" * 120
    assert g242._line("a#b") == "<str>"
