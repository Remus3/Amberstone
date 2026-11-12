"""S144-Q-208 - the shared census count detector reads a comma-grouped number whole and no count after a digit comma.

Filed by the cycle-268 verifier: both readers in ``tests/_census_doc_counts.py`` began a count at the digit after a
comma, so "1,200 sites" read "200 sites" and "1,2 files" read "2 files". The first is a count, but not the one the
prose states; the second states no count of files at all (a list of two labels, or a decimal comma).

Decision (measured 2026-11-11 over every guard docstring that calls the detector, through each guard's own call):

- A digit count may carry thousands groups ("1,200", "12,345,678"), so a grouped count is read whole, in
  ``stale_counts`` and, the same root, in ``local_counts``.
- No count is read right after a digit and a comma ("1,2 files", "1,2345 files", "3,14 rows"): what is left there is
  not a grouped count, so the part after the comma is not a count either.
- A count after a comma and a space stays read ("sites 1, 2 files" reads "2 files"), and so does a count after a
  word and a comma ("done,2 files").
- The measure found no guard docstring whose reads changed, so the change reworded nothing.
- The same root sat in the one private pin built on the shared ``COUNT``, the "pools" pin of
  ``tests/test_thread_pool_census_s144p337.py`` ("1,2 pools" read "2 pools"); it now uses the same lookbehind.

A test here is not a test of any one census: it pins the shared shape and two guards it reaches.
"""

from __future__ import annotations

import importlib

import pytest

from tests._census_doc_counts import local_counts, stale_counts

_P342 = ("test_dynamic_load_census_s144p342", "test_the_docstring_restates_no_count_of_the_sites_dict")
_P642 = ("test_up007_union_annotation_zero_ratchet_s144p642", "test_the_docstring_restates_no_count_of_the_baseline")


def _run_guard(monkeypatch: pytest.MonkeyPatch, guard: tuple[str, str], extra: str) -> AssertionError | None:
    module = importlib.import_module(f"tests.{guard[0]}")
    monkeypatch.setattr(module, "__doc__", f"{module.__doc__}\nThe prose said {extra} once.\n")
    try:
        getattr(module, guard[1])()
    except AssertionError as exc:
        return exc
    return None


@pytest.mark.parametrize(
    ("phrase", "read"),
    [
        ("1,200 sites", "1,200 sites"),
        ("12,345,678 files", "12,345,678 files"),
        ("1,000 named calls", "1,000 named calls"),
        ("2,048 entries", "2,048 entries"),
        ("1,500-odd sites", "1,500-odd sites"),
    ],
)
def test_stale_counts_reads_a_grouped_count_whole(phrase: str, read: str) -> None:
    assert stale_counts(f"The prose said {phrase} once.") == [read]


@pytest.mark.parametrize(
    "phrase",
    [
        "1,2 files",
        "1,2345 files",
        "3,14 sites",
        "1,200,5 calls",
        "4,1 entries",
        "1,1 file",
        "7,one file",
        "1234,567 sites",
    ],
)
def test_stale_counts_reads_no_count_after_a_digit_comma(phrase: str) -> None:
    assert stale_counts(f"The prose said {phrase} once.") == []


@pytest.mark.parametrize(
    ("phrase", "read"),
    [
        ("sites 1, 2 files", "2 files"),
        ("done,2 files", "2 files"),
        ("a,b, 3 sites", "3 sites"),
        ("(1,2) 4 calls", "4 calls"),
        ("1 2 files", "2 files"),
    ],
)
def test_stale_counts_still_reads_a_count_after_a_spaced_or_word_comma(phrase: str, read: str) -> None:
    assert stale_counts(f"The prose said {phrase} once.") == [read]


@pytest.mark.parametrize(("phrase", "read"), [("1,200 rows", "1,200 rows"), ("10,000 named rows", "10,000 named rows")])
def test_local_counts_reads_a_grouped_count_whole(phrase: str, read: str) -> None:
    assert local_counts(f"The prose said {phrase} once.", ("rows?",)) == [read]


@pytest.mark.parametrize("phrase", ["1,2 rows", "3,14 rows", "1,2345 rows", "1,one row"])
def test_local_counts_reads_no_count_after_a_digit_comma(phrase: str) -> None:
    assert local_counts(f"The prose said {phrase} once.", ("rows?",)) == []


@pytest.mark.parametrize(("phrase", "read"), [("rows 1, 2 rows", "2 rows"), ("done,2 rows", "2 rows")])
def test_local_counts_still_reads_a_count_after_a_spaced_or_word_comma(phrase: str, read: str) -> None:
    assert local_counts(f"The prose said {phrase} once.", ("rows?",)) == [read]


@pytest.mark.parametrize("guard", [_P342, _P642], ids=lambda g: g[0][-5:])
@pytest.mark.parametrize("phrase", ["1,2 files", "3,14 sites", "1,2 rows"])
def test_a_guard_passes_a_count_after_a_digit_comma(
    monkeypatch: pytest.MonkeyPatch, guard: tuple[str, str], phrase: str
) -> None:
    assert _run_guard(monkeypatch, guard, phrase) is None


@pytest.mark.parametrize("guard", [_P342, _P642], ids=lambda g: g[0][-5:])
@pytest.mark.parametrize("phrase", ["1,200 sites", "sites 1, 2 files"])
def test_a_guard_still_fails_a_grouped_or_spaced_count(
    monkeypatch: pytest.MonkeyPatch, guard: tuple[str, str], phrase: str
) -> None:
    assert _run_guard(monkeypatch, guard, phrase) is not None


@pytest.mark.parametrize(
    ("phrase", "read"),
    [
        ("1,2 pools", []),
        ("3,14 named pools", []),
        ("1,200 pools", ["1,200 pools"]),
        ("pools 1, 2 pools", ["2 pools"]),
        ("done,2 pools", ["2 pools"]),
    ],
)
def test_the_p337_pools_pin_reads_no_count_after_a_digit_comma(phrase: str, read: list[str]) -> None:
    """The same root in the p337 thread pool census's private "pools" pin, which builds on the shared ``COUNT``."""
    module = importlib.import_module("tests.test_thread_pool_census_s144p337")
    assert module._pool_counts(f"The prose said {phrase} once.") == read
