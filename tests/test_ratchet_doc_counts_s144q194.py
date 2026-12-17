"""S144-Q-194 slices 1 to 13 - fifty-nine ratchet files get the census docstring count guard; the rest wait by name.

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

Slice 5 takes six more (s144p127, p128, p130, p135, p143, p147); measured 2026-11-12 on 33431f343, none of them
named ``_BASELINE``. They had waited on a backup lane branch, ``lane/repo-backup-s158``; measured the same day, all
six are byte-identical on that branch and on local ``main``, and every commit of it that touches one is on ``main``
already. Three slice-5 docstrings restated the baseline's size or content and had gone stale or would. p128 said "One
site is left on purpose" and "its single finding is the baseline", p130 said "One finding is left on purpose" and
"The three PLR1714 sites are all left on purpose" after RM-1537 had fixed two of the three, and p135 said
``tools/ddragon_mirror_refresh.py`` was in the baseline and "its entry leaves when that lane lands" after RM-1537
had dropped that row. Each now points at ``_BASELINE``, and p128, p130 and p143 name the one row theirs holds. p130
and p135 read their rule codes as qualifiers ("RET505", "PLR1714", "PLR0402"; "FURB188"), as p340 reads
"naive-datetime", so "13 RET505 findings" and "15 FURB188 sites" are read and kept by name. Dated phrases kept by
name: p127 "30 production sites" and "17 modules", p128 "12 production sites" and "11 modules", p130 "13 RET505
findings" and "5 modules", p135 "15 FURB188 sites", "13 modules" and "7 modules", p143 "27 sites" and "17 files",
p147 "23 sites" and "12 modules".

Slice 6 takes six more (s144p153, p158, p188, p189, p211, p213); measured 2026-11-12 on 25b9e15c9, none of them
named ``_BASELINE``, and all six are byte-identical on ``lane/repo-backup-s158`` and on local ``main``. Five
slice-6 docstrings restated the baseline's size or content in words no detector read. p158's title said "held at
zero across the tracked tree (one frozen row aside)" while its ``_BASELINE`` holds two rows (the PKG-owned launcher
test came back in 07c86173d), so a title saying "held at zero" over a non-empty baseline fails the check below.
p188 said "The baseline is the finding that stays", and p189 said the same of a row that holds 23 findings, then
restated that size as "23 trailing-whitespace lines" (its guard now reads "lines" with "trailing-whitespace" as a
qualifier). p211 said "the three ``TIERED_FIELDS``" defaults, the size of its ``modes/shared_vision.py`` row, and
p213 said "The baseline is empty", as p639 did. Each now points at ``_BASELINE``, and p158, p188, p189 and p211 name
every row theirs holds. Dated phrases kept by name: p153 "9 sites" and "5 modules", p158 "49 findings" and "38
files", p188 "6 sites" and "5 modules", p189 "48 findings", "7 modules" and "three lines" (a docstring spread over
three lines, no baseline count), p211 "24 findings" and "13 files", p213 "2 findings".

Slice 7 takes five more (s144p171, p240, p528, p594, p601); measured 2026-11-12 on d199e9317, none of them named
``_BASELINE``, and all five are byte-identical on ``lane/repo-backup-s158`` and on local ``main``. Two titles said
"held at zero" over a non-empty ``_BASELINE`` (p171 holds one PKG-owned launcher test, p240 three), so both failed
the title check below. Four docstrings restated the baseline's size or content: p171 "the one baseline entry" (the
shared detector reads it, "baseline" being a default qualifier), p240 "The three launcher / packaged-smoke test
modules in the baseline" and "their four SIM300 rows", p594 "the baseline is EMPTY and stays empty", and p601 "the
one baseline row below", "one PLW1510 and one PLW0108 finding" and "the set only shrinks" of a dict. Each now points
at ``_BASELINE``, and p171, p240, p528 and p601 name every row theirs holds. p171, p240, p528 and p601 read their
rule codes as qualifiers, as p130 does, so "four SIM300 rows" and "one PLW0108 finding" are read. Dated phrases kept
by name: p171 "11 findings" and "8 modules", p240 "12 rows" (PLR1730's rows, a rule it does not hold), p528 "14
findings" and "9 files", p594 "ten sites" and "six files", p601 "four findings" and "three modules".

S144-Q-217 corrects two slice-7 docstrings whose words disagreed with their own data. p171 dated "10 findings in 8
modules" over a per-rule breakdown that sums to 11; re-measured 2026-11-12 at the RM-1688 base (the parent of the
commit that added p171) with the docstring's own ruff command, the tree held 11 findings in 8 modules: RM-1688 fixed
ten in seven modules and kept the launcher-owned PT013 in ``_BASELINE``, so the old phrase mixed the fixed count
with the total module count. p601 said "None of the three is selected" beside a ``_RULES`` of four (PLW0108 is held
for its baseline row only). The checks below read the breakdown, the named modules and ``_RULES`` against ruff.toml,
not the prose.

Slice 8 takes six more (s144p167, p168, p169, p170, p172, p238); measured 2026-11-12 on 49a4282dc, none of them
named ``_BASELINE``, and all six are byte-identical on ``lane/repo-backup-s158`` and on local ``main``. Each builds
its ``_BASELINE`` by calling ``set()``, so the 2026-11-11 literal count above left them out; the call returns a set,
so the isinstance check below reads it unchanged, and every one is empty under a title saying "held at zero". Five
slice-8 docstrings said "the baseline is empty" (p167, p168, p169 and p170 "so the baseline is empty", p238 "The
baseline is empty and only shrinks"), which carries no count word, and p172 did not mention a baseline at all; each
now says ``_BASELINE`` holds no row. Every slice-8 guard reads its rule codes as qualifiers, as p130 does, so "5
SIM103 findings" is read. Dated phrases kept by name: p167 "52 findings" and "28 modules", p168 "9 findings" and "7
modules", p169 "8 findings" and "8 modules", p170 "6 findings" and "6 modules", p172 "9 findings" and "8 modules",
p238 "7 findings" and "4 test modules".

Slice 9 takes four more (s144p152, p239, p643, p644); measured 2026-11-12 on 5c3dd61df, none of them named
``_BASELINE``. p152 and p239 are byte-identical on ``lane/repo-backup-s158`` and on local ``main``, and p643 and p644
postdate that branch. The cycle-287 candidate p237 waits: ``lane/repo`` carries an unlanded change to its docstring
(S144-P-719). p239, p643 and p644 build an empty ``_BASELINE`` by calling ``set()``, as slice 8 does, and each said
"The baseline is empty", which carries no count word; each now says ``_BASELINE`` holds no row. p152 builds its
``_BASELINE`` by calling ``frozenset()``, so the isinstance check below takes a frozenset too. Its title said "held at
zero in production code, apart from three named files" over a ``_BASELINE`` of two rows (``tools/ds_feed_watch.py``
left it in S144-P-599 and the title was not edited), so it failed both the shared detector ("named" is a default
qualifier) and the title check below, and its body said "Two files stay on a named baseline". It now names the rows
its ``_BASELINE`` holds instead. Every slice-9 guard reads its rule codes as qualifiers, as p130 does, so "2 FURB167
sites" is read. Dated phrases kept by name: p152 "136 FURB167 sites", "23 files" and "20 files", p643 "6 findings",
"5 files" and "four test modules", p644 "110 findings", "16 modules" and "94 findings" (the "~94" findings outside
its scope, a bound no dict holds). p239 keeps none: its "2 ``time.sleep(0.02)`` calls" puts a code span with
parentheses between the count and the noun, and neither reader takes one.

Slice 10 takes one more (s144p246); measured 2026-11-12 on 2a9ea0d9a, it did not name ``_BASELINE``, and it is
byte-identical on ``lane/repo-backup-s158`` and on local ``main``. p237 still waits on ``lane/repo``'s S144-P-719. Its
title said "held at zero in test code" over a ``_BASELINE`` dict of one PKG-owned row (two SIM112 reads in
``tests/test_launcher_key_read_rm810.py``), so it failed the title check below, and its body restated that row's size
twice, as "the other 2 are the baseline below" and "Baseline: two SIM112 reads", in words no detector read. It now
names the row its ``_BASELINE`` holds instead. Its guard reads its rule codes as qualifiers, as p130 does, PERF403
among them (its out-of-scope DS row), so "2 SIM112 findings" is read. Its dated "13 findings in 11 modules" was
re-measured the same day at the parent of the RM-1746 commit with its own ruff command and holds: SIM112 9, SIM114 1,
FURB171 1, D200 1 and PERF402 1, the SIM112 ones in seven modules, the launcher test among them. Dated phrases kept by
name: "13 findings", "11 modules", "six modules", "two D200 findings" and "one PERF403 finding".

Slice 11 takes six more (s144p302, p640, p649, p653, p655 and this lane's q200); measured 2026-11-12 on e27050797,
none of them carried the guard, p640, p649 and q200 did not name ``_BASELINE`` as a code span, and no other lane
branch holds an unlanded change to any of them (p302 differs on ``lane/repo-backup-s158`` only because that branch
predates d46ed6a9c). Every other top-level file whose name holds "ratchet" or "ceiling" and that holds a
``_BASELINE``, carries no guard and holds a phrase ``stale_counts`` reads is changed on another lane branch, so it
waits, and p237 waits too. A file outside those names can hold a ``_BASELINE`` as well (s144p101 holds one, with
"eleven modules" in its docstring), so the final slice's completeness check cannot select by name alone.
Four titles said "held at zero" over a non-empty ``_BASELINE`` (p640 holds a frozen row, p655 the rows of other
owners), and two of them named its size too ("bar four named files" in p649, "bar three named files" in p653). Five
docstrings restated the baseline's size: p640 "its four findings are the whole baseline", p649 "Four baseline rows
stay", p653 "Three files stay named", p655 "Fifteen files stay named" with an "(18 sites)" and an "(11 sites)" per
group, and p302 "The other 18 calls in 15 files stay", which had gone stale: ``tools/sibling_name_sweep.py`` left
p302's ``_BASELINE`` in d46ed6a9c and the docstring still listed it as a path whose timeout needs its own test. q200
named its baseline bare, not as the code span the guard reads. Each now points at ``_BASELINE``, and p640, p649 and
p653 name every row theirs holds. Each guard reads its rule codes as qualifiers, as p130 does; p302 holds no rule
code, so its guard reads "unbounded" and "such" instead. Dated phrases kept by name: p302 "231 such calls", "149
files", "31 production calls", "26 files", "Ten files" and "12 calls", p640 "17 findings" and "10 files", p649 "16
findings", "12 files", "Twelve findings" and "eight files", p653 "22 findings" and "10 files", p655 "47 findings",
"26 files", "Eighteen findings" and "11 test modules", q200 "120 findings", "33 files", "17 test files" and "three
entries".

Slice 12 selects by ``_BASELINE``, not by name. Measured 2026-11-12 on 111048db3: 65 top-level test files bind a
module-level ``_BASELINE`` and carry no guard; two of them hold neither "ratchet" nor "ceiling" in their name
(s144p101 and ``test_ascii_source_sweep.py``, the latter changed on three other lane branches), and only two of the
65 carry no unlanded commit on another lane branch: s144p101 and s144p453, so this slice takes those two. p453 holds
no phrase ``stale_counts`` reads, so slice 11's selection left it out. p101 said "only the two other-lane files
remain" of its ``_BASELINE`` and "none of the eleven cites by line again" of a ``FIXED`` tuple that RM-1402 had grown
past eleven, and p453's title said no production module subclasses a CRLF handler over the frozen row its
``_BASELINE`` holds and its body said "ONE that does not". Each now points at ``_BASELINE`` (p101 at ``FIXED`` too)
and names every row it holds. p101's guard reads "cites" and p453's reads "subclasses", "handlers", "offences" and
"offenders" as their own nouns. Dated phrases kept by name: p101 "eleven modules", p453 "six handler subclasses".

Slice 13 is the final slice: the completeness check and the exemption decision, no new guard. Measured 2026-11-12 on
1084f8890: 126 top-level test files bind a module-level ``_BASELINE``, 63 of them carry no guard, every one of those
63 has an unlanded commit on another lane branch, and ``lane/repo`` adds three more unguarded holders (s144p687, p709
and p736). The check below selects by a module-level ``_BASELINE`` binding (an assignment or an annotated
assignment, as slice 12's sweep did), never by name, and requires each holder to carry a module-level
``test_the_docstring_restates_no_count*`` function or to be named in ``_WAITING``. ``_WAITING`` only shrinks: an
entry leaves when its file gains the guard, an entry whose file binds no ``_BASELINE`` any more leaves too, and an
entry absent from this tree is a holder another lane branch adds; adding a name is a merger act, not checked here.
Exemption decision (the open part (b) of S144-Q-194): p180, p301 and p310 hold detector config (rule, probe, opener
and context-manager tables) and no ``_BASELINE``, so the selection rule leaves them out and they carry no guard;
``_NO_BASELINE`` pins that they still bind none. Alternatives
rejected: a guard on every ratchet-named file (a file with no baseline gives the guard nothing to point at), and a
name-based check (slice 12 measured holders outside the names). Reverses if: one of the three binds a ``_BASELINE``
(the check then takes it). Accepted limits: the scan reads top-level ``tests/test_*.py`` only, as S144-Q-183's
census check does; a ``_BASELINE`` bound through a tuple target or inside an ``if`` or ``try`` block is not seen;
and a lane branch that adds an unguarded holder turns this check red when it lands, by design, so the merger then
adds the guard or names the file in ``_WAITING``.

Slice 14 (S144-P-1120) takes the holders ``lane/repo`` added after slice 13 with no guard, which turned the check
above red on that branch (measured 2026-12-14 on 3267bada2): s144p1059, p1076, p1079, p1080, p1082, p1084, p1086,
p1087, p1089, p1090 and p1094. Each holds an empty ``_BASELINE`` dict and none named it: each said "the baseline
(below) is EMPTY", and p1086 also said a deliberate shared-body module "must say so in the baseline below". Each
now points at ``_BASELINE`` and carries the guard, with ``("production", "test")`` passed to both detectors. Dated
phrases kept by name: p1059 "four calls" and "four files", p1076 "four calls", p1086 "seven files" (a scratch-tree
measurement), p1090 "5594 modules". p1059 is also a census file, so the same guard clears S144-Q-183's check.
"""

