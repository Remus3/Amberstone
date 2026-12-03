"""S144-P-1026: tests/test_tft_round_labels_rm858.py names its producers by symbol.

Slice 19 of the S144-P-998 series (position cites in test files).

The RM-858 regression test's docstring located the code it guards by bare ``:NNN``
positions (``TftLiveAnalysis`` ``:401``, ``_AUGMENT_ROUNDS`` ``:415``, ``_loop``
``:500``, ``round_schedule`` ``:271``, ``resolve_set`` ``:140``, ``GOD_ROUNDS``
``:65`` and so on) plus two ``pre-fix :NNN`` marks. Measured against HEAD every one
had drifted (the class is at a different line, ``round_schedule`` moved by about 360
lines, ``tft_set.ROOT`` is not at 38). Each now names the symbol.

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
TARGET = ROOT / "tests" / "test_tft_round_labels_rm858.py"

_POSITION_CITE = re.compile(r"\b[\w./-]+\.(?:js|mjs|html|py|css|json|ps1):\d+")
# A bare ``(:660`` / `` :20-25`` / `` :373`` position; a port is not one.
_BARE_CITE = re.compile(r"[\s(]:(?!(?:2999|8\d{3})\b)\d{2,4}(?:-\d+)?\b")
_LINE_CITE = re.compile(r"\bline[- ]\d+\b")

_REPLACEMENT_PROSE = (
    "named by symbol (a line number drifts the moment the file above it is edited)",
    "the `TftLiveAnalysis` class, its class attributes `_AUGMENT_ROUNDS` and "
    "`_CAROUSEL_EVENTS`",
    "the `_is_god_round` static method and `_loop`",
    "all set in `__init__`",
    "the god / augment branch of `_loop`",
    "tft/tft_state_reader.py `round_schedule`.",
    "`resolve_set`.",
    "`PVE_ROUNDS` and `GOD_ROUNDS`.",
    "(the class attribute the fix removed)",
    "(its god-round branch before the fix)",
)

# (file, symbol, kind): "mod" = module-level binding, "class" = bound in the
# TftLiveAnalysis class body, "local" = bound anywhere in the file.
_SYMBOLS = (
    ("tft/tft_live_analysis.py", "TftLiveAnalysis", "mod"),
    ("tft/tft_live_analysis.py", "_AUGMENT_ROUNDS", "class"),
    ("tft/tft_live_analysis.py", "_CAROUSEL_EVENTS", "class"),
    ("tft/tft_live_analysis.py", "_is_god_round", "class"),
    ("tft/tft_live_analysis.py", "_loop", "class"),
    ("tft/tft_live_analysis.py", "_is_carousel_or_spectate", "class"),
    ("tft/tft_live_analysis.py", "_run_cycle", "class"),
    ("tft/tft_live_analysis.py", "_running", "local"),
    ("tft/tft_live_analysis.py", "_force_flag", "local"),
    ("tft/tft_live_analysis.py", "_last_round", "local"),
    ("tft/tft_live_analysis.py", "_last_vision", "local"),
    ("tft/tft_live_analysis.py", "_round_start_time", "local"),
    ("tft/tft_live_analysis.py", "_scanned_planning", "local"),
    ("tft/tft_live_analysis.py", "_coach_state", "local"),
    ("tft/tft_state_reader.py", "round_schedule", "mod"),
    ("tft/tft_set.py", "ROOT", "mod"),
    ("tft/tft_set.py", "FALLBACK_SET", "mod"),
    ("tft/tft_set.py", "ENV_PIN", "mod"),
    ("tft/tft_set.py", "clear_live_set", "mod"),
    ("tft/tft_set.py", "resolve_set", "mod"),
    ("tft/tft_pbe_data.py", "PVE_ROUNDS", "mod"),
    ("tft/tft_pbe_data.py", "GOD_ROUNDS", "mod"),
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
    if kind == "class":
        for top in tree.body:
            if isinstance(top, ast.ClassDef) and top.name == "TftLiveAnalysis":
                return any(_binds(n, name) for n in top.body)
        return False
    if kind == "local":
        return any(_binds(n, name) for n in ast.walk(tree))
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
        "tft/tft_live_analysis.py  `TftLiveAnalysis` :401, `_AUGMENT_ROUNDS` :415,",
        "`_is_god_round` :490, `_loop` :500 and the attributes it reads",
        "all set in `__init__` :417-426; `_coach_state` via",
        "the module-level `time` import :10, and `_run_cycle` :525.",
        "`TftLiveAnalysis._GOD_ROUNDS` (pre-fix :403)",
        "and `_loop` (pre-fix :484) ran a vision",
        "tft/tft_state_reader.py  `round_schedule` :271.",
        "`clear_live_set` :110, `resolve_set` :140.",
        "see tft/tft_pbe_data.py:65 for the table",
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


def test_symbol_resolver_rejects_a_missing_name():
    """Positive control: the resolver is not vacuously true."""
    assert _resolves("tft/tft_set.py", "resolve_set", "mod")
    assert _resolves("tft/tft_live_analysis.py", "_running", "local")
    assert _resolves("tft/tft_live_analysis.py", "_is_god_round", "class")
    assert not _resolves("tft/tft_set.py", "no_such_fn", "mod")
    assert not _resolves("tft/tft_live_analysis.py", "_running", "class")
    assert not _resolves("tft/tft_live_analysis.py", "_is_god_round", "mod")
    assert not _resolves("tft/tft_state_reader.py", "_running", "local")


def test_target_is_ascii_lf_and_parses():
    raw = TARGET.read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw
    ast.parse(raw.decode("ascii"))
