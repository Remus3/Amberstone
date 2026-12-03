"""True-audit s144 cycle 445: tools/liveclient_shape_audit.py hardening.

S144-T-1609..1615. Each test pins one measured weakness of the RM-601 Live
Client shape audit (the module docstring says it re-parses locally captured
``/liveclientdata/allgamedata`` payloads and prints three report lists; it is
read by tools/gated_lx02_payload_check.py, which calls ``audit``):

* 1609 - a capture nested deeper than ``json`` can parse raised an uncaught
  RecursionError out of ``load_payloads``, so one junk file in a capture
  directory killed the whole run.
* 1610 - ``_walk`` recursed once per nesting level, so a payload ``json``
  parsed fine (depth 3000) still raised RecursionError inside ``audit``.
* 1611 - any JSON object counted as a payload: a relay wrapper whose
  ``data`` is null, ``{}`` or a side file in the capture directory inflated
  the payload count and filled "Keys nothing in RC reads" with its keys.
* 1612 - report rows carried payload text verbatim, so a non-ASCII event
  name or example crashed ``print`` on a non-UTF-8 stdout (rc 1, traceback,
  no report at all).
* 1613 - a mismatch example printed the whole value: ``allPlayers`` sent as
  an object dumped every player row (riot ids included) onto one line.
* 1614 - NaN / Infinity (``json`` accepts both, and ``1e400`` parses to
  inf) passed as a valid "number", hiding a wire value no JSON encoder
  produces.
* 1615 - unreadable captures were skipped silently, so "over N payload(s)"
  never said that K files were dropped; a capture of any size was read whole.

Fixtures here are synthetic and name-scrubbed (SyntheticN#TST).
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tools import liveclient_shape_audit as audit_tool

_ROOT = Path(__file__).resolve().parent.parent
_TOOL = _ROOT / "tools" / "liveclient_shape_audit.py"


def _payload() -> dict:
    return {
        "activePlayer": {"level": 3, "currentGold": 500.0,
                         "summonerName": "Synthetic1#TST"},
        "allPlayers": [
            {"championName": "Ahri", "team": "ORDER", "level": 3,
             "isDead": False, "respawnTimer": 0.0, "riotId": "Synthetic1#TST",
             "items": [], "scores": {"kills": 0, "deaths": 0, "assists": 0,
                                     "creepScore": 10, "wardScore": 0.0}},
            {"championName": "Lux", "team": "CHAOS", "level": 2,
             "isDead": False, "respawnTimer": 0.0, "riotId": "Synthetic2#TST",
             "items": [], "scores": {"kills": 0, "deaths": 0, "assists": 0,
                                     "creepScore": 8, "wardScore": 0.0}},
        ],
        "events": {"Events": [{"EventID": 0, "EventName": "GameStart",
                               "EventTime": 0.0}]},
        "gameData": {"gameTime": 120.0, "gameMode": "CLASSIC",
                     "mapNumber": 11},
    }


def _nested(depth: int) -> str:
    return '{"gameData": {"gameMode": "CLASSIC", "S144tDeepKey": ' + "[" * depth \
        + "]" * depth + "}}"


def _run_cli(path: Path, env_extra: dict | None = None):
    env = dict(os.environ)
    env.update(env_extra or {})
    return subprocess.run(
        [sys.executable, str(_TOOL), str(path)], capture_output=True,
        timeout=120, cwd=str(_ROOT), env=env, check=False)


# -- S144-T-1609: an over-deep capture is skipped, never a crash -------------

def test_1609_over_deep_capture_is_skipped_and_the_rest_still_load(tmp_path):
    (tmp_path / "a_deep.json").write_text(_nested(200000), encoding="utf-8")
    (tmp_path / "b_ok.json").write_text(json.dumps(_payload()),
                                        encoding="utf-8")
    skipped: list = []
    out = audit_tool.load_payloads(tmp_path, skipped=skipped)
    assert len(out) == 1
    assert [name for name, _ in skipped] == ["a_deep.json"]


# -- S144-T-1610: the walk is iterative -----------------------------------------

def test_1610_payload_json_parses_is_walked_without_recursion_error():
    pl = json.loads(_nested(5000))
    rep = audit_tool.audit([pl])
    assert "gameData.S144tDeepKey" in rep["unread_keys"]


def test_1610_walk_order_and_paths_are_unchanged():
    sink: list = []
    audit_tool._walk({"a": {"b": [{"c": 1}, {"d": 2}]}, "e": {"0": {"f": 3}},
                      "_skip": 9}, "", sink)
    assert [(p, k) for p, k, _ in sink] == [
        ("a", "a"), ("a.b", "b"), ("a.b[].c", "c"), ("a.b[].d", "d"),
        ("e", "e"), ("e[].f", "f")]


# -- S144-T-1611: only allgamedata-shaped objects are payloads ---------------

@pytest.mark.parametrize("obj", [
    {"data": None, "ts": 5},
    {},
    {"ts": 5, "data": {"unrelated": 1}},
    {"note": "side file"},
    [_payload()],
])
def test_1611_non_allgamedata_json_is_not_a_payload(tmp_path, obj):
    f = tmp_path / "x.json"
    f.write_text(json.dumps(obj), encoding="utf-8")
    skipped: list = []
    assert audit_tool.load_payloads(f, skipped=skipped) == []
    assert len(skipped) == 1


def test_1611_raw_and_wrapped_captures_still_load(tmp_path):
    (tmp_path / "a.json").write_text(json.dumps(_payload()), encoding="utf-8")
    (tmp_path / "b.json").write_text(json.dumps({"ts": 1, "data": _payload()}),
                                     encoding="utf-8")
    events_only = {"events": {"Events": []}}
    (tmp_path / "c.json").write_text(json.dumps(events_only), encoding="utf-8")
    out = audit_tool.load_payloads(tmp_path)
    assert len(out) == 3
    assert all("data" not in pl for pl in out)


def test_1611_cli_payload_count_excludes_a_null_relay_wrapper(tmp_path):
    (tmp_path / "a.json").write_text(json.dumps(_payload()), encoding="utf-8")
    (tmp_path / "b.json").write_text(json.dumps({"data": None, "ts": 5}),
                                     encoding="utf-8")
    proc = _run_cli(tmp_path)
    assert proc.returncode == 0, proc.stderr
    out = proc.stdout.decode("ascii")
    assert "over 1 payload(s)" in out
    assert "  ts\n" not in out and "  data\n" not in out


# -- S144-T-1612: the report is ASCII whatever the payload carries -----------

def _non_ascii_payload() -> dict:
    pl = _payload()
    pl["events"]["Events"].append(
        {"EventID": 1, "EventName": "\u00c9v\uc774", "EventTime": 1.0})
    pl["gameData"]["gameMode"] = ["\uc774\ub984"]
    pl["gameData"]["\u00fcberKey"] = 1
    return pl


def test_1612_format_report_is_ascii_for_non_ascii_payload_text():
    rep = audit_tool.audit([_non_ascii_payload()])
    text = audit_tool.format_report(rep, 1)
    assert text.isascii()
    assert "\\xc9v\\uc774" in text
    assert "gameData.\\xfcberKey" in text


def test_1612_cli_survives_a_strict_ascii_stdout(tmp_path):
    f = tmp_path / "u.json"
    f.write_text(json.dumps(_non_ascii_payload()), encoding="utf-8")
    proc = _run_cli(f, {"PYTHONIOENCODING": "ascii:strict"})
    assert proc.returncode == 0, proc.stderr.decode("ascii", "replace")
    assert b"Traceback" not in proc.stderr
    assert b"over 1 payload(s)" in proc.stdout


# -- S144-T-1613: mismatch examples are bounded and name-free ----------------

def test_1613_container_example_is_a_shape_summary_not_the_rows():
    pl = _payload()
    pl["allPlayers"] = {p["riotId"]: p for p in pl["allPlayers"]}
    rep = audit_tool.audit([pl])
    rows = [r for r in rep["type_mismatches"] if r.startswith("allPlayers:")]
    assert rows == ["allPlayers: expected list, got object (e.g. <object, 2 keys>)"]
    assert "Synthetic" not in "\n".join(rep["type_mismatches"])


def test_1613_long_scalar_example_is_truncated():
    pl = _payload()
    pl["gameData"]["mapNumber"] = "z" * 5000
    rep = audit_tool.audit([pl])
    row = next(r for r in rep["type_mismatches"]
           if r.startswith("gameData.mapNumber:"))
    assert len(row) < 160
    assert row.split(" (e.g. ")[0] == "gameData.mapNumber: expected int, got str"


# -- S144-T-1614: non-finite numbers are a mismatch --------------------------

@pytest.mark.parametrize("raw", ["NaN", "Infinity", "-Infinity", "1e400"])
def test_1614_non_finite_number_is_reported(tmp_path, raw):
    text = json.dumps(_payload()).replace('"gameTime": 120.0',
                                          '"gameTime": ' + raw)
    f = tmp_path / "n.json"
    f.write_text(text, encoding="utf-8")
    rep = audit_tool.audit(audit_tool.load_payloads(f))
    assert any(r.startswith("gameData.gameTime: expected number, got nonfinite")
               for r in rep["type_mismatches"]), rep["type_mismatches"]


def test_1614_finite_float_and_int_still_pass_as_number():
    pl = _payload()
    pl["gameData"]["gameTime"] = 7
    rep = audit_tool.audit([pl])
    assert not [r for r in rep["type_mismatches"] if "gameTime" in r]


# -- S144-T-1615: skipped captures are named; oversize is skipped ------------

def test_1615_skipped_captures_are_named_on_stderr(tmp_path):
    (tmp_path / "a.json").write_text(json.dumps(_payload()), encoding="utf-8")
    (tmp_path / "b.json").write_text("{not json", encoding="utf-8")
    (tmp_path / "c.json").mkdir()
    proc = _run_cli(tmp_path)
    assert proc.returncode == 0
    err = proc.stderr.decode("ascii")
    assert "skipped 2 capture(s)" in err
    assert "b.json (not JSON)" in err
    assert "c.json (unreadable)" in err
    assert b"over 1 payload(s)" in proc.stdout


def test_1615_oversize_capture_is_skipped_unread(tmp_path, monkeypatch):
    f = tmp_path / "big.json"
    f.write_text(json.dumps(_payload()), encoding="utf-8")
    monkeypatch.setattr(audit_tool, "MAX_CAPTURE_BYTES", 16)
    skipped: list = []
    assert audit_tool.load_payloads(f, skipped=skipped) == []
    assert skipped == [("big.json", "too large")]


def test_1615_load_payloads_default_signature_still_works(tmp_path):
    f = tmp_path / "a.json"
    f.write_text(json.dumps(_payload()), encoding="utf-8")
    assert len(audit_tool.load_payloads(f)) == 1
    assert audit_tool.load_payloads(tmp_path / "missing.json") == []
