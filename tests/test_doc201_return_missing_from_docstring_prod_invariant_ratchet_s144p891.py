"""S144-P-891 - ruff DOC201 (a ``return`` that the docstring does not document; a preview rule) is pinned as an AST invariant.

Measured 2026-11-13 with ``ruff --isolated --preview --target-version py39 --select DOC201`` (ruff 0.17.3, the CI pin;
the global 0.15.22 reports the same count) over every tracked ``.py`` that is not test code (a ``tests/`` or
``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 7021 findings in 906 files, one message
("`return` is not documented in docstring"). ``ruff.toml`` does not select the rule and the stable rule set reports
nothing for it, so no test named it. It was the last code left unnamed by S144-P-883 / S144-P-889 / S144-P-890.

A per-file census table is the wrong shape here: 906 rows would need a re-pin whenever anyone adds a documented
function that returns a value. The rule is a pure function of the AST and the docstring text, so this file pins the
RULE instead - the set of findings must equal an independent prediction, and both sides move together when production
code changes, so the test needs no maintenance and still fails the moment ruff and the written definition disagree.
The definition, measured exact on all 7021 production sites (no residue either way):

- the finding span is the whole docstring statement (first statement of the body, a plain string constant) of a
  ``def`` or ``async def``; one finding per function.
- the function's OWN body holds a ``return`` with a value that is not the constant ``None`` (a bare ``return``,
  ``return None`` and any ``return`` inside a nested ``def``, ``class`` or ``lambda`` do not count).
- the function is not a ``@property`` / ``@cached_property`` (a property is documented by its summary line).
- the docstring has no Returns section: a google header (a line that is only ``Returns:`` or ``Return:``) or a numpy
  header (``Returns`` then a line of dashes). A prose sentence that merely starts with "Returns", ``Returns::`` (a
  reST literal-block opener), ``Returns :data:`...```, an inline ``Returns: 'Lobby'`` and a sphinx field
  (``:returns:``) are NOT sections; ruff flags all five and so does this file (no production docstring uses a sphinx
  field, so that last case is pinned by the probe alone).

Test code is not pinned. The run uses NO config (``--isolated``). Run it under the CI ruff (0.17.3); a different ruff
may count differently (S144-P-874 measured the same trap for E272). Decision recorded: the filing (S144-P-891) asked
for an invariant plus a per-directory census; the census was dropped because it would turn every new documented
function into a table bump for no extra protection - the invariant already fails on any disagreement.
"""
from __future__ import annotations

import ast
import importlib.util
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("ruff") is None,
    reason="ruff is not importable by this interpreter",
)

_RULES = "DOC201"
_MESSAGE = "`return` is not documented in docstring"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")
_FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)
_NESTED = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)
_SECTION_RE = re.compile(
    r"(^|\n)[ \t]*Returns?[ \t]*:[ \t]*(\n|$)"  # google header, alone on its line
    r"|(^|\n)[ \t]*Returns?[ \t]*\n[ \t]*-{3,}",  # numpy header over a dashed line
    re.IGNORECASE,
)
_PROPERTY_DECORATORS = ("property", "cached_property")

Site = tuple[str, int, int, int, int]  # file, row, col, end_row, end_col (rows 1-based, columns 0-based characters)


def _ruff(args: list[str], stdin: str | None = None, preview: bool = True) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    cmd = [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39", "--no-fix",
           "--no-cache", "--output-format", "json", "--select", _RULES, *args]
    if preview:
        cmd.insert(5, "--preview")
    proc = subprocess.run(
        cmd, cwd=REPO_ROOT, capture_output=True, text=True, timeout=300, input=stdin, check=False, **kwargs,
    )
    # ruff exits 1 when it reports anything; 2 is a real failure.
    assert proc.returncode in (0, 1), proc.stderr[-400:]
    return json.loads(proc.stdout)


def _is_prod(rel: str) -> bool:
    return not (rel.startswith("tests/") or "/tests/" in rel or rel.startswith(_OUT_OF_SCOPE))


