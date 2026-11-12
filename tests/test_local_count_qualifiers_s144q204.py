"""S144-Q-204 - every docstring count guard reads its own nouns with the qualifiers it reads the shared nouns with.

A ``test_the_docstring_restates_no_count*`` guard (tests/_census_doc_counts.py) reads the shared nouns through
``stale_counts(doc, qualifiers=...)`` and its own nouns ("rows", "spawns", "names") through ``local_counts(doc,
nouns, qualifiers)``. A qualifier passed only to ``stale_counts`` is not read by ``local_counts``, so the phrase
"seven production rows" passed a guard that reads "seven production files" (S144-Q-203 fixed the twelve ratchet
guards). Measured 2026-11-11 on 9ae6a8a98: twelve census guards had the same gap (s144p316, p334, p347, p351, p357,
p359, p373, p374, p433, p437, p442, p498), none hiding a live docstring phrase. Each of their ``local_counts`` calls
now also takes every ``stale_counts`` qualifier of its guard. This file pins:

- that every ``local_counts`` call a top-level guard makes, in its own body or in a module-level function of its file
  that it calls by name, passes literal qualifiers that include every ``stale_counts`` qualifier of that guard (a
  name bound to a literal in the module or the same function is followed once; any other qualifier list fails, as
  the check cannot read it). No guard is exempt today; one that needs to be gets a
  named reason here, not a silent omission;
- that "seven <qualifier> <noun>", each ``stale_counts`` qualifier bare and as a code span, fails each of the twelve
  guards for one of its own nouns per ``local_counts`` call.
"""

from __future__ import annotations

import ast
import importlib
from pathlib import Path

import pytest

_TESTS = Path(__file__).resolve().parent
_GUARD_PREFIX = "test_the_docstring_restates_no_count"
# (module stem, guard name, one own noun per local_counts call with the gap on 9ae6a8a98)
_FIXED = (
    ("test_unsafe_call_census_s144p316", "test_the_docstring_restates_no_count_of_the_production_only_names",
     ("names",)),
    ("test_subprocess_no_window_census_s144p334", "test_the_docstring_restates_no_count_of_the_baseline",
     ("spawns",)),
    ("test_popen_lifecycle_census_s144p347", "test_the_docstring_restates_no_count_of_the_rows", ("rows",)),
    ("test_lock_acquire_release_census_s144p351", "test_the_docstring_restates_no_count_of_the_rows",
     ("rows", "claim")),
    ("test_sleep_under_lock_census_s144p357", "test_the_docstring_restates_no_count_of_the_rows", ("sleeps",)),
    ("test_thread_loop_survival_census_s144p359", "test_the_docstring_restates_no_count_of_the_rows", ("threads",)),
    ("test_variable_mode_open_census_s144p373", "test_the_docstring_restates_no_count_of_the_named_rows", ("rows",)),
    ("test_subprocess_text_encoding_census_s144p374", "test_the_docstring_restates_no_count_of_the_baseline",
     ("spawns",)),
    ("test_text_open_and_shellout_census_s144p433", "test_the_docstring_restates_no_count_of_the_baselines",
     ("rows",)),
    ("test_unbounded_blocking_wait_census_s144p437", "test_the_docstring_restates_no_count_of_the_rows", ("rows",)),
    ("test_xml_parser_import_census_s144p442", "test_the_docstring_restates_no_count_of_the_census_rows",
     ("modules",)),
    ("test_zero_reference_defs_census_s144p498", "test_the_docstring_restates_no_count_of_the_exemptions_or_removals",
     ("exemptions",)),
)


def _bindings(*bodies: list[ast.stmt]) -> dict[str, ast.expr]:
    """Single-name assignments in BODIES, later ones winning (p348's ``_DOC_QUALIFIERS``, p434's local tuple)."""
    out: dict[str, ast.expr] = {}
    for body in bodies:
        for node in body:
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                out[node.targets[0].id] = node.value
    return out


def _literal_qualifiers(call: ast.Call, position: int, names: dict[str, ast.expr]) -> tuple[str, ...] | None:
    """The call's qualifiers as a tuple of strings, () when absent, None when not a literal the check can read.

    A bare name is followed once to a module-level or same-function assignment; anything else is unreadable.
    """
    node = next((kw.value for kw in call.keywords if kw.arg == "qualifiers"), None)
    if node is None and len(call.args) > position:
        node = call.args[position]
    if node is None:
        return ()
    if isinstance(node, ast.Name) and node.id in names:
        node = names[node.id]
    try:
        value = ast.literal_eval(node)
    except ValueError:
        return None
    ok = isinstance(value, tuple) and all(isinstance(q, str) for q in value)
    return value if ok else None


