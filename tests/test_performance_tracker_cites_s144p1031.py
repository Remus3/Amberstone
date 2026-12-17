"""S144-P-1031: tests/test_performance_tracker_lane8_cycle23.py names its producers by symbol.

Slice 24 of the S144-P-998 series (position cites in test files).

The lane 8 cycle 23 performance_tracker test located its producers by bare
``name.py:NNN`` / ``:NNN`` positions (the module docstring's ``:406``, ``:418``,
``:361``, ``:386``, ``core/polled_json.py:30-35``, ``agents/supervisor.py:794-805``,
``ops/phase3_install.ps1:57``, ``app/_game_lifecycle.py:236`` / ``:201`` / ``:230``,
plus two in test docstrings). Measured against HEAD every one had drifted, and two
claims had gone stale in substance: the key is read through
``coaches._base_coach.read_api_key`` (RM-487), not straight from the key file, and
the Phase 3 supervisor is started by the rc-shell service host, not a task. Each
cite now names the symbol and the two stale claims read as history.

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
TARGET = ROOT / "tests" / "test_performance_tracker_lane8_cycle23.py"

_POSITION_CITE = re.compile(r"\b[\w./-]+\.(?:js|mjs|html|py|css|json|ps1):\d+")
# A bare ``(:660`` / `` :20-25`` / ``):24-177`` / ``/:112`` position; a port is not one.
_BARE_CITE = re.compile(r"[\s()/]:(?!(?:2999|8\d{3})\b)\d{2,4}(?:-\d+)?\b")
_LINE_CITE = re.compile(r"\bline[- ]\d+\b")

_REPLACEMENT_PROSE = (
    "inside ``save_rating``, where the API key is read and handed to",
    "``experimental_builder.record_result``; at audit time it read API-Key-Claude.txt",
    "``core/polled_json.py`` (the ``_REPLACE_RETRY_DELAYS_S`` comment) records that",
    "``agents/supervisor.py`` ``_file_post_game_summary`` imports",
    "``performance_tracker._latest_rating_file`` and read_text()s the winning file",
    "the rc-shell service host runs ``-m agents.supervisor`` as its own process",
    "the write raise is caught in ``save_rating`` and only WARNED",
    "the MatchDB row (``db.save_match``) is still written",
    "``app/_game_lifecycle.py`` ``on_game_end`` then logs",
    "``app/_game_lifecycle.py`` ``on_game_end`` wraps both ``save_rating`` calls",
    "core/polled_json.py ``_REPLACE_RETRY_DELAYS_S`` claims",
    "4b: the API key ``save_rating`` hands to ``record_result`` must not reach a log record.",
    "The ``except Exception`` handler in ``save_rating`` logs the exception from record_result.",
)

# (file, qualname): a function, method or module-level name the prose names.
_SYMBOLS = (
    ("performance_tracker.py", "save_rating"),
    ("performance_tracker.py", "_latest_rating_file"),
    ("coaches/experimental_builder.py", "record_result"),
    ("coaches/_base_coach.py", "read_api_key"),
    ("core/polled_json.py", "_REPLACE_RETRY_DELAYS_S"),
    ("agents/supervisor.py", "Supervisor._file_post_game_summary"),
    ("app/_game_lifecycle.py", "GameLifecycleManager.on_game_end"),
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
        "it reads API-Key-Claude.txt at :406 and passes the value into x at :418)",
        "``core/polled_json.py:30-35`` records that os.replace transiently raises",
        "agents/supervisor.py:794-805 imports performance_tracker.",
        "ops/phase3_install.ps1:57 launches that supervisor as its own process.",
        "1. the write raise is caught at :361 and only WARNED,",
        "so the MatchDB row at :386 is still written and",
        "app/_game_lifecycle.py:236 then logs",
        "The callers at app/_game_lifecycle.py:201 and :230 wrap the call",
        '"""4b: the API key read at :406 must not reach a log record.',
        "The outer handler at :419-420 logs the exception",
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
    assert _resolves("performance_tracker.py", "save_rating")
    assert _resolves("core/polled_json.py", "_REPLACE_RETRY_DELAYS_S")
    assert not _resolves("performance_tracker.py", "no_such_fn")
    assert not _resolves("performance_tracker.py", "NoSuchClass.save_rating")


def test_target_is_ascii_lf_and_parses():
    raw = TARGET.read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw
    ast.parse(raw.decode("ascii"))
