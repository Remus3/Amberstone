r"""No test method sits in a class pytest never collects (S144-P-1084).

A ``test_*`` method only runs if pytest collects its class, and three class shapes are dropped with no failure:

- a class whose name does not start with ``Test`` and is not a ``unittest.TestCase`` subclass. Measured 2026-12-13
  on pytest 9.2.0: ``class Plain: def test_a(self): assert False`` is skipped with NO output at all - not even a
  warning - so a module that also holds a real test reports ``1 passed``;
- a ``Test*`` class that defines (or inherits from a local plain base) ``__init__`` or ``__new__``, or is a
  ``@dataclass`` (which generates ``__init__``). pytest 9.2.0 reports only ``PytestCollectionWarning: cannot collect
  test class 'TestD' because it has a __init__ constructor`` and this repo's ``pytest.ini`` sets no
  ``filterwarnings`` that would make it an error;
- a mixin holding test methods that no collected class inherits (a ``_CacheBoundMixin`` whose consumer was renamed
  or deleted): its tests silently stop running.

pytest 9.2.0 already FAILS the two sibling shapes, so they need no guard: a generator test (``yield`` in a test body)
is a collection error, and an ``async def`` test without an async plugin fails.

The rule, read off the AST of every tracked test module (same scope as S144-P-1082: ``test_*.py`` / ``*_test.py``
under ``tests/`` or any ``*/tests/`` tree), for each MODULE-LEVEL class that holds at least one method named
``test*`` (fixtures excluded): the class must be REACHED, where

- a class with any base that is not ``object`` and not a class defined in the same module (``unittest.TestCase``,
  an imported helper base) is taken as collected - the scanner cannot see an imported base, and every such base in
  the tree today is a ``TestCase`` chain;
- a class whose ``__test__`` is set to ``True`` in its body is collected, one set to ``False`` in its OWN body is an
  intentional opt-out and is quiet; a ``__test__`` inherited from a local base decides collection the same way, so a
  ``TestSub(_Abstract)`` that holds tests but never resets the base's ``__test__ = False`` is reported (measured
  2026-12-13 on pytest 9.2.0: such a subclass runs nothing and reports nothing);
- otherwise (only ``object`` and local plain bases) it is collected only if its name starts with ``Test``, it is not
  a ``@dataclass``, and neither it nor a local base defines ``__init__`` or ``__new__``;
- a class is reached if it is collected or some local class that lists it as a base is reached (the mixin case,
  through any number of intermediate plain classes).

Nested classes (S144-P-1085). Measured 2026-12-13 on pytest 9.2.0: a ``Test*`` class nested in a collected plain
pytest class runs, at any depth, and so does a nested ``unittest.TestCase`` subclass or one with ``__test__ = True``;
a nested class is DROPPED with no output when its name is not ``Test*``, when its parent is a ``unittest.TestCase``
(pytest's unittest collector loads test methods only) or a class pytest never collects, and with only a warning when
it has a constructor. So a class nested in another class's body is reached only if every enclosing class is a reached
plain pytest class (no base named ``*TestCase`` in its local chain) and it is itself collected by the module-level
rules above. A module-level mixin counts as reached through its consumers, so a nested class in a mixin that only a
``TestCase`` consumes is not reported (a known gap; the tree has no nested test class at all). A ``Test*`` class
defined inside a function or method is never collected and is reported; a function-local class with another name
that has a ``test*`` method is taken as a stub (``def test_connection`` on a fake client) and stays quiet.

Measured 2026-12-13 over every tracked test module: zero nested or function-local classes hold a ``test*`` method;
eleven mixins hold test methods (``_CacheBoundMixin`` x5, ``_ModeContract`` x5,
``_PoolFilteringRankerNoteMixin``) and every one is inherited by a ``unittest.TestCase`` subclass in its own module;
zero offenders. ``_BASELINE`` is EMPTY and stays empty; ``test_scanner_is_live`` proves each shape is reported and
each legal spelling is quiet, so an empty tree result is a claim about the tree and not about the pattern.
"""
from __future__ import annotations

import ast

from tests._census_doc_counts import beyond_kept, local_counts, running_counts, stale_counts
from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

# file -> ((class name, line), ...). Empty: the tree has no offender.
_BASELINE: dict[str, tuple[tuple[str, int], ...]] = {}


