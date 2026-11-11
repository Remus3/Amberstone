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


def test_no_census_guard_keeps_a_private_count_regex() -> None:
    """Every test module using the shared detector reads its counts through it; p337's pool pin is the one kept.

    This file is skipped: it spells both searched strings as literals.
    """
    users = sorted(
        p.name
        for p in _TESTS.glob("test_*.py")
        if p.name != Path(__file__).name and "tests._census_doc_counts import" in p.read_text(encoding="utf-8")
    )
    assert len(users) >= 30, f"too few census guards found, the scan is broken: {users}"
    private = [name for name in users if "{COUNT}" in (_TESTS / name).read_text(encoding="utf-8")]
    assert private == [f"{_P337[0]}.py"], f"a census guard builds its own count regex (use local_counts): {private}"
