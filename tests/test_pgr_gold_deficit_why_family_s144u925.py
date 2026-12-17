"""
tests/test_pgr_gold_deficit_why_family_s144u925.py
The Post Game Review "Gold deficit" tooltip names the game's own map
(session 144, lane uiux, S144-U-925).

THE DEFECT. dashboard/builders_last_match.py
_compute_wrong_team_from_enriched sends ONE why for "Gold deficit" in every
mode bucket, ending "- review mid-game objective trades." That is Summoner's
Rift advice (dragons, Herald, Baron). An ARAM-family game (450 ARAM, 720
ARAM Clash, 920 Poro King, the 2400 ARAM Mayhem set, or game mode ARAM /
KIWI / KINGPORO) is played on the one-lane Howling Abyss, which has none of
those; its gold swings on teamfight kills and the towers that fall after
them.

THE FIX. The closing advice is read from _GOLD_DEFICIT_REVIEW by the mode
bucket the column already computes (S144-U-917, as S144-U-921 did for
"Lost first tower"): the ARAM family gets ARAM advice, the SR and "other"
buckets keep the original line (URF / One for All / ARURF run on Summoner's
Rift; control). The 8000g line itself is unchanged: replayed read-only over
data/match_history.db on 2026-12-16 it trips 8.9 pct of 90 ARAM losses and
56.5 pct of 23 SR losses, never a win, so the shared line does not
over-flag ARAM (the threshold half of the cycle-863 candidate is closed
with no change).
"""
import pytest

GOLD = "Gold deficit"
RIFT_ONLY = ("objective trades", "mid-game")


def _enriched(queue_id, game_mode, my_gold=50000, opp_gold=59000):
    def side(tid, gold):
        return [{"team_id": tid, "kills": 5, "deaths": 5, "gold": gold // 5}
                for _ in range(5)]
    return {"queue_id": queue_id, "game_mode": game_mode, "team_id": 100,
            "teams": [{"team_id": 100, "win": False},
                      {"team_id": 200, "win": True}],
            "roster": side(100, my_gold) + side(200, opp_gold)}


def _gold_why(queue_id, game_mode, **kw):
    from dashboard.builders_last_match import (
        _compute_wrong_team_from_enriched)
    out = _compute_wrong_team_from_enriched(
        _enriched(queue_id, game_mode, **kw), 2, 3, 4)
    rows = [r for r in out if r["text"].startswith(GOLD)]
    assert len(rows) == 1, out
    return rows[0]["text"], rows[0]["why"]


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
def test_aram_family_gold_deficit_why_has_no_rift_advice(queue_id, game_mode):
    from dashboard.builders_last_match import _GOLD_DEFICIT_REVIEW
    text, why = _gold_why(queue_id, game_mode)
    assert text == "Gold deficit -9k"
    low = why.lower()
    for word in RIFT_ONLY:
        assert word not in low, (queue_id, game_mode, why)
    assert why.endswith(" - " + _GOLD_DEFICIT_REVIEW["aram"]), why
    # The measured head of the line is unchanged in every bucket.
    assert why.startswith("Enemy ended 9000g ahead (59.0k vs 50.0k). "
                          "That's more than two completed legendary "
                          "items' worth across the team"), why


@pytest.mark.parametrize(("queue_id", "game_mode"), [
    (420, "CLASSIC"),    # Ranked Solo / Duo
    (480, "SWIFTPLAY"),  # Swiftplay
    (900, "URF"),        # ARURF: "other" bucket, still Summoner's Rift
    (1020, "ONEFORALL"),
    (None, ""),          # unknown: keeps the original line
])
def test_rift_buckets_keep_the_original_gold_deficit_why(queue_id, game_mode):
    _, why = _gold_why(queue_id, game_mode)
    assert why.endswith(" - review mid-game objective trades."), why


@pytest.mark.parametrize(("queue_id", "game_mode"), [(450, "ARAM"), (420, "CLASSIC")])
def test_the_8000g_line_is_unchanged_in_both_buckets(queue_id, game_mode):
    from dashboard.builders_last_match import (
        _compute_wrong_team_from_enriched)
    below = _compute_wrong_team_from_enriched(
        _enriched(queue_id, game_mode, opp_gold=57995), 2, 3, 4)
    assert not [r for r in below if r["text"].startswith(GOLD)], below
    text, _ = _gold_why(queue_id, game_mode, opp_gold=58000)
    assert text == "Gold deficit -8k"


def test_the_two_reviews_differ_and_are_ascii():
    from dashboard.builders_last_match import _GOLD_DEFICIT_REVIEW
    assert set(_GOLD_DEFICIT_REVIEW) == {"sr", "aram"}
    assert _GOLD_DEFICIT_REVIEW["sr"] == "review mid-game objective trades."
    assert _GOLD_DEFICIT_REVIEW["sr"] != _GOLD_DEFICIT_REVIEW["aram"]
    for line in _GOLD_DEFICIT_REVIEW.values():
        assert line.isascii() and line.strip() == line and line
        assert line.endswith(".")


def test_arena_still_returns_before_the_gold_line():
    from dashboard.builders_last_match import (
        ARENA_TEAM_ROW, _compute_wrong_team_from_enriched)
    out = _compute_wrong_team_from_enriched(
        _enriched(1700, "CHERRY", opp_gold=90000), 2, 3, 4)
    assert out == [dict(ARENA_TEAM_ROW)]
