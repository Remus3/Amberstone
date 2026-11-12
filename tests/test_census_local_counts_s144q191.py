"""S144-Q-191 - a census guard's own count nouns ("rows", "opens", "waits") are read by one shared shape.

The census docstring guards read "<count> sites|files|calls" through ``stale_counts`` in
``tests/_census_doc_counts.py``, but each guard read its OWN nouns ("<count> [named] rows", "<count> [file] opens", ...)
through a private regex, and the eleven private copies shared three blind spots, measured 2026-11-11 by appending a
phrase to each module docstring:

- the qualifier was case-sensitive (``(?i:...)`` wrapped the count only) or missing, so "Two NAMED rows" passed nine
  of them, and "two named rows" passed three: p439 and p442 had no "named" qualifier, and p355 read only "NAMED";
- a code span between the count and the noun stopped the phrase, so "nine ``_NAMED`` rows" and
  "two ``_ROWS`` rows" each passed all eleven;
- "one row per function", a rule and not a count, turned nine of them red (only p347 and p357 skipped "per").

``local_counts`` is now that one shape: the whole phrase case-insensitive, any named qualifier (bare or as a code
span) or any code span of word characters and dots (``_ROWS``, ``socket.socket``) between the count and the noun, no
count read after a word character, a dot or a hyphen (a date or an id), and no phrase followed by "per". This file
pins the helper, then the guards themselves: each filed phrase turns its guard red, and the rule phrase passes every
guard that reads rows.
"""

from __future__ import annotations

import importlib

import pytest

from tests._census_doc_counts import local_counts

# (module stem, guard function) for every census guard that reads its own "rows" noun.
_ROW_GUARDS = [
    ("test_wildcard_bind_census_s144p333", "test_the_docstring_restates_no_count_of_the_sanctioned_rows"),
    ("test_popen_lifecycle_census_s144p347", "test_the_docstring_restates_no_count_of_the_rows"),
    ("test_lock_acquire_release_census_s144p351", "test_the_docstring_restates_no_count_of_the_rows"),
    ("test_file_open_lifetime_census_s144p355", "test_the_docstring_restates_no_count_of_the_opens"),
    ("test_sleep_under_lock_census_s144p357", "test_the_docstring_restates_no_count_of_the_rows"),
    ("test_thread_loop_survival_census_s144p359", "test_the_docstring_restates_no_count_of_the_rows"),
    ("test_wallclock_wait_loop_census_s144p363", "test_the_docstring_restates_no_count_of_the_rows"),
    ("test_variable_mode_open_census_s144p373", "test_the_docstring_restates_no_count_of_the_named_rows"),
    ("test_unbounded_blocking_wait_census_s144p437", "test_the_docstring_restates_no_count_of_the_rows"),
    ("test_production_assert_census_s144p439", "test_the_docstring_restates_no_count_of_the_rows"),
    ("test_xml_parser_import_census_s144p442", "test_the_docstring_restates_no_count_of_the_census_rows"),
]
_P355 = _ROW_GUARDS[3]
_P363 = _ROW_GUARDS[6]
_P437 = _ROW_GUARDS[8]
_P434 = ("test_test_code_text_io_encoding_census_s144p434", "test_the_docstring_restates_no_count_of_the_dicts")

# The phrases S144-Q-191 (a) filed against 11688c112, each with the guard it passed.
_FILED = [
    (_P355, "nine ``_NAMED`` rows"),
    (_P355, "sixteen of them are not ``with`` items"),
    (_P363, "Two NAMED rows"),
    (_P437, "Two NAMED rows"),
    (_P437, "fifteen blocking waits"),
    (_P437, "15 waits"),
    (_P437, "6 bare calls"),
    (_P434, "6 bare calls"),
    (_P434, "30 converted files"),
    (_P434, "nine more files"),
]


