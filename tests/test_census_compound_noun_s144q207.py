"""S144-Q-207 - the shared census count detector reads no compound-noun head and no decimal fraction as a count.

Filed by the cycle-267 verifier: both branches of ``stale_counts`` in ``tests/_census_doc_counts.py`` read a count
before a noun that is only the head of a hyphenated or colon compound ("one site-wide rule" read "one site", "one
file:line" read "one file", "two calls-deep" read "two calls"), and read "1.1 file" as "1 file". None of those
counts sites, files or calls: the first counts rules, the second citations, the third a depth, the last is a version
or section number.

Decision (measured 2026-11-11 over every guard docstring that calls the detector, through each guard's own call):

- A noun is read only when it is not followed by "-" or ":" and then a word character, in ``stale_counts`` and, the
  same root, in ``local_counts``. "3 sites: a, b and c" (a colon then a space) and "two files - each" stay read.
- A ``stale_counts`` count is not read right after a dot ("1.1 file", "16.18 files"). ``local_counts`` already read
  no count after a dot, a hyphen or a word character. A count after a hyphen stays read in ``stale_counts`` (the
  "140" in "S144-Q-140 sites" is one, as before), and so does a count after a sentence's full stop and a space.
- The measure found no guard docstring whose reads changed, so the change reworded nothing.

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
    "phrase",
    [
        "one site-wide rule",
        "one file:line",
        "two calls-deep",
        "1.1 file",
        "16.18 files",
        "3 files-only",
        "seven sites:wide",
        "one named file-level",
        "a single call-site",
        "the sole entry-level",
        "two entries:x",
        "v2.3 sites",
    ],
)
def test_stale_counts_skips_compound_heads_and_decimals(phrase: str) -> None:
    assert stale_counts(f"The prose said {phrase} once.") == []


@pytest.mark.parametrize(
    ("phrase", "read"),
    [
        ("3 sites: a, b and c", "3 sites"),
        ("two files - each", "two files"),
        ("seven sites.", "seven sites"),
        ("one file.", "one file"),
        ("two calls-", "two calls"),
        ("four entries, then", "four entries"),
        ("S144-Q-140 sites", "140 sites"),
        ("done. 2 files", "2 files"),
        ("one call:", "one call"),
        ("ten sites-\nwide", "ten sites"),
    ],
)
def test_stale_counts_still_reads_a_count_beside_punctuation(phrase: str, read: str) -> None:
    assert stale_counts(f"The prose said {phrase} once.") == [read]


@pytest.mark.parametrize("phrase", ["two rows-wide", "one row:col", "3 named rows-only", "1.2 rows"])
def test_local_counts_skips_compound_heads_and_decimals(phrase: str) -> None:
    assert local_counts(f"The prose said {phrase} once.", ("rows?",)) == []


@pytest.mark.parametrize(
    ("phrase", "read"), [("3 rows: a, b", "3 rows"), ("one row - the last", "one row"), ("two rows.", "two rows")]
)
def test_local_counts_still_reads_a_count_beside_punctuation(phrase: str, read: str) -> None:
    assert local_counts(f"The prose said {phrase} once.", ("rows?",)) == [read]


@pytest.mark.parametrize("guard", [_P342, _P642], ids=lambda g: g[0][-5:])
@pytest.mark.parametrize("phrase", ["one site-wide rule", "one file:line", "1.1 file", "two rows-wide"])
def test_a_guard_passes_a_compound_head(monkeypatch: pytest.MonkeyPatch, guard: tuple[str, str], phrase: str) -> None:
    assert _run_guard(monkeypatch, guard, phrase) is None


@pytest.mark.parametrize("guard", [_P342, _P642], ids=lambda g: g[0][-5:])
@pytest.mark.parametrize("phrase", ["3 sites: a, b and c", "two files - each"])
def test_a_guard_still_fails_a_count_before_punctuation(
    monkeypatch: pytest.MonkeyPatch, guard: tuple[str, str], phrase: str
) -> None:
    assert _run_guard(monkeypatch, guard, phrase) is not None
