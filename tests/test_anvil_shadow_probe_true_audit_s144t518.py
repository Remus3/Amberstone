"""s144 true-audit cycle 518: tools/anvil_shadow_probe.py reads the corpus the
way its writer writes it, and its one verdict line is one ASCII line.

The probe's contract is "one verdict line, never a traceback". Measured at
ba343f6c3b, before this fix:

- a torn last line (an append in flight, or a crash mid-append) made the probe
  FAIL "line N is not a JSON object", and core.anvil_shadow closes a torn tail
  with a newline before its next row, so one crash fragment made every later
  probe FAIL for good although the last row was real (the writer's offline
  reader core.anvil_shadow._read_rows skips such a line on its own);
- a non-UTF-8 byte raised UnicodeDecodeError, a deeply nested line raised
  RecursionError and an unreadable path (a directory) raised PermissionError,
  each a traceback;
- text.splitlines() split a valid row at a raw U+2028 inside a JSON string;
- a writer row whose native take / champion holds a newline (the writer keeps
  an OCR two-line wrap) printed two lines, and a non-cp1252 character raised
  UnicodeEncodeError on a redirected stdout.

Every test uses tmp_path; none reads or writes the live tree.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from core import anvil_shadow
from tools import anvil_shadow_probe as probe

_REPO = Path(__file__).resolve().parent.parent
_TOOL = _REPO / "tools" / "anvil_shadow_probe.py"

_ROW = {
    "ts": "2026-10-25T20:01:02+00:00",
    "mode": "arena",
    "champion": "Vayne",
    "round": 4,
    "offered": ["Bloodthirster", "Mercury's Treads"],
    "native": {"take": "Bloodthirster"},
}


def _line(row: dict) -> bytes:
    return json.dumps(row).encode("ascii") + b"\n"


def _summary(n: int, row: dict) -> str:
    return " ".join(
        str(x)
        for x in (n, row["ts"], row["champion"], row["round"], row["offered"],
                  row["native"]["take"])
    )


def _write_via_writer(path: Path, champion: str, offered: list[str], take: str) -> dict:
    rec = anvil_shadow.log_anvil_advice(
        {"offered": offered, "owned": [], "mode": "arena", "champion": champion,
         "round": 3},
        {"take": take},
        {"take": take, "ranked": []},
        path=path,
        now_iso="2026-10-25T20:00:00+00:00",
    )
    assert rec is not None, "the writer refused the fixture row"
    return rec


def _is_one_ascii_line(line: str) -> bool:
    return all(" " <= c <= "~" for c in line)


# -- torn tails and crash fragments ------------------------------------------


def test_torn_tail_of_an_append_in_flight_reports_the_last_complete_row(tmp_path):
    path = tmp_path / "anvil_shadow.jsonl"
    path.write_bytes(_line(_ROW) + _line(_ROW)[:25])
    code, line = probe.probe(path, label="data/anvil_shadow.jsonl")
    assert code == 0
    assert line == _summary(1, _ROW) + " (skipped 1 bad line; first at line 2)"


def test_crash_fragment_the_writer_closed_does_not_fail_every_later_probe(tmp_path):
    path = tmp_path / "anvil_shadow.jsonl"
    _write_via_writer(path, "Lux", ["Rabadon's Deathcap"], "Rabadon's Deathcap")
    with path.open("ab") as fh:  # a crash mid-append: no trailing newline
        fh.write(b'{"ts": "2026-10-25T20:00:0')
    rec = _write_via_writer(path, "Vayne", ["Bloodthirster"], "Bloodthirster")
    # The writer closed the torn tail, so the fragment sits mid-file.
    assert path.read_bytes().count(b"\n") == 3
    code, line = probe.probe(path)
    assert code == 0
    assert line.startswith(f"2 {rec['ts']} Vayne 3 ['Bloodthirster'] Bloodthirster")
    assert line.endswith(" (skipped 1 bad line; first at line 2)")


def test_only_bad_lines_is_a_fail_line_counting_them(tmp_path):
    path = tmp_path / "anvil_shadow.jsonl"
    path.write_bytes(b"{not json\n[1, 2]\n\n\"str\"\n")
    code, line = probe.probe(path, label="data/anvil_shadow.jsonl")
    assert code == 1
    assert line == ("FAIL: data/anvil_shadow.jsonl has no readable rows"
                    " (3 bad lines; first at line 1)")


def test_crlf_rows_still_parse(tmp_path):
    path = tmp_path / "anvil_shadow.jsonl"
    path.write_bytes(json.dumps(_ROW).encode() + b"\r\n")
    assert probe.probe(path) == (0, _summary(1, _ROW))


# -- inputs that used to raise ------------------------------------------------


def test_non_utf8_bytes_are_a_bad_line_not_a_traceback(tmp_path):
    path = tmp_path / "anvil_shadow.jsonl"
    path.write_bytes(_line(_ROW) + b"\xff\xfe\x00\n")
    code, line = probe.probe(path)
    assert code == 0
    assert line == _summary(1, _ROW) + " (skipped 1 bad line; first at line 2)"


def test_deeply_nested_line_is_a_bad_line_not_a_recursion_error(tmp_path):
    path = tmp_path / "anvil_shadow.jsonl"
    path.write_bytes(_line(_ROW) + b"[" * 200_000 + b"\n")
    code, line = probe.probe(path)
    assert code == 0
    assert line.endswith(" (skipped 1 bad line; first at line 2)")


def test_a_field_whose_repr_recurses_too_deep_is_a_marker_not_a_raise(tmp_path, monkeypatch):
    class _Deep:
        def __str__(self) -> str:
            raise RecursionError("maximum recursion depth exceeded")

    assert probe._field(_Deep()) == "<nested too deep>"
    assert probe._field(["a", 1]) == "['a', 1]"
    # ...and through the summary: a parsed row whose champion cannot be repr'd.
    path = tmp_path / "anvil_shadow.jsonl"
    path.write_bytes(_line(_ROW))
    real = probe._parse_row
    monkeypatch.setattr(probe, "_parse_row", lambda raw: dict(real(raw), champion=_Deep()))
    code, line = probe.probe(path)
    assert code == 0
    assert " <nested too deep> " in line


def test_directory_path_is_a_fail_line_not_a_traceback(tmp_path):
    code, line = probe.probe(tmp_path, label="data/anvil_shadow.jsonl")
    assert code == 1
    assert line.startswith("FAIL: data/anvil_shadow.jsonl unreadable (")
    assert line.endswith("Error)")


def test_path_under_a_file_is_a_fail_line_not_a_traceback(tmp_path):
    parent = tmp_path / "data"
    parent.write_bytes(b"x")
    code, line = probe.probe(parent / "anvil_shadow.jsonl", label="L")
    assert code == 1
    assert line.startswith("FAIL: L ")


# -- line splitting -----------------------------------------------------------


def test_raw_u2028_inside_a_json_string_does_not_split_the_row(tmp_path):
    row = dict(_ROW, champion="Va\u2028yne")
    path = tmp_path / "anvil_shadow.jsonl"
    path.write_bytes(json.dumps(row, ensure_ascii=False).encode("utf-8") + b"\n")
    code, line = probe.probe(path)
    assert code == 0
    assert line.startswith("1 2026-10-25T20:01:02+00:00 Va\\u2028yne 4 ")


# -- the verdict is one ASCII line ------------------------------------------


def test_writer_row_with_a_wrapped_take_prints_one_ascii_line(tmp_path):
    path = tmp_path / "anvil_shadow.jsonl"
    _write_via_writer(path, "Kai\nSa", ["Blood\nthirster \u4e2d"], "Blood\nthirster")
    code, line = probe.probe(path)
    assert code == 0
    assert _is_one_ascii_line(line), line
    assert " Kai\\nSa 3 " in line
    assert line.endswith(" Blood\\nthirster")
    # repr already escapes the newline inside the list; the CJK char is escaped too.
    assert "['Blood\\nthirster \\u4e2d']" in line


def test_ascii_printable_rows_print_unchanged(tmp_path):
    path = tmp_path / "anvil_shadow.jsonl"
    path.write_bytes(_line(_ROW))
    assert probe.probe(path) == (0, _summary(1, _ROW))


def test_label_with_a_control_or_non_ascii_char_is_escaped(tmp_path):
    code, line = probe.probe(tmp_path / "missing.jsonl", label="d\u00e9\nx")
    assert code == 1
    assert line == "FAIL: d\\xe9\\nx absent (no real anvil row yet)"


def _run_cli(*args: str, **env: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(_TOOL), *args],
        capture_output=True,
        text=True,
        encoding="ascii",
        timeout=60,
        cwd=str(_REPO),
        check=False,
        env=dict(os.environ, **env),
    )


def test_cli_on_a_cp1252_stdout_prints_one_line_no_traceback(tmp_path):
    path = tmp_path / "anvil_shadow.jsonl"
    _write_via_writer(path, "Vayne", ["Kraken \u4e2d"], "Kraken \u4e2d\nSlayer")
    res = _run_cli("--path", str(path), PYTHONIOENCODING="cp1252", PYTHONUTF8="0")
    assert res.returncode == 0, res.stderr
    assert res.stderr == ""
    assert res.stdout.splitlines() == [probe.probe(path)[1]]


def test_cli_directory_path_exits_1_with_one_fail_line(tmp_path):
    res = _run_cli("--path", str(tmp_path))
    assert res.returncode == 1
    assert res.stderr == ""
    lines = res.stdout.splitlines()
    assert len(lines) == 1
    assert lines[0].startswith("FAIL: ")
    assert " unreadable (" in lines[0]
