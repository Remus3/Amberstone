"""S144-T-3375: a living player under 1 HP reads as HP 1, never as dead.

``liveclient_summary`` floored ``currentHealth``, so 0.4 became 0, and HP 0 is
a dead player to the consumers (``core.laning_cv_overrides.cv_override`` drops
every chip). Only a real 0 is a death; a fraction below 0 is unread, like any
other negative.
"""
from __future__ import annotations

import time
from unittest import mock

import pytest

from core.laning_cv_overrides import cv_override
from core.liveclient_cache import Snapshot
from dashboard import _deterministic_coaching as dc
from dashboard import _liveclient


def _summary(hp: object, gold: object = 1200) -> dict:
    frame = {
        "activePlayer": {
            "summonerName": "Me", "level": 9, "currentGold": gold,
            "championStats": {"currentHealth": hp, "maxHealth": 1000}},
        "allPlayers": [{"summonerName": "Me", "championName": "Jinx",
                        "team": "ORDER", "items": [], "scores": {}}],
        "gameData": {"gameTime": 600.0, "gameMode": "CLASSIC"},
    }
    snap = Snapshot(data=frame, ts=time.time())
    with mock.patch("core.liveclient_cache.get", return_value=snap):
        return _liveclient.liveclient_summary()


@pytest.mark.parametrize("raw", [0.4, 0.999, 1e-9])
def test_a_living_player_under_one_hp_is_not_dead(raw):
    out = _summary(raw)
    assert out["hp"] == 1
    assert type(out["hp"]) is int
    chip = cv_override({}, dc._hp_fraction({}, out), "all_in")
    assert chip is not None
    assert chip["kind"] == "low_hp"


@pytest.mark.parametrize("raw", [0, 0.0, -0.0, "0"])
def test_a_real_zero_is_still_dead(raw):
    out = _summary(raw)
    assert out["hp"] == 0
    assert cv_override({}, dc._hp_fraction({}, out), "all_in") is None


@pytest.mark.parametrize("raw", [-0.4, -1e-9, -1, -5.5])
def test_a_negative_hp_is_unread(raw):
    assert _summary(raw)["hp"] is None


@pytest.mark.parametrize(("raw", "want"), [
    (1, 1), (1.0, 1), (1.9, 1), (812.4, 812), (812.9, 812), ("7", 7),
    (10 ** 6, 10 ** 6), (10 ** 6 + 1, None), (None, None), ("abc", None),
    (float("nan"), None), (float("inf"), None), ([1], None), ({"v": 1}, None),
])
def test_every_other_reading_is_unchanged(raw, want):
    assert _summary(raw)["hp"] == want


def test_a_purse_under_one_gold_still_buys_nothing():
    assert _summary(800, gold=0.4)["gold"] == 0
