"""S144-P-1036: tests/test_item_advisor_empty_cache.py names its producers by symbol.

Slice 24 of the S144-P-998 series (position cites in test files).

The slice-E true-audit test's module docstring located the code it audits by bare
``(:336-337)`` / ``(:373-380)`` / ``(:602-604)`` / ``(:615-616)`` / ``(:394-403)`` /
``:397`` / ``(:272-283)`` positions in item_advisor.py plus
``app/_game_lifecycle.py:482-488`` and ``tools/build_portable.py:134-135``. Measured
against HEAD every one had drifted (``resolve_build`` now starts at 355,
``_load_exclusions`` at 418, ``_load_matchup_weights`` at 293), and the build_portable
claim is history: ``_RUNTIME_DIRS`` is gone from that module. Each cite now names the
symbol, and the portable claim is dated to 9706c65c7.

This guard pins the repair:

  1. no ``name.ext:NNN``, bare ``:NNN`` or ``line N`` position cite in the file (a
     regex positive control proves the patterns still match the old shapes and still
     ignore ports);
  2. the replacement prose is present;
  3. every symbol the prose names still resolves, read from the AST of the real
     source (never a text search a comment could satisfy);
  4. the file is ASCII and LF and still parses.

Tier-1, read-only.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "tests" / "test_item_advisor_empty_cache.py"

_POSITION_CITE = re.compile(r"\b[\w./-]+\.(?:js|mjs|html|py|css|json|ps1):\d+")
# A bare ``(:660`` / `` :20-25`` / ``):24-177`` position; a port is not one.
_BARE_CITE = re.compile(r"[\s()]:(?!(?:2999|8\d{3})\b)\d{2,4}(?:-\d+)?\b")
_LINE_CITE = re.compile(r"\bline[- ]\d+\b")

_REPLACEMENT_PROSE = (
    "each site is named by symbol,",
    "so it survives an edit above it):",
    "its ``champion not in CHAMPION_BUILDS`` early return",
    "the empty-remaining return at the end of the function",
    "the ``get_purchase_advice`` call in ``app/_game_lifecycle.py``",
    "``_load_exclusions`` cached ``{}`` PERMANENTLY",
    "(its ``is not None`` sentinel)",
    "``tools/build_portable.py`` (``_RUNTIME_DIRS``, since removed)",
    "The sibling ``_load_matchup_weights`` took the opposite branch",
)

# (file, qualname): a function, method or module-level name the prose names.
_SYMBOLS = (
    ("item_advisor.py", "resolve_build"),
    ("item_advisor.py", "CHAMPION_BUILDS"),
    ("item_advisor.py", "get_purchase_advice"),
    ("item_advisor.py", "is_redundant"),
    ("item_advisor.py", "_load_exclusions"),
    ("item_advisor.py", "_load_matchup_weights"),
)

_FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _text(path: Path) -> str:
    return path.read_bytes().decode("ascii")


def _binds(node: ast.AST, name: str) -> bool:
    if isinstance(node, (*_FUNCS, ast.ClassDef)):
        return node.name == name
    if isinstance(node, ast.AnnAssign):
        return isinstance(node.target, ast.Name) and node.target.id == name
    if isinstance(node, ast.Assign):
        return any(isinstance(t, ast.Name) and t.id == name for t in node.targets)
    return False


def _body_of(rel: str, qualname: str, root: Path = ROOT):
    """Return (the node list that binds the leaf, the leaf name) or (None, leaf)."""
    tree = ast.parse((root / rel).read_text(encoding="utf-8"))
    body = tree.body
    *owners, leaf = qualname.split(".")
    for owner in owners:
        scope = [n for n in body if isinstance(n, ast.ClassDef) and n.name == owner]
        if not scope:
            return None, leaf
        body = scope[0].body
    return body, leaf


def _resolves(rel: str, qualname: str, root: Path = ROOT) -> bool:
    body, leaf = _body_of(rel, qualname, root)
    return body is not None and any(_binds(n, leaf) for n in body)


def _flat(text: str) -> str:
    """Fold whitespace so prose may wrap across docstring lines."""
    return re.sub(r"\s+", " ", text)


def _cites(text: str) -> list[str]:
    return (_POSITION_CITE.findall(text) + _BARE_CITE.findall(text)
            + _LINE_CITE.findall(text))


def test_target_carries_no_position_cite():
    found = _cites(_text(TARGET))
    assert not found, f"position cites came back in {TARGET.name}: {found}"


def test_position_cite_patterns_match_the_old_shapes():
    """Positive control: the patterns must catch every shape that was there."""
    for old in (
        "empty for an UNKNOWN champion (:336-337)",
        "or exclusion-redundant (:373-380). ``get_purchase_advice`` (:602-604) then",
        "its \"BUILD COMPLETE\" branch (:615-616) is dead",
        "``app/_game_lifecycle.py:482-488`` always passes",
        "``_load_exclusions`` (:394-403) caches",
        "sentinel ``is not None`` at :397",
        "``tools/build_portable.py:134-135`` creates",
        "``_load_matchup_weights`` (:272-283) takes",
        "see the schedule at line 164 of the reader",
    ):
        assert _cites(old), old
    for fine in ("the :8889 relay", "whenever :2999 is down",
                 "real GETs to :8889/latest-lcu", "x.py::test", "02:54 to 20:44",
                 "INTERVAL = 1.0s", "a :8860 restart"):
        assert not _cites(fine), fine


def test_replacement_prose_present():
    flat = _flat(_text(TARGET))
    missing = [s for s in _REPLACEMENT_PROSE if _flat(s) not in flat]
    assert not missing, f"replacement prose lost in {TARGET.name}: {missing}"


def test_every_named_symbol_resolves_in_its_file():
    bad = [(r, n) for r, n in _SYMBOLS if not _resolves(r, n)]
    assert not bad, f"symbols the target names no longer resolve: {bad}"


def test_every_symbol_is_actually_named_by_the_target():
    """The table must not list a symbol the target does not name (no dead rows)."""
    text = _text(TARGET)
    unnamed = [n for _r, n in _SYMBOLS if n.rsplit(".", 1)[-1] not in text]
    assert not unnamed, f"table rows the target never names: {unnamed}"


def test_symbol_resolver_rejects_a_missing_name():
    """Positive control: the resolver is not vacuously true."""
    assert _resolves("item_advisor.py", "resolve_build")
    assert _resolves("item_advisor.py", "CHAMPION_BUILDS")
    assert not _resolves("item_advisor.py", "no_such_fn")
    assert not _resolves("item_advisor.py", "NoSuchClass.resolve_build")
    assert not _resolves("item_advisor.py", "CHAMPION_BUILDS.inner")


def test_target_is_ascii_lf_and_parses():
    raw = TARGET.read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw
    ast.parse(raw.decode("ascii"))
