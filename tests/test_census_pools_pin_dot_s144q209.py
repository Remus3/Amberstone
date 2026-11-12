r"""S144-Q-209 - the p337 "pools" pin reads no count after a dot and no "pools" compound head.

Filed by cycle 269: the private "pools" pin ``_pool_counts`` in ``tests/test_thread_pool_census_s144p337.py`` is a
widened ``local_counts`` built on the shared ``COUNT`` of ``tests/_census_doc_counts.py``, but its lookbehind was
``(?<![\w-])``, so "1.2 pools" read "2 pools" and "v16.18 pools" read "18 pools" (probed 2026-11-11). The shared
readers read no count right after a dot since S144-Q-207. The same root (a shared rule that never reached the one
private pin) left the S144-Q-207 compound-head rule out too: the pin ended on a bare word boundary, so "two pools-wide"
read "two pools" and "one pools:x" read "one pools".

Decision (measured 2026-11-11 through the p337 guard on its own docstring, which reads ["7 pools"] before and after):

- The pin takes the lookbehind of ``local_counts``, ``(?<![\w.-])``: no count right after a word character, a dot
  or a hyphen. A count after a full stop and a space stays read ("done. 2 pools").
- The noun ends on the shared ``END``: "pools" followed by "-" or ":" and a word character is a compound head and is
  not read. "3 pools: a, b" and "two pools - each" stay read.
- The S144-Q-195 docstring named "both pools" and "a pair of pools" as blind spots that pass; since S144-Q-205 put
  the pair words in the shared ``COUNT`` the pin reads both, so that prose now names only the five-word limit.

A test here is not a test of the p337 census: it pins the private pin and the p337 guard that calls it.
"""

from __future__ import annotations

import importlib

import pytest

_P337 = "tests.test_thread_pool_census_s144p337"
_GUARD = "test_the_docstring_restates_no_count_of_the_owned_pools"


def _pool_counts(text: str) -> list[str]:
    return importlib.import_module(_P337)._pool_counts(text)


@pytest.mark.parametrize(
    "phrase",
    [
        "1.2 pools",
        "v16.18 pools",
        "16.18 named pools",
        "3.0 ``with`` pools",
        "two pools-wide",
        "one pools:x",
        "3 Pools-only",
        "seven long-lived pools-deep",
        "S144-Q-140 pools",
        "x-2 named pools",
        "S144 pools",
    ],
)
def test_the_pin_reads_no_id_no_decimal_and_no_compound_head(phrase: str) -> None:
    assert _pool_counts(f"The prose said {phrase} once.") == []


@pytest.mark.parametrize(
    ("phrase", "read"),
    [
        ("done. 2 pools", ["2 pools"]),
        ("3 pools: a, b", ["3 pools"]),
        ("two pools - each", ["two pools"]),
        ("two pools.", ["two pools"]),
        ("7 pools", ["7 pools"]),
        ("both pools", ["both pools"]),
        ("a pair of pools", ["a pair of pools"]),
        ("1,200 pools", ["1,200 pools"]),
    ],
)
def test_the_pin_still_reads_a_count(phrase: str, read: list[str]) -> None:
    assert _pool_counts(f"The prose said {phrase} once.") == read


def test_the_p337_docstring_reads_only_its_kept_measurement() -> None:
    module = importlib.import_module(_P337)
    assert _pool_counts(module.__doc__ or "") == ["7 pools"]


def _run_guard(monkeypatch: pytest.MonkeyPatch, extra: str) -> AssertionError | None:
    module = importlib.import_module(_P337)
    monkeypatch.setattr(module, "__doc__", f"{module.__doc__}\nThe prose said {extra} once.\n")
    try:
        getattr(module, _GUARD)()
    except AssertionError as exc:
        return exc
    return None


@pytest.mark.parametrize("phrase", ["1.2 pools", "two pools-wide"])
def test_the_p337_guard_passes_a_decimal_and_a_compound_head(monkeypatch: pytest.MonkeyPatch, phrase: str) -> None:
    assert _run_guard(monkeypatch, phrase) is None


@pytest.mark.parametrize("phrase", ["2 pools", "both pools"])
def test_the_p337_guard_still_fails_a_restated_count(monkeypatch: pytest.MonkeyPatch, phrase: str) -> None:
    assert _run_guard(monkeypatch, phrase) is not None


def test_the_p337_pin_docstring_names_no_pair_word_as_a_blind_spot() -> None:
    module = importlib.import_module(_P337)
    doc = module.test_the_pool_count_pin_reads_any_case_and_any_word_between.__doc__ or ""
    assert "both pools" not in doc and "a pair of pools" not in doc, "the pin reads pair words since S144-Q-205"
