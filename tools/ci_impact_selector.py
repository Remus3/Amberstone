r"""Pick the test modules a push touched - the push CI impact slice.

Why this exists
---------------
MAIN's PERF-AUDIT of 2026-10-08, item 1 (HIGH): push CI ran the full dual
suite (`pytest tests/ agents/daemon_slayer/tests/`, ~38.5k tests, 22-45 min)
on every non-.md push, and 119 of 265 push runs (45 pct) were cancelled by a
newer push before they finished. The fix it ordered: keep the ~2 min fast
guards on every push, run the full dual suite on PR, on the merge/batch
cadence (workflow_dispatch) and nightly, and give a push an impact-selected
slice - "pytest-testmon or a path->test map like tools/md_guard_selector.py".
This is the path->test map. testmon was not taken: it needs a coverage
database carried between runs (a cache that a cancelled run can leave stale)
and a new hashed dependency, and its answer cannot be read off the source.

The map
-------
For every path the push changed (`git diff --name-only --no-renames
<before> <after>`), a test module under `tests/` or `agents/daemon_slayer/tests/`
is selected when:

* it IS the changed path (a changed test module runs itself);
* the changed path is Python and the module names it - by its dotted module
  name (`core.game_snapshot`) or by its stem as a whole word (`game_snapshot`;
  `from core import game_snapshot` and `tools / "game_snapshot.py"` both say
  it). A package `__init__.py` maps to the package's own name;
* the changed path is NOT Python and the module names its basename
  (`items.json`, `ci.yml`, `pre-push`) or one of its parent directories of two
  or more segments (`data/daemon_slayer`);
* the changed path sits in a top-level tree that holds no Python at all
  (`lane-widget/`, `rc-shell/`, `web/`, `data/`, `.githooks/`, ...) and the
  module carries a string literal naming that tree (`"lane-widget"`). Such a
  tree's coupling to the tests is its PATH, and a brand-new file in it is named
  by no test - the tree is;
* the push changed any Python path and the module WALKS THE GIT INDEX - it
  imports `tests._repo_walk` (ADR-015) or runs `git ls-files` (RM-734). Such
  a guard is repo-wide and names no file, so the text map never ties it to a
  change: `07dbdc589` added `ops/loop/repo_review.py` and turned two of them
  red behind a green push CI, and a push adding only a new module selected
  nothing at all. Detection reads the import or the argv literal, so a new
  walker joins without a list to maintain;
* the module WALKS A DIRECTORY ON DISK that holds the changed path - `rglob`,
  `glob`, `iterdir`, `os.walk`, `scandir` or `listdir` from a root the source
  ties to this repo, with a pattern the path matches (RM-2084). The u5 timing
  guard does `TESTS_DIR.rglob("*.py")`, so a new raw bound in a test file went
  red only in the nightly. A root imported from a tracked module resolves
  through that module's source (S144-Q-533). A root the AST cannot tie to the
  repo is taken for a scratch directory: one reached through a fixture, an
  imported function or class, a star import, or a helper module that does the
  walking is not seen.

`.md` paths are skipped: `.github/workflows/docs-guards.yml` fires on every
push carrying a `.md` and runs every module that reads one
(tools/md_guard_selector.py).

The error directions are not symmetric - a false positive costs seconds of CI,
a false negative ships a red tree that only the nightly sees - so the map errs
wide (whole-word text match, not an import graph), and anything it cannot see
through ESCALATES the push to the full dual suite: test infrastructure
(`conftest.py`, `pytest.ini`), dependency pins, the CI workflow, this file, a
push wider than MAX_CHANGED_PATHS, and a push base git cannot resolve (a new
branch, a force push, a shallow clone).

What is NOT claimed: a slice is not the suite. Coupling through runtime data
the source never spells (a JSON key, an env var, a subprocess of a subprocess)
is invisible to this map. That is what the full dual suite on PR, dispatch and
nightly is for.

Usage
-----
    python tools/ci_impact_selector.py --base <sha> --head <sha> \
        [--out FILE] [--github-output FILE] [--explain]
    python tools/ci_impact_selector.py --paths core/x.py tools/y.py [--explain]

`--out` gets one module path per line (a pytest `@argfile`), empty unless the
mode is `slice`. `--github-output` gets `mode=<slice|full|none>` and
`count=<n>`. Exit status is 0 for every mode; a crash is a bug and fails loud.
"""
from __future__ import annotations

import argparse
import ast
import fnmatch
import functools
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, ClassVar, Dict, Iterable, List, Optional

REPO_ROOT = Path(__file__).resolve().parent.parent

# The two trees the full dual suite runs. tools/tests and
# oss/win32_atomic_io/tests have their own always-on CI steps, and
# agents/agent3_testing/suite is declared NOT wired (RM-407) - none of them
# belongs in this slice.
TEST_TREES = ("tests", "agents/daemon_slayer/tests")

