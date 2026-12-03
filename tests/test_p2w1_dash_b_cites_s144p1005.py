"""S144-P-1005: tests/test_p2w1_dash_b.py names its producers by symbol, not by line.

Slice 7 of the S144-P-998 series (position cites in test files).

The module docstring and two comments of tests/test_p2w1_dash_b.py cited twelve
producer lines (``dashboard/_state_builder.py:263``, ``_adaptation_latch.py:47`` /
``:109``, ``_screen_read.py:157`` / ``:177`` / ``:134``, ``routes_state.py:63`` /
``:74`` / ``:89`` / ``:119`` / ``:697`` / ``:1373`` / ``:99``, ``routes_coach.py:40`` /
``:56`` / ``:44-49``, ``coach_trace.py:114``, ``replay_history.py:91``) and every
cite had drifted (``_state_builder.py:263`` is nowhere near the latch call, which
lives in ``build_state``; ``routes_state.py:1373`` is not in ``_serve_analyze_post``).

Each cite now names the file and the function. This guard pins the repair:

  1. no ``name.ext:NNN`` position cite in the file (a regex positive control proves
     the pattern still matches the old shapes);
  2. the replacement prose is present;
  3. every named symbol still resolves in its file, read from the AST of the real
     source (never a text search a comment could satisfy), with a positive control
     on the resolver; ``build_state`` still calls ``_latch_compute`` and
     ``_serve_analyze_post`` still imports ``urllib.request`` inside its body;
  4. the file is ASCII and LF and still parses.

Tier-1, read-only.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "tests" / "test_p2w1_dash_b.py"

_POSITION_CITE = re.compile(r"\b[\w./-]+\.(?:js|mjs|html|py|css|json|ps1):\d+")

_REPLACEMENT_PROSE = (
    "in dashboard/_state_builder.py build_state (the",
    "`for k, v in _latch_compute(lc).items()` loop)",
    "(API: dashboard/_adaptation_latch.py reset and compute)",
    "(API: dashboard/_screen_read.py trigger_screen_read,",
    "_reset_inflight_for_test and _write)",
    "(API: dashboard/routes_state.py _STATE_CACHE_PAYLOAD,",
    "_timed_build_state, _serve_state, _serve_state_stream)",
    "(API: dashboard/routes_coach.py _serve_coach_trace and",
    "core/coach_trace.py read_recent,",
    "core/replay_history.py list_matches)",
    "dashboard/_handler.py _send, as called by dashboard/routes_coach.py",
    "(called unwrapped in _state_builder.py build_state)",
    "(dashboard/routes_state.py _serve_analyze_post), so no module-local name exists:",
)

# (file, kind, name): kind is "func" (module-level def), "var" (module-level assignment)
# or "method" (Class.name).
_SYMBOLS = (
    ("dashboard/_state_builder.py", "func", "build_state"),
    ("dashboard/_adaptation_latch.py", "func", "reset"),
    ("dashboard/_adaptation_latch.py", "func", "compute"),
    ("dashboard/_screen_read.py", "func", "trigger_screen_read"),
    ("dashboard/_screen_read.py", "func", "_reset_inflight_for_test"),
    ("dashboard/_screen_read.py", "func", "_write"),
    ("dashboard/routes_state.py", "var", "_STATE_CACHE_PAYLOAD"),
    ("dashboard/routes_state.py", "func", "_timed_build_state"),
    ("dashboard/routes_state.py", "func", "_state_payload_cached"),
    ("dashboard/routes_state.py", "func", "_serve_state"),
    ("dashboard/routes_state.py", "func", "_serve_state_stream"),
    ("dashboard/routes_state.py", "func", "_serve_analyze_post"),
    ("dashboard/routes_coach.py", "func", "_serve_coach_trace"),
    ("dashboard/routes_coach.py", "func", "_serve_replay_matches"),
    ("dashboard/routes_coach.py", "func", "_send_json"),
    ("core/coach_trace.py", "func", "read_recent"),
    ("core/replay_history.py", "func", "list_matches"),
    ("dashboard/_handler.py", "method", "Handler._send"),
)

_FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _text(path: Path) -> str:
    return path.read_bytes().decode("ascii")


def _tree(rel: str) -> ast.Module:
    return ast.parse((ROOT / rel).read_text(encoding="utf-8"))


def _find(rel: str, kind: str, name: str):
    """The AST node for a module-level func / var or a Class.method; None if absent."""
    tree = _tree(rel)
    if kind == "func":
        return next((n for n in tree.body if isinstance(n, _FUNCS) and n.name == name), None)
    if kind == "var":
        for n in tree.body:
            if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name) and n.target.id == name:
                return n
            if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in n.targets):
                return n
        return None
    cls_name, meth = name.split(".")
    for c in tree.body:
        if isinstance(c, ast.ClassDef) and c.name == cls_name:
            for m in c.body:
                if isinstance(m, _FUNCS) and m.name == meth:
                    return m
    return None


def _calls_name(node, name: str) -> bool:
    return any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == name
               for n in ast.walk(node))


def _imports_inside(node, module: str) -> bool:
    for n in ast.walk(node):
        if isinstance(n, ast.Import) and any(a.name == module for a in n.names):
            return True
    return False


def test_target_carries_no_position_cite():
    found = _POSITION_CITE.findall(_text(TARGET))
    assert not found, f"position cites came back in {TARGET.name}: {found}"


def test_position_cite_pattern_matches_the_old_shapes():
    """Positive control: the pattern must have caught every shape that was there."""
    for old in (
        "dashboard/_state_builder.py:263, so a",
        "dashboard/_adaptation_latch.py:47 reset, :109 compute)",
        "dashboard/routes_state.py:63 _STATE_CACHE_PAYLOAD,",
        "(dashboard/routes_state.py:697).",
        "dashboard/routes_coach.py:44-49, routes_state.py:99).",
        "(called unwrapped at _state_builder.py:263).",
        "# (dashboard/routes_state.py:1373), so no",
    ):
        assert _POSITION_CITE.search(old), old
    for fine in ("dashboard/routes_state.py _serve_state", "[:200] pattern", "x.py::test", "index.html:"):
        assert not _POSITION_CITE.search(fine), fine


def test_replacement_prose_present():
    text = _text(TARGET)
    missing = [s for s in _REPLACEMENT_PROSE if s not in text]
    assert not missing, f"replacement prose lost: {missing}"


def test_every_named_symbol_resolves_in_its_file():
    assert len(_SYMBOLS) == 18
    bad = [s for s in _SYMBOLS if _find(*s) is None]
    assert not bad, f"symbols the docstring names no longer resolve: {bad}"


def test_symbol_resolver_rejects_a_missing_name():
    """Positive control: the resolver is not vacuously true."""
    assert _find("dashboard/routes_state.py", "func", "_serve_state") is not None
    assert _find("dashboard/routes_state.py", "func", "_no_such") is None
    assert _find("dashboard/routes_state.py", "var", "_NO_SUCH") is None
    assert _find("dashboard/_handler.py", "method", "Handler._no_such") is None
    assert _find("dashboard/_handler.py", "method", "NoSuchClass._send") is None


def test_build_state_still_calls_the_latch_unwrapped_name():
    node = _find("dashboard/_state_builder.py", "func", "build_state")
    assert _calls_name(node, "_latch_compute")
    # positive control: a function that does not call it fails the predicate
    assert not _calls_name(_find("dashboard/routes_state.py", "func", "_serve_state"), "_latch_compute")


def test_serve_analyze_post_still_imports_urllib_request_inside_its_body():
    node = _find("dashboard/routes_state.py", "func", "_serve_analyze_post")
    assert _imports_inside(node, "urllib.request")
    # positive control: a function with no such import fails the predicate
    assert not _imports_inside(_find("dashboard/routes_state.py", "func", "_serve_state"), "urllib.request")


def test_target_is_ascii_lf_and_parses():
    raw = TARGET.read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw
    ast.parse(raw.decode("ascii"))
