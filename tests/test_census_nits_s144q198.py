"""S144-Q-198 - the S144-Q-193 verifier's nits on the census docstring guards.

Measured 2026-11-11 on a52a2b704 by appending each phrase to the module docstring and calling the guard:

- (a) p316 and p498 moved to the shared ``local_counts`` in S144-Q-193, which skips a phrase followed by "per", so
  "four names per module" and "four exemptions per file" passed both (their private regexes had read them). Both
  guards now read "per" (``local_counts(..., read_per=True)``); a count after a dot or a hyphen ("v1.4 names") stays
  unread by design, a version or an id is not a count, and each guard's own docstring says so.
- (b) "one entry point" read as a count of entries in every guard (the shared nouns read the singular "entry" since
  S144-Q-193). The shared nouns skip "entry point(s)" now; "two entries point at it" is still a count. Measured
  first: no census guard module docstring holds "entry point".
- (c) p373's "is / are empty" was unanchored, so "the queue is empty" turned it red. It reads only ``_NAMED``, "it"
  or "dict(s)" before "is / are empty" now, like p433's anchor on "baseline(s)".
"""

from __future__ import annotations

import ast
import importlib
from pathlib import Path

import pytest

from tests._census_doc_counts import local_counts, stale_counts

_TESTS = Path(__file__).resolve().parent
_GUARD_PREFIX = "test_the_docstring_restates_no_count"
_P316 = ("test_unsafe_call_census_s144p316", "test_the_docstring_restates_no_count_of_the_production_only_names")
_P373 = ("test_variable_mode_open_census_s144p373", "test_the_docstring_restates_no_count_of_the_named_rows")
_P498 = ("test_zero_reference_defs_census_s144p498", "test_the_docstring_restates_no_count_of_the_exemptions_or_removals")


def _run_guard(monkeypatch: pytest.MonkeyPatch, guard: tuple[str, str], extra: str) -> AssertionError | None:
    module = importlib.import_module(f"tests.{guard[0]}")
    monkeypatch.setattr(module, "__doc__", f"{module.__doc__}\nThe prose said {extra} once.\n")
    try:
        getattr(module, guard[1])()
    except AssertionError as exc:
        return exc
    return None


def _all_guards() -> list[tuple[str, str]]:
    """Every module-level docstring guard under tests/, found by name as S144-Q-183 finds them."""
    found = []
    for path in sorted(_TESTS.glob("test_*.py")):
        if path.name == Path(__file__).name:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        found += [(path.stem, node.name) for node in tree.body
                  if isinstance(node, ast.FunctionDef) and node.name.startswith(_GUARD_PREFIX)]
    return found


_GUARDS = _all_guards()


def test_the_guard_discovery_is_not_vacuous() -> None:
    assert len(_GUARDS) >= 30, _GUARDS
    assert _P316 in _GUARDS and _P373 in _GUARDS and _P498 in _GUARDS


@pytest.mark.parametrize(
    ("guard", "phrase"),
    [
        (_P316, "four names per module"),
        (_P316, "Two production-only SPELLINGS per line"),
        (_P316, "one name per module"),
        (_P498, "four exemptions per file"),
        (_P498, "four names per module"),
        (_P498, "Two REMOVED symbols per module"),
    ],
    ids=lambda v: v if isinstance(v, str) else v[0],
)
def test_a_count_followed_by_per_turns_p316_and_p498_red(
    monkeypatch: pytest.MonkeyPatch, guard: tuple[str, str], phrase: str
) -> None:
    assert _run_guard(monkeypatch, guard, phrase) is not None, f"{guard[0]} passed {phrase!r}"


@pytest.mark.parametrize("guard", [_P316, _P498], ids=lambda g: g[0])
def test_p316_and_p498_name_the_dot_and_hyphen_blind_spot(guard: tuple[str, str]) -> None:
    doc = getattr(importlib.import_module(f"tests.{guard[0]}"), guard[1]).__doc__ or ""
    assert '"per"' in doc and "v1.4 names" in doc, f"{guard[1]} must say it reads per and skips a version count"


def test_local_counts_still_skips_per_by_default() -> None:
    assert not local_counts("one row per function", ("rows?",))
    assert local_counts("one row per function", ("rows?",), read_per=True) == ["one row"]
    assert not local_counts("v1.4 rows", ("rows?",), read_per=True)


@pytest.mark.parametrize(
    "phrase", ["one entry point", "a single entry point", "two entry points", "The Sole ENTRY POINT", "1 entry  point"]
)
def test_the_shared_detector_skips_an_entry_point(phrase: str) -> None:
    assert not stale_counts(f"The prose said {phrase} once.")


@pytest.mark.parametrize("phrase", ["one entry", "two entries point at it", "one entry pointer", "a single entry."])
def test_the_shared_detector_still_reads_an_entry(phrase: str) -> None:
    assert stale_counts(f"The prose said {phrase} once.")


@pytest.mark.parametrize("guard", _GUARDS, ids=lambda g: f"{g[0]}::{g[1]}")
def test_no_guard_reads_an_entry_point_as_a_count(monkeypatch: pytest.MonkeyPatch, guard: tuple[str, str]) -> None:
    assert _run_guard(monkeypatch, guard, "a single entry point") is None, f"{guard[0]} read 'a single entry point'"


@pytest.mark.parametrize(
    "phrase", ["_NAMED is empty", "``_NAMED`` IS EMPTY", "it is empty", "both dicts are empty", "the dict is empty"]
)
def test_p373_reads_an_anchored_empty(monkeypatch: pytest.MonkeyPatch, phrase: str) -> None:
    assert _run_guard(monkeypatch, _P373, phrase) is not None, f"p373 passed {phrase!r}"


@pytest.mark.parametrize("phrase", ["the queue is empty", "the list is empty", "stdout is empty", "edit is empty"])
def test_p373_skips_an_unanchored_empty(monkeypatch: pytest.MonkeyPatch, phrase: str) -> None:
    assert _run_guard(monkeypatch, _P373, phrase) is None, f"p373 went red on {phrase!r}"
