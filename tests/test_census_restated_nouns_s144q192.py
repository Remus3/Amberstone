"""S144-Q-192 - four census guards read "entries", "classes", "spawns" and "sleeps" counts.

The verifier of S144-Q-187 slice 3 (8d5fd1307) filed counts that four census docstring guards still passed, each a
count of the dict the module docstring already names. Measured 2026-11-11 by appending the phrase to the module
docstring and calling the guard:

- p347 (Popen lifecycle): "four classes", "fourteen spawns" and "14 entries";
- p357 (sleep under lock): "two sleeps" and "2 entries";
- p334 (subprocess no window): "28 entries";
- p374 (subprocess text encoding): "three entries".

"<count> entries" is a count of any dict, so the shared detector (``stale_counts`` in ``tests/_census_doc_counts.py``)
now reads it beside "sites", "files" and "calls"; none of the census guard docstrings held one when it was added.
"classes", "spawns" and "sleeps" are the nouns of one census each, so they are read by that guard's own
``local_counts`` call. Two p347 sentences that used those nouns as prose were reworded: "A row may name two
classes" (a rule, now "several classes") and "the one spawn shape" (now "the only spawn shape").
"""

from __future__ import annotations

import importlib

import pytest

from tests._census_doc_counts import stale_counts

_P347 = ("test_popen_lifecycle_census_s144p347", "test_the_docstring_restates_no_count_of_the_rows")
_P357 = ("test_sleep_under_lock_census_s144p357", "test_the_docstring_restates_no_count_of_the_rows")
_P334 = ("test_subprocess_no_window_census_s144p334", "test_the_docstring_restates_no_count_of_the_baseline")
_P374 = ("test_subprocess_text_encoding_census_s144p374", "test_the_docstring_restates_no_count_of_the_baseline")

# The phrases S144-Q-192 filed against 8d5fd1307, each with the guard it passed.
_FILED = [
    (_P347, "four classes"),
    (_P347, "fourteen spawns"),
    (_P347, "14 entries"),
    (_P357, "two sleeps"),
    (_P357, "2 entries"),
    (_P334, "28 entries"),
    (_P374, "three entries"),
]

# Same shapes, spelled the other ways the shared count words allow.
_VARIANTS = [
    (_P347, "one class"),
    (_P347, "Four CLASSES"),
    (_P347, "one spawn"),
    (_P347, "fourteen ``Popen`` spawns"),
    (_P357, "one sleep"),
    (_P357, "Two named SLEEPS"),
]


def _run_guard(monkeypatch: pytest.MonkeyPatch, guard: tuple[str, str], extra: str) -> AssertionError | None:
    module = importlib.import_module(f"tests.{guard[0]}")
    monkeypatch.setattr(module, "__doc__", f"{module.__doc__}\nThe prose said {extra} once.\n")
    try:
        getattr(module, guard[1])()
    except AssertionError as exc:
        return exc
    return None


@pytest.mark.parametrize("phrase", ["14 entries", "three entries", "Twenty-eight ENTRIES", "28 offending entries"])
def test_the_shared_detector_reads_entries(phrase: str) -> None:
    assert stale_counts(f"The prose said {phrase} once.", qualifiers=("offending",))


# S144-Q-193 made the shared noun read the singular too, so "S144-Q-140 entry" now reads "140 entry", as
# "S144-Q-140 sites" always read "140 sites"; "directory entry" stands in for it as singular prose.
@pytest.mark.parametrize("phrase", ["an entry that stops offending", "every entry", "directory entry"])
def test_the_shared_detector_skips_entry_prose(phrase: str) -> None:
    assert not stale_counts(f"The prose said {phrase} once.")


@pytest.mark.parametrize(("guard", "phrase"), _FILED + _VARIANTS, ids=lambda v: v if isinstance(v, str) else v[0])
def test_each_filed_phrase_turns_its_guard_red(
    monkeypatch: pytest.MonkeyPatch, guard: tuple[str, str], phrase: str
) -> None:
    assert _run_guard(monkeypatch, guard, phrase) is not None, f"{guard[0]} passed {phrase!r}"


@pytest.mark.parametrize("guard", [_P347, _P357, _P334, _P374], ids=lambda g: g[0])
def test_each_guard_is_green_on_its_own_docstring(monkeypatch: pytest.MonkeyPatch, guard: tuple[str, str]) -> None:
    assert _run_guard(monkeypatch, guard, "nothing countable") is None


@pytest.mark.parametrize(
    "phrase", ["several classes", "the only spawn shape", "a sleep", "the sleep there", "one class per row"]
)
def test_p347_and_p357_prose_shapes_stay_green(monkeypatch: pytest.MonkeyPatch, phrase: str) -> None:
    for guard in (_P347, _P357):
        assert _run_guard(monkeypatch, guard, phrase) is None, f"{guard[0]} went red on {phrase!r}"
