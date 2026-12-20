"""S144-D-646..650: DS crowd-control prose matches the code and the registries.

The conditional-CC module still spoke of future consumers, cc_pressure said it
called a helper it does not call, the tenacity comments recited a champion count
the snapshot had left behind (and one said 0.80 where every live value is above
1.0), and condition-tag comments named champions whose rows carry another tag.
The facts come from the AST of every production module and from the live
registries, so a new reader or a moved row turns the prose red.
"""
from __future__ import annotations

import ast
import functools
import re
from collections import defaultdict
from pathlib import Path

import pytest

from agents.daemon_slayer import cc_conditional, cc_pressure, ehp
from tests._repo_walk import relative_posix, repo_files

_ROOT = Path(__file__).resolve().parent.parent
_ENGINE = "agents/daemon_slayer"
_REGISTRY = f"{_ENGINE}/cc_conditional.py"
_PRESSURE = f"{_ENGINE}/cc_pressure.py"
_UNUSED_TAG = "No registry entry uses this tag"
_PY = re.compile(r"[\w/]+\.py")
# Files whose prose describes the ARAM tenacity set.
_TENACITY_PROSE = (
    f"{_ENGINE}/engine.py",
    f"{_ENGINE}/ehp.py",
    _PRESSURE,
    "core/cc_blended_ehp_context.py",
    "core/cc_conditional_impact_context.py",
)


def _source(rel: str) -> str:
    return (_ROOT / rel).read_text(encoding="utf-8-sig")


def _prose(rel: str) -> str:
    """The file as one line of words: comment marks and line breaks dropped."""
    return " ".join(re.sub(r"(?m)^\s*#", " ", _source(rel)).split())


def _doc(obj: object) -> str:
    return " ".join((obj.__doc__ or "").split())


@functools.cache
def _calls() -> dict[str, list[tuple[str, dict[str, ast.expr]]]]:
    """Production file -> every call it makes, as (function name, keywords)."""
    out: dict[str, list[tuple[str, dict[str, ast.expr]]]] = {}
    for path in repo_files():
        rel = relative_posix(path)
        if rel.startswith("tools/") or "tests/" in rel:
            continue
        found: list[tuple[str, dict[str, ast.expr]]] = []
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8-sig"))):
            if isinstance(node, ast.Call):
                name = getattr(node.func, "attr", None) or getattr(node.func, "id", "")
                found.append((name, {k.arg: k.value for k in node.keywords if k.arg}))
        out[rel] = found
    assert len(out) > 100, "the repo walk found almost no production code"
    return out


def _callers(name: str) -> set[str]:
    return {rel for rel, calls in _calls().items() if any(called == name for called, _ in calls)}


def _conditional_callers() -> tuple[set[str], set[str]]:
    """compute_cc_pressure callers: (pass a literal True, pass their own flag on)."""
    on: set[str] = set()
    forwarded: set[str] = set()
    for rel, calls in _calls().items():
        for name, keywords in calls:
            flag = keywords.get("include_conditional")
            if name != "compute_cc_pressure" or flag is None:
                continue
            if isinstance(flag, ast.Constant):
                assert flag.value is True, f"{rel} passes {flag.value!r}"
                on.add(rel)
            else:
                forwarded.add(rel)
    return on, forwarded


def _named_after(lead: str, prose: str) -> set[str]:
    """The .py files one sentence names after ``lead``."""
    hits = re.findall(re.escape(lead) + r"((?:`*[\w/]+\.py`*(?:, | and )?)+)", prose)
    assert len(hits) == 1, f"{lead!r} found {len(hits)} times"
    return set(_PY.findall(hits[0]))


# ---------------- S144-D-646: who reads the conditional registry ----------------


def test_module_doc_names_every_reader_of_the_entries() -> None:
    doc = _doc(cc_conditional)
    readers = _callers("get_conditional_entries") - {_REGISTRY}
    assert _named_after("Its entries are read by ", doc) == readers


def test_module_doc_names_who_turns_the_conditional_axis_on() -> None:
    doc = _doc(cc_conditional)
    on, forwarded = _conditional_callers()
    assert on
    assert _named_after("The flag is passed as True by ", doc) == on
    assert _named_after("and a caller's own flag is passed on by ", doc) == forwarded


def test_no_prose_calls_the_conditional_consumers_future() -> None:
    stale = re.findall(
        r"[Ff]uture consumers?(?: logic)?|any future consumer|4 (?:prior|existing) consumers|without any consumer wire",
        _prose(_REGISTRY),
    )
    assert stale == []


# ---------------- S144-D-647: cc_pressure sums the entries itself ----------------


def test_the_raw_total_helper_has_no_production_caller_and_says_so() -> None:
    assert _callers("get_total_conditional_cc_seconds") == set()
    said = "No production code calls it"
    assert said in _doc(cc_conditional.get_total_conditional_cc_seconds)
    assert said in _doc(cc_conditional)


