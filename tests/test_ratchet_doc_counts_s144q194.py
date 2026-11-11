"""S144-Q-194 slices 1 to 4 - twenty-three ratchet files get the docstring count guard the census files carry.

A ratchet file holds what is left of a rule in a module-level ``_BASELINE`` dict (rel path -> count, or rel path ->
reason) or set (rel path) that only shrinks. A lane that shrinks it edits the dict and not the prose, so a
docstring that restates the dict's size goes stale (the S144-Q-140 / S144-Q-180 shape). Measured 2026-11-11 on
28318cd20: 128 top-level ratchet / ceiling files hold a module-level dict or set literal and carry no
``test_the_docstring_restates_no_count*`` guard, 72 of them with a phrase the shared detector reads. This slice
takes six whose docstrings hold one such phrase, each a dated measurement no dict holds, and each with a
``_BASELINE``: s144p124, p137, p139, p141, p160 and p475 (p310 holds detector config in ``_CM``, not a baseline,
and p651 sits on another lane branch, so neither is in this slice).

Each guard is built on ``tests/_census_doc_counts.py`` (so S144-Q-183's shared-detector check binds it), keeps its
dated counts by name, and also reads the ratchet's own nouns ("findings", "hits", "modules", "rows") through
``local_counts``, because a ratchet restates its baseline as findings or rows as often as files. Measured on the
base: p124, p137, p139, p141 and p160 did not name ``_BASELINE`` at all, and p160's title said "(one row aside)"
while its ``_BASELINE`` was empty (the row left in a2abb3bb7), a stale restated size no detector read.

Slice 2 takes six more whose docstrings hold one phrase the detector reads (s144p122, p123, p150, p157, p161,
p162); measured 2026-11-11 on 983395c8b, none of them named ``_BASELINE``. The cycle-260 candidates p180 and p301
hold no ``_BASELINE`` (only detector config, like p310), so they wait for the final slice's exemption decision. Three
slice-2 docstrings restated the baseline's CONTENT, not its size, and had gone stale the same way: p157's title said
"held at zero" while its ``_BASELINE`` has held two blocked rows since it was written (3bf4d1665), p122 called the
test files part of "the exact baseline below" after they had been fixed, and p123 listed as "left in the baseline"
files that have since left it.

S144-Q-203: all twelve guards passed ``("production", "test")`` to ``stale_counts`` but no qualifier to
``local_counts``, so "seven test modules" passed every one of them, and three dated phrases went unread: p157 "15
test modules", p161 "22 test modules" and p162 "12 test modules" (measured 2026-11-11 on 504223b24). Each
``local_counts`` call now passes the same qualifiers, and those three guards keep their phrase by name.

Slice 3 takes six more (s144p215, p245, p270, p507, p516, p538), each built with ``("production", "test")`` passed
to ``local_counts`` from the start; measured 2026-11-11 on ce9f16dfb, four of them did not name ``_BASELINE``. p245
keeps two dated phrases ("11 findings" in "11 test modules"), the rest one each. Three slice-3 docstrings said how
many rows the baseline kept, and two of those had gone stale: p538 said "the six that remain" while its
``_BASELINE`` holds five (``web_dashboard.py`` left in 480e7a833), p270 said "ten remained in ``_BASELINE``" over
nine rows and only then explained the tenth (the DS extractor, left in fd12caa3b), and p507 said "those two stay as
the baseline". Each now points at the dict instead, and p270, p507 and p516 name every row their ``_BASELINE``
holds.

Slice 4 takes five more (s144p100, p340, p633, p639, p642); measured 2026-11-11 on 6ab9fed40, four of them did not
name ``_BASELINE``. The other cycle-264 candidates (p130, p213, p238, p240 and the rest of that list bar p100, p340,
p639 and p642) sit on another lane branch, so they wait. p639 and p642 hold a set, not a dict, so the
checks below take either, and a title saying "held at zero" now needs an empty ``_BASELINE`` of either kind (a set
never equals ``{}``). Three slice-4 docstrings restated a baseline's size in words no detector reads. p642's title
said "held at zero tree-wide, bar one named file" and its body "the one baseline entry", and p633 said "The one
baseline row" of a row that has since left: in those, "baseline" or "named" sat between the count and the noun, or
the noun was a singular "file". p639 said "The baseline is empty", which carries no count word at all. Each now
points at ``_BASELINE`` instead, and p642 names the row its ``_BASELINE`` holds. Dated phrases kept by name: p100
"seven modules" and "six modules", p340 "78 naive-datetime findings" (its guard reads "naive-datetime" as a
qualifier), "44 files" and "seven sites", p633 "17 test modules", p639 "4 findings" and "3 test modules", p642 "5
files" and "10 findings".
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
_SLICE2 = (
    "test_collapsible_if_ratchet_s144p161",
    "test_pie810_startswith_tuple_ratchet_s144p150",
    "test_raise_comprehension_ratchet_s144p157",
    "test_range_startswith_dictcomp_ratchet_s144p123",
    "test_redundant_return_compare_ratchet_s144p162",
    "test_small_idiom_ratchet_s144p122",
)
_SLICE3 = (
    "test_dead_weight_lint_bundle_ratchet_s144p270",
    "test_env_name_case_prod_ratchet_s144p215",
    "test_isc001_same_line_concat_ratchet_s144p507",
    "test_pycodestyle_ws_ratchet_s144p538",
    "test_ret503_test_code_ratchet_s144p245",
    "test_ruf050_ruf070_ratchet_s144p516",
)
_SLICE4 = (
    "test_arg003_s605_d402_zero_ratchet_s144p639",
    "test_module_docstring_prod_ratchet_s144p633",
    "test_naive_datetime_prod_ratchet_s144p340",
    "test_source_line_cites_ratchet_s144p100",
    "test_up007_union_annotation_zero_ratchet_s144p642",
)
_SLICES = _SLICE1 + _SLICE2 + _SLICE3 + _SLICE4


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


@pytest.mark.parametrize("stem", _SLICES)
def test_each_slice_file_carries_a_guard_that_passes_its_own_docstring(
    monkeypatch: pytest.MonkeyPatch, stem: str
) -> None:
    assert _run_guard(monkeypatch, stem, None) is None


@pytest.mark.parametrize("stem", _SLICES)
def test_each_slice_docstring_names_the_baseline(stem: str) -> None:
    module = importlib.import_module(f"tests.{stem}")
    assert "``_BASELINE``" in (module.__doc__ or ""), f"{stem} does not point at the dict that holds its baseline"
    assert isinstance(module._BASELINE, (dict, set))


@pytest.mark.parametrize("stem", _SLICES)
def test_each_guard_turns_red_when_the_docstring_stops_naming_the_baseline(
    monkeypatch: pytest.MonkeyPatch, stem: str
) -> None:
    module = importlib.import_module(f"tests.{stem}")
    monkeypatch.setattr(module, "__doc__", (module.__doc__ or "").replace("``_BASELINE``", "the table"))
    with pytest.raises(AssertionError, match="point at the dict"):
        getattr(module, _GUARD)()


@pytest.mark.parametrize("stem", _SLICES)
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
        "seven test modules",
        "seven ``test`` modules",
        "2 production findings",
        "one test row",
    ],
)
def test_a_new_count_turns_each_guard_red(monkeypatch: pytest.MonkeyPatch, stem: str, phrase: str) -> None:
    assert _run_guard(monkeypatch, stem, phrase) is not None, f"{stem} passed {phrase!r}"


@pytest.mark.parametrize("stem", _SLICES)
@pytest.mark.parametrize("prose", ["the findings it reads", "a row per file", "each module it names"])
def test_prose_without_a_count_keeps_each_guard_green(monkeypatch: pytest.MonkeyPatch, stem: str, prose: str) -> None:
    assert _run_guard(monkeypatch, stem, prose) is None


@pytest.mark.parametrize(
    ("stem", "dated"),
    [
        ("test_raise_comprehension_ratchet_s144p157", "15 test modules"),
        ("test_collapsible_if_ratchet_s144p161", "22 test modules"),
        ("test_redundant_return_compare_ratchet_s144p162", "12 test modules"),
        ("test_ret503_test_code_ratchet_s144p245", "11 test modules"),
        ("test_module_docstring_prod_ratchet_s144p633", "17 test modules"),
        ("test_arg003_s605_d402_zero_ratchet_s144p639", "3 test modules"),
    ],
)
def test_a_dated_test_modules_phrase_is_kept_once_by_name(
    monkeypatch: pytest.MonkeyPatch, stem: str, dated: str
) -> None:
    module = importlib.import_module(f"tests.{stem}")
    assert dated in " ".join((module.__doc__ or "").split()), f"{stem} no longer holds {dated!r}"
    assert _run_guard(monkeypatch, stem, dated) is not None, f"{stem} read a second {dated!r} as kept"


def test_p160_title_no_longer_restates_a_row_its_empty_baseline_does_not_hold() -> None:
    module = importlib.import_module("tests.test_container_builtin_return_ratchet_s144p160")
    assert module._BASELINE == {}
    assert "row aside" not in (module.__doc__ or "")


@pytest.mark.parametrize("stem", _SLICES)
def test_a_title_saying_held_at_zero_has_an_empty_baseline(stem: str) -> None:
    module = importlib.import_module(f"tests.{stem}")
    title = (module.__doc__ or "").strip().splitlines()[0]
    if "held at zero" in title:
        # ``not`` and not ``== {}``: p639 and p642 hold a set, and an empty set never equals ``{}``.
        assert not module._BASELINE, f"{stem} says held at zero but its _BASELINE holds {sorted(module._BASELINE)}"


def test_p122_and_p123_no_longer_list_baseline_rows_their_baseline_does_not_hold() -> None:
    p122 = importlib.import_module("tests.test_small_idiom_ratchet_s144p122")
    assert "they are the exact baseline" not in (p122.__doc__ or "")
    assert not any(path.startswith("tests/") for path in p122._BASELINE)
    p123 = importlib.import_module("tests.test_range_startswith_dictcomp_ratchet_s144p123")
    doc = p123.__doc__ or ""
    assert "Left in the baseline on purpose" not in doc
    for path in p123._BASELINE:
        assert f"``{path}``" in doc, f"p123 does not name its baseline row {path}"


@pytest.mark.parametrize(
    ("stem", "stale"),
    [
        ("test_pycodestyle_ws_ratchet_s144p538", "the six that remain"),
        ("test_dead_weight_lint_bundle_ratchet_s144p270", "ten remained"),
        ("test_isc001_same_line_concat_ratchet_s144p507", "those two stay as the baseline"),
    ],
)
def test_a_slice3_docstring_no_longer_says_how_many_rows_its_baseline_keeps(stem: str, stale: str) -> None:
    module = importlib.import_module(f"tests.{stem}")
    assert stale not in " ".join((module.__doc__ or "").split()), f"{stem} still says {stale!r}"


@pytest.mark.parametrize(
    "stem",
    [
        "test_dead_weight_lint_bundle_ratchet_s144p270",
        "test_isc001_same_line_concat_ratchet_s144p507",
        "test_ruf050_ruf070_ratchet_s144p516",
    ],
)
def test_a_slice3_docstring_names_every_row_its_baseline_holds(stem: str) -> None:
    module = importlib.import_module(f"tests.{stem}")
    assert module._BASELINE, f"{stem} holds no baseline row, so this pin reads nothing"
    doc = module.__doc__ or ""
    for path in module._BASELINE:
        assert f"``{path}``" in doc, f"{stem} does not name its baseline row {path}"


@pytest.mark.parametrize(
    ("stem", "stale"),
    [
        ("test_up007_union_annotation_zero_ratchet_s144p642", "bar one named file"),
        ("test_up007_union_annotation_zero_ratchet_s144p642", "the one baseline entry"),
        ("test_module_docstring_prod_ratchet_s144p633", "The one baseline row"),
        ("test_arg003_s605_d402_zero_ratchet_s144p639", "The baseline is empty"),
    ],
)
def test_a_slice4_docstring_no_longer_says_how_many_rows_its_baseline_holds(stem: str, stale: str) -> None:
    # "one baseline row" puts "baseline" between the count and the noun, so no detector reads it; this pins the
    # slice-4 rewording by text instead.
    module = importlib.import_module(f"tests.{stem}")
    assert stale not in " ".join((module.__doc__ or "").split()), f"{stem} still says {stale!r}"


def test_p642_docstring_names_the_row_its_baseline_holds() -> None:
    module = importlib.import_module("tests.test_up007_union_annotation_zero_ratchet_s144p642")
    assert module._BASELINE, "p642 holds no baseline row, so this pin reads nothing"
    doc = module.__doc__ or ""
    for path in module._BASELINE:
        assert f"``{path}``" in doc, f"p642 does not name its baseline row {path}"
