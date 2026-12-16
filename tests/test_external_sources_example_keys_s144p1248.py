"""S144-P-1248 - config/external_sources.example.json declares exactly the keys the code reads.

``config/external_sources.json`` is gitignored and per-install; the tracked
``config/external_sources.example.json`` is the only place an operator learns which keys exist
and what shape each takes. ``core/external_sources.py`` reads any key it is asked for, so a
caller that reads a key the template does not ship, or a template key no caller reads, goes
unreported: the operator fills in a key nothing reads, or never learns of one that is read.
Nothing tied the two together.

Measured 2026-12-16 on lane/repo (AST census below). Four modules import the reader, all as
``from core import external_sources``, and read seven keys:

- ``lib/scrapers/site_b.py`` / ``lib/scrapers/site_d.py``: ``site_b_base_url`` /
  ``site_d_base_url`` through ``value()``; both carry an inert placeholder in ``_INERT``.
- ``scripts/data_pipeline.py`` ``cmd_aram_builds``: ``aram_tier_table`` through ``value()``.
- ``scripts/fetch_external_tft_meta.py``: ``tft_meta_graphql`` through ``value()``,
  ``tft_meta_data_urls`` through ``values()``, and ``tft_meta_origin`` / ``tft_meta_referer``
  through ``value(key)`` inside ``_headers``' loop over a literal tuple of pairs.

The template ships the same seven, each a string where it is read by ``value()`` and a list
where it is read by ``values()``, and its ``_doc`` names all seven. They agreed; this pins it.

Rules pinned: read keys == template keys (both directions); a ``value()`` key ships a string, a
``values()`` key a list, and no key is read both ways; every ``_INERT`` placeholder key is a
``value()`` key the template ships; every key is a lower-case identifier (its env override is
``RC_EXTERNAL_<KEY>``) and is named in ``_doc``.

Scanner scope: tracked ``*.py`` outside ``tests/`` (``tests/_repo_walk``). A read is a call
``external_sources.value(<arg>)`` / ``external_sources.values(<arg>)``; ``<arg>`` is a string
constant, or a name bound by an enclosing ``for`` over a literal tuple / list of literal tuples
(resolved to the constants at that position). Any other argument is UNRESOLVED and fails the
census rather than going unseen. Every import of the module must be the unaliased
``from core import external_sources``, so an aliased or ``import core.external_sources`` reader
fails too. Named blind spots (none in the tree, measured 2026-12-16): a re-binding
(``es = external_sources``), a dotted read through ``import core``
(``core.external_sources.value(...)``) and a ``getattr(external_sources, "value")`` read.
"""

from __future__ import annotations

import ast
import json
import re

import pytest

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

_EXAMPLE = "config/external_sources.example.json"
_MODULE = "core/external_sources.py"
_KEY_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_READERS = ("value", "values")

# Measured 2026-12-16: the four modules that read keys, and the seven keys.
_EXPECTED_READER_FILES = frozenset({
    "lib/scrapers/site_b.py",
    "lib/scrapers/site_d.py",
    "scripts/data_pipeline.py",
    "scripts/fetch_external_tft_meta.py",
})
_LOOP_RESOLVED = frozenset({"tft_meta_origin", "tft_meta_referer"})


def _loop_bindings(for_node: ast.For) -> dict[str, list[str]]:
    """Names a ``for`` binds to string constants, when its iter is a literal tuple of tuples."""
    target = for_node.target
    names = [target] if isinstance(target, ast.Name) else (
        list(target.elts) if isinstance(target, ast.Tuple) else [])
    it = for_node.iter
    if not isinstance(it, (ast.Tuple, ast.List)) or not it.elts:
        return {}
    out: dict[str, list[str]] = {}
    for pos, name in enumerate(names):
        if not isinstance(name, ast.Name):
            continue
        vals: list[str] = []
        for row in it.elts:
            if isinstance(target, ast.Name):
                elt = row
            elif isinstance(row, (ast.Tuple, ast.List)) and len(row.elts) == len(names):
                elt = row.elts[pos]
            else:
                return {}
            if not (isinstance(elt, ast.Constant) and isinstance(elt.value, str)):
                vals = []
                break
            vals.append(elt.value)
        if vals:
            out[name.id] = vals
    return out


