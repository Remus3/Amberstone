"""ArchiveResult.total_seen is gone (S144-P-1108).

A tree scan (every class-body def in production .py whose name occurs once
across every tracked text file) named ``core/rofl_archive.py``
``ArchiveResult.total_seen``. The property came in with the archiver itself
(5a03b49cb9, "forward-capture .rofl archiver") and nothing ever read it: no
.py / .js / .ps1 / .json / .yml / .md reader, no getattr string, no f-string,
no test. The one production consumer of an ``ArchiveResult``,
``tools/rofl_archiver.py`` ``main``, prints ``len(res.copied)`` /
``len(res.skipped)`` / ``len(res.failed)`` itself; the ``archive_replays`` and
``archive_highlights`` tests read the three lists directly. A property is not
part of ``dataclasses.asdict`` / ``vars``, so no serialiser reached it either.

The pin parses the module (no import), checks the property is no longer
defined while the three list fields stay, and that no tracked code file names
``total_seen``. Markdown is not scanned: the ledger and backlog record
removals by name on purpose.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

from tests._repo_walk import REPO_ROOT, tracked_relpaths

_THIS = Path(__file__).resolve().relative_to(REPO_ROOT).as_posix()
_MODULE = "core/rofl_archive.py"
_CLASS = "ArchiveResult"
_DEAD = ("total_seen",)
_LIVE_FIELDS = ("copied", "skipped", "failed")
_CODE_SUFFIXES = (".py", ".js", ".mjs", ".ps1", ".psm1", ".bat", ".cmd", ".json", ".yml", ".yaml", ".html", ".toml")


def _class_node() -> ast.ClassDef:
    tree = ast.parse((REPO_ROOT / _MODULE).read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == _CLASS:
            return node
    raise AssertionError(f"{_CLASS} not found in {_MODULE}")


def _defs(cls: ast.ClassDef) -> set[str]:
    return {b.name for b in cls.body if isinstance(b, (ast.FunctionDef, ast.AsyncFunctionDef))}


def _fields(cls: ast.ClassDef) -> set[str]:
    return {b.target.id for b in cls.body if isinstance(b, ast.AnnAssign) and isinstance(b.target, ast.Name)}


def _token_hits(text: str) -> list[str]:
    return [n for n in _DEAD if n in text and re.search(rf"(?<![A-Za-z0-9_]){n}(?![A-Za-z0-9_])", text)]


def test_dead_property_is_not_defined():
    cls = _class_node()
    assert not (set(_DEAD) & _defs(cls)), sorted(set(_DEAD) & _defs(cls))


def test_the_three_result_lists_stay():
    cls = _class_node()
    assert set(_LIVE_FIELDS) <= _fields(cls), sorted(set(_LIVE_FIELDS) - _fields(cls))


def test_no_tracked_code_names_the_dead_property():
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
    assert _token_hits("res.total_seen") == ["total_seen"]
    assert _token_hits('getattr(res, "total_seen")') == ["total_seen"]
    assert _token_hits("def total_seen(self) -> int:") == ["total_seen"]
    assert _token_hits("res.total") == []
    assert _token_hits("total_seen_count = 1") == []
    assert _token_hits("grand_total_seen()") == []
