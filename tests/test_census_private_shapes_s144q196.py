"""S144-Q-196 - the census guards that kept a private count regex read their nouns through ``local_counts``.

S144-Q-191 moved the private "<count> [named] rows" copies to the shared ``local_counts`` in
``tests/_census_doc_counts.py``; its round-1 verifier noted that the guards whose local nouns are not "rows" kept
private copies built on the shared ``COUNT``, each with a case-sensitive qualifier or none, and no code span. Measured
2026-11-11 by appending each phrase below to the module docstring and calling the guard: every one passed.

- p334 "<count> [unflagged] spawns" and p374 "<count> [offending | text-mode] spawns": an upper-case qualifier, a
  code span and (p374) two stacked qualifiers passed.
- p349 "<count> [is] [the] seams": a code span and the census's own "urlopen" qualifier passed.
- p354 "<count> site": any qualifier passed ("one winreg site").
- p351 "<count> [are] <KIND>", p350 "<count> NAMED | in the safe shapes" and p355 "<count> <KIND>": a code span or
  a qualifier before the kind passed, and so did a case other than the one the regex spelled.

Each now calls ``local_counts`` with its own nouns and qualifiers, so the whole phrase is case-insensitive, any named
qualifier or code span may sit before the noun, a count after a word character, dot or hyphen is not read and a
phrase followed by "per" is a rule. The kind names are read in any case: measured over the three docstrings, no
lower-case "finally", "probe", "paired", "claim", "bucket" or "named" follows a count. One private shape is kept on
purpose: p337's pool pin reads up to five ARBITRARY words between the count and "pools" (S144-Q-195), wider than the
named-qualifier slot ``local_counts`` offers, so moving it would narrow it.
"""

from __future__ import annotations

import ast
import importlib
from pathlib import Path

import pytest

_TESTS = Path(__file__).parent

_P334 = ("test_subprocess_no_window_census_s144p334", "test_the_docstring_restates_no_count_of_the_baseline")
_P374 = ("test_subprocess_text_encoding_census_s144p374", "test_the_docstring_restates_no_count_of_the_baseline")
_P349 = ("test_urlopen_response_lifetime_census_s144p349", "test_the_docstring_restates_no_count_of_the_seams")
_P354 = ("test_winreg_key_lifetime_census_s144p354", "test_the_docstring_restates_no_count_of_the_sites_dict")
_P351 = ("test_lock_acquire_release_census_s144p351", "test_the_docstring_restates_no_count_of_the_rows")
_P350 = ("test_os_open_fd_lifetime_census_s144p350", "test_the_docstring_restates_no_count_of_either_dict")
_P355 = ("test_file_open_lifetime_census_s144p355", "test_the_docstring_restates_no_count_of_the_opens")
_P337 = ("test_thread_pool_census_s144p337", "test_the_docstring_restates_no_count_of_the_owned_pools")
_MOVED = (_P334, _P374, _P349, _P354, _P351, _P350, _P355)

# Each phrase passed its guard at the base (measured 2026-11-11).
_FILED = [
    (_P334, "Two UNFLAGGED spawns"),
    (_P334, "two ``_BASELINE`` spawns"),
    (_P334, "Two Unflagged SPAWNS"),
    (_P374, "Two OFFENDING spawns"),
    (_P374, "two Text-Mode spawns"),
    (_P374, "two ``_BASELINE`` spawns"),
    (_P374, "two offending text-mode spawns"),
    (_P349, "two ``_SEAMS`` seams"),
    (_P349, "two urlopen seams"),
    (_P349, "two ``urlopen`` seams"),
    (_P354, "one winreg site"),
    (_P354, "the one OPENER site"),
    (_P354, "one ``_SITES`` site"),
    (_P354, "a single production site"),
    (_P351, "two ``_ROWS`` PROBE"),
    (_P351, "two named PAIRED"),
    (_P351, "Two Claim"),
    (_P350, "two ``_NAMED`` NAMED"),
    (_P350, "two production NAMED"),
    (_P350, "five IN THE SAFE SHAPES"),
    (_P350, "Two ``os.open`` Named"),
    (_P355, "two ``_NAMED`` FINALLY"),
    (_P355, "two named FINALLY"),
    (_P355, "Two Finally"),
]

# Red at the base and still red: the shapes the private copies already read.
_KEPT_RED = [
    (_P334, "three unflagged spawns"),
    (_P374, "a single spawn"),
    (_P349, "One IS the SEAM"),
    (_P354, "one site"),
    (_P351, "two ARE PROBE"),
    (_P350, "Five NAMED"),
    (_P355, "two WITH_NAME"),
    (_P337, "Two LONG-LIVED pools"),
    (_P337, "two ``_OWNED_POOLS`` pools"),
]

