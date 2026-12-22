"""The magic-pen exclusion group holds only the percent-pen pair (S144-P-1167).

``item_advisor.is_redundant`` drops a suggested item when the player owns
another member of one of its exclusion groups; the dashboard's live item
grid (``dashboard/_liveclient.py``) and ``item_advisor``'s own build cleaner
both skip a redundant suggestion. Measured on the 16.24.1 catalog and the DS
engine: "ap_magic_pen_legendary" held Void Staff, Cryptbloom and Shadowflame
under a rule saying all three give magic pen with diminishing returns. Void
Staff (40%) and Cryptbloom (30%) carry PERCENT magic penetration, and the DS
engine counts only one of them (both register
``unique_passive_key="void_pen"`` in ``_effects_data.ITEM_EFFECTS``).
Shadowflame carries FLAT magic penetration (15), which
``effects.effective_target_mr`` subtracts AFTER the percent layer, so it
stacks with either and nothing about it diminishes. Every one of the 52 DS
SR build orders that carried Shadowflame also carried Void Staff or
Cryptbloom, so owning the percent-pen item hid the engine's own next
Shadowflame buy, and the reverse.

Decision (S144-P-1167, adjudicated in the lane, alternatives in the cycle
report): the group holds exactly the SR items the engine dedups under
``void_pen``; Shadowflame leaves it, and so does every other flat-pen item
(Stormsurge was never in it). Truth is the current DS patch catalog plus the
DS item-effect registry.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

import item_advisor as ia
from agents.daemon_slayer._effects_data import ITEM_EFFECTS

ROOT = Path(__file__).resolve().parents[1]
_EXCLUSIONS = ROOT / "data" / "item_exclusions.json"
_GROUP = "ap_magic_pen_legendary"

_VOID = "Void Staff"
_CRYPT = "Cryptbloom"
_SHADOWFLAME = "Shadowflame"
_STORMSURGE = "Stormsurge"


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


def _sr_effects() -> dict:
    """SR item name -> its DS ItemEffect, for SR catalog ids the engine models."""
    ids = _sr_ids()
    return {ids[k]: e for k, e in ITEM_EFFECTS.items() if k in ids}


def _void_pen_names() -> set:
    found = {n for n, e in _sr_effects().items()
             if getattr(e, "unique_passive_key", None) == "void_pen"}
    # Anchor: an empty walk would make every check below vacuous.
    assert {_VOID, _CRYPT} <= found, sorted(found)
    return found


def _flat_only_names() -> set:
    """SR items with flat magic pen and no percent magic pen."""
    found = {n for n, e in _sr_effects().items()
             if getattr(e, "magic_pen_flat", 0.0) > 0
             and not getattr(e, "magic_pen_pct", 0.0)}
    assert {_SHADOWFLAME, _STORMSURGE} <= found, sorted(found)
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


def test_group_is_exactly_the_engines_void_pen_set():
    assert set(_groups()[_GROUP]["items"]) == _void_pen_names()


def test_group_is_not_an_upgrade_chain():
    # Neither builds from the other (both from Blighting Jewel), so an owned
    # one never upgrades into the other.
    assert not _groups()[_GROUP].get("upgrade_chain", False)
    cat = {v["name"]: v for v in _catalog().values()
           if (v.get("maps") or {}).get("11")}
    names = _sr_ids()
    for a in _void_pen_names():
        parts = {names.get(p) for p in cat[a].get("from") or []}
        assert not (parts & _void_pen_names()), (a, parts)


def test_no_group_mixes_flat_and_percent_magic_pen():
    pct = _void_pen_names()
    flat = _flat_only_names()
    for key, group in _groups().items():
        members = set(group.get("items", []))
        assert not (members & pct and members & flat), (key, sorted(members))


def test_rule_names_every_member_and_the_engine_key():
    group = _groups()[_GROUP]
    rule = group["rule"]
    for name in group["items"]:
        assert name in rule, name
    assert "All three" not in rule
    assert "diminishing" not in rule
    assert "void_pen" in rule


@pytest.mark.parametrize("owned", [_VOID, _CRYPT])
@pytest.mark.parametrize("cand", [_SHADOWFLAME, _STORMSURGE])
def test_flat_pen_is_not_redundant_next_to_percent_pen(owned, cand):
    assert ia.is_redundant(cand, [owned]) == (False, "")
    assert ia.is_redundant(owned, [cand]) == (False, "")


@pytest.mark.parametrize(("owned", "cand"), [(_VOID, _CRYPT), (_CRYPT, _VOID)])
def test_second_percent_pen_item_stays_redundant(owned, cand):
    redundant, why = ia.is_redundant(cand, [owned])
    assert redundant, why
    assert why.startswith(f"{_GROUP}:"), why


def test_engine_sr_builds_keep_their_shadowflame():
    """Every DS SR build order holding Shadowflame keeps it beside its other
    five items. 144 of the 156 also hold Void Staff or Cryptbloom; four burn
    mages do not since S144-R-192 (53 magic resist, not 60)."""
    path = ROOT / f"data/daemon_slayer/{_patch()}/build_orders_sr.json"
    if not path.exists():
        pytest.skip(f"no build_orders_sr.json for {_patch()}")
    orders = json.loads(path.read_text(encoding="utf-8"))["build_orders"]
    names = _sr_ids()
    sf_id = next(k for k, n in names.items() if n == _SHADOWFLAME)
    pct_ids = {k for k, n in names.items() if n in _void_pen_names()}
    beside_pct = 0
    for champ, by_profile in orders.items():
        for profile, ids in by_profile.items():
            if sf_id not in ids:
                continue
            beside_pct += bool(set(ids) & pct_ids)
            others = [names[i] for i in ids if i != sf_id and i in names]
            redundant, why = ia.is_redundant(_SHADOWFLAME, others)
            assert not redundant, (champ, profile, why)
    # Anchor: the engine does build Shadowflame beside a percent pen item on SR.
    assert beside_pct > 0
