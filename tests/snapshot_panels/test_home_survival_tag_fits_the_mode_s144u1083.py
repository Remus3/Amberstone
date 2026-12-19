"""S144-U-1083: the Home card's red Survival tag fits the map it was played on.

The Home player-snapshot card names the window's weakest axis in red. For
Survival it said "Gank Prone" in every mode. A gank is a jungler's surprise
visit to a lane. ARAM and Arena have no jungler, so nobody was ganked there:
all the axis knows is that the player died more per minute than usual.

THE FIX (dashboard/routes_player_snapshot.py _MODE_TAG_WORDS): in ARAM and
Arena the weak Survival tag reads "Dies Often". Every Rift word, and every
other word in ARAM and Arena, stays as it was.

Every payload here is graded by the real scorer over an in-memory store.
"""
import re

import pytest

from dashboard import routes_player_snapshot as rps
from tests.snapshot_panels.test_home_snapshot_tags_true_of_the_median_s144u1081 import (
    _paint,
    _payloads,
)

# The words as they shipped: (strong, weak) per axis.
_RIFT_WORDS = {
    "aggression": ("Aggressive", "Passive"),
    "farming": ("Strong Farmer", "Weak Farm"),
    "vision": ("Vision Control", "Visionless"),
    "objectives": ("Objective Focused", "Objective Shy"),
    "survival": ("Survivor", "Gank Prone"),
    "tempo": ("Snowballer", "Slow Starter"),
}
# The axes each mode may name (S144-U-1081 / -1082).
_NAMED = {
    "sr": set(_RIFT_WORDS),
    "aram": {"aggression", "farming", "objectives", "survival", "tempo"},
    "arena": {"aggression", "survival", "tempo"},
}
_JUNGLER = re.compile(r"\b(gank\w*|jungle\w*|invade\w*)\b", re.I)


def _skill_tags(mode, **levels):
    model, _radar = _payloads(mode, **levels)
    return [(t["tone"], t["label"]) for t in model["tags"]
            if t["tone"] != "neutral"]


@pytest.mark.parametrize("mode", sorted(_NAMED))
@pytest.mark.parametrize("axis", sorted(_RIFT_WORDS))
def test_each_tag_fits_its_map(mode, axis):
    low, high = _skill_tags(mode, **{axis: 1}), _skill_tags(mode, **{axis: 39})
    if axis not in _NAMED[mode]:
        assert (low, high) == ([], [])
        return
    strong, weak = _RIFT_WORDS[axis]
    if axis == "survival" and mode != "sr":
        weak = "Dies Often"
    assert (low, high) == ([("weak", weak)], [("strong", strong)])
    if mode != "sr":
        assert not _JUNGLER.search(strong + " " + weak)


def test_a_mode_only_rewords_axes_the_card_knows():
    """A typo in the per-mode table would silently fall back to the Rift word."""
    assert set(rps._MODE_TAG_WORDS) == {"aram", "arena"}
    for mode, words in rps._MODE_TAG_WORDS.items():
        assert set(words) <= _NAMED[mode], (mode, words)


@pytest.mark.parametrize(("mode", "label"), [
    ("sr", "Gank Prone"),
    ("aram", "Dies Often"),
    ("arena", "Dies Often"),
])
def test_the_page_prints_the_mode_word(mock_server, pw_browser, mode, label):
    tags, tip = _paint(mock_server, pw_browser, mode, {"survival": 1})
    assert tags == [["weak", label]]
    assert tip == "Survival"
