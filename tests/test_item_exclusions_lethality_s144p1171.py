"""No exclusion group pairs two SR lethality items the engine does not dedup (S144-P-1171).

``item_advisor.is_redundant`` drops a suggested item when the player owns
another member of one of its exclusion groups; the dashboard's live item
grid (``dashboard/_liveclient.py``) and ``item_advisor``'s own build cleaner
both skip a redundant suggestion. "lethality_collector" held The Collector,
Edge of Night, Youmuu's Ghostblade and Opportunity under a rule calling
their "lethality + base AD overlap" partly redundant, because The Collector
and Edge of Night "both build from Serrated Dirk".

Measured on the 16.24.1 catalog and the DS engine: lethality is a flat stat
and stacks; none of the four registers a ``unique_passive_key`` in
``_effects_data.ITEM_EFFECTS``, so the engine counts every one; none builds
from another; and Serrated Dirk is in the recipe of all four and of Hubris,
Serpent's Fang, Umbral Glaive and more, so a shared component is no
exclusion ground. The real SR meta pairs them
(``data/meta_build/sr_champion_builds.json`` gave Zed and Talon full builds
with Youmuu's Ghostblade and Edge of Night), so the group would hide a
real second lethality buy from any candidate source that carries one.

Decision (S144-P-1171, adjudicated in the lane, alternatives in the cycle
report): the group goes. The guard below fails on any group that holds two
SR lethality items unless they share an engine ``unique_passive_key`` or one
is in the other's catalog recipe tree. Truth is the current DS patch catalog
plus the DS item-effect registry.
"""
from __future__ import annotations

import itertools
import json
import re
from pathlib import Path

import pytest

import item_advisor as ia
from agents.daemon_slayer._effects_data import ITEM_EFFECTS

ROOT = Path(__file__).resolve().parents[1]
_EXCLUSIONS = ROOT / "data" / "item_exclusions.json"
_DROPPED = "lethality_collector"

_COLLECTOR = "The Collector"
_EDGE = "Edge of Night"
_YOUMUU = "Youmuu's Ghostblade"
_OPPORTUNITY = "Opportunity"
_FOUR = (_COLLECTOR, _EDGE, _YOUMUU, _OPPORTUNITY)

_STATS = re.compile(r"<stats>(.*?)</stats>", re.S)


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


def _lethality_ids() -> dict:
    """SR item name -> catalog ids, for every item whose stat block grants
    Lethality."""
    out: dict = {}
    for k, v in _sr().items():
        m = _STATS.search(v.get("description", ""))
        if m and "Lethality" in m.group(1):
            out.setdefault(v["name"], set()).add(k)
    # Anchor: an empty or tiny walk would make every check below vacuous.
    assert set(_FOUR) | {"Serrated Dirk", "Hubris"} <= set(out), sorted(out)
    assert len(out) >= 10, sorted(out)
    return out


def _recipe_ids(item_id: str, cat: dict) -> set:
    """Every catalog id in ``item_id``'s recipe tree (not itself)."""
    seen: set = set()
    stack = list(cat.get(item_id, {}).get("from", []))
    while stack:
        k = stack.pop()
        if k in seen:
            continue
        seen.add(k)
        stack.extend(cat.get(k, {}).get("from", []))
    return seen


def _keys(ids: set) -> set:
    return {getattr(ITEM_EFFECTS.get(k), "unique_passive_key", None) or None
            for k in ids} - {None}


def _groups() -> dict:
    raw = json.loads(_EXCLUSIONS.read_text(encoding="utf-8"))
    return {k: v for k, v in raw.items()
            if not k.startswith("_") and isinstance(v, dict)}


@pytest.fixture(autouse=True)
def _fresh_cache():
    ia._EXCLUSIONS_CACHE = None
    yield
    ia._EXCLUSIONS_CACHE = None


def test_dropped_group_is_absent():
    assert _DROPPED not in _groups()


def _offending_pairs(groups: dict) -> list:
    """(group, a, b) for every pair of SR lethality items a group holds that
    share no engine unique_passive_key and where neither builds from the
    other."""
    cat = _catalog()
    leth = _lethality_ids()
    out = []
    for key, group in groups.items():
        held = [n for n in group.get("items", []) if n in leth]
        for a, b in itertools.combinations(held, 2):
            ids_a, ids_b = leth[a], leth[b]
            if _keys(ids_a) & _keys(ids_b):
                continue
            tree_a = set().union(*(_recipe_ids(k, cat) for k in ids_a))
            tree_b = set().union(*(_recipe_ids(k, cat) for k in ids_b))
            if ids_a & tree_b or ids_b & tree_a:
                continue
            out.append((key, a, b))
    return out


def test_no_group_pairs_two_undeduped_lethality_items():
    assert _offending_pairs(_groups()) == []


def test_guard_flags_the_dropped_group_shape():
    """Positive control: the dropped group, put back, trips the guard on all
    six pairs, while a recipe pair (Serrated Dirk under Youmuu's) does not."""
    groups = dict(_groups())
    groups[_DROPPED] = {"kind": "functional", "items": list(_FOUR)}
    groups["_control_recipe"] = {"kind": "functional",
                                 "items": ["Serrated Dirk", _YOUMUU]}
    found = _offending_pairs(groups)
    assert {(a, b) for k, a, b in found if k == _DROPPED} == set(
        itertools.combinations(_FOUR, 2))
    assert [f for f in found if f[0] != _DROPPED] == []


def test_the_four_share_no_engine_key_and_no_recipe():
    """The measurement behind the drop, so a future engine dedup or recipe
    change re-opens it instead of passing silently."""
    cat = _catalog()
    leth = _lethality_ids()
    for name in _FOUR:
        assert not _keys(leth[name]), (name, _keys(leth[name]))
    for a, b in itertools.permutations(_FOUR, 2):
        tree_b = set().union(*(_recipe_ids(k, cat) for k in leth[b]))
        assert not (leth[a] & tree_b), (a, b)


def test_serrated_dirk_is_no_exclusion_ground():
    """Serrated Dirk is in the recipe of all four and of other lethality
    items, so a shared component cannot single out these four."""
    cat = _catalog()
    leth = _lethality_ids()
    dirk = leth["Serrated Dirk"]
    builders = {n for n, ids in leth.items()
                if n != "Serrated Dirk"
                and dirk & set().union(*(_recipe_ids(k, cat) for k in ids))}
    assert set(_FOUR) <= builders, sorted(builders)
    assert builders - set(_FOUR), sorted(builders)


@pytest.mark.parametrize(("owned", "cand"), list(itertools.permutations(_FOUR, 2)))
def test_second_lethality_item_is_not_redundant(owned, cand):
    redundant, why = ia.is_redundant(cand, [owned])
    assert not redundant, why


def test_edge_of_night_keeps_its_annul_exclusion():
    """Edge of Night stays excluded against Banshee's Veil through the Annul
    group (S144-P-1166); the drop touches lethality pairs only."""
    redundant, why = ia.is_redundant(_EDGE, ["Banshee's Veil"])
    assert redundant, why
    assert why.startswith("annul_spell_shield:"), why
