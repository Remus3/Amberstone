"""S144-Q-183 / S144-Q-184 - the five census docstring guards share one count detector, and it reads words past twelve.

Five AST census files (s144p338, s144p342, s144p343, s144p344, s144p345) carry a guard that their module docstring
restates no count of the dicts that hold their sites. Each guard carried its own copy of the count pattern, and the
copies drifted: three (p338, p344, p345) stopped at "twelve" and passed "seventy sites", one (p343) read digits only,
and one (p342) had the wider list. ``tests/_census_doc_counts.py`` is now the one detector. S144-Q-186 gave six more
censuses (s144p339, p341, p348, p350, p352, p354) a guard on the same detector, S144-Q-187 six more (s144p313,
p324, p349, p351, p372, p439), its slice 2 four more (s144p355, p363, p434, p437) and its slice 3 six more (s144p334,
p336, p347, p357, p374 and test_rm443_core_loader_retry), its slice 4 seven more (s144p316, p333, p359, p373,
p433, p442, p498) and its slice 5 one more (s144p337). S144-Q-194 slice 1 gave six ratchet files (s144p124, p137,
p139, p141, p160, p475) the guard, its slice 2 six more (s144p122, p123, p150, p157, p161, p162), its slice 3
six more (s144p215, p245, p270, p507, p516, p538), its slice 4 five more (s144p100, p340, p633, p639, p642), its
slice 5 six more (s144p127, p128, p130, p135, p143, p147), its slice 6 six more (s144p153, p158, p188, p189,
p211, p213), its slice 7 five more (s144p171, p240, p528, p594, p601), its slice 8 six more (s144p167, p168,
p169, p170, p172, p238), its slice 9 four more (s144p152, p239, p643, p644) and its slice 10 one more
(s144p246); no check here requires it of a ratchet yet. This file pins:

- some phrases it catches and some prose it passes, and that ``beyond_kept`` lets through only the dated counts a
  guard names as kept, once each;
- that every module-level (non-async, non-class) ``test_the_docstring_restates_no_count*`` function in a top-level
  ``tests/test_*.py`` file imports the helper at module level and calls both of its functions (subdirectories,
  classes and other trees are not scanned);
- that every top-level ``tests/test_*census*.py`` file holding a module-level dict or set literal carries such a guard,
  bar the ones ``_NOT_A_SITE_CENSUS`` names with a reason (S144-Q-187 slice 5: a set counts, because p337 holds its
  sites in a set; a container built by a call, such as ``frozenset(...)``, is not seen);
- that no other top-level ``tests/*.py`` module holds the literal regex alternation of "eleven" and "twelve" joined by
  a pipe, the form the four private word lists (p338, p342, p344, p345) took. That literal check does not see a
  number-word list kept in another form, such as a dict.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from tests._census_doc_counts import beyond_kept, running_counts, stale_counts

_TESTS = Path(__file__).resolve().parent
_HELPER = "_census_doc_counts.py"
_GUARD_PREFIX = "test_the_docstring_restates_no_count"
# Census-named files that hold a module-level dict or set literal but list no sites, so no docstring guard applies.
_NOT_A_SITE_CENSUS = {
    "test_census_doc_counts_s144q183.py": "this meta guard over the census guards; its one dict is this exemption list",
    "test_logger_leak_census.py": "positive / negative controls for tools/logger_leak_census.py, not a site list",
    "test_gated_g704_st_census.py": "tests of tools/gated_g704_st_census.py; its one dict is a synthetic ROWS fixture, not a site list",
}
# S144-Q-194 gives the ratchet-named census files this guard a slice at a time (the docstring above: "no check here
# requires it of a ratchet yet"). A top-level ``test_*census*ratchet*.py`` is therefore outside the container check
# below until its slice lands, bounded by a ceiling that only ever falls (measured 105 at the s180 lane/repo landing,
# which brought the whole prod-census ratchet family onto main at once). Giving one a guard lowers the count it
# is measured against; a new unguarded ratchet census over the ceiling fails.
_RATCHET_UNGUARDED_CEILING = 105


@pytest.mark.parametrize(
    "phrase",
    [
        "40 sites",
        "seventy sites",
        "sixty-eight calls",
        "one hundred calls",
        "thirteen files",
        "a dozen files",
        "Twelve Calls",
        "twenty files",
        "80-odd calls",
        "holds zero sites",
        "Zero files",
    ],
)
def test_a_restated_count_is_caught(phrase: str) -> None:
    assert stale_counts(f"The prose said {phrase} once.")


def test_a_qualified_count_is_caught_only_when_the_qualifier_is_named() -> None:
    doc = "it held 96 production calls"
    assert not stale_counts(doc)
    assert stale_counts(doc, qualifiers=("production", "tree-removal"))


def test_a_qualifier_is_read_with_and_without_its_code_span() -> None:
    """S144-Q-189 (a): a qualifier named as a code span also reads bare, and a bare one also reads in a code span.

    The p348 guard named ``socket.socket`` only as a code span, so "2 socket.socket calls" passed it; the p347 guard
    named ``Popen`` the same way, so "14 Popen calls" passed (S144-Q-192). Widening only: the named form still reads.
    """
    assert stale_counts("2 socket.socket calls", qualifiers=("``socket.socket``",)) == ["2 socket.socket calls"]
    assert stale_counts("2 ``socket.socket`` calls", qualifiers=("``socket.socket``",))
    assert stale_counts("14 Popen calls", qualifiers=("``Popen``",)) == ["14 Popen calls"]
    assert stale_counts("seven ``direct`` calls", qualifiers=("direct",)) == ["seven ``direct`` calls"]
    assert stale_counts("seven direct calls", qualifiers=("direct",))
    # an unnamed word, bare or in a code span, still stops the phrase
    assert not stale_counts("2 ``other`` calls", qualifiers=("``socket.socket``", "direct"))
    assert not stale_counts("2 socket calls", qualifiers=("``socket.socket``",))


@pytest.mark.parametrize(
    "doc",
    [
        "every site is listed in ``_SITES`` (the live count)",
        "the sites it names, the files it skips, the calls it reads",
        "two dicts hold the sites",
        "site-by-site, file by file",
        "teen is not a count",
    ],
)
def test_prose_without_a_count_passes(doc: str) -> None:
    assert not stale_counts(doc)


def test_a_kept_count_passes_once_and_nothing_else_passes() -> None:
    kept = ("13 production calls", "five files")
    assert beyond_kept(["13\nproduction calls", "five  files"], kept) == []
    assert beyond_kept(["13 production calls", "13 production calls"], kept) == ["13 production calls"]
    assert beyond_kept(["seventy sites", "five files"], kept) == ["seventy sites"]
    assert beyond_kept(["14 production calls"], kept) == ["14 production calls"]


def test_a_kept_phrase_is_read_whitespace_collapsed() -> None:
    """S144-Q-190 (d): ``kept`` is collapsed the way ``found`` is, so a kept phrase that wraps a line covers it."""
    assert beyond_kept(["13 production calls"], ("13\nproduction  calls",)) == []
    assert beyond_kept(["five files", "five files"], (" five\tfiles ",)) == ["five files"]


def test_a_running_parenthetical_is_caught() -> None:
    assert running_counts("68 calls (69 since S144-Q-123, 70 with it)") == ["(69 since"]
    assert running_counts("(70 with headless_env)") == ["(70 with"]
    assert not running_counts("(since S144-Q-123)")


def _census_guards() -> list[tuple[Path, ast.Module, ast.FunctionDef]]:
    out = []
    for path in sorted(_TESTS.glob("test_*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name.startswith(_GUARD_PREFIX):
                out.append((path, tree, node))
    return out


def _calls(func: ast.FunctionDef) -> set[str]:
    return {n.func.id for n in ast.walk(func) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}


def test_every_census_docstring_guard_uses_the_shared_detector() -> None:
    guards = _census_guards()
    # S144-Q-184 bound five guards, S144-Q-186 added six more (s144p339, p341, p348, p350, p352, p354), S144-Q-187 six
    # more (s144p313, p324, p349, p351, p372, p439), its slice 2 four more (s144p355, p363, p434, p437) and its slice 3
    # six more (s144p334, p336, p347, p357, p374, test_rm443_core_loader_retry), its slice 4 seven more (s144p316,
    # p333, p359, p373, p433, p442, p498) and its slice 5 one more (s144p337). S144-Q-194 slice 1 gave six ratchet
    # files the same guard (s144p124, p137, p139, p141, p160, p475), its slice 2 six more (s144p122, p123, p150,
    # p157, p161, p162), its slice 3 six more (s144p215, p245, p270, p507, p516, p538), its slice 4 five more
    # (s144p100, p340, p633, p639, p642), its slice 5 six more (s144p127, p128, p130, p135, p143, p147), its
    # slice 6 six more (s144p153, p158, p188, p189, p211, p213), its slice 7 five more (s144p171, p240, p528,
    # p594, p601), its slice 8 six more (s144p167, p168, p169, p170, p172, p238), its slice 9 four more (s144p152,
    # p239, p643, p644), its slice 10 one more (s144p246), its slice 11 six more (s144p302, p640, p649, p653,
    # p655, q200) and its slice 12 two more (s144p101, p453).
    assert len(guards) >= 94, f"a census guard went missing, or none were found (an empty pass proves nothing): {guards}"
    private = []
    for path, tree, func in guards:
        imports = {
            a.name for n in tree.body if isinstance(n, ast.ImportFrom) and n.module == "tests._census_doc_counts"
            for a in n.names
        }
        if not {"stale_counts", "running_counts"} <= imports & _calls(func):
            private.append(f"{path.name}::{func.name}")
    assert not private, f"these census guards keep a private count pattern (use tests._census_doc_counts): {private}"


def _holds_a_container(tree: ast.Module) -> bool:
    values = [n.value for n in tree.body if isinstance(n, (ast.Assign, ast.AnnAssign))]
    return any(isinstance(v, (ast.Dict, ast.Set)) for v in values)


def test_every_census_holding_a_site_container_carries_a_guard() -> None:
    guarded = {path.name for path, _tree, _func in _census_guards()}
    holders, unguarded, ratchet_unguarded = [], [], []
    for path in sorted(_TESTS.glob("test_*census*.py")):
        if path.name in _NOT_A_SITE_CENSUS or not _holds_a_container(ast.parse(path.read_text(encoding="utf-8"))):
            continue
        if "ratchet" in path.name:
            if path.name not in guarded:
                ratchet_unguarded.append(path.name)
            continue
        holders.append(path.name)
        if path.name not in guarded:
            unguarded.append(path.name)
    assert len(ratchet_unguarded) <= _RATCHET_UNGUARDED_CEILING, (
        f"{len(ratchet_unguarded)} ratchet census files hold a container and no docstring count guard, over the "
        f"ceiling {_RATCHET_UNGUARDED_CEILING}: give the new one a guard (or lower the ceiling as slices land)"
    )
    assert len(holders) >= 30, f"too few census files hold a container (an empty pass proves nothing): {holders}"
    assert not unguarded, f"these census files hold a site container and no docstring count guard: {unguarded}"
    stale = sorted(name for name in _NOT_A_SITE_CENSUS if not (_TESTS / name).is_file())
    assert not stale, f"_NOT_A_SITE_CENSUS names a file that is gone (drop it): {stale}"


def test_no_test_module_holds_the_eleven_twelve_alternation() -> None:
    needle = "|".join(("eleven", "twelve"))
    holders = sorted(
        p.name for p in _TESTS.glob("*.py") if p.name != _HELPER and needle in p.read_text(encoding="utf-8")
    )
    assert not holders, f"a private census word alternation drifts from the shared one (import tests._census_doc_counts): {holders}"
