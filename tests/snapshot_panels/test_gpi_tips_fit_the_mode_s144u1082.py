"""S144-U-1082: the radar's tip speaks of the map the games were played on.

The View Profile radar turns the operator's weakest axis into one line of
advice. Every line was written for the Rift and was shown for every mode, so
an ARAM player was told to take dragons, catch side waves, ward the flanks or
punish recalls. The Bridge has one lane, no dragon, no ward and no recall.

MEASURED on the operator's stored games, over every rolling 20-game window:
of 1985 ARAM windows the tip was Survival 484 times, Tempo 378, Objectives
299 and Farming 264, and each of those four lines named something the map
does not have. In the 2004 ARAM games the operator took no dragon and no
baron. In the 159 Arena games they took no dragon, baron, tower or inhibitor,
and no game has more than 7 minion kills, yet the Home card named Farming as
a strength or a weakness in 42 of 159 Arena windows of 24 hours.

THE FIX (core/player_gpi.py): ARAM and Arena have their own lines, and Arena
names neither farming nor objectives. The Rift's lines stay word for word.

Every payload here is graded by the real scorer over an in-memory store.
"""
import re

import pytest

from core import player_gpi
from tests.snapshot_panels.test_home_snapshot_tags_true_of_the_median_s144u1081 import (
    _WINDOW,
    _paint,
    _store,
)

# What only the Rift has. "plate" is turret plating, "flank" the jungle side.
_RIFT_ONLY = re.compile(
    r"\b(dragons?|barons?|heralds?|side waves?|side lanes?|wards?|warding|"
    r"control ward|sweep|recalls?|plates?|jungle|flanks?|spawns?)\b", re.I)
# Arena has no lane, wave or building either.
_LANE_ONLY = re.compile(
    r"\b(waves?|minions?|CS|last-hit|towers?|turrets?|inhibitors?|lane)\b", re.I)

# The Rift's lines as they shipped. They must not change.
_RIFT_TIPS = {
    "aggression": "Look for more fights - your damage to champions trails your "
                  "norm; group and trade when your cooldowns are up.",
    "farming": "Farm tighter - your CS per minute is below your baseline; catch "
               "the side waves between objectives.",
    "vision": "Ward more - your vision per minute is low; carry a control ward "
              "and sweep before objectives.",
    "objectives": "Contest objectives - you take fewer dragons / towers than "
                  "usual; rotate with your team on spawns.",
    "survival": "Die less - your deaths per minute are up; respect enemy power "
                "spikes and ward your flanks.",
    "tempo": "Build a lead - your gold per minute is low; punish recalls and "
             "convert kills into plates and CS.",
}
# The axes each mode may name.
_NAMED = {
    "sr": set(_RIFT_TIPS),
    "aram": {"aggression", "farming", "objectives", "survival", "tempo"},
    "arena": {"aggression", "survival", "tempo"},
}


def _served(mode, **levels):
    db = _store(mode, **levels)
    try:
        return player_gpi.compute_gpi(mode=mode, conn=db.conn, window=_WINDOW)
    finally:
        db.close()


@pytest.mark.parametrize("mode", sorted(_NAMED))
@pytest.mark.parametrize("axis", sorted(_RIFT_TIPS))
def test_each_tip_fits_its_map(mode, axis):
    low, high = _served(mode, **{axis: 1}), _served(mode, **{axis: 39})
    assert {a["key"] for a in low["axes"]} > {axis}, "the axis still draws"
    if axis not in _NAMED[mode]:
        assert (low["weakest_axis"], low["tip"]) == (None, None)
        assert high["strongest_axis"] is None
        return
    assert (low["weakest_axis"], high["strongest_axis"]) == (axis, axis)
    tip = low["tip"]
    if mode == "sr":
        assert tip == _RIFT_TIPS[axis]
        return
    assert tip and tip.isascii()
    assert not _RIFT_ONLY.search(tip), tip
    if mode == "arena":
        assert not _LANE_ONLY.search(tip), tip


def test_the_word_lists_catch_the_rift_lines():
    """The two patterns above are not blind: they find the old lines."""
    hit = {k for k, tip in _RIFT_TIPS.items() if _RIFT_ONLY.search(tip)}
    assert hit == {"farming", "vision", "objectives", "survival", "tempo"}
    assert _LANE_ONLY.search(_RIFT_TIPS["tempo"])


def test_arena_names_the_next_axis_in_place_of_farming():
    out = _served("arena", farming=1, objectives=3, tempo=9)
    assert out["weakest_axis"] == "tempo"


@pytest.mark.parametrize(("mode", "axis", "label"), [
    ("aram", "survival", "Survival"),
    ("aram", "objectives", "Objectives"),
    ("sr", "objectives", "Objectives"),
])
def test_the_page_prints_the_mode_line(mock_server, pw_browser, mode, axis, label):
    _tags, tip_axis, text = _paint(mock_server, pw_browser, mode, {axis: 1},
                                   with_text=True)
    assert tip_axis == label
    assert text == _served(mode, **{axis: 1})["tip"]
    assert bool(_RIFT_ONLY.search(text)) == (mode == "sr"), text