# Rules, dates and ids, not counts: the shared shape skips each.
_GREEN = [
    (_P334, "one spawn per call"),
    (_P374, "the 2026-11-07 spawns"),
    (_P349, "S144-Q-1 seam"),
    (_P354, "one site per function"),
    (_P351, "the PROBE kind"),
    (_P350, "a NAMED row"),
    (_P355, "every FINALLY site"),
]


def _run_guard(monkeypatch: pytest.MonkeyPatch, guard: tuple[str, str], extra: str) -> AssertionError | None:
    module = importlib.import_module(f"tests.{guard[0]}")
    monkeypatch.setattr(module, "__doc__", f"{module.__doc__}\nThe prose said {extra} once.\n")
    try:
        getattr(module, guard[1])()
    except AssertionError as exc:
        return exc
    return None


def _ids(value: object) -> str:
    return value if isinstance(value, str) else value[0][-5:]


@pytest.mark.parametrize(("guard", "phrase"), _FILED + _KEPT_RED, ids=_ids)
def test_each_count_phrase_turns_its_guard_red(
    monkeypatch: pytest.MonkeyPatch, guard: tuple[str, str], phrase: str
) -> None:
    assert _run_guard(monkeypatch, guard, phrase) is not None, f"{guard[0]} passed {phrase!r}"


@pytest.mark.parametrize(("guard", "phrase"), _GREEN, ids=_ids)
def test_rules_dates_and_ids_stay_green(monkeypatch: pytest.MonkeyPatch, guard: tuple[str, str], phrase: str) -> None:
    assert _run_guard(monkeypatch, guard, phrase) is None, f"{guard[0]} went red on {phrase!r}"


@pytest.mark.parametrize("guard", (*_MOVED, _P337), ids=lambda g: g[0])
def test_each_guard_is_green_on_its_own_docstring(monkeypatch: pytest.MonkeyPatch, guard: tuple[str, str]) -> None:
    assert _run_guard(monkeypatch, guard, "nothing countable") is None


_HELPER_MODULE = "tests._census_doc_counts"


def _helper_bindings(tree: ast.Module) -> tuple[bool, set[str], set[str]]:
    """Return (imports the helper, local names bound to its COUNT, local names bound to the helper module)."""
    imports, counts, modules = False, set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module == _HELPER_MODULE:
            imports = True
            counts |= {"COUNT" if a.name == "*" else a.asname or a.name for a in node.names if a.name in ("COUNT", "*")}
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module == "tests":
            for alias in node.names:
                if alias.name == "_census_doc_counts":
                    imports = True
                    modules.add(alias.asname or alias.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == _HELPER_MODULE:
                    imports = True
                    modules.add(alias.asname or _HELPER_MODULE)
    return imports, counts, modules


def _dotted(node: ast.expr) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        head = _dotted(node.value)
        return None if head is None else f"{head}.{node.attr}"
    return None


def _count_use_lines(tree: ast.Module, counts: set[str], modules: set[str]) -> list[int]:
    """Lines reading the helper's COUNT: by its bound name, as ``<module>.COUNT`` or ``getattr(<module>, "COUNT")``.

    An f-string's ``{COUNT}`` is a Name node too, so concatenation, ``%`` and ``.format`` are read alike.
    """
    lines = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in counts:
            lines.append(node.lineno)
        elif isinstance(node, ast.Attribute) and node.attr == "COUNT" and _dotted(node.value) in modules:
            lines.append(node.lineno)
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "getattr"
            and len(node.args) >= 2
            and _dotted(node.args[0]) in modules
            and isinstance(node.args[1], ast.Constant)
            and node.args[1].value == "COUNT"
        ):
            lines.append(node.lineno)
    return sorted(lines)


def _census_users(directory: Path) -> tuple[list[str], list[str]]:
    """Return (every test module importing the helper, the ones among them reading its COUNT outside the helper).

    A module is also counted as private when its text holds the literal ``{COUNT}`` (the S144-Q-196 predicate, kept
    so this scan only widens it). A module whose text never names the helper is not parsed.
    """
    users, private = [], []
    for path in sorted(directory.glob("test_*.py")):
        text = path.read_text(encoding="utf-8")
        if "_census_doc_counts" not in text:
            continue
        tree = ast.parse(text, filename=str(path))
        imports, counts, modules = _helper_bindings(tree)
        if not imports:
            continue
        users.append(path.name)
        if "{COUNT}" in text or _count_use_lines(tree, counts, modules):
            private.append(path.name)
    return users, private


