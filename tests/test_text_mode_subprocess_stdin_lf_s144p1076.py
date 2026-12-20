r"""RM-481 residual - no production code feeds a child's stdin through a text-mode ``subprocess`` call.

``subprocess.run(cmd, input="a\nb\n", text=True)`` wraps the child's stdin in an ``io.TextIOWrapper`` built with
no ``newline`` argument, so on Windows every ``\n`` reaches the child as ``\r\n`` - the same CRLF-by-default
translation tests/test_text_mode_writer_newline_tree_ratchet_s144p243.py pins for ``open(p, "w")``, through a pipe
instead of a file. ``subprocess`` has no ``newline`` control, so the only LF-safe spelling is bytes in
(``input=text.encode("utf-8")``, no ``text`` / ``encoding`` / ``errors`` / ``universal_newlines``) and an explicit
decode of the captured output.

Measured 2026-12-04 over the tracked production tree (tests, ``agents/agent3_testing`` and the vendored fleet kit
excluded): four calls, ``tools/rewrite_sha_citations.py`` (one token per line to ``git cat-file --batch-check``),
``tools/ratchet_rules_union.py`` (source text to ``ruff --stdin-filename``, the precommit net-new gate),
``tools/gated_lx11_minimap_check.py`` (one-line JSON to ``node``) and ``ops/loop/lane_launcher.py`` ``_git`` (NUL
delimited paths to ``git check-attr`` / ``checkout-index``; a path name may hold a newline). All four were converted
in the same slice, so ``_BASELINE`` is EMPTY and stays empty: a new offender fails
``test_no_text_mode_subprocess_stdin``.
``tools/perseus_recall.py`` and ``tools/perseus_sync.py`` write JSON-RPC lines with ``proc.stdin.write`` on a
text-mode ``Popen``; that is a different call shape (no ``input=``), a line-framed protocol that reads ``\r\n`` and
works on Windows today, and is not scanned here (filed, not changed).

A scan is a claim about its own pattern, so ``test_scanner_is_live`` proves each shape is reported and each
LF-safe spelling is quiet.
"""
from __future__ import annotations

import ast
import subprocess
from pathlib import Path

import pytest

from tests._census_doc_counts import beyond_kept, local_counts, running_counts, stale_counts
from tests._module_view import bind_subprocess
from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

_TEXT_KWARGS = ("text", "universal_newlines", "encoding", "errors")
_OUT_OF_SCOPE_PREFIXES = ("tests/", "ops/fleet_kit/", "agents/agent3_testing/")
_STDIN_CALLS = ("run", "check_output")

# file -> count of offending calls. Empty: every offender was converted to bytes in / explicit decode out.
_BASELINE: dict[str, int] = {}

_CONVERTED = ("tools/rewrite_sha_citations.py", "tools/ratchet_rules_union.py",
              "tools/gated_lx11_minimap_check.py", "ops/loop/lane_launcher.py")


def _in_scope(rel: str) -> bool:
    return not (rel.startswith(_OUT_OF_SCOPE_PREFIXES) or "/tests/" in rel)


def _is_off(node: ast.AST | None) -> bool:
    """True for a literal False / None: text mode stays off."""
    return isinstance(node, ast.Constant) and node.value in (False, None)


def _is_bytes_expr(node: ast.AST | None) -> bool:
    """A bytes literal or an ``<expr>.encode(...)`` call, or a literal None: nothing text rides the pipe."""
    if isinstance(node, ast.Constant):
        return isinstance(node.value, bytes)
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr == "encode")


def _subprocess_names(tree: ast.AST) -> tuple[set[str], set[str]]:
    """(module aliases of subprocess, bare names imported from it) in ``tree``."""
    modules: set[str] = set()
    bare: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(a.asname or a.name for a in node.names if a.name == "subprocess")
        elif isinstance(node, ast.ImportFrom) and node.module == "subprocess":
            bare.update(a.asname or a.name for a in node.names if a.name in _STDIN_CALLS)
    return modules, bare


