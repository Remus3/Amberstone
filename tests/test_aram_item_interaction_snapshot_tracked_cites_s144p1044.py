"""S144-P-1044: test_aram_item_interaction_snapshot_tracked.py names its producers by symbol.

Slice 28 of the S144-P-998 series (position cites in test files).

The RM-111 snapshot-tracked test located the code it pins by
``dashboard/_deterministic_coaching.py:1306-1322`` (and ``:1316-1320``, ``:1312-1320``,
``:1321-1322``), ``core/aram_item_interaction_context.py:139-141`` and ``:274-276``,
and ``core/aram_item_interaction.py:174-177`` and ``:619``. Measured against HEAD
every one had drifted: the sentinel filter lives in ``shadow_log_aram_coach``, the
OSError degrade moved into ``_read_snapshot``, the champions.json read is
``_load_champion_names`` and the selection-bias correction is
``_expected_win_for_team``. Each cite now names its symbol.

This guard pins the repair:

  1. no ``name.ext:NNN`` position cite in the file (a regex positive control proves
     the pattern still matches the old shapes and ignores ports and clock times);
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
TARGET = ROOT / "tests" / "test_aram_item_interaction_snapshot_tracked.py"

_POSITION_CITE = re.compile(r"\b[\w./-]+\.(?:js|mjs|html|py|css|json|ps1):\d+")
_BARE_CITE = re.compile(r"[\s()]:(?!(?:2999|8\d{3})\b)\d{2,4}(?:-\d+)?\b")
_LINE_CITE = re.compile(r"\bline[- ]\d+\b")

_REPLACEMENT_PROSE = (
    "``shadow_log_aram_coach`` in dashboard/_deterministic_coaching.py sources",
    "(absent file) - ``_read_snapshot`` in core/aram_item_interaction_context.py",
    "``item_interaction_cues`` in core/aram_item_interaction_context.py returns ``{}`` when the index is empty",
    "the ``shadow_log_aram_coach`` call site in dashboard/_deterministic_coaching.py swallows",
    "(``_load_champion_names`` in core/aram_item_interaction.py);",
    "(``_expected_win_for_team`` in core/aram_item_interaction.py).",
    "the only log is the RM-439 once-per-streak warning from ``_get_index``",
    "The assertion mirrors the sentinel filter in ``shadow_log_aram_coach``",
    "Replays the ``shadow_log_aram_coach`` sentinel filter in dashboard/_deterministic_coaching.py verbatim",
)

# (file, qualname): a function, method or module-level name the prose names.
_SYMBOLS = (
    ("dashboard/_deterministic_coaching.py", "shadow_log_aram_coach"),
    ("core/aram_item_interaction_context.py", "_read_snapshot"),
    ("core/aram_item_interaction_context.py", "item_interaction_cues"),
    ("core/aram_item_interaction_context.py", "_get_index"),
    ("core/aram_item_interaction.py", "_load_champion_names"),
    ("core/aram_item_interaction.py", "_expected_win_for_team"),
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


def _resolves(rel: str, name: str, root: Path = ROOT) -> bool:
    tree = ast.parse((root / rel).read_text(encoding="utf-8"))
    return any(_binds(n, name) for n in tree.body)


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
        "``dashboard/_deterministic_coaching.py:1306-1322`` sources the",
        "(absent file) - core/aram_item_interaction_context.py:139-141.",
        "{}`` - dashboard/_deterministic_coaching.py:1321-1322.",
        "(core/aram_item_interaction.py:174-177);",
        "selection-bias correction (core/aram_item_interaction.py:619).",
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
    """The table must not list a name the target does not name (no dead rows)."""
    text = _text(TARGET)
    unnamed = [n for _r, n in _SYMBOLS if n not in text]
    assert not unnamed, f"table rows the target never names: {unnamed}"


def test_symbol_resolver_rejects_a_missing_name():
    """Positive control: the resolver is not vacuously true."""
    assert _resolves("core/aram_item_interaction.py", "_load_champion_names")
    assert not _resolves("core/aram_item_interaction.py", "no_such_fn")
    assert not _resolves("core/aram_item_interaction_context.py", "_load_index_gone")


def test_target_is_ascii_lf_and_parses():
    raw = TARGET.read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw
    ast.parse(raw.decode("ascii"))
