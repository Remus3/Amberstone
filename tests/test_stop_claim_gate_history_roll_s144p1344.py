"""S144-P-1344: one bad byte no longer stops the stop-claim history from rolling.

append_history read the file back as strict UTF-8 and swallowed the error, so a
single bad byte left the roll undone on every later Stop and the file grew
without limit.
"""
import json

from tools import stop_claim_gate as gate


def _sessions(path):
    return [json.loads(row)["session_id"] for row in path.read_bytes().split(b"\n")
            if row and b"\xff" not in row]


def test_a_history_with_a_bad_byte_still_rolls_to_the_cap(tmp_path):
    history = tmp_path / "history.jsonl"
    history.write_bytes(b'{"session_id": "\xff"}\n')
    for i in range(5):
        gate.append_history({"session_id": f"s{i}"}, history, cap=3)
    assert _sessions(history) == ["s2", "s3", "s4"]
    assert history.read_bytes().count(b"\n") == 3


def test_a_bad_row_inside_the_cap_keeps_its_bytes(tmp_path):
    history = tmp_path / "history.jsonl"
    bad = b'{"session_id": "\xff"}'
    history.write_bytes(b'{"session_id": "old"}\n' + bad + b"\n")
    gate.append_history({"session_id": "new"}, history, cap=2)
    rows = history.read_bytes().split(b"\n")
    assert rows[0] == bad
    assert _sessions(history) == ["new"]


def test_a_windows_line_end_is_still_rewritten_as_lf(tmp_path):
    history = tmp_path / "history.jsonl"
    history.write_bytes(b'{"session_id": "a"}\r\n\r\n{"session_id": "b"}\r\n')
    gate.append_history({"session_id": "c"}, history, cap=2)
    assert b"\r" not in history.read_bytes()
    assert _sessions(history) == ["b", "c"]
