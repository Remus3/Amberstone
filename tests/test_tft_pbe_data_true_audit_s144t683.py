"""tft/tft_pbe_data.py first true-audit pass (S144-T-2746..2748).

The module is the Set 17 constant set: roll odds (unverified), the Realm of
the Gods round schedule and the tempo notes. Three findings:

S144-T-2746  Every table was a plain dict / set handed out BY REFERENCE.
             tft/tft_data.py tier_odds_for_set(17) returns TIER_ODDS itself
             (tests/test_tft_data_set_id_true_audit_s144.py pins the
             identity), so one caller writing a row rewrote the Set 17 odds
             for every later coach prompt in the process, until a reload.
             The tables are now read-only views (rows included); the sets
             are frozensets.
S144-T-2747  The module docstring named two readers and missed the third:
             tft/tft_data.py tier_odds_for_set, the path that puts Set 17
             roll odds into the coach prompt (tft/tft_coach_engine.py).
S144-T-2748  Characterization: the schedule's four tables agree with each
             other and every odds row is a distribution. Nothing pinned that
             PVE_ROUNDS / GOD_ROUNDS / BOON_ROUND match ROUND_EVENTS.
"""
from __future__ import annotations

import ast
import math
from pathlib import Path

import pytest

from tft import tft_data
from tft import tft_pbe_data as pbe

REPO_ROOT = Path(__file__).resolve().parents[1]
PVE_EVENTS = {"krugs", "wolves", "raptors", "herald", "baron"}


# -- S144-T-2746: read-only tables ---------------------------------------------

def test_tier_odds_served_by_tft_data_cannot_be_rewritten():
    odds = tft_data.tier_odds_for_set(17)
    assert odds is pbe.TIER_ODDS
    with pytest.raises(TypeError):
        odds[8][5] = 0.99
    with pytest.raises(TypeError):
        odds[11] = {1: 1.0}
    assert pbe.TIER_ODDS[8][5] == 0.05
    assert 11 not in pbe.TIER_ODDS


@pytest.mark.parametrize("name", ["TIER_ODDS", "POOL_SIZES", "ROUND_EVENTS",
                                  "TEMPO_MILESTONES"])
def test_mapping_tables_are_read_only(name):
    table = getattr(pbe, name)
    key = next(iter(table))
    with pytest.raises(TypeError):
        table[key] = table[key]
    with pytest.raises((TypeError, AttributeError)):
        table.pop(key)  # type: ignore[union-attr]


@pytest.mark.parametrize("name", ["PVE_ROUNDS", "GOD_ROUNDS"])
def test_round_sets_are_frozen(name):
    rounds = getattr(pbe, name)
    assert isinstance(rounds, frozenset)
    with pytest.raises(AttributeError):
        rounds.add((9, 9))  # type: ignore[attr-defined]


def test_frozen_tables_still_compare_equal_to_plain_dicts():
    # tests/test_tft_constants_staleness.py relies on == against tft_data's
    # plain-dict Set 14 tables; a read-only view must keep that.
    assert pbe.TIER_ODDS == tft_data.TIER_ODDS_SET14
    assert pbe.POOL_SIZES == tft_data.POOL_SIZES_SET14
    assert dict(pbe.ROUND_EVENTS)[(2, 4)] == "realm_of_gods"


# -- S144-T-2747: the docstring names every reader -----------------------------

def _imports_pbe(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.module == "tft.tft_pbe_data":
                return True
            if node.module == "tft" and any(a.name == "tft_pbe_data" for a in node.names):
                return True
        if isinstance(node, ast.Import) and any(a.name == "tft.tft_pbe_data" for a in node.names):
            return True
    return False


def test_docstring_names_every_tft_module_that_imports_it():
    readers = sorted(
        f"tft/{p.name}" for p in (REPO_ROOT / "tft").glob("*.py")
        if p.name != "tft_pbe_data.py"
        and _imports_pbe(ast.parse(p.read_text("utf-8")))
    )
    # anchor: an empty enumeration must not pass
    assert {"tft/tft_data.py", "tft/tft_roll_odds.py",
            "tft/tft_state_reader.py"} <= set(readers), readers
    doc = pbe.__doc__ or ""
    missing = [r for r in readers if r not in doc]
    assert missing == [], missing


# -- S144-T-2748: schedule and odds invariants ----------------------------------

def test_round_sets_agree_with_round_events():
    ev = pbe.ROUND_EVENTS
    assert {rk for rk, e in ev.items() if e in PVE_EVENTS} == set(pbe.PVE_ROUNDS)
    assert {rk for rk, e in ev.items() if e == "realm_of_gods"} == set(pbe.GOD_ROUNDS)
    assert [rk for rk, e in ev.items() if e == "god_boon"] == [pbe.BOON_ROUND]
    assert set(ev.values()) <= PVE_EVENTS | {"opening_carousel", "realm_of_gods",
                                              "god_boon"}


def test_every_god_and_boon_round_has_a_tempo_note():
    for stage, rnd in sorted(pbe.GOD_ROUNDS):
        assert "REALM OF THE GODS" in pbe.TEMPO_MILESTONES[f"{stage}-{rnd}"]
    s, r = pbe.BOON_ROUND
    assert "GOD BOON" in pbe.TEMPO_MILESTONES[f"{s}-{r}"]
    for key in pbe.TEMPO_MILESTONES:
        stage, rnd = key.split("-")
        assert stage.isdigit() and rnd.isdigit(), key


def test_every_odds_row_is_a_distribution_over_the_pool_costs():
    assert sorted(pbe.TIER_ODDS) == list(range(1, 11))
    for level, row in pbe.TIER_ODDS.items():
        assert set(row) == set(pbe.POOL_SIZES), level
        assert all(0.0 <= p <= 1.0 for p in row.values()), level
        assert math.isclose(sum(row.values()), 1.0, abs_tol=1e-9), level


def test_set_declaration_stays_unverified():
    assert pbe.CONSTANTS_SET == 17
    assert pbe.CONSTANTS_SET_VERIFIED is False
