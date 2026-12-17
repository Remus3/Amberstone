"""The armor-pen exclusion group holds every Last Whisper item (S144-P-1168).

``item_advisor.is_redundant`` drops a suggested item when the player owns
another member of one of its exclusion groups; the dashboard's live item
grid (``dashboard/_liveclient.py``) and ``item_advisor``'s own build cleaner
both skip a redundant suggestion. Measured on the 16.24.1 catalog and the DS
engine: three SR items build from Last Whisper (3035) and carry percent armor
penetration - Lord Dominik's Regards (35%), Mortal Reminder (30%) and
Serylda's Grudge (35%) - and the DS engine counts only one of them (all three
register ``unique_passive_key="last_whisper"`` in
``_effects_data.ITEM_EFFECTS``, the ENGINE 1.207.0 double percent-pen
mutex). "ad_armor_pen_legendary" named only Lord Dominik's Regards and
Mortal Reminder under a rule saying "Both upgrade from Last Whisper", so
owning either still left Serylda's Grudge suggested as a second percent-pen
item, and the reverse.

Decision (S144-P-1168, adjudicated in the lane, alternatives in the cycle
report): the group holds exactly the SR items the engine dedups under
``last_whisper``; Last Whisper itself stays out (the engine keys the
completed items only, so the component still upgrades). Truth is the current
DS patch catalog plus the DS item-effect registry.
"""
from __future__ import annotations

import itertools
import json
from pathlib import Path

import pytest

import item_advisor as ia
from agents.daemon_slayer._effects_data import ITEM_EFFECTS

ROOT = Path(__file__).resolve().parents[1]
_EXCLUSIONS = ROOT / "data" / "item_exclusions.json"
_GROUP = "ad_armor_pen_legendary"
_KEY = "last_whisper"

_LDR = "Lord Dominik's Regards"
_MORTAL = "Mortal Reminder"
_SERYLDA = "Serylda's Grudge"
_LAST_WHISPER = "Last Whisper"


def _patch() -> str:
    return (ROOT / "data/daemon_slayer/current.txt").read_text(
        encoding="utf-8").strip()


def _catalog() -> dict:
    path = ROOT / f"data/daemon_slayer/{_patch()}/items.json"
    if not path.exists():
        pytest.skip(f"no items.json for {_patch()}")
    data = json.loads(path.read_text(encoding="utf-8"))
    return {k: v for k, v in data.get("data", data).items()
            if isinstance(v, dict)}


def _sr_ids() -> dict:
    """SR (map 11) catalog id -> name."""
    return {k: v["name"] for k, v in _catalog().items()
            if (v.get("maps") or {}).get("11")}


def _last_whisper_names() -> set:
    ids = _sr_ids()
    found = {ids[k] for k, e in ITEM_EFFECTS.items()
             if k in ids and getattr(e, "unique_passive_key", None) == _KEY}
    # Anchor: an empty walk would make every check below vacuous.
    assert {_LDR, _MORTAL} <= found, sorted(found)
    return found


def _groups() -> dict:
    raw = json.loads(_EXCLUSIONS.read_text(encoding="utf-8"))
    return {k: v for k, v in raw.items()
            if not k.startswith("_") and isinstance(v, dict)}


@pytest.fixture(autouse=True)
def _fresh_cache():
    ia._EXCLUSIONS_CACHE = None
    yield
    ia._EXCLUSIONS_CACHE = None


def test_group_is_exactly_the_engines_last_whisper_set():
    assert set(_groups()[_GROUP]["items"]) == _last_whisper_names()


def test_every_member_builds_from_last_whisper_and_none_from_another():
    cat = {v["name"]: v for v in _catalog().values()
           if (v.get("maps") or {}).get("11")}
    names = _sr_ids()
    members = _last_whisper_names()
    assert not _groups()[_GROUP].get("upgrade_chain", False)
    for name in members:
        parts = {names.get(p) for p in cat[name].get("from") or []}
        assert _LAST_WHISPER in parts, (name, parts)
        assert not (parts & members), (name, parts)


def test_last_whisper_component_stays_out():
    # The engine keys the completed items only, so the component's upgrade
    # into any of them must stay recommendable.
    assert _LAST_WHISPER not in _last_whisper_names()
    assert _LAST_WHISPER not in _groups()[_GROUP]["items"]
    for name in _last_whisper_names():
        assert ia.is_redundant(name, [_LAST_WHISPER]) == (False, "")


def test_rule_names_every_member_and_the_engine_key():
    group = _groups()[_GROUP]
    rule = group["rule"]
    for name in group["items"]:
        assert name in rule, name
    assert "Both" not in rule
    assert _KEY in rule


@pytest.mark.parametrize(
    ("owned", "cand"), list(itertools.permutations([_LDR, _MORTAL, _SERYLDA], 2)))
def test_second_last_whisper_item_is_redundant(owned, cand):
    redundant, why = ia.is_redundant(cand, [owned])
    assert redundant, why
    assert why.startswith(f"{_GROUP}:"), why


def test_engine_sr_builds_keep_their_last_whisper_item():
    """No DS SR build order carries two Last Whisper items, and each one that
    carries one keeps it beside its other five items (the 16.24.1
    measurement: 142 builds, every one Lord Dominik's Regards)."""
    path = ROOT / f"data/daemon_slayer/{_patch()}/build_orders_sr.json"
    if not path.exists():
        pytest.skip(f"no build_orders_sr.json for {_patch()}")
    orders = json.loads(path.read_text(encoding="utf-8"))["build_orders"]
    names = _sr_ids()
    members = _last_whisper_names()
    seen = 0
    for champ, by_profile in orders.items():
        for profile, ids in by_profile.items():
            held = [names[i] for i in ids if names.get(i) in members]
            if not held:
                continue
            seen += 1
            assert len(held) == 1, (champ, profile, held)
            others = [names[i] for i in ids
                      if i in names and names[i] != held[0]]
            redundant, why = ia.is_redundant(held[0], others)
            assert not redundant, (champ, profile, why)
    # Anchor: the engine does build a Last Whisper item on SR.
    assert seen > 0
