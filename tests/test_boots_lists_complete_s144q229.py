"""S144-Q-229 (sibling residue of S144-Q-228): the hand-kept boots lists.

(i) ``core/archetype_mismatch._NON_SIGNAL_ITEM_IDS`` is the denylist of
``_first_completed_item_id``: the first owned item NOT in it is read as the
player's archetype signal. It listed 1001 plus seven tier-2 ids, so a first
completed Gluttonous Greaves (3008), Symbiotic Soles (3010), Ghostcrawlers
(3005), any tier-3 upgrade or any 22-prefixed Arena mirror was taken as the
archetype signal and could raise a false mismatch nudge.

(ii) The display-name boots sets ``tools/champion_loadout_validate_meta.py``
``_BOOTS_DISPLAY_NAMES``, ``tests/test_champion_loadouts_meta_conformance.py``
``_BOOTS_DISPLAY_NAMES`` and ``tools/champion_loadout_cleanup_pollution_item213.py``
``_BOOTS_NAMES`` lacked "Gluttonous Greaves" and "Ghostcrawlers". Latent:
``data/champion_loadouts.json`` holds neither name today.

The authority for both is ``core/build_order._BOOTS_IDS`` / ``_BOOTS_NAMES``
(kept complete against the patch catalog by
tests/test_boots_ids_complete_s144q228.py). "Tier-2" is read from the current
patch catalog: a boots id whose recipe is built directly from 1001.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from core import archetype_mismatch as am
from core.build_order import _BOOTS_IDS, _BOOTS_NAMES

_ROOT = Path(__file__).resolve().parent.parent
_DS = _ROOT / "data" / "daemon_slayer"
_BASE_BOOTS = "1001"


def _catalog() -> dict:
    patch = (_DS / "current.txt").read_text(encoding="utf-8").strip()
    raw = json.loads((_DS / patch / "items.json").read_text(encoding="utf-8"))
    return raw.get("data", raw)


def _tier2_names() -> set[str]:
    items = _catalog()
    return {
        _BOOTS_NAMES[iid]
        for iid in _BOOTS_IDS
        if _BASE_BOOTS in (items.get(iid, {}).get("from") or ())
    }


def _norm(name: str) -> str:
    return "".join(c for c in name.lower() if c.isalnum())


# ---- (i) archetype-mismatch denylist ----------------------------------------


def test_every_build_order_boots_id_is_non_signal():
    missing = sorted((_BOOTS_IDS | {_BASE_BOOTS}) - am._NON_SIGNAL_ITEM_IDS)
    assert missing == []


@pytest.mark.parametrize("boots", [
    "3008",    # Gluttonous Greaves
    "3010",    # Symbiotic Soles (rune-granted)
    "3005",    # Ghostcrawlers
    "3172",    # Gunmetal Greaves (tier-3)
    "3013",    # Synchronized Souls (tier-3)
    "223006",  # Berserker's Greaves (Arena)
    "223008",  # Gluttonous Greaves (Arena)
])
def test_a_first_boots_is_not_the_archetype_signal(boots):
    assert am._first_completed_item_id([boots, "3031"]) == "3031"
    assert am._first_completed_item_id([boots]) == ""


def test_the_denylist_still_reads_a_real_item_as_signal():
    # Anchor: an over-broad denylist (every id) must not pass the guard.
    assert "3031" not in am._NON_SIGNAL_ITEM_IDS
    assert am._first_completed_item_id(["3031"]) == "3031"


# ---- (ii) display-name boots sets ---------------------------------------------


def test_the_tier2_walk_finds_the_known_boots():
    # Anchor: an empty or broken catalog walk must not pass the set guards.
    names = _tier2_names()
    for name in ("Berserker's Greaves", "Gluttonous Greaves", "Ghostcrawlers",
                 "Mercury's Treads", "Symbiotic Soles"):
        assert name in names
    assert "Gunmetal Greaves" not in names


def _display_sets() -> dict[str, set[str]]:
    from tests import test_champion_loadouts_meta_conformance as guard
    from tools import champion_loadout_cleanup_pollution_item213 as cleanup
    from tools import champion_loadout_validate_meta as validate

    return {
        "validate_meta._BOOTS_DISPLAY_NAMES": set(validate._BOOTS_DISPLAY_NAMES),
        "meta_conformance._BOOTS_DISPLAY_NAMES": set(guard._BOOTS_DISPLAY_NAMES),
        "cleanup_item213._BOOTS_NAMES": set(cleanup._BOOTS_NAMES),
    }


@pytest.mark.parametrize("label", [
    "validate_meta._BOOTS_DISPLAY_NAMES",
    "meta_conformance._BOOTS_DISPLAY_NAMES",
    "cleanup_item213._BOOTS_NAMES",
])
def test_each_display_set_holds_every_tier2_boots_name(label):
    missing = sorted(_tier2_names() - _display_sets()[label])
    assert missing == []


def test_the_normalized_sets_recognize_gluttonous_greaves():
    # The consumers compare normalized names, not the raw strings.
    from tests import test_champion_loadouts_meta_conformance as guard
    from tools import champion_loadout_cleanup_pollution_item213 as cleanup
    from tools import champion_loadout_validate_meta as validate

    assert _norm("Gluttonous Greaves") in validate._BOOTS_NORM
    assert _norm("Gluttonous Greaves") in guard._BOOTS_NORM
    assert "gluttonous greaves" in cleanup._BOOTS_NORM