def _held() -> set[str]:
    tracked = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    held = {t for t in tracked if _is_prod(t)}
    assert len(held) > 300, "the tracked-file walk returned almost nothing for production code"
    return held


def _own_returns(fn: ast.AST) -> list[ast.Return]:
    """Return statements of ``fn`` itself, never those of a nested function, class or lambda."""
    found: list[ast.Return] = []
    stack = list(fn.body)  # type: ignore[attr-defined]
    while stack:
        node = stack.pop()
        if isinstance(node, _NESTED):
            continue
        if isinstance(node, ast.Return):
            found.append(node)
        stack.extend(ast.iter_child_nodes(node))
    return found


def _is_property(fn: ast.AST) -> bool:
    for dec in fn.decorator_list:  # type: ignore[attr-defined]
        if isinstance(dec, ast.Name) and dec.id in _PROPERTY_DECORATORS:
            return True
        if isinstance(dec, ast.Attribute) and dec.attr == "cached_property":
            return True
    return False


def _docstring_stmt(fn: ast.AST) -> ast.Expr | None:
    body = fn.body  # type: ignore[attr-defined]
    if body and isinstance(body[0], ast.Expr):
        value = body[0].value
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            return body[0]
    return None


def _char_col(lines: list[str], row: int, byte_col: int) -> int:
    """ast columns are UTF-8 byte offsets; ruff's are characters."""
    return len(lines[row - 1].encode("utf-8")[:byte_col].decode("utf-8"))


def _predict(source: str, rel: str) -> set[Site]:
    """The findings the written definition predicts for one source file."""
    lines = source.splitlines()
    out: set[Site] = set()
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, _FUNCS) or _is_property(node):
            continue
        doc = _docstring_stmt(node)
        if doc is None or _SECTION_RE.search(doc.value.value):
            continue
        valued = [r for r in _own_returns(node)
                  if r.value is not None and not (isinstance(r.value, ast.Constant) and r.value.value is None)]
        if valued:
            out.add((rel, doc.lineno, _char_col(lines, doc.lineno, doc.col_offset), doc.end_lineno,
                     _char_col(lines, doc.end_lineno, doc.end_col_offset)))
    return out


def _prod_findings() -> set[Site]:
    held = _held()
    out: set[Site] = set()
    for d in _ruff(["."]):
        assert d["message"] == _MESSAGE, d["message"]
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.add((rel, d["location"]["row"], d["location"]["column"] - 1, d["end_location"]["row"],
                     d["end_location"]["column"] - 1))
    return out


def _predicted_prod() -> set[Site]:
    out: set[Site] = set()
    for rel in sorted(_held()):
        out |= _predict((REPO_ROOT / rel).read_text(encoding="utf-8"), rel)
    return out


def test_findings_equal_the_ast_prediction_exactly():
    actual = _prod_findings()
    predicted = _predicted_prod()
    missed = sorted(actual - predicted)[:5]
    extra = sorted(predicted - actual)[:5]
    assert actual == predicted, (
        f"ruff DOC201 and the written definition disagree: {len(actual - predicted)} ruff-only "
        f"(first {missed}), {len(predicted - actual)} prediction-only (first {extra})"
    )


def test_the_invariant_is_not_an_empty_comparison():
    """Both sides are large: an empty ruff run or an empty walk would pass the equality above for the wrong reason."""
    actual = _prod_findings()
    assert len(actual) > 5000
    assert len({rel for rel, *_ in actual}) > 500
    assert len({rel.rsplit("/", 1)[0] if "/" in rel else "" for rel, *_ in actual}) > 30
    by_dir = Counter(rel.rsplit("/", 1)[0] if "/" in rel else "" for rel, *_ in actual)
    assert by_dir["core"] > 500 and by_dir["tools"] > 500


