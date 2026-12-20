"""S144-P-1317: five more tools that read a capture a person saved by hand.

Windows PowerShell 5.1 writes a ``>`` redirect as UTF-16 LE with a BOM. The
G2-45 spawn-stream grader and both 101.qq.com tools refused such a file, the
probe with a traceback. The Live Client shape audit skipped it, and a UTF-8
file with a BOM too, and still exited 0. One too-deep line in a G5-06 or G3-12
sample file ended the grader in a traceback.

Contract: a BOM-marked file reads exactly as its plain UTF-8 twin, and a file
or line that cannot be read is named or dropped, never raised.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from tools import (
    compare_101qq_vs_ddragon as compare,
    gated_g245_spawn_stream as g245,
    gated_g312_aram_debounce_lag as g312,
    gated_g506_debounce_lag as g506,
    liveclient_shape_audit as shape,
    probe_101qq_hero_rank_double as probe,
)

ROOT = Path(__file__).resolve().parent.parent
TOO_DEEP = "[" * 200_000

ENCODINGS = {
    "utf16-le": lambda t: b"\xff\xfe" + t.encode("utf-16-le"),
    "utf16-be": lambda t: b"\xfe\xff" + t.encode("utf-16-be"),
    "utf8-bom": lambda t: b"\xef\xbb\xbf" + t.encode("utf-8"),
}

# The notes are not ASCII, so a wrong decode cannot pass for the right one.
STATE = {"mode_key": "sr", "hand_note": "caf\u00e9", "liveclient": {
    "game_time_s": 200.0,
    "minion_spawn_events": [{"spawn_at_s": 65.0}],
    "minion_events": [{"at_s": 65.0}],
}}
CAPTURE = {"activePlayer": {}, "allPlayers": [{"championName": "Ahri"}], "gameData": {},
           "events": {"Events": [{"EventID": 0, "EventName": "Caf\u00e9", "EventTime": 0.0}]}}
QQ_MAP = {"1": "Annie", "caf\u00e9": "x"}

CASES = {
    "g245": (g245, STATE, ["stream"]),
    "shape": (shape, CAPTURE, []),
    "compare": (compare, QQ_MAP, ["--json"]),
    "probe": (probe, QQ_MAP, ["--url", "https://example.test/x.json", "--json"]),
}


def _plain(text: str) -> bytes:
    return text.encode("utf-8")


def _argv(tmp_path: Path, name: str, body: bytes) -> list[str]:
    path = tmp_path / "capture.json"
    path.write_bytes(body)
    return [*CASES[name][2], str(path)]


def _text(name: str) -> str:
    return json.dumps(CASES[name][1], ensure_ascii=False) + "\r\n"


@pytest.mark.parametrize("enc", sorted(ENCODINGS))
@pytest.mark.parametrize("name", sorted(CASES))
def test_a_bom_file_reads_as_its_utf8_twin(name, enc, tmp_path, capsys):
    def result(encode) -> tuple[int, str, str]:
        code = CASES[name][0].main(_argv(tmp_path, name, encode(_text(name))))
        out = capsys.readouterr()
        return code, out.out, out.err

    twin = result(_plain)
    assert twin[0] == 0 and twin[1] and not twin[2], "the UTF-8 twin must pass, or equality proves nothing"
    assert result(ENCODINGS[enc]) == twin


DAMAGED = {
    "bad-byte": b'{"a": "\xff"}',
    "utf16-cut": b"\xff\xfe" + "{}".encode("utf-16-le")[:-1],
    "not-json": b"not json",
    "too-deep": TOO_DEEP.encode("ascii"),
}


@pytest.mark.parametrize("body", sorted(DAMAGED))
@pytest.mark.parametrize(("name", "code", "start"), [
    ("g245", 2, "unreadable: capture.json: "),
    ("shape", 0, "skipped 1 capture(s): capture.json ("),
    ("compare", 1, "ERROR: could not parse JSON: "),
    ("probe", 1, "ERROR: could not parse JSON: "),
])
def test_a_damaged_file_is_named_not_raised(name, code, start, body, tmp_path, capsys):
    assert CASES[name][0].main(_argv(tmp_path, name, DAMAGED[body])) == code
    out = capsys.readouterr()
    assert out.out == "" and out.err.startswith(start)


def test_the_probe_still_unwraps_a_jsonp_body_saved_as_utf16(tmp_path):
    path = tmp_path / "capture.js"
    path.write_bytes(ENCODINGS["utf16-le"]('var x = ({"1": "caf\u00e9"});\r\n'))
    assert probe.load_json(path) == {"1": "caf\u00e9"}


# --- G5-06 / G3-12: the shared sample reader ------------------------------------------

@pytest.mark.parametrize("enc", ["utf8", *sorted(ENCODINGS)])
def test_a_too_deep_or_torn_sample_line_drops_only_itself(enc, tmp_path):
    good = [{"n": 1, "note": "caf\u00e9"}, {"n": 2}]
    lines = [json.dumps(good[0], ensure_ascii=False), TOO_DEEP, '{"torn": ', json.dumps(good[1])]
    path = tmp_path / "samples.jsonl"
    path.write_bytes({"utf8": _plain, **ENCODINGS}[enc]("\r\n".join(lines)))
    assert g506._read_jsonl(path) == good


@pytest.mark.parametrize(("tool", "row"), [(g506, "G5-06"), (g312, "G3-12")], ids=["g506", "g312"])
def test_a_too_deep_sample_line_still_ends_in_a_verdict(tool, row, tmp_path, capsys):
    log = tmp_path / "2026-01-02.log"
    log.write_bytes(b"")
    samples = tmp_path / "samples.jsonl"
    samples.write_bytes(TOO_DEEP.encode("ascii"))
    code = tool.main(["grade", "--samples", str(samples), "--log", str(log),
                      "--trace", str(tmp_path / "absent.jsonl"),
                      "--since", "10:00:00", "--until", "10:30:00"])
    out = capsys.readouterr()
    assert code == 1 and out.out.startswith(f"{row} verdict: ")


# --- the form a person runs -----------------------------------------------------------

@pytest.mark.parametrize("name", sorted(CASES))
def test_the_script_form_reads_a_utf16_file(name, tmp_path):
    script = ROOT / "tools" / Path(CASES[name][0].__file__).name
    argv = _argv(tmp_path, name, ENCODINGS["utf16-le"](_text(name)))
    proc = subprocess.run([sys.executable, str(script), *argv], capture_output=True,
                          timeout=120, cwd=tmp_path, check=False)
    assert (proc.returncode, proc.stderr) == (0, b"")
    assert proc.stdout
