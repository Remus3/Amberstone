"""S144-P-1030: tests/test_tft_set_resolver.py names its producers by symbol.

Slice 23 of the S144-P-998 series (position cites in test files).

The RM-840 set-resolver test located the six formerly Set-17-wired sites by bare
``name.py:NNN`` / ``:NNN`` positions (the module docstring's ``:109/:112``,
``:133/:136``, ``:388/:391``, ``:293``, ``:375-377``, ``:158-186`` and six test
docstrings). Measured against HEAD every one had drifted. Each cite now names the
symbol.

This guard pins the repair:

  1. no ``name.ext:NNN``, bare ``:NNN`` or ``line N`` position cite in the file (a
     regex positive control proves the patterns still match the old shapes and
     still ignore ports);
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
TARGET = ROOT / "tests" / "test_tft_set_resolver.py"

_POSITION_CITE = re.compile(r"\b[\w./-]+\.(?:js|mjs|html|py|css|json|ps1):\d+")
# A bare ``(:660`` / `` :20-25`` / ``):24-177`` / ``/:112`` position; a port is not one.
_BARE_CITE = re.compile(r"[\s()/]:(?!(?:2999|8\d{3})\b)\d{2,4}(?:-\d+)?\b")
_LINE_CITE = re.compile(r"\bline[- ]\d+\b")

_REPLACEMENT_PROSE = (
    "tft/tft_coach_engine.py (the meta file: `_load_meta_section`, reached via",
    "`_load_trait_augment_data` and `_load_double_up_rules`, plus the direct",
    "`meta_path` read in `_build_prompt`), tft/tft_roll_odds.py (`constants_health`",
    "lane set),",
    "performance_tracker.py (`save_tft_rating` meta file) and",
    "tft/tft_live_analysis.py (`_TFT_CHAMPIONS`, the champion whitelist, measured",
    "tft/tft_state_reader.py `TftStateReader.read` is the one live TFT game-data tap.",
    "tft/tft_roll_odds.py `constants_health` lane_set default.",
    "tft/tft_coach_engine.py `_load_meta_section` loaders (cached per resolved path).",
    "tft/tft_coach_engine.py `_build_prompt` SELECTED COMP block.",
    "performance_tracker.py `save_tft_rating` comp enrichment.",
    "tft/tft_live_analysis.py `_TFT_CHAMP_LOWER` and `_sanitize_units`.",
)

# (file, qualname): a function, method or module-level name the prose names.
_SYMBOLS = (
    ("tft/tft_coach_engine.py", "_load_meta_section"),
    ("tft/tft_coach_engine.py", "_load_trait_augment_data"),
    ("tft/tft_coach_engine.py", "_load_double_up_rules"),
    ("tft/tft_coach_engine.py", "_build_prompt"),
    ("tft/tft_roll_odds.py", "constants_health"),
    ("performance_tracker.py", "save_tft_rating"),
    ("tft/tft_live_analysis.py", "_TFT_CHAMPIONS"),
    ("tft/tft_live_analysis.py", "_TFT_CHAMP_LOWER"),
    ("tft/tft_live_analysis.py", "_sanitize_units"),
    ("tft/tft_state_reader.py", "TftStateReader.read"),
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


def _resolves(rel: str, qualname: str, root: Path = ROOT) -> bool:
    body = ast.parse((root / rel).read_text(encoding="utf-8")).body
    *owners, leaf = qualname.split(".")
    for owner in owners:
        scope = [n for n in body if isinstance(n, ast.ClassDef) and n.name == owner]
        if not scope:
            return False
        body = scope[0].body
    return any(_binds(n, leaf) for n in body)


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
        "tft/tft_coach_engine.py :109/:112, :133/:136, :388/:391 (meta file),",
        "tft/tft_roll_odds.py :293 (lane set), performance_tracker.py :375-377 (meta",
        "tft/tft_live_analysis.py :158-186 (the champion whitelist, measured",
        '"""tft/tft_state_reader.py:112 read() is the one live TFT game-data tap."""',
        '"""tft/tft_coach_engine.py:98 / :122 loaders (cached per resolved path)."""',
        '"""tft/tft_live_analysis.py:186 _TFT_CHAMP_LOWER and :257 _sanitize_units."""',
        "see the lane set at line 164 of the module",
    ):
        assert _cites(old), old
    for fine in ("the :8889 relay", "whether :2999 or the LCU exposes it",
                 "real GETs to :8889/latest-lcu", "x.py::test", "02:54 to 20:44",
                 "a :8860 restart"):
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
    assert _resolves("tft/tft_state_reader.py", "TftStateReader.read")
    assert _resolves("tft/tft_live_analysis.py", "_TFT_CHAMPIONS")
    assert not _resolves("tft/tft_state_reader.py", "no_such_fn")
    assert not _resolves("tft/tft_state_reader.py", "read")
    assert not _resolves("tft/tft_state_reader.py", "NoSuchClass.read")


def test_target_is_ascii_lf_and_parses():
    raw = TARGET.read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw
    ast.parse(raw.decode("ascii"))