def _is_test_module(rel: str) -> bool:
    if not (rel.startswith("tests/") or "/tests/" in rel):
        return False
    name = rel.rsplit("/", 1)[-1]
    return name.startswith("test_") or name.endswith("_test.py")


def _last_name(node: ast.expr) -> str:
    target = node.func if isinstance(node, ast.Call) else node
    return ast.unparse(target).rsplit(".", 1)[-1]


def _methods(cls: ast.ClassDef) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
    return [n for n in cls.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]


def _has_own_tests(cls: ast.ClassDef) -> bool:
    return any(fn.name.startswith("test") and not any(_last_name(d) == "fixture" for d in fn.decorator_list)
               for fn in _methods(cls))


def _dunder_test(cls: ast.ClassDef) -> bool | None:
    """The literal ``__test__ = True / False`` set in the class body, else None."""
    for node in cls.body:
        if (isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant)
                and isinstance(node.value.value, bool)
                and any(isinstance(t, ast.Name) and t.id == "__test__" for t in node.targets)):
            return node.value.value
    return None


class _Module:
    def __init__(self, tree: ast.Module) -> None:
        self.classes = {n.name: n for n in tree.body if isinstance(n, ast.ClassDef)}

    def _local_bases(self, cls: ast.ClassDef) -> list[ast.ClassDef]:
        return [self.classes[b.id] for b in cls.bases if isinstance(b, ast.Name) and b.id in self.classes]

    def _external(self, cls: ast.ClassDef, seen: frozenset[str] = frozenset()) -> bool:
        """True if some base, directly or through a local base, is neither ``object`` nor a local class."""
        for b in cls.bases:
            if isinstance(b, ast.Name) and b.id == "object":
                continue
            if isinstance(b, ast.Name) and b.id in self.classes:
                if b.id not in seen and self._external(self.classes[b.id], seen | {cls.name}):
                    return True
                continue
            return True
        return False

    def _has_ctor(self, cls: ast.ClassDef, seen: frozenset[str] = frozenset()) -> bool:
        if any(fn.name in ("__init__", "__new__") for fn in _methods(cls)):
            return True
        if any(_last_name(d) == "dataclass" for d in cls.decorator_list):
            return True
        return any(b.name not in seen and self._has_ctor(b, seen | {cls.name}) for b in self._local_bases(cls))

    def _resolved_dunder_test(self, cls: ast.ClassDef, seen: frozenset[str] = frozenset()) -> bool | None:
        """``__test__`` as the class sees it: its own body first, then its local bases in order."""
        own = _dunder_test(cls)
        if own is not None:
            return own
        for base in self._local_bases(cls):
            if base.name not in seen:
                found = self._resolved_dunder_test(base, seen | {cls.name})
                if found is not None:
                    return found
        return None

    def collected(self, cls: ast.ClassDef) -> bool:
        flag = self._resolved_dunder_test(cls)
        if flag is not None:
            return flag
        if self._external(cls):
            return True
        return cls.name.startswith("Test") and not self._has_ctor(cls)

    def reached(self, cls: ast.ClassDef, seen: frozenset[str] = frozenset()) -> bool:
        if self.collected(cls):
            return True
        for sub in self.classes.values():
            if sub.name in seen or sub.name == cls.name:
                continue
            if any(isinstance(b, ast.Name) and b.id == cls.name for b in sub.bases) and self.reached(
                    sub, seen | {cls.name}):
                return True
        return False

    def unittest_chain(self, cls: ast.ClassDef, seen: frozenset[str] = frozenset()) -> bool:
        """True if a base named ``*TestCase``, directly or through a local base, makes this a unittest class."""
        if any(_last_name(b).endswith("TestCase") for b in cls.bases):
            return True
        return any(b.name not in seen and self.unittest_chain(b, seen | {cls.name}) for b in self._local_bases(cls))


def _reportable(cls: ast.ClassDef) -> bool:
    return _has_own_tests(cls) and _dunder_test(cls) is not False


def _nested_hits(mod: _Module, parent: ast.ClassDef, prefix: str, parent_runs: bool) -> list[tuple[str, int]]:
    """Classes nested in ``parent``'s body: one runs only if pytest walks its parent as a plain pytest class
    (never a unittest one) and collects it by the module-level rules."""
    out: list[tuple[str, int]] = []
    for child in parent.body:
        if not isinstance(child, ast.ClassDef):
            continue
        runs = parent_runs and mod.collected(child)
        name = f"{prefix}.{child.name}"
        if _reportable(child) and not runs:
            out.append((name, child.lineno))
        out.extend(_nested_hits(mod, child, name, runs and not mod.unittest_chain(child)))
    return out


