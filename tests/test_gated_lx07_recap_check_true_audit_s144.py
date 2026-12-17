"""s144 true-audit regressions for tools/gated_lx07_recap_check.py (S144-T-2135..2145).

Every payload is hand-built and name-scrubbed (RM-906): players are
``PlayerN#TST``. Helpers are the module's own test helpers, so the rows keep
the real writer's shape.
"""
from __future__ import annotations

import json
from pathlib import Path

from tests.test_gated_lx07_recap_check import _agd, _cap, _kill, _row, _write
from tools import gated_lx07_recap_check as lx07

CHAMPS = lx07.champion_keys()


def _log(*rows) -> dict:
    return {"exists": True, "lines": len(rows), "torn": 0, "rows": list(rows)}


def _problems(row, players=frozenset()) -> list:
    return lx07.grade_row(row, CHAMPS, set(players))["problems"]


def _contrib(**over) -> dict:
    return dict(_row()["contributors"][0], **over)


# S144-T-2135: a non-string champion read as its repr - ["Zed"] normalised to
# "zed" and passed names_only.
def test_non_string_champion_fails_names_only():
    for junk in (["Zed"], {"Zed": 1}, ("Zed",)):
        assert _problems(_row(contributors=[_contrib(champion=junk)])) == ["names_only"]
    assert _problems(_row()) == []


# S144-T-2136: dict KEYS were never scanned, so a player name used as a key
# anywhere in the row was not a leak.
def test_player_name_as_a_key_is_a_leak():
    players = {"playertwo"}
    top = dict(_row(), **{"PlayerTwo#TST": 1})
    assert _problems(top, players) == ["player_name_leak"]
    nested = _row(our_resists={"armor": 40.0, "mr": 30.0, "PlayerTwo": 1.0})
    assert _problems(nested, players) == ["player_name_leak"]
    # the writer's own key names never count, even for a player named like one
    assert _problems(_row(), {"mode", "shares", "physical", "armor", "role"}) == []


# S144-T-2137: free-text fields of a junk row (mode, basis, a contributor's
# champion / role) were echoed into the text and JSON output - a player name
# in any of them was PRINTED, against the module's RM-906 promise.
def test_junk_row_fields_are_never_echoed():
    leak = _contrib(champion="PlayerTwo#TST", role="PlayerThree", source="ds_burst",
                    split={"physical": 1.0, "magic": 0.0, "true": 0.0})
    rows = [_row(mode="PlayerTwo#TST", basis="PlayerTwo"),
            _row(contributors=[leak], basis="ds",
                 shares={"physical": 1.0, "magic": 0.0, "true": 0.0})]
    s = lx07.check(_log(*rows), champs=CHAMPS)
    for out in (lx07.render(s), json.dumps(s)):
        assert "PlayerTwo" not in out and "PlayerThree" not in out
    assert s["rows_verdict"] == "FAIL"
    assert "invalid" in s["per_mode"]
    assert s["per_mode"]["invalid"]["basis"] == {"invalid": 1}
    div = s["per_mode"]["SR"]["divergent"]
    assert div and div[0]["champion"] is None and div[0]["role"] is None


def test_valid_divergent_contributor_keeps_its_champion():
    c = _contrib(champion="Lux", source="ds_burst",
                 split={"physical": 1.0, "magic": 0.0, "true": 0.0})
    s = lx07.check(_log(_row(contributors=[c], basis="ds",
                             shares={"physical": 1.0, "magic": 0.0, "true": 0.0})),
                   champs=CHAMPS)
    div = s["per_mode"]["SR"]["divergent"]
    assert div[0]["champion"] == "Lux" and div[0]["role"] == "killer"


# S144-T-2138: an unknown (None) EventID on the wire joined a row with no
# event_id - MATCH on two unknowns - and a bool / float row id joined an int.
def test_unknown_event_id_never_joins(tmp_path):
    ev = dict(_kill(), EventID=None)
    row = _row(event_id=None, game_time_s=200.0, contributors=[], shares=None, basis="none")
    s = lx07.check(_log(row), _cap(tmp_path, _agd([ev])), champs=CHAMPS)
    assert s["join"]["deaths"][0]["recap_row"] is False
    assert s["join"]["join_verdict"] == "MISSING"


def test_bool_or_float_row_id_does_not_join_an_int(tmp_path):
    ev = dict(_kill(eid=1))
    loaded = _cap(tmp_path, _agd([ev]))
    for junk in (True, 1.0):
        row = _row(event_id=junk, game_time_s=200.0)
        s = lx07.check(_log(row), loaded, champs=CHAMPS)
        assert s["join"]["deaths"][0]["recap_row"] is False, junk
    s = lx07.check(_log(_row(event_id=1, game_time_s=200.0)), loaded, champs=CHAMPS)
    assert s["join"]["deaths"][0]["recap_row"] is True


