"""S144-P-1119 - production prose never names a test or guard that the tree does not define.

S144-P-273 keeps a cite of a MISSING module out and S144-P-277 a dotted ``package.module.symbol`` cite of a missing
symbol. This is their sibling for the shape neither reads: a comment or docstring that points the reader at the guard
holding a claim in place, by its bare name (``test_x``, ``_x_rm115``) or by pytest node id
(``tests/test_x.py::test_y``). A guard name that resolves to nothing tells the next reader the claim is pinned when the pin cannot be found.

Measured 2026-12-14 over the tracked production tree: ONE such cite.
agents/daemon_slayer/kit_conversion.py said "`_off_axis_intersection_rm115` guards the derivation" of the hybrid_ad /
hybrid_ap off-axis sets; no def, class, assignment or file of that name has existed in any commit (``git log --all
-S``), and the guard that does pin the derivation is ``test_hybrid_off_axis_sets_are_the_measured_intersection`` in
agents/daemon_slayer/tests/test_kit_conversion_hybrid_rm115_p4.py, from the same commit as the comment. The comment
now names it, and ``_ALLOWED`` starts empty.

Scope, narrow so a hit is a fact and not a guess: tracked ``.py`` outside tests/ (and any nested ``/tests/``), docs/
and the vendored fleet kit. Prose is every comment and string token. A BARE cite is a backticked (one or two backticks)
identifier that is guard-shaped: it starts with ``test_`` or ``Test``, or it ends in an RM / session row tag
(``_rm115``, ``_s144p1119``). It resolves when any tracked ``.py`` defines, assigns or imports the name, or a tracked
file has it as its stem. A NODE-ID cite is ``<path>.py::<name>[::<name>]``: the path must be the tail of a tracked
file and every component must be defined in that file. ``_ALLOWED`` only shrinks.
"""
from __future__ import annotations

import ast
import functools
import io
import re
import subprocess
import tokenize

from tests._repo_walk import REPO_ROOT

_OUT_OF_SCOPE_PREFIXES = ("tests/", "ops/fleet_kit/", "docs/")

_BARE_RE = re.compile(r"(?<!`)`{1,2}([A-Za-z_][A-Za-z0-9_]*)(?:\(\))?`{1,2}(?!`)")
_GUARD_SHAPED_RE = re.compile(r"^(?:test_\w+|Test\w+|\w+_(?:rm|s1\d\d[a-z]?)\d+)$", re.IGNORECASE)
_NODE_ID_RE = re.compile(r"([\w./-]+\.py)((?:::[A-Za-z_][A-Za-z0-9_]*)+)")

_PROSE_TOKENS = frozenset(
    t for t in (
        tokenize.COMMENT,
        tokenize.STRING,
        getattr(tokenize, "FSTRING_MIDDLE", None),
        getattr(tokenize, "TSTRING_MIDDLE", None),
    ) if t is not None
)

# (file, cite) -> why it is not a dangling pointer. Only shrinks.
_ALLOWED: set[tuple[str, str]] = set()


def bound_names(src: str) -> set[str] | None:
    """Every name a module's AST defines, assigns or imports; None when it does not parse."""
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return None
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
        elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store):
            names.add(node.attr)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                names.add((alias.asname or alias.name).split(".")[0])
                names.add(alias.name.split(".")[-1])
    return names


def prose(src: str) -> list[tuple[int, str]]:
    """(line, text) of every comment and string token; empty when the source does not tokenize."""
    try:
        toks = list(tokenize.generate_tokens(io.StringIO(src).readline))
    except (tokenize.TokenError, SyntaxError):
        return []
    return [(tok.start[0], tok.string) for tok in toks if tok.type in _PROSE_TOKENS]


def scan_source(src: str, known, tracked: frozenset[str], names_in) -> list[tuple[int, str]]:
    """(line, cite) of every guard-shaped bare cite or node-id cite that resolves to nothing.

    ``known(name)`` answers whether the tree binds the name or has it as a file stem; ``names_in(path)`` is the
    bound-name set of one tracked file (None when it does not parse).
    """
    hits: list[tuple[int, str]] = []
    for lineno, text in prose(src):
        for m in _BARE_RE.finditer(text):
            name = m.group(1)
            if _GUARD_SHAPED_RE.match(name) and not known(name):
                hits.append((lineno, name))
        for m in _NODE_ID_RE.finditer(text):
            path, parts = m.group(1), m.group(2).split("::")[1:]
            cands = [t for t in tracked if t == path or t.endswith("/" + path.lstrip("./"))]
            if not cands:
                hits.append((lineno, m.group(0)))
                continue
            sets = [names_in(c) for c in cands]
            if any(s is None for s in sets):
                continue
            if not any(all(p in s for p in parts) for s in sets):
                hits.append((lineno, m.group(0)))
    return hits


