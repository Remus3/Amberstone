"""
tests/snapshot_panels/test_pgr_store_arena_word_s144u912.py
S144-U-912 (s144 uiux): an Arena game whose enrichment carries no queue id and
no game mode still opens the Arena profile from the Post Game Review card.

WHY. web/js/panels/last_match.js _pgrInferMode (the PGR snapshot card's
View Profile mode) reads the enriched game mode and falls back to the store
row's mode word. core/match_db.py stores that word as SR / ARAM / ARENA /
BRAWL / TFT (data/match_history.db holds 28 ARENA rows), but
web/js/lib/match_family.js knew only the Riot game-mode words ARAM / KIWI and
CHERRY. So "ARENA" read as "sr" and the card asked for the SR profile, while
dashboard/builders_last_match.py _is_arena_game reads the store word ARENA as
Arena.

Value shapes: web/data/ui_mock/last_match_arena.json (mode ARENA, queue 1750,
CHERRY, 12-player roster) with the queue id and game mode blanked, the blank
game mode being a real stored shape (S144-U-911's docstring).
"""
import pytest

from tests.snapshot_panels.test_pgr_queue_family_s144u911 import _fixture, _render


@pytest.mark.parametrize("store_mode", ["ARENA", "arena", " Arena "])
@pytest.mark.parametrize("queue_id", [None, 0])
def test_the_store_arena_word_asks_for_the_arena_profile(
        mock_server, pw_browser, store_mode, queue_id):
    out = _render(mock_server, pw_browser, "arena",
                  _fixture("arena", match_mode=store_mode, queue_id=queue_id,
                           game_mode=""))
    assert out["errors"] == []
    assert out["profileMode"] == "arena"


@pytest.mark.parametrize("store_mode", ["SR", "BRAWL"])
def test_other_store_words_with_no_queue_stay_sr(mock_server, pw_browser, store_mode):
    # Negative control: the fallback is not "anything reads arena".
    out = _render(mock_server, pw_browser, "arena",
                  _fixture("arena", match_mode=store_mode, queue_id=None,
                           game_mode=""))
    assert out["errors"] == []
    assert out["profileMode"] == "sr"


def test_the_shipped_arena_fixture_still_reads_arena(mock_server, pw_browser):
    out = _render(mock_server, pw_browser, "arena", _fixture("arena"))
    assert out["errors"] == []
    assert out["result"] == "ARENA"
    assert out["profileMode"] == "arena"
