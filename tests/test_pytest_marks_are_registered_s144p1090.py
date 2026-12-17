r"""Every ``pytest.mark.<name>`` in the tree names a registered marker (S144-P-1090).

``pytest.ini`` sets neither ``--strict-markers`` nor ``strict_markers`` / ``strict``, so a misspelled marker is
not an error: pytest builds a mark nobody reads, prints a ``PytestUnknownMarkWarning`` into the warnings summary,
and the run exits 0. Measured 2026-12-13 on pytest 9.2.0 in a scratch tree with an empty ``[pytest]`` ini:
``@pytest.mark.usefixture("guard")`` over a test whose ``guard`` fixture raises, ``@pytest.mark.filterwarning("error")``
over a test that warns, and ``@pytest.mark.timout(1)`` all PASSED (``4 passed, 5 warnings``, exit 0) - the
isolation fixture never ran, the warning never became an error and no timeout applied. A typo in the three
markers that change HOW a test runs (``usefixtures``, ``filterwarnings``, ``timeout``) is invisible; a typo in
``skipif`` is invisible whenever the condition is false on the box that ran it.

The rule, read straight off the AST of every tracked ``.py`` (``tests/_repo_walk``) outside the vendored fleet kit
(``ops/fleet_kit/`` is MAIN's, byte-pinned, never edited here): every attribute ``<P>.mark.<name>``, where ``<P>`` is
a name the module binds with ``import pytest [as P]``, and every ``<M>.<name>`` where ``<M>`` is bound by
``from pytest import mark [as M]``, has ``<name>`` in ``_KNOWN``. ``_KNOWN`` is pytest's own built-in markers plus
the markers of the three plugins ``.github/ci/requirements-ci.txt`` pins (pytest-timeout, pytest-asyncio,
pytest-xdist); ``test_known_markers_are_registered_and_pinned`` proves each one is registered in THIS run and each
plugin is pinned, so the allowlist cannot name a marker that does not exist. Not read: marker text inside a string
(the inner suites some tests hand to ``pytester`` or ``ruff``), ``getattr(pytest.mark, name)`` and a re-bound alias
such as ``m = pytest.mark``.

Measured 2026-12-13: 5594 modules walked, 7782 marker attributes, every name in ``_KNOWN`` (parametrize 7269,
skipif 417, usefixtures 58, timeout 30, xfail 6, filterwarnings 2). ``_BASELINE`` is EMPTY and stays empty;
``test_scanner_is_live`` proves each shape is reported and each legal spelling is quiet, so an empty tree result is
a claim about the tree and not about the pattern. A new custom marker is registered in ``pytest.ini`` ``markers``
and added to ``_KNOWN`` in the same commit. (Should the ini ever set ``strict_markers = true`` this guard becomes
belt and braces; it stays, because it also covers trees run by naming them, outside any ini.)
"""
from __future__ import annotations

import ast

from tests._census_doc_counts import beyond_kept, local_counts, running_counts, stale_counts
from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

# pytest built-ins.
_BUILTIN = frozenset({"parametrize", "skip", "skipif", "xfail", "usefixtures", "filterwarnings"})
# plugin marker -> the distribution .github/ci/requirements-ci.txt pins for it.
_PLUGIN = {"timeout": "pytest-timeout", "asyncio": "pytest-asyncio", "xdist_group": "pytest-xdist"}
_KNOWN = _BUILTIN | frozenset(_PLUGIN)

# file -> ((line, name), ...). Empty: every marker in the tree is registered.
_BASELINE: dict[str, tuple[tuple[int, str], ...]] = {}

_VENDORED_PREFIX = "ops/fleet_kit/"


def _pytest_aliases(tree: ast.AST) -> tuple[set[str], set[str]]:
    """(names bound to the pytest module, names bound to pytest.mark) by this module's imports."""
    modules: set[str] = set()
    marks: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(a.asname or a.name for a in node.names if a.name == "pytest")
        elif isinstance(node, ast.ImportFrom) and node.module == "pytest" and node.level == 0:
            marks.update(a.asname or a.name for a in node.names if a.name == "mark")
    return modules, marks


def _marker_attrs(tree: ast.AST) -> list[ast.Attribute]:
    """Every ``<pytest>.mark.<name>`` / ``<mark>.<name>`` attribute node in the module."""
    modules, marks = _pytest_aliases(tree)
    out: list[ast.Attribute] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute):
            continue
        owner = node.value
        via_module = (isinstance(owner, ast.Attribute) and owner.attr == "mark"
                      and isinstance(owner.value, ast.Name) and owner.value.id in modules)
        if via_module or (isinstance(owner, ast.Name) and owner.id in marks):
            out.append(node)
    return out


