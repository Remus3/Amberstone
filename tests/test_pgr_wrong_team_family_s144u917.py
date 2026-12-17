"""
tests/test_pgr_wrong_team_family_s144u917.py
The Post Game Review "What went wrong (team)" column reads a game's family
from the core-pinned queue table (session 144, lane uiux, S144-U-917).

THE DEFECT. dashboard/builders_last_match.py
_compute_wrong_team_from_enriched picks the mode bucket whose team checks
run from two hand-kept lists:
  is_aram = queue_id in (450, 2400) or game_mode in ("ARAM", "KIWI")
  is_sr   = queue_id in (400, 420, 430, 440) or game_mode == "CLASSIC"
So, with the real LCU game-mode words (DDragon summoner.json lists both
SWIFTPLAY and KINGPORO; data/coach_reference/carry_benchmarks.json is keyed
SWIFTPLAY from real matches):
  - a Swiftplay game (queue 480, game mode SWIFTPLAY) fell into the "other"
    bucket: an enemy Dragon Soul, a Baron or Herald given up and a 4+ tower
    diff were never named, and the no-red-flags tooltip said those checks
    were not run on a Rift game;
  - a Legend of the Poro King game (queue 920, game mode KINGPORO) also
    fell into "other": losing every tower with none back was never named;
  - an ARAM Clash (720) or ARAM Mayhem-variant (2401 / 2403 / 2405 / 2410 /
    2450) game, or a queue id stored as a decimal string ("450"), with a
    blank game mode read "other" too;
  - the Arena check ignored the store row's mode word: an enrichment with
    teams but no queue id or game mode ran the five-a-side checks on an
    Arena roster ("Team kill deficit" over 14 enemies) instead of the one
    Arena line the unenriched branch already sends.

THE FIX. ARAM = core/queue_modes.py mode_key_from_queue_id(queue) == "aram"
or game mode ARAM / KIWI / KINGPORO. SR = the core table's Rift queues
except the rotating modes (900 ARURF, 1020 One for All, 1400 Ultimate
Spellbook, 1900 URF, which keep the S144-U-498 "other" bucket), or game mode
CLASSIC / SWIFTPLAY. Arena = the core table's Arena queues, CHERRY, or the
store mode word ARENA, which the caller now passes through. URF / One for
All / ARURF stay "other" (control).
"""
import pytest

NO_FLAGS = "No team-level red flags this match"
SOUL = "Enemy got soul"
TOWERS = "Lost every tower trade"


def _teams(**opp):
    """Two teams, operator on 100. `opp` overrides the enemy (200) row."""
    me = {"team_id": 100, "win": False, "first_blood": True,
          "first_tower": True, "tower_kills": 0, "dragon_kills": 0,
          "baron_kills": 0, "rift_herald_kills": 0}
    en = {"team_id": 200, "win": True, "first_blood": False,
          "first_tower": False, "tower_kills": 0, "dragon_kills": 0,
          "baron_kills": 0, "rift_herald_kills": 0}
    en.update(opp)
    return [me, en]


def _enriched(queue_id, game_mode, **opp):
    return {"queue_id": queue_id, "game_mode": game_mode, "team_id": 100,
            "teams": _teams(**opp), "roster": []}


def _texts(enriched, mode=None):
    from dashboard.builders_last_match import (
        _compute_wrong_team_from_enriched)
    if mode is None:
        out = _compute_wrong_team_from_enriched(enriched, 2, 3, 4)
    else:
        out = _compute_wrong_team_from_enriched(enriched, 2, 3, 4, mode=mode)
    return [r["text"] for r in out], out


def _no_flags_why(queue_id, game_mode):
    texts, out = _texts(_enriched(queue_id, game_mode, tower_kills=0))
    assert texts == [NO_FLAGS], out
    return out[0]["why"]


def _bucket_why(bucket):
    from dashboard.builders_last_match import _NO_FLAGS_CHECKED
    return _NO_FLAGS_CHECKED[bucket]


# -- Rift queues the hand list missed run the SR checks -------------------

@pytest.mark.parametrize(("queue_id", "game_mode"), [
    (480, "SWIFTPLAY"), (480, ""), (490, ""), (700, ""), (710, ""),
    (870, ""), ("420", ""), (420, "CLASSIC")])
def test_a_rift_game_names_an_enemy_soul(queue_id, game_mode):
    texts, out = _texts(_enriched(queue_id, game_mode, dragon_kills=4))
    assert any(t.startswith(SOUL) for t in texts), (queue_id, game_mode, out)


@pytest.mark.parametrize(("queue_id", "game_mode"), [
    (480, "SWIFTPLAY"), (490, ""), (700, ""), (420, "CLASSIC")])
