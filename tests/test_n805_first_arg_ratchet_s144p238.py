"""RM-1741 - ruff N805 (a method whose first parameter is not ``self``) is held at zero tree-wide.

N805 is not selected by ruff.toml. Measured 2026-11-06 with ``ruff check --isolated --line-length 120`` (target
py39) over the tracked Python: 7 findings in 4 test modules, every one a method of a small stub class defined inside
a test function that named its instance ``self_inner``, ``probe_self`` or ``_self`` so as not to shadow the test's
own ``self`` / a closure name. None of the 7 method bodies reads the outer name, so each now takes ``self``; the
``ast.dump`` of every touched module differs only in those parameter and body names.

The run uses NO config (``--isolated``) so a per-file-ignore cannot hide a finding. ``_BASELINE`` holds no row and
only shrinks.
"""
from __future__ import annotations

import collections
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests._census_doc_counts import beyond_kept, local_counts, running_counts, stale_counts
from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("ruff") is None,
    reason="ruff is not importable by this interpreter",
)

_RULES = ("N805",)
# The baseline only shrinks: a new finding fails, and an entry that stops offending fails test_baseline_is_exact.
_BASELINE: set[str] = set()


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39",
         "--line-length", "120", "--no-fix", "--no-cache", "--output-format", "json",
         "--select", ",".join(_RULES), *args],
        cwd=REPO_ROOT, capture_output=True, text=True, timeout=300, input=stdin, check=False, **kwargs,
    )
    # ruff exits 1 when it reports anything; 2 is a real failure.
    assert proc.returncode in (0, 1), proc.stderr[-400:]
    return json.loads(proc.stdout)


@pytest.fixture(scope="module")
def tree_counts() -> dict[str, int]:
    tracked = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    assert len(tracked) > 100, "the tracked-file walk returned almost nothing"
    counts: collections.Counter = collections.Counter()
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in tracked:
            counts[rel] += 1
    return dict(counts)


def test_no_new_n805_finding(tree_counts):
    new = {rel: n for rel, n in tree_counts.items() if rel not in _BASELINE}
    assert not new, f"ruff {_RULES} findings, file: count: {new}"


def test_baseline_is_exact(tree_counts):
    """Every baseline entry still offends; one that no longer does must be dropped (the set only shrinks)."""
    assert not _BASELINE - set(tree_counts), sorted(_BASELINE - set(tree_counts))


def test_probe_is_live():
    """N805 reports a method whose first parameter is not ``self`` and stays quiet on the conventional spelling."""
    bad = "class A:\n    def m(inst):\n        return inst\n"
    good = "class A:\n    def m(self):\n        return self\n"
    found = _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=bad)
    assert {d["code"] for d in found} == set(_RULES), found
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=good) == []


# The rule code is a qualifier too, so a count of its findings is read.
_DOC_QUALIFIERS = ("production", "test", "N805")


def test_the_docstring_restates_no_count_of_the_baseline() -> None:
    """S144-Q-194 slice 8: the docstring names ``_BASELINE`` and restates no count of it.

    The counts it keeps are dated: the 2026-11-06 measurement's "7 findings" in "4 test modules", all fixed by
    RM-1741. The rule code is read as a qualifier, so "7 N805 findings" fails.
    Read through the shared detector, and through ``local_counts`` for the ratchet's own nouns (findings, hits,
    modules, rows), so any other count fails.
    """
    doc = __doc__ or ""
    assert "``_BASELINE``" in doc, "the docstring must point at the dict that holds the baseline"
    stale = beyond_kept(stale_counts(doc, qualifiers=_DOC_QUALIFIERS), ())
    assert not stale, f"the docstring restates a count (drop it, name the dict): {stale}"
    running = running_counts(doc)
    assert not running, f"the docstring carries a running count parenthetical (drop it, name the dict): {running}"
    local = beyond_kept(
        local_counts(doc, ("findings?", "hits?", "modules?", "rows?"), _DOC_QUALIFIERS),
        ("7 findings", "4 test modules"),
    )
    assert not local, f"the docstring restates a count of findings, hits, modules or rows: {local}"
