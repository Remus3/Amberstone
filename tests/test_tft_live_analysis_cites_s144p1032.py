"""S144-P-1032: tests/test_tft_live_analysis_lane8_cycle43.py names its producers by symbol.

Slice 25 of the S144-P-998 series (position cites in test files).

The lane 8 cycle 43 tft_live_analysis test located the other modules that touch
``data/tft_live_data.json`` by ``name.py:NNN`` positions in its module docstring
(``file_ingest.py:71``, ``app/_game_lifecycle.py:174``, ``coaches/tft_coach.py:150``,
``core/feature_policy.py:425``, ``core/tft_worker.py:158``,
``ops/rc_state_validator.py:53``, ``tft/tft_coach_engine.py:255``) and by two more in
the W4 prose (``:452``, ``core/feature_policy.py:440`` and
``coaches/_base_coach.py:94``). Measured against HEAD every one had drifted, and one
claim had gone stale in substance: the W4b docstring said ``core/feature_policy.py``
and ``coaches/_base_coach.py`` "both still use" the destination-derived scratch
name, but both now delegate to ``core.polled_json.atomic_write_text`` (a per-writer
scratch name). Each cite now names its symbol and the stale claim reads as history.

This guard pins the repair:

  1. no ``name.ext:NNN``, bare ``:NNN`` or ``line N`` position cite in the file (a
     regex positive control proves the patterns still match the old shapes and
     still ignore ports);
  2. the replacement prose is present, and the stale "both still use" claim is gone;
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
TARGET = ROOT / "tests" / "test_tft_live_analysis_lane8_cycle43.py"

_POSITION_CITE = re.compile(r"\b[\w./-]+\.(?:js|mjs|html|py|css|json|ps1):\d+")
# A bare ``(:660`` / `` :20-25`` / ``):24-177`` / ``/:112`` position; a port is not one.
_BARE_CITE = re.compile(r"[\s()/]:(?!(?:2999|8\d{3})\b)\d{2,4}(?:-\d+)?\b")
_LINE_CITE = re.compile(r"\bline[- ]\d+\b")

_REPLACEMENT_PROSE = (
    "SEVEN other modules touched that file at audit time",
    "``agents/agent2_backend/file_ingest.py`` (the ``WATCHED`` table),",
    "``app/_game_lifecycle.py`` (``GameLifecycleManager.on_game_end``),",
    "``coaches/tft_coach.py`` (``Coach._default_payloads``),",
    "``core/feature_policy.py`` (``write_disabled_placeholder``),",
    "``core/tft_worker.py`` (``TftWorker._init_components``),",
    "``ops/rc_state_validator.py`` (``StateValidator.run_once``),",
    "``tft/tft_coach_engine.py`` (``TftCoachEngine._vision_hp``).",
    "W4: RM-261 shared scratch name (the enumerated RM-261 writer site for this module)",
    "this file is the enumerated RM-261 site for this module.",
    "``core.polled_json.atomic_write_text`` (a per-writer scratch name), so neither of",
    "them touches the destination-derived name any more). A writer",
)

# The stale claim the W4b docstring carried: both writers "still use" the shared name.
_STALE_PROSE = (
    "both still\n        use for this file",
    "core/feature_policy.py:440 and coaches/_base_coach.py:94",
)

# (file, qualname): a function, method or module-level name the prose names.
_SYMBOLS = (
    ("agents/agent2_backend/file_ingest.py", "WATCHED"),
    ("app/_game_lifecycle.py", "GameLifecycleManager.on_game_end"),
    ("coaches/tft_coach.py", "Coach._default_payloads"),
    ("core/feature_policy.py", "write_disabled_placeholder"),
    ("core/feature_policy.py", "_write_json"),
    ("core/tft_worker.py", "TftWorker._init_components"),
    ("ops/rc_state_validator.py", "StateValidator.run_once"),
    ("tft/tft_coach_engine.py", "TftCoachEngine._vision_hp"),
    ("coaches/_base_coach.py", "safe_write"),
    ("core/polled_json.py", "atomic_write_text"),
    ("tft/tft_live_analysis.py", "_write"),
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
        "(agents/agent2_backend/\nfile_ingest.py:71, app/_game_lifecycle.py:174,",
        "coaches/tft_coach.py:150,\ncore/feature_policy.py:425, core/tft_worker.py:158,",
        "ops/rc_state_validator.py:53,\ntft/tft_coach_engine.py:255).",
        "# ---- W4: RM-261 shared scratch name (enumerated site :452) ------------",
        "this file is the\n        enumerated RM-261 site :452.",
        "that core/feature_policy.py:440 and coaches/_base_coach.py:94 both still",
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


def test_stale_both_still_use_claim_is_gone():
    """The claim is false at HEAD: both writers delegate to atomic_write_text."""
    text = _text(TARGET)
    back = [s for s in _STALE_PROSE if s in text]
    assert not back, f"stale claim came back in {TARGET.name}: {back}"
    assert "both still" not in _flat(text)


def test_every_named_symbol_resolves_in_its_file():
    bad = [(r, n) for r, n in _SYMBOLS if not _resolves(r, n)]
    assert not bad, f"symbols the target names no longer resolve: {bad}"


def test_every_symbol_is_actually_named_by_the_target():
    """The table must not list a symbol the target does not name (no dead rows)."""
    text = _text(TARGET)
    unnamed = [n for _r, n in _SYMBOLS if n.rsplit(".", 1)[-1] not in text]
    assert not unnamed, f"table rows the target never names: {unnamed}"


def test_the_two_writers_really_delegate_to_the_shared_atomic_helper():
    """Why the 'both still use' claim is stale: read it from the AST, not prose."""
    for rel, fn in (("core/feature_policy.py", "_write_json"),
                    ("coaches/_base_coach.py", "safe_write")):
        tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
        node = next(n for n in tree.body
                    if isinstance(n, _FUNCS) and n.name == fn)
        calls = {c.func.id for c in ast.walk(node)
                 if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)}
        assert "atomic_write_text" in calls, (rel, fn, sorted(calls))
        attrs = {c.func.attr for c in ast.walk(node)
                 if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute)}
        assert "with_suffix" not in attrs, (rel, fn)


def test_symbol_resolver_rejects_a_missing_name():
    """Positive control: the resolver is not vacuously true."""
    assert _resolves("core/feature_policy.py", "write_disabled_placeholder")
    assert _resolves("agents/agent2_backend/file_ingest.py", "WATCHED")
    assert not _resolves("core/feature_policy.py", "no_such_fn")
    assert not _resolves("core/feature_policy.py", "NoSuchClass.write_disabled_placeholder")


def test_target_is_ascii_lf_and_parses():
    raw = TARGET.read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw
    ast.parse(raw.decode("ascii"))