def scan_source(src: str) -> list[tuple[int, str]]:
    """(line, call) of every ``subprocess.run`` / ``check_output`` with ``input=`` and a text-mode keyword."""
    tree = ast.parse(src)
    modules, bare = _subprocess_names(tree)
    hits: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        if (isinstance(fn, ast.Attribute) and fn.attr in _STDIN_CALLS
                and isinstance(fn.value, ast.Name) and fn.value.id in modules):
            name = fn.attr
        elif isinstance(fn, ast.Name) and fn.id in bare:
            name = fn.id
        else:
            continue
        kws = {k.arg: k.value for k in node.keywords if k.arg}
        if "input" not in kws or _is_bytes_expr(kws["input"]) or _is_off(kws["input"]):
            continue
        if any(k in kws and not _is_off(kws[k]) for k in _TEXT_KWARGS):
            hits.append((node.lineno, name))
    return hits


def _walked() -> list[tuple[str, Path]]:
    return [(relative_posix(p), p) for p in repo_files(REPO_ROOT, ("*.py",)) if _in_scope(relative_posix(p))]


def _tree_hits() -> dict[str, int]:
    out: dict[str, int] = {}
    for rel, path in _walked():
        n = len(scan_source(path.read_text(encoding="utf-8")))
        if n:
            out[rel] = n
    return out


def test_no_text_mode_subprocess_stdin():
    assert _tree_hits() == _BASELINE


def test_scanner_is_live():
    bad = {
        "run text=True": "import subprocess\nsubprocess.run(c, input=s, text=True)",
        "run encoding only": "import subprocess\nsubprocess.run(c, input=s, encoding='utf-8')",
        "run errors only": "import subprocess\nsubprocess.run(c, input=s, errors='replace')",
        "run universal_newlines": "import subprocess\nsubprocess.run(c, input=s, universal_newlines=True)",
        "check_output": "import subprocess\nsubprocess.check_output(c, input=s, text=True)",
        "aliased module": "import subprocess as sp\nsp.run(c, input=s, text=True)",
        "bare run": "from subprocess import run\nrun(c, input=s, text=True)",
        "bare check_output": "from subprocess import check_output as co\nco(c, input=s, text=True)",
        "computed text flag": "import subprocess\nsubprocess.run(c, input=s, text=flag)",
    }
    for label, src in bad.items():
        assert scan_source(src), f"scanner missed {label}"
    good = [
        "import subprocess\nsubprocess.run(c, input=s.encode('utf-8'))",
        "import subprocess\nsubprocess.run(c, input=b'x\\n')",
        "import subprocess\nsubprocess.run(c, text=True)",
        "import subprocess\nsubprocess.run(c, input=s.encode(), capture_output=True)",
        "import subprocess\nsubprocess.run(c, input=s, text=False)",
        "import subprocess\nsubprocess.run(c, input=s)",
        "import subprocess\nsubprocess.run(c, input=s, encoding=None)",
        "import subprocess\nsubprocess.run(c, input=None, text=True)",
        "run(c, input=s, text=True)",
        "other.run(c, input=s, text=True)",
    ]
    for src in good:
        assert not scan_source(src), f"scanner flagged a clean call: {src!r}"


def test_scanner_reads_the_real_tree():
    """An empty enumeration would pass test_no_text_mode_subprocess_stdin: prove the walk sees real callers."""
    walked = {rel for rel, _ in _walked()}
    for rel in _CONVERTED:
        assert rel in walked, rel
    assert len(walked) > 200


# --- behaviour of the converted callers (a fake subprocess.run records what the child would be sent) ---


class _Recorder:
    def __init__(self, stdout: bytes):
        self.stdout = stdout
        self.kwargs: dict = {}

    def __call__(self, cmd, **kwargs):
        self.kwargs = kwargs
        return subprocess.CompletedProcess(cmd, 0, stdout=self.stdout, stderr=b"")


def _assert_bytes_in(rec: _Recorder, expected: bytes) -> None:
    assert rec.kwargs["input"] == expected
    assert b"\r" not in rec.kwargs["input"]
    for key in _TEXT_KWARGS:
        assert not rec.kwargs.get(key), f"{key} would put stdin in text mode"


