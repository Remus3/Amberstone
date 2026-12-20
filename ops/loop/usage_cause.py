"""The rc-not-0-but-success cause line for a headless run's usage row (MAIN ORDER
2026-11-14 0930 section 3, Fleet Insights W46: 19 of 22 failed rows read only "rc 1").

When a child exits with a non-zero rc while its claude result says subtype "success",
cause() names the first line of the final result text and the last tool the run used:
  rc-cause: rc 1 with result subtype success; result: <first line>; last tool: <name>
The kit's usage writer (ops/fleet_kit/fleet_headless, vendored and byte-pinned) is never
edited. A failed run's usage "error" field carries the tail of the child's stderr
(fleet_headless.stderr_tail, the last 20 non-empty lines; kit v27), and since kit v31
(FI-A3) it reads "<cause>; rc <n>; <that tail>". So annotate() appends the cause as ONE
line to the CompletedProcess's stderr inside RC's own `run` seam
(ops/loop/fleet_route.spawn), before the kit builds the row, and the line lands last in
the error's detail. The run's outcome, rc and result are untouched.

THE KIT READS THE LINE TOO. The same stderr feeds the kit's classify_cause (the row's
"cause"), classify_limit (the account fallback) and proxy_text_seen (a live proxy probe).
The wording RC authors here - the frame, "(empty)", NO_TOOL - must stay free of cause
words, so it never moves those readers
(tests/test_usage_cause_kit_cause_neutral_s144p1279.py). The run's own tool name and a
Windows rc such as 401 / 429 / 502 can still move "cause" (measured, S144-P-1280).

LAST TOOL. A stream-json run (fleet_route spawn log_path=) records every tool_use, so the
last one is read from the log. The default json output carries only the final result
record, which names a tool only in "permission_denials"; with neither, the line says
"unknown (json result names no tool)".

THE LINE IS UNTRUSTED TEXT (s144 true-audit cycle 433, S144-T-1543..1547). The result
line is model-authored and the tool name comes from the run's own events, and the line
lands in the usage ledger MAIN reads and on fleet_route's console. So each part is put
through _clean: whitespace (every Unicode line break included) collapsed to one space,
a key-shaped token (an Anthropic sk-ant- key, a Riot RGAPI- key; the same two shapes and
floors as core/log_scrub.py redact_secrets, which this stdlib-only module cannot import)
replaced by "[redacted]" BEFORE the cap (a cap first could cut a key below the pattern's
length and leak its head), every non-ASCII character and every C0 / DEL control
character (ESC, BEL, NUL) read as "?", then the cap. A blank tool name is no name: it
neither replaces an earlier real one nor renders as an empty "last tool:".

Reading never raises on odd input: a JSON document nested past the interpreter's
recursion limit is "no record" (stdout) or a skipped line (log), and a log path the OS
refuses (missing, a directory, a NUL byte) is no log. annotate() reads a stream-json log
ONCE (scan_log); result_from_log / last_tool_from_log stay as single-purpose readers.

Stdlib only, ASCII only; loaded by fleet_route by file path or as ops.loop.usage_cause.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

PREFIX = "rc-cause"
LINE_CAP = 200
TOOL_CAP = 80
NO_TOOL = "unknown (json result names no tool)"
REDACTED = "[redacted]"
# Parity with core/log_scrub.py _KEY_SECRETS (pinned by a test): false positives are
# acceptable, a missed key is not.
_KEY_SECRETS = (
    (re.compile(r"sk-ant-[A-Za-z0-9_\-]{8,}"), "sk-ant-" + REDACTED),
    (re.compile(r"RGAPI-[A-Za-z0-9\-]{8,}"), "RGAPI-" + REDACTED),
)
# C0 controls and DEL read as "?" (the ASCII fold already turns everything above 0x7F
# into "?"), so no terminal escape, bell or NUL reaches the ledger or the console.
_CONTROLS = dict.fromkeys((*range(32), 127), "?")


def redact_keys(text: str) -> str:
    """Replace every key-shaped token (sk-ant-, RGAPI-) with its prefix + [redacted]."""
    for pattern, marker in _KEY_SECRETS:
        text = pattern.sub(marker, text)
    return text


def _ascii(text: str) -> str:
    return text.encode("ascii", "replace").decode("ascii")


def _clean(text: str, cap: int) -> str:
    """One capped, redacted, printable-ASCII line from untrusted text ("" when blank)."""
    return _ascii(redact_keys(" ".join(text.split()))).translate(_CONTROLS)[:cap]


def _is_name(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _loads(text):
    """json.loads, or None for text that is not JSON or nests past the recursion limit."""
    try:
        return json.loads(text)
    except (ValueError, RecursionError):
        return None


def first_line(text) -> str:
    if not isinstance(text, str):
        return ""
    for ln in text.splitlines():
        if ln.strip():
            return _clean(ln, LINE_CAP)
    return ""


def parse_result(stdout):
    """The claude result record from a json-mode stdout: a dict, or the last
    {"type": "result"} entry of a list; None otherwise."""
    if not isinstance(stdout, str) or not stdout.strip():
        return None
    doc = _loads(stdout)
    if isinstance(doc, dict):
        return doc
    if isinstance(doc, list):
        for ev in reversed(doc):
            if isinstance(ev, dict) and ev.get("type") == "result":
                return ev
    return None


def _events(log_path):
    """Every JSON-object line of a stream-json log; nothing for a log the OS refuses.
    A line that is not a JSON object (or nests too deep) is skipped."""
    try:
        with Path(log_path).open(encoding="utf-8", errors="replace") as fh:
            while True:
                ln = fh.readline()
                if not ln:
                    return
                ev = _loads(ln)
                if isinstance(ev, dict):
                    yield ev
    except (OSError, ValueError):
        return


def _tool_uses(ev):
    msg = ev.get("message")
    content = msg.get("content") if isinstance(msg, dict) else None
    if not isinstance(content, list):
        return
    for block in content:
        if isinstance(block, dict) and block.get("type") == "tool_use" and \
                _is_name(block.get("name")):
            yield block["name"]


def scan_log(log_path):
    """(the last result record, the last non-blank tool_use name) of a stream-json
    log in ONE read; (None, None) for an absent or unreadable log."""
    result = tool = None
    for ev in _events(log_path):
        if ev.get("type") == "result":
            result = ev
        for name in _tool_uses(ev):
            tool = name
    return result, tool


def result_from_log(log_path):
    found = None
    for ev in _events(log_path):
        if ev.get("type") == "result":
            found = ev
    return found


def last_tool_from_log(log_path):
    """The name of the last tool_use block in a stream-json log, or None."""
    last = None
    for ev in _events(log_path):
        for name in _tool_uses(ev):
            last = name
    return last


def cli_version_from_log(log_path: str | Path) -> str | None:
    """Return the CLI version the run's first init line reports, or None."""
    for ev in _events(log_path):
        if ev.get("type") == "system" and ev.get("subtype") == "init":
            version = ev.get("claude_code_version")
            return _clean(version, TOOL_CAP) if _is_name(version) else None
    return None