from __future__ import annotations

import ast
import importlib
import re
import tomllib

import pytest

from tests._repo_walk import REPO_ROOT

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
_SLICE5 = (
    "test_plr1730_minmax_ratchet_s144p127",
    "test_plr5501_collapsible_else_if_ratchet_s144p128",
    "test_removeprefix_merged_branch_ratchet_s144p135",
    "test_ret505_plr1714_plr0402_ratchet_s144p130",
    "test_ternary_or_ratchet_s144p143",
    "test_unused_unpack_ratchet_s144p147",
)
_SLICE6 = (
    "test_async_blocking_prod_ratchet_s144p213",
    "test_exception_chain_ratchet_s144p153",
    "test_furb192_prod_ratchet_s144p188",
    "test_range_start_startswith_tuple_ratchet_s144p158",
    "test_ruf012_classvar_prod_ratchet_s144p211",
    "test_whitespace_docstring_prod_ratchet_s144p189",
)
_SLICE7 = (
    "test_agent3_suite_singleton_ratchet_s144p601",
    "test_docindent_pathdot_yoda_ratchet_s144p240",
    "test_pth202_pth108_ratchet_s144p528",
    "test_pytest_idiom_ratchet_s144p171",
    "test_unclosed_open_read_ratchet_s144p594",
)
_SLICE8 = (
    "test_dict_items_test_code_ratchet_s144p169",
    "test_first_element_slice_test_code_ratchet_s144p167",
    "test_n805_first_arg_ratchet_s144p238",
    "test_return_nan_idiom_ratchet_s144p172",
    "test_sorted_first_min_test_code_ratchet_s144p168",
    "test_useless_yield_fixture_ratchet_s144p170",
)
_SLICE9 = (
    "test_asyncsleep_camelalias_ratchet_s144p239",
    "test_regex_flag_alias_ratchet_s144p152",
    "test_tc002_annotation_only_import_zero_ratchet_s144p643",
    "test_tc003_agent3_suite_zero_ratchet_s144p644",
)
_SLICE10 = ("test_test_code_misc_idiom_ratchet_s144p246",)
_SLICE11 = (
    "test_n801_capwords_class_ratchet_s144p653",
    "test_n811_n814_n815_zero_ratchet_s144p640",
    "test_pt007_parametrize_values_list_ratchet_s144p655",
    "test_subprocess_timeout_ratchet_s144p302",
    "test_tc001_annotation_only_import_ratchet_s144p649",
    "test_tests_unused_import_ratchet_s144q200",
)
_SLICE12 = (
    "test_stdlib_file_handler_tree_ratchet_s144p453",
    "test_web_js_cite_symbols_s144p101",
)
_SLICE14 = (
    "test_assert_stdlib_callable_object_s144p1094",
    "test_assert_truthy_by_construction_s144p1089",
    "test_no_assert_swallowed_by_broad_except_s144p1079",
    "test_no_assert_swallowed_by_suppress_s144p1080",
    "test_no_misnamed_test_module_s144p1086",
    "test_no_test_returns_a_value_s144p1082",
    "test_no_uncollected_test_class_s144p1084",
    "test_pytest_marks_are_registered_s144p1090",
    "test_subprocess_text_input_newline_census_s144p1059",
    "test_text_mode_subprocess_stdin_lf_s144p1076",
    "test_xfail_markers_are_strict_s144p1087",
)
_SLICES = (
    _SLICE1 + _SLICE2 + _SLICE3 + _SLICE4 + _SLICE5 + _SLICE6 + _SLICE7 + _SLICE8 + _SLICE9 + _SLICE10 + _SLICE11
    + _SLICE12 + _SLICE14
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


@pytest.mark.parametrize("stem", _SLICES)
def test_each_slice_file_carries_a_guard_that_passes_its_own_docstring(
    monkeypatch: pytest.MonkeyPatch, stem: str
) -> None:
    assert _run_guard(monkeypatch, stem, None) is None


@pytest.mark.parametrize("stem", _SLICES)
def test_each_slice_docstring_names_the_baseline(stem: str) -> None:
    module = importlib.import_module(f"tests.{stem}")
    assert "``_BASELINE``" in (module.__doc__ or ""), f"{stem} does not point at the dict that holds its baseline"
    # frozenset is not a subclass of set: p152 holds one (slice 9).
    assert isinstance(module._BASELINE, (dict, set, frozenset))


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
        # ``not`` and not ``== {}``: p639 and p642 hold a set (p152 a frozenset), and an empty set never equals ``{}``.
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


@pytest.mark.parametrize(
    ("stem", "stale"),
    [
        ("test_plr5501_collapsible_else_if_ratchet_s144p128", "One site is left on purpose"),
        ("test_plr5501_collapsible_else_if_ratchet_s144p128", "its single finding is the baseline"),
        ("test_ret505_plr1714_plr0402_ratchet_s144p130", "One finding is left on purpose"),
        ("test_ret505_plr1714_plr0402_ratchet_s144p130", "The three PLR1714 sites are all left on purpose"),
        ("test_removeprefix_merged_branch_ratchet_s144p135", "its entry leaves when that lane lands"),
    ],
)
def test_a_slice5_docstring_no_longer_restates_its_baseline(stem: str, stale: str) -> None:
    # "One site is left" restated a one-row baseline; "The three PLR1714 sites" and the p135 entry outlived the rows
    # RM-1537 fixed. "PLR1714" was no qualifier on the base, so no detector read the phrase; this pins it by text.
    module = importlib.import_module(f"tests.{stem}")
    assert stale not in " ".join((module.__doc__ or "").split()), f"{stem} still says {stale!r}"


def test_p135_no_longer_holds_or_claims_the_ddragon_row() -> None:
    module = importlib.import_module("tests.test_removeprefix_merged_branch_ratchet_s144p135")
    assert "tools/ddragon_mirror_refresh.py" not in module._BASELINE
    assert "RM-1537" in (module.__doc__ or ""), "p135 does not say which change dropped the ddragon row"


@pytest.mark.parametrize(
    "stem",
    [
        "test_plr5501_collapsible_else_if_ratchet_s144p128",
        "test_ret505_plr1714_plr0402_ratchet_s144p130",
        "test_ternary_or_ratchet_s144p143",
    ],
)
def test_a_slice5_docstring_names_every_row_its_baseline_holds(stem: str) -> None:
    module = importlib.import_module(f"tests.{stem}")
    assert module._BASELINE, f"{stem} holds no baseline row, so this pin reads nothing"
    doc = module.__doc__ or ""
    for path in module._BASELINE:
        assert f"``{path}``" in doc, f"{stem} does not name its baseline row {path}"


@pytest.mark.parametrize(
    ("stem", "phrase"),
    [
        ("test_ret505_plr1714_plr0402_ratchet_s144p130", "2 PLR1714 sites"),
        ("test_ret505_plr1714_plr0402_ratchet_s144p130", "4 RET505 findings"),
        ("test_ret505_plr1714_plr0402_ratchet_s144p130", "one PLR0402 row"),
        ("test_removeprefix_merged_branch_ratchet_s144p135", "3 FURB188 sites"),
        ("test_removeprefix_merged_branch_ratchet_s144p135", "two FURB188 modules"),
    ],
)
def test_a_rule_code_count_turns_its_guard_red(monkeypatch: pytest.MonkeyPatch, stem: str, phrase: str) -> None:
    assert _run_guard(monkeypatch, stem, phrase) is not None, f"{stem} passed {phrase!r}"


@pytest.mark.parametrize(
    ("stem", "stale"),
    [
        ("test_range_start_startswith_tuple_ratchet_s144p158", "one frozen row aside"),
        ("test_range_start_startswith_tuple_ratchet_s144p158", "one more stays"),
        ("test_furb192_prod_ratchet_s144p188", "The baseline is the finding that stays"),
        ("test_whitespace_docstring_prod_ratchet_s144p189", "The baseline is the finding that stays"),
        ("test_whitespace_docstring_prod_ratchet_s144p189", "23 trailing-whitespace lines"),
        ("test_ruf012_classvar_prod_ratchet_s144p211", "the three ``TIERED_FIELDS``"),
        ("test_async_blocking_prod_ratchet_s144p213", "The baseline is empty"),
    ],
)
def test_a_slice6_docstring_no_longer_restates_its_baseline(stem: str, stale: str) -> None:
    # Each phrase put a word between the count and the noun, used a noun no guard read ("row", "lines"), or carried
    # no count word at all, so no detector read it on the base; this pins the slice-6 rewording by text.
    module = importlib.import_module(f"tests.{stem}")
    assert stale not in " ".join((module.__doc__ or "").split()), f"{stem} still says {stale!r}"


@pytest.mark.parametrize(
    "stem",
    [
        "test_furb192_prod_ratchet_s144p188",
        "test_range_start_startswith_tuple_ratchet_s144p158",
        "test_ruf012_classvar_prod_ratchet_s144p211",
        "test_whitespace_docstring_prod_ratchet_s144p189",
    ],
)
def test_a_slice6_docstring_names_every_row_its_baseline_holds(stem: str) -> None:
    module = importlib.import_module(f"tests.{stem}")
    assert module._BASELINE, f"{stem} holds no baseline row, so this pin reads nothing"
    doc = module.__doc__ or ""
    for path in module._BASELINE:
        assert f"``{path}``" in doc, f"{stem} does not name its baseline row {path}"


@pytest.mark.parametrize(
    ("stem", "phrase"),
    [
        ("test_whitespace_docstring_prod_ratchet_s144p189", "23 trailing-whitespace lines"),
        ("test_whitespace_docstring_prod_ratchet_s144p189", "two lines"),
        ("test_whitespace_docstring_prod_ratchet_s144p189", "three lines"),
    ],
)
def test_a_p189_count_of_lines_turns_its_guard_red(monkeypatch: pytest.MonkeyPatch, stem: str, phrase: str) -> None:
    # "three lines" is kept once by name (the dated one-line docstring spread over three lines); a second one is new.
    assert _run_guard(monkeypatch, stem, phrase) is not None, f"{stem} passed {phrase!r}"


@pytest.mark.parametrize(
    ("stem", "dated"),
    [
        ("test_exception_chain_ratchet_s144p153", "9 sites"),
        ("test_exception_chain_ratchet_s144p153", "5 modules"),
        ("test_range_start_startswith_tuple_ratchet_s144p158", "49 findings"),
        ("test_range_start_startswith_tuple_ratchet_s144p158", "38 files"),
        ("test_furb192_prod_ratchet_s144p188", "6 sites"),
        ("test_furb192_prod_ratchet_s144p188", "5 modules"),
        ("test_whitespace_docstring_prod_ratchet_s144p189", "48 findings"),
        ("test_whitespace_docstring_prod_ratchet_s144p189", "7 modules"),
        ("test_ruf012_classvar_prod_ratchet_s144p211", "24 findings"),
        ("test_ruf012_classvar_prod_ratchet_s144p211", "13 files"),
        ("test_async_blocking_prod_ratchet_s144p213", "2 findings"),
    ],
)
def test_a_slice6_dated_phrase_is_kept_once_by_name(monkeypatch: pytest.MonkeyPatch, stem: str, dated: str) -> None:
    module = importlib.import_module(f"tests.{stem}")
    assert dated in " ".join((module.__doc__ or "").split()), f"{stem} no longer holds {dated!r}"
    assert _run_guard(monkeypatch, stem, dated) is not None, f"{stem} read a second {dated!r} as kept"


@pytest.mark.parametrize(
    ("stem", "stale"),
    [
        ("test_pytest_idiom_ratchet_s144p171", "the one baseline entry"),
        ("test_docindent_pathdot_yoda_ratchet_s144p240", "The three launcher / packaged-smoke test modules"),
        ("test_docindent_pathdot_yoda_ratchet_s144p240", "their four SIM300 rows"),
        ("test_unclosed_open_read_ratchet_s144p594", "the baseline is EMPTY and stays empty"),
        ("test_agent3_suite_singleton_ratchet_s144p601", "the one baseline row below"),
        ("test_agent3_suite_singleton_ratchet_s144p601", "one PLW1510 and one PLW0108 finding"),
        ("test_agent3_suite_singleton_ratchet_s144p601", "the set only shrinks"),
    ],
)
def test_a_slice7_docstring_no_longer_restates_its_baseline(stem: str, stale: str) -> None:
    # "three launcher ... test modules", "the baseline is EMPTY" and "the set" were read by no detector on the base
    # (a non-qualifier word between count and noun, no count word, or no count at all); this pins them by text.
    module = importlib.import_module(f"tests.{stem}")
    assert stale not in " ".join((module.__doc__ or "").split()), f"{stem} still says {stale!r}"


@pytest.mark.parametrize(
    "stem",
    [
        "test_agent3_suite_singleton_ratchet_s144p601",
        "test_docindent_pathdot_yoda_ratchet_s144p240",
        "test_pth202_pth108_ratchet_s144p528",
        "test_pytest_idiom_ratchet_s144p171",
    ],
)
def test_a_slice7_docstring_names_every_row_its_baseline_holds(stem: str) -> None:
    module = importlib.import_module(f"tests.{stem}")
    assert module._BASELINE, f"{stem} holds no baseline row, so this pin reads nothing"
    doc = module.__doc__ or ""
    for path in module._BASELINE:
        assert f"``{path}``" in doc, f"{stem} does not name its baseline row {path}"


def test_p594_baseline_is_still_empty_so_its_title_and_rows_pin_nothing_stale() -> None:
    module = importlib.import_module("tests.test_unclosed_open_read_ratchet_s144p594")
    assert module._BASELINE == {}


@pytest.mark.parametrize(
    ("stem", "phrase"),
    [
        ("test_pytest_idiom_ratchet_s144p171", "2 PT013 findings"),
        ("test_docindent_pathdot_yoda_ratchet_s144p240", "four SIM300 rows"),
        ("test_pth202_pth108_ratchet_s144p528", "2 PTH108 findings"),
        ("test_agent3_suite_singleton_ratchet_s144p601", "one PLW0108 finding"),
    ],
)
def test_a_slice7_rule_code_count_turns_its_guard_red(monkeypatch: pytest.MonkeyPatch, stem: str, phrase: str) -> None:
    assert _run_guard(monkeypatch, stem, phrase) is not None, f"{stem} passed {phrase!r}"


@pytest.mark.parametrize(
    ("stem", "dated"),
    [
        ("test_pytest_idiom_ratchet_s144p171", "11 findings"),
        ("test_pytest_idiom_ratchet_s144p171", "8 modules"),
        ("test_docindent_pathdot_yoda_ratchet_s144p240", "12 rows"),
        ("test_pth202_pth108_ratchet_s144p528", "14 findings"),
        ("test_pth202_pth108_ratchet_s144p528", "9 files"),
        ("test_unclosed_open_read_ratchet_s144p594", "ten sites"),
        ("test_unclosed_open_read_ratchet_s144p594", "six files"),
        ("test_agent3_suite_singleton_ratchet_s144p601", "four findings"),
        ("test_agent3_suite_singleton_ratchet_s144p601", "three modules"),
    ],
)
def test_a_slice7_dated_phrase_is_kept_once_by_name(monkeypatch: pytest.MonkeyPatch, stem: str, dated: str) -> None:
    module = importlib.import_module(f"tests.{stem}")
    assert dated in " ".join((module.__doc__ or "").split()), f"{stem} no longer holds {dated!r}"
    assert _run_guard(monkeypatch, stem, dated) is not None, f"{stem} read a second {dated!r} as kept"


def test_s144q217_p171_breakdown_sums_to_its_dated_total_and_names_as_many_modules() -> None:
    """S144-Q-217: p171's per-rule bullets add up to its dated finding count, and its named modules to its module count."""
    module = importlib.import_module("tests.test_pytest_idiom_ratchet_s144p171")
    doc = " ".join((module.__doc__ or "").split())
    total = re.search(r"(\d+) findings in (\d+) modules", doc)
    assert total, "p171 no longer dates its measurement as '<n> findings in <m> modules'"
    parts = dict(re.findall(r"- ([A-Z]+\d+) \((\d+)\)", doc))
    assert set(parts) == set(module._RULES), f"the bullets name {sorted(parts)}, the ratchet holds {module._RULES}"
    assert sum(map(int, parts.values())) == int(total.group(1)), f"bullets {parts} vs dated {total.group(0)!r}"
    named = set(re.findall(r"(?:tests|agents)/[\w/]+\.py", doc))
    assert len(named) == int(total.group(2)), f"{sorted(named)} vs dated {total.group(0)!r}"
    assert set(module._BASELINE) <= named, "the baseline row is not one of the measured modules"


def test_s144q217_p601_names_every_rule_it_holds_as_unselected() -> None:
    """S144-Q-217: p601's "None of the ... is selected" sentence covers every rule in ``_RULES``, and ruff.toml agrees."""
    module = importlib.import_module("tests.test_agent3_suite_singleton_ratchet_s144p601")
    doc = " ".join((module.__doc__ or "").split())
    sentence = re.search(r"None of [^.]*? is selected by ruff\.toml", doc)
    assert sentence, "p601 no longer says which rules ruff.toml leaves unselected"
    missing = [rule for rule in module._RULES if rule not in sentence.group(0)]
    assert not missing, f"p601's unselected-rules sentence omits {missing}: {sentence.group(0)!r}"
    with (REPO_ROOT / "ruff.toml").open("rb") as fh:
        select = tomllib.load(fh)["lint"]["select"]
    selected = [rule for rule in module._RULES if any(rule.startswith(prefix) for prefix in select)]
    assert not selected, f"ruff.toml selects {selected}, so the docstring's claim is false"


@pytest.mark.parametrize(
    ("stem", "stale"),
    [
        ("test_first_element_slice_test_code_ratchet_s144p167", "so the baseline is empty"),
        ("test_sorted_first_min_test_code_ratchet_s144p168", "so the baseline is empty"),
        ("test_dict_items_test_code_ratchet_s144p169", "so the baseline is empty"),
        ("test_useless_yield_fixture_ratchet_s144p170", "so the baseline is empty"),
        ("test_n805_first_arg_ratchet_s144p238", "The baseline is empty"),
    ],
)
def test_a_slice8_docstring_no_longer_restates_its_baseline(stem: str, stale: str) -> None:
    # "the baseline is empty" carries no count word, so no detector read it on the base; this pins it by text.
    module = importlib.import_module(f"tests.{stem}")
    assert stale not in " ".join((module.__doc__ or "").split()), f"{stem} still says {stale!r}"


@pytest.mark.parametrize("stem", _SLICE8)
def test_a_slice8_baseline_is_an_empty_set_built_by_a_call(stem: str) -> None:
    # Slice 8 is the group whose ``_BASELINE`` is ``set()``, a call no literal census counts; the call still returns a
    # set, so the isinstance check above reads it, and every one of them is empty (each title says "held at zero").
    module = importlib.import_module(f"tests.{stem}")
    assert type(module._BASELINE) is set, f"{stem} holds a {type(module._BASELINE).__name__}, not a set"
    assert not module._BASELINE, f"{stem} holds {sorted(module._BASELINE)}, so its docstring's empty claim is stale"
    assert "held at zero" in (module.__doc__ or "").strip().splitlines()[0], f"{stem} title stopped saying held at zero"


@pytest.mark.parametrize(
    ("stem", "phrase"),
    [
        ("test_first_element_slice_test_code_ratchet_s144p167", "2 RUF015 findings"),
        ("test_sorted_first_min_test_code_ratchet_s144p168", "2 FURB192 findings"),
        ("test_dict_items_test_code_ratchet_s144p169", "2 PLC0206 findings"),
        ("test_useless_yield_fixture_ratchet_s144p170", "2 PT022 findings"),
        ("test_return_nan_idiom_ratchet_s144p172", "5 SIM103 findings"),
        ("test_return_nan_idiom_ratchet_s144p172", "4 PLR0124 findings"),
        ("test_n805_first_arg_ratchet_s144p238", "7 N805 findings"),
    ],
)
def test_a_slice8_rule_code_count_turns_its_guard_red(monkeypatch: pytest.MonkeyPatch, stem: str, phrase: str) -> None:
    assert _run_guard(monkeypatch, stem, phrase) is not None, f"{stem} passed {phrase!r}"


@pytest.mark.parametrize(
    ("stem", "dated"),
    [
        ("test_first_element_slice_test_code_ratchet_s144p167", "52 findings"),
        ("test_first_element_slice_test_code_ratchet_s144p167", "28 modules"),
        ("test_sorted_first_min_test_code_ratchet_s144p168", "9 findings"),
        ("test_sorted_first_min_test_code_ratchet_s144p168", "7 modules"),
        ("test_dict_items_test_code_ratchet_s144p169", "8 findings"),
        ("test_dict_items_test_code_ratchet_s144p169", "8 modules"),
        ("test_useless_yield_fixture_ratchet_s144p170", "6 findings"),
        ("test_useless_yield_fixture_ratchet_s144p170", "6 modules"),
        ("test_return_nan_idiom_ratchet_s144p172", "9 findings"),
        ("test_return_nan_idiom_ratchet_s144p172", "8 modules"),
        ("test_n805_first_arg_ratchet_s144p238", "7 findings"),
        ("test_n805_first_arg_ratchet_s144p238", "4 test modules"),
    ],
)
def test_a_slice8_dated_phrase_is_kept_once_by_name(monkeypatch: pytest.MonkeyPatch, stem: str, dated: str) -> None:
    module = importlib.import_module(f"tests.{stem}")
    assert dated in " ".join((module.__doc__ or "").split()), f"{stem} no longer holds {dated!r}"
    assert _run_guard(monkeypatch, stem, dated) is not None, f"{stem} read a second {dated!r} as kept"


@pytest.mark.parametrize(
    ("stem", "stale"),
    [
        ("test_regex_flag_alias_ratchet_s144p152", "apart from three named files"),
        ("test_regex_flag_alias_ratchet_s144p152", "Two files stay on a named baseline"),
        ("test_asyncsleep_camelalias_ratchet_s144p239", "The baseline is empty"),
        ("test_tc002_annotation_only_import_zero_ratchet_s144p643", "The baseline is empty"),
        ("test_tc003_agent3_suite_zero_ratchet_s144p644", "The baseline is empty"),
    ],
)
def test_a_slice9_docstring_no_longer_restates_its_baseline(stem: str, stale: str) -> None:
    # p152's "three named files" outlived the S144-P-599 row and "Two files stay" restated the size; "The baseline is
    # empty" carries no count word, so no detector read it on the base; this pins the slice-9 rewording by text.
    module = importlib.import_module(f"tests.{stem}")
    assert stale not in " ".join((module.__doc__ or "").split()), f"{stem} still says {stale!r}"


@pytest.mark.parametrize(
    "stem",
    [
        "test_asyncsleep_camelalias_ratchet_s144p239",
        "test_tc002_annotation_only_import_zero_ratchet_s144p643",
        "test_tc003_agent3_suite_zero_ratchet_s144p644",
    ],
)
def test_a_slice9_empty_baseline_is_a_set_built_by_a_call(stem: str) -> None:
    module = importlib.import_module(f"tests.{stem}")
    assert type(module._BASELINE) is set, f"{stem} holds a {type(module._BASELINE).__name__}, not a set"
    assert not module._BASELINE, f"{stem} holds {sorted(module._BASELINE)}, so its docstring's empty claim is stale"
    assert "held at zero" in (module.__doc__ or "").strip().splitlines()[0], f"{stem} title stopped saying held at zero"


def test_p152_names_every_row_of_its_frozenset_baseline_and_its_title_no_longer_says_held_at_zero() -> None:
    module = importlib.import_module("tests.test_regex_flag_alias_ratchet_s144p152")
    assert type(module._BASELINE) is frozenset, f"p152 holds a {type(module._BASELINE).__name__}, not a frozenset"
    assert module._BASELINE, "p152 holds no baseline row, so this pin reads nothing"
    doc = module.__doc__ or ""
    for path in module._BASELINE:
        assert f"``{path}``" in doc, f"p152 does not name its baseline row {path}"
    assert "held at zero" not in doc.strip().splitlines()[0], "p152's title says held at zero over a non-empty baseline"
    assert "tools/ds_feed_watch.py" not in module._BASELINE


@pytest.mark.parametrize(
    ("stem", "phrase"),
    [
        ("test_regex_flag_alias_ratchet_s144p152", "2 FURB167 sites"),
        ("test_regex_flag_alias_ratchet_s144p152", "one FURB167 file"),
        ("test_asyncsleep_camelalias_ratchet_s144p239", "2 ASYNC251 findings"),
        ("test_asyncsleep_camelalias_ratchet_s144p239", "3 N813 findings"),
        ("test_tc002_annotation_only_import_zero_ratchet_s144p643", "2 TC002 findings"),
        ("test_tc003_agent3_suite_zero_ratchet_s144p644", "2 TC003 findings"),
    ],
)
def test_a_slice9_rule_code_count_turns_its_guard_red(monkeypatch: pytest.MonkeyPatch, stem: str, phrase: str) -> None:
    assert _run_guard(monkeypatch, stem, phrase) is not None, f"{stem} passed {phrase!r}"


@pytest.mark.parametrize(
    ("stem", "dated"),
    [
        ("test_regex_flag_alias_ratchet_s144p152", "136 FURB167 sites"),
        ("test_regex_flag_alias_ratchet_s144p152", "23 files"),
        ("test_regex_flag_alias_ratchet_s144p152", "20 files"),
        ("test_tc002_annotation_only_import_zero_ratchet_s144p643", "6 findings"),
        ("test_tc002_annotation_only_import_zero_ratchet_s144p643", "5 files"),
        ("test_tc002_annotation_only_import_zero_ratchet_s144p643", "four test modules"),
        ("test_tc003_agent3_suite_zero_ratchet_s144p644", "110 findings"),
        ("test_tc003_agent3_suite_zero_ratchet_s144p644", "16 modules"),
        ("test_tc003_agent3_suite_zero_ratchet_s144p644", "94 findings"),
    ],
)
def test_a_slice9_dated_phrase_is_kept_once_by_name(monkeypatch: pytest.MonkeyPatch, stem: str, dated: str) -> None:
    module = importlib.import_module(f"tests.{stem}")
    assert dated in " ".join((module.__doc__ or "").split()), f"{stem} no longer holds {dated!r}"
    assert _run_guard(monkeypatch, stem, dated) is not None, f"{stem} read a second {dated!r} as kept"


@pytest.mark.parametrize(
    "stale",
    ["held at zero in test code", "the other 2 are the baseline below", "Baseline: two SIM112 reads"],
)
def test_a_slice10_docstring_no_longer_restates_its_baseline(stale: str) -> None:
    # p246's title said "held at zero" over a one-row dict, and its body restated that row's size in words no detector
    # read ("the other 2", "two SIM112 reads": neither puts a counted noun after the count); pinned by text.
    module = importlib.import_module("tests.test_test_code_misc_idiom_ratchet_s144p246")
    assert stale not in " ".join((module.__doc__ or "").split()), f"p246 still says {stale!r}"


def test_p246_names_every_row_of_its_dict_baseline() -> None:
    module = importlib.import_module("tests.test_test_code_misc_idiom_ratchet_s144p246")
    assert type(module._BASELINE) is dict, f"p246 holds a {type(module._BASELINE).__name__}, not a dict"
    assert module._BASELINE, "p246 holds no baseline row, so this pin reads nothing"
    doc = module.__doc__ or ""
    for path in module._BASELINE:
        assert f"``{path}``" in doc, f"p246 does not name its baseline row {path}"


@pytest.mark.parametrize(
    "phrase",
    ["2 SIM112 findings", "one SIM112 file", "3 PERF403 findings", "two D200 rows", "4 FURB171 modules"],
)
def test_a_slice10_rule_code_count_turns_its_guard_red(monkeypatch: pytest.MonkeyPatch, phrase: str) -> None:
    stem = "test_test_code_misc_idiom_ratchet_s144p246"
    assert _run_guard(monkeypatch, stem, phrase) is not None, f"{stem} passed {phrase!r}"


@pytest.mark.parametrize(
    "dated",
    ["13 findings", "11 modules", "six modules", "two D200 findings", "one PERF403 finding"],
)
def test_a_slice10_dated_phrase_is_kept_once_by_name(monkeypatch: pytest.MonkeyPatch, dated: str) -> None:
    stem = "test_test_code_misc_idiom_ratchet_s144p246"
    module = importlib.import_module(f"tests.{stem}")
    assert dated in " ".join((module.__doc__ or "").split()), f"{stem} no longer holds {dated!r}"
    assert _run_guard(monkeypatch, stem, dated) is not None, f"{stem} read a second {dated!r} as kept"


@pytest.mark.parametrize(
    ("stem", "stale"),
    [
        ("test_n811_n814_n815_zero_ratchet_s144p640", "held at zero"),
        ("test_n811_n814_n815_zero_ratchet_s144p640", "its four findings are the whole baseline"),
        ("test_tc001_annotation_only_import_ratchet_s144p649", "bar four named files"),
        ("test_tc001_annotation_only_import_ratchet_s144p649", "Four baseline rows stay"),
        ("test_n801_capwords_class_ratchet_s144p653", "bar three named files"),
        ("test_n801_capwords_class_ratchet_s144p653", "Three files stay named"),
        ("test_pt007_parametrize_values_list_ratchet_s144p655", "held at zero"),
        ("test_pt007_parametrize_values_list_ratchet_s144p655", "Fifteen files stay named"),
        ("test_pt007_parametrize_values_list_ratchet_s144p655", "(18 sites)"),
        ("test_pt007_parametrize_values_list_ratchet_s144p655", "(11 sites)"),
        ("test_pt007_parametrize_values_list_ratchet_s144p655", "11 browser-rendered modules"),
        ("test_pt007_parametrize_values_list_ratchet_s144p655", "four Daemon Slayer client modules"),
        ("test_subprocess_timeout_ratchet_s144p302", "The other 18 calls in 15 files"),
    ],
)
def test_a_slice11_docstring_no_longer_restates_its_baseline(stem: str, stale: str) -> None:
    # Each restated the baseline's size in its title or body (p302's had gone stale when tools/sibling_name_sweep.py
    # left it in d46ed6a9c); "held at zero" over p640's frozen row and p655's other owners' rows; pinned by text.
    module = importlib.import_module(f"tests.{stem}")
    assert stale not in " ".join((module.__doc__ or "").split()), f"{stem} still says {stale!r}"


@pytest.mark.parametrize(
    "stem",
    [
        "test_n801_capwords_class_ratchet_s144p653",
        "test_n811_n814_n815_zero_ratchet_s144p640",
        "test_tc001_annotation_only_import_ratchet_s144p649",
    ],
)
def test_a_slice11_docstring_names_every_row_its_baseline_holds(stem: str) -> None:
    module = importlib.import_module(f"tests.{stem}")
    assert module._BASELINE, f"{stem} holds no baseline row, so this pin reads nothing"
    doc = module.__doc__ or ""
    for path in module._BASELINE:
        assert f"``{path}``" in doc, f"{stem} does not name its baseline row {path}"


def test_p302_no_longer_lists_a_path_that_left_its_baseline() -> None:
    module = importlib.import_module("tests.test_subprocess_timeout_ratchet_s144p302")
    assert "tools/sibling_name_sweep.py" not in module._BASELINE
    doc = " ".join((module.__doc__ or "").split())
    assert "(``sibling_name_sweep``, ``truth_gate``)" not in doc, "p302 still lists sibling_name_sweep in its baseline"


@pytest.mark.parametrize(
    ("stem", "phrase"),
    [
        ("test_n811_n814_n815_zero_ratchet_s144p640", "2 N811 findings"),
        ("test_n811_n814_n815_zero_ratchet_s144p640", "one N815 file"),
        ("test_tc001_annotation_only_import_ratchet_s144p649", "3 TC001 rows"),
        ("test_n801_capwords_class_ratchet_s144p653", "two N801 modules"),
        ("test_pt007_parametrize_values_list_ratchet_s144p655", "29 PT007 sites"),
        ("test_subprocess_timeout_ratchet_s144p302", "17 unbounded calls"),
        ("test_tests_unused_import_ratchet_s144q200", "6 F401 findings"),
    ],
)
def test_a_slice11_rule_code_count_turns_its_guard_red(monkeypatch: pytest.MonkeyPatch, stem: str, phrase: str) -> None:
    assert _run_guard(monkeypatch, stem, phrase) is not None, f"{stem} passed {phrase!r}"


@pytest.mark.parametrize(
    ("stem", "dated"),
    [
        ("test_subprocess_timeout_ratchet_s144p302", "231 such calls"),
        ("test_subprocess_timeout_ratchet_s144p302", "149 files"),
        ("test_subprocess_timeout_ratchet_s144p302", "31 production calls"),
        ("test_subprocess_timeout_ratchet_s144p302", "26 files"),
        ("test_subprocess_timeout_ratchet_s144p302", "Ten files"),
        ("test_subprocess_timeout_ratchet_s144p302", "12 calls"),
        ("test_n811_n814_n815_zero_ratchet_s144p640", "17 findings"),
        ("test_n811_n814_n815_zero_ratchet_s144p640", "10 files"),
        ("test_tc001_annotation_only_import_ratchet_s144p649", "16 findings"),
        ("test_tc001_annotation_only_import_ratchet_s144p649", "12 files"),
        ("test_tc001_annotation_only_import_ratchet_s144p649", "Twelve findings"),
        ("test_tc001_annotation_only_import_ratchet_s144p649", "eight files"),
        ("test_n801_capwords_class_ratchet_s144p653", "22 findings"),
        ("test_n801_capwords_class_ratchet_s144p653", "10 files"),
        ("test_pt007_parametrize_values_list_ratchet_s144p655", "47 findings"),
        ("test_pt007_parametrize_values_list_ratchet_s144p655", "26 files"),
        ("test_pt007_parametrize_values_list_ratchet_s144p655", "Eighteen findings"),
        ("test_pt007_parametrize_values_list_ratchet_s144p655", "11 test modules"),
        ("test_tests_unused_import_ratchet_s144q200", "120 findings"),
        ("test_tests_unused_import_ratchet_s144q200", "33 files"),
        ("test_tests_unused_import_ratchet_s144q200", "17 test files"),
        ("test_tests_unused_import_ratchet_s144q200", "three entries"),
    ],
)
def test_a_slice11_dated_phrase_is_kept_once_by_name(monkeypatch: pytest.MonkeyPatch, stem: str, dated: str) -> None:
    module = importlib.import_module(f"tests.{stem}")
    assert dated in " ".join((module.__doc__ or "").split()), f"{stem} no longer holds {dated!r}"
    assert _run_guard(monkeypatch, stem, dated) is not None, f"{stem} read a second {dated!r} as kept"


def test_q200_names_its_baseline_only_as_a_code_span() -> None:
    # The guard needs one ``_BASELINE`` code span, so a second bare mention would pass it; this pins every mention.
    module = importlib.import_module("tests.test_tests_unused_import_ratchet_s144q200")
    bare = re.findall(r"(?<!`)_BASELINE(?!`)", module.__doc__ or "")
    assert not bare, f"q200 names its baseline bare {len(bare)} time(s), not as the code span the guard reads"


@pytest.mark.parametrize(
    ("stem", "stale"),
    [
        ("test_web_js_cite_symbols_s144p101", "only the two other-lane files remain"),
        ("test_web_js_cite_symbols_s144p101", "none of the eleven cites by line again"),
        ("test_web_js_cite_symbols_s144p101", "Each of the eleven now names"),
        ("test_web_js_cite_symbols_s144p101", "(one cite each)"),
        ("test_stdlib_file_handler_tree_ratchet_s144p453", "residual) - no production module builds or subclasses"),
        ("test_stdlib_file_handler_tree_ratchet_s144p453", "and ONE that does not"),
        ("test_stdlib_file_handler_tree_ratchet_s144p453", "so it is the baseline below"),
    ],
)
def test_a_slice12_docstring_no_longer_restates_its_baseline(stem: str, stale: str) -> None:
    # p101 restated its _BASELINE's size ("the two other-lane files") and FIXED's first size ("the eleven", FIXED
    # holds more since RM-1402); p453's title said no production module subclasses a CRLF handler over a frozen row.
    module = importlib.import_module(f"tests.{stem}")
    assert stale not in " ".join((module.__doc__ or "").split()), f"{stem} still says {stale!r}"


# The s197 landing emptied p101's baseline (its own ratchet keeps it so).
@pytest.mark.parametrize("stem", [s for s in _SLICE12 if not s.endswith("_s144p101")])
def test_a_slice12_docstring_names_every_row_its_baseline_holds(stem: str) -> None:
    module = importlib.import_module(f"tests.{stem}")
    assert module._BASELINE, f"{stem} holds no baseline row, so this pin reads nothing"
    doc = module.__doc__ or ""
    for path in module._BASELINE:
        assert f"``{path}``" in doc, f"{stem} does not name its baseline row {path}"


def test_p101_names_fixed_as_a_code_span_and_restates_no_size_of_it() -> None:
    module = importlib.import_module("tests.test_web_js_cite_symbols_s144p101")
    doc = " ".join((module.__doc__ or "").split())
    assert "``FIXED``" in doc, "p101 does not point at the tuple that holds its fixed modules"
    assert len(module.FIXED) > 11, "FIXED no longer outgrows the dated eleven, so this pin reads nothing"


@pytest.mark.parametrize(
    ("stem", "phrase"),
    [
        ("test_web_js_cite_symbols_s144p101", "two other-lane files"),
        ("test_web_js_cite_symbols_s144p101", "14 fixed modules"),
        ("test_web_js_cite_symbols_s144p101", "three cites"),
        ("test_stdlib_file_handler_tree_ratchet_s144p453", "one handler subclass"),
        ("test_stdlib_file_handler_tree_ratchet_s144p453", "2 offenders"),
        ("test_stdlib_file_handler_tree_ratchet_s144p453", "a single offence"),
        ("test_stdlib_file_handler_tree_ratchet_s144p453", "three stdlib handlers"),
    ],
)
def test_a_slice12_own_noun_count_turns_its_guard_red(monkeypatch: pytest.MonkeyPatch, stem: str, phrase: str) -> None:
    assert _run_guard(monkeypatch, stem, phrase) is not None, f"{stem} passed {phrase!r}"


@pytest.mark.parametrize(
    ("stem", "dated"),
    [
        ("test_web_js_cite_symbols_s144p101", "eleven modules"),
        ("test_stdlib_file_handler_tree_ratchet_s144p453", "six handler subclasses"),
    ],
)
def test_a_slice12_dated_phrase_is_kept_once_by_name(monkeypatch: pytest.MonkeyPatch, stem: str, dated: str) -> None:
    module = importlib.import_module(f"tests.{stem}")
    assert dated in " ".join((module.__doc__ or "").split()), f"{stem} no longer holds {dated!r}"
    assert _run_guard(monkeypatch, stem, dated) is not None, f"{stem} read a second {dated!r} as kept"


@pytest.mark.parametrize("stem", _SLICE14)
def test_a_slice14_docstring_no_longer_calls_its_baseline_the_baseline_below(stem: str) -> None:
    module = importlib.import_module(f"tests.{stem}")
    doc = " ".join((module.__doc__ or "").split())
    for stale in ("the baseline below", "The baseline is EMPTY", "the baseline is EMPTY", "the baseline stays empty"):
        assert stale not in doc, f"{stem} still says {stale!r}"
    assert module._BASELINE == {}, f"{stem} says its _BASELINE is empty but it holds {sorted(module._BASELINE)}"


@pytest.mark.parametrize(
    ("stem", "dated"),
    [
        ("test_subprocess_text_input_newline_census_s144p1059", "four calls"),
        ("test_subprocess_text_input_newline_census_s144p1059", "four files"),
        ("test_text_mode_subprocess_stdin_lf_s144p1076", "four calls"),
        ("test_no_misnamed_test_module_s144p1086", "seven files"),
        ("test_pytest_marks_are_registered_s144p1090", "5594 modules"),
    ],
)
def test_a_slice14_dated_phrase_is_kept_once_by_name(monkeypatch: pytest.MonkeyPatch, stem: str, dated: str) -> None:
    module = importlib.import_module(f"tests.{stem}")
    assert dated in " ".join((module.__doc__ or "").split()), f"{stem} no longer holds {dated!r}"
    assert _run_guard(monkeypatch, stem, dated) is not None, f"{stem} read a second {dated!r} as kept"


# Slice 13 (final): the completeness check. Selects by a module-level ``_BASELINE``, never by name (slice 12).
_GUARD_PREFIX = "test_the_docstring_restates_no_count"
# Top-level holders without a guard that wait on another lane branch's unlanded commit. Only shrinks: an entry leaves
# when its file gains a guard. An entry absent from this tree is a holder another lane branch adds (lane/repo).
_WAITING = frozenset(
    {
        "test_a001_test_code_idiom_ratchet_s144p182.py",
        "test_ascii_source_sweep.py",
        "test_branch_idiom_ratchet_s144p163.py",
        "test_d105_zero_ratchet_s144p651.py",
        "test_d204_blank_after_class_docstring_ratchet_s144p658.py",
        "test_d301_raw_docstring_ratchet_s144p709.py",
        "test_d400_first_line_period_ratchet_s144p664.py",
        "test_d403_first_word_capital_ratchet_s144p687.py",
        "test_d404_zero_ratchet_s144p648.py",
        "test_d413_blank_after_last_section_ratchet_s144p661.py",
        "test_d417_docstring_param_ratchet_s144p509.py",
        "test_docstring_unintended_escape_ratchet_s144p482.py",
        "test_env_numeric_parse_ratchet_s144p366.py",
        "test_glob_to_path_glob_ratchet_s144p525.py",
        "test_isc002_backslash_concat_ratchet_s144p237.py",
        "test_lambda_assignment_ratchet_s144p473.py",
        "test_logging_fstring_g004_prod_ratchet_s144p495.py",
        "test_nan_selfcompare_prod_ratchet_s144p173.py",
        "test_noqa_concat_ratchet_s144p156.py",
        "test_perf102_ratchet_s144p178.py",
        "test_plw2901_loop_var_overwrite_ratchet_s144p259.py",
        "test_private_exception_name_ratchet_s144p512.py",
        "test_pt001_fixture_parens_ratchet_s144p234.py",
        "test_pt019_fixture_param_ratchet_s144p493.py",
        "test_pth100_pth120_ratchet_s144p531.py",
        "test_pth101_pth119_pth211_ratchet_s144p545.py",
        "test_pth102_pth117_pth122_ratchet_s144p543.py",
        "test_pth104_pth111_ratchet_s144p544.py",
        "test_pth105_os_replace_ratchet_s144p550.py",
        "test_pth109_getcwd_ratchet_s144p529.py",
        "test_pth110_pth112_pth113_pth114_ratchet_s144p540.py",
        "test_pth116_ratchet_s144p542.py",
        "test_pth118_ratchet_s144p547.py",
        "test_pth123_builtin_open_ratchet_s144p551.py",
        "test_pth204_pth103_pth115_ratchet_s144p539.py",
        "test_pth208_listdir_ratchet_s144p527.py",
        "test_pyi_fly_prod_ratchet_s144p216.py",
        "test_q001_multiline_quote_ratchet_s144p236.py",
        "test_q003_escaped_quote_ratchet_s144p235.py",
        "test_regex_literal_raw_pattern_ratchet_s144p523.py",
        "test_repeated_comparison_ratchet_s144p121.py",
        "test_return_ratchet_s144p144.py",
        "test_ruf056_falsy_dict_get_ratchet_s144p520.py",
        "test_s324_hash_usedforsecurity_prod_ratchet_s144p212.py",
        "test_sim102_nested_if_ratchet_s144p254.py",
        "test_sim103_ratchet_s144p145.py",
        "test_sim108_ternary_ratchet_s144p252.py",
        "test_sim115_open_context_prod_ratchet_s144p210.py",
        "test_sim115_open_context_test_code_ratchet_s144p488.py",
        "test_startswith_tuple_and_identity_comprehension_ratchet_s144p114.py",
        "test_subprocess_run_check_kw_prod_ratchet_s144p476.py",
        "test_subprocess_run_check_kw_test_code_ratchet_s144p600.py",
        "test_test_code_pth112_b904_furb_ratchet_s144p597.py",
        "test_test_unused_import_ratchet_s144p736.py",
        "test_text_mode_writer_newline_tree_ratchet_s144p243.py",
        "test_text_writer_lf_ratchet_rm481_s144p279.py",
        "test_tree_log_sink_lf_ratchet_s144p201.py",
        "test_tree_text_writer_lf_ratchet_s144p90.py",
        "test_try401_sim110_furb171_ratchet_s144p148.py",
        "test_unnecessary_int_cast_prod_ratchet_s144p489.py",
        "test_unused_import_ratchet_s144p108.py",
        "test_unused_local_ratchet_s144p106.py",
        "test_unused_loop_variable_ratchet_s144p110.py",
        "test_unused_noqa_ratchet_s144p103.py",
        "test_yoda_condition_test_code_ratchet_s144p166.py",
        "test_yoda_perf403_c408_ratchet_s144p146.py",
    }
)
# Ratchet files that hold detector config and no ``_BASELINE``: out of scope by the selection
# rule above, so they carry no guard (the exemption decision, recorded in the module docstring).
_NO_BASELINE = (
    "test_contextmanager_generator_return_ratchet_s144p310.py",
    "test_idiom_zero_ratchet_s144p180.py",
    "test_network_call_timeout_ratchet_s144p301.py",
)


def _binds_baseline(tree: ast.Module) -> bool:
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "_BASELINE" for t in node.targets):
            return True
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == "_BASELINE":
            return True
    return False


