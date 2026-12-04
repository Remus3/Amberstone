"""S144-P-1045: the two macro test files name their producers by symbol.

Slice 29 of the S144-P-998 series (position cites in test files).

``tests/test_macro_decision_tree.py`` and ``tests/test_macro_context.py`` located
the code their fixtures mirror by ``core/decision_detector.py:133-142``,
``core/event_callouts.py:220-228``, ``:196-217``, ``:671-677`` and ``:66-69``,
``core/mode_capabilities.py:80-95``, ``core/macro_response.py:295``,
``core/vision_tracker.py:376-388``, ``core/laning_cv_overrides.py:62-72``,
``core/lead_projection.py:231-250``, ``:70-71`` and ``:170-182``, and
``tests/test_deterministic_coaching_wire.py:630-649``. Measured against HEAD every
one had drifted (the per-enemy fog dict is built by ``VisionTracker._compute_enemies``,
the callout row by ``_schedule_row``, the SR constants now re-export
``core/sr_schedule.py``, the phase boundaries are ``_EARLY_MAX_S`` / ``_MID_MAX_S``).
Each cite now names its symbol.

This guard pins the repair:

  1. no ``name.ext:NNN`` position cite in either file (a regex positive control
     proves the pattern still matches the old shapes and ignores ports and clock
     times);
  2. the replacement prose is present;
  3. every symbol the prose names still resolves, read from the AST of the real
     source (never a text search a comment could satisfy);
  4. each file is ASCII and LF and still parses.

Tier-1, read-only.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGETS = (
    ROOT / "tests" / "test_macro_decision_tree.py",
    ROOT / "tests" / "test_macro_context.py",
)

_POSITION_CITE = re.compile(r"\b[\w./-]+\.(?:js|mjs|html|py|css|json|ps1):\d+")
_BARE_CITE = re.compile(r"[\s()]:(?!(?:2999|8\d{3})\b)\d{2,4}(?:-\d+)?\b")
_LINE_CITE = re.compile(r"\bline[- ]\d+\b")

# (target file name, prose that must be present once whitespace is folded).
_REPLACEMENT_PROSE = (
    ("test_macro_decision_tree.py", "DECISION_REGISTRY in core/decision_detector.py"),
    ("test_macro_decision_tree.py", "_schedule_row in core/event_callouts.py"),
    ("test_macro_decision_tree.py", "has_capability in core/mode_capabilities.py"),
    ("test_macro_decision_tree.py", "macro_response_callout in core/macro_response.py"),
    ("test_macro_decision_tree.py",
     "the per-enemy dict _compute_enemies builds in core/vision_tracker.py"),
    ("test_macro_decision_tree.py", "load_vision_state in core/laning_cv_overrides.py"),
    ("test_macro_decision_tree.py",
     "test_stamp_vision_summary_sets_and_failsoft in tests/test_deterministic_coaching_wire.py"),
    ("test_macro_context.py",
     "the per-enemy dict _compute_enemies builds in core/vision_tracker.py"),
    ("test_macro_context.py",
     "_last_kill_t and _is_elemental_drake in core/event_callouts.py"),
    ("test_macro_context.py", "re-exported by core/event_callouts.py from core/sr_schedule.py"),
    ("test_macro_context.py", "project_lead in core/lead_projection.py"),
    ("test_macro_context.py", "phase_for and _phase over _EARLY_MAX_S / _MID_MAX_S"),
    ("test_macro_context.py", "``_compute_enemies`` in core/vision_tracker.py"),
)

# (file, dotted qualname): a function, method or module-level name the prose names.
_SYMBOLS = (
    ("core/decision_detector.py", "DECISION_REGISTRY"),
    ("core/event_callouts.py", "_schedule_row"),
    ("core/event_callouts.py", "_last_kill_t"),
    ("core/event_callouts.py", "_is_elemental_drake"),
    ("core/event_callouts.py", "SR_DRAGON_FIRST_S"),
    ("core/event_callouts.py", "SR_BARON_RESPAWN_S"),
    ("core/sr_schedule.py", "DRAGON_FIRST_S"),
    ("core/mode_capabilities.py", "has_capability"),
    ("core/macro_response.py", "macro_response_callout"),
    ("core/vision_tracker.py", "VisionTracker._compute_enemies"),
    ("core/laning_cv_overrides.py", "load_vision_state"),
    ("core/lead_projection.py", "project_lead"),
    ("core/lead_projection.py", "phase_for"),
    ("core/lead_projection.py", "_phase"),
    ("core/lead_projection.py", "_EARLY_MAX_S"),
    ("core/lead_projection.py", "_MID_MAX_S"),
    ("dashboard/_deterministic_coaching.py", "_stamp_vision_summary"),
    ("dashboard/_deterministic_coaching.py", "_compute_uncached"),
    ("tests/test_deterministic_coaching_wire.py",
     "Rc2Stage55PlaybookTests.test_stamp_vision_summary_sets_and_failsoft"),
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
    """Walk the dotted qualname down the AST bodies (class -> method)."""
    body = ast.parse((root / rel).read_text(encoding="utf-8")).body
    parts = qualname.split(".")
    for i, part in enumerate(parts):
        hit = next((n for n in body if _binds(n, part)), None)
        if hit is None:
            return False
        if i < len(parts) - 1:
            if not isinstance(hit, ast.ClassDef):
                return False
            body = hit.body
    return True


def _flat(text: str) -> str:
    """Fold whitespace so prose may wrap across docstring lines."""
    return re.sub(r"\s+", " ", text)


def _cites(text: str) -> list[str]:
    return (_POSITION_CITE.findall(text) + _BARE_CITE.findall(text)
            + _LINE_CITE.findall(text))


def test_targets_carry_no_position_cite():
    for target in TARGETS:
        found = _cites(_text(target))
        assert not found, f"position cites came back in {target.name}: {found}"


def test_position_cite_patterns_match_the_old_shapes():
    """Positive control: the patterns must catch every shape that was there."""
    for old in (
        "registry doctrine: core/decision_detector.py:133-142",
        "callout schema {tag, line, eta_s, kind}: core/event_callouts.py:220-228.",
        "core/macro_response.py:295 - the NEW decision-tree kind",
        "core/laning_cv_overrides.py:62-72",
        "tests/test_deterministic_coaching_wire.py:630-649).",
        "core/event_callouts.py:196-217 (_last_kill_t) + :671-677",
        "    :170-182",
        "(core/vision_tracker.py:376)",
    ):
        assert _cites(old), old
    for fine in ("the :8889 relay", "whenever :2999 is down",
                 "real GETs to :8889/latest-lcu", "x.py::test", "02:54 to 20:44",
                 "INTERVAL = 1.0s", "a :8860 restart"):
        assert not _cites(fine), fine


def test_replacement_prose_present():
    flats = {t.name: _flat(_text(t)) for t in TARGETS}
    missing = [(n, s) for n, s in _REPLACEMENT_PROSE if _flat(s) not in flats[n]]
    assert not missing, f"replacement prose lost: {missing}"


def test_every_named_symbol_resolves_in_its_file():
    bad = [(r, n) for r, n in _SYMBOLS if not _resolves(r, n)]
    assert not bad, f"symbols the targets name no longer resolve: {bad}"


def test_every_symbol_is_actually_named_by_a_target():
    """The table must not list a name no target names (no dead rows). The
    test_deterministic_coaching_wire row is named by the target through its
    method name only, so it is matched on the last qualname part."""
    text = "\n".join(_text(t) for t in TARGETS)
    unnamed = [q for _r, q in _SYMBOLS if q.rsplit(".", 1)[-1] not in text]
    assert not unnamed, f"table rows the targets never name: {unnamed}"


def test_symbol_resolver_rejects_a_missing_name():
    """Positive control: the resolver is not vacuously true, and a method is
    only found under its own class."""
    assert _resolves("core/vision_tracker.py", "VisionTracker._compute_enemies")
    assert not _resolves("core/vision_tracker.py", "VisionTracker.no_such_method")
    assert not _resolves("core/vision_tracker.py", "NoSuchClass._compute_enemies")
    assert not _resolves("core/vision_tracker.py", "_compute_enemies")
    assert not _resolves("core/lead_projection.py", "no_such_fn")


def test_targets_are_ascii_lf_and_parse():
    for target in TARGETS:
        raw = target.read_bytes()
        raw.decode("ascii")
        assert b"\r" not in raw
        ast.parse(raw.decode("ascii"))
