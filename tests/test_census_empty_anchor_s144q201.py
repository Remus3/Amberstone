"""S144-Q-201 - the p373 and p433 docstring guards read "they / both / rows are empty" and the named dicts.

Measured 2026-11-11 by appending each phrase to the module docstring and calling the guard:

- p373's anchored "is / are empty" (S144-Q-198) read only ``_NAMED``, "it" and "dict(s)" before it, so "they are
  empty", "both are empty" and "the named rows are empty" passed it. It also passed "no rows" and "no named rows",
  which p433 has read since S144-Q-193.
- p433 (same shape, the sibling) read only "baseline(s)" before it, so "they are empty", "both are empty", "it is
  empty" and the named dicts themselves ("``_OPEN_BASELINE`` is empty") passed it: ``\\bbaselines?`` finds no word
  boundary inside "_OPEN_BASELINE" and cannot cross the closing backticks.

Both guards now read "it", "they", "both", "dict(s)", "row(s)" and their own dict names before "is / are empty".
Unanchored prose ("the queue is empty") and the accepted unread forms named in each guard's docstring stay green.

S144-Q-212 (the verifier's nit on S144-Q-201), measured 2026-11-11 the same way: both anchors passed "it's empty",
"both are now empty", "the rows are all empty", "it was empty" and "rows remain empty", and read the conditional
"skip the file if it is empty" as a count. Decided per form: the anchors now also read was / were / remain(s) /
stay(s) and the contractions 's / 're as the verb, and one optional now / all / still / already / also between the
verb and "empty"; "if it / they ..." is a condition, not a count, so it stays unread. "is not empty" is not a zero
count and stays unread. Accepted unread forms, named in each guard's docstring: "the table is empty", "it became
empty", "they are entirely empty".
"""

from __future__ import annotations

import importlib

import pytest

_P373 = ("test_variable_mode_open_census_s144p373", "test_the_docstring_restates_no_count_of_the_named_rows")
_P433 = ("test_text_open_and_shellout_census_s144p433", "test_the_docstring_restates_no_count_of_the_baselines")


def _run_guard(monkeypatch: pytest.MonkeyPatch, guard: tuple[str, str], extra: str) -> AssertionError | None:
    module = importlib.import_module(f"tests.{guard[0]}")
    monkeypatch.setattr(module, "__doc__", f"{module.__doc__}\nThe prose said {extra} once.\n")
    try:
        getattr(module, guard[1])()
    except AssertionError as exc:
        return exc
    return None


_SHARED_READ = [
    "they are empty",
    "THEY ARE EMPTY",
    "both are empty",
    "it is empty",
    "both dicts are empty",
    "the dict is empty",
    "rows are empty",
    "the row is empty",
    "the named rows are empty",
    "no rows",
    "no named rows",
    "it's empty",
    "they're empty",
    "both are now empty",
    "the rows are all empty",
    "it was empty",
    "the rows were empty",
    "rows remain empty",
    "the row remains empty",
    "both stay empty",
    "it stays EMPTY",
    "they are still empty",
    "the dicts are already empty",
    "both are also empty",
]
_P373_READ = _SHARED_READ + ["_NAMED is empty", "``_NAMED`` IS EMPTY", "_NAMED stays empty", "``_NAMED`` was empty"]
_P433_READ = _SHARED_READ + [
    "both baselines are empty",
    "the baseline is empty",
    "_OPEN_BASELINE is empty",
    "``_OPEN_BASELINE`` is empty",
    "``_SHELLOUT_BASELINE`` is EMPTY",
    "_SHELLOUT_BASELINE is empty",
    "``_OPEN_BASELINE`` remains empty",
    "the baselines were empty",
    "both baselines are now empty",
]
_UNREAD = [
    "the queue is empty",
    "the list is empty",
    "stdout is empty",
    "edit is empty",
    "the table is empty",
    "it became empty",
    "they are entirely empty",
    "a row is emptied",
    "they are emptying",
    "skip the file if it is empty",
    "skip it if they're empty",
    "skip it IF it was empty",
    "it is not empty",
    "the rows are not empty",
    "the split's empty",
    "edit's empty",
]


@pytest.mark.parametrize("phrase", _P373_READ)
def test_p373_reads_an_anchored_empty(monkeypatch: pytest.MonkeyPatch, phrase: str) -> None:
    assert _run_guard(monkeypatch, _P373, phrase) is not None, f"p373 passed {phrase!r}"


@pytest.mark.parametrize("phrase", _P433_READ)
def test_p433_reads_an_anchored_empty(monkeypatch: pytest.MonkeyPatch, phrase: str) -> None:
    assert _run_guard(monkeypatch, _P433, phrase) is not None, f"p433 passed {phrase!r}"


@pytest.mark.parametrize("guard", [_P373, _P433], ids=["p373", "p433"])
@pytest.mark.parametrize("phrase", _UNREAD)
def test_unanchored_or_accepted_empty_prose_stays_green(
    monkeypatch: pytest.MonkeyPatch, guard: tuple[str, str], phrase: str
) -> None:
    assert _run_guard(monkeypatch, guard, phrase) is None, f"{guard[0]} went red on {phrase!r}"


@pytest.mark.parametrize("guard", [_P373, _P433], ids=["p373", "p433"])
def test_both_guards_are_green_on_their_own_docstring(guard: tuple[str, str]) -> None:
    getattr(importlib.import_module(f"tests.{guard[0]}"), guard[1])()


@pytest.mark.parametrize("guard", [_P373, _P433], ids=["p373", "p433"])
def test_each_guard_names_its_accepted_unread_forms(guard: tuple[str, str]) -> None:
    doc = getattr(importlib.import_module(f"tests.{guard[0]}"), guard[1]).__doc__ or ""
    flat = " ".join(doc.split())
    for phrase in ("the table is empty", "it became empty", "they are entirely empty"):
        assert phrase in flat, f"{guard[0]}: the guard docstring must name {phrase!r} as an accepted unread form"
