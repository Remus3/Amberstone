"""S144-D-661..665: roster counts in DS and DS-consumer prose match the live data.

The Brawl and SR prompt builders called an enemy team with no conditional CC "the
common case at 23/172 champs"; a random five-champion team carries a row more
often than not (``test_ds_live_count_prose_s144d656`` computes it).
The NEXT BUY fallback said 67 Arena champions have a lean bucket that differs
from ``balanced``; it is 65. The ARAM balance doc gave a count for "non-neutral"
without saying it covered only the two damage fields. The other counts were
right and unguarded. Every expected value comes from the live data.
"""
from __future__ import annotations

import functools
import re

import pytest

import item_advisor
from agents.daemon_slayer import matchup, server
from agents.daemon_slayer._crit_chance_overrides import _CRIT_CHANCE, crit_chance_entry
from agents.daemon_slayer._crit_conversion_overrides import _CRIT_CONVERSION, crit_conversion_entry
from agents.daemon_slayer.data_loader import DataSnapshot
from core import aram_balance_context, next_buy_fallback
from tests.test_ds_cc_reader_prose_s144d646 import _ENGINE, _doc, _prose
from tests.test_ds_live_count_prose_s144d656 import _orders


@functools.cache
def _snapshot() -> DataSnapshot:
    return DataSnapshot.load()


def _roster() -> int:
    return len(_snapshot().champions)


# ---------------- S144-D-661: the Brawl and SR prompt comments ----------------


@pytest.mark.parametrize("rel", ["coaches/brawl_coach.py", "coach_integration/_sr_prompt.py"])
def test_no_prompt_builder_calls_an_empty_conditional_line_common(rel: str) -> None:
    prose = _prose(rel)
    start = prose.index("Aggregate enemy CONDITIONAL CC -> blended-EHP impact")
    block = prose[start : prose.index("_cc_conditional_line = ", start)]
    assert "conditional CC entry" in block
    assert "common case" not in block
    assert not re.search(r"\d+/17\d", block)


# ---------------- S144-D-662: the NEXT BUY fallback ----------------


def _leaning(mode: str) -> int:
    return sum(
        row["ad_heavy"] != row["balanced"] or row["ap_heavy"] != row["balanced"]
        for row in _orders(mode).values()
    )


def test_next_buy_doc_states_the_live_lean_counts() -> None:
    pattern = r"(\d+) of (\d+) SR champions, (\d+) of (\d+) ARAM and (\d+) of (\d+) Arena have a lean bucket"
    written = re.findall(pattern, _doc(next_buy_fallback))
    expected = [str(n) for mode in ("sr", "aram", "arena") for n in (_leaning(mode), len(_orders(mode)))]
    assert written == [tuple(expected)]


def test_next_buy_doc_states_the_curated_table_size() -> None:
    written = re.findall(r"covering exactly (\d+) of (\d+) champions", _doc(next_buy_fallback))
    assert written == [(str(len(item_advisor.CHAMPION_BUILDS)), str(_roster()))]


# ---------------- S144-D-663: the ARAM balance non-goal ----------------


def test_the_aram_non_goal_names_the_fields_and_recites_no_count() -> None:
    doc = _doc(aram_balance_context)
    non_goal = doc[doc.index("deliberate NON-GOAL") :]
    assert "Most champions carry a non-neutral damage multiplier" in non_goal
    assert not re.search(r"\d+/17\d|\d+ of 17\d", non_goal)
    assert len(aram_balance_context._BALANCE_MAP) > _roster() / 2  # noqa: SLF001 - map under test


# ---------------- S144-D-664: the ARENA addend axis ----------------


@pytest.mark.parametrize(
    ("prose", "pattern", "times"),
    [
        (_doc(matchup), r"(\d+) of (\d+) champions(?: carry a wiki ``ar`` axis|, axes)", 2),
        (_doc(server._route_stats), r"(\d+) of (\d+) champions carry an ``ar`` axis", 1),  # noqa: SLF001
        (_prose(f"{_ENGINE}/ability_dps.py"), r"_resolve_mode_addends, (\d+) of (\d+) champions carry an axis", 1),
    ],
    ids=["matchup", "server", "ability_dps"],
)
def test_the_arena_axis_count_is_live(prose: str, pattern: str, times: int) -> None:
    carriers = sum(bool(_snapshot().mode_modifier(cid, "ARENA")) for cid in _snapshot().champions)
    assert re.findall(pattern, prose) == [(str(carriers), str(_roster()))] * times


# ---------------- S144-D-665: crit registries and the boots slot ----------------


@pytest.mark.parametrize(
    ("entry", "registry"),
    [(crit_chance_entry, _CRIT_CHANCE), (crit_conversion_entry, _CRIT_CONVERSION)],
    ids=["chance", "conversion"],
)
def test_a_crit_accessor_states_how_many_champions_are_unregistered(entry: object, registry: dict) -> None:
    assert set(registry) <= set(_snapshot().champions)
    written = re.findall(r"None is the overwhelmingly common answer \((\d+) of (\d+) champions\)", _doc(entry))
    assert written == [(str(_roster() - len(registry)), str(_roster()))]


def test_the_crit_seam_comments_state_the_live_registry_sizes() -> None:
    roster = str(_roster())
    dps = _prose(f"{_ENGINE}/dps.py")
    unregistered = [(str(_roster() - len(reg)), roster) for reg in (_CRIT_CONVERSION, _CRIT_CHANCE)]
    assert re.findall(r"(?i)unregistered champion \((\d+) of (\d+)\)", dps) == unregistered
    registered = [(str(len(_CRIT_CHANCE)), roster)]
    for rel in (f"{_ENGINE}/server.py", "core/daemon_slayer_client.py"):
        assert re.findall(r"Only (\d+) of (\d+) champions (?:have|carry) a registry row", _prose(rel)) == registered


def test_the_boots_comment_states_the_live_index_one_count() -> None:
    items = _snapshot().items
    orders = _orders("sr")
    boots = sum("Boots" in items[str(row["balanced"][1])].get("tags", ()) for row in orders.values())
    written = re.findall(r"(\d+) of (\d+) champions hold boots at index 1", _prose("dashboard/_deterministic_coaching.py"))
    assert written == [(str(boots), str(len(orders)))]
