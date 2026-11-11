"""S144-Q-205 - the shared census count detector reads "both", "either", "neither" and "a pair of" before a noun.

The verifier of S144-Q-194 slice 3 (e15704eb9) found that ``tests/_census_doc_counts.py`` read no word that counts
two, so "both rows" or "a pair of entries" restated a dict's size and passed every docstring guard. Each of those
words claims exactly two of its noun: once the dict holds one row or three, the phrase is stale, the same shape as
"two rows". So the shared ``COUNT`` reads them, and so does every guard built on ``stale_counts`` or
``local_counts``.

Measured 2026-11-11 before the change, by widening the word list and calling every docstring guard on its own
module docstring: no guard docstring held one of these words before a noun it reads, so the widening newly reads
no live phrase and nothing was reworded. The pair words those docstrings do hold are pronouns, conjunctions or
come before a noun their guard does not read ("Both are rewritten", "neither WITH nor FINALLY", "both contexts",
"Neither rule").

Not read, on purpose:
- a pronoun with no noun after it. The verifier's mutant "both stay in ``_BASELINE``" names no noun, and the
  detector reads a count only before a noun, so it passes; reading every "both" would redden the guard docstrings
  that use it as a pronoun.
- "a couple of": it is not an exact count.

Read although it is no count: the conjunction before a counted noun ("either sites or files", "neither files nor
calls"). No guard docstring held one on 2026-11-11; such prose is reworded or kept by name.
"""

from __future__ import annotations

import ast
import importlib
from pathlib import Path

import pytest

from tests._census_doc_counts import local_counts, stale_counts

_TESTS = Path(__file__).resolve().parent
_GUARD_PREFIX = "test_the_docstring_restates_no_count"


def _guards() -> list[tuple[str, str]]:
    out = []
    for path in sorted(_TESTS.glob("test_*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        out.extend(
            (path.stem, node.name)
            for node in tree.body
            if isinstance(node, ast.FunctionDef) and node.name.startswith(_GUARD_PREFIX)
        )
    return out


_ALL_GUARDS = _guards()

# Guards whose own nouns ``local_counts`` reads, each with a pair phrase over one of those nouns.
_LOCAL = [
    (("test_ruf050_ruf070_ratchet_s144p516", "test_the_docstring_restates_no_count_of_the_baseline"), "both findings"),
    (("test_ruf050_ruf070_ratchet_s144p516", "test_the_docstring_restates_no_count_of_the_baseline"), "either row"),
    (
        ("test_wildcard_bind_census_s144p333", "test_the_docstring_restates_no_count_of_the_sanctioned_rows"),
        "neither row",
    ),
    (
        ("test_thread_loop_survival_census_s144p359", "test_the_docstring_restates_no_count_of_the_rows"),
        "a pair of threads",
    ),
    (
        ("test_xml_parser_import_census_s144p442", "test_the_docstring_restates_no_count_of_the_census_rows"),
        "Both parser modules",
    ),
    (
        (
            "test_zero_reference_defs_census_s144p498",
            "test_the_docstring_restates_no_count_of_the_exemptions_or_removals",
        ),
        "both removed names",
    ),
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
        "both sites",
        "both files",
        "both calls",
        "both entries",
        "either entry",
        "neither entry",
        "a pair of files",
        "A  PAIR  OF calls",
        "Both production calls",
        "BOTH ``production`` sites",
    ],
)
def test_the_shared_detector_reads_a_pair_word(phrase: str) -> None:
    assert stale_counts(f"The prose said {phrase} once.", qualifiers=("production",)) == [phrase]


@pytest.mark.parametrize(
    "phrase", ["both rows", "either row", "neither row", "a pair of rows", "Both ``_ROWS`` rows", "both named rows"]
)
def test_the_shared_local_shape_reads_a_pair_word(phrase: str) -> None:
    assert local_counts(f"The prose said {phrase} once.", ("rows?",), ("named",)) == [phrase]


@pytest.mark.parametrize(
    "phrase",
    [
        "both stay in ``_BASELINE``",
        "Both are rewritten",
        "neither WITH nor FINALLY",
        "either side",
        "both.",
        "neither, none exists",
        "a pair files",
        "a couple of files",
        "a couple of rows",
        "eitherrow",
        "neither-row",
        "both rows per function",
        "bothfiles",
    ],
)
def test_pair_word_prose_without_a_counted_noun_is_not_read(phrase: str) -> None:
    doc = f"The prose said {phrase} once."
    assert not stale_counts(doc)
    assert not local_counts(doc, ("rows?",), ("named",))


def test_a_conjunction_before_a_counted_noun_is_read() -> None:
    assert stale_counts("A rule holds either sites or files.") == ["either sites"]
    assert local_counts("It names neither rows nor names.", ("rows?",)) == ["neither rows"]


def test_the_guard_scan_finds_the_guards() -> None:
    assert len(_ALL_GUARDS) >= 53, f"too few docstring guards found, the scan is broken: {_ALL_GUARDS}"


@pytest.mark.parametrize("phrase", ["both files", "a pair of entries", "either entry", "neither entry"])
def test_every_docstring_guard_turns_red_on_a_pair_word(monkeypatch: pytest.MonkeyPatch, phrase: str) -> None:
    green = [g[0] for g in _ALL_GUARDS if _run_guard(monkeypatch, g, phrase) is None]
    assert not green, f"these docstring guards passed {phrase!r}: {green}"


@pytest.mark.parametrize(("guard", "phrase"), _LOCAL, ids=lambda v: v if isinstance(v, str) else v[0])
def test_a_pair_word_over_a_guards_own_noun_turns_it_red(
    monkeypatch: pytest.MonkeyPatch, guard: tuple[str, str], phrase: str
) -> None:
    assert _run_guard(monkeypatch, guard, phrase) is not None, f"{guard[0]} passed {phrase!r}"


def test_every_docstring_guard_is_green_on_its_own_docstring_and_pronoun_prose(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    red = [g[0] for g in _ALL_GUARDS if _run_guard(monkeypatch, g, "both stay; neither is a row") is not None]
    assert not red, f"these docstring guards went red on pronoun prose or their own docstring: {red}"