# S144-T-2139: a non-finite or non-int wire EventID was printed raw, so
# --json emitted NaN (not JSON) and the text echoed any string it held.
def test_json_output_is_strict_on_a_nan_event_id(tmp_path, capsys):
    ev = dict(_kill(), EventID=float("nan"))
    d = tmp_path / "caps"
    d.mkdir()
    (d / "c.json").write_text(
        json.dumps({"ts": 1.0, "data": _agd([ev])}), encoding="utf-8")
    assert lx07.main(["--recaps", str(tmp_path / "none.jsonl"), "--captures", str(d),
                      "--json"]) == 0
    out = capsys.readouterr().out
    s = json.loads(out, parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c)))
    assert s["join"]["deaths"][0]["event_id"] is None
    ev = dict(_kill(), EventID="PlayerTwo#TST")
    s = lx07.check(_log(), _cap(tmp_path, _agd([ev]), name="c2.json"), champs=CHAMPS)
    assert "PlayerTwo" not in lx07.render(s)


# S144-T-2140: a capture whose allPlayers is not a list (an int) raised
# TypeError out of check() and killed the whole run.
def test_non_list_all_players_does_not_crash():
    for junk in (7, 1.5, True):
        p = _agd([_kill()])
        p["allPlayers"] = junk
        s = lx07.check(_log(), [(p, None, "x")], champs=CHAMPS)
        assert s["join"]["join_verdict"] in ("NO_RESULT", "MISSING", "TAP_BLIND")


# S144-T-2141: a row nested deeper than Python's recursion limit but within
# json's own (measured: 2000 levels parse on 3.14) raised RecursionError out
# of grade_row as soon as captures named a player.
def test_deeply_nested_row_is_torn_not_a_crash(tmp_path):
    path = tmp_path / "r.jsonl"
    deep = json.dumps(_row())[:-1] + ', "x": ' + "[" * 2000 + "]" * 2000 + "}"
    path.write_text(deep + "\n" + json.dumps(_row()) + "\n", encoding="utf-8")
    log = lx07.read_log(path)
    assert log["torn"] == 1 and len(log["rows"]) == 1
    big = dict(_row(), x=[[[["PlayerTwo"]]]])
    assert _problems(big, {"playertwo"}) == ["player_name_leak"]


# S144-T-2142: a row behind crash-left NUL padding (an append after a torn
# tail) was counted torn and lost; a row holding a raw U+2028 was split in two.
def test_nul_padded_row_is_recovered(tmp_path):
    path = tmp_path / "r.jsonl"
    path.write_bytes(b"\x00" * 16 + json.dumps(_row()).encode() + b"\n"
                     + json.dumps(_row(recorded_at=2000.0)).encode() + b"\n")
    log = lx07.read_log(path)
    assert log["torn"] == 0 and len(log["rows"]) == 2 and log["nul_padded"] == 1
    s = lx07.check(log, champs=CHAMPS)
    assert s["nul_padded_lines"] == 1
    assert "nul_padded=1" in lx07.render(s)


def test_nul_only_tail_is_not_a_line(tmp_path):
    path = tmp_path / "r.jsonl"
    path.write_bytes(json.dumps(_row()).encode() + b"\n" + b"\x00" * 32)
    log = lx07.read_log(path)
    assert log["lines"] == 1 and log["torn"] == 0 and log["nul_padded"] == 1


def test_line_separator_inside_a_row_does_not_split_it(tmp_path):
    path = tmp_path / "r.jsonl"
    path.write_text(json.dumps(_row(note="a\u2028b\x85c"), ensure_ascii=False) + "\n",
                    encoding="utf-8")
    log = lx07.read_log(path)
    assert log["lines"] == 1 and log["torn"] == 0 and len(log["rows"]) == 1


# S144-T-2143: --since after --until silently graded an empty window
# (NO_RESULT, exit 0), which reads as "the writer wrote nothing".
def test_inverted_window_exits_2(tmp_path, capsys):
    path = tmp_path / "r.jsonl"
    path.write_text(json.dumps(_row()) + "\n", encoding="utf-8")
    assert lx07.main(["--recaps", str(path), "--since", "10", "--until", "5"]) == 2
    assert "--since" in capsys.readouterr().err
    assert lx07.main(["--recaps", str(path), "--since", "5", "--until", "5"]) == 0


# S144-T-2144: a schema of true or 1.0 equalled ROW_SCHEMA (1) and passed.
def test_schema_must_be_the_writer_int():
    for junk in (True, 1.0, "1"):
        assert _problems(_row(schema=junk)) == ["schema"], junk
    assert _problems(_row(schema=1)) == []


# S144-T-2145: a DDragon mirror whose "data" is not an object raised
# AttributeError out of champion_keys; a non-string name read as its repr.
def test_champion_keys_tolerates_a_junk_mirror(tmp_path: Path):
    p = tmp_path / "d.json"
    for data in ([1, 2], "x", 5):
        p.write_text(json.dumps({"data": data}), encoding="utf-8")
        assert lx07.champion_keys(p) == set()
    p.write_text(json.dumps({"data": {"Zed": {"name": ["Lux"]}}}), encoding="utf-8")
    assert lx07.champion_keys(p) == {"zed"}
    p.write_text(json.dumps([1]), encoding="utf-8")
    assert lx07.champion_keys(p) == set()


def test_real_writer_row_still_matches(tmp_path):
    ev = _kill()
    payload = _agd([ev])
    path = _write(tmp_path, payload, ev)
    s = lx07.check(lx07.read_log(path), _cap(tmp_path, payload), champs=CHAMPS)
    assert s["rows_verdict"] == "PASS" and s["join"]["join_verdict"] == "MATCH"
    assert s["join"]["deaths"][0]["event_id"] == 5
