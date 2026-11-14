"""s144 true-audit cycle 433: ops/loop/usage_cause.py hardening (S144-T-1543..1547).

The rc-cause line is model-authored text (the first line of a headless run's
final result) copied into the usage ledger's error field and printed to the
console by fleet_route. Each test below was red against the pre-audit module:

- S144-T-1543: a key-shaped token (sk-ant-, RGAPI-) in the result line or the
  tool name reached the line verbatim; it is now redacted BEFORE the cap, so
  the cap cannot cut a key below the pattern's length and leak its head.
- S144-T-1544: C0 / DEL control characters (ESC, BEL, NUL) survived the
  ASCII fold; each now reads "?".
- S144-T-1545: an empty or whitespace-only tool name overrode an earlier real
  tool name, or rendered "last tool: " with nothing after it.
- S144-T-1546: a deeply nested JSON document raised RecursionError out of
  parse_result and out of the log readers (so one odd log line lost the whole
  cause and the result record); a log path the OS refuses (NUL byte) raised
  ValueError. Both now read as "no record" / a skipped line.
- S144-T-1547: annotate() read a stream-json log twice; it now reads it once.
"""
from __future__ import annotations

import json
from subprocess import CompletedProcess

from ops.loop import usage_cause as UC

KEY = "sk-ant-api03-" + "A1b2C3d4E5f6G7h8"
RIOT = "RGAPI-" + "0a1b2c3d-4e5f-6789"
DEEP = "[" * 100000 + "]" * 100000


def _ok(text):
    return {"type": "result", "subtype": "success", "result": text}


# S144-T-1543 ---------------------------------------------------------------

def test_a_key_in_the_result_line_is_redacted():
    line = UC.cause(1, _ok("auth failed for " + KEY + " and " + RIOT), "Bash")
    assert "A1b2C3d4" not in line and "0a1b2c3d" not in line
    assert "sk-ant-[redacted]" in line and "RGAPI-[redacted]" in line


def test_a_key_in_the_tool_name_is_redacted():
    line = UC.cause(1, _ok("x"), "mcp__" + KEY)
    assert "A1b2C3d4" not in line
    assert line.endswith("last tool: mcp__sk-ant-[redacted]")


def test_the_cap_never_cuts_a_key_into_a_leaking_head():
    # The key starts so close to the cap that the old cut kept "sk-ant-api03-A1b"  # rc-credential-scan: allow-fixture
    # (fewer than 8 chars after the prefix pattern needs), un-redacted.
    pad = "x" * (UC.LINE_CAP - len("sk-ant-api03-A1b"))  # rc-credential-scan: allow-fixture
    line = UC.cause(1, _ok(pad + KEY), None)
    assert "api03-A1b" not in line
    result = line.split("result: ", 1)[1].split("; last tool:", 1)[0]
    assert len(result) <= UC.LINE_CAP


def test_redaction_matches_the_core_log_scrub_key_shapes():
    from core import log_scrub
    for text in ("a " + KEY + " b", RIOT, "sk-ant-short", "RGAPI-1234567"):
        assert UC.redact_keys(text) == log_scrub.redact_secrets(text)


# S144-T-1544 ---------------------------------------------------------------

def test_control_characters_never_reach_the_line():
    line = UC.cause(1, _ok("\x1b[31mred\x07 bell\x00nul\x7fdel"), "Ba\x1bsh")
    assert not any(ord(c) < 0x20 or ord(c) == 0x7F for c in line)
    assert "result: ?[31mred? bell?nul?del;" in line
    assert line.endswith("last tool: Ba?sh")


def test_the_line_is_one_ascii_line_for_any_unicode_break():
    text = "one" + chr(0x2028) + "two" + chr(0x85) + "three\x1cfour"
    line = UC.cause(1, _ok(text), "a" + chr(0x2029) + "b\x1dc")
    assert line.splitlines() == [line]
    line.encode("ascii")


# S144-T-1545 ---------------------------------------------------------------

def test_an_empty_tool_name_in_the_log_keeps_the_earlier_real_one(tmp_path):
    log = tmp_path / "run.jsonl"
    events = [
        {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Read"}]}},
        {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "  "}]}},
        {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": ""}]}},
    ]
    log.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
    assert UC.last_tool_from_log(log) == "Read"


def test_an_empty_denial_tool_name_keeps_the_earlier_real_one():
    res = {"permission_denials": [{"tool_name": "Edit"}, {"tool_name": " \t"}]}
    assert UC.last_tool(res) == "Edit"


def test_a_blank_tool_reads_as_unknown_not_as_nothing():
    assert UC.cause(1, _ok("x"), "   ").endswith("last tool: " + UC.NO_TOOL)
    assert UC.cause(1, _ok("x"), "\x00").endswith("last tool: ?")


# S144-T-1546 ---------------------------------------------------------------

def test_deeply_nested_stdout_is_no_record_not_a_recursion_error():
    assert UC.parse_result(DEEP) is None


def test_a_deeply_nested_log_line_is_skipped_and_the_rest_still_read(tmp_path):
    log = tmp_path / "run.jsonl"
    body = (json.dumps({"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": "Bash"}]}}) + "\n" + DEEP + "\n"
        + json.dumps(_ok("all done")) + "\n")
    log.write_text(body, encoding="utf-8")
    assert UC.result_from_log(log)["result"] == "all done"
    assert UC.last_tool_from_log(log) == "Bash"
    proc = CompletedProcess(["c"], 1, stdout=None, stderr="")
    line = UC.annotate(proc, str(log))
    assert line == ("rc-cause: rc 1 with result subtype success; result: all done; "
                    "last tool: Bash")


def test_a_log_path_the_os_refuses_is_no_log():
    bad = "run\x00.jsonl"
    assert UC.result_from_log(bad) is None
    assert UC.last_tool_from_log(bad) is None
    proc = CompletedProcess(["c"], 1, stdout=None, stderr="e\n")
    assert UC.annotate(proc, bad) is None and proc.stderr == "e\n"


# S144-T-1547 ---------------------------------------------------------------

def test_annotate_reads_a_stream_log_once(tmp_path, monkeypatch):
    log = tmp_path / "run.jsonl"
    events = [{"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": "Grep"}]}}, _ok("finished")]
    log.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
    opened = []
    real = UC._events

    def counting(path):
        opened.append(path)
        return real(path)

    monkeypatch.setattr(UC, "_events", counting)
    proc = CompletedProcess(["c"], 1, stdout=None, stderr=None)
    line = UC.annotate(proc, str(log))
    assert line.endswith("result: finished; last tool: Grep")
    assert len(opened) == 1


def test_scan_log_gives_the_last_result_and_the_last_tool(tmp_path):
    log = tmp_path / "run.jsonl"
    events = [_ok("first"), {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": "Read"}, {"type": "tool_use", "name": "Write"}]}},
        _ok("second")]
    log.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
    result, tool = UC.scan_log(log)
    assert result["result"] == "second" and tool == "Write"
    assert UC.scan_log(tmp_path / "absent.jsonl") == (None, None)
