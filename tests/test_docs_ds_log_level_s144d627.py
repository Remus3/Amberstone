"""S144-D-627 / S144-D-628: OPERATIONS.md states the level the DS log file takes.

RM-2106 put the DS log file handler at WARNING, but the `logs/daemon_slayer.log`
row kept saying "every record at INFO and above" and no guard read the level.
Every expectation here is read from `agents/daemon_slayer/server.py`.
"""
from __future__ import annotations

import ast
import inspect
import logging
import re
import textwrap
from pathlib import Path

from agents.daemon_slayer import server

_DOC = Path(__file__).resolve().parent.parent / "docs" / "OPERATIONS.md"
_RESTART_HEAD = "The other servers that import the shared gates restart their own way"


def _doc() -> str:
    return _DOC.read_text(encoding="utf-8")


def _ds_row() -> str:
    rows = [ln for ln in _doc().splitlines() if ln.startswith("| `logs/daemon_slayer.log` |")]
    assert len(rows) == 1, rows
    return rows[0]


def _restart_paragraph() -> str:
    paras = [p for p in _doc().split("\n\n") if p.startswith(_RESTART_HEAD)]
    assert len(paras) == 1
    return " ".join(paras[0].split())


def _file_level() -> str:
    return logging.getLevelName(server.LOG_FILE_LEVEL)


def _serve_forever_calls(owner: str, attr: str) -> list[ast.Call]:
    tree = ast.parse(textwrap.dedent(inspect.getsource(server.serve_forever)))
    return [
        n for n in ast.walk(tree)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == attr
        and isinstance(n.func.value, ast.Name) and n.func.value.id == owner
    ]


def _root_level() -> str:
    calls = _serve_forever_calls("logging", "basicConfig")
    assert len(calls) == 1
    level = {k.arg: k.value for k in calls[0].keywords}["level"]
    assert isinstance(level, ast.Attribute)
    return level.attr


def test_row_states_the_level_the_file_handler_takes() -> None:
    assert re.findall(r"every record at ([A-Z]+) and above", _ds_row()) == [_file_level()]
    assert "`LOG_FILE_LEVEL`" in _ds_row()


def test_row_says_the_root_level_serves_stderr_only() -> None:
    # The sentence is only true while the file handler is stricter than the root.
    assert logging.getLevelNamesMapping()[_root_level()] < server.LOG_FILE_LEVEL
    assert f"`serve_forever` sets the root level to {_root_level()} for stderr only" in _ds_row()


def test_row_names_every_info_line_serve_forever_drops() -> None:
    messages = [c.args[0].value for c in _serve_forever_calls("_log", "info")]
    assert [m.split(" v%s")[0] for m in messages] == ["Daemon Slayer engine", "shutting down"]
    assert "its INFO lines (the `Daemon Slayer engine v...` start line, `shutting down`) reach no file" in _ds_row()


def test_restart_paragraph_says_a_start_leaves_no_engine_line() -> None:
    assert (
        f"`logs/daemon_slayer.log` (the engine, {_file_level()} and above only, so no start line, RM-2106)"
        in _restart_paragraph()
    )


def test_default_target_docstring_names_the_state_root() -> None:
    # WA9 (s185 C45a): the packaged profile keeps the log out of the install dir.
    doc = inspect.getdoc(server.log_file_target) or ""
    assert "<repo>/logs" not in doc
    assert "``logs/daemon_slayer.log`` under the runtime-state root" in doc