MODE_SLICE = "slice"
MODE_FULL = "full"
MODE_NONE = "none"

# A push this wide is a batch landing, and a batch runs the batch suite.
MAX_CHANGED_PATHS = 300

# RM-1386: a slice over this many selected modules takes the full dual suite.
# Measured: 1021 modules hit the 45 min slice step at 98 pct (ci 41972484459),
# 1931 modules at 97 pct (ci 43472706916); the full suite's 160 min step ran
# 88.9k outcomes in 75 min (dispatch 43491658216). 800 leaves ~20 pct headroom
# under the ~1000 modules that already timed out.
MAX_SELECTED_MODULES = 800

_FULL_EXACT = {
    "pytest.ini": "pytest configuration reaches every module",
    "pyproject.toml": "may carry pytest configuration",
    "setup.cfg": "may carry pytest configuration",
    "tox.ini": "may carry pytest configuration",
    "requirements.in": "runtime dependency pins reach every module",
    "requirements.txt": "the hashed runtime dependency lock reaches every module",
    # requirements.lock is retired (PUBREPO e); a push that deletes it, or
    # brings it back, still re-runs everything.
    "requirements.lock": "runtime dependency lock reaches every module",
    ".github/workflows/ci.yml": "the CI mechanism itself - an edit to it re-runs the whole mechanism",
    "tools/ci_impact_selector.py": "this map - an edit to it re-runs everything it maps",
}
_FULL_GLOBS = (
    (".github/ci/requirements-*", "a hashed CI install set reaches every module"),
)
_ZERO_SHA = re.compile(r"^0+$")


def _norm(path: str) -> str:
    path = path.strip().replace("\\", "/")
    while path.startswith("./"):
        path = path[2:]
    return path


def _in_test_tree(path: str) -> bool:
    return any(path.startswith(tree + "/") for tree in TEST_TREES)


def is_test_module(path: str) -> bool:
    """A file pytest collects under the two dual-suite trees (default
    `python_files`: test_*.py and *_test.py)."""
    path = _norm(path)
    if not path.endswith(".py") or not _in_test_tree(path):
        return False
    base = path.rsplit("/", 1)[-1]
    return base.startswith("test_") or base.endswith("_test.py")


def full_trigger_reason(path: str) -> Optional[str]:
    """Why this path escalates a push to the full dual suite, or None."""
    path = _norm(path)
    if path in _FULL_EXACT:
        return _FULL_EXACT[path]
    for pattern, why in _FULL_GLOBS:
        if fnmatch.fnmatch(path, pattern):
            return why
    if path.rsplit("/", 1)[-1] == "conftest.py" and (path == "conftest.py" or _in_test_tree(path)):
        return "a conftest.py reaches every module below it"
    return None


@dataclass
class Selection:
    mode: str
    modules: List[str] = field(default_factory=list)
    reasons: Dict[str, List[str]] = field(default_factory=dict)
    detail: str = ""


@dataclass(frozen=True)
class _TextNeedle:
    label: str
    words: frozenset  # every \w+ run in the needle - a cheap set prefilter
    pattern: "re.Pattern[str]"


def _text_needle(label: str, literal: str, before: str, after: str) -> _TextNeedle:
    rx = re.compile(f"(?<!{before}){re.escape(literal)}(?!{after})")
    return _TextNeedle(label, frozenset(re.findall(r"\w+", literal)), rx)


def _needles_for(path: str, asset_trees: frozenset):
    """(text needles, asset-tree names) that tie `path` to a test module."""
    text: List[_TextNeedle] = []
    trees: List[str] = []
    parts = path.split("/")
    if path.endswith(".py"):
        mod = [*parts[:-1], parts[-1][:-3]]
        if mod[-1] == "__init__":
            mod = mod[:-1]
        if mod:
            dotted = ".".join(mod)
            if len(mod) > 1:
                text.append(_text_needle(f"imports {dotted}", dotted, r"[\w.]", r"\w"))
            text.append(_text_needle(f"names {mod[-1]}", mod[-1], r"\w", r"\w"))
        return text, trees
    base = parts[-1]
    text.append(_text_needle(f"names {base}", base, r"[\w.\-]", r"[\w\-]"))
    for i in range(len(parts) - 1, 1, -1):
        parent = "/".join(parts[:i])
        text.append(_text_needle(f"names {parent}/", parent, r"[\w.\-]", r"[\w\-]"))
    if len(parts) > 1 and parts[0] in asset_trees:
        trees.append(parts[0])
    return text, trees


def _string_literals(text: str) -> List[str]:
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return [m.group(2) for m in re.finditer(r"(['\"])([^'\"\n]*)\1", text)]
    return [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)]


