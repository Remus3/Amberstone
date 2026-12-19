"""SelfMonitor's three legacy supervisor-status readers are gone (S144-P-1113).

A tree scan (every method of a production class whose name occurs once across
every tracked text file) named three methods of ``ops/rc_self_monitor.py``
``SelfMonitor``: ``_supervisor_awaiting_first_heartbeat``,
``_supervisor_expected_pid`` and ``_supervisor_state_str``. Each docstring
opened "[legacy - not called internally; retained for external
introspection]", and no reader exists anywhere: no call in production or
tests, no getattr string, no mock.patch target, no .ps1 / .js / .json / .yml
reader. ``ops/rc_supervisor.py`` (frozen) constructs ``SelfMonitor`` and calls
none of them. The leading underscore already ruled out a public introspection
contract. ``_read_supervisor_status`` stays: ``_check_health`` reads the
supervisor status through it.

The pin parses the module (no import), checks the three are no longer methods
of ``SelfMonitor`` while ``_read_supervisor_status`` stays and is still called,
and that no tracked code file names them. Markdown is not scanned: the ledger
and backlog record removals by name on purpose.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

from tests._repo_walk import REPO_ROOT, tracked_relpaths

_THIS = Path(__file__).resolve().relative_to(REPO_ROOT).as_posix()
_MODULE = "ops/rc_self_monitor.py"
_CLASS = "SelfMonitor"
_DEAD = (
    "_supervisor_awaiting_first_heartbeat",
    "_supervisor_expected_pid",
    "_supervisor_state_str",
)
_KEPT = "_read_supervisor_status"
_CODE_SUFFIXES = (".py", ".js", ".mjs", ".ps1", ".psm1", ".bat", ".cmd", ".json", ".yml", ".yaml", ".html", ".toml")


def _class_node() -> ast.ClassDef:
    tree = ast.parse((REPO_ROOT / _MODULE).read_text(encoding="utf-8"))
    found = [n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == _CLASS]
    assert len(found) == 1, f"{_MODULE} defines {_CLASS} {len(found)} times"
    return found[0]


def _method_names(cls: ast.ClassDef) -> set[str]:
    return {n.name for n in cls.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}


def _token_hits(text: str) -> list[str]:
    return [n for n in _DEAD if n in text and re.search(rf"(?<![A-Za-z0-9_]){n}(?![A-Za-z0-9_])", text)]


def test_dead_readers_are_not_defined():
    methods = _method_names(_class_node())
    assert not (set(_DEAD) & methods), sorted(set(_DEAD) & methods)


def test_the_status_reader_stays_and_is_still_called():
    cls = _class_node()
    assert _KEPT in _method_names(cls)
    calls = [
        n for n in ast.walk(cls)
        if isinstance(n, ast.Call)
        and isinstance(n.func, ast.Attribute)
        and n.func.attr == _KEPT
        and isinstance(n.func.value, ast.Name)
        and n.func.value.id == "self"
    ]
    assert calls, f"{_CLASS}.{_KEPT} lost its last caller - it is dead too"


def test_no_tracked_code_names_the_dead_readers():
    tracked = tracked_relpaths()
    assert tracked is not None, "git ls-files failed: no tracked-file list"
    code = [r for r in tracked if r.endswith(_CODE_SUFFIXES)]
    assert len(code) > 1000, "the tracked code walk returned almost nothing"
    offenders = []
    for rel in sorted(code):
        if rel == _THIS:
            continue
        try:
            data = (REPO_ROOT / rel).read_bytes()
        except OSError:
            continue
        if b"\0" in data[:4096]:
            continue
        offenders.extend(f"{rel}: {n}" for n in _token_hits(data.decode("utf-8", "replace")))
    assert not offenders, offenders


def test_token_scanner_controls():
    assert _token_hits("self._supervisor_expected_pid()") == ["_supervisor_expected_pid"]
    assert _token_hits('getattr(mon, "_supervisor_state_str")') == ["_supervisor_state_str"]
    assert _token_hits("def _supervisor_awaiting_first_heartbeat(self):") == [
        "_supervisor_awaiting_first_heartbeat",
    ]
    assert _token_hits("self._read_supervisor_status()") == []
    assert _token_hits("x_supervisor_state_str = 1") == []
    assert _token_hits("_supervisor_expected_pid_v2()") == []
