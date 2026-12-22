"""S144-R-179: Arena Twitch opens the attack items he is built on, not a mage item.

Innervating Locket was credited with its 30-charge ability power from the moment it
is bought, which put a mage item first for a marksman.
"""
from __future__ import annotations

import pytest

from agents.daemon_slayer._burst_off_axis import is_off_axis_candidate
from agents.daemon_slayer.data_loader import DataSnapshot
from core import build_order_precompute as bop


@pytest.mark.parametrize("comp", bop.COMP_ARCHETYPES)
def test_twitch_opens_attack_items(comp, monkeypatch):
    items = DataSnapshot.load().items
    monkeypatch.setattr("core.daemon_slayer_client._post_json", None)
    bop._install_static_transport()
    order = bop.compute_cell("Twitch", comp, mode="ARENA")["order"]
    assert not [i for i in order[:3] if is_off_axis_candidate(items[i], "ad")]
