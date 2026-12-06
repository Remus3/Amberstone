"""RM-2065: rune 8230 is "Stormraider's Surge" in DDragon, not "Phase Rush".

Verified by rune id (8230) against every data/meta_build/ddragon/<patch>/
runesReforged.json from 16.18.1 through 16.23.1: the id carries the new name,
and no rune is named "Phase Rush". The legacy name stays accepted as an INPUT
alias (stored or model-written pages) and is normalised to the new name.
"""

from __future__ import annotations

import json
from pathlib import Path

import coaches.experimental_builder as eb
from tools import champion_loadout_align as align

_ROOT = Path(__file__).resolve().parent.parent
_NEW = "Stormraider's Surge"
_OLD = "Phase Rush"


def test_keystone_list_uses_the_ddragon_name():
    assert _NEW in eb._KEYSTONES
    assert _OLD not in eb._KEYSTONES
    assert eb._KEYSTONE_TREE[_NEW] == "Sorcery"
    assert _OLD not in eb._KEYSTONE_TREE


def test_parse_accepts_new_name():
    out = eb._parse_haiku(f"Keystone: {_NEW}\nItems: A")
    assert out["runes"]["keystone"] == _NEW
    assert out["runes"]["primary"] == "Sorcery"


def test_parse_normalises_legacy_name():
    out = eb._parse_haiku(f"Keystone: {_OLD}\nItems: A")
    assert out["runes"]["keystone"] == _NEW
    assert out["runes"]["primary"] == "Sorcery"


def test_loadouts_carry_no_legacy_keystone_name():
    data = json.loads((_ROOT / "data" / "champion_loadouts.json").read_text(encoding="utf-8"))
    hits: list[str] = []

    def walk(o, path):
        if isinstance(o, dict):
            for k, v in o.items():
                if k == "keystone" and v == _OLD:
                    hits.append(path)
                walk(v, f"{path}/{k}")
        elif isinstance(o, list):
            for i, v in enumerate(o):
                walk(v, f"{path}[{i}]")

    walk(data, "")
    assert hits == []


def test_loadout_align_maps_the_new_name():
    assert align._KEYSTONE_TO_ARCH[_NEW] == "mage"
