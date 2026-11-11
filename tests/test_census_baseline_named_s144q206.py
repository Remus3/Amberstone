"""S144-Q-206 - the shared census count detector reads "baseline" and "named" qualifiers and a singular count of one.

Filed by cycle 266 (S144-Q-194 slice 4): three restated ``_BASELINE`` sizes passed every guard, because the shared
detector in ``tests/_census_doc_counts.py`` read no count with "baseline" or "named" between the count and the
noun, and no singular "file": "bar one named file" and "the one baseline entry" (p642), "The one baseline row"
(p633). Slice 4 reworded all three; this row decides the detector side.

Decision (measured 2026-11-11 over the 58 guard docstrings that call the detector):

- "baseline" and "named" are DEFAULT qualifiers of both ``stale_counts`` and ``local_counts``, so every guard reads
  them whether or not it names them. No guard docstring held a count with either word before its noun once slice 4
  had landed, so the widening reworded nothing.
- ``stale_counts`` reads the singular "site", "file" and "call" after a count of one ("1", "one", "a single", "the
  sole"), unless "per" follows ("one site per function" is a rule, as ``local_counts`` already holds). S144-Q-193
  had left them plural only because singular prose sat in guard docstrings. The measure found two: p342's "(one
  site, a plug-in hook of an offline CLI)" restated the size of its ``OPERATOR`` rows in ``_SITES`` (a true
  positive, now dropped), and rm443's "the helper swallowing the failure was one call away" (prose, reworded).

A test here is not a test of any one census: it pins the shared shape and the four guards the decision touched.
"""

from __future__ import annotations

import importlib

import pytest

from tests._census_doc_counts import local_counts, stale_counts

_BASELINE_GUARD = "test_the_docstring_restates_no_count_of_the_baseline"
_P633 = ("test_module_docstring_prod_ratchet_s144p633", _BASELINE_GUARD)
_P642 = ("test_up007_union_annotation_zero_ratchet_s144p642", _BASELINE_GUARD)
_P342 = ("test_dynamic_load_census_s144p342", "test_the_docstring_restates_no_count_of_the_sites_dict")
_RM443 = ("test_rm443_core_loader_retry", "test_the_docstring_restates_no_count_beyond_the_census_table")

# The phrases cycle 266 found passing every guard, each with the guard it passed, plus the two this row reworded.
_FILED = [
    (_P642, "bar one named file"),
    (_P642, "the one baseline entry"),
    (_P633, "The one baseline row"),
    (_P342, "one site"),
    (_RM443, "one call away"),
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
    "phrase",
    [
        "two baseline entries",
        "the one baseline entry",
        "3 named sites",
        "Two NAMED calls",
        "four ``baseline`` files",
        "seven named baseline sites",
    ],
)
def test_stale_counts_reads_baseline_and_named_without_being_told(phrase: str) -> None:
    assert stale_counts(f"The prose said {phrase} once.")


@pytest.mark.parametrize(
    "phrase",
    [
        "bar one named file",
        "1 file",
        "One FILE",
        "one site",
        "one call",
        "a single named file",
        "the sole baseline site",
        "A Single CALL",
        "one ``named`` call",
    ],
)
def test_stale_counts_reads_a_singular_noun_after_a_count_of_one(phrase: str) -> None:
    assert stale_counts(f"The prose said {phrase} once.")


def test_a_singular_noun_reads_through_the_guard_qualifiers() -> None:
    assert stale_counts("The prose said one production file once.", qualifiers=("production",))
    assert not stale_counts("The prose said one production file once.")


@pytest.mark.parametrize(
    "phrase",
    [
        "one site per function",
        "a baseline file",
        "the named file",
        "someone file",
        "one filed row",
        "one sitemap",
        "every call",
        "one callback",
        "named sites",
        "two file",
        "S144p1 file",
        "no site",
        "a call away",
    ],
)
def test_stale_counts_skips_singular_prose(phrase: str) -> None:
    assert not stale_counts(f"The prose said {phrase} once.")


def test_the_per_rule_skip_is_singular_only() -> None:
    """A plural count followed by "per" stays read, as it was before this row: the skip widens nothing else."""
    assert stale_counts("The prose said two sites per module once.") == ["two sites"]


@pytest.mark.parametrize(
    "phrase", ["one baseline row", "Two NAMED rows", "two ``baseline`` rows", "the sole named row"]
)
def test_local_counts_reads_baseline_and_named_without_being_told(phrase: str) -> None:
    assert local_counts(f"The prose said {phrase} once.", ("rows?",))


@pytest.mark.parametrize(("guard", "phrase"), _FILED, ids=lambda v: v if isinstance(v, str) else v[0][-5:])
def test_each_filed_phrase_turns_its_guard_red(
    monkeypatch: pytest.MonkeyPatch, guard: tuple[str, str], phrase: str
) -> None:
    assert _run_guard(monkeypatch, guard, phrase) is not None, f"{guard[0]} passed {phrase!r}"


@pytest.mark.parametrize("guard", [_P633, _P642, _P342, _RM443], ids=lambda g: g[0][-5:])
def test_each_guard_is_green_on_its_own_docstring(monkeypatch: pytest.MonkeyPatch, guard: tuple[str, str]) -> None:
    assert _run_guard(monkeypatch, guard, "nothing countable") is None


def test_the_reworded_prose_is_gone() -> None:
    p342 = importlib.import_module("tests.test_dynamic_load_census_s144p342").__doc__ or ""
    rm443 = importlib.import_module("tests.test_rm443_core_loader_retry").__doc__ or ""
    assert "(one site," not in p342
    assert "a plug-in hook of an offline CLI" in p342
    assert "one call away" not in " ".join(rm443.split())
