r"""Every ``pytest.mark.xfail`` in the tree is ``strict=True`` (S144-P-1087).

A non-strict xfail cannot fail in either direction: while the bug it names is live the test reads ``xfailed``, and
once the behaviour changes it reads ``XPASS`` - still exit 0. Measured 2026-12-13 on pytest 9.2.0 in a scratch
tree with an empty ``[pytest]`` ini: ``@pytest.mark.xfail(reason="r")`` and a bare ``@pytest.mark.xfail`` over a
passing body report ``2 xpassed`` with exit 0, while ``@pytest.mark.xfail(strict=True, reason="r")`` over the same
body reports ``1 failed`` with exit 1. This repo's ``pytest.ini`` does not set ``xfail_strict``, so pytest's default
(non-strict) applies to every marker that does not say otherwise. (Should the ini ever set ``xfail_strict = true``
this guard becomes belt and braces; it stays, because it still names the explicit spelling.)

The repo has already paid for this once: RM-500 (BACKLOG, LEDGER 1496) measured two full suite runs on one tree
that read ``3 xfailed, 1 xpassed`` and then ``2 xfailed, 2 xpassed``, and named "``strict=True`` as the default
outcome" because a non-strict xfail is "the one place a silent behaviour change can hide". Every marker in the tree
was strict when this guard landed; nothing pinned that, so the next filed known-divergence could quietly be the
non-strict spelling.

The rule, read straight off the AST of every tracked ``.py`` (``tests/_repo_walk``) outside the vendored fleet kit
(``ops/fleet_kit/`` is MAIN's, byte-pinned, never edited here): every ``<x>.mark.xfail`` or ``mark.xfail``
attribute - a decorator, a ``pytestmark`` entry, a ``pytest.param(..., marks=...)`` mark, an ``add_marker`` argument
- is CALLED with a keyword ``strict=True`` (the literal ``True``). A bare uncalled marker, ``strict=False``, a
non-literal ``strict=<expr>`` and a ``**kwargs`` call are all reported. The imperative ``pytest.xfail("why")`` is a
different thing (it raises at once, so it can never XPASS) and is not in scope. Marker text inside a string - for
example the inner suites ``tests/test_ci_fail_fast_names_rm2037.py`` hands to ``pytester`` - is not an AST attribute,
so it is not read.

Measured 2026-12-13: 23 tracked modules mention ``xfail``, 6 markers in the AST, all ``strict=True``. ``_BASELINE``
is EMPTY and stays empty; ``test_scanner_is_live`` proves each shape is reported and each legal spelling is quiet,
so an empty tree result is a claim about the tree and not about the pattern.
"""
from __future__ import annotations

import ast

from tests._census_doc_counts import beyond_kept, local_counts, running_counts, stale_counts
from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

# file -> ((line, reason), ...). Empty: every xfail marker in the tree is strict.
_BASELINE: dict[str, tuple[tuple[int, str], ...]] = {}

_VENDORED_PREFIX = "ops/fleet_kit/"


def _is_xfail_mark(node: ast.AST) -> bool:
    """``<anything>.mark.xfail`` or ``mark.xfail`` (``from pytest import mark``)."""
    if not (isinstance(node, ast.Attribute) and node.attr == "xfail"):
        return False
    owner = node.value
    return (isinstance(owner, ast.Attribute) and owner.attr == "mark") or (
        isinstance(owner, ast.Name) and owner.id == "mark")


def _call_reason(call: ast.Call) -> str | None:
    """None when the call is strict=True by literal, else why it is not."""
    for kw in call.keywords:
        if kw.arg is None:
            return "**kwargs - strictness unknowable"
        if kw.arg == "strict":
            if isinstance(kw.value, ast.Constant) and kw.value.value is True:
                return None
            return f"strict={ast.unparse(kw.value)}"
    return "no strict=True"


def scan_source(src: str) -> list[tuple[int, str]]:
    """(line, reason) for every xfail marker that is not called with ``strict=True``."""
    tree = ast.parse(src)
    called: set[int] = set()
    hits: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _is_xfail_mark(node.func):
            called.add(id(node.func))
            reason = _call_reason(node)
            if reason is not None:
                hits.append((node.lineno, reason))
    hits.extend((node.lineno, "uncalled marker - non-strict by default")
                for node in ast.walk(tree) if _is_xfail_mark(node) and id(node) not in called)
    return sorted(set(hits))


