r"""S144-Q-211 - the shared census ``END`` sees a compound past closing backticks.

Filed by cycle 271: the shared ``END`` in ``tests/_census_doc_counts.py`` turns a noun down as a compound head when
"-" or ":" and a word character follow it (S144-Q-207), but it looked only at the character right after the noun.
When closing backticks sat between the noun and the "-", the noun was read. Probed 2026-11-11: through the p337
"pools" pin (which allows punctuation such as backticks before "pools") "one ``pools``-wide" read "one ``pools";
through the shared readers "two ``_X`` sites``-wide" read "two ``_X`` sites" in ``local_counts`` and "two
sites``-wide" read "two sites" in ``stale_counts``. "two ``sites``-wide" was read by neither shared reader, before or
after: their noun must follow whitespace, so a noun opened by backticks is not read at all (named here, not changed).

Decision: the fix is in the shared module, not the p337 pin, so every reader that ends on ``END`` turns the
compound down the same way: ``END`` skips any closing backticks before the compound check, ``\b(?!`*[-:]\w)``.
"two ``pools``: a" (a colon then a space), "two ``pools``." and "two ``pools`` stay" are still read.

Measured 2026-11-11 over all 5464 tracked .py, .md and .txt files, old ``END`` against new, through ``stale_counts``
(qualifiers "production", "test"), ``local_counts`` with the noun fragment ``\w+`` and the p337 pin: no file's reads
changed, so the change reworded no guard docstring.

A test here is not a test of any one census: it pins the shared ``END`` and the readers that use it.
"""

from __future__ import annotations

import importlib

import pytest

from tests._census_doc_counts import local_counts, stale_counts

_P337 = "tests.test_thread_pool_census_s144p337"


def _pool_counts(text: str) -> list[str]:
    return importlib.import_module(_P337)._pool_counts(text)


def _said(phrase: str) -> str:
    return f"The prose said {phrase} once."


@pytest.mark.parametrize(
    ("phrase", "read"),
    [
        ("one ``pools``-wide", []),
        ("two ``pools``:x", []),
        ("one `pools`-wide", []),
        ("two ``pools``-wide x 2 pools", ["2 pools"]),
    ],
)
def test_the_pools_pin_turns_down_a_backticked_compound_head(phrase: str, read: list[str]) -> None:
    assert _pool_counts(_said(phrase)) == read


@pytest.mark.parametrize(
    ("phrase", "read"),
    [
        ("two ``pools`` stay", ["two ``pools"]),
        ("two ``pools``: a and b", ["two ``pools"]),
        ("two ``pools``.", ["two ``pools"]),
        ("two ``pools``- each", ["two ``pools"]),
        ("two ``pools``-", ["two ``pools"]),
    ],
)
def test_the_pools_pin_still_reads_a_backticked_noun_with_no_compound(phrase: str, read: list[str]) -> None:
    assert _pool_counts(_said(phrase)) == read


@pytest.mark.parametrize(
    ("phrase", "read"),
    [
        ("two sites``-wide", []),
        ("1 file``:line", []),
        ("two sites`-wide", []),
        ("two sites`` stay", ["two sites"]),
        ("two sites``: a", ["two sites"]),
    ],
)
def test_stale_counts_ends_on_the_compound_past_backticks(phrase: str, read: list[str]) -> None:
    assert stale_counts(_said(phrase)) == read


@pytest.mark.parametrize(
    ("phrase", "read"),
    [
        ("two ``_X`` rows``-wide", []),
        ("two rows``:x", []),
        ("two ``_X`` rows`` stay", ["two ``_X`` rows"]),
        ("two rows``: a", ["two rows"]),
    ],
)
def test_local_counts_ends_on_the_compound_past_backticks(phrase: str, read: list[str]) -> None:
    assert local_counts(_said(phrase), ("rows?",)) == read


def test_a_noun_opened_by_backticks_stays_unread_by_the_shared_readers() -> None:
    """Named, not changed: the shared readers need whitespace before the noun, so "``sites``" is not read at all."""
    assert stale_counts(_said("two ``sites`` stay")) == []
    assert local_counts(_said("two ``rows`` stay"), ("rows?",)) == []


def test_the_p337_docstring_reads_only_its_kept_measurement() -> None:
    module = importlib.import_module(_P337)
    assert _pool_counts(module.__doc__ or "") == ["7 pools"]
