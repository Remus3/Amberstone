"""
tests/test_pgr_death_line_family_s144u923.py
The Post Game Review "Death count cost the team" line trips at the game's
own family death line (session 144, lane uiux, S144-U-923).

THE DEFECT. dashboard/builders_last_match.py raised "Death count cost the
team (N deaths)" at 10 deaths in every mode, with the Rift why "each death
is gold + 30+s map pressure handed back", in both the enriched team column
(_compute_wrong_team_from_enriched) and the unenriched fallback
(_compute_quick_review). Measured read-only in data/match_history.db on
2026-12-16: an SR game reached 10 deaths in 26.5 pct of 83 recorded games,
an ARAM game in 74.9 pct of 243 (median 12). So the line flagged three ARAM
games in four - the ARAM Mayhem mock (13 deaths, the real producer over one
recorded queue-2400 game) painted it - and its "map pressure" why is
Summoner's Rift prose on the one-lane Howling Abyss.

THE FIX. The line reads _DEATH_LINE / _DEATH_COST_WHY by a death bucket:
"aram" for an ARAM-family game (450 ARAM, 720 ARAM Clash, 920 Poro King,
every ARAM Mayhem id, game mode ARAM / KIWI / KINGPORO, or the store word
ARAM when the enrichment names no mode), else "sr". The ARAM line is 15
deaths (21.4 pct of the 243 ARAM games, the nearest rate at or below the
Rift line's 26.5 pct); SR, URF / One for All / ARURF and unknown games keep
10 and the original wording byte for byte (control).
"""
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DEATH_TEXT = "Death count cost the team"
RIFT_ONLY = ("30+s", "map pressure")

SR_ENRICHED_WHY = ("{d} deaths is a 10+ threshold. Even with the objectives "
                   "+ team aggregates above, each personal death is gold + "
                   "30+s map pressure handed back.")
SR_FALLBACK_WHY = ("{d} deaths is a 10+ threshold - even with high KP (20%), "
                   "each death is gold + 30+s map pressure handed back.")


def _quiet_teams():
    """Two teams where no team heuristic trips (operator side won both
    firsts and more towers)."""
    return [{"team_id": t, "win": t == 100, "first_blood": t == 100,
             "first_tower": t == 100, "tower_kills": 2 if t == 100 else 1,
             "dragon_kills": 0, "baron_kills": 0, "rift_herald_kills": 0}
            for t in (100, 200)]


def _enriched_rows(queue_id, game_mode, deaths, mode=""):
    from dashboard.builders_last_match import (
        _compute_wrong_team_from_enriched)
    enriched = {"queue_id": queue_id, "game_mode": game_mode,
                "team_id": 100, "teams": _quiet_teams(), "roster": []}
    out = _compute_wrong_team_from_enriched(enriched, 2, deaths, 4,
                                            mode=mode)
    return [r for r in out if r["text"].startswith(DEATH_TEXT)]


def _fallback_rows(mode, deaths, enriched=None):
    from dashboard.builders_last_match import _compute_quick_review
    row = {"mode": mode, "kills": 2, "deaths": deaths, "assists": 3,
           "cs": 0, "cs_per_min": 0.0, "grade": "D", "kp_pct": 20.0,
           "enriched": enriched}
    qr = _compute_quick_review(row, [])
    return [r for r in qr["wrong_team"] if r["text"].startswith(DEATH_TEXT)]


ARAM_FAMILY = [
    (450, "ARAM"),
    (720, ""),          # ARAM Clash, blank mode: the queue table decides
    (920, "KINGPORO"),  # Legend of the Poro King
    (2400, "KIWI"),     # ARAM Mayhem
    (2401, ""),         # an ARAM Mayhem variant, blank mode
    ("450", ""),        # a queue id stored as a decimal string
    (0, "ARAM"),        # a custom ARAM game: the mode word decides
]

RIFT_FAMILY = [
    (420, "CLASSIC"),    # Ranked Solo / Duo
    (480, "SWIFTPLAY"),  # Swiftplay
    (900, "URF"),        # ARURF: "other" bucket, still Summoner's Rift
    (1020, "ONEFORALL"),
    (None, ""),          # unknown: keeps the original line
]


