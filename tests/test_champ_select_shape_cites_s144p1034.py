"""S144-P-1034: the lane 8 cycle 46 champ-select shape test names its producers by symbol.

Slice 26 of the S144-P-998 series (position cites in test files).

tests/phase_b_champ_select/test_champ_select_shape_lane8_cycle46.py located its
producers by bare ``name.py:NNN`` positions (``lcu/snapshot_shape.py:509-517`` and
``:498``, ``dashboard/_lcu_inprocess.py:340-342``, ``tools/lcu_agent.py:1612``,
``lcu/champ_select_shape.py`` ``:122-125`` / ``:206-210`` / ``:346`` / ``:349`` and
``tools/lcu_agent.py:919-921``). Measured against HEAD every one had drifted (the
``lock_pick`` cast comment moved to ``execute_command`` near line 1084, the local cell
now resolves through ``lcu.local_cell``, the obfuscation note sits in a
``_team_picks`` comment). Each cite now names the symbol.

This guard pins the repair:

  1. no ``name.ext:NNN`` or bare ``:NNN`` position cite in the file (a regex
     positive control proves the patterns still match the old shapes and still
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
TARGET = (ROOT / "tests" / "phase_b_champ_select"
          / "test_champ_select_shape_lane8_cycle46.py")

_POSITION_CITE = re.compile(r"\b[\w./-]+\.(?:js|mjs|html|py|css|json|ps1):\d+")
# A bare ``(:660`` / `` :20-25`` / ``):24-177`` / ``/:112`` position; a port is not one.
_BARE_CITE = re.compile(r"[\s()/]:(?!(?:2999|8\d{3})\b)\d{2,4}(?:-\d+)?\b")

_REPLACEMENT_PROSE = (
    "``lcu/snapshot_shape.py`` carries an in-code note in ``shape_snapshot`` (above",
    "its ``gameData`` read) recording exactly this defect class,",
    "EARLIER in that same ``shape_snapshot`` function (eleven lines earlier when",
    "``dashboard/_lcu_inprocess.py`` ``lcu_summary_inprocess`` catches ``Exception``",
    "``tools/lcu_agent.py`` ``_state_push_loop`` calls ``capture_state()`` inside the",
    "sat in try/except at the top of ``arena_teams`` in ``lcu/champ_select_shape.py``;",
    "A comment in ``_team_picks`` (``lcu/champ_select_shape.py``) states the",
    "the ``lock_pick`` branch of ``execute_command`` in ``tools/lcu_agent.py``",
    "``arena_teams`` in ``lcu/champ_select_shape.py`` already routes",
)

# (file, qualname): a function, method or module-level name the prose names.
_SYMBOLS = (
    ("lcu/snapshot_shape.py", "shape_snapshot"),
    ("lcu/champ_select_shape.py", "shape_champ_select"),
    ("lcu/champ_select_shape.py", "arena_teams"),
    ("lcu/champ_select_shape.py", "_team_picks"),
    ("lcu/champ_select_shape.py", "_as_int"),
    ("dashboard/_lcu_inprocess.py", "lcu_summary_inprocess"),
    ("tools/lcu_agent.py", "_state_push_loop"),
    ("tools/lcu_agent.py", "capture_state"),
    ("tools/lcu_agent.py", "execute_command"),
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
    return _POSITION_CITE.findall(text) + _BARE_CITE.findall(text)


def test_target_carries_no_position_cite():
    found = _cites(_text(TARGET))
    assert not found, f"position cites came back in {TARGET.name}: {found}"


def test_position_cite_patterns_match_the_old_shapes():
    """Positive control: the patterns must catch every shape that was there."""
    for old in (
        "``lcu/snapshot_shape.py:509-517`` carries an in-code note recording",
        "(``lcu/snapshot_shape.py:498``) and went into three unfixed copies",
        "* ``dashboard/_lcu_inprocess.py:340-342`` catches ``Exception`` and returns",
        "* ``tools/lcu_agent.py:1612`` calls ``capture_state()`` inside the state",
        "at\n    ``lcu/champ_select_shape.py:122-125``; the member comparison",
        "``lcu/champ_select_shape.py:346`` and ``:349`` already route",
        "``tools/lcu_agent.py:919-921`` records the measurement",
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
    assert _resolves("lcu/champ_select_shape.py", "arena_teams")
    assert not _resolves("lcu/champ_select_shape.py", "no_such_fn")
    assert not _resolves("lcu/champ_select_shape.py", "NoSuchClass.arena_teams")


def test_target_is_ascii_lf_and_parses():
    raw = TARGET.read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw
    ast.parse(raw.decode("ascii"))
