"""S144-P-1027: tests/test_tft_coach_prompt_rm845.py names its producers by symbol.

Slice 20 of the S144-P-998 series (position cites in test files).

The RM-845 regression test's docstring located the code it guards by bare
``name.py:NNN`` positions (``tft/tft_coach_engine.py:22-75``, ``tft/tft_set.py:140``,
``:445 _parse_response``, ``:746 _run (system=... at :771)``, ``tft_roll_odds.py:93``,
``tft_state_reader.py:164`` and so on). Measured against HEAD every one had drifted
(``resolve_set`` is at a different line, ``_parse_response`` moved by about 200
lines, ``round_schedule`` is not at 164). Each now names the symbol.

This guard pins the repair:

  1. no ``name.ext:NNN``, bare ``:NNN`` or ``line N`` position cite in the file (a
     regex positive control proves the patterns still match the old shapes and still
     ignore ports);
  2. the replacement prose is present;
  3. every symbol the prose now names still resolves, read from the AST of the real
     source (never a text search a comment could satisfy);
  4. the file is ASCII and LF and still parses.

Tier-1, read-only.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "tests" / "test_tft_coach_prompt_rm845.py"

_POSITION_CITE = re.compile(r"\b[\w./-]+\.(?:js|mjs|html|py|css|json|ps1):\d+")
# A bare ``(:660`` / `` :20-25`` / ``):24-177`` position (a cite glued to a
# closing paren was a blind spot of the sibling patterns); a port is not one.
_BARE_CITE = re.compile(r"[\s()]:(?!(?:2999|8\d{3})\b)\d{2,4}(?:-\d+)?\b")
_LINE_CITE = re.compile(r"\bline[- ]\d+\b")

_REPLACEMENT_PROSE = (
    "named by symbol (a line number\ndrifts the moment the file above it is edited)",
    "tft/tft_coach_engine.py `TFT_SYSTEM_PROMPT` - 3471 chars",
    "tft/tft_set.py `resolve_set` defaults to the newest ingested set,",
    "`TFT_PBE_SYSTEM_PROMPT` - 9821",
    "`_parse_response` rewrote every \"carousel\"",
    "tft/tft_set.py `ROOT`, `ENV_PIN`, `note_live_set`, `clear_live_set`,",
    "`resolve_set`, `comp_state` (patched so the gitignored live",
    "`FIELD_MAP`, `_parse_response`, `TftCoachEngine`,",
    "its `_run` (the `system=` block is built there by `_system_prompt`) and",
    "tft/tft_roll_odds.py\n    `load_constants`",
    "tft/tft_state_reader.py `round_schedule`; the PBE",
)

# (file, symbol, kind): "mod" = module-level binding, "engine" = bound in the
# TftCoachEngine class body.
_SYMBOLS = (
    ("tft/tft_coach_engine.py", "FIELD_MAP", "mod"),
    ("tft/tft_coach_engine.py", "_parse_response", "mod"),
    ("tft/tft_coach_engine.py", "_system_prompt", "mod"),
    ("tft/tft_coach_engine.py", "TftCoachEngine", "mod"),
    ("tft/tft_coach_engine.py", "_run", "engine"),
    ("tft/tft_coach_engine.py", "_write_fields", "engine"),
    ("tft/tft_set.py", "ROOT", "mod"),
    ("tft/tft_set.py", "ENV_PIN", "mod"),
    ("tft/tft_set.py", "note_live_set", "mod"),
    ("tft/tft_set.py", "clear_live_set", "mod"),
    ("tft/tft_set.py", "resolve_set", "mod"),
    ("tft/tft_set.py", "comp_state", "mod"),
    ("tft/tft_roll_odds.py", "load_constants", "mod"),
    ("tft/tft_state_reader.py", "round_schedule", "mod"),
)

# Named only as history: removed by the RM-845 fix / RM-292 (b), so they must NOT
# resolve any more (a name that comes back means the prose is stale).
_GONE = (
    ("tft/tft_coach_engine.py", "TFT_SYSTEM_PROMPT"),
)

_FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _text(path: Path) -> str:
    return path.read_bytes().decode("ascii")


def _binds(node: ast.AST, name: str) -> bool:
    if isinstance(node, (*_FUNCS, ast.ClassDef)) and node.name == name:
        return True
    if isinstance(node, ast.AnnAssign):
        t = node.target
        if isinstance(t, ast.Name):
            return t.id == name
        return isinstance(t, ast.Attribute) and t.attr == name
    if isinstance(node, ast.Assign):
        return any(
            (isinstance(t, ast.Name) and t.id == name)
            or (isinstance(t, ast.Attribute) and t.attr == name)
            for t in node.targets
        ) or any(
            isinstance(e, ast.Attribute) and e.attr == name
            for t in node.targets if isinstance(t, ast.Tuple) for e in t.elts
        )
    return False


def _resolves(rel: str, name: str, kind: str, root: Path = ROOT) -> bool:
    tree = ast.parse((root / rel).read_text(encoding="utf-8"))
    if kind == "mod":
        return any(_binds(n, name) for n in tree.body)
    if kind == "engine":
        for top in tree.body:
            if isinstance(top, ast.ClassDef) and top.name == "TftCoachEngine":
                return any(_binds(n, name) for n in top.body)
        return False
    raise ValueError(kind)


def _flat(text: str) -> str:
    """Fold whitespace and docstring line leads so prose may wrap."""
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
        "tft/tft_coach_engine.py:22-75 TFT_SYSTEM_PROMPT - 3471 chars of",
        "tft/tft_set.py:140 resolve_set() defaults to the newest",
        "tft/tft_pbe_engine.py (removed, RM-292 b):24-177 TFT_PBE_SYSTEM_PROMPT",
        "tft/tft_set.py:38 ROOT, :43 ENV_PIN, :101 note_live_set, :110",
        "clear_live_set, :140 resolve_set, :192 comp_state (patched so the",
        "TftCoachEngine, :746 _run (system=... at :771), :789 _write_fields",
        "the roll constants (tft/tft_roll_odds.py:93",
        "see the schedule at line 164 of the reader",
    ):
        assert _cites(old), old
    for fine in ("the :8888 TFT routes resolve", "whenever :2999 is down",
                 "real GETs to :8889/latest-lcu", "x.py::test", "02:54 to 20:44",
                 "a :8860 restart"):
        assert not _cites(fine), fine


def test_replacement_prose_present():
    flat = _flat(_text(TARGET))
    missing = [s for s in _REPLACEMENT_PROSE if _flat(s) not in flat]
    assert not missing, f"replacement prose lost in {TARGET.name}: {missing}"


def test_every_named_symbol_resolves_in_its_file():
    bad = [(r, n) for r, n, k in _SYMBOLS if not _resolves(r, n, k)]
    assert not bad, f"symbols the target names no longer resolve: {bad}"


def test_every_symbol_is_actually_named_by_the_target():
    """The table must not list a symbol the target does not name (no dead rows)."""
    text = _text(TARGET)
    unnamed = [n for _r, n, _k in _SYMBOLS if n not in text]
    assert not unnamed, f"table rows the target never names: {unnamed}"


def test_history_only_names_are_gone_from_their_files():
    """TFT_SYSTEM_PROMPT is named as the pre-fix state: it must stay removed."""
    text = _text(TARGET)
    back = [(r, n) for r, n in _GONE if _resolves(r, n, "mod")]
    assert not back, f"a name the prose calls removed resolves again: {back}"
    assert all(n in text for _r, n in _GONE)


def test_symbol_resolver_rejects_a_missing_name():
    """Positive control: the resolver is not vacuously true."""
    assert _resolves("tft/tft_set.py", "resolve_set", "mod")
    assert _resolves("tft/tft_coach_engine.py", "_run", "engine")
    assert not _resolves("tft/tft_set.py", "no_such_fn", "mod")
    assert not _resolves("tft/tft_coach_engine.py", "_run", "mod")
    assert not _resolves("tft/tft_coach_engine.py", "_parse_response", "engine")
    assert not _resolves("tft/tft_state_reader.py", "_run", "engine")


def test_target_is_ascii_lf_and_parses():
    raw = TARGET.read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw
    ast.parse(raw.decode("ascii"))