def test_compute_cc_pressure_names_the_helper_it_calls() -> None:
    doc = _doc(cc_pressure.compute_cc_pressure)
    assert _callers("_conditional_credit_seconds") == {_PRESSURE}
    assert "``_conditional_credit_seconds``" in doc
    assert "get_total_conditional_cc_seconds" not in doc


def test_cc_pressure_and_ehp_recite_no_stale_registry_size() -> None:
    assert "44 of 172" not in _prose(_PRESSURE)
    assert "128 absent" not in _prose(_PRESSURE)
    assert "4 existing consumers" not in _prose(_PRESSURE)
    assert "18-entry" not in _prose(f"{_ENGINE}/ehp.py")
    assert "4 cc_blended_ehp consumers" not in _prose(f"{_ENGINE}/ehp.py")


# ---------------- S144-D-648, 649: ARAM tenacity ----------------


@pytest.mark.parametrize("rel", _TENACITY_PROSE)
def test_no_prose_recites_how_many_champions_carry_a_modifier(rel: str) -> None:
    prose = _prose(rel)
    assert "enacity" in prose
    stale = re.findall(
        r"\b\d+ (?:ARAM champs|champs non-|non-modified|modified[- ])", prose
    )
    assert stale == []


def test_engine_comment_lists_no_ability_haste_roster() -> None:
    assert "champs non-zero" not in _prose(f"{_ENGINE}/engine.py")


def test_tenacity_direction_prose_matches_the_snapshot() -> None:
    values = cc_pressure._TENACITY_MAP.values()  # noqa: SLF001 - the snapshot set is the fact
    assert values
    assert min(values) > 1.0
    doc = _doc(ehp.effective_cc_duration)
    assert "most ARAM assassins" not in doc
    assert "``tenacity_mult > 1.0`` -> longer CC (every modified champion" in doc
    assert "handful of shorteners" not in _prose(f"{_ENGINE}/ehp.py")


def test_engine_prose_names_who_reports_the_tenacity_multiplier() -> None:
    prose = _prose(f"{_ENGINE}/engine.py")
    assert "once it ingests enemy CC" not in prose
    assert "an EHP-side scorer that ingests" not in prose
    named = _named_after("The multiplier is reported by ", prose)
    readers = {
        rel.rpartition("/")[2]
        for rel in _calls()
        if rel.startswith(f"{_ENGINE}/") and 'stats.get("aram_tenacity_mult"' in _code(rel)
    }
    assert named == readers


def _code(rel: str) -> str:
    """The file without comments or docstrings."""
    tree = ast.parse(_source(rel))
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and ast.get_docstring(
            node
        ):
            node.body[0] = ast.Pass()
    return ast.unparse(tree).replace("'", '"')


# ---------------- S144-D-650: condition-tag comments ----------------


def _tag_comments() -> dict[str, str]:
    """Tag value -> the comment block under its ``COND_*`` constant."""
    blocks = re.findall(r'(?m)^COND_\w+ = "(\w+)"\n((?:#.*\n)+)', _source(_REGISTRY))
    return {tag: " ".join(block.replace("#", " ").split()) for tag, block in blocks}


def _rows() -> dict[str, set[tuple[str, str]]]:
    out: dict[str, set[tuple[str, str]]] = defaultdict(set)
    champions = {
        *cc_conditional._PER_SPELL_CC_CONDITIONAL,  # noqa: SLF001 - registry under test
        *cc_conditional._PER_SPELL_CC_CONDITIONAL_FORMS,  # noqa: SLF001 - registry under test
    }
    for champion in champions:
        for entry in cc_conditional.get_conditional_entries(champion):
            out[entry.condition].add((champion, entry.spell))
    return out


_TAGS = sorted(cc_conditional._DEFAULT_CONDITION_PROBABILITY)  # noqa: SLF001 - registry under test


def test_every_tag_has_a_comment() -> None:
    assert sorted(_tag_comments()) == _TAGS


@pytest.mark.parametrize("tag", _TAGS)
def test_a_tag_comment_names_only_rows_that_carry_the_tag(tag: str) -> None:
    comment = _tag_comments()[tag]
    rows = _rows()[tag]
    assert (_UNUSED_TAG in comment) == (not rows)
    assert "no registry entry consumes" not in comment
    if not rows:
        return
    pairs = re.findall(r"((?:[A-Z][a-z]+ )+)([QWER])\b", comment)
    named = {(name.replace(" ", ""), slot) for name, slot in pairs}
    assert named, "the comment names no row"
    roster = {champion.lower(): champion for champion, _slot in rows}
    assert {(roster.get(name.lower(), name), slot) for name, slot in named} <= rows
