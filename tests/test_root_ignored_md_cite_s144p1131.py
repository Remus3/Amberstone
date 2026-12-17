"""S144-P-1131 - a production .py never sends the reader to a root-level ``NAME.md`` that git ignores at the repo root.

The S144-P-273 guard (tests/test_dangling_py_cite_ratchet_s144p273.py) reads ``<top dir>/<path>`` cites and leaves a
bare root-level ``NAME.md`` alone on purpose: most such names in production prose are runtime, operator-local or
sibling files (MEMORY.md, ESCALATION.md, QA_REPORT.md, status.md, charter.md) whose meaning comes from the code
around them. One class is unambiguous, though: a name that ``.gitignore`` ignores AT THE REPO ROOT. Such a file is
operator-local by construction - an outsider's clone never has it - so a docstring that says "recorded there" points
at nothing.

Measured 2026-12-14 over the tracked production tree (tests/, docs/ and the vendored fleet kit excluded, the S144-P-273
scope): 227 bare ``NAME.md`` cites that are not a tracked root file, 83 distinct names; ``git check-ignore --no-index``
at the root matches exactly one of them, ``RC_WORK_TRACKER.md`` (.gitignore), cited twice:

- core/role_bracket_bench.py's module docstring said the data-source deviation was "recorded there". The tracked
  record is docs/LEDGER.md item 655 (and the WP-A4a entry in docs/history_notes.md); the docstring now names those.
- ops/loop/repo_review.py ``MD_CORE`` lists it as a core doc for the review batch. That is a file list, not a pointer,
  and RM-711's "REFRESHED 2026-10-25" note in BACKLOG.md ("then the main session sends `RC_WORK_TRACKER.md` to the
  Recycle Bin and drops the `ops/loop/repo_review.py:107` entry") assigns the drop to the main session together with
  the Recycle Bin step on the file itself, so it is the one named exception below. Drop it when RM-711 lands;
  ``test_allowlist_is_exact`` then fails until the row goes.

A cite inside a sentence that says the file is gone (the S144-P-273 history words) is a history note, not a pointer,
and passes.
"""
from __future__ import annotations

import re
import subprocess

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files
from tests.test_dangling_py_cite_ratchet_s144p273 import _HISTORY_RE, _OUT_OF_SCOPE_PREFIXES, _WINDOW

# A bare file name: no directory part (the lookbehind refuses a preceding path separator, dot or word character).
_BARE_MD_RE = re.compile(r"(?<![\w./\\-])([A-Za-z0-9_][A-Za-z0-9_.-]*\.md)(?![\w])")

# (file, cited name) -> why it may stay. Only shrinks.
_ALLOWED = {
    # RM-711: a review-batch file list, not a pointer; the main session drops it with the Recycle Bin step.
    ("ops/loop/repo_review.py", "RC_WORK_TRACKER.md"),
}


def scan_source(src: str, ignored: frozenset[str]) -> list[tuple[int, str]]:
    """(line, name) of every bare cite of a root-ignored ``.md`` name with no history word in the window."""
    lines = src.split("\n")
    hits: list[tuple[int, str]] = []
    for i, line in enumerate(lines):
        for m in _BARE_MD_RE.finditer(line):
            name = m.group(1)
            if name not in ignored:
                continue
            window = "\n".join(lines[max(0, i - _WINDOW): i + _WINDOW + 1])
            if not _HISTORY_RE.search(window):
                hits.append((i + 1, name))
    return hits


def _git(*args: str, stdin: str | None = None, check: bool = True) -> str:
    # Bytes in and out: a text-mode input= sends every newline as CRLF on Windows (RM-481), and check-ignore then
    # reads each name with a trailing CR and matches nothing.
    proc = subprocess.run(
        ["git", *args], cwd=REPO_ROOT, input=None if stdin is None else stdin.encode("utf-8"),
        capture_output=True, check=check,
    )
    return proc.stdout.decode("utf-8").replace("\r\n", "\n")


def _tracked() -> frozenset[str]:
    return frozenset(line for line in _git("ls-files").split("\n") if line)


def _root_ignored(names: set[str], tracked: frozenset[str]) -> frozenset[str]:
    """The names git ignores at the repo root and that are not tracked there."""
    candidates = sorted(n for n in names if n not in tracked)
    if not candidates:
        return frozenset()
    # check-ignore exits 1 when nothing matches, so check=False; --no-index reads the rules, not the index.
    out = _git("check-ignore", "--no-index", "--stdin", stdin="\n".join(candidates) + "\n", check=False)
    return frozenset(line for line in out.split("\n") if line)


def _sources() -> list[tuple[str, str]]:
    tracked = _tracked()
    out = []
    for path in repo_files(patterns=("*.py",)):
        rel = relative_posix(path)
        if rel.startswith(_OUT_OF_SCOPE_PREFIXES) or rel not in tracked:
            continue
        try:
            out.append((rel, path.read_text(encoding="utf-8")))
        except (UnicodeDecodeError, OSError):
            continue
    return out


def _tree_hits() -> set[tuple[str, str]]:
    sources = _sources()
    names = {m.group(1) for _rel, src in sources for m in _BARE_MD_RE.finditer(src)}
    ignored = _root_ignored(names, _tracked())
    return {(rel, name) for rel, src in sources for _line, name in scan_source(src, ignored)}


def test_no_cite_of_a_root_ignored_doc():
    new = sorted(_tree_hits() - _ALLOWED)
    assert not new, (
        "a production .py names a root-level .md that .gitignore ignores at the repo root - an outsider's clone "
        f"never has it; point at the tracked record instead, or say the file is retired: {new}"
    )


def test_allowlist_is_exact():
    stale = sorted(_ALLOWED - _tree_hits())
    assert not stale, f"_ALLOWED entries that no longer match a cite - drop them: {stale}"


def test_scanner_is_live():
    ignored = frozenset({"LOCAL_TRACKER.md"})
    assert scan_source("recorded in LOCAL_TRACKER.md\n", ignored) == [(1, "LOCAL_TRACKER.md")]
    assert scan_source("recorded in `LOCAL_TRACKER.md` today\n", ignored) == [(1, "LOCAL_TRACKER.md")]
    # A tracked or merely unknown name is not read; nor is a path under a directory.
    assert scan_source("see README.md and MEMORY.md\n", ignored) == []
    assert scan_source("see docs/LOCAL_TRACKER.md\n", ignored) == []
    # A history word in the window marks a note, not a pointer; one past the window does not.
    assert scan_source("LOCAL_TRACKER.md was retired\n", ignored) == []
    far = "recorded in LOCAL_TRACKER.md\n" + "x\n" * _WINDOW + "retired\n"
    assert scan_source(far, ignored) == [(1, "LOCAL_TRACKER.md")]


def test_root_ignore_reading_is_live():
    """The ignore set rests on git: the known root-ignored tracker is in it, a tracked root doc never is."""
    tracked = _tracked()
    assert "README.md" in tracked
    got = _root_ignored({"RC_WORK_TRACKER.md", "README.md", "S144P1131_NOT_IGNORED_PROBE.md"}, tracked)
    assert got == frozenset({"RC_WORK_TRACKER.md"})


def test_the_fixed_docstring_names_the_tracked_record():
    src = (REPO_ROOT / "core/role_bracket_bench.py").read_text(encoding="utf-8")
    assert "RC_WORK_TRACKER" not in src
    assert "docs/LEDGER.md" in src
    assert "WP-A4a" in src
