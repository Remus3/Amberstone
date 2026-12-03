"""S144-P-1015: the RM-855 round-schedule test names its symbols, not a line snapshot.

Slice 12 of the S144-P-998 series (position cites in test files); it acts on the
S144-P-1014 candidate filing (tests/test_tft_round_schedule_rm855.py, 36 matches).

The module docstring of tests/test_tft_round_schedule_rm855.py located about thirty
production symbols by ``:NNN`` position in tft/tft_state_reader.py, tft/tft_set.py,
tft/tft_prompt.py, tft/tft_pbe_data.py, core/game_snapshot.py and tft/tft_coach_engine.py,
plus "pre-fix :NNN" cites into an earlier version of tft_state_reader.py that no longer
exists. Every position had drifted. The docstring and the two OCR-override comments now
name the symbol.

This guard pins the repair:

  1. no ``name.ext:NNN`` and no space- or paren-led ``:NNN`` position cite in the file
     (a regex positive control proves the patterns still match the old shapes);
  2. the replacement prose is present;
  3. every named symbol still resolves, read from the AST of the real source (never a
     text search a comment could satisfy), with a positive control on the resolver; a
     dotted name must sit in that class body, and ``self.<attr>`` must be assigned in
     that class;
  4. the removed reader tft/tft_pbe_engine.py stays absent and every other named path
     is tracked;
  5. the file is ASCII and LF and still parses.

Tier-1, read-only.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "tests" / "test_tft_round_schedule_rm855.py"

_POSITION_CITE = re.compile(r"\b[\w./-]+\.(?:js|mjs|html|py|css|json|ps1):\d+")
_BARE_CITE = re.compile(r"[\s(]:\d{2,4}(?:-\d+)?\b")

_REPLACEMENT_PROSE = (
    "Every name used here (named by symbol; a line number rots, the name does not):",
    "the pre-fix lookup near the top of `_parse`",
    "# OCR override (the pre-fix OCR branch): the table says 3-5",
    "# OCR override (the pre-fix OCR branch): the Set 18 table says 4-6",
)

# (file, name): a module-level binding, ``Class.member`` for a method / field inside that
# class body, or ``Class.self.attr`` for an attribute some method of the class assigns.
_SYMBOLS = (
    ("tft/tft_state_reader.py", "_TIME_TO_ROUND"),
    ("tft/tft_state_reader.py", "TftStateReader"),
    ("tft/tft_state_reader.py", "TftStateReader._parse"),
    ("tft/tft_state_reader.py", "TftStateReader._ocr_data"),
    ("tft/tft_state_reader.py", "TftStateReader.self._my_name"),
    ("tft/tft_state_reader.py", "TftStateReader.self._last_level"),
    ("tft/tft_state_reader.py", "TftStateReader.self._confirmed_stage"),
    ("tft/tft_state_reader.py", "TftStateReader.self._confirmed_round"),
    ("tft/tft_state_reader.py", "TftStateReader.self._ocr_cache"),
    ("tft/tft_state_reader.py", "TftStateReader.self._ocr_lock"),
    ("tft/tft_state_reader.py", "SCHEDULE_GODS"),
    ("tft/tft_state_reader.py", "SCHEDULE_NEUTRAL"),
    ("tft/tft_state_reader.py", "RoundSchedule"),
    ("tft/tft_state_reader.py", "RoundSchedule.label"),
    ("tft/tft_state_reader.py", "RoundSchedule.fields"),
    ("tft/tft_state_reader.py", "round_schedule"),
    ("tft/tft_set.py", "ROOT"),
    ("tft/tft_set.py", "FALLBACK_SET"),
    ("tft/tft_set.py", "ENV_PIN"),
    ("tft/tft_set.py", "clear_live_set"),
    ("tft/tft_set.py", "resolve_set"),
    ("tft/tft_prompt.py", "set_has_gods"),
    ("tft/tft_prompt.py", "_gods"),
    ("tft/tft_prompt.py", "_ROUND_KEYS"),
    ("tft/tft_prompt.py", "_mechanic_record"),
    ("tft/tft_pbe_data.py", "CONSTANTS_SET"),
    ("tft/tft_pbe_data.py", "ROUND_EVENTS"),
    ("tft/tft_pbe_data.py", "PVE_ROUNDS"),
    ("tft/tft_pbe_data.py", "GOD_ROUNDS"),
    ("tft/tft_pbe_data.py", "BOON_ROUND"),
    ("tft/tft_pbe_data.py", "TEMPO_MILESTONES"),
    ("core/game_snapshot.py", "TftSnapshot.self.round_event"),
    ("core/game_snapshot.py", "TftSnapshot.self.tempo_note"),
)

_PRESENT_PATHS = (
    "data/meta/tft_set18_cdragon.json",
    "data/meta/tft_set17_meta.json",
    "tests/test_tft_set18_schedule_lt01.py",
    "tft/tft_coach_engine.py",
)
_ABSENT_PATHS = ("tft/tft_pbe_engine.py",)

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
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return any((a.asname or a.name) == name for a in node.names)
    return False


def _assigns_self_attr(cls: ast.ClassDef, attr: str) -> bool:
    for node in ast.walk(cls):
        targets = []
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
            targets = [node.target]
        for tgt in targets:
            for sub in ast.walk(tgt):
                if (isinstance(sub, ast.Attribute) and sub.attr == attr
                        and isinstance(sub.value, ast.Name) and sub.value.id == "self"):
                    return True
    return False


def _resolves(rel: str, name: str, root: Path = ROOT) -> bool:
    tree = ast.parse((root / rel).read_text(encoding="utf-8"))
    if "." not in name:
        return any(_binds(n, name) for n in tree.body)
    cls_name, member = name.split(".", 1)
    owner = next((n for n in tree.body
                  if isinstance(n, ast.ClassDef) and n.name == cls_name), None)
    if owner is None:
        return False
    if member.startswith("self."):
        return _assigns_self_attr(owner, member[len("self."):])
    return any(_binds(n, member) for n in owner.body)


def test_target_carries_no_position_cite():
    text = _text(TARGET)
    found = _POSITION_CITE.findall(text) + _BARE_CITE.findall(text)
    assert not found, f"position cites came back in {TARGET.name}: {found}"


def test_position_cite_patterns_match_the_old_shapes():
    """Positive control: the patterns must have caught every shape that was there."""
    for old in (
        "the Gods tables from `tft/tft_pbe_data.py` (`CONSTANTS_SET = 17` :24,",
        "`ROUND_EVENTS` :51, `PVE_ROUNDS` :64, `GOD_ROUNDS` :65, `BOON_ROUND` :66,",
        "for EVERY game (pre-fix :164-166), re-applied them on an OCR override",
        "`resolve_set` :140), so a Set 18 game carried",
        "# OCR override (pre-fix :186-189): the table says 3-5, OCR says 3-4.",
        "(`tft/tft_coach_engine.py` :330-331,",
        "tft/tft_set.py  `ROOT` :38 (every resolver",
        "  tft/tft_state_reader.py:21 _TIME_TO_ROUND",
    ):
        assert _POSITION_CITE.search(old) or _BARE_CITE.search(old), old
    for fine in ("tft/tft_state_reader.py `_TIME_TO_ROUND`, `TftStateReader._parse`",
                 "x.py::test", "02:54 to 20:44", "(carousel x-4, PvE x-7)"):
        assert not _POSITION_CITE.search(fine), fine
        assert not _BARE_CITE.search(fine), fine


def test_replacement_prose_present():
    text = _text(TARGET)
    # The docstring wraps lines, so match the prose with whitespace folded.
    folded = re.sub(r"\s+", " ", text)
    missing = [s for s in _REPLACEMENT_PROSE if re.sub(r"\s+", " ", s) not in folded]
    assert not missing, f"replacement prose lost in {TARGET.name}: {missing}"


def test_every_named_symbol_resolves_in_its_file():
    assert len(_SYMBOLS) == 33
    bad = [s for s in _SYMBOLS if not _resolves(*s)]
    assert not bad, f"symbols the docstring names no longer resolve: {bad}"


def test_every_symbol_the_docstring_names_is_listed_here():
    """The docstring's backticked names must each appear in the symbol table above."""
    doc = ast.get_docstring(ast.parse(_text(TARGET))) or ""
    listed = {s[1].split(".")[-1] for s in _SYMBOLS}
    for needle in ("_TIME_TO_ROUND", "RoundSchedule", "round_schedule", "SCHEDULE_GODS",
                   "SCHEDULE_NEUTRAL", "resolve_set", "clear_live_set", "set_has_gods",
                   "TEMPO_MILESTONES", "BOON_ROUND", "_ocr_lock", "_mechanic_record"):
        assert needle in doc, needle
        assert needle in listed, needle


def test_symbol_resolver_rejects_a_missing_name():
    """Positive control: the resolver is not vacuously true."""
    assert _resolves("tft/tft_state_reader.py", "RoundSchedule.fields")
    assert _resolves("tft/tft_state_reader.py", "TftStateReader.self._ocr_lock")
    assert not _resolves("tft/tft_state_reader.py", "fields")  # a method is not module level
    assert not _resolves("tft/tft_state_reader.py", "RoundSchedule.no_such")
    assert not _resolves("tft/tft_state_reader.py", "NoSuch.fields")
    assert not _resolves("tft/tft_state_reader.py", "TftStateReader.self._no_such")
    assert not _resolves("tft/tft_state_reader.py", "_NO_SUCH")
    assert not _resolves("tft/tft_set.py", "RoundSchedule")


def test_named_paths_exist_and_the_removed_reader_stays_gone():
    for rel in _PRESENT_PATHS:
        assert (ROOT / rel).is_file(), rel
    for rel in _ABSENT_PATHS:
        assert not (ROOT / rel).exists(), rel


def test_target_is_ascii_lf_and_parses():
    raw = TARGET.read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw
    ast.parse(raw.decode("ascii"))
