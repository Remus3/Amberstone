"""S144-P-1218 - tools/rm_id_registry.py names every module that imports it, and its disposition half.

The module docstring said "Two users": the RM-360 id guard and the CLI. A third
module imports it: tests/test_roadmap_backlog_disposition_drift.py (RM-403), the
only caller of the disposition half (`disposition_drift`, the two ledger drifts,
their parsers and the two describers that write its failure messages). `main()`
reaches none of that half, so a scan for public defs with no production caller
listed `describe_drift` / `describe_ledger_drift` as dead in three repo-lane
cycles (1083, 1090, 1094). They are the RM-403 guard's failure messages.

Every assertion here is DERIVED, never a restated list:

- the importers are every tracked .py whose AST imports tools.rm_id_registry;
- the disposition half is every public def that main()'s call closure misses;
- a docstring that names a module or a def that is no longer one fails, and so
  does a new importer or a new unreached def the docstring does not name.
"""
from __future__ import annotations

import ast
import functools
import re
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
MODULE = "tools/rm_id_registry.py"
DISPOSITION_GUARD = "tests/test_roadmap_backlog_disposition_drift.py"
_NUMBER_WORDS = {"Two": 2, "Three": 3, "Four": 4, "Five": 5}
_USERS_HEAD = re.compile(r"^(\w+) users\b[^\n]*:$", re.MULTILINE)


def _tree() -> ast.Module:
    return ast.parse((REPO_ROOT / MODULE).read_text(encoding="utf-8"))


def _tracked_py() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "*.py"], cwd=REPO_ROOT, capture_output=True, check=True,
    ).stdout.decode("utf-8")
    return [line for line in out.splitlines() if line]


def _imports_registry(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.module == "tools.rm_id_registry":
                return True
            if node.module == "tools" and any(a.name == "rm_id_registry" for a in node.names):
                return True
        if isinstance(node, ast.Import) and any(a.name == "tools.rm_id_registry" for a in node.names):
            return True
    return False


@functools.lru_cache(maxsize=1)
def _importers() -> frozenset[str]:
    found = set()
    for rel in _tracked_py():
        if rel == MODULE:
            continue
        path = REPO_ROOT / rel
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        # Every import form names the module, so a file without the name cannot import it.
        if "rm_id_registry" not in text:
            continue
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError):
            continue
        if _imports_registry(tree):
            found.add(rel)
    return frozenset(found)


def _users_bullets() -> tuple[str, list[str]]:
    """(count word, bullet texts) of the docstring's users block."""
    doc = ast.get_docstring(_tree()) or ""
    head = _USERS_HEAD.search(doc)
    assert head, "the module docstring must open a '<N> users...:' block"
    body = doc[head.end():].split("\n\n\n", 1)[0]
    body = body.split("THE HARD PART", 1)[0]
    bullets: list[str] = []
    for line in body.splitlines():
        if line.startswith("* "):
            bullets.append(line[2:])
        elif line.startswith("  ") and bullets:
            bullets[-1] += " " + line.strip()
    return head.group(1), bullets


def _public_defs() -> dict[str, ast.FunctionDef]:
    return {
        n.name: n for n in _tree().body
        if isinstance(n, ast.FunctionDef) and not n.name.startswith("_")
    }


def _main_closure() -> set[str]:
    tree = _tree()
    defs = {n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
    seen: set[str] = set()
    stack = ["main"]
    while stack:
        name = stack.pop()
        if name in seen or name not in defs:
            continue
        seen.add(name)
        stack.extend({x.id for x in ast.walk(defs[name]) if isinstance(x, ast.Name)} & set(defs))
    return seen


def _attrs_used(rel: str) -> set[str]:
    tree = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))
    return {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}


def test_the_docstring_names_every_module_that_imports_it():
    _word, bullets = _users_bullets()
    named = {p for b in bullets for p in re.findall(r"`((?:tests|tools)/[\w/]+\.py)`", b)}
    importers = _importers()
    assert importers, "an empty importer set would pass vacuously"
    assert named == importers, (
        f"docstring names {sorted(named)}, tracked importers are {sorted(importers)}"
    )


def test_the_users_count_word_matches_the_bullets():
    word, bullets = _users_bullets()
    assert word in _NUMBER_WORDS, f"unrecognised users count word {word!r}"
    assert _NUMBER_WORDS[word] == len(bullets), (word, bullets)


def test_the_disposition_bullet_names_exactly_what_main_never_reaches():
    _word, bullets = _users_bullets()
    guard = [b for b in bullets if f"`{DISPOSITION_GUARD}`" in b]
    assert len(guard) == 1, "exactly one bullet names the RM-403 disposition guard"
    public = _public_defs()
    named = {n for n in re.findall(r"`(\w+)`", guard[0]) if n in public}
    unreached = set(public) - _main_closure()
    assert unreached, "an empty disposition half would pass vacuously"
    assert named == unreached, (
        f"bullet names {sorted(named)}, main() misses {sorted(unreached)}"
    )
    used = _attrs_used(DISPOSITION_GUARD)
    assert {"describe_drift", "describe_ledger_drift"} <= unreached
    assert unreached <= used, f"not called by the guard: {sorted(unreached - used)}"


def test_every_public_def_has_a_user():
    reached = _main_closure()
    for rel in _importers():
        reached |= _attrs_used(rel)
    orphans = sorted(set(_public_defs()) - reached)
    assert not orphans, f"public defs neither main() nor any importer reaches: {orphans}"
