"""S144-P-1318 and S144-P-1319: two more readers of a file a person saves by hand.

S144-P-1318: the operator corrects a 101.qq.com hero id in
``data/external/101qq_hero_id_map.json``. Saved by Notepad or Windows
PowerShell 5.1 with a byte order mark, the file was ignored and nothing said so.

S144-P-1319: the LX-06 event-stream tool refused a capture or final file that
PowerShell 5.1 redirected, and JSON nested too deep raised out of the grader and
out of the recorder, which would have ended a capture in the middle of a game.

Contract: a BOM-marked file reads as its plain UTF-8 twin, and a file that
exists but cannot be read is named, never dropped in silence or raised.
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tools import (
    compare_101qq_vs_ddragon as compare,
    gated_lx06_events_check as lx06,
)

ROOT = Path(__file__).resolve().parent.parent
TOO_DEEP = "[" * 200_000

ENCODINGS = {
    "utf8": lambda t: t.encode("utf-8"),
    "utf8-bom": lambda t: b"\xef\xbb\xbf" + t.encode("utf-8"),
    "utf16-le": lambda t: b"\xff\xfe" + t.encode("utf-16-le"),
    "utf16-be": lambda t: b"\xfe\xff" + t.encode("utf-16-be"),
}
DAMAGED = {
    "bad-byte": b'{"a": "\xff"}',
    "utf16-cut": b"\xff\xfe" + "{}".encode("utf-16-le")[:-1],
    "not-json": b"not json",
    "too-deep": TOO_DEEP.encode("ascii"),
    "not-an-object": b'["1", "Annie"]',
}


# --- S144-P-1318: the operator override -----------------------------------------------

@pytest.fixture
def override(tmp_path, monkeypatch) -> Path:
    path = tmp_path / "101qq_hero_id_map.json"
    monkeypatch.setattr(compare, "_OPERATOR_OVERRIDE", path)
    return path


@pytest.mark.parametrize("enc", sorted(ENCODINGS))
def test_a_hand_saved_override_is_loaded(enc, override, capsys):
    # The name is not ASCII, so a wrong decode cannot pass for the right one.
    override.write_bytes(ENCODINGS[enc]('{"9999": "Caf\u00e9"}\r\n'))
    assert compare.load_override() == {"9999": "Caf\u00e9"}
    assert capsys.readouterr().err == ""


def test_an_absent_override_is_silent(override, capsys):
    assert compare.load_override() == {}
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize("body", sorted(DAMAGED))
def test_an_unreadable_override_is_named_on_one_line(body, override, capsys):
    override.write_bytes(DAMAGED[body])
    assert compare.load_override() == {}
    out = capsys.readouterr()
    assert not out.out
    assert out.err.startswith("WARNING: override file ignored: 101qq_hero_id_map.json: ")
    assert out.err.count("\n") == 1 and out.err.endswith("\n")


def test_an_override_path_that_is_a_directory_is_named(override, capsys):
    override.mkdir()
    assert compare.load_override() == {}
    assert capsys.readouterr().err.startswith("WARNING: override file ignored: ")


def test_a_utf16_override_reaches_the_summary_and_the_map(override, tmp_path, capsys):
    override.write_bytes(ENCODINGS["utf16-le"]('{"9999": "Ashe"}'))
    capture = tmp_path / "capture.json"
    capture.write_bytes(b'{"9999": {}}')
    out_path = tmp_path / "id_map.json"
    assert compare.main(["--json", str(capture), "--out", str(out_path)]) == 0
    assert json.loads(out_path.read_text(encoding="utf-8")) == {"9999": "Ashe"}
    assert '"override_loaded": true' in capsys.readouterr().out


# --- S144-P-1319: the LX-06 grader ----------------------------------------------------

ROWS = [
    {"t": "meta", "base": "caf\u00e9"},
    {"t": "conn", "conn": 1, "last_event_id": None, "status": 200, "ctype": "text/event-stream"},
    {"t": "frame", "conn": 1, "id": 10, "data": {"kind": "hello", "head": 10}},
    {"t": "frame", "conn": 1, "id": 11,
     "data": {"kind": "level_up", "id": 11, "champion": "Lux", "from": 5, "to": 6, "game_time": 90.0}},
    {"t": "end", "conn": 1, "reason": "deadline", "dur_s": 1.0},
]
CAPTURE = "".join(json.dumps(r, ensure_ascii=False) + "\r\n" for r in ROWS)
FINAL = json.dumps({"gameData": {"gameTime": 200.0}, "events": {"Events": []}, "note": "caf\u00e9",
                    "allPlayers": [{"championName": "Lux", "level": 6}]}, ensure_ascii=False)


def _check_argv(tmp_path: Path, capture: bytes, final: bytes) -> list[str]:
    cap, fin = tmp_path / "lx06.jsonl", tmp_path / "final.json"
    cap.write_bytes(capture)
    fin.write_bytes(final)
    return ["check", str(cap), "--final", str(fin), "--json"]


@pytest.mark.parametrize("enc", sorted(ENCODINGS))
def test_a_bom_capture_and_final_grade_as_their_utf8_twins(enc, tmp_path, capsys):
    encode = ENCODINGS[enc]
    assert lx06.main(_check_argv(tmp_path, encode(CAPTURE), encode(FINAL))) == 0
    out = capsys.readouterr()
    graded = json.loads(out.out)
    assert graded["bases"] == ["caf\u00e9"] and graded["kinds"] == {"level_up": 1}
    assert graded["stream_ok"] is True and graded["final"]["ok"] is True
    assert not out.err


@pytest.mark.parametrize("body", sorted(DAMAGED))
@pytest.mark.parametrize("damaged", ["capture", "final"])
def test_a_damaged_capture_or_final_is_exit_2(damaged, body, tmp_path, capsys):
    files = {"capture": CAPTURE.encode("utf-8"), "final": FINAL.encode("utf-8"), damaged: DAMAGED[body]}
    assert lx06.main(_check_argv(tmp_path, files["capture"], files["final"])) == 2
    out = capsys.readouterr()
    assert not out.out and out.err.startswith(f"unreadable {damaged}: ")


def test_a_too_deep_capture_line_is_named_by_number(tmp_path):
    path = tmp_path / "lx06.jsonl"
    path.write_bytes((CAPTURE + TOO_DEEP).encode("utf-8"))
    with pytest.raises(ValueError, match=r"^line 6: not JSON$"):
        lx06.load_capture(path)


def test_the_script_form_grades_a_utf16_capture(tmp_path):
    argv = _check_argv(tmp_path, ENCODINGS["utf16-le"](CAPTURE), ENCODINGS["utf16-le"](FINAL))
    proc = subprocess.run([sys.executable, str(ROOT / "tools" / "gated_lx06_events_check.py"), *argv],
                          capture_output=True, timeout=120, cwd=tmp_path, check=False)
    assert (proc.returncode, proc.stderr) == (0, b"")
    assert json.loads(proc.stdout)["stream_ok"] is True


# --- S144-P-1319: the LX-06 recorder --------------------------------------------------

class _Body:
    """A 200 response: ``read`` for a JSON GET, ``fp`` for the event stream."""

    status = 200

    def __init__(self, raw: bytes) -> None:
        self._raw = raw
        self._lines = iter(raw.splitlines(keepends=True))
        self.fp = self

    def getheader(self, name: str) -> str | None:
        return "text/event-stream" if name == "Content-Type" else None

    def read(self) -> bytes:
        return self._raw

    def readline(self) -> bytes:
        return next(self._lines, b"")

    def close(self) -> None:
        pass


def test_a_too_deep_body_reads_as_no_body(monkeypatch):
    body = _Body(TOO_DEEP.encode("ascii"))
    monkeypatch.setattr(lx06, "_connect", lambda url, headers, timeout: (body, body))
    assert lx06._get_json("http://rc-host/api/state") == (200, None)


def test_a_too_deep_frame_is_recorded_as_unparsed_and_the_capture_goes_on(tmp_path):
    stream = (f"id: 1\ndata: {TOO_DEEP}\n\n"
              'id: 2\ndata: {"kind": "death", "id": 2}\n\n').encode("ascii")

    def connect(url: str, headers: dict, timeout: float) -> tuple[_Body, _Body]:
        body = _Body(stream)
        return body, body

    out = tmp_path / "lx06.jsonl"
    lx06.record(out, minutes=0.2 / 60.0, connect=connect, sleep=lambda _s: time.sleep(0.25))
    frames = [r for r in lx06.load_capture(out) if r["t"] == "frame"]
    assert [(f["id"], f["data"]["kind"]) for f in frames[:2]] == [(1, "unparsed"), (2, "death")]
