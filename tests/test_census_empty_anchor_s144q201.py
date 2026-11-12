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

S144-Q-213 (the verifier's nits on S144-Q-212), measured 2026-11-11 the same way: the conditional exemption was a
fixed-width lookbehind, so "if  it is empty" (two spaces), "if the rows are empty", "when / unless / whether it is
empty" and "if _NAMED is empty" were read as counts; "rows are empty-handed" was read; "rows remained / stayed
empty", "it has been empty" and "rows are both empty" were unread and named nowhere. Decided per form: a pin whose
own clause (the text back to the last . ; : ! ? , or parenthesis) holds if / when / whenever / unless / whether /
until is a condition and unread, whatever the anchor and the spacing; "empty" followed by a hyphen and a word is a
compound and unread; remained / stayed / has been / have been / had been are read as the verb and "both" as the
adverb. A condition clause closed by a comma or a parenthesis does not exempt the claim after it ("if it runs, the
rows are empty" and "(if it runs) the rows are empty" are read).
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
    "rows remained empty",
    "the rows stayed empty",
    "it has been empty",
    "they have been empty",
    "the rows had been empty",
    "rows are both empty",
    "if it runs, the rows are empty",
    "(if it runs) the rows are empty",
    "it is empty if the scan ran",
]
_P373_READ = _SHARED_READ + [
    "_NAMED is empty",
    "``_NAMED`` IS EMPTY",
    "_NAMED stays empty",
    "``_NAMED`` was empty",
    "_NAMED has been empty",
]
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
    "the baselines remained empty",
]
_P373_UNREAD = ["skip it if _NAMED is empty", "skip it when ``_NAMED`` stays empty"]
_P433_UNREAD = ["skip it if ``_OPEN_BASELINE`` is empty", "skip it unless _SHELLOUT_BASELINE is empty"]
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
    "skip the file if  it is empty",
    "skip the file if\n    it is empty",
    "skip it if the rows are empty",
    "skip it when it is empty",
    "skip it WHENEVER they are empty",
    "skip it unless they are empty",
    "ask whether both are empty",
    "wait until the rows are empty",
    "skip it (if it is empty)",
    "the rows are empty-handed",
    "it is EMPTY-handed",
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


@pytest.mark.parametrize(("guard", "phrase"), [(_P373, p) for p in _P373_UNREAD] + [(_P433, p) for p in _P433_UNREAD])
def test_a_conditional_dict_name_pin_stays_green(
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
    for phrase in ("whenever / unless / whether / until", "has been", "empty-handed", "Reverses if:"):
        assert phrase in flat, f"{guard[0]}: the guard docstring must state the S144-Q-213 scope ({phrase!r})"