def scan_source(src: str, rel: str = "<src>"):
    """Return (reads, unresolved, bad_imports) for one module's source.

    reads: list of (rel, reader, key); unresolved: list of (rel, lineno);
    bad_imports: list of (rel, lineno, text).
    """
    tree = ast.parse(src)
    reads: list[tuple[str, str, str]] = []
    unresolved: list[tuple[str, int]] = []
    bad_imports: list[tuple[str, int, str]] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.module == "core.external_sources":
                bad_imports.append((rel, node.lineno, "from core.external_sources import ..."))
            elif node.module == "core":
                bad_imports.extend(
                    (rel, node.lineno, f"as {alias.asname}") for alias in node.names
                    if alias.name == "external_sources"
                    and alias.asname not in {None, "external_sources"})
        elif isinstance(node, ast.Import):
            bad_imports.extend(
                (rel, node.lineno, "import core.external_sources") for alias in node.names
                if alias.name == "core.external_sources")

    def visit(node: ast.AST, scope: dict[str, list[str]]) -> None:
        if isinstance(node, ast.For):
            inner = {**scope, **_loop_bindings(node)}
            visit(node.iter, scope)
            for child in node.body + node.orelse:
                visit(child, inner)
            return
        if isinstance(node, ast.Call):
            fn = node.func
            if (isinstance(fn, ast.Attribute) and fn.attr in _READERS
                    and isinstance(fn.value, ast.Name) and fn.value.id == "external_sources"):
                arg = node.args[0] if node.args else None
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    reads.append((rel, fn.attr, arg.value))
                elif isinstance(arg, ast.Name) and arg.id in scope:
                    reads.extend((rel, fn.attr, k) for k in scope[arg.id])
                else:
                    unresolved.append((rel, node.lineno))
        for child in ast.iter_child_nodes(node):
            visit(child, scope)

    visit(tree, {})
    return reads, unresolved, bad_imports


@pytest.fixture(scope="module")
def census():
    reads: list[tuple[str, str, str]] = []
    unresolved: list[tuple[str, int]] = []
    bad_imports: list[tuple[str, int, str]] = []
    for path in repo_files():
        rel = relative_posix(path)
        if rel.startswith("tests/") or "/tests/" in rel or rel == _MODULE:
            continue
        src = path.read_text(encoding="utf-8")
        if "external_sources" not in src:
            continue
        r, u, b = scan_source(src, rel)
        reads += r
        unresolved += u
        bad_imports += b
    return reads, unresolved, bad_imports


