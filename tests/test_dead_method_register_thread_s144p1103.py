"""ResourceManager.register_thread is gone, and its empty registry with it
(S144-P-1103).

A tree scan (every class-body def in production .py whose name occurs once
across every tracked text file) named ``core/resource_manager.py``
``ResourceManager.register_thread``. It came in with the initial commit
(5bccff9e7c) and nothing ever called it: no .py / .js / .ps1 / .json / .yml
caller, no getattr string, no test. Its list ``self._threads`` was therefore
always empty, so the "join tracked daemon threads" half of ``shutdown()``
walked nothing; the only thread shutdown() really joins is the memory
watchdog, which it holds directly in ``self._watchdog``.

The pin parses the module (no import, so no atexit / signal side effects),
checks the method and the ``_threads`` attribute are no longer defined while
the live surface stays, and that no tracked code file names
``register_thread``. Markdown is not scanned: the ledger and backlog record
removals by name on purpose.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

from tests._repo_walk import REPO_ROOT, tracked_relpaths

_THIS = Path(__file__).resolve().relative_to(REPO_ROOT).as_posix()
_MODULE = "core/resource_manager.py"
_CLASS = "ResourceManager"
_DEAD_METHODS = ("register_thread",)
_DEAD_ATTRS = ("_threads",)
_LIVE_METHODS = ("register", "shutdown", "start_memory_watchdog", "set_remediation_hook")
_CODE_SUFFIXES = (".py", ".js", ".mjs", ".ps1", ".psm1", ".bat", ".cmd", ".json", ".yml", ".yaml", ".html", ".toml")


def _class_node() -> ast.ClassDef:
    tree = ast.parse((REPO_ROOT / _MODULE).read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == _CLASS:
            return node
    raise AssertionError(f"{_CLASS} not found in {_MODULE}")


def _methods(cls: ast.ClassDef) -> set[str]:
    return {b.name for b in cls.body if isinstance(b, (ast.FunctionDef, ast.AsyncFunctionDef))}


def _self_attrs(cls: ast.ClassDef) -> set[str]:
    """Every ``self.<name>`` read or written anywhere in the class."""
    return {
        n.attr
        for n in ast.walk(cls)
        if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "self"
    }


def _token_hits(text: str) -> list[str]:
    return [n for n in _DEAD_METHODS if n in text and re.search(rf"(?<![A-Za-z0-9_]){n}(?![A-Za-z0-9_])", text)]


def test_dead_method_is_not_defined():
    cls = _class_node()
    assert not (set(_DEAD_METHODS) & _methods(cls)), sorted(set(_DEAD_METHODS) & _methods(cls))


def test_dead_registry_attribute_is_gone():
    cls = _class_node()
    assert not (set(_DEAD_ATTRS) & _self_attrs(cls)), sorted(set(_DEAD_ATTRS) & _self_attrs(cls))


def test_the_live_surface_stays():
    cls = _class_node()
    assert set(_LIVE_METHODS) <= _methods(cls), sorted(set(_LIVE_METHODS) - _methods(cls))
    # shutdown() still joins the watchdog it holds directly.
    assert {"_watchdog", "_registry", "_stop"} <= _self_attrs(cls)


def test_no_tracked_code_names_the_dead_method():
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
    assert _token_hits("rm.register_thread(t)") == ["register_thread"]
    assert _token_hits('getattr(rm, "register_thread")') == ["register_thread"]
    assert _token_hits("def register_thread(self, t):") == ["register_thread"]
    assert _token_hits("rm.register(obj)") == []
    assert _token_hits("register_thread_pool = 1") == []
    assert _token_hits("my_register_thread()") == []
