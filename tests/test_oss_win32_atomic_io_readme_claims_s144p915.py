"""The oss/win32_atomic_io README's claims about _atomic.py are pinned against the code (S144-P-915).

Measured 2026-11-14: the README cited ``_atomic.py:168`` / ``:173`` / ``:176`` for the three logging branches of
``read_json_dict``, ``:160-162`` for the silent ``OSError`` branch and ``_atomic.py:51`` for the bare
``PermissionError`` catch. The module had since gained the fsync, the RecursionError and the lone-surrogate changes, so
the branches were really at 194 / 203 / 206, 186 and 58: every cite pointed at the wrong line and no test read them.
A file:line cite in shipped prose rots on the next edit of the file, so the README now describes each branch by
symbol and this file pins both halves:

- the README carries no ``_atomic.py:<n>`` cite and no bare ``:<n>`` / ``:<n>-<m>`` line reference;
- the claims the cites supported hold on the AST of ``_atomic.py``: of the five degraded inputs three ``_log.warning``
  and two are silent, the silent ones share one ``except OSError`` branch with no call in it, the retry catches a
  bare ``PermissionError`` without reading ``winerror`` / ``errno``, and the delays, the four attempts and the
  ``0.025 / 0.05 / 0.2`` / 275 ms figures the README quotes equal ``_REPLACE_RETRY_DELAYS_S``.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
_PKG = _REPO_ROOT / "oss" / "win32_atomic_io"
_README = _PKG / "README.md"
_SOURCE = _PKG / "src" / "win32_atomic_io" / "_atomic.py"

# `_atomic.py:51`, `:173`, `:160-162` - a colon, digits, an optional range, not preceded by a word char or a
# drive-style letter (so `10:30` times and `a:1` dicts in prose do not match; the README has neither).
_LINE_REF = re.compile(r"(?<![\w])(?:_atomic\.py)?:\d+(?:-\d+)?(?![\w])")


def _tree() -> ast.Module:
    return ast.parse(_SOURCE.read_text(encoding="utf-8"))


def _func(tree: ast.Module, name: str) -> ast.FunctionDef:
    found = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name]
    assert len(found) == 1, f"expected one module-level {name}, found {len(found)}"
    return found[0]


def _is_log_warning(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "warning"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "_log"
    )


def _calls(node: ast.AST) -> list[ast.Call]:
    return [n for n in ast.walk(node) if isinstance(n, ast.Call)]


def _handler_types(handler: ast.ExceptHandler) -> list[str]:
    t = handler.type
    elts = t.elts if isinstance(t, ast.Tuple) else [t]
    return [e.id for e in elts if isinstance(e, ast.Name)]


def _readme() -> str:
    return _README.read_bytes().decode("utf-8")


def _line_refs(text: str) -> list[str]:
    return [m.group(0) for m in _LINE_REF.finditer(text)]


def test_the_readme_carries_no_file_line_cite_into_the_module():
    refs = _line_refs(_readme())
    assert refs == [], (
        f"the README cites source lines {refs}: a file:line cite in shipped prose goes stale on the next edit of "
        f"_atomic.py (S144-P-915 measured every one wrong). Name the branch by symbol instead."
    )


def test_the_line_ref_probe_matches_the_old_cites_and_not_prose():
    old = "(`_atomic.py:168`), malformed JSON (`:173`), valid (`:176`), `:160-162`, `_atomic.py:51` catches"
    assert _line_refs(old) == ["_atomic.py:168", ":173", ":176", ":160-162", "_atomic.py:51"]
    assert _line_refs("at 10:30 a:b, port 8888, `0.025 + 0.05`, ratio 3:1x, key: 12") == []


def test_three_of_the_degraded_reads_warn_and_the_oserror_branch_is_silent():
    fn = _func(_tree(), "read_json_dict")
    handlers = [h for n in ast.walk(fn) if isinstance(n, ast.Try) for h in n.handlers]
    by_type = {tuple(_handler_types(h)): h for h in handlers}
    assert set(by_type) == {("OSError",), ("UnicodeDecodeError",), ("ValueError", "RecursionError")}, sorted(by_type)

    assert not any(_is_log_warning(c) for c in _calls(by_type[("OSError",)])), (
        "the missing-file / directory / locked-file branch logs, but the README says it is silent"
    )
    assert not _calls(by_type[("OSError",)]), "the silent OSError branch now calls something; re-read the README"
    for key in (("UnicodeDecodeError",), ("ValueError", "RecursionError")):
        warns = [c for c in _calls(by_type[key]) if _is_log_warning(c)]
        assert len(warns) == 1, f"{key} branch should log exactly one warning, found {len(warns)}"

    handler_nodes = {id(n) for h in handlers for n in ast.walk(h)}
    outside = [c for c in _calls(fn) if _is_log_warning(c) and id(c) not in handler_nodes]
    assert len(outside) == 1, "exactly one warning (the not-a-dict one) sits outside the except handlers"
    total = [c for c in _calls(fn) if _is_log_warning(c)]
    assert len(total) == 3, f"README says three of the five degraded inputs warn; the code has {len(total)} sites"


def test_the_retry_catches_a_bare_permission_error_and_reads_no_winerror_or_errno():
    fn = _func(_tree(), "_replace_with_retry")
    handlers = [h for n in ast.walk(fn) if isinstance(n, ast.Try) for h in n.handlers]
    assert [_handler_types(h) for h in handlers] == [["PermissionError"]]
    names = {n.attr for h in handlers for n in ast.walk(h) if isinstance(n, ast.Attribute)}
    assert not names & {"winerror", "errno"}, "the catch now inspects winerror / errno; the README says it does not"


def _delays() -> tuple[float, ...]:
    for node in _tree().body:
        if isinstance(node, ast.Assign) and [t.id for t in node.targets if isinstance(t, ast.Name)] == [
            "_REPLACE_RETRY_DELAYS_S"
        ]:
            value = ast.literal_eval(node.value)
            assert isinstance(value, tuple)
            return value
    raise AssertionError("_REPLACE_RETRY_DELAYS_S not found")


def test_the_retry_figures_the_readme_quotes_equal_the_constant():
    delays = _delays()
    text = " ".join(_readme().split())
    spelled = " / ".join(f"{d:g}" for d in delays)
    assert spelled in text, f"the README does not quote the delays as {spelled!r}"
    plus = " + ".join(f"{d:g}" for d in delays)
    assert plus in text, f"the README does not quote the sum as {plus!r}"
    total_ms = round(sum(delays) * 1000)
    assert f"{total_ms} ms" in text, f"the README does not quote {total_ms} ms"
    assert len(delays) + 1 == 4, "the README says four attempts"
    assert "four attempts" in text, "the README no longer states the attempt count"