# The helpers in tests/ that list the git index for the module that imports them.
_WALK_HELPERS = ("_repo_walk", "_prod_census")
_WALK_VIA_HELPER = "walks the git index (imports tests.{}, ADR-015)"
_WALK_VIA_LS_FILES = "walks the git index (runs git ls-files)"
# The unparseable fallback only: a module pytest cannot import fails on its
# own, so erring wide here costs nothing.
_WALK_IMPORT_RX = re.compile(
    r"^[ \t]*(?:from[ \t]+tests\.|import[ \t]+tests\.|from[ \t]+tests[ \t]+import[ \t](?:[^\n]*\W)?)"
    rf"({'|'.join(_WALK_HELPERS)})\b", re.MULTILINE)
_LS_FILES_RX = re.compile(r"(['\"])ls-files\1")


def index_walker_reason(source: str) -> Optional[str]:
    """Why this test module walks the git index (RM-734), or None. An import
    of a `_WALK_HELPERS` module or a `"ls-files"` argv literal counts; prose
    that only mentions either does not."""
    if not any(word in source for word in (*_WALK_HELPERS, "ls-files")):
        return None
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        found = _WALK_IMPORT_RX.search(source)
        if found:
            return _WALK_VIA_HELPER.format(found.group(1))
        return _WALK_VIA_LS_FILES if _LS_FILES_RX.search(source) else None
    lists_files = False
    for node in ast.walk(tree):
        imported: set[str] = set()
        if isinstance(node, ast.ImportFrom):
            imported = {node.module or "", *(f"{node.module}.{a.name}" for a in node.names)}
        elif isinstance(node, ast.Import):
            imported = {a.name for a in node.names}
        elif isinstance(node, ast.Constant) and node.value == "ls-files":
            lists_files = True
        for helper in _WALK_HELPERS:
            if f"tests.{helper}" in imported:
                return _WALK_VIA_HELPER.format(helper)
    return _WALK_VIA_LS_FILES if lists_files else None


# ---------------------------------------------------------------------------
# RM-2084: guards that walk the tree on disk
# ---------------------------------------------------------------------------
# A disk walk is (directory, pattern): the repo-relative directory it starts
# in, and the glob it matches below it. `**` stands for any depth, and for
# every part the source does not spell.
DiskWalk = tuple[str, str]
_ANY_DEPTH = "**"
# A cheap prefilter: a module without one of these spellings is not parsed.
_DISK_WALK_SPELLINGS = ("glob(", "iterdir(", "os.walk", "scandir(", "listdir(", ".walk()", "from os import")
_PATH_WRAPPERS = frozenset({"Path", "PurePath", "PurePosixPath", "str", "fspath", "abspath", "realpath",
                            "normpath"})
_SAME_PATH_METHODS = frozenset({"resolve", "absolute", "as_posix", "expanduser"})
_SAME_ITEMS_CALLS = frozenset({"sorted", "list", "tuple", "set", "frozenset", "iter", "reversed"})
_OS_WALKS = frozenset({"walk", "scandir", "listdir"})
_PATH_WALKS = frozenset({"rglob", "glob", "iterdir", "walk"})
# A name rebound to an element of itself has no finite element path.
_MAX_ELEMENT_DEPTH = 4
_EACH = -1  # an element path step: every element, as a `for` target takes them
_RETURNS = "return "  # not an identifier, so no name in the source collides


# One module or function body, the module it belongs to, and the expressions its
# names are bound to.
class _Scope:
    def __init__(self, node: ast.AST, parent: _Scope | None, home: _DiskWalks) -> None:
        self.node = node
        self.parent = parent
        self.home = home
        self.bound: dict[str, list[tuple[ast.AST, _Scope, tuple[int, ...]]]] = {}

    def bind(self, name: str, value: ast.AST, scope: _Scope, path: tuple[int, ...] = ()) -> None:
        self.bound.setdefault(name, []).append((value, scope, path))

    def lookup(self, name: str) -> list[tuple[ast.AST, _Scope, tuple[int, ...]]]:
        scope: _Scope | None = self
        while scope is not None:
            if name in scope.bound:
                return scope.bound[name]
            scope = scope.parent
        return []

    def hides(self, name: str) -> bool:
        """Say whether `name` is a parameter no caller in the module passes."""
        scope: _Scope | None = self
        while scope is not None and name not in scope.bound:
            scope = scope.parent
        return scope is not None and not scope.bound[name]


_Found = list[tuple[ast.AST, _Scope]]
_Reader = Callable[[str], Optional[str]]


def _joined(base: str, part: str) -> str | None:
    """Join two paths, repo-relative; None for a part that leaves the repo."""
    part = part.replace("\\", "/")
    if part.startswith("/") or ":" in part:
        return None
    parts = [p for p in base.split("/") if p]
    for step in part.split("/"):
        if step == "..":
            if not parts:
                return None
            parts.pop()
        elif step not in {"", "."}:
            parts.append(step)
    return "/".join(parts)


def _above(paths: set[str], levels: int = 1) -> set[str]:
    return {"/".join([p for p in path.split("/") if p][:-levels]) for path in paths}


