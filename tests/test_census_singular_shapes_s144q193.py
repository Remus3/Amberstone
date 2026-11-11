"""S144-Q-193 - seven census guards read singular, "a single" / "the sole" and their own missing count nouns.

The verifier of S144-Q-187 slice 4 (39df57d0c) filed shapes the seven slice-4 guards (p316, p333, p359, p373, p433,
p442, p498) still passed. Measured 2026-11-11 by appending each phrase to the module docstring and calling the guard,
every one passed except p373 "zero rows" (closed by S144-Q-190):

- all seven: "one entry" (the shared nouns read only the plural, S144-Q-192), "a single" and "the sole";
- p433: "_OPEN_BASELINE holds one row" and "no rows"; p373: "_NAMED is empty";
- p498: "_REMOVED lists four names"; p442: "one import statement"; p316: "those four spellings".

"a single" and "the sole" are counts of one, so the shared ``COUNT`` in ``tests/_census_doc_counts.py`` reads them,
and so does every guard that builds on it; the shared nouns read "entry" as well as "entries". Neither shape was in
any census guard docstring when it was added. The rest are the nouns of one census each, read by that guard alone.
Two test names outside the docstring guards restated a dict's size and were renamed: p498's "the four removed
symbols" (its ``_REMOVED`` comment too) and p333's "the only wildcard bind".
"""

from __future__ import annotations

import importlib
import io
import tokenize
from pathlib import Path

import pytest

from tests._census_doc_counts import local_counts, stale_counts

_P316 = ("test_unsafe_call_census_s144p316", "test_the_docstring_restates_no_count_of_the_production_only_names")
_P333 = ("test_wildcard_bind_census_s144p333", "test_the_docstring_restates_no_count_of_the_sanctioned_rows")
_P359 = ("test_thread_loop_survival_census_s144p359", "test_the_docstring_restates_no_count_of_the_rows")
_P373 = ("test_variable_mode_open_census_s144p373", "test_the_docstring_restates_no_count_of_the_named_rows")
_P433 = ("test_text_open_and_shellout_census_s144p433", "test_the_docstring_restates_no_count_of_the_baselines")
_P442 = ("test_xml_parser_import_census_s144p442", "test_the_docstring_restates_no_count_of_the_census_rows")
_P498 = ("test_zero_reference_defs_census_s144p498", "test_the_docstring_restates_no_count_of_the_exemptions_or_removals")
_GUARDS = (_P316, _P333, _P359, _P373, _P433, _P442, _P498)

# The phrases S144-Q-193 filed against 39df57d0c, each with the guard it passed.
_FILED = [
    *((guard, "one entry") for guard in _GUARDS),
    (_P316, "a single name"),
    (_P333, "a single row"),
    (_P359, "a single thread"),
    (_P373, "a single named row"),
    (_P433, "a single entry"),
    (_P442, "a single module"),
    (_P498, "a single exemption"),
    (_P316, "the sole production-only name"),
    (_P333, "the sole listener"),
    (_P359, "the sole row"),
    (_P373, "the sole row"),
    (_P433, "the sole entry"),
    (_P442, "the sole parser file"),
    (_P498, "the sole removal"),
    (_P433, "_OPEN_BASELINE holds one row"),
    (_P433, "no rows"),
    (_P373, "_NAMED is empty"),
    (_P498, "_REMOVED lists four names"),
    (_P442, "one import statement"),
    (_P316, "those four spellings"),
]

# Same shapes, spelled the other ways the count words and the case-insensitive match allow.
_VARIANTS = [
    (_P333, "A SINGLE named row"),
    (_P498, "The Sole exemption"),
    (_P433, "two ``_OPEN_BASELINE`` rows"),
    (_P433, "No named ROWS"),
    (_P373, "``_NAMED`` IS EMPTY"),
    (_P373, "both dicts are empty"),
    (_P498, "one name"),
    (_P498, "Four REMOVED names"),
    (_P442, "Two IMPORT statements"),
    (_P442, "three parser import statements"),
    (_P316, "one spelling"),
    (_P316, "one name"),
    (_P316, "Four production-only SPELLINGS"),
]


