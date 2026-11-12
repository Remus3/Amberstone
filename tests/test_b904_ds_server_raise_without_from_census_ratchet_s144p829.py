"""S144-P-829 - ruff B904 (raise inside ``except`` without ``from``) in the Daemon Slayer server is pinned as an exact census.

``tests/test_exception_chain_ratchet_s144p153.py`` holds B904 at zero in production code but names
``agents/daemon_slayer/`` out of scope (lane ds owns the DS server), and ``ruff.toml`` ignores B904 ("existing RC
style"), so the 61 sites that remain were watched by no test. Measured 2026-11-12 with
``ruff --isolated --select B904 --target-version py39`` over every tracked ``.py`` that is not test code and not the
vendored ``ops/fleet_kit`` or the agent3 suite: 61 findings, all in ``agents/daemon_slayer/server.py``.

Every site is one shape: a ``raise`` of a freshly built ``_ApiError`` (the 400-class request-validation errors, 3
sites) or of ``_engine_reject(status, exc)`` (the engine-rejection mapper, 58 sites) inside an ``except`` handler that
catches ``KeyError`` (29), ``ValueError`` (29) or a small tuple of numeric-parse errors (3). ``_engine_reject`` logs the
caught exception once, scrubbed and clipped, and returns the fixed-line ``_ApiError`` that goes to the client, so the
original exception is already in the log and in the implicit ``__context__``; ``from exc`` would only set
``__cause__`` (traceback wording).

The sites are counted, not rewritten, on purpose: the file is the DS route layer (lane ds), an edit there needs a DS
``:8860`` restart to take effect, and the rewrite changes no response. A NEW finding is a new unchained raise in an
``except``: either chain it (``raise X(...) from exc``), or move the row here on purpose.

- The census is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the test.
- ``test_every_site_is_an_unchained_raise_in_an_except_handler`` re-reads each finding's span against the parsed
  source and pins the raised callee and the caught type, so a site cannot change shape under a count that stays level.

Test code is not pinned. The run uses NO config (``--isolated``) so the ``ruff.toml`` ignore cannot hide a finding.
"""
from __future__ import annotations

import ast
import importlib.util
import json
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

_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {"agents/daemon_slayer/server.py": 61}
_SERVER = "agents/daemon_slayer/server.py"

_BY_RAISED = {"_engine_reject": 58, "_ApiError": 3}
_BY_CAUGHT = {
    "KeyError": 29,
    "ValueError": 29,
    "(TypeError, ValueError, OverflowError)": 1,
    "(TypeError, ValueError)": 1,
    "OverflowError": 1,
}


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39", "--no-fix",
         "--no-cache", "--output-format", "json", "--select", "B904", *args],
        cwd=REPO_ROOT, capture_output=True, text=True, timeout=300, input=stdin, check=False, **kwargs,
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


def _prod_findings() -> list[tuple[str, int, int]]:
    """(file, 1-based row, 0-based column) of the start of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"], d["location"]["column"] - 1))
    return sorted(out)


def _unchained_raises(source: str) -> dict[tuple[int, int], tuple[str, str]]:
    """(row, col) -> (raised callee, caught type) of every ``raise X`` with no cause inside an except handler.

    The nearest enclosing handler counts; a function, lambda or class boundary ends the search, as ruff does.
    """
    tree = ast.parse(source)
    parent = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    out = {}
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Raise) and node.exc is not None and node.cause is None):
            continue
        up = node
        handler = None
        while up in parent:
            up = parent[up]
            if isinstance(up, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
                break
            if isinstance(up, ast.ExceptHandler):
                handler = up
                break
        if handler is None:
            continue
        exc = node.exc
        raised = ast.unparse(exc.func if isinstance(exc, ast.Call) else exc)
        out[(node.lineno, node.col_offset)] = (raised, ast.unparse(handler.type) if handler.type else "bare")
    return out


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, *_ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production B904 census moved: a new finding is a new unchained raise inside an except (chain it with "
        f"'from exc', or add a row here on purpose); a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals_and_splits():
    """The pinned totals, so a row edited by hand cannot quietly trade one split for another."""
    assert sum(_CENSUS.values()) == 61
    assert list(_CENSUS) == [_SERVER]
    assert sum(_BY_RAISED.values()) == sum(_BY_CAUGHT.values()) == 61
    assert not [rel for rel in _CENSUS if rel.startswith("ops/fleet_kit/")], "the vendored kit carries a row"


def test_every_site_is_an_unchained_raise_in_an_except_handler():
    """Each finding is the start of a ``raise`` with no cause under an except handler, with the pinned shapes."""
    found = _prod_findings()
    assert len(found) == 61
    source = (REPO_ROOT / _SERVER).read_text(encoding="utf-8")
    shapes = _unchained_raises(source)
    assert len(shapes) == 61, "the parsed source and the ruff census disagree on the site count"
    assert {(row, col) for _rel, row, col in found} == set(shapes)
    assert dict(Counter(raised for raised, _caught in shapes.values())) == _BY_RAISED
    assert dict(Counter(caught for _raised, caught in shapes.values())) == _BY_CAUGHT


def test_probe_flags_an_unchained_raise_but_not_the_near_misses():
    """Positive control: the rule sees ``raise`` in an except without ``from``, not a chained, bare or outer raise."""
    src = (
        "def f():\n"
        "    try:\n"
        "        pass\n"
        "    except KeyError:\n"
        "        raise RuntimeError('a')\n"  # row 5: flagged
        "    except ValueError as exc:\n"
        "        raise RuntimeError('b') from exc\n"  # chained: not flagged
        "    except OSError:\n"
        "        raise\n"  # bare re-raise: not flagged
        "    raise RuntimeError('c')\n"  # outside any handler: not flagged
    )
    found = _ruff(["--stdin-filename", "probe.py", "-"], stdin=src)
    assert [(d["code"], d["location"]["row"]) for d in found] == [("B904", 5)]
    assert _unchained_raises(src) == {(5, 8): ("RuntimeError", "KeyError")}