def test_a_rift_game_no_flags_why_is_the_sr_one(queue_id, game_mode):
    why = _no_flags_why(queue_id, game_mode)
    assert _bucket_why("sr") in why, (queue_id, game_mode, why)


# -- the whole ARAM family runs the ARAM tower-trade check ----------------

@pytest.mark.parametrize(("queue_id", "game_mode"), [
    (920, "KINGPORO"), (920, ""), (720, ""), (2401, ""), (2403, ""),
    (2405, ""), (2410, ""), (2450, ""), ("450", ""), (450.0, ""),
    (0, "KINGPORO"), (0, " kiwi "), (450, "ARAM"), (2400, "KIWI")])
def test_an_aram_family_game_names_every_tower_lost(queue_id, game_mode):
    texts, out = _texts(_enriched(queue_id, game_mode, tower_kills=3))
    assert any(t.startswith(TOWERS) for t in texts), (queue_id, game_mode, out)
    assert not any(t.startswith(SOUL) for t in texts), out


@pytest.mark.parametrize(("queue_id", "game_mode"), [
    (920, "KINGPORO"), (720, ""), (2401, ""), ("450", "")])
def test_an_aram_family_no_flags_why_is_the_aram_one(queue_id, game_mode):
    why = _no_flags_why(queue_id, game_mode)
    assert _bucket_why("aram") in why, (queue_id, game_mode, why)


# -- rotating Rift modes keep the S144-U-498 "other" bucket (control) -----

@pytest.mark.parametrize(("queue_id", "game_mode"), [
    (900, "ARURF"), (900, "URF"), (1900, "URF"), (1020, "ONEFORALL"),
    (1400, "ULTBOOK"), (900, ""), (1900, ""), (0, ""), (99999, ""),
    (None, None)])
def test_a_rotating_or_unknown_game_keeps_the_other_bucket(queue_id, game_mode):
    texts, out = _texts(_enriched(queue_id, game_mode, dragon_kills=4,
                                  tower_kills=3))
    assert not any(t.startswith(SOUL) for t in texts), (queue_id, out)
    assert not any(t.startswith(TOWERS) for t in texts), (queue_id, out)


def test_an_unknown_game_no_flags_why_is_the_other_one():
    assert _bucket_why("other") in _no_flags_why(900, "ARURF")
    assert _bucket_why("other") in _no_flags_why(None, None)


# -- junk shapes never raise -----------------------------------------------

@pytest.mark.parametrize(("queue_id", "game_mode"), [
    ([450], 5), ({"q": 450}, ["ARAM"]), (float("nan"), b"ARAM"),
    (True, ""), ("4_50", "")])
def test_junk_queue_or_mode_reads_other_and_never_raises(queue_id, game_mode):
    why = _no_flags_why(queue_id, game_mode)
    assert _bucket_why("other") in why, (queue_id, game_mode, why)


# -- Arena: the store mode word reaches the enriched branch ----------------

def test_the_enriched_branch_reads_the_store_arena_word():
    from dashboard.builders_last_match import (
        ARENA_TEAM_ROW, _compute_quick_review)
    roster = ([{"team_id": 100, "kills": 1, "gold": 1000}]
              + [{"team_id": 200 + i, "kills": 9, "gold": 9000}
                 for i in range(7)])
    enriched = {"queue_id": None, "game_mode": "", "team_id": 100,
                "teams": _teams(), "roster": roster}
    row = {"mode": "ARENA", "kills": 2, "deaths": 12, "assists": 3,
           "cs": 0, "cs_per_min": 0.0, "grade": "D", "kp_pct": 20.0,
           "enriched": enriched}
    qr = _compute_quick_review(row, [])
    assert qr["wrong_team"] == [dict(ARENA_TEAM_ROW)], qr["wrong_team"]


@pytest.mark.parametrize(("queue_id", "game_mode"), [
    (1750, ""), ("1750", ""), (1710, ""), (0, "cherry")])
def test_an_arena_enrichment_sends_the_arena_line(queue_id, game_mode):
    from dashboard.builders_last_match import ARENA_TEAM_ROW
    texts, out = _texts(_enriched(queue_id, game_mode, dragon_kills=4))
    assert out == [dict(ARENA_TEAM_ROW)], out


def test_the_mode_keyword_defaults_to_no_store_word():
    """The positional call (the only caller before S144-U-917) still works
    and an SR store word never makes a Rift game Arena."""
    texts, _ = _texts(_enriched(420, "CLASSIC", dragon_kills=4), mode="SR")
    assert any(t.startswith(SOUL) for t in texts), texts
    texts, _ = _texts(_enriched(420, "CLASSIC", dragon_kills=4), mode=5)
    assert any(t.startswith(SOUL) for t in texts), texts
