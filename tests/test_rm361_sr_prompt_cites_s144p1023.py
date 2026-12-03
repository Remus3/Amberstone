"""S144-P-1023: tests/test_rm361_sr_prompt_sanitize_bypass.py names its producers by symbol.

Slice 18 of the S144-P-998 series (position cites in test files); it acts on the
S144-P-1020 NEXT CANDIDATE.

The RM-361 regression test located the code it guards by ``name.ext:NNN`` and bare
``:NNN`` positions (``core/prompt_sanitize.py:213`` and ``:169-171``,
``_sr_prompt.py:417`` / ``:449`` / ``:373`` / ``:386`` / ``:416``,
``coach_integration/_sr_prompt.py:309-347``, ``composition_advisor.py:275-311``).
Measured against HEAD every one had drifted (line 213 of the sanitizer is the
``_neutralise`` return, line 417 of the prompt builder is the ``game_mode`` clean,
line 373 sits before the comps are read at all). Each now names the file and the
function, constant or branch that does the work.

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
TARGET = ROOT / "tests" / "test_rm361_sr_prompt_sanitize_bypass.py"

_POSITION_CITE = re.compile(r"\b[\w./-]+\.(?:js|mjs|html|py|css|json|ps1):\d+")
# A bare ``(:660`` / `` :20-25`` / `` :373`` position; a port is not one.
_BARE_CITE = re.compile(r"[\s(]:(?!(?:2999|8\d{3})\b)\d{2,4}(?:-\d+)?\b")
_LINE_CITE = re.compile(r"\bline[- ]\d+\b")

_REPLACEMENT_PROSE = (
    "`clean` in core/prompt_sanitize.py tokenises",
    "role-marker entries of `_INJECTION_PATTERNS` in core/prompt_sanitize.py",
    "the `elif enemy_list:` branch of `_build_user_prompt`",
    "the COMPOSITION ANALYSIS block at the end of `_build_user_prompt`",
    "-- Site 1: enemy_comp, the `elif enemy_list:` note line",
    "-- Site 2: comp_context, the COMPOSITION ANALYSIS block",
    "The raw re-read of enemy_comp must not reach the note line.",
    "the ENEMY TEAM line and the note line together",
    "`comp_context_str` in composition_advisor.py",
)

# (file, symbol, kind): "mod" = module-level binding, "local" = bound anywhere.
_SYMBOLS = (
    ("core/prompt_sanitize.py", "clean", "mod"),
    ("core/prompt_sanitize.py", "_INJECTION_PATTERNS", "mod"),
    ("coach_integration/_sr_prompt.py", "_build_user_prompt", "mod"),
    ("coach_integration/_sr_prompt.py", "enemy_list", "local"),
    ("composition_advisor.py", "comp_context_str", "mod"),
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


def _resolves(rel: str, name: str, kind: str, root: Path = ROOT) -> bool:
    tree = ast.parse((root / rel).read_text(encoding="utf-8"))
    if kind == "mod":
        return any(_binds(n, name) for n in tree.body)
    if kind == "local":
        return any(_binds(n, name) for n in ast.walk(tree))
    raise ValueError(kind)


def _flat(text: str) -> str:
    """Fold whitespace and comment / docstring line leads so prose may wrap."""
    return re.sub(r"\s+", " ", re.sub(r"\n\s*#", "\n", text))


def test_target_carries_no_position_cite():
    text = _text(TARGET)
    found = (_POSITION_CITE.findall(text) + _BARE_CITE.findall(text)
             + _LINE_CITE.findall(text))
    assert not found, f"position cites came back in {TARGET.name}: {found}"


def test_position_cite_patterns_match_the_old_shapes():
    """Positive control: the patterns must catch every shape that was there."""
    for old in (
        "core/prompt_sanitize.py:213, so splitting first defeated it.",
        "patterns at core/prompt_sanitize.py:169-171.",
        "(coach_integration/_sr_prompt.py:309-347), so only",
        "branch at :416 is an ``elif`` that only fires",
        "The raw re-read at :373 must not reach the :417 note line.",
        "Per-field regression tying :386 and :417 together.",
        "# -- Site 2: comp_context, _sr_prompt.py:451 ---",
    ):
        assert (_POSITION_CITE.search(old) or _BARE_CITE.search(old)
                or _LINE_CITE.search(old)), old
    for fine in ("the :8888 TFT routes resolve", "whenever :2999 is down",
                 "real GETs to :8889/latest-lcu", "x.py::test", "02:54 to 20:44",
                 "a :8860 restart"):
        assert not _POSITION_CITE.search(fine), fine
        assert not _BARE_CITE.search(fine), fine
        assert not _LINE_CITE.search(fine), fine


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
    assert _resolves("core/prompt_sanitize.py", "clean", "mod")
    assert _resolves("coach_integration/_sr_prompt.py", "enemy_list", "local")
    assert not _resolves("core/prompt_sanitize.py", "no_such_fn", "mod")
    assert not _resolves("coach_integration/_sr_prompt.py", "enemy_list", "mod")
    assert not _resolves("composition_advisor.py", "enemy_list", "local")


def test_target_is_ascii_lf_and_parses():
    raw = TARGET.read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw
    ast.parse(raw.decode("ascii"))