def _carries_guard(tree: ast.Module) -> bool:
    return any(isinstance(n, ast.FunctionDef) and n.name.startswith(_GUARD_PREFIX) for n in tree.body)


def _top_level_test_modules() -> dict[str, ast.Module]:
    tests = REPO_ROOT / "tests"
    return {p.name: ast.parse(p.read_text(encoding="utf-8")) for p in sorted(tests.glob("test_*.py"))}


@pytest.mark.parametrize(
    ("source", "holds"),
    [
        ("_BASELINE = {}\n", True),
        ("_BASELINE: dict[str, int] = {}\n", True),
        ("_BASELINE = frozenset()\n", True),
        ("_A = _BASELINE = set()\n", True),
        ("BASELINE = {}\n", False),
        ("def f():\n    _BASELINE = {}\n", False),
        ("class C:\n    _BASELINE = {}\n", False),
        ("_BASELINE.update({})\n", False),
    ],
)
def test_the_holder_reader_takes_module_level_bindings_only(source: str, holds: bool) -> None:
    assert _binds_baseline(ast.parse(source)) is holds


@pytest.mark.parametrize(
    ("source", "guarded"),
    [
        ("def test_the_docstring_restates_no_count_of_the_baseline():\n    pass\n", True),
        ("def test_the_docstring_restates_no_count():\n    pass\n", True),
        ("async def test_the_docstring_restates_no_count():\n    pass\n", False),
        ("class T:\n    def test_the_docstring_restates_no_count(self):\n        pass\n", False),
        ("def test_docstring_counts():\n    pass\n", False),
    ],
)
def test_the_guard_reader_takes_module_level_functions_only(source: str, guarded: bool) -> None:
    assert _carries_guard(ast.parse(source)) is guarded