def _run_guard(monkeypatch: pytest.MonkeyPatch, guard: tuple[str, str], extra: str) -> AssertionError | None:
    module = importlib.import_module(f"tests.{guard[0]}")
    monkeypatch.setattr(module, "__doc__", f"{module.__doc__}\nThe prose said {extra} once.\n")
    try:
        getattr(module, guard[1])()
    except AssertionError as exc:
        return exc
    return None


@pytest.mark.parametrize("phrase", ["one entry", "1 entry", "a single entry", "the sole entry", "The SOLE ENTRY"])
def test_the_shared_detector_reads_a_singular_entry(phrase: str) -> None:
    assert stale_counts(f"The prose said {phrase} once.")


@pytest.mark.parametrize("phrase", ["a single row", "the sole row", "A SINGLE named row", "the Sole ``_ROWS`` row"])
def test_the_shared_local_shape_reads_a_single_and_the_sole(phrase: str) -> None:
    assert local_counts(f"The prose said {phrase} once.", ("rows?",), ("named",))


@pytest.mark.parametrize(
    "phrase", ["an entry", "every entry", "directory entry", "a singleton row", "a singles row", "the soles row",
               "a single row per function", "the only row"]
)
def test_the_shared_shapes_skip_singular_prose(phrase: str) -> None:
    doc = f"The prose said {phrase} once."
    assert not stale_counts(doc)
    assert not local_counts(doc, ("rows?",), ("named",))


@pytest.mark.parametrize(("guard", "phrase"), _FILED + _VARIANTS, ids=lambda v: v if isinstance(v, str) else v[0])
def test_each_filed_phrase_turns_its_guard_red(
    monkeypatch: pytest.MonkeyPatch, guard: tuple[str, str], phrase: str
) -> None:
    assert _run_guard(monkeypatch, guard, phrase) is not None, f"{guard[0]} passed {phrase!r}"


@pytest.mark.parametrize("guard", _GUARDS, ids=lambda g: g[0])
def test_each_guard_is_green_on_its_own_docstring(monkeypatch: pytest.MonkeyPatch, guard: tuple[str, str]) -> None:
    assert _run_guard(monkeypatch, guard, "nothing countable") is None


@pytest.mark.parametrize("phrase", ["no site", "a name", "the spelling", "an import statement", "the only listener"])
def test_singular_prose_stays_green(monkeypatch: pytest.MonkeyPatch, phrase: str) -> None:
    for guard in (_P316, _P373, _P433, _P442, _P498):
        assert _run_guard(monkeypatch, guard, phrase) is None, f"{guard[0]} went red on {phrase!r}"


def test_the_renamed_tests_restate_no_count() -> None:
    p498 = importlib.import_module("tests.test_zero_reference_defs_census_s144p498")
    p333 = importlib.import_module("tests.test_wildcard_bind_census_s144p333")
    assert not hasattr(p498, "test_the_four_removed_symbols_stay_removed")
    assert callable(getattr(p498, "test_the_removed_symbols_stay_removed", None))
    assert not hasattr(p333, "test_the_dashboard_default_is_the_only_wildcard_bind_in_production")
    assert callable(getattr(p333, "test_every_production_wildcard_bind_is_a_sanctioned_row", None))


def test_the_p498_comments_restate_no_count_of_the_removals() -> None:
    source = Path(__file__).with_name("test_zero_reference_defs_census_s144p498.py").read_text(encoding="utf-8")
    comments = [t.string for t in tokenize.generate_tokens(io.StringIO(source).readline) if t.type == tokenize.COMMENT]
    assert comments, "the tokenizer found no comment at all"
    found = [hit for c in comments for hit in local_counts(c, ("symbols?", "removals?", "names?"), ("removed",))]
    assert not found, f"a p498 comment restates a count _REMOVED already holds: {found}"