def _run_guard(monkeypatch: pytest.MonkeyPatch, guard: tuple[str, str], extra: str) -> AssertionError | None:
    module = importlib.import_module(f"tests.{guard[0]}")
    monkeypatch.setattr(module, "__doc__", f"{module.__doc__}\nThe prose said {extra} once.\n")
    try:
        getattr(module, guard[1])()
    except AssertionError as exc:
        return exc
    return None


@pytest.mark.parametrize(
    ("phrase", "nouns", "qualifiers"),
    [
        ("Two NAMED rows", ("rows?",), ("named",)),
        ("two named rows", ("rows?",), ("named",)),
        ("nine rows", ("rows?",), ()),
        ("one row", ("rows?",), ()),
        ("nine ``_NAMED`` rows", ("rows?",), ()),
        ("two ``socket.socket`` rows", ("rows?",), ()),
        ("two ``_ROWS`` named rows", ("rows?",), ("named",)),
        ("15 Waits", ("waits?",), ()),
        ("fifteen blocking waits", ("waits?",), ("blocking",)),
        ("3 ``assert`` statements", ("statements?",), ("assert",)),
        ("3 assert statements", ("statements?",), ("``assert``",)),
        ("sixteen of them are not ``with`` items", ("items",), ("of", "them", "are", "not", "with")),
    ],
)
def test_a_local_count_is_caught(phrase: str, nouns: tuple[str, ...], qualifiers: tuple[str, ...]) -> None:
    assert local_counts(f"The prose said {phrase} once.", nouns, qualifiers) == [phrase]


@pytest.mark.parametrize(
    "doc",
    [
        "one row per function",
        "Two rows per file",
        "the 2026-11-07 rows",
        "S144-P-363 rows",
        "v1.2 rows",
        "two other rows",
        "two ``socket.socket()`` rows",
        "a row in ``_ROWS``",
        "rows are keyed by file",
    ],
)
def test_prose_without_a_local_count_passes(doc: str) -> None:
    assert not local_counts(doc, ("rows?",), ("named",))


@pytest.mark.parametrize("guard", _ROW_GUARDS, ids=[g[0].rsplit("_", 1)[-1] for g in _ROW_GUARDS])
def test_every_row_guard_is_green_on_its_own_docstring(monkeypatch: pytest.MonkeyPatch, guard: tuple[str, str]) -> None:
    assert _run_guard(monkeypatch, guard, "nothing countable") is None


@pytest.mark.parametrize("guard", _ROW_GUARDS, ids=[g[0].rsplit("_", 1)[-1] for g in _ROW_GUARDS])
@pytest.mark.parametrize("phrase", ["Two NAMED rows", "two named rows", "two ``_ROWS`` rows"])
def test_every_row_guard_reads_a_restated_row_count(
    monkeypatch: pytest.MonkeyPatch, guard: tuple[str, str], phrase: str
) -> None:
    assert _run_guard(monkeypatch, guard, phrase) is not None, f"{guard[0]} passed {phrase!r}"


@pytest.mark.parametrize("guard", _ROW_GUARDS, ids=[g[0].rsplit("_", 1)[-1] for g in _ROW_GUARDS])
def test_no_row_guard_reads_a_per_rule_as_a_count(monkeypatch: pytest.MonkeyPatch, guard: tuple[str, str]) -> None:
    """S144-Q-191 (b): "one row per function" is a rule, not a count of the dict."""
    assert _run_guard(monkeypatch, guard, "one row per function") is None


@pytest.mark.parametrize(("guard", "phrase"), _FILED, ids=[f"{g[0].rsplit('_', 1)[-1]}-{p}" for g, p in _FILED])
def test_each_filed_phrase_turns_its_guard_red(
    monkeypatch: pytest.MonkeyPatch, guard: tuple[str, str], phrase: str
) -> None:
    """S144-Q-191 (a): every phrase the cycle-248 verifier found passing its guard now fails it."""
    assert _run_guard(monkeypatch, guard, phrase) is not None, f"{guard[0]} passed {phrase!r}"
