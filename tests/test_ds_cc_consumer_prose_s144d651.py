"""S144-D-651..655: the conditional-CC contract prose matches the engine.

``cc_pressure`` imported a helper it never called, and a test patched that dead
name. The ``ConditionalCcEntry`` docstring said a coexisting slot subtracts the
unconditional value (the engine credits the larger one), named one such row when
there are four, and gave the KSante W / Sion R channel maximum as the stored
value. The consumer lists in two callers and in ``cc_pairing`` left readers out.
Every expected value here comes from the live registries or the AST.
"""
from __future__ import annotations

import ast
import re

import pytest

from agents.daemon_slayer import cc_conditional, cc_pairing, cc_pressure
from agents.daemon_slayer.ability_dps import _PER_SPELL_CC_DURATIONS
from core import cc_conditional_impact_context
from dashboard import routes_cc_conditional_pressure
from tests.test_ds_cc_reader_prose_s144d646 import _callers, _conditional_callers, _doc, _source

_REGISTRY = "agents/daemon_slayer/cc_conditional.py"
_PRESSURE = "agents/daemon_slayer/cc_pressure.py"
_ROW = r"[A-Z][A-Za-z]+ [QWER]"


def _entries() -> list[cc_conditional.ConditionalCcEntry]:
    champions = {
        *cc_conditional._PER_SPELL_CC_CONDITIONAL,  # noqa: SLF001 - registry under test
        *cc_conditional._PER_SPELL_CC_CONDITIONAL_FORMS,  # noqa: SLF001 - registry under test
    }
    return [e for c in sorted(champions) for e in cc_conditional.get_conditional_entries(c)]


def _row(entry: cc_conditional.ConditionalCcEntry) -> str:
    return f"{entry.champion} {entry.spell}"


def _coexisting() -> set[str]:
    return {_row(e) for e in _entries() if e.coexists_with_unconditional}


def _summed() -> set[str]:
    return {
        _row(e)
        for e in _entries()
        if not e.coexists_with_unconditional and _PER_SPELL_CC_DURATIONS.get(e.champion, {}).get(e.spell)
    }


def _rows_after(lead: str, prose: str) -> set[str]:
    """The ``Champion S`` rows of the one list that follows ``lead``."""
    hits = re.findall(re.escape(lead) + rf"((?:{_ROW}(?:, | and | / )?)+)", prose)
    assert len(hits) == 1, f"{lead!r} found {len(hits)} times"
    return set(re.findall(_ROW, hits[0]))


# ---------------- S144-D-651: no dead helper import ----------------


def test_cc_pressure_uses_every_name_it_imports_from_cc_conditional() -> None:
    tree = ast.parse(_source(_PRESSURE))
    imported = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module == "cc_conditional"
        for alias in node.names
    }
    used = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    assert imported
    assert imported <= used


# ---------------- S144-D-652: coexisting slots credit the larger value ----------------


def test_the_schema_doc_states_the_max_rule_and_its_rows() -> None:
    doc = _doc(cc_conditional.ConditionalCcEntry)
    assert "SUBTRACT" not in doc.upper()
    assert "single consumer" not in doc
    assert _coexisting()
    assert _rows_after("Rows that set it: ", doc) == _coexisting()


def test_the_schema_doc_names_the_rows_that_are_summed_with_their_slot() -> None:
    doc = _doc(cc_conditional.ConditionalCcEntry)
    assert "stands ALONE" not in doc
    assert _summed()
    assert _rows_after("credited on top of the unconditional one: ", doc) == _summed()


@pytest.mark.parametrize("entry", _entries(), ids=lambda e: f"{_row(e)}-{e.form_index}")
def test_the_engine_credits_what_the_schema_doc_says(entry: cc_conditional.ConditionalCcEntry) -> None:
    """Per slot in SR: the larger of the two values when flagged, else their sum."""
    slot = [e for e in cc_conditional.get_conditional_entries(entry.champion) if e.spell == entry.spell]
    base = (_PER_SPELL_CC_DURATIONS.get(entry.champion, {}).get(entry.spell) or (0.0,))[-1]
    credit = sum(e.durations_s[-1] * e.probability for e in slot)
    flagged = any(e.coexists_with_unconditional for e in slot)
    assert not flagged or len(slot) == 1
    expected = max(base, credit) if flagged else base + credit

    others_base = cc_pressure.compute_cc_pressure(entry.champion, "SR").total_cc_seconds - base
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(cc_pressure, "get_conditional_entries", lambda _champion: tuple(slot))
        total = cc_pressure.compute_cc_pressure(entry.champion, "SR", include_conditional=True).total_cc_seconds
    assert total - others_base == pytest.approx(expected)


def test_the_raw_total_doc_names_every_coexisting_row() -> None:
    doc = _doc(cc_conditional.get_total_conditional_cc_seconds)
    assert _rows_after("``coexists_with_unconditional=True`` (", doc) == _coexisting()


# ---------------- S144-D-653: the stored value beside each floor ----------------


def test_the_schema_doc_floor_table_matches_the_registry() -> None:
    doc = _doc(cc_conditional.ConditionalCcEntry)
    written = {
        row: (float(floor), float(stored))
        for row, floor, stored in re.findall(rf"({_ROW}) ([\d.]+) / ([\d.]+\d)", doc)
    }
    live = {_row(e): (e.durations_floor_s, e.durations_s[-1]) for e in _entries() if e.durations_floor_s is not None}
    assert live
    assert written == live


# ---------------- S144-D-654: consumer lists ----------------


@pytest.mark.parametrize("module", [cc_conditional_impact_context, routes_cc_conditional_pressure])
def test_a_caller_doc_gives_no_consumer_ordinal_and_points_at_the_list(module: object) -> None:
    doc = _doc(module)
    assert re.findall(r"(?i)\b(?:\d(?:st|nd|rd|th)|first) (?:overall|coach-prompt|dashboard UI) consumer", doc) == []
    assert "prior 3 are all engine math" not in doc
    assert "``agents/daemon_slayer/cc_conditional.py`` lists every reader" in doc


def test_the_list_the_callers_point_at_names_both_of_them() -> None:
    on, _forwarded = _conditional_callers()
    doc = _doc(cc_conditional)
    for module in (cc_conditional_impact_context, routes_cc_conditional_pressure):
        rel = module.__name__.replace(".", "/") + ".py"
        assert rel in on
        assert rel in doc


def test_cc_pairing_doc_names_the_other_direct_readers() -> None:
    doc = _doc(cc_pairing)
    others = _callers("get_conditional_entries") - {_REGISTRY, "agents/daemon_slayer/cc_pairing.py"}
    named = re.findall(r"The other direct readers are ((?:``[\w/]+\.py``(?:, | and )?)+)", doc)
    assert len(named) == 1
    assert set(re.findall(r"[\w/]+\.py", named[0])) == others
