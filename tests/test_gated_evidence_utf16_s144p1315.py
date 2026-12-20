"""S144-P-1315: three more gated graders whose own recipe saves the input with ``>``.

Windows PowerShell 5.1 writes a ``>`` redirect as UTF-16 LE with a BOM. The
G4-16 and G4-17 graders refused such a file. The G3-14 grader was worse: it
dropped every line and answered NO_GAME with exit 1, so a capture of about 33
minutes in a live game read as no game at all.

Contract: a BOM-marked file reads exactly as its plain UTF-8 twin. G3-14 still
drops only the damaged line of a capture, and refuses a file that holds no
sample line instead of grading it.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests import (
    test_gated_g314_tower_input_true_audit_s144 as t314,
    test_gated_g416_counter_chips as t416,
    test_gated_g417_onhit_render as t417,
)
from tools import (
    gated_g314_tower_input as g314,
    gated_g416_counter_chips as g416,
    gated_g417_onhit_render as g417,
)

ROOT = Path(__file__).resolve().parent.parent

ENCODINGS = {
    "utf16-le": lambda t: b"\xff\xfe" + t.encode("utf-16-le"),
    "utf16-be": lambda t: b"\xfe\xff" + t.encode("utf-16-be"),
    "utf8-bom": lambda t: b"\xef\xbb\xbf" + t.encode("utf-8"),
}


def _plain(text: str) -> bytes:
    return text.encode("utf-8")


def _text(doc: dict) -> str:
    # The extra key is not ASCII, so a wrong decode cannot pass for the right one.
    return json.dumps({**doc, "hand_note": "caf\u00e9"}, ensure_ascii=False) + "\r\n"


def _capture() -> str:
    return "".join(map(_text, t314._game({375.0: 40.0})))


def _write(path: Path, body: bytes) -> str:
    path.write_bytes(body)
    return str(path)


def _run_g314(tmp_path, enc):
    return g314.main(["--grade", _write(tmp_path / "ev.jsonl", enc(_capture())), "--json"])


def _g416_files(tmp_path, enc) -> list[str]:
    state = t416._state(t416.SUSTAIN)
    hints = g416.expected_in_process(g416.client_body(state)["body"])
    docs = {"state": state, "dom": t416._dom(hints), "plan": {"ok": True, "counter_hints": hints}}
    return [arg for name, doc in docs.items()
            for arg in (f"--{name}", _write(tmp_path / f"{name}.json", enc(_text(doc))))]


def _run_g416_grade(tmp_path, enc):
    return g416.main(["grade", *_g416_files(tmp_path, enc), "--state-ts", str(t416.TS)])


def _run_g416_body(tmp_path, enc):
    return g416.main(["body", *_g416_files(tmp_path, enc)[:2]])


def _g417_files(tmp_path, enc) -> list[str]:
    docs = {"state": t417._state(), "dom": t417._dom(), "preview": t417._preview(),
            "order": t417._order(["3115"]), "ultimate": t417._order(["3115"])}
    return [arg for name, doc in docs.items()
            for arg in (f"--{name}", _write(tmp_path / f"{name}.json", enc(_text(doc))))]


def _run_g417_grade(tmp_path, enc):
    return g417.main(["grade", *_g417_files(tmp_path, enc), "--state-ts", str(t417.TS)])


def _run_g417_bodies(tmp_path, enc):
    return g417.main(["bodies", *_g417_files(tmp_path, enc)[:2]])


RUNS = {
    "g314-grade": _run_g314,
    "g416-grade": _run_g416_grade,
    "g416-body": _run_g416_body,
    "g417-grade": _run_g417_grade,
    "g417-bodies": _run_g417_bodies,
}


@pytest.mark.parametrize("enc", sorted(ENCODINGS))
@pytest.mark.parametrize("name", sorted(RUNS))
def test_a_bom_file_reads_as_its_utf8_twin(name, enc, tmp_path, capsys):
    def result(encode) -> tuple[int, str, str]:
        code = RUNS[name](tmp_path, encode)
        out = capsys.readouterr()
        return code, out.out, out.err

    twin = result(_plain)
    assert twin[0] == 0 and twin[1] and not twin[2], "the UTF-8 twin must pass, or equality proves nothing"
    assert result(ENCODINGS[enc]) == twin


# --- G3-14: a capture loses the damaged line only, and an unreadable one is refused --

@pytest.mark.parametrize("enc", ["utf8", *sorted(ENCODINGS)])
def test_g314_a_torn_last_line_drops_only_that_line(enc, tmp_path):
    rows = t314._game({375.0: 40.0})
    body = {"utf8": _plain, **ENCODINGS}[enc]("".join(map(_text, rows)))
    # An odd cut, so the UTF-16 forms also end inside one code unit.
    samples = g314.load_samples(Path(_write(tmp_path / "ev.jsonl", body[:-41])))
    assert [s["game_time_s"] for s in samples] == [r["game_time_s"] for r in rows[:-1]]
    assert all(s["hand_note"] == "caf\u00e9" for s in samples)


def test_g314_a_bad_byte_drops_only_its_line(tmp_path):
    good = _plain(_text(t314._s(300.0)))
    path = Path(_write(tmp_path / "ev.jsonl", good + b"\xff junk\n" + good))
    assert len(g314.load_samples(path)) == 2


@pytest.mark.parametrize("body", [
    pytest.param(_capture().encode("utf-16-le"), id="utf16-without-a-bom"),
    pytest.param(b"not a sample\n", id="no-json"),
    pytest.param(b"[1, 2]\n", id="no-object"),
    pytest.param(b"", id="empty"),
])
def test_g314_a_file_with_no_sample_line_is_refused_not_graded(body, tmp_path, capsys):
    assert g314.main(["--grade", _write(tmp_path / "ev.jsonl", body)]) == g314.REFUSED
    out = capsys.readouterr()
    assert (out.out, out.err) == ("", "REFUSED: no sample line could be read from the file\n")


def test_g314_a_capture_with_no_game_in_it_is_still_no_game(tmp_path, capsys):
    body = _plain(_text({**t314._s(300.0), "mode_key": "client"}))
    assert g314.main(["--grade", _write(tmp_path / "ev.jsonl", body)]) == 1
    assert capsys.readouterr().out.startswith("G3-14 tower input: NO_GAME (1 samples)")


# --- G4-16 / G4-17: a damaged file is still refused with exit 2 ----------------------

@pytest.mark.parametrize(("body", "why"), [
    pytest.param(b'{"a": "\xff"}', "UnicodeDecodeError", id="bad-byte"),
    pytest.param(b"\xff\xfe" + "{}".encode("utf-16-le")[:-1], "UnicodeDecodeError", id="utf16-cut"),
    pytest.param(b"not json", "JSONDecodeError", id="not-json"),
    pytest.param(b"[" * 200_000, "RecursionError", id="too-deep"),
])
@pytest.mark.parametrize(("tool", "cmd"), [(g416, "body"), (g417, "bodies")], ids=["g416", "g417"])
def test_a_damaged_state_file_is_refused(tool, cmd, body, why, tmp_path, capsys):
    assert tool.main([cmd, "--state", _write(tmp_path / "state.json", body)]) == 2
    out = capsys.readouterr()
    assert out.out == "" and out.err.startswith(f"REFUSED: {why}: ")


# --- the form the recipes run ---------------------------------------------------------

@pytest.mark.parametrize("name", ["g314", "g416", "g417"])
def test_the_script_form_reads_a_utf16_file(name, tmp_path):
    enc = ENCODINGS["utf16-le"]
    tool, args = {
        "g314": lambda: (g314, ["--grade", _write(tmp_path / "ev.jsonl", enc(_capture()))]),
        "g416": lambda: (g416, ["body", *_g416_files(tmp_path, enc)[:2]]),
        "g417": lambda: (g417, ["bodies", *_g417_files(tmp_path, enc)[:2]]),
    }[name]()
    proc = subprocess.run([sys.executable, str(ROOT / "tools" / Path(tool.__file__).name), *args],
                          capture_output=True, timeout=60, cwd=tmp_path, check=False)
    assert (proc.returncode, proc.stderr) == (0, b"")
