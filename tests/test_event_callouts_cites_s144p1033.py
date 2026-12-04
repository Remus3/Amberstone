"""S144-P-1033: tests/test_event_callouts_lane8_cycle44.py names its producers by symbol.

Slice 25 of the S144-P-998 series (position cites in test files).

The lane 8 cycle 44 event_callouts test located its producers by bare
``name.py:NNN`` positions (``dashboard/routes_state.py:226``,
``dashboard/_deterministic_coaching.py`` ``:929`` / ``:959``,
``agents/_supervisor_http.py:190``, ``performance_tracker.py:55``,
``core/liveclient_cache.py:201``, ``dashboard/_liveclient.py:315``,
``core/district_fusion.py:178`` and ``core/event_callouts.py:302``). Measured against
HEAD every one had drifted, and one claim had gone stale in substance: the module
said the chain was "unguarded at every RC hop", but ``dashboard/_liveclient.py`` now
rejects a non-finite event time (``_event_time``) and coerces the game clock through
``_int_or_zero``, and ``core/district_fusion._within_window`` skips a non-finite
event explicitly. Each cite now names the symbol and the stale claim reads as
history.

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
TARGET = ROOT / "tests" / "test_event_callouts_lane8_cycle44.py"

_POSITION_CITE = re.compile(r"\b[\w./-]+\.(?:js|mjs|html|py|css|json|ps1):\d+")
# A bare ``(:660`` / `` :20-25`` / ``):24-177`` / ``/:112`` position; a port is not one.
_BARE_CITE = re.compile(r"[\s()/]:(?!(?:2999|8\d{3})\b)\d{2,4}(?:-\d+)?\b")
_LINE_CITE = re.compile(r"\bline[- ]\d+\b")

_REPLACEMENT_PROSE = (
    "Both callers in ``dashboard/_deterministic_coaching.py`` (the cold-start inline",
    "call in ``compute_deterministic`` and the background ``_run`` in ``_spawn_refresh``)",
    "``dashboard/routes_state.py`` ``_state_payload_cached`` serializes the state with",
    "``allow_nan=False`` in ``agents/_supervisor_http.py`` ``_send_json``,",
    "``performance_tracker._atomic_write_json`` and three more modules",
    "``core/liveclient_cache._fetch_once`` parses the Live Client body with",
    "REACHABILITY, scoped honestly. RC hop AT AUDIT TIME: the chain was complete and",
    "``dashboard/_liveclient.py`` ``liveclient_summary`` admitted the",
    "``dashboard/_liveclient.py`` now rejects a non-finite event time in ``_event_time``",
    "``core/district_fusion.py`` ``_within_window`` consumes the same",
    "(the pre-fix ``int(elapsed_since_first // cadence_s)`` in ``next_callouts``).",
    "dashboard/routes_state._state_payload_cached dumps at allow_nan=True, so a NaN",
    "and needed no change; it now says so itself",
)

# (file, qualname): a function, method or module-level name the prose names.
_SYMBOLS = (
    ("dashboard/routes_state.py", "_state_payload_cached"),
    ("dashboard/_deterministic_coaching.py", "compute_deterministic"),
    ("dashboard/_deterministic_coaching.py", "_spawn_refresh"),
    ("agents/_supervisor_http.py", "_QuietHandler._send_json"),
    ("performance_tracker.py", "_atomic_write_json"),
    ("core/liveclient_cache.py", "_fetch_once"),
    ("dashboard/_liveclient.py", "liveclient_summary"),
    ("dashboard/_liveclient.py", "_event_time"),
    ("dashboard/_liveclient.py", "_int_or_zero"),
    ("core/district_fusion.py", "_within_window"),
    ("core/event_callouts.py", "next_callouts"),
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
        "``dashboard/routes_state.py:226`` serializes the state with",
        "Both callers in ``dashboard/_deterministic_coaching.py`` (:929 inline, :959 background)",
        "with ``allow_nan=False`` in ``agents/_supervisor_http.py:190``,",
        "``performance_tracker.py:55`` and three more modules",
        "``core/liveclient_cache.py:201`` parses the Live Client body with",
        "``dashboard/_liveclient.py:315`` admits the",
        "``core/district_fusion.py:178`` ``_within_window`` consumes the same",
        "# (core/event_callouts.py:302).",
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
    assert _resolves("core/event_callouts.py", "next_callouts")
    assert _resolves("agents/_supervisor_http.py", "_QuietHandler._send_json")
    assert not _resolves("core/event_callouts.py", "no_such_fn")
    assert not _resolves("agents/_supervisor_http.py", "NoSuchClass._send_json")


def test_target_is_ascii_lf_and_parses():
    raw = TARGET.read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw
    ast.parse(raw.decode("ascii"))
