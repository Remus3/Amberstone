r"""S144-P-1059 (RM-481 residual) - a text-mode subprocess ``input=`` is a CRLF writer on Windows, so the tree names every one.

``subprocess.run(cmd, input="a\nb\n", text=True)`` wraps the child's stdin in a ``TextIOWrapper`` whose newline
translation turns every ``\n`` into ``\r\n`` on Windows. Measured 2026-12-03 (python 3.14, win32): a child reading
``sys.stdin.buffer`` got ``b'a\r\nb\r\n'`` with and without ``encoding="utf-8"``. The tree-wide RM-481 ratchet
(tests/test_text_mode_writer_newline_tree_ratchet_s144p243.py) scans file openers, ``write_text`` and ``csv``; a pipe
into a child is none of those, so this census covers the one remaining default-newline write shape.

Measured 2026-12-03 over the tracked production tree (tests, ``agents/agent3_testing`` and the vendored fleet kit
excluded; ``agents/daemon_slayer/tests`` is excluded by the ``/tests/`` rule): four calls in four files. Each is
byte-insensitive to the extra ``\r`` and is the baseline below, which only shrinks:

- ``ops/loop/lane_launcher.py``: the ``_git(..., input=)`` pass-through. Its two callers (``check-attr --stdin -z``
  and the removal list) pass NUL-joined paths, which carry no ``\n`` to translate.
- ``tools/gated_lx11_minimap_check.py``: the payload is one ``json.dumps`` line (no raw newline to translate).
- ``tools/ratchet_rules_union.py``: the source goes to ``ruff check --stdin-filename -``, which reads ``\r\n`` as a
  line ending, so every finding keeps its row and column.
- ``tools/rewrite_sha_citations.py``: ``git cat-file --batch-check`` strips a trailing ``\r`` (measured: it answered
  ``<sha> commit <size>`` for ``HEAD^{commit}\r\n``).

A new site passes ``input=<str>.encode(...)`` with no text-mode keyword (decode the output by hand), or joins this
baseline with its own byte-insensitivity proof. ``Popen(...).stdin.write`` and ``communicate(<positional>)`` take their
text mode from the constructor and are not scanned here (filed, not guarded): the tree's four text-mode ``stdin.write`` sites (the others write bytes)
(two in ``tools/perseus_recall.py``, two in ``tools/perseus_sync.py``) each send one ``json.dumps`` line to an MCP
server, and a JSON-RPC reader takes ``\r\n`` as a line end.
"""
from __future__ import annotations

import ast
from pathlib import Path

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

# Call names whose ``input=`` keyword feeds the child's stdin.
_INPUT_CALLS = ("run", "check_output", "communicate")
# A keyword that puts the call in text mode (``encoding`` / ``errors`` imply it).
_TEXT_FLAGS = ("text", "universal_newlines")
_TEXT_IMPLIED = ("encoding", "errors")

# file -> count of text-mode ``input=`` calls. Each is byte-insensitive (module docstring); the set only shrinks.
_BASELINE = {
    "ops/loop/lane_launcher.py": 1,
    "tools/gated_lx11_minimap_check.py": 1,
    "tools/ratchet_rules_union.py": 1,
    "tools/rewrite_sha_citations.py": 1,
}

_OUT_OF_SCOPE_PREFIXES = ("tests/", "ops/fleet_kit/", "agents/agent3_testing/")


def _in_scope(rel: str) -> bool:
    return not (rel.startswith(_OUT_OF_SCOPE_PREFIXES) or "/tests/" in rel)


def _is_bytes_expr(node: ast.AST) -> bool:
    """True for a bytes constant or a ``<x>.encode(...)`` call: that input reaches the child untranslated."""
    if isinstance(node, ast.Constant):
        return isinstance(node.value, bytes)
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr == "encode")


def scan_source(src: str) -> list[int]:
    """Line of every text-mode ``input=`` subprocess call whose input is not provably bytes."""
    hits: list[int] = []
    for node in ast.walk(ast.parse(src)):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        name = fn.id if isinstance(fn, ast.Name) else fn.attr if isinstance(fn, ast.Attribute) else None
        if name not in _INPUT_CALLS:
            continue
        kws = {k.arg: k.value for k in node.keywords}
        if "input" not in kws or _is_bytes_expr(kws["input"]):
            continue
        text = any(k in kws and not (isinstance(kws[k], ast.Constant) and not kws[k].value)
                   for k in _TEXT_FLAGS + _TEXT_IMPLIED)
        if text:
            hits.append(node.lineno)
    return hits


def _tree_counts() -> dict[str, int]:
    files = [(relative_posix(p), p) for p in repo_files(REPO_ROOT, ("*.py",))]
    assert len(files) > 200, "the tracked-file walk returned almost nothing"
    counts: dict[str, int] = {}
    for rel, path in files:
        if not _in_scope(rel):
            continue
        try:
            hits = scan_source(Path(path).read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError, OSError):
            continue
        if hits:
            counts[rel] = len(hits)
    return counts


def test_no_new_text_mode_subprocess_input():
    counts = _tree_counts()
    new = {rel: n for rel, n in counts.items() if n > _BASELINE.get(rel, 0)}
    assert not new, (
        "text-mode subprocess input= turns \\n into \\r\\n on Windows - pass input=<str>.encode(...) without "
        f"text= / encoding= (decode the output by hand), file: count: {new}"
    )


def test_baseline_is_exact():
    """A baseline entry that no longer offends (or offends less) must be lowered / dropped: it only shrinks."""
    counts = _tree_counts()
    stale = {rel: (n, counts.get(rel, 0)) for rel, n in _BASELINE.items() if counts.get(rel, 0) != n}
    assert not stale, f"baseline entries out of date, file: (baseline, measured): {stale}"


def test_scanner_is_live():
    bad = {
        "run text=True": "subprocess.run(c, input=s, text=True)",
        "run universal_newlines": "subprocess.run(c, input=s, universal_newlines=True)",
        "run encoding implies text": "subprocess.run(c, input=s, encoding='utf-8')",
        "run errors implies text": "subprocess.run(c, input=s, errors='replace')",
        "check_output text": "subprocess.check_output(c, input=s, text=True)",
        "communicate text": "proc.communicate(input=s, text=True)",
        "computed text flag": "subprocess.run(c, input=s, text=flag)",
        "join of str lines": "subprocess.run(c, input=''.join(lines), text=True, encoding='utf-8')",
    }
    for label, src in bad.items():
        assert scan_source(src), f"scanner missed {label}"
    good = [
        "subprocess.run(c, input=s)",
        "subprocess.run(c, input=s.encode('utf-8'))",
        "subprocess.run(c, input=s.encode('utf-8'), text=True)",
        "subprocess.run(c, input=b'x\\n', encoding='utf-8')",
        "subprocess.run(c, text=True, capture_output=True)",
        "subprocess.run(c, input=s, text=False)",
        "subprocess.run(c, input=s, universal_newlines=False)",
        "x.write(input=s, text=True)",
    ]
    for src in good:
        assert not scan_source(src), f"scanner flagged a byte-safe spelling: {src!r}"


def test_scope_is_not_vacuous():
    """The scope keeps production code and drops test code; every baseline file is tracked, in scope and offends."""
    assert _in_scope("tools/rewrite_sha_citations.py")
    assert not _in_scope("tests/test_x.py")
    assert not _in_scope("agents/daemon_slayer/tests/test_x.py")
    assert not _in_scope("agents/agent3_testing/suite/test_round12.py")
    tracked = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    for rel in _BASELINE:
        assert rel in tracked and _in_scope(rel), rel