def _bare(qualifier: str) -> str:
    spanned = len(qualifier) > 4 and qualifier.startswith("``") and qualifier.endswith("``")
    return qualifier[2:-2] if spanned else qualifier


def _named_calls(func: ast.FunctionDef, name: str) -> list[ast.Call]:
    return [
        n for n in ast.walk(func) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == name
    ]


def _guard_scopes() -> list[tuple[str, ast.Module, ast.FunctionDef, list[ast.FunctionDef]]]:
    """Each top-level guard with the module-level functions of its file it calls by name (p351's ``_row_counts``)."""
    out = []
    for path in sorted(_TESTS.glob("test_*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        funcs = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
        for name, func in funcs.items():
            if name.startswith(_GUARD_PREFIX):
                helpers = [funcs[c.func.id] for c in ast.walk(func) if isinstance(c, ast.Call)
                           and isinstance(c.func, ast.Name) and c.func.id in funcs and c.func.id != name]
                out.append((f"{path.name}::{name}", tree, func, [func, *helpers]))
    return out


def test_every_local_counts_call_reads_its_guards_stale_counts_qualifiers() -> None:
    guards = _guard_scopes()
    labels = [label for label, _tree, _func, _scope in guards]
    assert len(guards) >= 86, f"a guard went missing or none were found (an empty pass proves nothing): {labels}"
    checked, gaps = 0, []
    for label, tree, func, scope in guards:
        stale: set[str] = set()
        for call in _named_calls(func, "stale_counts"):
            qualifiers = _literal_qualifiers(call, 1, _bindings(tree.body, func.body))
            if qualifiers is None:
                gaps.append(f"{label}: a stale_counts qualifier list this check cannot read")
                continue
            stale.update(_bare(q) for q in qualifiers)
        for owner in scope:
            for call in _named_calls(owner, "local_counts"):
                checked += 1
                qualifiers = _literal_qualifiers(call, 2, _bindings(tree.body, owner.body))
                if qualifiers is None:
                    gaps.append(f"{label} ({owner.name}): a local_counts qualifier list this check cannot read")
                    continue
                missing = sorted(stale - {_bare(q) for q in qualifiers})
                if missing:
                    gaps.append(f"{label} ({owner.name}): local_counts does not read {missing}")
    assert checked >= 75, f"too few local_counts calls were checked (an empty pass proves nothing): {checked}"
    assert not gaps, f"these local_counts calls miss a qualifier ``stale_counts`` reads in the same guard: {gaps}"


def _stale_qualifiers(stem: str, guard: str) -> list[str]:
    tree = ast.parse((_TESTS / f"{stem}.py").read_text(encoding="utf-8"))
    func = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == guard)
    names = _bindings(tree.body, func.body)
    calls = _named_calls(func, "stale_counts")
    found = sorted({_bare(q) for c in calls for q in _literal_qualifiers(c, 1, names) or ()})
    assert found, f"{stem}::{guard} passes no stale_counts qualifier, so this pin reads nothing"
    return found


_MUTANTS = [
    pytest.param(stem, guard, f"seven {form} {noun}", id=f"{stem[-7:]}-{noun}-{qualifier}-{style}")
    for stem, guard, nouns in _FIXED
    for noun in nouns
    for qualifier in _stale_qualifiers(stem, guard)
    for style, form in (("bare", qualifier), ("span", f"``{qualifier}``"))
]


@pytest.mark.parametrize(("stem", "guard", "phrase"), _MUTANTS)
def test_a_qualified_count_of_an_own_noun_turns_each_fixed_guard_red(
    monkeypatch: pytest.MonkeyPatch, stem: str, guard: str, phrase: str
) -> None:
    module = importlib.import_module(f"tests.{stem}")
    monkeypatch.setattr(module, "__doc__", f"{module.__doc__}\nThe prose said {phrase} once.\n")
    with pytest.raises(AssertionError):
        getattr(module, guard)()


@pytest.mark.parametrize(("stem", "guard"), [(stem, guard) for stem, guard, _nouns in _FIXED])
def test_each_fixed_guard_passes_its_own_docstring(stem: str, guard: str) -> None:
    getattr(importlib.import_module(f"tests.{stem}"), guard)()
