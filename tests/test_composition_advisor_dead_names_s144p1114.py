"""composition_advisor.py drops two never-read item sets (S144-P-1114).

A tree scan (every top-level assignment in production .py whose name occurs
once across every tracked text file) named two module constants of
``composition_advisor.py``: ``ARMOR_PEN_ITEMS`` and ``ARAM_STRONG``. Each was
its own only occurrence - no import, attribute read, getattr string,
mock.patch target or doc reached it, and the module reads its item sets only
through ``MR_ITEMS``, ``ARMOR_ITEMS``, ``LETHALITY_ITEMS``, ``MANA_ITEMS`` and
``GW_ITEMS`` (``validate_item`` / ``suggest_items``). Both arrived in the
initial commit and no commit ever added a reader (``git log -S`` on each name
returns only that commit). ``suggest_items`` names its anti-tank and ARAM
items inline, so neither set fed it.

The same module's docstring indexed an ``aram_item_priority()`` that never
existed (``git log -S "def aram_item_priority"`` is empty) and left out
``comp_context_str``, the live entry point the SR/ARAM worker calls. The
index now lists exactly the public functions.

The pin parses the module (no import), checks the two sets are no longer
bound while the five read sets stay, that no tracked code file names either
set, and that every function the docstring index names is a top-level def
of the module and every public top-level def is indexed. Markdown is not
scanned: the ledger and backlog record removals by name on purpose.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

from tests._repo_walk import REPO_ROOT, tracked_relpaths

_THIS = Path(__file__).resolve().relative_to(REPO_ROOT).as_posix()
_MODULE = "composition_advisor.py"
_DEAD = ("ARMOR_PEN_ITEMS", "ARAM_STRONG")
_KEPT = ("MR_ITEMS", "ARMOR_ITEMS", "LETHALITY_ITEMS", "MANA_ITEMS", "GW_ITEMS")
_CODE_SUFFIXES = (".py", ".js", ".mjs", ".ps1", ".psm1", ".bat", ".cmd", ".json", ".yml", ".yaml", ".html", ".toml")
_INDEX_ROW = re.compile(r"^\s+([A-Za-z_][A-Za-z0-9_]*)\(\)\s+-\s")


def _tree() -> ast.Module:
    return ast.parse((REPO_ROOT / _MODULE).read_text(encoding="utf-8"))


def _bound_names(tree: ast.Module) -> set[str]:
    names: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Assign):
            names.update(t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
    return names


def _top_level_defs(tree: ast.Module) -> set[str]:
    return {n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}


def _indexed_functions(doc: str) -> list[str]:
    return [m.group(1) for line in doc.splitlines() if (m := _INDEX_ROW.match(line))]


def _token_hits(text: str) -> list[str]:
    return [n for n in _DEAD if n in text and re.search(rf"(?<![A-Za-z0-9_]){n}(?![A-Za-z0-9_])", text)]


def test_dead_item_sets_are_not_bound():
    bound = _bound_names(_tree())
    assert not (set(_DEAD) & bound), sorted(set(_DEAD) & bound)


def test_the_read_item_sets_stay():
    bound = _bound_names(_tree())
    assert set(_KEPT) <= bound, sorted(set(_KEPT) - bound)


def test_no_tracked_code_names_a_dead_item_set():
    tracked = tracked_relpaths()
    assert tracked is not None, "git ls-files failed: no tracked-file list"
    code = [r for r in tracked if r.endswith(_CODE_SUFFIXES) and r != _THIS]
    assert len(code) > 1000, "the tracked code walk returned almost nothing"
    offenders = []
    for rel in sorted(code):
        try:
            text = (REPO_ROOT / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        offenders.extend(f"{rel}: {n}" for n in _token_hits(text))
    assert not offenders, offenders


def test_docstring_index_matches_the_public_functions():
    tree = _tree()
    doc = ast.get_docstring(tree) or ""
    indexed = _indexed_functions(doc)
    assert indexed, "the module docstring has no function index"
    defs = _top_level_defs(tree)
    assert set(indexed) <= defs, f"indexed but not defined: {sorted(set(indexed) - defs)}"
    public = {d for d in defs if not d.startswith("_")}
    assert public <= set(indexed), f"public but not indexed: {sorted(public - set(indexed))}"


def test_scanner_controls():
    assert _token_hits("ARAM_STRONG = {}") == ["ARAM_STRONG"]
    assert _token_hits("x = ca.ARMOR_PEN_ITEMS") == ["ARMOR_PEN_ITEMS"]
    assert _token_hits('getattr(ca, "ARAM_STRONG")') == ["ARAM_STRONG"]
    assert _token_hits("_PCT_ARMOR_PEN_NAMES = frozenset()") == []
    assert _token_hits("ARAM_STRONG_V2 = 1") == []
    assert _indexed_functions("Key:\n  foo()   - does x\n  bar()  - y\nprose foo() - z") == ["foo", "bar"]
    assert _indexed_functions("no index here") == []
