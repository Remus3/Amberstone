"""S144-P-1343: one damaged input no longer switches the stop-claim gate off.

The gate fails open: any error that reaches main()'s outer guard drops every
finding of that Stop. It re-reads the whole transcript on each Stop, so one line
it could not take (nested too deep, an integer past the digit limit, a tool call
whose input is no object, a lone surrogate in a claim) silenced it for the rest
of the session. A seen-set file nested too deep did the same, and stayed.
"""
import io
import json
import sys

import pytest

from tools import stop_claim_gate as gate

TOO_DEEP = "[" * 200_000
TOO_MANY_DIGITS = '{"n": ' + "9" * 5000 + "}"
CLAIM = "The suite ran: 4821 passed."


def _row(kind, *blocks):
    return json.dumps({"type": kind, "uuid": "u1", "message": {"content": list(blocks)}})


def _say(text):
    return _row("assistant", {"type": "text", "text": text})


def _call(name, tool_input):
    return _row("assistant", {"type": "tool_use", "id": "t1", "name": name, "input": tool_input})


def _stop(tmp_path, monkeypatch, capsys, *lines):
    """Run one armed Stop over LINES; return (feedback text, report)."""
    transcript = tmp_path / "session.jsonl"
    transcript.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
    payload = json.dumps({"session_id": "s1", "transcript_path": str(transcript)})
    monkeypatch.setattr(sys, "stdin", io.StringIO(payload))
    assert gate.main(["--arm", "--state-dir", str(tmp_path)]) == 0
    report = json.loads((tmp_path / gate.REPORT_NAME).read_text(encoding="utf-8"))
    return capsys.readouterr().out, report


DAMAGED_LINES = {
    "nested-too-deep": TOO_DEEP,
    "integer-past-the-digit-limit": TOO_MANY_DIGITS,
    "input-is-a-list": _call("Bash", ["ls"]),
    "input-is-text": _call("Bash", "ls"),
    "input-is-a-number": _call("Edit", 5),
    "multiedit-edits-is-a-number": _call("MultiEdit", {"file_path": "docs/LEDGER.md", "edits": 5}),
}


@pytest.mark.parametrize("line", DAMAGED_LINES.values(), ids=DAMAGED_LINES.keys())
def test_a_damaged_line_does_not_hide_an_unbacked_claim(tmp_path, monkeypatch, capsys, line):
    out, report = _stop(tmp_path, monkeypatch, capsys, line, _say(CLAIM))
    assert "error" not in report, report
    assert [f["quote"] for f in report["findings"]] == [CLAIM]
    assert "additionalContext" in out


def test_evidence_after_a_damaged_line_still_backs_its_claim(tmp_path, monkeypatch, capsys):
    result = {"type": "tool_result", "tool_use_id": "t1", "content": "4821 passed in 9.00s"}
    out, report = _stop(tmp_path, monkeypatch, capsys, TOO_DEEP, _call("Bash", "ls"),
                        _call("Bash", {"command": "python -m pytest tests"}),
                        _row("user", result), _say(CLAIM))
    assert "error" not in report, report
    assert report["findings"] == []
    assert out == ""


def test_a_lone_surrogate_in_a_claim_is_surfaced_once(tmp_path, monkeypatch, capsys):
    claim = _say("Suite \ud83d done: 4821 passed.")
    out, report = _stop(tmp_path, monkeypatch, capsys, claim)
    assert "error" not in report, report
    assert "additionalContext" in out
    out, report = _stop(tmp_path, monkeypatch, capsys, claim)
    assert report["already_surfaced"] == 1
    assert out == ""


def test_a_lone_surrogate_in_the_session_id_still_names_a_seen_file(tmp_path):
    path = gate.seen_path(tmp_path, "s\ud83d")
    assert path.parent == tmp_path
    assert path.name.startswith("h-")


def test_a_too_deep_seen_file_reads_as_empty_and_is_replaced(tmp_path, monkeypatch, capsys):
    seen = tmp_path / gate.SEEN_DIRNAME / "s1.json"
    seen.parent.mkdir()
    seen.write_text(TOO_DEEP, encoding="utf-8")
    out, report = _stop(tmp_path, monkeypatch, capsys, _say(CLAIM))
    assert "error" not in report, report
    assert "additionalContext" in out
    assert len(gate.load_seen(seen)) == 1
    out, report = _stop(tmp_path, monkeypatch, capsys, _say(CLAIM))
    assert report["already_surfaced"] == 1
    assert out == ""


def test_the_key_of_ordinary_text_is_unchanged():
    """Keys already stored by a running session must keep matching."""
    finding = {"check": "count_mismatch", "claimed": "7", "turn": "u1", "quote": "Caf\u00e9  7 PASSED"}
    assert gate.finding_key(finding) == "8ddfdeee8fad150dfc39e0f3cdd86e1a"