def _tracked() -> frozenset[str]:
    out = subprocess.run(
        ["git", "ls-files"], cwd=REPO_ROOT, capture_output=True, text=True, check=True
    ).stdout
    return frozenset(line for line in out.split("\n") if line)


def _read(rel: str) -> str | None:
    try:
        return (REPO_ROOT / rel).read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return None


@functools.cache
def _tree_hits() -> frozenset[tuple[str, str]]:
    tracked = _tracked()
    sources = {rel: _read(rel) for rel in tracked if rel.endswith(".py")}
    per_file = {rel: (bound_names(src) if src is not None else None) for rel, src in sources.items()}
    every: set[str] = set()
    for names in per_file.values():
        every |= names or set()
    stems = {rel.rsplit("/", 1)[-1].split(".", 1)[0] for rel in tracked}

    def known(name: str) -> bool:
        return name in every or name in stems

    found: set[tuple[str, str]] = set()
    for rel, src in sources.items():
        if src is None or rel.startswith(_OUT_OF_SCOPE_PREFIXES) or "/tests/" in rel:
            continue
        found.update((rel, cite) for _line, cite in scan_source(src, known, tracked, per_file.get))
    return frozenset(found)


def test_no_production_prose_names_an_undefined_guard():
    new = sorted(_tree_hits() - _ALLOWED)
    assert not new, (
        "a comment or docstring names a test / guard the tree does not define "
        f"(name the real guard, or drop the cite): {new}"
    )


def test_allowlist_is_exact():
    stale = sorted(_ALLOWED - _tree_hits())
    assert not stale, f"_ALLOWED entries that no longer match a dangling cite - drop them: {stale}"


def test_kit_conversion_names_the_real_derivation_guard():
    src = (REPO_ROOT / "agents/daemon_slayer/kit_conversion.py").read_text(encoding="utf-8")
    assert "_off_axis_intersection_rm115" not in src
    assert "test_hybrid_off_axis_sets_are_the_measured_intersection" in src
    guard = (
        REPO_ROOT / "agents/daemon_slayer/tests/test_kit_conversion_hybrid_rm115_p4.py"
    ).read_text(encoding="utf-8")
    assert "def test_hybrid_off_axis_sets_are_the_measured_intersection(" in guard


def test_scanner_is_live():
    tracked = frozenset({"tests/test_real.py", "agents/x/tests/test_deep.py", "core/mod.py"})
    files = {
        "tests/test_real.py": {"test_present", "TestBox", "test_method"},
        "agents/x/tests/test_deep.py": {"test_deep_one"},
        "core/mod.py": None,
    }
    bound = {"test_present", "TestBox", "test_method", "test_deep_one", "_guard_rm12"}
    stems = {"test_real", "test_deep", "mod"}

    def scan(src: str):
        return scan_source(src, lambda n: n in bound or n in stems, tracked, files.get)

    # a guard-shaped bare cite the tree does not bind is reported, in a comment or a docstring, with its line
    assert scan("# `test_gone` pins it\n") == [(1, "test_gone")]
    assert scan('"""See ``_gone_rm115`` and `_gone_s144p7`."""\n') == [(1, "_gone_rm115"), (1, "_gone_s144p7")]
    assert scan('x = 1\nf"see `TestMissing`"\n') == [(2, "TestMissing")]
    # a bound name, a file stem and a call-style cite of a bound name are accepted
    assert scan("# `test_present`, ``TestBox``, `test_real`, `_guard_rm12()`\n") == []
    # a backticked name that is not guard-shaped is out of scope, and so is an unbackticked guard-shaped word
    assert scan("# `some_helper` and test_gone and _gone_rm115\n") == []
    # a node-id cite resolves by path tail and every component; a miss names the whole cite
    assert scan("# tests/test_real.py::TestBox::test_method\n") == []
    assert scan("# test_deep.py::test_deep_one\n") == []
    assert scan("# tests/test_real.py::test_nope\n") == [(1, "tests/test_real.py::test_nope")]
    assert scan("# tests/test_absent.py::test_x\n") == [(1, "tests/test_absent.py::test_x")]
    # a file that does not parse cannot be checked, so its node ids are not reported
    assert scan("# core/mod.py::anything\n") == []
    # a source that does not tokenize yields no prose
    assert prose('"""unterminated\n') == []


def test_bound_names_counts_every_binding_form():
    src = "import os.path as osp\nfrom a import b as c\nX = 1\nclass K:\n    attr = 2\ndef f(arg):\n    self.late = 3\n"
    names = bound_names(src)
    assert names is not None
    assert {"osp", "path", "c", "b", "X", "K", "attr", "f", "late"} <= names
    assert bound_names("def (:\n") is None
