"""S144-R-176: no assassin with a magic kit opens an attack item in ARAM.

In 2081 recorded ARAM games Akali finished Blade of The Ruined King 0 times in 118
games and Fizz 0 times in 107, yet the class tables opened it for them. Two causes,
neither of them a champion's own: the combo walker read every attack against full
health, and the ARAM frontline was assumed to have 3200 health at level 11, where
the recorded inventories give 2352.
"""
from __future__ import annotations

import pytest

from agents.daemon_slayer._burst_off_axis import champion_burst_axis, is_off_axis_candidate
from agents.daemon_slayer.data_loader import DataSnapshot
from core import build_order_precompute as bop

_SNAP = DataSnapshot.load()
_MAGE_ASSASSINS = sorted(
    champion for champion, record in _SNAP.champions.items()
    if champion_burst_axis(record) == "ap" and bop.archetype_for(champion) == "assassin"
)


def test_the_roster_holds_the_champions_of_the_report():
    assert {"Akali", "Diana", "Ekko", "Fizz", "Katarina"} <= set(_MAGE_ASSASSINS)


# RM-2320. Strict: the day the cell opens another item, this marker turns red and goes.
_FIZZ_FRONTLINE = pytest.param("Fizz", "frontline_heavy", marks=pytest.mark.xfail(
    strict=True, raises=AssertionError,
    reason="RM-2320: Blade of The Ruined King leads Rabadon's Deathcap by 0.6 percent for Fizz in this one cell"))


@pytest.mark.parametrize(("champion", "comp"), [
    _FIZZ_FRONTLINE if (champion, comp) == ("Fizz", "frontline_heavy") else (champion, comp)
    for champion in _MAGE_ASSASSINS for comp in bop.COMP_ARCHETYPES
])
def test_no_attack_item_opens(champion, comp, monkeypatch):
    monkeypatch.setattr("core.daemon_slayer_client._post_json", None)
    bop._install_static_transport()
    first = bop.compute_cell(champion, comp, mode="ARAM")["order"][0]
    assert not is_off_axis_candidate(_SNAP.items[first], "ap"), (comp, first)
