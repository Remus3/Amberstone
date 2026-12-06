"""s172 - no test hands page.wait_for_function an ASYNC predicate.

Playwright's wait_for_function does not await a Promise the predicate returns,
and a Promise is truthy, so an ``async () => ...`` predicate ends the wait at
once (measured 2026-11-26 on Playwright 1.59 and 1.65: ``async () => false``
returned in 0.01 s). Five DS panel tests waited for the champion index that
way and raced its load; test_ds_statcheck_champ_rebind_rm196 lost the race on
the CI runner (ci 45903006209). They now go through
tests/snapshot_panels/_champ_names.py, which imports once and polls a sync
predicate. This AST guard stops the pattern coming back.
"""
from __future__ import annotations

import ast

from tests._repo_walk import REPO_ROOT, iter_repo_files, relative_posix, self_check


def _predicate(call: ast.Call) -> ast.expr | None:
    if call.args:
        return call.args[0]
    for kw in call.keywords:
        if kw.arg == "expression":
            return kw.value
    return None


def _consts(tree: ast.Module) -> dict[str, ast.expr]:
    """Module-level ``NAME = <expr>`` assignments (RM-2133): a predicate held
    in a named constant is resolved through this map."""
    out: dict[str, ast.expr] = {}
    for st in tree.body:
        if isinstance(st, ast.Assign):
            for t in st.targets:
                if isinstance(t, ast.Name):
                    out[t.id] = st.value
        elif isinstance(st, ast.AnnAssign) and isinstance(st.target, ast.Name)                 and st.value is not None:
            out[st.target.id] = st.value
    return out


def _async_text(node: ast.expr | None, consts: dict | None = None) -> bool:
    """True for a string literal (or a + concatenation of them, or a module
    constant holding one) that opens with an async function."""
    parts: list[str] = []
    consts = consts or {}
    seen: set[str] = set()

    def walk(n):
        if isinstance(n, ast.Name) and n.id in consts and n.id not in seen:
            seen.add(n.id)
            walk(consts[n.id])
        elif isinstance(n, ast.Constant) and isinstance(n.value, str):
            parts.append(n.value)
        elif isinstance(n, ast.JoinedStr):
            for v in n.values:
                walk(v)
        elif isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
            walk(n.left)
            walk(n.right)

    if node is None:
        return False
    walk(node)
    text = "".join(parts).lstrip().lstrip("(").lstrip()
    return text.startswith("async")


def _offenders(source: str) -> tuple[int, list[int]]:
    calls, bad = 0, []
    tree = ast.parse(source)
    consts = _consts(tree)
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "wait_for_function"):
            calls += 1
            if _async_text(_predicate(node), consts):
                bad.append(node.lineno)
    return calls, bad


def test_the_detector_flags_an_async_predicate_and_passes_a_sync_one():
    src = (
        "page.wait_for_function('''async () => { return false; }''')\n"
        "page.wait_for_function(expression='(async () => 1)')\n"
        "page.wait_for_function('() => !!window.x', timeout=5)\n"
        "page.wait_for_function('(ids) => ids.length', arg=[1])\n"
    )
    assert _offenders(src) == (4, [1, 2])


def test_the_detector_resolves_a_predicate_held_in_a_named_constant():
    src = (
        "_READY = 'async () => 1'\n"
        "_PART = 'async () => '\n"
        "_JOINED = _PART + '1'\n"
        "_OK = '() => !!window.x'\n"
        "page.wait_for_function(_READY)\n"
        "page.wait_for_function(expression=_JOINED)\n"
        "page.wait_for_function(_OK)\n"
        "page.wait_for_function(_unknown)\n"
    )
    assert _offenders(src) == (4, [5, 6])


def test_no_test_waits_on_an_async_predicate():
    self_check()
    calls, bad = 0, []
    for path in iter_repo_files(REPO_ROOT / "tests", ("*.py",)):
        n, lines = _offenders(path.read_text(encoding="utf-8"))
        calls += n
        bad += [f"{relative_posix(path)}:{ln}" for ln in lines]
    # The snapshot suite waits on page state in many places; a walk that saw
    # only a handful of calls is not a real scan.
    assert calls >= 50, f"only {calls} wait_for_function calls seen"
    assert not bad, f"async wait_for_function predicates: {bad}"
