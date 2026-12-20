"""True-audit cycle 788 (S144-T-3152..3155): core/aram_item_interaction_context.py.

A cue is a claim about the player's own games against THIS comp at THIS time.
These tests pin that an unknown comp or an unknown clock claims nothing, that a
bad snapshot row costs only itself, and that a bad roster entry never removes
the caption slot of every item.
"""
from __future__ import annotations

import json
import logging

import pytest

from core import aram_item_interaction_context as ctx
from core.aram_comp_verdict import compute_factors
from core.aram_item_interaction import shape_from_factors
from core.failed_load_gate import FailedLoadGate

BORK = "Blade of the Ruined King"
CUE = "58% n=27 +310g"
TEAM = ["Ashe", "Lux"]
SHAPE = "mixed/fl_none"


def _cell(**over) -> dict:
    base = {
        "shape": SHAPE, "item_id": 3153, "name": BORK, "timing": "mid",
        "n": 27, "winrate_smoothed": 0.5812, "gold_swing": 310.4,
    }
    base.update(over)
    return base


def _doc(cells, **over) -> dict:
    doc = {"schema": ctx.SCHEMA, "patch": "16.14.1", "matches": 2049, "cells": cells}
    doc.update(over)
    return doc


@pytest.fixture
def snapshot(tmp_path, monkeypatch):
    """Point the REAL default read path at a tmp snapshot written by the test."""
    path = tmp_path / "snap.json"
    monkeypatch.setattr(ctx, "_DEFAULT_PATH", path)
    monkeypatch.setattr(ctx, "_INDEX", None)
    monkeypatch.setattr(ctx, "_INDEX_GATE", FailedLoadGate())

    def write(doc) -> None:
        text = doc if isinstance(doc, str) else json.dumps(doc)
        path.write_bytes(text.encode("utf-8"))
        ctx._INDEX = None

    return write


def _cues(team=TEAM, t=600.0, names=(BORK,)):
    return ctx.item_interaction_cues(team, t, names, game_mode="ARAM")


def test_fixture_team_has_the_fixture_shape():
    factors = compute_factors(TEAM)
    assert factors["n"] == 2
    assert shape_from_factors(factors) == SHAPE


# ------------------------------------------- S144-T-3152: an unknown comp

@pytest.mark.parametrize("team", [
    None, [], [None], ["", "  "], ["Nonexistent Champ"], [999999], [True],
    "Ashe", 5,
])
def test_unknown_comp_claims_nothing(snapshot, team):
    snapshot(_doc([_cell()]))
    assert _cues(team) == {BORK: ctx.CUE_SENTINEL}


def test_partly_known_comp_still_reads_its_shape(snapshot):
    snapshot(_doc([_cell()]))
    assert _cues([None, "Nonexistent Champ", *TEAM]) == {BORK: CUE}


# ------------------------------------------- S144-T-3153: an unknown clock

@pytest.mark.parametrize("t", [None, "", "soon", True, float("nan"), float("inf"), [], -5.0])
def test_unknown_clock_claims_nothing(snapshot, t):
    snapshot(_doc([_cell(timing=b) for b in ("early", "mid", "late")]))
    assert _cues(t=t) == {BORK: ctx.CUE_SENTINEL}


@pytest.mark.parametrize("t", [0, 0.0, 12, "12.5"])
def test_known_early_clock_still_reads_early(snapshot, t):
    snapshot(_doc([_cell(timing="early")]))
    assert _cues(t=t) == {BORK: CUE}


# ------------------------------------------- S144-T-3154: a bad snapshot row

@pytest.mark.parametrize("bad", [
    {"winrate_smoothed": float("inf")},
    {"winrate_smoothed": float("nan")},
    {"winrate_smoothed": 58.12},
    {"winrate_smoothed": -0.1},
    {"winrate_smoothed": True},
    {"n": float("inf")},
    {"n": 0},
    {"n": -3},
    {"n": True},
    {"n": 10 ** 400},
])
def test_bad_row_costs_only_itself(snapshot, bad):
    snapshot(_doc([_cell(item_id=1, name="Bad Row", **bad), _cell()]))
    assert _cues(names=["Bad Row", BORK]) == {"Bad Row": ctx.CUE_SENTINEL, BORK: CUE}


@pytest.mark.parametrize("swing", [float("inf"), float("-inf"), float("nan"), True, "x"])
def test_bad_gold_swing_costs_only_the_gold_clause(snapshot, swing):
    snapshot(_doc([_cell(gold_swing=swing)]))
    assert _cues() == {BORK: "58% n=27"}


def test_zero_gold_swing_is_a_reading(snapshot):
    snapshot(_doc([_cell(gold_swing=0)]))
    assert _cues() == {BORK: "58% n=27 +0g"}


@pytest.mark.parametrize("iid", [float("inf"), True, None, "x"])
def test_bad_item_id_still_renders_by_name(snapshot, iid):
    snapshot(_doc([_cell(item_id=iid)]))
    assert _cues() == {BORK: CUE}
    assert _cues(names=[BORK.lower()]) == {BORK.lower(): CUE}


@pytest.mark.parametrize("matches", [float("inf"), float("nan"), -4, True, "x", None])
def test_bad_match_count_costs_only_its_clause(snapshot, matches):
    snapshot(_doc([_cell()], matches=matches))
    assert _cues() == {BORK: CUE}
    assert ctx.cue_provenance() == "own ARAM corpus patch=16.14.1"


@pytest.mark.parametrize("schema", [None, "aram_item_interaction/v2", 1])
def test_other_schema_is_a_failed_load_that_heals(snapshot, schema, caplog):
    snapshot(_doc([_cell()], schema=schema))
    with caplog.at_level(logging.WARNING, logger=ctx.__name__):
        assert _cues() == {}
        assert _cues() == {}
    assert sum("schema" in r.getMessage() for r in caplog.records) == 1
    assert ctx._INDEX is None
    snapshot(_doc([_cell()]))
    ctx._INDEX_GATE.reset()
    assert _cues() == {BORK: CUE}


def test_load_index_never_raises_on_a_deeply_nested_file(tmp_path):
    path = tmp_path / "deep.json"
    path.write_bytes(b"[" * 200000)
    assert ctx._load_index(path) == {}


# ------------------------------------------- S144-T-3155: a bad request entry

def test_odd_digit_in_the_roster_keeps_every_slot(snapshot):
    # chr(0xB2) passes str.isdigit() and int() refuses it.
    snapshot(_doc([_cell()]))
    assert _cues([chr(0xB2), *TEAM]) == {BORK: CUE}


def test_numeric_string_id_still_resolves(snapshot):
    snapshot(_doc([_cell()]))
    assert _cues(["22"]) == {BORK: CUE}


def test_bare_string_of_items_is_not_split_into_letters(snapshot):
    snapshot(_doc([_cell()]))
    assert _cues(names=BORK) == {}