def _call_name(call: ast.Call) -> str:
    func = call.func
    if isinstance(func, ast.Name):
        return func.id
    return func.attr if isinstance(func, ast.Attribute) else ""


def _dotted(node: ast.AST) -> str:
    """Spell a plain name or attribute chain; empty for anything else."""
    if isinstance(node, ast.Name):
        return node.id
    head = _dotted(node.value) if isinstance(node, ast.Attribute) else ""
    return f"{head}.{node.attr}" if head else ""


# Resolves every disk walk of one module from its AST. Flow-insensitive: a name
# stands for everything its scope ever binds it to, and a parameter for every
# argument the module passes. That errs wide. What nothing in the module ties to
# the repo (`tmp_path`) resolves to the empty set, so a walk over it is not one.
# An expression is read in its scope's own module (`scope.home`), which is not
# `self` once an imported name has led into another one.
class _DiskWalks:
    def __init__(self, tree: ast.Module, rel: str, tracked: frozenset[str], read_text: _Reader) -> None:
        self.rel = rel
        self.tracked = tracked
        self.read_text = read_text
        self.functions: dict[str, list[_Scope]] = {}
        self.calls: list[tuple[ast.Call, _Scope]] = []
        self.modules: dict[str, str] = {}
        self._busy: set[tuple[object, ...]] = set()
        self.top = _Scope(tree, None, self)
        self._visit(tree, self.top)
        for call, scope in self.calls:
            self._bind_arguments(call, scope)

    # ---- bindings ----

    def _visit(self, node: ast.AST, scope: _Scope) -> None:
        for child in ast.iter_child_nodes(node):
            inner = scope
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                inner = self._function_scope(child, scope)
            elif isinstance(child, (ast.Assign, ast.AnnAssign, ast.NamedExpr, ast.AugAssign)):
                self._bind_assignment(child, scope)
            elif isinstance(child, (ast.For, ast.AsyncFor, ast.comprehension)):
                self._bind_target(child.target, child.iter, scope, (_EACH,))
            elif isinstance(child, ast.Return) and child.value is not None:
                scope.bind(_RETURNS, child.value, scope)
            elif isinstance(child, ast.Call):
                self.calls.append((child, scope))
            elif isinstance(child, (ast.Import, ast.ImportFrom)):
                self._bind_import(child, scope)
            self._visit(child, inner)

    def _function_scope(self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda,
                        scope: _Scope) -> _Scope:
        inner = _Scope(node, scope, self)
        if not isinstance(node, ast.Lambda):
            self.functions.setdefault(node.name, []).append(inner)
        positional = [*node.args.posonlyargs, *node.args.args]
        for arg in [*positional, *node.args.kwonlyargs]:
            inner.bound[arg.arg] = []  # hides an outer name even when no caller is known
        defaulted = positional[len(positional) - len(node.args.defaults):]
        for arg, default in [*zip(defaulted, node.args.defaults, strict=True),
                             *zip(node.args.kwonlyargs, node.args.kw_defaults, strict=True)]:
            if default is not None:
                inner.bind(arg.arg, default, scope)
        return inner

    def _bind_assignment(self, node: ast.Assign | ast.AnnAssign | ast.NamedExpr | ast.AugAssign,
                         scope: _Scope) -> None:
        if node.value is not None:
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                self._bind_target(target, node.value, scope, ())

    def _bind_target(self, target: ast.AST, value: ast.AST, scope: _Scope, path: tuple[int, ...]) -> None:
        if isinstance(target, ast.Name):
            scope.bind(target.id, value, scope, path)
        elif isinstance(target, (ast.Tuple, ast.List)):
            for i, element in enumerate(target.elts):
                self._bind_target(element, value, scope, (*path, i))

    def _bind_import(self, node: ast.Import | ast.ImportFrom, scope: _Scope) -> None:
        for alias in node.names:
            name = alias.asname or alias.name
            if isinstance(node, ast.Import):
                if path := self._module_file(alias.name):
                    self.modules[name] = path
                continue
            source = self._imported_from(node)
            if source == "tests._repo_walk" and alias.name == "REPO_ROOT":
                scope.bind(name, ast.Constant("."), scope)
            elif path := self._module_file(f"{source}.{alias.name}"):
                self.modules[name] = path
            elif path := self._module_file(source):
                # The name means what `alias.name` means in that module. The key
                # holds a "/", so no name in the source collides.
                self.modules[path] = path
                scope.bind(name, ast.Attribute(ast.Name(path), alias.name), scope)

    def _imported_from(self, node: ast.ImportFrom) -> str:
        """Spell the absolute module a `from` import names."""
        package = self.rel.split("/")[:-node.level] if node.level else []
        return ".".join([*package, *([node.module] if node.module else [])])

    def _module_file(self, dotted: str) -> str | None:
        stem = dotted.replace(".", "/")
        return next((path for path in (f"{stem}.py", f"{stem}/__init__.py") if path in self.tracked), None)

    def _bind_arguments(self, call: ast.Call, scope: _Scope) -> None:
        if not isinstance(call.func, ast.Name):
            return
        for inner in self.functions.get(call.func.id, ()):
            args = inner.node.args
            for arg, value in zip([*args.posonlyargs, *args.args], call.args, strict=False):
                inner.bind(arg.arg, value, scope)
            for keyword in call.keywords:
                if keyword.arg in inner.bound:
                    inner.bind(keyword.arg, keyword.value, scope)

    # ---- names another module defines ----

    @staticmethod
    def _module_of(node: ast.AST, scope: _Scope) -> str | None:
        """Give the tracked file of the module `node` names, or None."""
        dotted = _dotted(node)
        return None if scope.hides(dotted.split(".", 1)[0]) else scope.home.modules.get(dotted)

    def _bindings(self, node: ast.AST, scope: _Scope) -> list[tuple[ast.AST, _Scope, tuple[int, ...]]]:
        """List what a name, or a name read off an imported module, is bound to."""
        if isinstance(node, ast.Name):
            return scope.lookup(node.id)
        if isinstance(node, ast.Attribute) and (path := self._module_of(node.value, scope)):
            module = _imported_module(path, self.tracked, self.read_text)
            return module.top.lookup(node.attr) if module else []
        return []

    # ---- elements of a sequence ----

    def _elements(self, node: ast.AST, scope: _Scope, path: tuple[int, ...]) -> _Found:
        """Find the expressions `path` reaches inside `node`."""
        if not path:
            return [(node, scope)]
        rule = self._ELEMENT_RULES.get(type(node))
        return rule(self, node, scope, path) if rule and len(path) <= _MAX_ELEMENT_DEPTH else []

    def _item_elements(self, node: ast.Tuple | ast.List | ast.Set, scope: _Scope,
                       path: tuple[int, ...]) -> _Found:
        step, rest = path[0], path[1:]
        picked = node.elts if step == _EACH else node.elts[step:step + 1]
        return [hit for item in picked for hit in (
            self._elements(item.value, scope, (_EACH, *rest)) if isinstance(item, ast.Starred)
            else self._elements(item, scope, rest))]

    def _key_elements(self, node: ast.Dict, scope: _Scope, path: tuple[int, ...]) -> _Found:
        return [hit for key in node.keys if key is not None for hit in self._elements(key, scope, path[1:])]

    def _operand_elements(self, node: ast.BinOp, scope: _Scope, path: tuple[int, ...]) -> _Found:
        return [*self._elements(node.left, scope, path), *self._elements(node.right, scope, path)]

    def _yielded_elements(self, node: ast.ListComp | ast.SetComp | ast.GeneratorExp, scope: _Scope,
                          path: tuple[int, ...]) -> _Found:
        return self._elements(node.elt, scope, path[1:])

    def _bound_elements(self, node: ast.Name | ast.Attribute, scope: _Scope, path: tuple[int, ...]) -> _Found:
        key = (_dotted(node), id(scope), path)
        if key in self._busy:
            return []
        self._busy.add(key)
        try:
            return [hit for value, at, inner in self._bindings(node, scope)
                    for hit in self._elements(value, at, (*inner, *path))]
        finally:
            self._busy.discard(key)

    def _call_elements(self, node: ast.Call, scope: _Scope, path: tuple[int, ...]) -> _Found:
        name = _call_name(node)
        if isinstance(node.func, ast.Name) and name in _SAME_ITEMS_CALLS and node.args:
            return self._elements(node.args[0], scope, path)
        if isinstance(node.func, ast.Attribute) and name == "items" and len(path) > 1:
            return [hit for value, at in self._elements(node.func.value, scope, ())
                    for table, where in self._tables(value, at)
                    for item in (table.keys if path[1] == 0 else table.values) if item is not None
                    for hit in self._elements(item, where, path[2:])]
        # A walk's own results: each one lies somewhere below its directory.
        return [(node, scope)] if path == (_EACH,) and name in _PATH_WALKS | _OS_WALKS else []

    def _tables(self, value: ast.AST, scope: _Scope) -> list[tuple[ast.Dict, _Scope]]:
        key = ("table", id(value), id(scope))
        if isinstance(value, ast.Dict):
            return [(value, scope)]
        if key in self._busy:
            return []
        self._busy.add(key)
        try:
            return [table for bound, at, path in self._bindings(value, scope) if not path
                    for table in self._tables(bound, at)]
        finally:
            self._busy.discard(key)

    _ELEMENT_RULES: ClassVar[dict[type[ast.AST], Callable[..., _Found]]] = {
        ast.Tuple: _item_elements, ast.List: _item_elements, ast.Set: _item_elements,
        ast.Dict: _key_elements, ast.BinOp: _operand_elements, ast.ListComp: _yielded_elements,
        ast.SetComp: _yielded_elements, ast.GeneratorExp: _yielded_elements,
        ast.Name: _bound_elements, ast.Attribute: _bound_elements, ast.Call: _call_elements,
    }

    # ---- path values ----

    def _paths(self, node: ast.AST, scope: _Scope) -> set[str]:
        """Collect every repo-relative path or plain string `node` can be."""
        key = (id(node), id(scope))
        if key in self._busy:
            return set()
        self._busy.add(key)
        try:
            return self._resolve(node, scope)
        finally:
            self._busy.discard(key)

    def _resolve(self, node: ast.AST, scope: _Scope) -> set[str]:
        out: set[str] = set()
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            out = {node.value}
        elif isinstance(node, ast.Name):
            out = {scope.home.rel} if node.id == "__file__" else self._named(node, scope)
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            out = self._join(node.left, [node.right], scope)
        elif isinstance(node, ast.IfExp):
            out = self._paths(node.body, scope) | self._paths(node.orelse, scope)
        elif isinstance(node, ast.BoolOp):
            out = {path for value in node.values for path in self._paths(value, scope)}
        elif isinstance(node, ast.Attribute):
            out = self._attribute(node, scope)
        elif isinstance(node, ast.Subscript):
            parents, index = node.value, node.slice
            if (isinstance(parents, ast.Attribute) and parents.attr == "parents"
                    and isinstance(index, ast.Constant) and isinstance(index.value, int)):
                out = _above(self._paths(parents.value, scope), index.value + 1)
        elif isinstance(node, ast.Call):
            out = self._called(node, scope)
        return out

    def _named(self, node: ast.Name | ast.Attribute, scope: _Scope) -> set[str]:
        return {path for value, at, steps in self._bindings(node, scope)
                for item, where in self._elements(value, at, steps)
                for path in self._paths(item, where)}

    def _attribute(self, node: ast.Attribute, scope: _Scope) -> set[str]:
        if node.attr == "parent":
            return _above(self._paths(node.value, scope))
        if isinstance(node.value, ast.Name) and node.value.id in {"self", "cls"}:
            return self._named(ast.Name(node.attr), scope)  # a class body binds in the scope around it
        if node.attr == "__file__" and (path := self._module_of(node.value, scope)):
            return {path}
        return self._named(node, scope)

    def _join(self, base: ast.AST, parts: list[ast.expr], scope: _Scope) -> set[str]:
        paths = self._paths(base, scope)
        for part in parts:
            if not paths:
                break
            tails = self._paths(part, scope) or {_ANY_DEPTH}
            paths = {path for head in paths for tail in tails if (path := _joined(head, tail)) is not None}
        return paths

    def _called(self, node: ast.Call, scope: _Scope) -> set[str]:
        name, func = _call_name(node), node.func
        out: set[str] = set()
        if name in {"cwd", "getcwd"} or (name == "Path" and not node.args):
            out = {"."}  # every suite run starts at the repo root
        elif isinstance(func, ast.Name) and name in scope.home.functions:
            out = {path for inner in scope.home.functions[name] for value, at, _ in inner.bound.get(_RETURNS, ())
                   for path in self._paths(value, at)}
        elif name in _PATH_WRAPPERS and node.args:
            out = self._join(node.args[0], node.args[1:], scope)
        elif name == "dirname" and node.args:
            out = _above(self._paths(node.args[0], scope))
        elif isinstance(func, ast.Attribute):
            if name in _SAME_PATH_METHODS:
                out = self._paths(func.value, scope)
            elif name == "joinpath":
                out = self._join(func.value, node.args, scope)
            elif name == "join" and node.args and ast.unparse(func.value).endswith("path"):
                out = self._join(node.args[0], node.args[1:], scope)
            elif name in _PATH_WALKS:
                out = {root for root, _pattern in self._walked(node, scope)}
        return out

    # ---- the walks ----

    def _walked(self, call: ast.Call, scope: _Scope) -> set[DiskWalk]:
        """List the disk walks this call makes; empty when it is not one."""
        name, func = _call_name(call), call.func
        owner = func.value if isinstance(func, ast.Attribute) else None
        owner_name = owner.id if isinstance(owner, ast.Name) else ""
        roots: set[str] = set()
        patterns = {_ANY_DEPTH}
        if name in _OS_WALKS and (owner is None or owner_name == "os"):
            # A bare `walk(x)` is os.walk only if the module does not define it.
            if name not in scope.home.functions:
                roots = self._paths(call.args[0], scope) if call.args else {"."}
        elif name in {"glob", "iglob"} and (owner is None or owner_name == "glob"):
            if call.args:
                roots, patterns = {"."}, self._paths(call.args[0], scope)
        elif owner is not None and name in _PATH_WALKS:
            roots = self._paths(owner, scope)
            if name in {"glob", "rglob"}:
                patterns = (self._paths(call.args[0], scope) if call.args else set()) or {_ANY_DEPTH}
                if name == "rglob":
                    patterns = {f"{_ANY_DEPTH}/{pattern}" for pattern in patterns}
        return {(root, pattern) for path in roots if (root := _joined("", path)) is not None
                for pattern in patterns if _joined("", pattern) is not None}

    def all(self) -> frozenset[DiskWalk]:
        return frozenset(walk for call, scope in self.calls for walk in self._walked(call, scope))