def scan_source(src: str) -> list[tuple[int, str]]:
    """(line, name) for every marker attribute whose name is not in ``_KNOWN``."""
    return sorted({(node.lineno, node.attr) for node in _marker_attrs(ast.parse(src)) if node.attr not in _KNOWN})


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
        if "mark" not in src:
            continue
        markers += len(_marker_attrs(ast.parse(src)))
        hits = scan_source(src)
        if hits:
            out[rel] = tuple(hits)
    return out, scanned, markers


def test_every_marker_is_registered():
    out, scanned, markers = _tree_hits()
    assert scanned > 2000, f"walker reached only {scanned} modules - an empty walk reads as clean"
    assert markers > 1000, f"only {markers} marker attributes found - the scanner or the walk went blind"
    assert out == _BASELINE


def test_known_markers_are_registered_and_pinned(pytestconfig):
    registered = {line.split(":", 1)[0].split("(", 1)[0].strip() for line in pytestconfig.getini("markers")}
    missing = sorted(_KNOWN - registered)
    assert not missing, f"not registered in this run: {missing}"
    pins = (REPO_ROOT / ".github" / "ci" / "requirements-ci.txt").read_text(encoding="utf-8").splitlines()
    for marker, dist in _PLUGIN.items():
        assert any(line.startswith(f"{dist}==") for line in pins), f"{marker}: {dist} is not pinned for CI"


def test_scanner_is_live():
    flagged = {
        "usefixtures typo": "import pytest\n\n@pytest.mark.usefixture('g')\ndef test_t():\n    pass\n",
        "filterwarnings typo": "import pytest\n\n@pytest.mark.filterwarning('error')\ndef test_t():\n    pass\n",
        "timeout typo": "import pytest\n\n@pytest.mark.timout(5)\ndef test_t():\n    pass\n",
        "skipif typo": "import pytest\n\n@pytest.mark.skip_if(True, reason='r')\ndef test_t():\n    pass\n",
        "custom marker": "import pytest\n\n@pytest.mark.slow\ndef test_t():\n    pass\n",
        "pytestmark": "import pytest\n\npytestmark = pytest.mark.parametrise('a', [1])\n",
        "pytestmark list": "import pytest\n\npytestmark = [pytest.mark.timeout(5), pytest.mark.usefixture('g')]\n",
        "param marks": "import pytest\n\nCASES = [pytest.param(1, marks=pytest.mark.skipf)]\n",
        "add_marker": "import pytest\n\ndef test_t(request):\n    request.node.add_marker(pytest.mark.flaky)\n",
        "aliased module": "import pytest as pt\n\n@pt.mark.xfails(strict=True)\ndef test_t():\n    pass\n",
        "from pytest import mark": "from pytest import mark\n\n@mark.paramtrize('a', [1])\ndef test_t(a):\n    pass\n",
        "aliased mark": "from pytest import mark as m\n\n@m.usefixture('g')\ndef test_t():\n    pass\n",
        "local import": "def f():\n    import pytest\n    return pytest.mark.slow\n",
    }
    for label, src in flagged.items():
        assert scan_source(src), label
    quiet = {
        "every known marker": "import pytest\n\n" + "".join(
            f"@pytest.mark.{name}\n" for name in sorted(_KNOWN)) + "def test_t():\n    pass\n",
        "parametrize with_args": "import pytest\n\nX = pytest.mark.parametrize.with_args('a', [1])\n",
        "marker text in a string": "import pytest\n\nSUITE = '''\n@pytest.mark.slow\ndef test_x():\n    pass\n'''\n",
        "no pytest import": "mark = load()\nx = mark.get('game_id')\ny = obj.mark.name\n",
        "pytest.mark itself": "import pytest\n\nM = pytest.mark\n",
        "relative mark import": "from .pytest import mark\n\nx = mark.slow\n",
        "imperative skip": "import pytest\n\ndef test_t():\n    pytest.skip('r')\n",
    }
    for label, src in quiet.items():
        assert scan_source(src) == [], label


def test_the_docstring_restates_no_count_of_the_baseline() -> None:
    """S144-Q-194 slice 14 (S144-P-1120): the docstring names ``_BASELINE`` and restates no count of it.

    The count it keeps is dated: the 2026-12-13 measurement's "5594 modules" walked.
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
    local = beyond_kept(local_counts(doc, nouns, qualifiers), ("5594 modules",))
    assert not local, f"the docstring restates a count of findings, hits, modules or rows: {local}"
