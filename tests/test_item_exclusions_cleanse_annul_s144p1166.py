"""The Quicksilver group holds only Quicksilver items; Annul gets its own groups (S144-P-1166).

``item_advisor.is_redundant`` drops a suggested item when the player owns
another member of one of its exclusion groups; an ``upgrade_chain`` group
spares a candidate that sits later in the chain than the owned item, and a
recipe part counts only when the hand ITEMS / COMPONENTS tables name it.
Measured on the 16.24.1 catalog: "qss_active" held Quicksilver Sash, Mercurial
Scimitar and Banshee's Veil under a rule calling all three cleanse actives.
Banshee's Veil carries Annul (a Spell Shield that blocks the next enemy
Ability), not Quicksilver (remove all crowd control debuffs), so owning a
Quicksilver Sash or a Mercurial Scimitar made Banshee's Veil read redundant,
and the reverse, while Edge of Night - the other finished Annul item - was
never excluded against Banshee's Veil. The DS engine draws the same line:
``agents/daemon_slayer/_item_spell_shield_overrides`` registers the Annul set
and names the Quicksilver items as a separate, excluded class.

Decision (S144-P-1166, adjudicated in the lane, alternatives in the cycle
report): "qss_active" holds exactly the SR Quicksilver items, as an upgrade
chain (Quicksilver Sash builds into Mercurial Scimitar); a new non-chain
"annul_spell_shield" holds the finished SR Annul items; a new chain
"annul_upgrade" orders Verdant Barrier before Banshee's Veil (its catalog
recipe); a new non-chain "annul_verdant_vs_edge" holds Verdant Barrier
against Edge of Night, which does not build from it. Mikael's Blessing stays
out: its Purify targets an ally champion, so it does not duplicate a
self-cleanse. Truth is the current DS patch catalog.
"""
from __future__ import annotations

import itertools
import json
import re
from pathlib import Path

import pytest

import item_advisor as ia

ROOT = Path(__file__).resolve().parents[1]
_EXCLUSIONS = ROOT / "data" / "item_exclusions.json"
_QUICKSILVER = re.compile(r"\bQuicksilver\b")
_ANNUL = re.compile(r"\bAnnul\b")

_QSS = "Quicksilver Sash"
_MERC = "Mercurial Scimitar"
_BANSHEE = "Banshee's Veil"
_EDGE = "Edge of Night"
_VERDANT = "Verdant Barrier"
_MIKAEL = "Mikael's Blessing"


def _catalog() -> dict:
    patch = (ROOT / "data/daemon_slayer/current.txt").read_text(
        encoding="utf-8").strip()
    path = ROOT / f"data/daemon_slayer/{patch}/items.json"
    if not path.exists():
        pytest.skip(f"no items.json for {patch}")
    data = json.loads(path.read_text(encoding="utf-8"))
    return {k: v for k, v in data.get("data", data).items()
            if isinstance(v, dict)}


def _sr_with(pattern: re.Pattern) -> dict:
    """SR (map 11) items whose description matches, name -> catalog row."""
    return {it["name"]: it for it in _catalog().values()
            if (it.get("maps") or {}).get("11")
            and pattern.search(it.get("description") or "")}


def _sr_quicksilver() -> set:
    found = set(_sr_with(_QUICKSILVER))
    # Anchor: an empty walk would make every check below vacuous.
    assert {_QSS, _MERC} <= found, found
    return found


def _sr_annul() -> dict:
    found = _sr_with(_ANNUL)
    assert {_BANSHEE, _EDGE, _VERDANT} <= set(found), sorted(found)
    return found


def _sr_annul_finished() -> set:
    return {name for name, it in _sr_annul().items() if not it.get("into")}


def _groups() -> dict:
    return json.loads(_EXCLUSIONS.read_text(encoding="utf-8"))


@pytest.fixture
def fresh_exclusions(monkeypatch):
    monkeypatch.setattr(ia, "_EXCLUSIONS_CACHE", None)


