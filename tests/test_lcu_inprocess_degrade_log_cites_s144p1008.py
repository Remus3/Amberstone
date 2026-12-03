"""S144-P-1008: tests/rc2_l3/test_lcu_inprocess_degrade_log_rm312.py names its producers by symbol, not by line.

Slice 10 of the S144-P-998 series (position cites in test files).

The module docstring of tests/rc2_l3/test_lcu_inprocess_degrade_log_rm312.py cited its
producers by source line: ``dashboard/_lcu_inprocess.py:182-191`` / ``:255-257`` /
``:340-342`` (the final handler of ``lcu_summary_inprocess``, re-derived three times),
``dashboard/_state_builder._read_lcu_snapshot`` ``(:80-100)``, the frozen
``lcu/lcu_client.py:110``, ``dashboard/routes_state.py:210-230`` / ``:378-390`` /
``:167-178``, ``_state_builder.py:173``, a nine-row API table keyed to
``dashboard/_lcu_inprocess.py`` lines and ``tests/rc2_l3/test_lcu_inprocess_l3.py:37``.
Every one had drifted (the table alone had been re-derived three times and went stale
each time a neighbouring slice moved a line).

Each cite now names the file and the function. This guard pins the repair:

  1. no ``name.ext:NNN`` and no space- or paren-led ``:NNN`` position cite in the file (the ``:8889``
     relay port is not a position and is excepted; a regex positive control proves the
     patterns still match the old shapes);
  2. the replacement prose is present;
  3. every named symbol still resolves in its file, read from the AST of the real source
     (never a text search a comment could satisfy), with a positive control on the
     resolver; ``lcu_summary_inprocess`` still ends in an ``except Exception`` that calls
     ``_log_degrade`` and still reads ``client._port`` (as does ``_get_client``);
     ``_read_lcu_snapshot`` still reads the ``RC_LCU_INPROCESS`` gate;
     ``_state_cadence_s`` still reads ``RC_STATE_CADENCE_SEC``; ``LcuClient.connect`` still
     owns the lockfile-missing notice; both modules still bind ``log`` to
     ``rc.web_dashboard``;
  4. the file is ASCII and LF and still parses.

Tier-1, read-only.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "tests" / "rc2_l3" / "test_lcu_inprocess_degrade_log_rm312.py"

_STATE_BUILDER = "dashboard/_state_builder.py"
_LCU_INPROCESS = "dashboard/_lcu_inprocess.py"
_ROUTES_STATE = "dashboard/routes_state.py"
_LCU_CLIENT = "lcu/lcu_client.py"
_L3_TEST = "tests/rc2_l3/test_lcu_inprocess_l3.py"

_POSITION_CITE = re.compile(r"\b[\w./-]+\.(?:js|mjs|html|py|css|json|ps1):\d+")
_BARE_CITE = re.compile(r"[\s(]:\d{2,4}(?:-\d+)?\b")  # also the parenthesised "(:80-100)" shape
_PORT_EXCEPTION = ":8889"  # the vision relay port named in prose, not a source position

_REPLACEMENT_PROSE = (
    "(the final handler of ``lcu_summary_inprocess`` in",
    "``dashboard/_lcu_inprocess.py``, which now calls ``_log_degrade``;",
    "so it is named by function, not",
    "``dashboard/_state_builder._read_lcu_snapshot`` falls back to the",
    "the frozen ``LcuClient.connect`` in ``lcu/lcu_client.py`` already",
    "(``_timed_build_state``, ``_serve_state`` and ``_serve_state_stream`` in",
    "(``_state_cadence_s`` in ``dashboard/routes_state.py``)",
    "``_read_lcu_snapshot`` in ``dashboard/_state_builder.py`` gates it",
    "API surface, named by symbol.",
    "dashboard/_lcu_inprocess.py (module-level def)",
    "dashboard/_lcu_inprocess.py (module-level import)",
    "dashboard/_lcu_inprocess.py (module-level ``log``)",
    "dashboard/_state_builder.py (module-level ``log``)",
    "Mirrors ``_StubClient`` in tests/rc2_l3/test_lcu_inprocess_l3.py.",
)

# (file, kind, name): kind is "func" (module-level def), "var" (module-level binding; an
# assignment or an import alias), "class" or "Class.method".
_SYMBOLS = (
    (_LCU_INPROCESS, "func", "lcu_summary_inprocess"),
    (_LCU_INPROCESS, "func", "_log_degrade"),
    (_LCU_INPROCESS, "func", "_get_client"),
    (_LCU_INPROCESS, "var", "shape_snapshot"),
    (_LCU_INPROCESS, "func", "_read_relay_snapshot"),
    (_LCU_INPROCESS, "func", "_reset_client_for_tests"),
    (_LCU_INPROCESS, "func", "_expire_degrade_log_for_tests"),
    (_LCU_INPROCESS, "var", "log"),
    (_STATE_BUILDER, "func", "_read_lcu_snapshot"),
    (_STATE_BUILDER, "var", "log"),
    (_ROUTES_STATE, "func", "_timed_build_state"),
    (_ROUTES_STATE, "func", "_serve_state"),
    (_ROUTES_STATE, "func", "_serve_state_stream"),
    (_ROUTES_STATE, "func", "_state_cadence_s"),
    (_LCU_CLIENT, "method", "LcuClient.connect"),
    (_L3_TEST, "class", "_StubClient"),
)

_FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _text(path: Path) -> str:
    return path.read_bytes().decode("ascii")


def _tree(rel: str) -> ast.Module:
    return ast.parse((ROOT / rel).read_text(encoding="utf-8"))


def _find(rel: str, kind: str, name: str):
    """The AST node for a module-level func / class / binding / method; None if absent."""
    tree = _tree(rel)
    if kind == "func":
        return next((n for n in tree.body if isinstance(n, _FUNCS) and n.name == name), None)
    if kind == "class":
        return next((n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == name), None)
    if kind == "method":
        cls_name, meth = name.split(".")
        cls = next((n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls_name), None)
        if cls is None:
            return None
        return next((n for n in cls.body if isinstance(n, _FUNCS) and n.name == meth), None)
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


def _reads_attr(node, attr: str) -> bool:
    return any(isinstance(n, ast.Attribute) and n.attr == attr and isinstance(n.ctx, ast.Load)
               for n in ast.walk(node))


def _exception_handlers(node):
    """Every ``except Exception`` handler under a node (with or without ``as``)."""
    return [h for h in ast.walk(node)
            if isinstance(h, ast.ExceptHandler) and isinstance(h.type, ast.Name) and h.type.id == "Exception"]


def test_target_carries_no_position_cite():
    text = _text(TARGET).replace(_PORT_EXCEPTION, ":PORT")
    found = _POSITION_CITE.findall(text) + _BARE_CITE.findall(text)
    assert not found, f"position cites came back in {TARGET.name}: {found}"


def test_position_cite_patterns_match_the_old_shapes():
    """Positive control: the patterns must have caught every shape that was there."""
    for old in (
        "(``dashboard/_lcu_inprocess.py:182-191`` as filed 2026-08-31; the same three",
        "the frozen ``lcu/lcu_client.py:110`` already emits its own",
        "(``dashboard/routes_state.py:210-230`` + :378-390), so a persistent fault",
        "  * ``lcu_summary_inprocess``        dashboard/_lcu_inprocess.py:289",
        "    Mirrors tests/rc2_l3/test_lcu_inprocess_l3.py:37. These are ordinary",
        "``_state_builder.py:173`` gates it on",
    ):
        assert _POSITION_CITE.search(old), old
    for old in ("(``dashboard/routes_state.py:210-230`` + :378-390), so",
                "NOT the 1.0 s the TTL comment at :210 states, which",
                "  * ``_read_lcu_snapshot`` (:80-100) falls back"):
        assert _BARE_CITE.search(old), old
    # the port exception is explicit, not accidental: the raw patterns do see the port
    assert _BARE_CITE.search("the in-process L3 degrade to the :8889 relay must")
    assert not _BARE_CITE.search("the in-process L3 degrade to the :PORT relay must")
    for fine in ("dashboard/_lcu_inprocess.py (module-level def)", "[:200] slice", "x.py::test",
                 "02:54 to 20:44", "(``_state_cadence_s`` in ``dashboard/routes_state.py``)"):
        assert not _POSITION_CITE.search(fine), fine
        assert not _BARE_CITE.search(fine), fine


def test_replacement_prose_present():
    text = _text(TARGET)
    missing = [s for s in _REPLACEMENT_PROSE if s not in text]
    assert not missing, f"replacement prose lost: {missing}"


def test_every_named_symbol_resolves_in_its_file():
    assert len(_SYMBOLS) == 16
    bad = [s for s in _SYMBOLS if _find(*s) is None]
    assert not bad, f"symbols the docstring names no longer resolve: {bad}"


def test_symbol_resolver_rejects_a_missing_name():
    """Positive control: the resolver is not vacuously true."""
    assert _find(_LCU_INPROCESS, "func", "lcu_summary_inprocess") is not None
    assert _find(_LCU_INPROCESS, "func", "_no_such") is None
    assert _find(_LCU_INPROCESS, "var", "_NO_SUCH") is None
    assert _find(_LCU_INPROCESS, "func", "shape_snapshot") is None  # an import alias is not a def
    assert _find(_LCU_CLIENT, "method", "LcuClient.no_such") is None
    assert _find(_LCU_CLIENT, "method", "NoSuch.connect") is None
    assert _find(_L3_TEST, "class", "_NoSuch") is None


def test_lcu_summary_inprocess_still_ends_in_an_except_exception_that_logs():
    node = _find(_LCU_INPROCESS, "func", "lcu_summary_inprocess")
    handlers = _exception_handlers(node)
    assert handlers and _calls_name(handlers[-1], "_log_degrade")
    # positive control: the throttled logger itself is not the handler under test
    other = _find(_LCU_INPROCESS, "func", "_log_degrade")
    assert not _calls_name(other, "_log_degrade")


def test_client_port_is_read_in_both_named_places():
    assert _reads_attr(_find(_LCU_INPROCESS, "func", "_get_client"), "_port")
    assert _reads_attr(_find(_LCU_INPROCESS, "func", "lcu_summary_inprocess"), "_port")
    # positive control: a function that never touches the client does not read it
    assert not _reads_attr(_find(_LCU_INPROCESS, "func", "_log_degrade"), "_port")


def test_read_lcu_snapshot_still_reads_the_gate():
    node = _find(_STATE_BUILDER, "func", "_read_lcu_snapshot")
    assert _mentions_str(node, "RC_LCU_INPROCESS")
    # positive control: a different producer does not carry the gate
    assert not _mentions_str(_find(_ROUTES_STATE, "func", "_state_cadence_s"), "RC_LCU_INPROCESS")


def test_state_cadence_reads_its_env_var():
    node = _find(_ROUTES_STATE, "func", "_state_cadence_s")
    assert _mentions_str(node, "RC_STATE_CADENCE_SEC")
    assert not _mentions_str(_find(_STATE_BUILDER, "func", "_read_lcu_snapshot"), "RC_STATE_CADENCE_SEC")


def test_lcu_client_connect_still_owns_the_lockfile_missing_notice():
    node = _find(_LCU_CLIENT, "method", "LcuClient.connect")
    assert _reads_attr(node, "_lockfile_missing_logged")
    # positive control: the lazy client getter in the dashboard module does not
    assert not _reads_attr(_find(_LCU_INPROCESS, "func", "_get_client"), "_lockfile_missing_logged")


def test_both_modules_bind_the_shared_logger_name():
    for rel in (_STATE_BUILDER, _LCU_INPROCESS):
        node = _find(rel, "var", "log")
        assert _mentions_str(node, "rc.web_dashboard"), rel
    # positive control: an unrelated binding does not carry the name
    assert not _mentions_str(_find(_LCU_INPROCESS, "var", "shape_snapshot"), "rc.web_dashboard")


def test_target_is_ascii_lf_and_parses():
    raw = TARGET.read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw
    ast.parse(raw.decode("ascii"))