def _tree_hits() -> tuple[dict[str, tuple[tuple[int, str], ...]], int, int]:
    out: dict[str, tuple[tuple[int, str], ...]] = {}
    scanned = 0
    markers = 0
    for path in repo_files(REPO_ROOT, ("*.py",)):
        rel = relative_posix(path)
        if rel.startswith(_VENDORED_PREFIX):
            continue
        scanned += 1
        src = path.read_text(encoding="utf-8")
        if "xfail" not in src:
            continue
        markers += sum(1 for node in ast.walk(ast.parse(src)) if _is_xfail_mark(node))
        hits = scan_source(src)
        if hits:
            out[rel] = tuple(hits)
    return out, scanned, markers


def test_every_xfail_marker_is_strict():
    out, scanned, markers = _tree_hits()
    assert scanned > 2000, f"walker reached only {scanned} modules - an empty walk reads as clean"
    assert markers >= 1, "no xfail marker found at all - the scanner or the walk went blind"
    assert out == _BASELINE


def test_scanner_is_live():
    flagged = {
        "reason only": "@pytest.mark.xfail(reason='r')\ndef test_t():\n    pass\n",
        "bare decorator": "@pytest.mark.xfail\ndef test_t():\n    pass\n",
        "strict False": "@pytest.mark.xfail(strict=False, reason='r')\ndef test_t():\n    pass\n",
        "strict expr": "@pytest.mark.xfail(strict=FLAG, reason='r')\ndef test_t():\n    pass\n",
        "strict 1": "@pytest.mark.xfail(strict=1)\ndef test_t():\n    pass\n",
        "kwargs": "@pytest.mark.xfail(**opts)\ndef test_t():\n    pass\n",
        "condition only": "@pytest.mark.xfail(sys.platform == 'win32', reason='r')\ndef test_t():\n    pass\n",
        "param marks": "CASES = [pytest.param(1, marks=pytest.mark.xfail(reason='r'))]\n",
        "param bare marks": "CASES = [pytest.param(1, marks=[pytest.mark.xfail])]\n",
        "pytestmark": "pytestmark = pytest.mark.xfail(reason='r')\n",
        "from pytest import mark": "@mark.xfail(reason='r')\ndef test_t():\n    pass\n",
        "add_marker": "def test_t(request):\n    request.node.add_marker(pytest.mark.xfail(reason='r'))\n",
        "aliased module": "@pt.mark.xfail(raises=ValueError)\ndef test_t():\n    pass\n",
    }
    for label, src in flagged.items():
        assert scan_source(src), label
    quiet = {
        "strict True": "@pytest.mark.xfail(strict=True, reason='r')\ndef test_t():\n    pass\n",
        "strict with condition": "@pytest.mark.xfail(cond, reason='r', strict=True)\ndef test_t():\n    pass\n",
        "param strict": "CASES = [pytest.param(1, marks=pytest.mark.xfail(strict=True, reason='r'))]\n",
        "imperative xfail": "def test_t():\n    pytest.xfail('known')\n",
        "marker text in a string": "SUITE = '''\n@pytest.mark.xfail(reason='x')\ndef test_x():\n    pass\n'''\n",
        "other marker": "@pytest.mark.skip(reason='r')\ndef test_t():\n    pass\n",
        "unrelated xfail attr": "x = report.xfail\n",
    }
    for label, src in quiet.items():
        assert scan_source(src) == [], label


def test_the_docstring_restates_no_count_of_the_baseline() -> None:
    """S144-Q-194 slice 14 (S144-P-1120): the docstring names ``_BASELINE`` and restates no count of it.

    Read through the shared detector, and through ``local_counts`` for the ratchet's own nouns
    (findings, hits, modules, rows), so any other count fails.
    """
    doc = __doc__ or ""
    qualifiers = ("production", "test")
    assert "``_BASELINE``" in doc, "the docstring must point at the dict that holds the baseline"
    stale = beyond_kept(stale_counts(doc, qualifiers=qualifiers), ())
    assert not stale, f"the docstring restates a count (drop it, name the dict): {stale}"
    running = running_counts(doc)
    assert not running, f"the docstring carries a running count parenthetical (drop it, name the dict): {running}"
    nouns = ("findings?", "hits?", "modules?", "rows?")
    local = beyond_kept(local_counts(doc, nouns, qualifiers), ())
    assert not local, f"the docstring restates a count of findings, hits, modules or rows: {local}"