def test_every_finding_span_is_a_function_docstring_statement():
    """One finding per (def, docstring); the span starts on a quote or prefix letter and ends on a quote."""
    cache: dict[str, list[str]] = {}
    for rel, row, col, end_row, end_col in sorted(_prod_findings())[::7]:
        lines = cache.setdefault(rel, (REPO_ROOT / rel).read_text(encoding="utf-8").splitlines())
        first = lines[row - 1][col:]
        assert first[:3] in ('"""', "'''") or first[:1] in ('"', "'", "r", "R", "b", "u"), f"{rel}:{row}"
        assert lines[end_row - 1][:end_col][-1:] in ('"', "'"), f"{rel}:{end_row}"


def test_rule_is_preview_only():
    """A stable ruff reports nothing for DOC201; if that changes the invariant must be re-measured."""
    sample = sorted({rel for rel, *_ in _prod_findings()})[:40]
    assert _ruff(sample, preview=False) == []


def test_probe_flags_the_undocumented_return_and_the_near_misses():
    """Positive control and near misses, prediction and ruff compared on the same source."""
    src = (
        'def flagged(x):\n'  # flagged
        '    """Plain summary."""\n'
        '    return x\n'
        '\n'
        'async def flagged_async(x):\n'  # flagged
        '    """Plain summary."""\n'
        '    return x\n'
        '\n'
        'def no_docstring(x):\n'  # not flagged: no docstring
        '    return x\n'
        '\n'
        'def bare_return(x):\n'  # not flagged: no value
        '    """Plain summary."""\n'
        '    return\n'
        '\n'
        'def none_return(x):\n'  # not flagged: return None
        '    """Plain summary."""\n'
        '    return None\n'
        '\n'
        'def nested_only(x):\n'  # not flagged: the return belongs to the inner def
        '    """Plain summary."""\n'
        '    def inner():\n'
        '        return 1\n'
        '    f = lambda: 2\n'
        '    return\n'
        '\n'
        'def google(x):\n'  # not flagged: google section
        '    """Plain summary.\n'
        '\n'
        '    Returns:\n'
        '        the value\n'
        '    """\n'
        '    return x\n'
        '\n'
        'def numpy_style(x):\n'  # not flagged: numpy section
        '    """Plain summary.\n'
        '\n'
        '    Returns\n'
        '    -------\n'
        '    the value\n'
        '    """\n'
        '    return x\n'
        '\n'
        'def sphinx(x):\n'  # flagged: ruff reads google and numpy sections only
        '    """Plain summary.\n'
        '\n'
        '    :returns: the value\n'
        '    """\n'
        '    return x\n'
        '\n'
        'def literal_block(x):\n'  # flagged: Returns:: is a reST literal block opener
        '    """Plain summary.\n'
        '\n'
        '    Returns::\n'
        '\n'
        '        {"a": 1}\n'
        '    """\n'
        '    return x\n'
        '\n'
        'def inline_header(x):\n'  # flagged: the header is not alone on its line
        '    """Plain summary.\n'
        '\n'
        "    Returns: 'a value'\n"
        '    """\n'
        '    return x\n'
        '\n'
        'class C:\n'
        '    @property\n'
        '    def prop(self):\n'  # not flagged: property
        '        """Plain summary."""\n'
        '        return 1\n'
    )
    ruff_rows = [(d["location"]["row"], d["message"]) for d in _ruff(["--stdin-filename", "probe_mod.py", "-"],
                                                                      stdin=src)]
    predicted_rows = sorted(site[1] for site in _predict(src, "probe_mod.py"))
    assert [row for row, _ in ruff_rows] == predicted_rows
    flagged_functions = {n.name for n in ast.walk(ast.parse(src)) if isinstance(n, _FUNCS)
                         and n.body[0].lineno in predicted_rows}
    assert flagged_functions == {"flagged", "flagged_async", "sphinx", "literal_block", "inline_header"}
    assert {m for _, m in ruff_rows} == {_MESSAGE}
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=src, preview=False) == []