def _unread(_rel: str) -> str | None:
    return None


# Many test modules import one defining module, so it is parsed once per reader.
@functools.cache
def _imported_module(rel: str, tracked: frozenset[str], read_text: _Reader) -> _DiskWalks | None:
    try:
        return _DiskWalks(ast.parse(read_text(rel) or ""), rel, tracked, read_text)
    except (SyntaxError, ValueError):
        return None


# `read_text` reads the tracked modules the test module imports a root from.
def disk_walks(source: str, rel: str, tracked: frozenset[str],
               read_text: _Reader = _unread) -> frozenset[DiskWalk]:
    """List the walks of the repo tree the test module `rel` makes on disk."""
    if not any(spelling in source for spelling in _DISK_WALK_SPELLINGS):
        return frozenset()
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return frozenset()  # pytest cannot import it, so it can guard nothing
    return _DiskWalks(tree, rel, tracked, read_text).all()


def _glob_match(pattern: list[str], parts: list[str]) -> bool:
    if not pattern:
        return not parts
    if pattern[0] == _ANY_DEPTH:
        if len(pattern) == 1:
            return bool(parts)
        return any(_glob_match(pattern[1:], parts[i:]) for i in range(len(parts)))
    return bool(parts) and fnmatch.fnmatchcase(parts[0], pattern[0]) and _glob_match(pattern[1:], parts[1:])


