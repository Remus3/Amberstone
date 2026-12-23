"""S144-R-234 (a): the experimental build coach knows every live keystone.

`coaches/experimental_builder.py` holds a hand-written `_KEYSTONES` list and
a `_KEYSTONE_TREE` map. Nothing compared them with the game's runes, so
Deathfire Touch (8992, Sorcery) was missing: a paid Haiku answer naming it
parsed to an empty keystone and the caller threw the answer away. The
system prompt also asked for "one from the allowed list" without listing it.

These tests hold both tables to slot 0 of every tree in the tracked
`data/meta/ddragon_runes.json`, in both directions, and require the prompt
to carry every name. The same-cause sibling is the keystone -> archetype
reverse map in `tools/champion_loadout_align.py`, where a missing keystone
silently fell back to "carry".

Part (b) (the 27.1 keystones) is DATED: do not add a keystone here before
the tracked rune file has it (the RM-1379 writer test would fail too).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import coaches.experimental_builder as eb
from tools import champion_loadout_align as align

_RUNES = Path(__file__).resolve().parent.parent / "data" / "meta" / "ddragon_runes.json"


def _slot0() -> dict[str, str]:
    """Every slot-0 (keystone) rune name in the tracked file -> its tree."""
    trees = json.loads(_RUNES.read_text(encoding="utf-8"))
    return {
        rune["name"]: tree["name"]
        for tree in trees
        for rune in tree["slots"][0]["runes"]
    }


def test_rune_file_has_keystones():
    """An empty read would make every other check here vacuous."""
    assert len(_slot0()) > 0


def test_every_live_keystone_is_in_the_builder_with_its_tree():
    live = _slot0()
    missing = sorted(set(live) - set(eb._KEYSTONES))
    assert missing == []
    wrong = {k: (eb._KEYSTONE_TREE.get(k), t) for k, t in live.items()
             if eb._KEYSTONE_TREE.get(k) != t}
    assert wrong == {}


def test_every_builder_keystone_is_a_live_slot0_rune():
    live = _slot0()
    assert sorted(set(eb._KEYSTONES) - set(live)) == []
    assert set(eb._KEYSTONE_TREE) == set(eb._KEYSTONES)


def test_deathfire_touch_answer_parses():
    raw = ("Label: Burn Test\nRationale: r\nKeystone: Deathfire Touch\n"
           "Primary: Precision\nSecondary: Inspiration\n"
           "Summoners: Flash, Snowball\nItems: A, B")
    runes = eb._parse_haiku(raw)["runes"]
    assert runes["keystone"] == "Deathfire Touch"
    assert runes["primary"] == "Sorcery"
    assert runes["secondary"] == "Inspiration"


@pytest.mark.parametrize("name", sorted(_slot0()))
def test_every_live_keystone_answer_parses(name):
    assert eb._parse_haiku(f"Keystone: {name}\nItems: A")["runes"]["keystone"] == name


def test_system_prompt_lists_every_keystone():
    missing = [k for k in eb._KEYSTONES if k not in eb._SYSTEM_PROMPT]
    assert missing == []


def test_loadout_align_maps_every_live_keystone():
    """Same-cause sibling: a keystone absent from the reverse map read as
    "carry" whatever it is."""
    live = _slot0()
    missing = sorted(k for k in live if k not in align._KEYSTONE_TO_ARCH)
    assert missing == []
    assert align._KEYSTONE_TO_ARCH["Deathfire Touch"] == "mage"
