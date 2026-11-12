r"""S144-Q-210 - the p337 "pools" pin's lazy span never runs past a "pools" it already turned down.

Filed by cycle 270 (verifier nit on S144-Q-209): the private "pools" pin ``_pool_counts`` in
``tests/test_thread_pool_census_s144p337.py`` lets any five non-space words sit between a count and "pools". When the
first "pools" after a count is a compound head ("pools-wide", "pools:x", rejected by the shared ``END`` since
S144-Q-209), the lazy span did not stop there: it took that word as a between-word and ran on to a later "pools".
Probed 2026-11-11: "7 pools-wide 7 pools" read the one span "7 pools-wide 7 pools", not the kept "7 pools", so the
p337 guard went red on prose that restates only the kept measurement (a false red, failing closed); "3 pools:x both
pools" read one span where only "both pools" is a count.

Decision: a between-word may not itself start with "pools" (any case, past any leading punctuation such as
backticks): ``(?!\W*pools\b)`` ahead of each between-word. A count whose first "pools" is turned down is therefore not
read at all, and the later count is read on its own. Narrower than barring every between-word that holds a count
(a "3 files: 7 pools" span is still read whole, failing closed): that wider rule would stop reading "two 1.2 pools",
so it is left as named over-reach in the pin's docstring.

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
    ("phrase", "read"),
    [
        ("7 pools-wide 7 pools", ["7 pools"]),
        ("3 pools:x both pools", ["both pools"]),
        ("two Pools-only and 3 pools", ["3 pools"]),
        ("one ``pools-wide`` x 2 pools", ["2 pools"]),
        ("two POOLS:a b pools", []),
        ("two pools-wide pools", []),
    ],
)
def test_the_span_stops_at_a_turned_down_pools(phrase: str, read: list[str]) -> None:
    assert _pool_counts(f"The prose said {phrase} once.") == read


@pytest.mark.parametrize(
    ("phrase", "read"),
    [
        ("two pools", ["two pools"]),
        ("two ``with`` pools", ["two ``with`` pools"]),
        ("two are the long-lived ``module-level`` pools", ["two are the long-lived ``module-level`` pools"]),
        ("7 pools, and two pools", ["7 pools", "two pools"]),
        ("two pool-like pools", ["two pool-like pools"]),
        ("two subpools and pools", ["two subpools and pools"]),
        ("two poolside pools", ["two poolside pools"]),
        ("3 files: 7 pools", ["3 files: 7 pools"]),
    ],
)
def test_the_pin_still_reads_a_span_with_no_turned_down_pools(phrase: str, read: list[str]) -> None:
    assert _pool_counts(f"The prose said {phrase} once.") == read


def test_the_p337_docstring_reads_only_its_kept_measurement() -> None:
    module = importlib.import_module(_P337)
    assert _pool_counts(module.__doc__ or "") == ["7 pools"]


def _run_guard(monkeypatch: pytest.MonkeyPatch, doc: str) -> AssertionError | None:
    module = importlib.import_module(_P337)
    monkeypatch.setattr(module, "__doc__", doc)
    try:
        getattr(module, _GUARD)()
    except AssertionError as exc:
        return exc
    return None


def test_the_p337_guard_passes_its_kept_count_after_a_compound_head(monkeypatch: pytest.MonkeyPatch) -> None:
    doc = importlib.import_module(_P337).__doc__ or ""
    assert doc.count(": 7 pools.") == 1, "the kept measurement moved; re-anchor this test"
    assert _run_guard(monkeypatch, doc.replace(": 7 pools.", ": 7 pools-wide 7 pools.")) is None


def test_the_p337_guard_still_fails_a_count_after_a_compound_head(monkeypatch: pytest.MonkeyPatch) -> None:
    doc = importlib.import_module(_P337).__doc__ or ""
    assert _run_guard(monkeypatch, f"{doc}\nThe prose said 7 pools-wide 2 pools once.\n") is not None


def test_the_p337_pin_docstring_names_the_rule() -> None:
    module = importlib.import_module(_P337)
    assert "S144-Q-210" in (module._pool_counts.__doc__ or ""), "the pin's docstring names the span rule"