def _function_local_hits(tree: ast.Module) -> set[tuple[str, int]]:
    """``Test*`` classes defined anywhere inside a function or method: pytest never collects them."""
    out: set[tuple[str, int]] = set()
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for node in ast.walk(fn):
            if isinstance(node, ast.ClassDef) and node.name.startswith("Test") and _reportable(node):
                out.add((f"{fn.name}.<locals>.{node.name}", node.lineno))
    return out


def scan_source(src: str) -> list[tuple[str, int]]:
    """(class name, line) for every class whose own test methods pytest never runs: module-level, nested in a
    class, or a ``Test*`` class defined inside a function."""
    tree = ast.parse(src)
    mod = _Module(tree)
    hits = [(c.name, c.lineno) for c in mod.classes.values() if _reportable(c) and not mod.reached(c)]
    for c in mod.classes.values():
        hits.extend(_nested_hits(mod, c, c.name, mod.reached(c) and not mod.unittest_chain(c)))
    hits.extend(_function_local_hits(tree))
    return sorted(set(hits))


def _tree_hits() -> tuple[dict[str, tuple[tuple[str, int], ...]], int]:
    out: dict[str, tuple[tuple[str, int], ...]] = {}
    scanned = 0
    for path in repo_files(REPO_ROOT, ("*.py",)):
        rel = relative_posix(path)
        if not _is_test_module(rel):
            continue
        scanned += 1
        hits = scan_source(path.read_text(encoding="utf-8"))
        if hits:
            out[rel] = tuple(hits)
    return out, scanned


def test_no_test_method_in_an_uncollected_class():
    out, scanned = _tree_hits()
    assert scanned > 500, f"walker reached only {scanned} test modules - an empty walk reads as clean"
    assert out == _BASELINE


def test_scope_names_test_modules_only():
    assert _is_test_module("tests/test_x.py")
    assert _is_test_module("agents/daemon_slayer/tests/test_x.py")
    assert _is_test_module("oss/win32_atomic_io/tests/x_test.py")
    assert not _is_test_module("tests/_repo_walk.py")
    assert not _is_test_module("tests/conftest.py")
    assert not _is_test_module("tools/test_like_name.py")


