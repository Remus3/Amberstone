"""S144-P-1006: tests/test_supervisor_sentinel_selfheal.py names its producers by symbol, not by line.

Slice 8 of the S144-P-998 series (position cites in test files).

The module docstring of tests/test_supervisor_sentinel_selfheal.py cited ten producer
positions (``agents/_supervisor_common.py:405`` / ``:328`` / ``:353`` / ``:342-358`` and
a symbol table ``_supervisor_common.py:50`` / ``:51`` / ``:307`` / ``:405`` / ``:264`` /
``:229`` plus ``supervisor.py:400-404``) and every one had drifted (``acquire_lock`` is
now at a different line and holds two O_EXCL sites, and ``_reassert_sentinel`` holds a
third; ``Supervisor.stop`` no longer unlinks a pair, it calls
``release_lock_ownership`` then ``release_lock_files``).

Each cite now names the file and the function. This guard pins the repair:

  1. no ``name.ext:NNN`` and no space-led ``:NNN`` position cite in the file (a regex
     positive control proves the patterns still match the old shapes);
  2. the replacement prose is present;
  3. every named symbol still resolves in its file, read from the AST of the real
     source (never a text search a comment could satisfy), with a positive control on
     the resolver; ``acquire_lock`` still creates the sentinel with ``O_EXCL`` and
     ``Supervisor.stop`` still calls both release helpers;
  4. the file is ASCII and LF and still parses.

Tier-1, read-only.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "tests" / "test_supervisor_sentinel_selfheal.py"

_POSITION_CITE = re.compile(r"\b[\w./-]+\.(?:js|mjs|html|py|css|json|ps1):\d+")
_BARE_CITE = re.compile(r"\s:\d{2,4}(?:-\d+)?\b")

_REPLACEMENT_PROSE = (
    "(agents/_supervisor_common.py acquire_lock: the first exclusive create and the",
    "reclaim retry after a stale sentinel is removed)",
    "(agents/supervisor.py Supervisor.stop, through",
    "``release_lock_ownership`` then ``release_lock_files``)",
    "(the stale-sentinel branch of ``acquire_lock``)",
    "_supervisor_common.STATE_DIR                  (module-level assignment)",
    "_supervisor_common.LOCKFILE                   (module-level assignment)",
    "agents.supervisor.Supervisor.stop release pair (release_lock_ownership,",
)

_COMMON = "agents/_supervisor_common.py"
_SUPERVISOR = "agents/supervisor.py"

# (file, kind, name): kind is "func" (module-level def), "var" (module-level assignment)
# or "method" (Class.name).
_SYMBOLS = (
    (_COMMON, "var", "STATE_DIR"),
    (_COMMON, "var", "LOCKFILE"),
    (_COMMON, "func", "acquire_lock"),
    (_COMMON, "func", "refresh_lock"),
    (_COMMON, "func", "_pid_alive"),
    (_COMMON, "func", "_atomic_write_json"),
    (_COMMON, "func", "_reassert_sentinel"),
    (_COMMON, "func", "release_lock_ownership"),
    (_COMMON, "func", "release_lock_files"),
    (_SUPERVISOR, "method", "Supervisor.stop"),
)

_FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _text(path: Path) -> str:
    return path.read_bytes().decode("ascii")


def _tree(rel: str) -> ast.Module:
    return ast.parse((ROOT / rel).read_text(encoding="utf-8"))


def _find(rel: str, kind: str, name: str):
    """The AST node for a module-level func / var or a Class.method; None if absent."""
    tree = _tree(rel)
    if kind == "func":
        return next((n for n in tree.body if isinstance(n, _FUNCS) and n.name == name), None)
    if kind == "var":
        for n in tree.body:
            if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name) and n.target.id == name:
                return n
            if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in n.targets):
                return n
        return None
    cls_name, meth = name.split(".")
    for c in tree.body:
        if isinstance(c, ast.ClassDef) and c.name == cls_name:
            for m in c.body:
                if isinstance(m, _FUNCS) and m.name == meth:
                    return m
    return None


def _calls_name(node, name: str) -> bool:
    return any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == name
               for n in ast.walk(node))


def _uses_o_excl(node) -> bool:
    return any(isinstance(n, ast.Attribute) and n.attr == "O_EXCL"
               and isinstance(n.value, ast.Name) and n.value.id == "os"
               for n in ast.walk(node))


def test_target_carries_no_position_cite():
    text = _text(TARGET)
    found = _POSITION_CITE.findall(text) + _BARE_CITE.findall(text)
    assert not found, f"position cites came back in {TARGET.name}: {found}"


def test_position_cite_patterns_match_the_old_shapes():
    """Positive control: the patterns must have caught every shape that was there."""
    for old in (
        "``refresh_lock`` (agents/_supervisor_common.py:405).",
        "  (agents/_supervisor_common.py:328 and the reclaim retry at :353), holding a",
        "removes BOTH (agents/supervisor.py:400-404) - which is",
        "  _supervisor_common.STATE_DIR                  (_supervisor_common.py:50)",
        "  agents.supervisor.Supervisor.stop unlink pair (supervisor.py:400-404)",
    ):
        assert _POSITION_CITE.search(old), old
    for old in (
        "the reclaim retry at :353), holding a",
        "(``acquire_lock`` :342-358). But a LIVE pid",
    ):
        assert _BARE_CITE.search(old), old
    for fine in ("agents/_supervisor_common.py acquire_lock", "[:200] slice", "x.py::test", "02:54 to 20:44",
                 "(module-level assignment)"):
        assert not _POSITION_CITE.search(fine), fine
        assert not _BARE_CITE.search(fine), fine


def test_replacement_prose_present():
    text = _text(TARGET)
    missing = [s for s in _REPLACEMENT_PROSE if s not in text]
    assert not missing, f"replacement prose lost: {missing}"


def test_every_named_symbol_resolves_in_its_file():
    assert len(_SYMBOLS) == 10
    bad = [s for s in _SYMBOLS if _find(*s) is None]
    assert not bad, f"symbols the docstring names no longer resolve: {bad}"


def test_symbol_resolver_rejects_a_missing_name():
    """Positive control: the resolver is not vacuously true."""
    assert _find(_COMMON, "func", "acquire_lock") is not None
    assert _find(_COMMON, "func", "_no_such") is None
    assert _find(_COMMON, "var", "_NO_SUCH") is None
    assert _find(_SUPERVISOR, "method", "Supervisor._no_such") is None
    assert _find(_SUPERVISOR, "method", "NoSuchClass.stop") is None


def test_acquire_lock_still_creates_the_sentinel_with_o_excl():
    assert _uses_o_excl(_find(_COMMON, "func", "acquire_lock"))
    assert _uses_o_excl(_find(_COMMON, "func", "_reassert_sentinel"))
    # positive control: a function that never creates the sentinel fails the predicate
    assert not _uses_o_excl(_find(_COMMON, "func", "refresh_lock"))


def test_supervisor_stop_still_calls_both_release_helpers():
    node = _find(_SUPERVISOR, "method", "Supervisor.stop")
    assert _calls_name(node, "release_lock_ownership")
    assert _calls_name(node, "release_lock_files")
    # positive control: a function that calls neither fails the predicate
    other = _find(_COMMON, "func", "refresh_lock")
    assert not _calls_name(other, "release_lock_files")


def test_target_is_ascii_lf_and_parses():
    raw = TARGET.read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw
    ast.parse(raw.decode("ascii"))