@pytest.fixture(scope="module")
def example() -> dict:
    data = json.loads((REPO_ROOT / _EXAMPLE).read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def _keys(example: dict) -> dict:
    return {k: v for k, v in example.items() if not k.startswith("_")}


def _inert_keys() -> set[str]:
    tree = ast.parse((REPO_ROOT / _MODULE).read_text(encoding="utf-8"))
    for node in tree.body:
        target = node.target if isinstance(node, ast.AnnAssign) else (
            node.targets[0] if isinstance(node, ast.Assign) and len(node.targets) == 1 else None)
        if isinstance(target, ast.Name) and target.id == "_INERT" and isinstance(node.value, ast.Dict):
            return {k.value for k in node.value.keys if isinstance(k, ast.Constant)}
    raise AssertionError(f"{_MODULE} has no module-level _INERT dict literal")


# --- the census is not vacuous ----------------------------------------------------------


def test_census_sees_every_reader_and_the_loop_resolved_keys(census):
    reads, _, _ = census
    files = {rel for rel, _, _ in reads}
    assert files == _EXPECTED_READER_FILES, files
    keys = {k for _, _, k in reads}
    assert keys >= _LOOP_RESOLVED, "the _headers loop over a literal tuple was not resolved"


def test_no_unresolved_read_and_no_aliased_import(census):
    _, unresolved, bad_imports = census
    assert unresolved == [], f"a read whose key the census cannot resolve: {unresolved}"
    assert bad_imports == [], f"import core.external_sources unaliased via `from core`: {bad_imports}"


# --- the template matches the readers ---------------------------------------------------


def test_read_keys_equal_template_keys(census, example):
    reads, _, _ = census
    read = {k for _, _, k in reads}
    shipped = set(_keys(example))
    assert read - shipped == set(), f"read but not in {_EXAMPLE}: {sorted(read - shipped)}"
    assert shipped - read == set(), f"in {_EXAMPLE} but read by nothing: {sorted(shipped - read)}"


def test_template_shape_matches_reader(census, example):
    reads, _, _ = census
    by_key: dict[str, set[str]] = {}
    for _, reader, key in reads:
        by_key.setdefault(key, set()).add(reader)
    shipped = _keys(example)
    both = sorted(k for k, r in by_key.items() if len(r) > 1)
    assert both == [], f"read through both value() and values(): {both}"
    wrong = []
    for key, readers in by_key.items():
        want = list if readers == {"values"} else str
        if key in shipped and not isinstance(shipped[key], want):
            wrong.append((key, type(shipped[key]).__name__, want.__name__))
    assert wrong == [], f"template value shape does not match its reader: {wrong}"


def test_inert_placeholders_are_value_keys_the_template_ships(census, example):
    reads, _, _ = census
    value_keys = {k for _, reader, k in reads if reader == "value"}
    inert = _inert_keys()
    assert inert, "_INERT is empty - the anchor below would pass vacuously"
    assert inert <= value_keys, sorted(inert - value_keys)
    assert inert <= set(_keys(example)), sorted(inert - set(_keys(example)))


def test_template_keys_are_env_safe_and_documented(example):
    doc = example.get("_doc")
    assert isinstance(doc, str)
    assert doc
    keys = _keys(example)
    assert keys
    assert [k for k in keys if not _KEY_RE.match(k)] == []
    assert [k for k in keys if k not in doc] == []
    assert [k for k in example if k.startswith("_")] == ["_doc"]


# --- the scanner itself (synthetic sources) ---------------------------------------------


def test_scanner_reads_constants_and_literal_loop_bindings():
    src = (
        "from core import external_sources\n"
        "a = external_sources.value('k_one')\n"
        "b = external_sources.values('k_list')\n"
        "for name, key in (('X', 'k_two'), ('Y', 'k_three')):\n"
        "    external_sources.value(key)\n"
    )
    reads, unresolved, bad = scan_source(src)
    assert sorted((r, k) for _, r, k in reads) == [
        ("value", "k_one"), ("value", "k_three"), ("value", "k_two"), ("values", "k_list")]
    assert unresolved == []
    assert bad == []


@pytest.mark.parametrize("call", [
    "external_sources.value(some_var)",
    "external_sources.value(f'k_{x}')",
    "external_sources.value()",
])
def test_scanner_flags_a_read_it_cannot_resolve(call):
    _, unresolved, _ = scan_source(f"from core import external_sources\n{call}\n")
    assert len(unresolved) == 1


def test_scanner_does_not_leak_a_loop_binding_outside_its_loop():
    src = (
        "from core import external_sources\n"
        "for key in ('k_a',):\n"
        "    pass\n"
        "external_sources.value(key)\n"
    )
    _, unresolved, _ = scan_source(src)
    assert len(unresolved) == 1


@pytest.mark.parametrize("imp", [
    "from core import external_sources as es",
    "import core.external_sources",
    "from core.external_sources import value",
])
def test_scanner_flags_an_import_form_it_cannot_follow(imp):
    _, _, bad = scan_source(imp + "\n")
    assert len(bad) == 1