def walk_covers(walk: DiskWalk, path: str) -> bool:
    """Say whether a walk reaches `path`, which may be new or deleted."""
    steps = [step for step in "/".join(walk).replace("\\", "/").split("/") if step not in {"", "."}]
    return _glob_match(steps, path.split("/"))


def disk_walk_reason(walks: Iterable[DiskWalk], changed: Iterable[str]) -> str | None:
    """Give the disk walk that ties a module to this push, or None."""
    changed = list(changed)
    for root, pattern in sorted(walks):
        if any(walk_covers((root, pattern), path) for path in changed):
            return f"walks {root or 'the repo root'} on disk ({pattern})"
    return None


def _names_tree(literals: Iterable[str], tree: str) -> bool:
    for raw_lit in literals:
        lit = _norm(raw_lit)
        if lit == tree or lit.startswith(tree + "/"):
            return True
    return False


def select_impacted(changed: Iterable[str], tracked: Iterable[str],
                    read_text: Callable[[str], Optional[str]]) -> Selection:
    """Map changed paths to test modules. Pure: git and disk come in as data."""
    changed = sorted({_norm(p) for p in changed if p and p.strip()})
    tracked = [_norm(p) for p in tracked]
    if len(changed) > MAX_CHANGED_PATHS:
        return Selection(MODE_FULL, detail=(
            f"{len(changed)} changed paths is over MAX_CHANGED_PATHS={MAX_CHANGED_PATHS} - "
            "a batch landing runs the batch suite"))
    for path in changed:
        why = full_trigger_reason(path)
        if why:
            return Selection(MODE_FULL, detail=f"{path}: {why}")
    relevant = [p for p in changed if not p.lower().endswith(".md")]
    if not relevant:
        return Selection(MODE_NONE, detail="no non-.md path changed (docs-guards.yml owns .md)")

    tracked_set = frozenset(tracked)
    top_with_py = {p.split("/", 1)[0] for p in tracked if "/" in p and p.endswith(".py")}
    asset_trees = frozenset(p.split("/", 1)[0] for p in tracked if "/" in p) - top_with_py

    reasons: Dict[str, List[str]] = {}
    for path in relevant:
        if is_test_module(path) and path in tracked_set:
            reasons.setdefault(path, []).append("changed test module")

    text_needles: Dict[str, _TextNeedle] = {}
    tree_needles: Dict[str, str] = {}
    for path in relevant:
        text, trees = _needles_for(path, asset_trees)
        for needle in text:
            text_needles.setdefault(needle.label, needle)
        for tree in trees:
            tree_needles.setdefault(f"names the {tree}/ tree", tree)
    any_python = any(p.endswith(".py") for p in relevant)

    for mod in (p for p in tracked if is_test_module(p)):
        source = read_text(mod)
        if source is None:
            continue
        walks = (index_walker_reason(source) if any_python else None,
                 disk_walk_reason(disk_walks(source, mod, tracked_set, read_text), relevant))
        for walk in walks:
            if walk:
                reasons.setdefault(mod, []).append(walk)
        words = set(re.findall(r"\w+", source))
        for label, needle in text_needles.items():
            if needle.words <= words and needle.pattern.search(source):
                reasons.setdefault(mod, []).append(label)
        if tree_needles:
            literals = None
            for label, tree in tree_needles.items():
                if not set(re.findall(r"\w+", tree)) <= words:
                    continue
                if literals is None:
                    literals = _string_literals(source)
                if _names_tree(literals, tree):
                    reasons.setdefault(mod, []).append(label)

    selected = sorted(reasons)
    if len(selected) > MAX_SELECTED_MODULES:
        return Selection(MODE_FULL, detail=(
            f"{len(selected)} selected test modules is over MAX_SELECTED_MODULES="
            f"{MAX_SELECTED_MODULES} - a slice that wide outruns the 75 min slice step (RM-1386)"))
    detail = f"{len(relevant)} changed path(s) -> {len(selected)} test module(s)"
    return Selection(MODE_SLICE if selected else MODE_NONE, selected,
                     {m: reasons[m] for m in selected}, detail)


