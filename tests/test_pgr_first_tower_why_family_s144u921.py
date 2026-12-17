"""
tests/test_pgr_first_tower_why_family_s144u921.py
The Post Game Review "Lost first tower" tooltip names the game's own map
(session 144, lane uiux, S144-U-921).

THE DEFECT. dashboard/builders_last_match.py
_compute_wrong_team_from_enriched sends ONE why for "Lost first tower" in
every mode bucket:
  "Enemy team took the first tower (250g globally + platings + first-tower
   trinket bounty). Indicates early lane pressure was conceded - common
   cause: death timer + freeze break."
That is Summoner's Rift prose. An ARAM-family game (450 ARAM, 720 ARAM
Clash, 920 Poro King, the 2400 ARAM Mayhem set, or game mode ARAM / KIWI /
KINGPORO) is played on the one-lane Howling Abyss, which has no turret
plating and no laning freeze, yet the ARAM Mayhem mock
(web/data/ui_mock/last_match_mayhem.json, the real producer over one
recorded queue-2400 game) painted that tooltip.

THE FIX. The why is read from _FIRST_TOWER_WHY by the same mode bucket the
column already computes (S144-U-917): the ARAM family gets ARAM wording, the
SR and "other" buckets keep the original line (URF / One for All / ARURF run
on Summoner's Rift; control).
"""
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIRST_TOWER = "Lost first tower"
SR_ONLY_WORDS = ("plating", "trinket", "freeze", "250g")


def _teams():
    me = {"team_id": 100, "win": False, "first_blood": True,
          "first_tower": False, "tower_kills": 1}
    en = {"team_id": 200, "win": True, "first_blood": False,
          "first_tower": True, "tower_kills": 2}
    return [me, en]


def _first_tower_why(queue_id, game_mode):
    from dashboard.builders_last_match import (
        _compute_wrong_team_from_enriched)
    enriched = {"queue_id": queue_id, "game_mode": game_mode,
                "team_id": 100, "teams": _teams(), "roster": []}
    out = _compute_wrong_team_from_enriched(enriched, 2, 3, 4)
    rows = [r for r in out if r["text"] == FIRST_TOWER]
    assert len(rows) == 1, out
    return rows[0]["why"]


ARAM_FAMILY = [
    (450, "ARAM"),
    (720, ""),          # ARAM Clash, blank mode: the queue table decides
    (920, "KINGPORO"),  # Legend of the Poro King
    (2400, "KIWI"),     # ARAM Mayhem
    (2401, ""),         # an ARAM Mayhem variant, blank mode
    ("450", ""),        # a queue id stored as a decimal string
    (0, "ARAM"),        # a custom ARAM game: the mode word decides
]


@pytest.mark.parametrize(("queue_id", "game_mode"), ARAM_FAMILY)
def test_aram_family_first_tower_why_has_no_rift_prose(queue_id, game_mode):
    why = _first_tower_why(queue_id, game_mode)
    low = why.lower()
    for word in SR_ONLY_WORDS:
        assert word not in low, (queue_id, game_mode, why)
    from dashboard.builders_last_match import _FIRST_TOWER_WHY
    assert why == _FIRST_TOWER_WHY["aram"]
    assert "Howling Abyss" in why


@pytest.mark.parametrize(("queue_id", "game_mode"), [
    (420, "CLASSIC"),    # Ranked Solo / Duo
    (480, "SWIFTPLAY"),  # Swiftplay
    (900, "URF"),        # ARURF: "other" bucket, still Summoner's Rift
    (1020, "ONEFORALL"),
    (None, ""),          # unknown: keeps the original line
])
def test_rift_buckets_keep_the_original_first_tower_why(queue_id, game_mode):
    from dashboard.builders_last_match import _FIRST_TOWER_WHY
    why = _first_tower_why(queue_id, game_mode)
    assert why == _FIRST_TOWER_WHY["sr"]
    assert "platings" in why  # positive control: the Rift wording is kept


def test_the_two_whys_differ_and_are_ascii():
    from dashboard.builders_last_match import _FIRST_TOWER_WHY
    assert set(_FIRST_TOWER_WHY) == {"sr", "aram"}
    assert _FIRST_TOWER_WHY["sr"] != _FIRST_TOWER_WHY["aram"]
    for why in _FIRST_TOWER_WHY.values():
        assert why.isascii() and why.strip() == why and why


@pytest.mark.parametrize(("name", "bucket"), [
    ("last_match_mayhem.json", "aram"),   # queue 2400, KIWI
    ("last_match_brawl.json", "sr"),      # queue 900 URF on the Rift
])
def test_the_mocks_paint_their_own_map_first_tower_why(name, bucket):
    from dashboard.builders_last_match import _FIRST_TOWER_WHY
    fx = json.loads((ROOT / "web" / "data" / "ui_mock" / name)
                    .read_text(encoding="utf-8"))
    rows = [r for r in fx["quick_review"]["wrong_team"]
            if r["text"] == FIRST_TOWER]
    assert len(rows) == 1, name
    assert rows[0]["why"] == _FIRST_TOWER_WHY[bucket], name
