"""S144-P-1312: three more gated tools read a PowerShell 5.1 redirect.

The recipes save ``/api/state`` or a snapshot with ``>``, which Windows
PowerShell 5.1 writes as UTF-16 LE with a BOM. The G7-04 census graded such a
file as NO GAME with no error, the G1-07 read-back refused it, and the TFT-15
``diff`` ended in a traceback.

Contract: a BOM-marked file reads exactly as its plain UTF-8 twin, and a file
that cannot be read is named, never graded.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from tools import (
    gated_g704_st_census as g704,
    gated_rm881_duo_lobby as rm881,
    gated_tft15_planner as tft15,
)

REPO = Path(__file__).resolve().parent.parent
CENSUS = {"rows": {"st-level": ["level"], "st-cc": ["cc_score_summary"]}, "row_count": 2,
          "keys": ["cc_score_summary", "level"], "html_only": [], "js_only": []}
DB = {"live_streamed_matches": 1, "first": "a", "last": "b", "unmapped": [], "keys": {}}
STATE = {"mode_key": "sr", "liveclient": {"game_time_s": 950}, "coach": {"level": 11}}
LOBBY = {"lcu": {"phase": "Lobby", "lobby": {"party_size": 2, "queue_id": 420}}}
TRACE = ('12:00:03.000 DEBUG    rc.x                 [_handler.py:1] 127.0.0.1 '
         'HTTP "GET /api/duo-synergy?my_role=bot&top_n=4 HTTP/1.1" 200 -\n')

ENCODINGS = {
    "utf16-le": lambda t: b"\xff\xfe" + t.encode("utf-16-le"),
    "utf16-be": lambda t: b"\xfe\xff" + t.encode("utf-16-be"),
    "utf8-bom": lambda t: b"\xef\xbb\xbf" + t.encode("utf-8"),
}
DAMAGED = {
    "bad-byte": (b'{"a": "\xff"}', "UnicodeDecodeError"),
    "utf16-cut-mid-unit": (b"\xff\xfe" + "{}".encode("utf-16-le")[:-1], "UnicodeDecodeError"),
    "not-json": (b"not json", "JSONDecodeError"),
    "too-deep": (b"[" * 200_000, "RecursionError"),
    "missing": (None, "FileNotFoundError"),
}


def _snap(unit: str, read_ts: float, events: list[dict]) -> dict:
    team = {"units": [unit], "unit_count": 1, "digest": unit}
    return {"read_at": "x", "read_ts": read_ts, "gameflow_phase": "InProgress",
            "planner": {"dirty_shape": "by_set",
                        "sets": {"TFTSet18": {"team_count": 1, "teams": {"k": team}}}},
            "log": {"events": events}}


BEFORE = _snap("UnitA", 100.0, [])
AFTER = _snap("UnitB", 200.0, [{"kind": "data_received", "ts": 150.0}])


@pytest.fixture(autouse=True)
def _synthetic_inputs(monkeypatch):
    # The source map and the store are not under test; read_at is a wall clock.
    monkeypatch.setattr(g704, "census", lambda: CENSUS)
    monkeypatch.setattr(g704, "db_census", lambda *_a: DB)
    monkeypatch.setattr(tft15, "_now_iso", lambda: "now")


def _write(path: Path, body: bytes | None) -> Path:
    path.unlink(missing_ok=True)
    if body is not None:
        path.write_bytes(body)
    return path


def _g704(tmp_path: Path, body: bytes | None, *extra: str) -> int:
    path = _write(tmp_path / "state.json", body)
    return g704.main(["--data-root", str(tmp_path), "--state", str(path), *extra])


def _rm881(tmp_path: Path, body: bytes | None) -> int:
    path = _write(tmp_path / "lobby.json", body)
    log = tmp_path / "day.log"
    log.write_text(TRACE, encoding="utf-8")
    return rm881.main(["--state", str(path), "--since", "12:00:00", "--until", "12:00:10",
                       "--log", str(log)])


def _tft15(tmp_path: Path, before: bytes | None, after: bytes | None, *extra: str) -> int:
    return tft15.main(["diff", str(_write(tmp_path / "b.json", before)),
                       str(_write(tmp_path / "a.json", after)),
                       "--direction", "lcu-to-game", *extra])


def _utf8(obj: object) -> bytes:
    return json.dumps(obj).encode("utf-8")


@pytest.mark.parametrize("enc", sorted(ENCODINGS))
@pytest.mark.parametrize("tool", ["g704", "rm881", "tft15"])
def test_a_bom_file_reads_as_its_utf8_twin(tool, enc, tmp_path, capsys):
    def run(encode) -> tuple[int, str, str]:
        if tool == "g704":
            code = _g704(tmp_path, encode(json.dumps(STATE) + "\r\n"), "--json")
        elif tool == "rm881":
            code = _rm881(tmp_path, encode(json.dumps(LOBBY) + "\r\n"))
        else:
            code = _tft15(tmp_path, encode(json.dumps(BEFORE, indent=2) + "\r\n"),
                          encode(json.dumps(AFTER, indent=2) + "\r\n"), "--json")
        out = capsys.readouterr()
        return code, out.out, out.err

    twin = run(lambda t: t.encode("utf-8"))
    assert twin[0] == 0, "the UTF-8 twin must be a success, or equality proves nothing"
    assert run(ENCODINGS[enc]) == twin


@pytest.mark.parametrize("damage", sorted(DAMAGED))
def test_g704_names_an_unreadable_state_file_and_grades_nothing(damage, tmp_path, capsys):
    body, name = DAMAGED[damage]
    assert _g704(tmp_path, body) == 2, "1 means the sample held no game; there was no sample"
    out = capsys.readouterr().out
    assert f"state: NO SAMPLE - {name}" in out
    assert "in_game" not in out and "DASH" not in out
    assert _g704(tmp_path, body, "--json") == 2
    got = json.loads(capsys.readouterr().out)
    assert got["state_error"] == name and "state" not in got


def test_g704_names_a_state_file_that_is_not_an_object(tmp_path, capsys):
    assert _g704(tmp_path, b"[1]") == 2
    assert "state: NO SAMPLE - not a JSON object" in capsys.readouterr().out


def test_g704_names_a_dashboard_that_did_not_answer(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(g704, "fetch_state", lambda: None)
    assert g704.main(["--data-root", str(tmp_path), "--live"]) == 2
    assert "state: NO SAMPLE - no /api/state answer" in capsys.readouterr().out


def test_g704_still_reports_a_readable_sample_with_no_game_as_1(tmp_path, capsys):
    assert _g704(tmp_path, _utf8({"mode_key": "client", "liveclient": {}})) == 1
    assert "state: in_game False mode client" in capsys.readouterr().out


@pytest.mark.parametrize("damage", sorted(DAMAGED))
def test_rm881_refuses_an_unreadable_state_file(damage, tmp_path, capsys):
    body, name = DAMAGED[damage]
    assert _rm881(tmp_path, body) == 1
    assert capsys.readouterr().out == f"lobby  NO_RESULT  cannot read input: {name}\n"


@pytest.mark.parametrize("damage", sorted(DAMAGED))
@pytest.mark.parametrize("side", ["before", "after"])
def test_tft15_diff_names_an_unreadable_snapshot_in_one_line(side, damage, tmp_path, capsys):
    body, name = DAMAGED[damage]
    pair = (body, _utf8(AFTER)) if side == "before" else (_utf8(BEFORE), body)
    assert _tft15(tmp_path, *pair) == 1
    out = capsys.readouterr()
    assert (out.out, out.err) == (f"diff: INCOMPLETE - {side} unreadable: {name}\n", "")


def test_tft15_diff_names_both_snapshots_and_keeps_the_json_shape(tmp_path, capsys):
    assert _tft15(tmp_path, b"[1]", None, "--json") == 1
    got = json.loads(capsys.readouterr().out)
    assert got["verdict"] == "INCOMPLETE" and got["mode"] == "diff"
    assert got["why"] == ("before unreadable: not a JSON object; "
                          "after unreadable: FileNotFoundError")


@pytest.mark.parametrize("tool", [
    "gated_g704_st_census", "gated_rm881_duo_lobby", "gated_tft15_planner",
])
def test_each_tool_still_starts_as_a_script(tool, tmp_path):
    # tmp_path as cwd keeps the repo root off sys.path, as in the recipes.
    res = subprocess.run([sys.executable, str(REPO / "tools" / f"{tool}.py"), "--help"],
                         cwd=tmp_path, capture_output=True, text=True, timeout=60, check=False,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert res.returncode == 0, res.stderr
