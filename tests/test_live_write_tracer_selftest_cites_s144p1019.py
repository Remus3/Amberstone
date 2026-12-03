"""S144-P-1019: the live-write-tracer self-test names its symbols, not a line snapshot.

Slice 16 of the S144-P-998 series (position cites in test files); it acts on the
S144-P-1018 NEXT CANDIDATE scan (test files still carrying ``name.ext:NNN`` cites).

The module docstring, two docstrings and seven comments of
tests/test_live_write_tracer_selftest.py located ten sites in tools/live_write_tracer.py by
``:NNN`` position (``:60-66``, ``:111``, ``:172-177``, ``:40-49``, ``:410-418``,
``:486-490``, ``:504-510``, ``:351-377``, ``:353-360``, ``:510``). Every position had
drifted. Each now names the symbol or the docstring paragraph.

This guard pins the repair:

  1. no ``name.ext:NNN`` and no space- or paren-led ``:NNN`` position cite in the file
     (a regex positive control proves the patterns still match the old shapes);
  2. the replacement prose is present;
  3. every named symbol still resolves, read from the AST of the real source (never a
     text search a comment could satisfy), with a positive control on the resolver; a
     dotted name must sit in that class body;
  4. the file is ASCII and LF and still parses.

Tier-1, read-only.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "tests" / "test_live_write_tracer_selftest.py"
_SRC = "tools/live_write_tracer.py"

_POSITION_CITE = re.compile(r"\b[\w./-]+\.(?:js|mjs|html|py|css|json|ps1):\d+")
_BARE_CITE = re.compile(r"[\s(]:(?!2999\b)\d{2,4}(?:-\d+)?\b")

_REPLACEMENT_PROSE = (
    "(the STATED LIMIT section of the `tools/live_write_tracer.py` module docstring)",
    "inside `_WATCH_SUBTREES` (a tuple in `tools/live_write_tracer.py`)",
    "(`_Tracer.key_for` in `tools/live_write_tracer.py`)",
    "(the `wrote_units` paragraph of the `tools/live_write_tracer.py` module docstring)",
    "(`_is_xdist_controller` in `tools/live_write_tracer.py`)",
    "(the `worker` suffix in `pytest_configure` of `tools/live_write_tracer.py`)",
    "(the `io.open = traced_open` patch in `pytest_configure` of `tools/live_write_tracer.py`)",
    "(`_build_report` in `tools/live_write_tracer.py`)",
    "(the `opened_only` loop of `_build_report` in `tools/live_write_tracer.py`)",
    "Deleting `io.open = traced_open` in `pytest_configure` of `tools/live_write_tracer.py` reds",
)

# ``name`` = a module-level binding; ``Class.member`` = a member of that class body.
_SYMBOLS = (
    "_WATCH_SUBTREES",
    "_TMP_PATH_MARKER",
    "_Tracer",
    "_Tracer.key_for",
    "_is_xdist_controller",
    "pytest_configure",
    "_build_report",
)

_FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _text(path: Path) -> str:
    return path.read_bytes().decode("ascii")


def _binds(node: ast.AST, name: str) -> bool:
    if isinstance(node, (*_FUNCS, ast.ClassDef)) and node.name == name:
        return True
    if isinstance(node, ast.AnnAssign):
        return isinstance(node.target, ast.Name) and node.target.id == name
    if isinstance(node, ast.Assign):
        return any(isinstance(t, ast.Name) and t.id == name for t in node.targets)
    return False


def _resolves(name: str, rel: str = _SRC, root: Path = ROOT) -> bool:
    tree = ast.parse((root / rel).read_text(encoding="utf-8"))
    parts = name.split(".")
    if len(parts) == 1:
        return any(_binds(n, name) for n in tree.body)
    owner = next((n for n in tree.body
                  if isinstance(n, ast.ClassDef) and n.name == parts[0]), None)
    if owner is None or len(parts) != 2:
        return False
    return any(_binds(n, parts[1]) for n in owner.body)


def test_target_carries_no_position_cite():
    text = _text(TARGET)
    found = _POSITION_CITE.findall(text) + _BARE_CITE.findall(text)
    assert not found, f"position cites came back in {TARGET.name}: {found}"


def test_position_cite_patterns_match_the_old_shapes():
    """Positive control: the patterns must catch every shape that was there."""
    for old in (
        "(`tools/live_write_tracer.py:60-66`). A test that shells out",
        "`_WATCH_SUBTREES` (`tools/live_write_tracer.py:111`). Nothing here",
        "(`tools/live_write_tracer.py:172-177`), on purpose.",
        "Deleting `io.open = traced_open` at `tools/live_write_tracer.py:510` reds",
        "the report path is suffixed per worker (:486-490) and",
    ):
        assert _POSITION_CITE.search(old) or _BARE_CITE.search(old), old
    for fine in ("a fresh direct :2999 read and a", "x.py::test", "02:54 to 20:44"):
        assert not _POSITION_CITE.search(fine), fine
        assert not _BARE_CITE.search(fine), fine


def test_replacement_prose_present():
    folded = re.sub(r"\s+", " ", _text(TARGET))
    missing = [s for s in _REPLACEMENT_PROSE if re.sub(r"\s+", " ", s) not in folded]
    assert not missing, f"replacement prose lost in {TARGET.name}: {missing}"


def test_every_named_symbol_resolves_in_its_file():
    bad = [s for s in _SYMBOLS if not _resolves(s)]
    assert not bad, f"symbols the target names no longer resolve: {bad}"


def test_every_symbol_the_target_names_is_listed_here():
    """Each symbol the replacement prose names must be in the table above."""
    folded = _text(TARGET)
    for needle in ("_WATCH_SUBTREES", "_Tracer.key_for", "_is_xdist_controller",
                   "pytest_configure", "_build_report"):
        assert needle in folded, needle
        assert needle in _SYMBOLS or needle.split(".")[0] in _SYMBOLS, needle


def test_symbol_resolver_rejects_a_missing_name():
    """Positive control: the resolver is not vacuously true."""
    assert _resolves("_Tracer.key_for")
    assert _resolves("pytest_configure")
    assert not _resolves("key_for")  # a method is not module level
    assert not _resolves("_Tracer.no_such")
    assert not _resolves("NoSuch.key_for")
    assert not _resolves("_NO_SUCH")
    assert not _resolves("_Tracer.key_for.inner")  # only one dotted level is modelled


def test_target_is_ascii_lf_and_parses():
    raw = TARGET.read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw
    ast.parse(raw.decode("ascii"))