def test_no_census_guard_keeps_a_private_count_regex() -> None:
    """Every test module using the shared detector reads its counts through it; p337's pool pin is the one kept.

    S144-Q-199: the scan reads the AST, so a regex built as ``"..." + COUNT``, with ``%`` or ``.format``, under an
    alias or as ``<module>.COUNT`` is caught, not only the literal ``{COUNT}``. This file imports nothing from the
    helper, so it is not a user and needs no skip.
    """
    users, private = _census_users(_TESTS)
    assert len(users) >= 30, f"too few census guards found, the scan is broken: {users}"
    assert Path(__file__).name not in users
    assert private == [f"{_P337[0]}.py"], f"a census guard builds its own count regex (use local_counts): {private}"


_IMPORT = "from tests._census_doc_counts import COUNT, local_counts\n"

# Each passed the S144-Q-196 literal ``{COUNT}`` scan (measured 2026-11-11): none spells ``{COUNT}``.
# Pairs of (name, source), not dicts: a module-level dict reads as a site container to the S144-Q-183 meta guard.
_PRIVATE_FIXTURES = (
    ("concat", _IMPORT + 'SHAPE = r"(?<!\\w)" + COUNT + r"\\s+pools"\n'),
    ("percent", _IMPORT + 'SHAPE = r"%s\\s+pools" % COUNT\n'),
    ("format", _IMPORT + 'SHAPE = r"{}\\s+pools".format(COUNT)\n'),
    ("join", _IMPORT + 'SHAPE = "".join([COUNT, r"\\s+pools"])\n'),
    ("rebound", _IMPORT + 'C = COUNT\nSHAPE = rf"{C}\\s+pools"\n'),
    ("alias", 'from tests._census_doc_counts import COUNT as C\nSHAPE = rf"{C}\\s+pools"\n'),
    ("star", 'from tests._census_doc_counts import *  # noqa: F403\nSHAPE = COUNT + "pools"\n'),
    ("module", 'import tests._census_doc_counts as cdc\nSHAPE = cdc.COUNT + "pools"\n'),
    ("dotted", 'import tests._census_doc_counts\nSHAPE = tests._census_doc_counts.COUNT + "pools"\n'),
    ("from_tests", 'from tests import _census_doc_counts as h\nSHAPE = h.COUNT + "pools"\n'),
    ("getattr", 'from tests import _census_doc_counts\nSHAPE = getattr(_census_doc_counts, "COUNT") + "pools"\n'),
    ("in_function", "import re\n" + _IMPORT + 'def f(doc):\n    return re.findall(COUNT + "x", doc)\n'),
)

_CLEAN_FIXTURES = (
    ("local_counts_only", "from tests._census_doc_counts import local_counts\nFOUND = local_counts('', ('pools',))\n"),
    ("other_attr", 'import tests._census_doc_counts as cdc\nSHAPE = cdc.NOUNS + "x"\n'),
    ("unused_import", _IMPORT + "FOUND = local_counts('', ('pools',))\n"),
    ("prose_only", _IMPORT + '"""The shared ``COUNT`` reads it."""\nFOUND = local_counts("", ("pools",))\n'),
)


@pytest.mark.parametrize(("name", "source"), _PRIVATE_FIXTURES, ids=[name for name, _ in _PRIVATE_FIXTURES])
def test_a_fixture_module_reading_count_turns_the_scan_red(tmp_path: Path, name: str, source: str) -> None:
    assert "{COUNT}" not in source, "the fixture must pass the old literal scan"
    (tmp_path / f"test_fixture_{name}.py").write_text(source, encoding="utf-8")
    assert _census_users(tmp_path) == ([f"test_fixture_{name}.py"], [f"test_fixture_{name}.py"])


@pytest.mark.parametrize(("name", "source"), _CLEAN_FIXTURES, ids=[name for name, _ in _CLEAN_FIXTURES])
def test_a_fixture_module_not_reading_count_stays_clean(tmp_path: Path, name: str, source: str) -> None:
    (tmp_path / f"test_fixture_{name}.py").write_text(source, encoding="utf-8")
    assert _census_users(tmp_path) == ([f"test_fixture_{name}.py"], [])


def test_the_old_literal_predicate_is_kept(tmp_path: Path) -> None:
    (tmp_path / "test_fixture_literal.py").write_text(
        'from tests._census_doc_counts import local_counts\nCOUNT = r"\\d+"\nSHAPE = rf"{COUNT} pools"\n',
        encoding="utf-8",
    )
    assert _census_users(tmp_path)[1] == ["test_fixture_literal.py"]
