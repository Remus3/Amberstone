"""Every engine unique passive has its exclusion group (S144-P-1172).

``item_advisor.is_redundant`` drops a suggested item when the player owns
another member of one of its exclusion groups; the dashboard's live item
grid (``dashboard/_liveclient.py``) and ``item_advisor``'s own build cleaner
both skip a redundant suggestion. The DS engine counts only one item per
``unique_passive_key`` in ``agents/daemon_slayer/_effects_data.ITEM_EFFECTS``,
so a second item under the same key is a wasted slot.

Measured on the 16.24.1 catalog and the DS engine: six keys hold two or more
SR items. Three of them already had a group holding exactly their finished
items (``lifeline_passive``, ``ad_armor_pen_legendary``,
``ap_magic_pen_legendary``, fixed by S144-P-1165 / 1168 / 1167). The other
three had none, so owning one item left every other one suggested:

- ``spellblade``: Trinity Force, Essence Reaver, Lich Bane, Iceborn
  Gauntlet, Dusk and Dawn, Bloodsong (each catalog row tags the passive
  Spellblade);
- ``hydra_cleave``: Stridebreaker, Profane Hydra, Titanic Hydra, Ravenous
  Hydra (Cleave);
- ``immolate``: Sunfire Aegis, Hollow Radiance (Immolate).

No DS SR build order and no SR meta build carries two items under one of the
three keys (measured: spellblade 162 profiles, immolate 20, hydra_cleave 1,
each one item), so no shown answer changes today; the groups stop a second
one being suggested beside an owned one.

Decision (S144-P-1172, adjudicated in the lane, alternatives in the cycle
report): one non-chain group per key holding the key's SR items that are not
a recipe part of another member. The components the engine also keys
(Sheen, Bami's Cinder; Hexdrinker under lifeline) stay out, as Last Whisper
does, so an owned component still upgrades into any finished item. Truth is
the current DS patch catalog plus the DS item-effect registry.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

import item_advisor as ia
from agents.daemon_slayer._effects_data import ITEM_EFFECTS

ROOT = Path(__file__).resolve().parents[1]
_EXCLUSIONS = ROOT / "data" / "item_exclusions.json"

_NEW = {
    "spellblade_unique": ("spellblade", "Spellblade", {
        "Trinity Force", "Essence Reaver", "Lich Bane", "Iceborn Gauntlet",
        "Dusk and Dawn", "Bloodsong"}),
    "hydra_cleave_unique": ("hydra_cleave", "Cleave", {
        "Stridebreaker", "Profane Hydra", "Titanic Hydra", "Ravenous Hydra"}),
    "immolate_unique": ("immolate", "Immolate", {
        "Sunfire Aegis", "Hollow Radiance"}),
}

# Components the engine keys too: each must still upgrade into its children.
_COMPONENTS = {"Sheen": "spellblade", "Bami's Cinder": "immolate"}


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


def _sr() -> dict:
    """SR (map 11) catalog id -> row."""
    return {k: v for k, v in _catalog().items()
            if (v.get("maps") or {}).get("11")}


def _key_members() -> dict:
    """unique_passive_key -> SR item names the engine keys under it."""
    sr = _sr()
    out: dict = {}
    for k, e in ITEM_EFFECTS.items():
        key = getattr(e, "unique_passive_key", None)
        if key and k in sr:
            out.setdefault(key, set()).add(sr[k]["name"])
    return out


def _parts_of(name: str) -> set:
    """SR recipe-part names of every SR catalog row named ``name``."""
    sr = _sr()
    parts: set = set()
    for v in sr.values():
        if v["name"] == name:
            parts |= {sr[p]["name"] for p in v.get("from") or [] if p in sr}
    return parts


def _finished(members: set) -> set:
    """Members that are not a recipe part of another member."""
    used = set()
    for m in members:
        used |= _parts_of(m) & members
    return members - used


def _groups() -> dict:
    raw = json.loads(_EXCLUSIONS.read_text(encoding="utf-8"))
    return {k: v for k, v in raw.items()
            if not k.startswith("_") and isinstance(v, dict)}


def _missing_groups(groups: dict) -> dict:
    """Unique key -> finished SR set, for every key of two or more finished
    items that no non-chain group holds exactly."""
    held = [set(g["items"]) for g in groups.values()
            if not g.get("upgrade_chain")]
    out = {}
    for key, members in _key_members().items():
        fin = _finished(members)
        if len(fin) >= 2 and fin not in held:
            out[key] = sorted(fin)
    return out


@pytest.fixture(autouse=True)
def _fresh_cache():
    ia._EXCLUSIONS_CACHE = None
    yield
    ia._EXCLUSIONS_CACHE = None


def test_key_walk_is_anchored():
    keys = _key_members()
    assert {"spellblade", "hydra_cleave", "immolate", "lifeline",
            "last_whisper", "void_pen"} <= set(keys), sorted(keys)
    multi = [k for k, m in keys.items() if len(_finished(m)) >= 2]
    assert len(multi) >= 6, multi
    # Components are found as components, so the finished sets are not the
    # raw member sets.
    assert "Sheen" in keys["spellblade"]
    assert "Sheen" not in _finished(keys["spellblade"])
    assert "Hexdrinker" not in _finished(keys["lifeline"])


def test_every_engine_unique_key_has_exactly_its_finished_group():
    assert _missing_groups(_groups()) == {}


def test_positive_control_a_dropped_group_is_caught():
    groups = {k: v for k, v in _groups().items() if k not in _NEW}
    missing = _missing_groups(groups)
    assert set(missing) == {key for key, _p, _n in _NEW.values()}, missing
    # A group widened by a component no longer matches its key either.
    widened = dict(_groups())
    widened["spellblade_unique"] = dict(widened["spellblade_unique"])
    widened["spellblade_unique"]["items"] = (
        list(widened["spellblade_unique"]["items"]) + ["Sheen"])
    assert set(_missing_groups(widened)) == {"spellblade"}


@pytest.mark.parametrize("gkey", sorted(_NEW))
def test_new_group_is_the_engine_key_set(gkey):
    key, passive, names = _NEW[gkey]
    group = _groups()[gkey]
    assert set(group["items"]) == names
    assert set(group["items"]) == _finished(_key_members()[key])
    assert group["kind"] == "functional"
    assert not group.get("upgrade_chain", False)
    assert key in group["rule"], group["rule"]
    # The catalog corroborates the engine: each member tags the passive.
    tag = f"<passive>{passive}</passive>"
    by_name = {v["name"]: v for v in _sr().values()}
    for n in names:
        assert tag in by_name[n].get("description", ""), n


@pytest.mark.parametrize("gkey", sorted(_NEW))
def test_every_ordered_pair_is_redundant(gkey):
    _key, _passive, names = _NEW[gkey]
    seen = 0
    for a in sorted(names):
        for b in sorted(names):
            if a == b:
                continue
            redundant, why = ia.is_redundant(a, [b])
            assert redundant, (a, b)
            assert why.startswith(f"{gkey}:"), why
            seen += 1
    assert seen == len(names) * (len(names) - 1)


def test_owned_component_still_upgrades():
    sr = _sr()
    by_name = {v["name"]: v for v in sr.values()}
    checked = 0
    for comp, key in _COMPONENTS.items():
        assert comp in _key_members()[key]
        children = {sr[c]["name"] for c in by_name[comp].get("into") or []
                    if c in sr}
        children &= _finished(_key_members()[key])
        assert len(children) >= 2, (comp, children)
        for child in sorted(children):
            redundant, why = ia.is_redundant(child, [comp])
            assert not redundant, (comp, child, why)
            checked += 1
    assert checked >= 6


def test_engine_sr_builds_keep_their_unique_item():
    """No DS SR build order carries two items under one of the three keys,
    and each held one survives beside the build's other items."""
    path = ROOT / f"data/daemon_slayer/{_patch()}/build_orders_sr.json"
    if not path.exists():
        pytest.skip(f"no build_orders_sr.json for {_patch()}")
    orders = json.loads(path.read_text(encoding="utf-8"))["build_orders"]
    names = {k: v["name"] for k, v in _sr().items()}
    seen = 0
    for gkey, (_key, _passive, members) in _NEW.items():
        for champ, by_profile in orders.items():
            for profile, ids in by_profile.items():
                held = [names[i] for i in ids if names.get(i) in members]
                if not held:
                    continue
                seen += 1
                assert len(held) == 1, (gkey, champ, profile, held)
                others = [names[i] for i in ids
                          if i in names and names[i] != held[0]]
                redundant, why = ia.is_redundant(held[0], others)
                assert not redundant, (champ, profile, why)
    # Anchor: the engine builds these on SR (16.24.1: 183 profiles).
    assert seen >= 100, seen
