"""S144-P-1378: a start-up or run log keeps its next line after a half-written one.

Three writers append one line at a time to a log that outlives the process: the
Daemon Slayer launcher, the match-DB MCP launcher and the weekly audit filer. When
a write was cut short, the next line was joined to the half. For the launchers
that line is the only trace a failed start leaves. Each now ends the half first,
through ``core.jsonl_append.append_lines``.

All logs are in ``tmp_path``.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

import ops.phase3_file_audit as pfa

_CWD = Path.cwd()
try:  # both launchers change the working directory when imported
    from tools import start_daemon_slayer, start_ds_matchdb_mcp
finally:
    os.chdir(_CWD)

HALF = b"2026-01-01 00:00:00  half a li"


def _launcher(mod):
    def write(monkeypatch, log, text):
        monkeypatch.setattr(mod, "_LOG_FILE", log)
        monkeypatch.setattr(mod, "_FALLBACK_LOG_FILE", log.with_name("fallback.log"))
        assert mod._log_startup(text) == log

    return write


def _audit(monkeypatch, log, text):
    monkeypatch.setattr(pfa, "LOG_PATH", log)
    pfa._log(text)


WRITERS = pytest.mark.parametrize("write", [
    pytest.param(_launcher(start_daemon_slayer), id="daemon_slayer"),
    pytest.param(_launcher(start_ds_matchdb_mcp), id="matchdb_mcp"),
    pytest.param(_audit, id="phase3_audit"),
])


@WRITERS
def test_a_line_after_a_half_line_stands_alone(write, monkeypatch, tmp_path):
    log = tmp_path / "run.log"
    log.write_bytes(b"an old line\n" + HALF)
    write(monkeypatch, log, "first after")
    write(monkeypatch, log, "second after")
    old, half, first, second, end = log.read_bytes().split(b"\n")
    assert (old, half, end) == (b"an old line", HALF, b"")
    assert first.startswith(b"20")
    assert first.endswith(b" first after")
    assert second.endswith(b" second after")


@WRITERS
def test_a_whole_or_new_log_gets_no_blank_line(write, monkeypatch, tmp_path):
    log = tmp_path / "logs" / "run.log"
    write(monkeypatch, log, "one")
    write(monkeypatch, log, "two")
    one, two, end = log.read_bytes().split(b"\n")
    assert one.endswith(b" one")
    assert two.endswith(b" two")
    assert end == b""


@WRITERS
def test_text_utf8_cannot_hold_is_still_written_escaped(write, monkeypatch, tmp_path):
    log = tmp_path / "run.log"
    log.write_bytes(HALF)
    write(monkeypatch, log, "bad path \udcff")
    half, line, end = log.read_bytes().split(b"\n")
    assert (half, end) == (HALF, b"")
    assert line.endswith(b" bad path \\udcff")
