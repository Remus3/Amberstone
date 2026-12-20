"""S144-D-656..659: DS prose about callers, registry sizes and shipped tables matches the data.

``ehp`` called itself the second engine consumer of ``compute_cc_pressure`` and
named a coach-prompt module as the first; it is the only engine caller. Three
files recited a registry size against a 172-champion roster, and one called "no
conditional CC on the enemy team" the common case. ``server`` gave a stale
AD-axis count, and two comments described build-order tables that shipped long
ago as the live ones. Every expected value comes from the AST or the live data.
"""
from __future__ import annotations

import functools
import json
import re

import pytest

from agents.daemon_slayer import cc_conditional, cc_pressure, ehp, hybrid, rank
from agents.daemon_slayer.ability_dps import _PER_SPELL_CC_DURATIONS
from agents.daemon_slayer.data_loader import DataSnapshot
from core import cc_blended_ehp_context, cc_conditional_impact_context
from tests.test_ds_cc_reader_prose_s144d646 import _ENGINE, _ROOT, _callers, _doc, _prose

_EHP = f"{_ENGINE}/ehp.py"
_COUNT_OF_ROSTER = re.compile(r"\b\d+ of 17\d\b")


@functools.cache
def _orders(mode: str) -> dict[str, object]:
    data = _ROOT / "data" / "daemon_slayer"
    patch = (data / "current.txt").read_text(encoding="utf-8").strip()
    table = json.loads((data / patch / f"build_orders_{mode}.json").read_text(encoding="utf-8"))["build_orders"]
    assert len(table) > 150
    return table


def _champions_with(mode: str, item_id: str) -> int:
    return sum(f'"{item_id}"' in json.dumps(branches) for branches in _orders(mode).values())


# ---------------- S144-D-656: who calls compute_cc_pressure ----------------


def test_cc_pressure_doc_names_every_direct_caller() -> None:
    named = re.findall(r"Its direct callers are ((?:``[\w/]+\.py``(?:, | and )?)+)", _doc(cc_pressure))
    assert len(named) == 1
    assert set(re.findall(r"[\w/]+\.py", named[0])) == _callers("compute_cc_pressure")


def test_ehp_is_the_only_engine_caller_and_says_so() -> None:
    engine_callers = [c for c in _callers("compute_cc_pressure") if c.startswith(_ENGINE)]
    assert engine_callers == [_EHP]
    assert "the only engine module that calls ``compute_cc_pressure``" in _doc(ehp.compute_ehp)


@pytest.mark.parametrize(
    "rel",
    [
        _EHP,
        "core/cc_blended_ehp_context.py",
        f"{_ENGINE}/tests/test_ehp_cc_blended.py",
        "tests/test_cc_blended_ehp_context.py",
    ],
)
def test_no_prose_ranks_the_callers(rel: str) -> None:
    assert not re.search(r"(?i)\b(?:2nd|second) engine math consumer", _prose(rel))


def test_the_blended_renderer_doc_still_names_the_engine_field() -> None:
    assert "``cc_blended_ehp``" in _doc(cc_blended_ehp_context)


# ---------------- S144-D-657: registry sizes ----------------


def test_cc_pressure_doc_states_the_live_registry_size() -> None:
    written = re.findall(r"(\d+) entries across (\d+) champions", _doc(cc_pressure))
    entries = sum(len(spells) for spells in _PER_SPELL_CC_DURATIONS.values())
    assert written == [(str(entries), str(len(_PER_SPELL_CC_DURATIONS)))]


@pytest.mark.parametrize("obj", [ehp.compute_ehp, cc_conditional_impact_context], ids=["ehp", "impact"])
def test_a_reader_recites_no_registry_size(obj: object) -> None:
    assert _COUNT_OF_ROSTER.findall(_doc(obj)) == []
    assert "89 of" not in _doc(obj)


def test_an_empty_conditional_line_is_not_called_the_common_case() -> None:
    """A random five-champion team carries at least one registered row more often than not."""
    carriers = {*cc_conditional._PER_SPELL_CC_CONDITIONAL, *cc_conditional._PER_SPELL_CC_CONDITIONAL_FORMS}  # noqa: SLF001
    roster = len(DataSnapshot.load().champions)
    none = 1.0
    for drawn in range(5):
        none *= (roster - len(carriers) - drawn) / (roster - drawn)
    assert none < 0.5
    assert "common case" not in _doc(cc_conditional_impact_context)


# ---------------- S144-D-658: the AD-axis count ----------------


def test_server_gives_no_ad_axis_count_and_points_at_the_guarded_one() -> None:
    prose = _prose(f"{_ENGINE}/server.py")
    start = prose.index("add the credited-type ability term to the AD branch")
    block = prose[start : start + 600]
    assert not _COUNT_OF_ROSTER.search(block)
    assert "``hybrid._damage_axis``" in block
    assert callable(hybrid._damage_axis)  # noqa: SLF001 - the name the comment points at


# ---------------- S144-D-659: shipped build-order tables ----------------


def test_the_arena_spatula_is_denied_and_absent_and_the_comment_says_when_it_was_there() -> None:
    assert "224403" in rank._NON_COACHABLE_ITEM_IDS  # noqa: SLF001 - registry under test
    assert _champions_with("arena", "224403") == 0
    prose = _prose(f"{_ENGINE}/rank.py")
    assert "224403 sits at slot index 2" not in prose
    assert "before the deny 224403 sat at slot index 2" in prose


def test_the_heartsteel_comment_recites_no_build_order_count() -> None:
    assert _champions_with("sr", "3084") < 49
    assert "shipped SR build orders" not in _prose(f"{_ENGINE}/_effects_data.py")


def test_the_spatula_test_comment_speaks_of_the_old_table() -> None:
    assert "82 of 173 champions do" not in _prose(f"{_ENGINE}/tests/test_non_coachable_arena_spatula_a27b.py")