def test_every_top_level_baseline_holder_carries_a_guard_or_waits() -> None:
    modules = _top_level_test_modules()
    holders = {name for name, tree in modules.items() if _binds_baseline(tree)}
    # An empty or tiny enumeration proves nothing; slices 1 to 12 alone guard fifty-nine holders.
    assert len(holders) >= len(_SLICES), f"too few _BASELINE holders found to trust this check: {sorted(holders)}"
    unguarded = {name for name in holders if not _carries_guard(modules[name])}
    new = sorted(unguarded - _WAITING)
    assert not new, (
        f"these top-level test files bind a module-level _BASELINE with no {_GUARD_PREFIX}* guard: {new}. Add the "
        "guard (see the slices above and tests/_census_doc_counts.py), or, if the file waits on another lane "
        "branch's unlanded commit, name it in _WAITING"
    )


def test_every_waiting_file_present_still_holds_an_unguarded_baseline() -> None:
    modules = _top_level_test_modules()
    present = sorted(name for name in _WAITING if name in modules)
    assert present, "no _WAITING file is in this tree, so this check reads nothing"
    guarded = [name for name in present if _carries_guard(modules[name])]
    assert not guarded, f"these _WAITING files carry a guard now, so drop them from _WAITING: {guarded}"
    gone = [name for name in present if not _binds_baseline(modules[name])]
    assert not gone, f"these _WAITING files bind no module-level _BASELINE now, so drop them from _WAITING: {gone}"


def test_no_slice_file_waits_and_every_slice_file_is_a_guarded_holder() -> None:
    modules = _top_level_test_modules()
    for stem in _SLICES:
        name = f"{stem}.py"
        assert name not in _WAITING, f"{name} is a slice file and also waits"
        assert _binds_baseline(modules[name]), f"{name} binds no module-level _BASELINE"
        assert _carries_guard(modules[name]), f"{name} carries no {_GUARD_PREFIX}* guard"


@pytest.mark.parametrize("name", _NO_BASELINE)
def test_a_detector_config_ratchet_binds_no_baseline_so_it_is_out_of_scope(name: str) -> None:
    modules = _top_level_test_modules()
    assert name in modules, f"{name} is gone; drop it from _NO_BASELINE and from the slice 13 paragraph"
    assert not _binds_baseline(modules[name]), (
        f"{name} binds a _BASELINE now, so the completeness check takes it; drop it from _NO_BASELINE"
    )
    assert name not in _WAITING
