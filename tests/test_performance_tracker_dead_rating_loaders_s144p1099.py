"""performance_tracker no longer carries the dead rating loaders (S144-P-1099).

``load_all_ratings`` read every per-mode ``last_<mode>.json`` for one caller,
the tkinter ``ui/client_panel.py`` (``from performance_tracker import
load_all_ratings, GRADE_COLORS`` and ``self._ratings_cache =
load_all_ratings(SCRIPT_DIR)`` in its ``_load_all``). That panel was
quarantined by the 2026-05-01 audit (d53fe6071a) and its archived copy was
deleted on 2026-07-07 (d0689e7369), so from then on the tracked tree named
``load_all_ratings`` only at its own def. ``load_rating`` had exactly one
caller, ``load_all_ratings``. Both were removed together.

What stays: ``_latest_rating_file`` (``agents/supervisor.py`` imports it for
the post-game summary) and ``_mode_file`` (every rating writer in the module
and the TFT read-modify-write path use it).

The tree scan is the pin: no tracked Python file may import, call or read
either name again, so a revival has to come back through a reviewed change
that also deletes this test.
"""
from __future__ import annotations

import ast
from pathlib import Path

import performance_tracker
from tests._repo_walk import REPO_ROOT, tracked_relpaths

_THIS = Path(__file__).resolve().relative_to(REPO_ROOT).as_posix()
_DEAD = frozenset({"load_rating", "load_all_ratings"})


def _tracked_python() -> list[str]:
    tracked = tracked_relpaths()
    assert tracked is not None, "git ls-files failed: no tracked-file list"
    return sorted(p for p in tracked if p.endswith(".py"))


def _dead_references(source: str) -> list[tuple[int, str]]:
    """Every def, name, attribute or import alias spelling a dead loader."""
    hits: list[tuple[int, str]] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            name = node.name
        elif isinstance(node, ast.Name):
            name = node.id
        elif isinstance(node, ast.Attribute):
            name = node.attr
        elif isinstance(node, ast.alias):
            name = node.name.rsplit(".", 1)[-1]
        else:
            continue
        if name in _DEAD:
            hits.append((getattr(node, "lineno", 0), name))
    return hits


def test_module_no_longer_defines_the_dead_loaders():
    for name in sorted(_DEAD):
        assert not hasattr(performance_tracker, name), name


def test_the_live_rating_locators_stay():
    assert callable(performance_tracker._latest_rating_file)
    assert callable(performance_tracker._mode_file)


def test_no_tracked_python_names_a_dead_loader():
    files = _tracked_python()
    assert len(files) > 1000, "the tracked-file walk returned almost nothing"
    offenders = []
    for rel in files:
        if rel == _THIS:
            continue
        path = REPO_ROOT / rel
        try:
            source = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if not any(name in source for name in _DEAD):
            continue
        try:
            hits = _dead_references(source)
        except SyntaxError:
            continue
        offenders.extend(f"{rel}:{line} {name}" for line, name in hits)
    assert not offenders, offenders


def test_scanner_controls():
    flagged = (
        "def load_rating(sd): pass",
        "from performance_tracker import load_all_ratings",
        "import performance_tracker as pt\npt.load_rating('.', 'SR')",
        "x = load_all_ratings",
    )
    quiet = (
        "def load_ratings_table(sd): pass",
        "_latest_rating_file('.')",
        "s = 'load_rating'",
        "# load_all_ratings",
    )
    for src in flagged:
        assert _dead_references(src), src
    for src in quiet:
        assert not _dead_references(src), src