def test_rewrite_sha_citations_sends_lf_bytes_to_cat_file(monkeypatch):
    from tools import rewrite_sha_citations as mod

    rec = _Recorder(b"aaa^{commit} missing\n" + b"0123456789" * 4 + b" commit 5\r\n")
    bind_subprocess(monkeypatch, mod, run=rec)
    assert mod.resolvable_in_repo({"bbb", "aaa"}, Path()) == {"bbb"}
    _assert_bytes_in(rec, b"aaa^{commit}\nbbb^{commit}\n")


def test_ratchet_rules_union_run_sends_lf_bytes_and_returns_str(monkeypatch):
    from tools import ratchet_rules_union as mod

    accent = chr(0xE9)
    rec = _Recorder(f"caf{accent}\r\nok\n".encode())
    bind_subprocess(monkeypatch, mod, run=rec)
    proc = mod._run(["ruff"], Path(), stdin="x = 1\ny = 2\n")
    _assert_bytes_in(rec, b"x = 1\ny = 2\n")
    assert proc.stdout == f"caf{accent}\nok\n"  # decoded, universal newlines, like text=True gave
    assert proc.stderr == ""
    assert proc.returncode == 0


def test_ratchet_rules_union_run_without_stdin_sends_nothing(monkeypatch):
    from tools import ratchet_rules_union as mod

    rec = _Recorder(b"x")
    bind_subprocess(monkeypatch, mod, run=rec)
    mod._run(["git", "status"], Path())
    assert rec.kwargs.get("input") is None


def test_gated_lx11_node_payload_is_lf_bytes(monkeypatch):
    from tools import gated_lx11_minimap_check as mod

    rec = _Recorder(b'{"ok": true}\r\n')
    bind_subprocess(monkeypatch, mod, run=rec)
    assert mod.run_node_model({"a": 1}, 10, 20) == {"ok": True}
    assert isinstance(rec.kwargs["input"], bytes)
    assert b"\r" not in rec.kwargs["input"]
    for key in _TEXT_KWARGS:
        assert not rec.kwargs.get(key)


def test_lane_launcher_git_sends_lf_bytes_and_returns_str(monkeypatch):
    from ops.loop import lane_launcher as mod

    rec = _Recorder(b"a\r\nb\n")
    bind_subprocess(monkeypatch, mod, run=rec)
    proc = mod._git(["check-attr", "--stdin", "-z"], input="p\nq\0")
    _assert_bytes_in(rec, b"p\nq\0")
    assert proc.stdout == "a\nb\n"
    assert proc.stderr == ""


def test_lane_launcher_git_without_input_sends_nothing(monkeypatch):
    from ops.loop import lane_launcher as mod

    rec = _Recorder(b"")
    bind_subprocess(monkeypatch, mod, run=rec)
    mod._git(["status"])
    assert rec.kwargs.get("input") is None


@pytest.mark.parametrize("rel", _CONVERTED + ("tests/test_text_mode_subprocess_stdin_lf_s144p1076.py",))
def test_touched_files_are_ascii_lf(rel):
    raw = (REPO_ROOT / rel).read_bytes()
    assert b"\r" not in raw
    raw.decode("ascii")


def test_the_docstring_restates_no_count_of_the_baseline() -> None:
    """S144-Q-194 slice 14 (S144-P-1120): the docstring names ``_BASELINE`` and restates no count of it.

    The count it keeps is dated: the 2026-12-04 measurement's "four calls".
    Read through the shared detector, and through ``local_counts`` for the ratchet's own nouns
    (findings, hits, modules, rows), so any other count fails.
    """
    doc = __doc__ or ""
    qualifiers = ("production", "test")
    assert "``_BASELINE``" in doc, "the docstring must point at the dict that holds the baseline"
    stale = beyond_kept(stale_counts(doc, qualifiers=qualifiers), ("four calls",))
    assert not stale, f"the docstring restates a count (drop it, name the dict): {stale}"
    running = running_counts(doc)
    assert not running, f"the docstring carries a running count parenthetical (drop it, name the dict): {running}"
    nouns = ("findings?", "hits?", "modules?", "rows?")
    local = beyond_kept(local_counts(doc, nouns, qualifiers), ())
    assert not local, f"the docstring restates a count of findings, hits, modules or rows: {local}"