def test_scanner_is_live():
    flagged = {
        "plain class": "class Checks:\n    def test_a(self):\n        assert x\n",
        "object base": "class Checks(object):\n    def test_a(self):\n        assert x\n",
        "Test class with __init__": "class TestA:\n    def __init__(self):\n        pass\n"
                                    "    def test_a(self):\n        assert x\n",
        "Test class with __new__": "class TestA:\n    def __new__(cls):\n        return cls\n"
                                   "    def test_a(self):\n        assert x\n",
        "dataclass Test class": "@dataclass\nclass TestA:\n    def test_a(self):\n        assert x\n",
        "dataclass call form": "@dataclasses.dataclass(frozen=True)\nclass TestA:\n"
                               "    def test_a(self):\n        assert x\n",
        "inherited ctor": "class _B:\n    def __init__(self):\n        pass\n"
                          "class TestA(_B):\n    def test_a(self):\n        assert x\n",
        "async test": "class Checks:\n    async def test_a(self):\n        assert x\n",
        "orphan mixin": "class _Mix:\n    def test_a(self):\n        assert x\n"
                        "class T(unittest.TestCase):\n    def test_b(self):\n        assert y\n",
        "mixin consumed by a plain class only": "class _Mix:\n    def test_a(self):\n        assert x\n"
                                                "class Holder(_Mix):\n    pass\n",
        "mixin consumed by a Test class with ctor": "class _Mix:\n    def test_a(self):\n        assert x\n"
                                                    "class TestA(_Mix):\n    def __init__(self):\n"
                                                    "        pass\n",
        "inherited dunder test False": "class _Abstract:\n    __test__ = False\n"
                                       "class TestSub(_Abstract):\n    def test_a(self):\n        assert x\n",
        "plain class nested in a Test class": "class TestA:\n    class Inner:\n"
                                              "        def test_a(self):\n            assert x\n",
        "Test class with ctor nested in a Test class": "class TestA:\n    class TestB:\n"
                                                       "        def __init__(self):\n            pass\n"
                                                       "        def test_a(self):\n            assert x\n",
        "Test class nested in a TestCase": "class Checks(unittest.TestCase):\n    class TestB:\n"
                                           "        def test_a(self):\n            assert x\n",
        "Test class nested in a local TestCase chain": "class _Base(unittest.TestCase):\n    pass\n"
                                                       "class Checks(_Base):\n    class TestB:\n"
                                                       "        def test_a(self):\n            assert x\n",
        "Test class nested in a plain class": "class Holder:\n    class TestB:\n"
                                              "        def test_a(self):\n            assert x\n",
        "Test class two levels under a plain class": "class TestA:\n    class Inner:\n        class TestC:\n"
                                                     "            def test_a(self):\n                assert x\n",
        "Test class in a function": "def test_a():\n    class TestH:\n        def test_b(self):\n"
                                    "            assert x\n    assert TestH\n",
        "Test class in a method": "class TestA:\n    def test_a(self):\n        class TestH:\n"
                                  "            def test_b(self):\n                assert x\n        assert TestH\n",
    }
    for label, src in flagged.items():
        assert scan_source(src), label
    quiet = {
        "Test class": "class TestA:\n    def test_a(self):\n        assert x\n",
        "TestCase any name": "class Checks(unittest.TestCase):\n    def test_a(self):\n        assert x\n",
        "bare TestCase import": "class Checks(TestCase):\n    def test_a(self):\n        assert x\n",
        "TestCase with __init__": "class Checks(unittest.TestCase):\n    def __init__(self, *a):\n"
                                  "        super().__init__(*a)\n    def test_a(self):\n        assert x\n",
        "mixin into TestCase": "class _Mix:\n    def test_a(self):\n        assert x\n"
                               "class Checks(_Mix, unittest.TestCase):\n    pass\n",
        "mixin into Test class": "class _Mix:\n    def test_a(self):\n        assert x\n"
                                 "class TestA(_Mix):\n    pass\n",
        "mixin through an intermediate": "class _Mix:\n    def test_a(self):\n        assert x\n"
                                         "class _Mid(_Mix):\n    pass\n"
                                         "class Checks(_Mid, unittest.TestCase):\n    pass\n",
        "local TestCase base": "class _Base(unittest.TestCase):\n    pass\n"
                               "class Checks(_Base):\n    def test_a(self):\n        assert x\n",
        "dunder test False": "class _Abstract:\n    __test__ = False\n    def test_a(self):\n        assert x\n",
        "subclass resets dunder test": "class _Abstract:\n    __test__ = False\n"
                                       "    def test_a(self):\n        assert x\n"
                                       "class TestSub(_Abstract):\n    __test__ = True\n",
        "dunder test True": "class Checks:\n    __test__ = True\n    def test_a(self):\n        assert x\n",
        "no test methods": "class Helper:\n    def check(self):\n        return 1\n",
        "fixture method only": "class Helper:\n    @pytest.fixture\n    def test_data(self):\n        return 1\n",
        "module function": "def test_a():\n    assert x\n",
        "class in a function": "def test_a():\n    class H:\n        def test_b(self):\n            pass\n"
                               "    assert H\n",
        "Test class nested in a Test class": "class TestA:\n    class TestB:\n"
                                             "        def test_a(self):\n            assert x\n",
        "nested dunder test True": "class TestA:\n    class Inner:\n        __test__ = True\n"
                                   "        def test_a(self):\n            assert x\n",
        "nested dunder test False": "class TestA:\n    class TestB:\n        __test__ = False\n"
                                    "        def test_a(self):\n            assert x\n",
        "nested TestCase in a Test class": "class TestA:\n    class Inner(unittest.TestCase):\n"
                                           "        def test_a(self):\n            assert x\n",
        "Test class nested two levels": "class TestA:\n    class TestB:\n        class TestC:\n"
                                        "            def test_a(self):\n                assert x\n",
        "nested helper without tests": "class Checks(unittest.TestCase):\n    class Stub:\n"
                                       "        def check(self):\n            return 1\n",
        "function-local Test class opting out": "def test_a():\n    class TestH:\n        __test__ = False\n"
                                                "        def test_b(self):\n            pass\n    assert TestH\n",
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
