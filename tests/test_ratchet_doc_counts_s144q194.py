"""S144-Q-194 slice 1 - six ratchet files get the docstring count guard the census files carry.

A ratchet file holds what is left of a rule in a module-level ``_BASELINE`` dict (rel path -> count) that only
shrinks. A lane that shrinks it edits the dict and not the prose, so a docstring that restates the dict's size goes
stale (the S144-Q-140 / S144-Q-180 shape). Measured 2026-11-11 on 28318cd20: 128 top-level ratchet / ceiling files
hold a module-level dict or set literal and carry no ``test_the_docstring_restates_no_count*`` guard, 72 of them with
a phrase the shared detector reads. This slice takes six whose docstrings hold one such phrase, each a dated
measurement no dict holds, and each with a ``_BASELINE``: s144p124, p137, p139, p141, p160 and p475 (p310 holds
detector config in ``_CM``, not a baseline, and p651 sits on another lane branch, so neither is in this slice).

Each guard is built on ``tests/_census_doc_counts.py`` (so S144-Q-183's shared-detector check binds it), keeps its
dated counts by name, and also reads the ratchet's own nouns ("findings", "hits", "modules", "rows") through
``local_counts``, because a ratchet restates its baseline as findings or rows as often as files. Measured on the
base: p124, p137, p139, p141 and p160 did not name ``_BASELINE`` at all, and p160's title said "(one row aside)"
while its ``_BASELINE`` was empty (the row left in a2abb3bb7), a stale restated size no detector read.
"""

from __future__ import annotations

import importlib

import pytest

_GUARD = "test_the_docstring_restates_no_count_of_the_baseline"
_SLICE1 = (
    "test_ambiguous_name_ratchet_s144p475",
    "test_clamp_expression_ratchet_s144p124",
    "test_collection_idiom_ratchet_s144p141",
    "test_container_builtin_return_ratchet_s144p160",
    "test_dict_fromkeys_ratchet_s144p137",
    "test_dict_iter_unused_half_ratchet_s144p139",
)


def _run_guard(monkeypatch: pytest.MonkeyPatch, stem: str, extra: str | None) -> AssertionError | None:
    module = importlib.import_module(f"tests.{stem}")
    if extra is not None:
        monkeypatch.setattr(module, "__doc__", f"{module.__doc__}\nThe prose said {extra} once.\n")
    guard = getattr(module, _GUARD, None)
    assert callable(guard), f"{stem} carries no {_GUARD}"
    try:
        guard()
    except AssertionError as exc:
        return exc
    return None


@pytest.mark.parametrize("stem", _SLICE1)
def test_each_slice_file_carries_a_guard_that_passes_its_own_docstring(
    monkeypatch: pytest.MonkeyPatch, stem: str
) -> None:
    assert _run_guard(monkeypatch, stem, None) is None


@pytest.mark.parametrize("stem", _SLICE1)
def test_each_slice_docstring_names_the_baseline(stem: str) -> None:
    module = importlib.import_module(f"tests.{stem}")
    assert "``_BASELINE``" in (module.__doc__ or ""), f"{stem} does not point at the dict that holds its baseline"
    assert isinstance(module._BASELINE, dict)


@pytest.mark.parametrize("stem", _SLICE1)
def test_each_guard_turns_red_when_the_docstring_stops_naming_the_baseline(
    monkeypatch: pytest.MonkeyPatch, stem: str
) -> None:
    module = importlib.import_module(f"tests.{stem}")
    monkeypatch.setattr(module, "__doc__", (module.__doc__ or "").replace("``_BASELINE``", "the table"))
    with pytest.raises(AssertionError, match="point at the dict"):
        getattr(module, _GUARD)()


@pytest.mark.parametrize("stem", _SLICE1)
@pytest.mark.parametrize(
    "phrase",
    [
        "seventy files",
        "3 sites",
        "twelve production files",
        "4 findings",
        "a single finding",
        "two modules",
        "three hits",
        "one row",
        "two ``_BASELINE`` rows",
        "(5 since",
    ],
)
def test_a_new_count_turns_each_guard_red(monkeypatch: pytest.MonkeyPatch, stem: str, phrase: str) -> None:
    assert _run_guard(monkeypatch, stem, phrase) is not None, f"{stem} passed {phrase!r}"


@pytest.mark.parametrize("stem", _SLICE1)
@pytest.mark.parametrize("prose", ["the findings it reads", "a row per file", "each module it names"])
def test_prose_without_a_count_keeps_each_guard_green(monkeypatch: pytest.MonkeyPatch, stem: str, prose: str) -> None:
    assert _run_guard(monkeypatch, stem, prose) is None


def test_p160_title_no_longer_restates_a_row_its_empty_baseline_does_not_hold() -> None:
    module = importlib.import_module("tests.test_container_builtin_return_ratchet_s144p160")
    assert module._BASELINE == {}
    assert "row aside" not in (module.__doc__ or "")
