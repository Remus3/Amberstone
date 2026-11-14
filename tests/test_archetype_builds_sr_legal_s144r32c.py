"""S144-R-32 (c): one dashboard default-build table, every item SR-legal.

``dashboard/routes_spike_curve.py`` and ``dashboard/routes_ds_sweep.py`` each
carried a hand-synced copy of ``_ARCHETYPE_BUILDS`` (the default 6-item build
per archetype the spike curve and the DS sweep compute on when the caller
gives no items). Seven of its 36 slots were items no map sells (Duskblade of
Draktharr, Gargoyle Stoneplate twice, Evenshroud twice, Goredrinker, Chemtech
Putrifier): the old "verified present in the 16.10.1 DS snapshot" comment
checked presence, not legality, so the default curve for four archetypes was
computed on removed items' stats.

This guard pins: (1) the DS sweep reads the spike curve's table, not a copy;
(2) every id is in the CURRENT DS snapshot's items.json with ``maps["11"]``
true and ``gold.purchasable`` true; (3) each build is six distinct ids; and
(4) the ``max`` clamp the DS sweep docstring states matches the code.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from dashboard import routes_ds_sweep, routes_spike_curve

_REPO = Path(__file__).resolve().parent.parent
_DS_DIR = _REPO / "data" / "daemon_slayer"

_ARCHETYPES = {"carry", "mage", "assassin", "tank", "bruiser", "enchanter"}


def _current_items() -> dict:
    patch = (_DS_DIR / "current.txt").read_text(encoding="utf-8").strip()
    assert patch, "data/daemon_slayer/current.txt is blank"
    path = _DS_DIR / patch / "items.json"
    assert path.is_file(), f"no items.json for the current DS patch {patch}"
    raw = json.loads(path.read_text(encoding="utf-8"))
    data = raw.get("data", raw)
    assert len(data) > 100, "items.json parsed to almost nothing"
    return data


def test_ds_sweep_reads_the_spike_curve_table_not_a_copy() -> None:
    assert routes_ds_sweep._ARCHETYPE_BUILDS is routes_spike_curve._ARCHETYPE_BUILDS
    assert routes_ds_sweep._FALLBACK_ARCHETYPE == routes_spike_curve._FALLBACK_ARCHETYPE


def test_table_covers_the_six_archetypes_with_six_distinct_ids() -> None:
    table = routes_spike_curve._ARCHETYPE_BUILDS
    assert set(table) == _ARCHETYPES
    assert routes_spike_curve._FALLBACK_ARCHETYPE in table
    for arch, build in table.items():
        assert len(build) == 6, arch
        assert len(set(build)) == 6, f"{arch} repeats an item: {build}"


@pytest.mark.parametrize("arch", sorted(_ARCHETYPES))
def test_every_default_item_is_sold_on_summoners_rift(arch: str) -> None:
    items = _current_items()
    bad = []
    for item_id in routes_spike_curve._ARCHETYPE_BUILDS[arch]:
        it = items.get(item_id)
        if it is None:
            bad.append((item_id, "absent"))
            continue
        if not (it.get("maps") or {}).get("11"):
            bad.append((item_id, it.get("name"), "not on map 11"))
        if not (it.get("gold") or {}).get("purchasable"):
            bad.append((item_id, it.get("name"), "not purchasable"))
    assert bad == [], f"{arch} default build holds unsellable items: {bad}"


def test_ds_sweep_docstring_states_the_real_max_clamp() -> None:
    doc = routes_ds_sweep.__doc__ or ""
    lo, hi = routes_ds_sweep._MAX_STEP, routes_ds_sweep._MAX_CEILING
    assert f"Clamped [{lo}, {hi}]." in doc
    assert "[step, 1000]" not in doc