# ---------------------------------------------------------------------------
# git and disk
# ---------------------------------------------------------------------------

def _git() -> str:
    git = shutil.which("git")
    if git is None:
        raise RuntimeError("git is not on PATH - the push range is unresolvable without it")
    return git


# RM-830: git writes path names as UTF-8 bytes whatever the console code page,
# and C-quotes a name holding a byte over 0x7F unless asked for -z. Every path
# read here is -z and decoded UTF-8, never through the locale (cp1252 has no
# 0x81, so a reader thread faulted and stdout came back None).
_PATH_TEXT = {"text": True, "encoding": "utf-8", "errors": "replace"}
# S144-P-335: no console window for a git child (a CI selector can run under a
# windowless parent); 0 off Windows, where the flag does not exist.
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0


def git_tracked(root: Path) -> List[str]:
    out = subprocess.run([_git(), "ls-files", "-z"], cwd=str(root), capture_output=True,
                         timeout=300, check=True, creationflags=_NO_WINDOW,
                         **_PATH_TEXT).stdout
    return [_norm(p) for p in out.split("\0") if p]


def disk_reader(root: Path) -> Callable[[str], Optional[str]]:
    def read(rel: str) -> Optional[str]:
        try:
            return (root / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None
    return read


def changed_paths(root: Path, base: str, head: str) -> Optional[List[str]]:
    """Paths changed between `base` and `head`, or None when the range cannot
    be resolved (no base, the all-zero base of a new ref, a base this clone
    does not hold) - which the caller escalates to the full suite."""
    base, head = (base or "").strip(), (head or "").strip()
    if not base or not head or _ZERO_SHA.match(base):
        return None
    git = _git()
    for ref in (base, head):
        probe = subprocess.run([git, "cat-file", "-e", f"{ref}^{{commit}}"], cwd=str(root),
                               capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=60, check=False,
                               creationflags=_NO_WINDOW)
        if probe.returncode != 0:
            return None
    diff = subprocess.run([git, "diff", "--name-only", "-z", "--no-renames", base, head],
                          cwd=str(root), capture_output=True, timeout=300, creationflags=_NO_WINDOW,
                          check=False, **_PATH_TEXT)
    if diff.returncode != 0:
        return None
    return [_norm(p) for p in diff.stdout.split("\0") if p.strip()]


def _write(path: Optional[str], text: str, *, append: bool = False) -> None:
    if not path:
        return
    with Path(path).open(mode="a" if append else "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", default=str(REPO_ROOT), help="repo root")
    parser.add_argument("--base", default="", help="push base sha (github.event.before)")
    parser.add_argument("--head", default="", help="push head sha (GITHUB_SHA)")
    parser.add_argument("--paths", nargs="*", default=None,
                        help="changed paths given directly instead of a git range")
    parser.add_argument("--out", default=None, help="write the selected modules here, one per line")
    parser.add_argument("--github-output", default=None, help="append mode= and count= here")
    parser.add_argument("--explain", action="store_true", help="print each module with its reasons")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    if args.paths is not None:
        changed: Optional[List[str]] = list(args.paths)
    else:
        changed = changed_paths(root, args.base, args.head)
    if changed is None:
        result = Selection(MODE_FULL, detail=(
            f"push range {args.base or '<none>'}..{args.head or '<none>'} is not resolvable "
            "(new ref, force push or missing history) - running the full dual suite"))
    else:
        result = select_impacted(changed, git_tracked(root), disk_reader(root))

    _write(args.out, "".join(m + "\n" for m in result.modules) if result.mode == MODE_SLICE else "")
    _write(args.github_output, f"mode={result.mode}\ncount={len(result.modules)}\n", append=True)
    print(f"ci_impact_selector: mode={result.mode} - {result.detail}")
    if changed is not None and args.explain:
        for path in sorted(set(changed)):
            print(f"  changed: {path}")
    if args.explain:
        for mod in result.modules:
            print(f"  {mod}\t{'; '.join(result.reasons.get(mod, []))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
