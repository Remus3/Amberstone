"""S144-T-3374 / S144-T-894: an unread own HP or purse is None, never 0.

``liveclient_summary`` turned a missing or unreadable ``currentHealth`` /
``currentGold`` into 0. A 0 is a real reading to the consumers: HP 0 is a dead
player, and 0 gold made the next-buy row ask for the full item cost. A real 0
stays 0.
"""
from __future__ import annotations

import json
import time
from unittest import mock

import pytest

from core.aram_coach_shadow import _lc_hp_pct
from core.liveclient_cache import Snapshot
from dashboard import _deterministic_coaching as dc
from dashboard import _liveclient

_ABSENT = object()
_UNREAD = [_ABSENT, None, "nan", float("nan"), float("inf"), "abc", [1],
           {"v": 1}, -5, 1e300]
_IDS = ["absent", "null", "strnan", "nan", "inf", "abc", "list", "dict",
        "negative", "huge"]


def _summary(hp=800, gold=1200):
    stats = {"currentHealth": hp, "maxHealth": 1000,
             "resourceValue": 300, "resourceMax": 400}
    active = {"summonerName": "Me", "level": 9, "currentGold": gold,
              "championStats": stats}
    for block in (stats, active):
        for key in [k for k, v in block.items() if v is _ABSENT]:
            del block[key]
    frame = {
        "activePlayer": active,
        "allPlayers": [{"summonerName": "Me", "championName": "Jinx",
                        "team": "ORDER", "items": [], "scores": {}}],
        "gameData": {"gameTime": 600.0, "gameMode": "CLASSIC"},
    }
    snap = Snapshot(data=frame, ts=time.time())
    with mock.patch("core.liveclient_cache.get", return_value=snap):
        return _liveclient.liveclient_summary()


@pytest.mark.parametrize("raw", _UNREAD, ids=_IDS)
def test_unread_hp_is_unknown_not_dead(raw):
    out = _summary(hp=raw)
    assert out["hp"] is None
    assert (out["hp_max"], out["gold"], out["champion"]) == (1000, 1200, "Jinx")
    assert dc._hp_fraction({}, out) is None
    assert "hp_fraction" not in dc._build_game_state({}, out, "sr")
    assert _lc_hp_pct(out) is None
    json.dumps(out, allow_nan=False)


@pytest.mark.parametrize("raw", _UNREAD, ids=_IDS)
def test_unread_gold_is_unknown_not_an_empty_purse(raw):
    out = _summary(gold=raw)
    assert out["gold"] is None
    assert (out["hp"], out["champion"]) == (800, "Jinx")
    assert "gold" not in dc._build_game_state({}, out, "sr")
    assert "sr_boots_phase" in out
    json.dumps(out, allow_nan=False)


@pytest.mark.parametrize("raw", [0, 0.0, "0"], ids=["int", "float", "str"])
def test_a_real_zero_stays_zero(raw):
    out = _summary(hp=raw, gold=raw)
    assert (out["hp"], out["gold"]) == (0, 0)
    assert type(out["hp"]) is int
    assert type(out["gold"]) is int
    assert dc._hp_fraction({}, out) == 0.0
    assert dc._build_game_state({}, out, "sr")["gold"] == 0


def test_real_readings_are_unchanged():
    out = _summary(hp=812.4, gold=1234.9)
    assert (out["hp"], out["gold"], out["hp_max"]) == (812, 1234, 1000)
    assert (out["mana"], out["mana_max"]) == (300, 400)
