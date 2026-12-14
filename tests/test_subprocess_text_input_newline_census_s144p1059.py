r"""S144-P-1059 (RM-481 residual) - a text-mode subprocess ``input=`` is a CRLF writer on Windows, so the tree names every one.

``subprocess.run(cmd, input="a\nb\n", text=True)`` wraps the child's stdin in a ``TextIOWrapper`` whose newline
translation turns every ``\n`` into ``\r\n`` on Windows. Measured 2026-12-03 (python 3.14, win32): a child reading
``sys.stdin.buffer`` got ``b'a\r\nb\r\n'`` with and without ``encoding="utf-8"``. The tree-wide RM-481 ratchet
(tests/test_text_mode_writer_newline_tree_ratchet_s144p243.py) scans file openers, ``write_text`` and ``csv``; a pipe
into a child is none of those, so this census covers the one remaining default-newline write shape.

Measured 2026-12-03 over the tracked production tree (tests, ``agents/agent3_testing`` and the vendored fleet kit
excluded; ``agents/daemon_slayer/tests`` is excluded by the ``/tests/`` rule): four calls in four files, each
byte-insensitive to the extra ``\r``. S144-P-1076 then converted all four (``ops/loop/lane_launcher.py``,
``tools/gated_lx11_minimap_check.py``, ``tools/ratchet_rules_union.py``, ``tools/rewrite_sha_citations.py``) to
``input=<str>.encode(...)`` with the output decoded by hand, so ``_BASELINE`` is EMPTY (S144-P-1081) and only
shrinks - it cannot grow back.

A new site passes ``input=<str>.encode(...)`` with no text-mode keyword (decode the output by hand). ``Popen(...).stdin.write`` and ``communicate(<positional>)`` take their
text mode from the constructor and are not scanned here (filed, not guarded): the tree's four text-mode ``stdin.write`` sites (the others write bytes)
(two in ``tools/perseus_recall.py``, two in ``tools/perseus_sync.py``) each send one ``json.dumps`` line to an MCP
server, and a JSON-RPC reader takes ``\r\n`` as a line end.
"""
from __future__ import annotations

import ast
from pathlib import Path

from tests._census_doc_counts import beyond_kept, local_counts, running_counts, stale_counts
from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

# Call names whose ``input=`` keyword feeds the child's stdin.
_INPUT_CALLS = ("run", "check_output", "communicate")
# A keyword that puts the call in text mode (``encoding`` / ``errors`` imply it).
_TEXT_FLAGS = ("text", "universal_newlines")
_TEXT_IMPLIED = ("encoding", "errors")

# file -> count of text-mode ``input=`` calls. Empty since S144-P-1076 converted the last four (module docstring);
# it only shrinks, so it stays empty.
_BASELINE: dict[str, int] = {}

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
    # The four converted sites are tracked and in scope, so their zero count is a measurement, not a skipped file.
    for rel in ("ops/loop/lane_launcher.py", "tools/gated_lx11_minimap_check.py",
                "tools/ratchet_rules_union.py", "tools/rewrite_sha_citations.py"):
        assert rel in tracked and _in_scope(rel), rel


def test_baseline_is_empty():
    """S144-P-1081: every baselined site was converted by S144-P-1076; the ratchet only shrinks, so it stays empty."""
    assert _BASELINE == {}
    assert _tree_counts() == {}


def test_the_docstring_restates_no_count_of_the_baseline() -> None:
    """S144-Q-194 slice 14 (S144-P-1120): the docstring names ``_BASELINE`` and restates no count of it.

    The counts it keeps are dated: the 2026-12-03 measurement's "four calls in four files".
    Read through the shared detector, and through ``local_counts`` for the ratchet's own nouns
    (findings, hits, modules, rows), so any other count fails.
    """
    doc = __doc__ or ""
    qualifiers = ("production", "test")
    assert "``_BASELINE``" in doc, "the docstring must point at the dict that holds the baseline"
    stale = beyond_kept(stale_counts(doc, qualifiers=qualifiers), ("four calls", "four files"))
    assert not stale, f"the docstring restates a count (drop it, name the dict): {stale}"
    running = running_counts(doc)
    assert not running, f"the docstring carries a running count parenthetical (drop it, name the dict): {running}"
    nouns = ("findings?", "hits?", "modules?", "rows?")
    local = beyond_kept(local_counts(doc, nouns, qualifiers), ())
    assert not local, f"the docstring restates a count of findings, hits, modules or rows: {local}"
