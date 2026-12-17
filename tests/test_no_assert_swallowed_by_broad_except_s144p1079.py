r"""No test body holds an ``assert`` that a broad ``except`` can swallow (S144-P-1079).

``AssertionError`` is an ``Exception``. A test that writes::

    try:
        assert thing_is_right()
    except Exception:
        pass

passes whether or not ``thing_is_right()`` holds: the failed assert is caught by the very handler meant for a
production error. The same holds for a bare ``except:``, ``except BaseException`` and ``except AssertionError``. It
is the assert-flavoured sibling of the raise-based-spy trap (a spy that signals by raising is vacuous under a
fail-soft call site).

The rule, read straight off the AST of every tracked test file (``tests/``, any ``*/tests/`` tree, ``tools/tests/``,
``oss/*/tests/``): a ``try`` statement whose OWN body (nested functions, lambdas and classes are not entered) holds an
``assert`` and which has a handler catching ``Exception`` / ``BaseException`` / ``AssertionError`` or nothing named,
where that handler neither re-raises, nor asserts, nor calls ``fail`` / ``skip`` / ``xfail`` / ``exit``. A handler
catching a NARROW type (``OSError``, ``KeyError``, ``json.JSONDecodeError``) cannot swallow an assert and is quiet.

Measured 2026-12-04 over every tracked test file: zero offenders. ``_BASELINE`` is EMPTY and stays empty;
``test_scanner_is_live`` proves each shape is reported and each legal spelling is quiet, so an empty tree result is
a claim about the tree and not about the pattern.
"""
from __future__ import annotations

import ast

from tests._census_doc_counts import beyond_kept, local_counts, running_counts, stale_counts
from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

_SWALLOWING = frozenset({"Exception", "BaseException", "AssertionError"})
_REPORTING_CALLS = ("fail", "skip", "xfail", "exit")

# file -> (function name, line of the try). Empty: the tree has no offender.
_BASELINE: dict[str, tuple[tuple[str, int], ...]] = {}


def _is_test_file(rel: str) -> bool:
    return rel.startswith("tests/") or "/tests/" in rel


def _catch_names(handler: ast.ExceptHandler) -> list[str] | None:
    """Dotted names a handler catches, or None for a bare ``except:``."""
    if handler.type is None:
        return None
    elts = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
    return [ast.unparse(e).rsplit(".", 1)[-1] for e in elts]


def _swallows(handler: ast.ExceptHandler) -> bool:
    names = _catch_names(handler)
    return names is None or any(n in _SWALLOWING for n in names)


def _reports(handler: ast.ExceptHandler) -> bool:
    """True when the handler body surfaces the failure instead of absorbing it."""
    for stmt in handler.body:
        for node in ast.walk(stmt):
            if isinstance(node, (ast.Raise, ast.Assert)):
                return True
            if isinstance(node, ast.Call):
                name = ast.unparse(node.func).rsplit(".", 1)[-1]
                if name in _REPORTING_CALLS:
                    return True
    return False


def _own_nodes(root_nodes: list[ast.stmt], types: tuple[type, ...]) -> list[ast.AST]:
    """Nodes of ``types`` under ``root_nodes``; nested functions, lambdas and classes are not entered."""
    out: list[ast.AST] = []
    stack: list[ast.AST] = list(root_nodes)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            continue
        if isinstance(node, types):
            out.append(node)
        stack.extend(ast.iter_child_nodes(node))
    return out


def scan_source(src: str) -> list[tuple[str, int]]:
    """(enclosing function name, try line) for every try whose assert a broad handler swallows."""
    hits: list[tuple[str, int]] = []
    for fn in ast.walk(ast.parse(src)):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for node in _own_nodes(fn.body, (ast.Try,)):
            if not _own_nodes(node.body, (ast.Assert,)):
                continue
            if any(_swallows(h) and not _reports(h) for h in node.handlers):
                hits.append((fn.name, node.lineno))
    return sorted(set(hits))


def _tree_hits() -> tuple[dict[str, tuple[tuple[str, int], ...]], int]:
    out: dict[str, tuple[tuple[str, int], ...]] = {}
    scanned = 0
    for path in repo_files(REPO_ROOT, ("*.py",)):
        rel = relative_posix(path)
        if not _is_test_file(rel):
            continue
        scanned += 1
        hits = scan_source(path.read_text(encoding="utf-8"))
        if hits:
            out[rel] = tuple(hits)
    return out, scanned


def test_no_test_assert_is_swallowed_by_a_broad_except():
    out, scanned = _tree_hits()
    assert scanned > 500, f"walker reached only {scanned} test files - an empty walk reads as clean"
    assert out == _BASELINE


def test_scanner_is_live():
    flagged = {
        "except Exception pass": "def t():\n    try:\n        assert x\n    except Exception:\n        pass\n",
        "bare except": "def t():\n    try:\n        assert x\n    except:\n        pass\n",
        "BaseException": "def t():\n    try:\n        assert x\n    except BaseException:\n        log()\n",
        "AssertionError": "def t():\n    try:\n        assert x\n    except AssertionError:\n        pass\n",
        "tuple with Exception": "def t():\n    try:\n        assert x\n    except (OSError, Exception):\n        pass\n",
        "attribute spelling": "def t():\n    try:\n        assert x\n    except builtins.Exception:\n        pass\n",
        "assert nested in if": "def t():\n    try:\n        if a:\n            assert x\n    except Exception:\n        pass\n",
        "async": "async def t():\n    try:\n        assert x\n    except Exception:\n        pass\n",
        "second handler swallows": (
            "def t():\n    try:\n        assert x\n    except OSError:\n        raise\n"
            "    except Exception:\n        pass\n"),
        "in a method": "class C:\n    def t(self):\n        try:\n            assert x\n        except Exception:\n            pass\n",
    }
    for label, src in flagged.items():
        assert scan_source(src), label
    quiet = {
        "narrow handler": "def t():\n    try:\n        assert x\n    except OSError:\n        pass\n",
        "re-raise": "def t():\n    try:\n        assert x\n    except Exception:\n        raise\n",
        "raise from": "def t():\n    try:\n        assert x\n    except Exception as e:\n        raise RuntimeError('x') from e\n",
        "assert in handler": "def t():\n    try:\n        assert x\n    except Exception:\n        assert False\n",
        "pytest.fail": "def t():\n    try:\n        assert x\n    except Exception:\n        pytest.fail('no')\n",
        "self.fail": "def t():\n    try:\n        assert x\n    except Exception:\n        self.fail('no')\n",
        "pytest.skip": "def t():\n    try:\n        assert x\n    except Exception:\n        pytest.skip('no')\n",
        "no assert in try": "def t():\n    try:\n        run()\n    except Exception:\n        pass\n",
        "assert after the try": "def t():\n    try:\n        run()\n    except Exception:\n        pass\n    assert x\n",
        "assert only in handler": "def t():\n    try:\n        run()\n    except Exception:\n        assert y\n",
        "assert in nested def": (
            "def t():\n    try:\n        def g():\n            assert x\n        g\n    except Exception:\n        pass\n"),
        "assert in lambda-free finally": "def t():\n    try:\n        run()\n    finally:\n        assert x\n",
        "no handler": "def t():\n    try:\n        assert x\n    finally:\n        cleanup()\n",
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