def test_the_measured_lines():
    from dashboard.builders_last_match import _DEATH_COST_WHY, _DEATH_LINE
    assert _DEATH_LINE == {"sr": 10, "aram": 15}
    assert set(_DEATH_COST_WHY) == {"sr", "aram"}
    for why in _DEATH_COST_WHY.values():
        assert why.isascii() and why.strip() == why and why
    for word in RIFT_ONLY:
        assert word not in _DEATH_COST_WHY["aram"]


@pytest.mark.parametrize(("queue_id", "game_mode"), ARAM_FAMILY)
def test_aram_family_twelve_deaths_is_not_flagged(queue_id, game_mode):
    # 12 is the recorded ARAM median: the Rift line flagged it.
    assert _enriched_rows(queue_id, game_mode, 12) == []
    assert _enriched_rows(queue_id, game_mode, 14) == []


@pytest.mark.parametrize(("queue_id", "game_mode"), ARAM_FAMILY)
def test_aram_family_fifteen_deaths_reads_the_aram_line(queue_id, game_mode):
    rows = _enriched_rows(queue_id, game_mode, 15)
    assert len(rows) == 1, rows
    assert rows[0]["text"] == "Death count cost the team (15 deaths)"
    why = rows[0]["why"]
    assert why.startswith("15 deaths is at or past the 15-death ARAM line"), why
    for word in RIFT_ONLY:
        assert word not in why, why


@pytest.mark.parametrize(("queue_id", "game_mode"), RIFT_FAMILY)
def test_rift_buckets_keep_the_ten_death_line_and_wording(queue_id, game_mode):
    assert _enriched_rows(queue_id, game_mode, 9) == []
    rows = _enriched_rows(queue_id, game_mode, 10)
    assert len(rows) == 1, rows
    assert rows[0]["text"] == "Death count cost the team (10 deaths)"
    assert rows[0]["why"] == SR_ENRICHED_WHY.format(d=10)


def test_blank_enrichment_mode_falls_back_to_the_store_word():
    # No queue id and no game mode on the enrichment: the store row's mode
    # word decides (performance_tracker stores every ARAM-family game ARAM).
    assert _enriched_rows(None, "", 12, mode="ARAM") == []
    assert len(_enriched_rows(None, "", 15, mode="ARAM")) == 1
    # An enrichment that names the Rift wins over the store word.
    assert len(_enriched_rows(420, "CLASSIC", 10, mode="ARAM")) == 1


@pytest.mark.parametrize(("deaths", "expected"), [(12, 0), (14, 0), (15, 1)])
def test_unenriched_aram_row_reads_the_aram_line(deaths, expected):
    rows = _fallback_rows("ARAM", deaths)
    assert len(rows) == expected, rows
    if rows:
        why = rows[0]["why"]
        assert why.startswith(
            f"{deaths} deaths is at or past the 15-death ARAM line"), why
        assert "KP (20%)" in why, why
        for word in RIFT_ONLY:
            assert word not in why, why


@pytest.mark.parametrize("mode", ["SR", "BRAWL", ""])
def test_unenriched_rift_rows_keep_the_ten_death_line(mode):
    assert _fallback_rows(mode, 9) == []
    rows = _fallback_rows(mode, 10)
    assert len(rows) == 1, rows
    assert rows[0]["why"] == SR_FALLBACK_WHY.format(d=10)


def test_an_unenriched_row_whose_enrichment_names_aram_reads_aram():
    # Enrichment with no teams still names the family.
    assert _fallback_rows("", 12, enriched={"queue_id": 2400,
                                            "teams": []}) == []


@pytest.mark.parametrize(("name", "has_line"), [
    ("last_match_mayhem.json", False),  # queue 2400, 13 deaths
    ("last_match_brawl.json", True),    # queue 900 URF, 13 deaths
])
def test_the_mocks_paint_their_own_death_line(name, has_line):
    fx = json.loads((ROOT / "web" / "data" / "ui_mock" / name)
                    .read_text(encoding="utf-8"))
    rows = [r for r in fx["quick_review"]["wrong_team"]
            if r["text"].startswith(DEATH_TEXT)]
    assert len(rows) == (1 if has_line else 0), (name, rows)
