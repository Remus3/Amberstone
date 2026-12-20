"""S144-P-1272: the executor's self-reported REGRESS reaches the directive chain as REGRESS.

Measured 2026-12-17 at lane/repo HEAD fa8e0dbb10 (ops/loop/loop_controller.py).
When the executor's done record says ``regressions``, ``main()`` wraps the
auditor's verdict: "VERDICT: REGRESS", a line saying Claude self-reported it
could not reach green, a blank line, then the auditor's own verdict, which may
itself be one of the controller's "VERDICT: CLEAN" plus "(not audited)" pairs.
``record_directive_outcome`` then writes the chain record from that text.

S144-P-1271 taught the record to keep a lone parenthesised second line as
``note``. Nothing pinned what the WRAPPED verdict records, and it is the one
shape where an inner qualifier sits in the text: a promoted inner "(no new
commit this cycle)" would show the director a REGRESS cycle labelled with a
CLEAN cycle's excuse. The record must keep "VERDICT: REGRESS" as its verdict,
no note, and ``regress`` True, and the chain line must read [VERDICT: REGRESS].

The wrap prefix is read from ``main()``'s own source by AST, so the test
follows the real string, and fails if the wrap or its hand-off to
``record_directive_outcome`` moves away from the shape checked here.
"""
from __future__ import annotations

import ast
import importlib.util
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
_SRC = _ROOT / "ops" / "loop" / "loop_controller.py"

_NO_ID = "(no commit id this cycle - HEAD unreadable, none reported; not audited)"
_NO_NEW = "(no new commit this cycle)"
_ADJ_ERR = ("(auditor adjudicator error - could not audit this cycle; "
            "treated as non-regress)")
_FIXED = "(fixed-directive mode: auditor disabled)"

_INNER = [
    pytest.param("VERDICT: CLEAN\nThe diff only touches docs.", id="auditor-clean"),
    pytest.param("VERDICT: REGRESS\nitem 4 reverted", id="auditor-regress"),
    pytest.param(f"VERDICT: CLEAN\n{_NO_ID}", id="no-commit-id"),
    pytest.param(f"VERDICT: CLEAN\n{_NO_NEW}", id="no-new-commit"),
    pytest.param(f"VERDICT: CLEAN\n{_ADJ_ERR}", id="adjudicator-error"),
    pytest.param(f"VERDICT: CLEAN\n{_FIXED}", id="fixed-mode"),
    pytest.param("", id="empty"),
]


def _load():
    name = "loop_controller_uut_s144p1272"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, _SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def lc():
    return _load()


def _main_def():
    tree = ast.parse(_SRC.read_text(encoding="utf-8"))
    mains = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "main"]
    assert len(mains) == 1, "loop_controller.py has no single top-level main()"
    return mains[0]


def _is_regressions_get(node):
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr == "get" and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "done" and len(node.args) == 1
            and isinstance(node.args[0], ast.Constant)
            and node.args[0].value == "regressions")


def _wrap_site():
    """The ``if done.get("regressions"): verdict = (<prefix> + verdict)`` in main()."""
    sites = []
    for node in ast.walk(_main_def()):
        if not (isinstance(node, ast.If) and _is_regressions_get(node.test)):
            continue
        for stmt in node.body:
            if (isinstance(stmt, ast.Assign) and len(stmt.targets) == 1
                    and isinstance(stmt.targets[0], ast.Name)
                    and stmt.targets[0].id == "verdict"
                    and isinstance(stmt.value, ast.BinOp)
                    and isinstance(stmt.value.op, ast.Add)
                    and isinstance(stmt.value.left, ast.Constant)
                    and isinstance(stmt.value.left.value, str)
                    and isinstance(stmt.value.right, ast.Name)
                    and stmt.value.right.id == "verdict"):
                sites.append(stmt)
    assert len(sites) == 1, f"expected one regressions wrap in main(), found {len(sites)}"
    return sites[0]


def _wrap_prefix():
    return _wrap_site().value.left.value


def _wrap(verdict):
    return _wrap_prefix() + verdict


# ---- the wrap's shape, read from main() --------------------------------

def test_wrap_prefix_is_a_regress_verdict_with_a_free_text_reason():
    prefix = _wrap_prefix()
    lines = [s.strip() for s in prefix.splitlines() if s.strip()]
    assert lines[0] == "VERDICT: REGRESS"
    assert len(lines) == 2, lines
    # Free text, not a controller qualifier: it must never read as a note.
    assert not lines[1].startswith("(")
    assert "self-reported" in lines[1]
    assert prefix.endswith("\n\n"), "the inner verdict must start on its own line"


def test_main_hands_the_wrapped_verdict_and_done_to_the_chain():
    """record_directive_outcome gets the post-wrap ``verdict`` and ``done``."""
    wrap_line = _wrap_site().lineno
    calls = [n for n in ast.walk(_main_def())
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
             and n.func.id == "record_directive_outcome"]
    assert len(calls) == 1, f"expected one chain write in main(), found {len(calls)}"
    call = calls[0]
    assert call.lineno > wrap_line
    names = [a.id if isinstance(a, ast.Name) else None for a in call.args]
    assert names[4:6] == ["done", "verdict"], names
    # Nothing between the wrap and the chain write rebinds ``verdict``.
    rebinds = [n.lineno for n in ast.walk(_main_def())
               if isinstance(n, ast.Assign) and wrap_line < n.lineno < call.lineno
               and any(isinstance(t, ast.Name) and t.id == "verdict" for t in n.targets)]
    assert rebinds == []


# ---- what the chain records for a wrapped verdict ------------------------

def _record(lc, ctl, verdict, cycle=1):
    return lc.record_directive_outcome(
        cycle, "THEME: lift\nSCOPE: unit", "aaaaaaaa", "bbbbbbbb",
        {"tests_pass": 0, "regressions": True}, verdict, ctl=ctl)


@pytest.mark.parametrize("inner", _INNER)
def test_wrapped_verdict_records_regress_with_no_note(lc, tmp_path, inner):
    rec = _record(lc, tmp_path, _wrap(inner))
    assert rec["verdict"] == "VERDICT: REGRESS"
    assert rec["note"] == ""
    assert rec["regress"] is True
    stored = lc.read_directive_history(5, ctl=tmp_path)[-1]
    assert (stored["verdict"], stored["note"], stored["regress"]) == ("VERDICT: REGRESS", "", True)


@pytest.mark.parametrize("inner", _INNER)
def test_chain_line_reads_regress_and_no_inner_qualifier(lc, tmp_path, inner):
    _record(lc, tmp_path, _wrap(inner), cycle=7)
    chain = lc._format_directive_chain(lc.read_directive_history(5, ctl=tmp_path))
    assert chain == "- cycle 7: lift - unit -> bbbbbbbb [VERDICT: REGRESS]", chain
    for qualifier in (_NO_ID, _NO_NEW, _ADJ_ERR, _FIXED):
        assert qualifier not in chain


def test_unwrapped_qualifier_still_rides_as_note(lc, tmp_path):
    """Control: the same inner verdict WITHOUT the wrap keeps S144-P-1271's note."""
    rec = lc.record_directive_outcome(
        1, "THEME: lift", "aaaaaaaa", "bbbbbbbb",
        {"tests_pass": 1, "regressions": False}, f"VERDICT: CLEAN\n{_NO_NEW}", ctl=tmp_path)
    assert (rec["verdict"], rec["note"]) == ("VERDICT: CLEAN", _NO_NEW)
