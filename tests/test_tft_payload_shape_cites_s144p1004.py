"""S144-P-1004: tests/test_tft_payload_shape_rm292d.py names its producers by symbol.

Slice 6 of the S144-P-998 series (position cites in test files).

The file cited about a dozen producer positions (core/coaching_payload.py
``:163`` / ``:173-174`` / ``:191``, tft/tft_state_reader.py ``:170`` / ``:213``,
tft/tft_coach_engine.py ``:712`` / ``:791`` / ``:819-820`` / ``:859``,
dashboard/_state_builder.py ``:548`` / ``:570-573``, web/js/main.js ``:1107``,
core/feature_policy.py ``:435``, performance_tracker.py ``:333`` / ``:339`` /
``:357``, dashboard/_liveclient.py ``:211-230``). Every one had drifted (for
example ``dashboard/_state_builder.py:548`` is the tail of ``_active_champion``
now and the validation call is in ``build_state``; ``web/js/main.js:1107`` is not
the top-bar level render). Each cite now names the file and the class, method or
function, plus the code shape where a statement (not a def) is meant.

This guard pins the repair:

  1. no ``name.ext:NNN`` cite and no bare `` :NNN`` cite in the file (a regex
     positive control proves both patterns still match the old shapes);
  2. the replacement prose is present;
  3. every named symbol resolves in its file, read from the AST of the real
     source (never a text search a comment could satisfy), and the two statement
     shapes the prose points at (the ``validate_coaching_payload`` call and the
     ``in (None, "", 0)`` overlay fill, both inside ``build_state``) are really
     there; the ``p.level`` render in web/js/main.js is checked as text;
  4. the file is ASCII and LF and still parses.

Tier-1, read-only.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "tests" / "test_tft_payload_shape_rm292d.py"

_POSITION_CITE = re.compile(r"\b[\w./-]+\.(?:js|mjs|html|py|css|json|ps1):\d+")
# ``:2999`` is the Live Client port, not a line number.
_BARE_CITE = re.compile(r"(?<=[\s(/]):(?!2999\b)\d{2,}\b")

_REPLACEMENT_PROSE = (
    "named by symbol, never by line",
    "core/coaching_payload.py ``TftPayload`` declared ``stage: str``",
    "tft/tft_state_reader.py ``TftStateReader._parse`` the producer emits",
    "tft/tft_coach_engine.py ``TftCoachEngine._write_fields`` copies them",
    "``reset_state`` writes int ``stage`` / ``round`` too",
    "wrote only the advice strings although its docstring",
    "dashboard/_state_builder.py ``build_state`` validates the coach file",
    "``build_state``: the ``if lc:`` overlay loop of",
    "top-bar level from ``p.level`` (the ``lvl-pill`` branch)",
    "core/feature_policy.py ``write_disabled_placeholder(mode, feature,",
    "performance_tracker.py ``save_tft_rating`` / ``_tft_rating_record`` read",
    "shaped like the tft/tft_state_reader.py ``TftStateReader._parse`` output",
    "The overlay-fill rule of dashboard/_state_builder.py ``build_state``",
    "(dashboard/_liveclient.py ``liveclient_summary``)",
    "(the ``if lc:`` overlay loop of dashboard/_state_builder.py ``build_state``)",
    "reads variant / alive_others /\n    stage / level / game_time_s off the coaching file (``save_tft_rating``",
)

# (file, kind, name): kind is "func", "class" or "method" (Class.name).
_SYMBOLS = (
    ("core/coaching_payload.py", "class", "TftPayload"),
    ("core/coaching_payload.py", "func", "validate_coaching_payload"),
    ("tft/tft_state_reader.py", "func", "_estimate_round"),
    ("tft/tft_state_reader.py", "method", "TftStateReader._parse"),
    ("tft/tft_coach_engine.py", "method", "TftCoachEngine._write_fields"),
    ("tft/tft_coach_engine.py", "method", "TftCoachEngine.reset_state"),
    ("tft/tft_coach_engine.py", "method", "TftCoachEngine._write_status"),
    ("dashboard/_state_builder.py", "func", "build_state"),
    ("core/feature_policy.py", "func", "write_disabled_placeholder"),
    ("performance_tracker.py", "func", "save_tft_rating"),
    ("performance_tracker.py", "func", "_tft_rating_record"),
    ("dashboard/_liveclient.py", "func", "liveclient_summary"),
)

_FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _text() -> str:
    return TARGET.read_bytes().decode("ascii")


def _find(rel: str, kind: str, name: str):
    """The AST node for a module-level func, class or Class.method; None if absent."""
    tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
    if kind == "func":
        return next((n for n in tree.body if isinstance(n, _FUNCS) and n.name == name), None)
    if kind == "class":
        return next((n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == name), None)
    cls_name, meth = name.split(".")
    for c in tree.body:
        if isinstance(c, ast.ClassDef) and c.name == cls_name:
            for m in c.body:
                if isinstance(m, _FUNCS) and m.name == meth:
                    return m
    return None


def _calls(node, fn_name: str) -> bool:
    return any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == fn_name
               for n in ast.walk(node))


def _has_blank_tuple_membership(node) -> bool:
    """True when ``node`` holds ``<x> in (None, "", 0)``."""
    for n in ast.walk(node):
        if (isinstance(n, ast.Compare) and len(n.ops) == 1 and isinstance(n.ops[0], ast.In)
                and isinstance(n.comparators[0], ast.Tuple)):
            vals = [getattr(e, "value", "?") for e in n.comparators[0].elts]
            if vals == [None, "", 0]:
                return True
    return False


def test_target_carries_no_position_cite():
    text = _text()
    assert not _POSITION_CITE.findall(text), _POSITION_CITE.findall(text)
    assert not _BARE_CITE.findall(text), _BARE_CITE.findall(text)


def test_position_cite_patterns_match_the_old_shapes():
    """Positive control: both patterns must catch every shape that was there."""
    for old in (
        "core/coaching_payload.py:163 ``TftPayload`` declared",
        "(:173-174); ``validate_coaching_payload`` (:191)",
        "dashboard/_state_builder.py:570-573 fills a coach key",
        "performance_tracker.py:333 / :339 / :357 read ``variant``,",
        "# The overlay-fill rule at dashboard/_state_builder.py:572.",
    ):
        assert _POSITION_CITE.search(old) or _BARE_CITE.search(old), old
    assert _BARE_CITE.search("off the coaching file (:333-:360)")
    assert _BARE_CITE.search("at tft_state_reader.py :170")
    assert not _BARE_CITE.search("(:2999 / OCR source at all)")
    for fine in ("core/coaching_payload.py ``TftPayload``", "x.py::test", "stage 3-2", "xs[:10]", "{'a':12}"):
        assert not _POSITION_CITE.search(fine) and not _BARE_CITE.search(fine), fine


def test_replacement_prose_present():
    text = _text()
    missing = [s for s in _REPLACEMENT_PROSE if s not in text]
    assert not missing, f"replacement prose lost: {missing}"


def test_every_named_symbol_resolves_in_its_file():
    assert len(_SYMBOLS) == 12
    bad = [s for s in _SYMBOLS if _find(*s) is None]
    assert not bad, f"symbols the file names no longer resolve: {bad}"


def test_symbol_resolver_rejects_a_missing_name():
    """Positive control: the resolver is not vacuously true."""
    assert _find("core/feature_policy.py", "func", "write_disabled_placeholder") is not None
    assert _find("core/feature_policy.py", "func", "_no_such") is None
    assert _find("tft/tft_coach_engine.py", "method", "TftCoachEngine._no_such") is None
    assert _find("tft/tft_coach_engine.py", "method", "NoSuchClass.reset_state") is None


def test_build_state_still_validates_and_overlay_fills():
    node = _find("dashboard/_state_builder.py", "func", "build_state")
    assert _calls(node, "validate_coaching_payload"), "build_state no longer validates the coach file"
    assert _has_blank_tuple_membership(node), "build_state lost the in (None, '', 0) overlay fill"


def test_statement_predicates_reject_functions_without_them():
    """Positive control: a real function without either shape fails both predicates."""
    other = _find("core/feature_policy.py", "func", "write_disabled_placeholder")
    assert not _calls(other, "validate_coaching_payload")
    assert not _has_blank_tuple_membership(other)


def test_top_bar_level_render_is_still_in_main_js():
    js = (ROOT / "web" / "js" / "main.js").read_text(encoding="utf-8")
    assert 'const lvlPill = el("lvl-pill"), lvlVal = el("lvl-val");' in js
    assert 'typeof p.level === "number"' in js


def test_tft_payload_still_declares_int_stage_and_round():
    node = _find("core/coaching_payload.py", "class", "TftPayload")
    ann = {n.target.id: ast.unparse(n.annotation) for n in node.body
           if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name)}
    assert ann.get("stage") == "int" and ann.get("round") == "int", ann


def test_target_is_ascii_lf_and_parses():
    raw = TARGET.read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw
    ast.parse(raw.decode("ascii"))