def test_annul_and_quicksilver_are_disjoint_in_the_catalog():
    # The premise of the split: no SR item carries both passives, and
    # Banshee's Veil is an Annul item, not a Quicksilver one.
    assert not _sr_quicksilver() & set(_sr_annul())
    assert _BANSHEE in _sr_annul()
    assert _BANSHEE not in _sr_quicksilver()


def test_qss_active_is_exactly_the_sr_quicksilver_items_as_a_chain():
    group = _groups()["qss_active"]
    assert group.get("upgrade_chain") is True
    assert set(group["items"]) == _sr_quicksilver()
    assert group["items"] == [_QSS, _MERC]
    merc_from = {_catalog()[i]["name"]
                 for i in next(it for it in _catalog().values()
                               if it.get("name") == _MERC
                               and (it.get("maps") or {}).get("11"))["from"]}
    assert _QSS in merc_from


def test_qss_active_rule_names_no_annul_item():
    rule = _groups()["qss_active"]["rule"]
    for name in _sr_annul():
        assert name not in rule, name
    assert "Quicksilver" in rule


def test_annul_spell_shield_is_every_finished_sr_annul_item():
    group = _groups()["annul_spell_shield"]
    assert not group.get("upgrade_chain")
    assert set(group["items"]) == _sr_annul_finished()
    assert _VERDANT not in group["items"]


def test_annul_upgrade_chain_follows_the_catalog_recipe():
    group = _groups()["annul_upgrade"]
    assert group.get("upgrade_chain") is True
    assert group["items"] == [_VERDANT, _BANSHEE]
    assert _VERDANT in {_catalog()[i]["name"]
                        for i in _sr_annul()[_BANSHEE]["from"]}


def test_annul_verdant_vs_edge_holds_the_non_recipe_pair():
    group = _groups()["annul_verdant_vs_edge"]
    assert not group.get("upgrade_chain")
    assert set(group["items"]) == {_VERDANT, _EDGE}
    assert _VERDANT not in {_catalog()[i]["name"]
                            for i in _sr_annul()[_EDGE].get("from") or []}


def test_every_group_member_is_where_its_passive_says(fresh_exclusions):
    # No non-Annul item may sit in an annul_* group, and only Quicksilver
    # items in qss_active.
    groups = _groups()
    annul = set(_sr_annul())
    for key, group in groups.items():
        if key.startswith("annul_"):
            assert set(group["items"]) <= annul, key
    assert set(groups["qss_active"]["items"]) <= _sr_quicksilver()


def test_mikaels_blessing_stays_out_of_every_cleanse_group():
    groups = _groups()
    for key in ("qss_active", "annul_spell_shield", "annul_upgrade",
                "annul_verdant_vs_edge"):
        assert _MIKAEL not in groups[key]["items"], key


@pytest.mark.parametrize(("owned", "cand"), [
    (_QSS, _BANSHEE),
    (_MERC, _BANSHEE),
    (_BANSHEE, _QSS),
    (_BANSHEE, _MERC),
    (_QSS, _MIKAEL),
    (_MERC, _EDGE),
    (_QSS, _MERC),
    (_VERDANT, _BANSHEE),
])
def test_not_redundant(fresh_exclusions, owned, cand):
    assert ia.is_redundant(cand, [owned]) == (False, "")


@pytest.mark.parametrize(("owned", "cand"), [
    (_MERC, _QSS),
    (_BANSHEE, _EDGE),
    (_EDGE, _BANSHEE),
    (_BANSHEE, _VERDANT),
    (_EDGE, _VERDANT),
    (_VERDANT, _EDGE),
])
def test_redundant(fresh_exclusions, owned, cand):
    assert ia.is_redundant(cand, [owned])[0] is True


def test_only_the_recipe_upgrades_survive_inside_each_passive(
        fresh_exclusions):
    for members, upgrades in (
            (_sr_quicksilver(), [(_QSS, _MERC)]),
            (set(_sr_annul()), [(_VERDANT, _BANSHEE)])):
        allowed = sorted(
            (owned, cand) for owned, cand in itertools.permutations(
                sorted(members), 2)
            if not ia.is_redundant(cand, [owned])[0])
        assert allowed == upgrades, allowed