def last_tool(result):
    """The last non-blank tool named in a json result record (its permission_denials),
    or None."""
    if not isinstance(result, dict):
        return None
    denials = result.get("permission_denials")
    if isinstance(denials, list):
        for d in reversed(denials):
            if isinstance(d, dict) and _is_name(d.get("tool_name")):
                return d["tool_name"]
    return None


def cause(rc, result, tool):
    """The cause line, or None unless rc is a non-zero int and the result says success.
    `tool` is a name (str) or None; anything else, or a blank name, reads as NO_TOOL."""
    if type(rc) is not int or rc == 0:
        return None
    if not isinstance(result, dict) or result.get("subtype") != "success":
        return None
    text = first_line(result.get("result")) or "(empty)"
    name = (_clean(tool, TOOL_CAP) if isinstance(tool, str) else "") or NO_TOOL
    return f"{PREFIX}: rc {rc} with result subtype success; result: {text}; last tool: {name}"


def annotate(proc, log_path=None):
    """Append the cause line to proc.stderr (one line, newline-ended) and return it;
    None and no change when there is no cause."""
    rc = getattr(proc, "returncode", None)
    if type(rc) is not int or rc == 0:
        return None
    if log_path:
        result, tool = scan_log(log_path)
        tool = tool or last_tool(result)
    else:
        result = parse_result(getattr(proc, "stdout", None))
        tool = last_tool(result)
    line = cause(rc, result, tool)
    if line is None:
        return None
    err = getattr(proc, "stderr", None)
    if isinstance(err, bytes):
        err = err.decode("utf-8", "replace")
    if not isinstance(err, str):
        err = ""
    if err and not err.endswith("\n"):
        err += "\n"
    proc.stderr = err + line + "\n"
    return line
