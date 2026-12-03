"""S144-P-1007: tests/test_state_builder_inprocess_degrade.py names its producers by symbol, not by line.

Slice 9 of the S144-P-998 series (position cites in test files).

The module docstring of tests/test_state_builder_inprocess_degrade.py cited its producers
by source line: ``dashboard/_lcu_inprocess.py:340`` (the final handler of
``lcu_summary_inprocess``), ``dashboard/routes_state.py:167-178`` (the state cadence) and a
seven-row API table at ``dashboard/_state_builder.py:108`` / ``:155`` / ``:173`` / ``:175`` /
``:177`` / ``:37`` / ``:42`` plus ``dashboard/_lcu_inprocess.py:78``. Every one had drifted
(the cadence reader is ``_state_cadence_s`` at a different line; the handler sits at a
different line again).

Each cite now names the file and the function. This guard pins the repair:

  1. no ``name.ext:NNN`` and no space-led ``:NNN`` position cite in the file (the ``:8889``
     relay port is not a position and is excepted; a regex positive control proves the
     patterns still match the old shapes);
  2. the replacement prose is present;
  3. every named symbol still resolves in its file, read from the AST of the real source
     (never a text search a comment could satisfy), with a positive control on the
     resolver; ``_read_lcu_snapshot`` still reads the ``RC_LCU_INPROCESS`` gate, still
     imports ``dashboard._lcu_inprocess`` inside a ``try`` and its ``except Exception``
     still calls ``_log_inprocess_caller_degrade``; ``lcu_summary_inprocess`` still ends in
     an ``except Exception`` that calls ``_log_degrade``; ``_state_cadence_s`` still reads
     ``RC_STATE_CADENCE_SEC``; both modules still bind ``log`` to ``rc.web_dashboard``;
  4. the file is ASCII and LF and still parses.

Tier-1, read-only.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "tests" / "test_state_builder_inprocess_degrade.py"

_STATE_BUILDER = "dashboard/_state_builder.py"
_LCU_INPROCESS = "dashboard/_lcu_inprocess.py"
_ROUTES_STATE = "dashboard/routes_state.py"

_POSITION_CITE = re.compile(r"\b[\w./-]+\.(?:js|mjs|html|py|css|json|ps1):\d+")
_BARE_CITE = re.compile(r"\s:\d{2,4}(?:-\d+)?\b")
_PORT_EXCEPTION = ":8889"  # the vision relay port named in prose, not a source position

_REPLACEMENT_PROSE = (
    "(the final handler of ``lcu_summary_inprocess`` in",
    "``dashboard/_lcu_inprocess.py``, which calls ``_log_degrade``)",
    "(``_state_cadence_s`` in ``dashboard/routes_state.py``)",
    "API surface, named by symbol",
    "dashboard/_state_builder.py (module-level def)",
    "(``_read_lcu_snapshot``, the ``os.environ.get`` test)",
    "(``_read_lcu_snapshot``, inside the ``try``)",
    "``_log_inprocess_caller_degrade``)",
    "(module-level import from ``dashboard._liveclient``)",
    "dashboard/_lcu_inprocess.py (module-level ``log``)",
)

# (file, kind, name): kind is "func" (module-level def) or "var" (module-level binding;
# an assignment or an import alias).
_SYMBOLS = (
    (_STATE_BUILDER, "func", "_log_inprocess_caller_degrade"),
    (_STATE_BUILDER, "func", "_read_lcu_snapshot"),
    (_STATE_BUILDER, "var", "lcu_summary"),
    (_STATE_BUILDER, "var", "log"),
    (_LCU_INPROCESS, "func", "lcu_summary_inprocess"),
    (_LCU_INPROCESS, "func", "_log_degrade"),
    (_LCU_INPROCESS, "var", "log"),
    (_ROUTES_STATE, "func", "_state_cadence_s"),
)

_FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _text(path: Path) -> str:
    return path.read_bytes().decode("ascii")


def _tree(rel: str) -> ast.Module:
    return ast.parse((ROOT / rel).read_text(encoding="utf-8"))


def _find(rel: str, kind: str, name: str):
    """The AST node for a module-level func / binding; None if absent."""
    tree = _tree(rel)
    if kind == "func":
        return next((n for n in tree.body if isinstance(n, _FUNCS) and n.name == name), None)
    for n in tree.body:
        if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name) and n.target.id == name:
            return n
        if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in n.targets):
            return n
        if isinstance(n, ast.ImportFrom) and any((a.asname or a.name) == name for a in n.names):
            return n
    return None


def _calls_name(node, name: str) -> bool:
    return any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == name
               for n in ast.walk(node))


def _mentions_str(node, value: str) -> bool:
    return any(isinstance(n, ast.Constant) and n.value == value for n in ast.walk(node))


def _exception_handlers(node):
    """Every ``except Exception`` handler under a node."""
    return [h for h in ast.walk(node)
            if isinstance(h, ast.ExceptHandler) and isinstance(h.type, ast.Name) and h.type.id == "Exception"]


def _handler_calls(node, name: str) -> bool:
    return any(_calls_name(h, name) for h in _exception_handlers(node))


def _imports_in_try(node, module: str) -> bool:
    for t in ast.walk(node):
        if isinstance(t, ast.Try):
            for stmt in t.body:
                for n in ast.walk(stmt):
                    if isinstance(n, ast.ImportFrom) and n.module == module:
                        return True
    return False


def test_target_carries_no_position_cite():
    text = _text(TARGET).replace(_PORT_EXCEPTION, ":PORT")
    found = _POSITION_CITE.findall(text) + _BARE_CITE.findall(text)
    assert not found, f"position cites came back in {TARGET.name}: {found}"


def test_position_cite_patterns_match_the_old_shapes():
    """Positive control: the patterns must have caught every shape that was there."""
    for old in (
        "with ``except Exception`` at ``dashboard/_lcu_inprocess.py:340``, so",
        "(``dashboard/routes_state.py:167-178``), i.e. about 2 Hz, so an",
        "  * ``_read_lcu_snapshot``                dashboard/_state_builder.py:155",
        "  * logger name \"rc.web_dashboard\"        dashboard/_state_builder.py:42,",
    ):
        assert _POSITION_CITE.search(old), old
    for old in ("                                          dashboard/_lcu_inprocess.py:78",
                "the caller seam at :177 and"):
        assert _BARE_CITE.search(old) or _POSITION_CITE.search(old), old
    assert _BARE_CITE.search("the caller seam at :177 and")
    # the port exception is explicit, not accidental: the raw patterns do see the port
    assert _BARE_CITE.search("pays the :8889 relay hop")
    assert not _BARE_CITE.search("pays the :PORT relay hop")
    for fine in ("dashboard/_state_builder.py (module-level def)", "[:200] slice", "x.py::test",
                 "02:54 to 20:44", "(``_state_cadence_s`` in ``dashboard/routes_state.py``)"):
        assert not _POSITION_CITE.search(fine), fine
        assert not _BARE_CITE.search(fine), fine


def test_replacement_prose_present():
    text = _text(TARGET)
    missing = [s for s in _REPLACEMENT_PROSE if s not in text]
    assert not missing, f"replacement prose lost: {missing}"


def test_every_named_symbol_resolves_in_its_file():
    assert len(_SYMBOLS) == 8
    bad = [s for s in _SYMBOLS if _find(*s) is None]
    assert not bad, f"symbols the docstring names no longer resolve: {bad}"


def test_symbol_resolver_rejects_a_missing_name():
    """Positive control: the resolver is not vacuously true."""
    assert _find(_STATE_BUILDER, "func", "_read_lcu_snapshot") is not None
    assert _find(_STATE_BUILDER, "func", "_no_such") is None
    assert _find(_STATE_BUILDER, "var", "_NO_SUCH") is None
    assert _find(_STATE_BUILDER, "func", "lcu_summary") is None  # an import alias is not a def
    assert _find(_ROUTES_STATE, "func", "_no_such") is None


def test_read_lcu_snapshot_gate_import_and_caller_seam():
    node = _find(_STATE_BUILDER, "func", "_read_lcu_snapshot")
    assert _mentions_str(node, "RC_LCU_INPROCESS")
    assert _imports_in_try(node, "dashboard._lcu_inprocess")
    assert _handler_calls(node, "_log_inprocess_caller_degrade")
    # positive control: a function that has none of these fails each predicate
    other = _find(_STATE_BUILDER, "func", "_log_inprocess_caller_degrade")
    assert not _mentions_str(other, "RC_LCU_INPROCESS")
    assert not _imports_in_try(other, "dashboard._lcu_inprocess")
    assert not _handler_calls(other, "_log_inprocess_caller_degrade")


def test_lcu_summary_inprocess_still_ends_in_an_except_exception_that_logs():
    node = _find(_LCU_INPROCESS, "func", "lcu_summary_inprocess")
    handlers = _exception_handlers(node)
    assert handlers and _calls_name(handlers[-1], "_log_degrade")
    # positive control: the throttled logger itself is not the handler under test
    other = _find(_LCU_INPROCESS, "func", "_log_degrade")
    assert not _calls_name(other, "_log_degrade")


def test_state_cadence_reads_its_env_var():
    node = _find(_ROUTES_STATE, "func", "_state_cadence_s")
    assert _mentions_str(node, "RC_STATE_CADENCE_SEC")
    assert not _mentions_str(_find(_STATE_BUILDER, "func", "_read_lcu_snapshot"), "RC_STATE_CADENCE_SEC")


def test_both_modules_bind_the_shared_logger_name():
    for rel in (_STATE_BUILDER, _LCU_INPROCESS):
        node = _find(rel, "var", "log")
        assert _mentions_str(node, "rc.web_dashboard"), rel
    # positive control: an unrelated binding does not carry the name
    assert not _mentions_str(_find(_STATE_BUILDER, "var", "lcu_summary"), "rc.web_dashboard")


def test_target_is_ascii_lf_and_parses():
    raw = TARGET.read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw
    ast.parse(raw.decode("ascii"))
