"""s144 true-audit (S144-T-799..801): core/focus_board_live.py identity + throttle.

Grounded before writing (symbols in ``core/focus_board_live.py`` at lane base
79f73eaf7):

* ``_find_me`` resolves my roster entry from ``lc["activePlayer"]``
  (``summonerName`` / ``riotIdGameName``, the two keys ``_lean_roster`` and
  ``liveclient_summary`` in ``dashboard/_liveclient.py`` keep), then falls
  back to a unique ``championName == lc["champion"]``. Its docstring claims
  "full Riot id first, then the game-name part".
* ``roster_from_lc`` builds allies / enemies from my ``team``; a wrong "me"
  inverts the board (my enemy's team becomes "allies").
* ``_board_for_roster`` holds the process-wide throttle clock
  ``_LAST_COMPUTE_AT``, shared by the synchronous read (``now`` seam,
  documented as monotonic seconds) and the RM-854 background worker
  (``now=None`` -> ``time.monotonic()``).

S144-T-799: the first identity pass put the bare game name into the same set
as the full Riot id, so an ENEMY whose game name equals mine (different tag)
listed before me was taken as me - allies and enemies swapped.
S144-T-800: the game-name pass took the FIRST of several same-name players
(the champion fallback below it requires uniqueness), and a "#TAG"-only id
gave an empty game-name part that matched any other "#..." name.
S144-T-801: a ``now`` that is non-finite or ahead of the monotonic clock
(inf, nan, 1e12) poisoned the shared throttle: inf / 1e12 throttled every
later read - the background worker included - until the monotonic clock
caught up (never, for inf), and nan switched the throttle off for good.
"""

from __future__ import annotations

import math
import threading
import time

import pytest

from core import focus_board_live as fbl

_CHAMPS = {
    "Jinx": {"name": "Jinx"},
    "Karma": {"name": "Karma"},
    "Zed": {"name": "Zed"},
    "Lux": {"name": "Lux"},
    "Ashe": {"name": "Ashe"},
}


class _Snap:
    champions = _CHAMPS


class _Board:
    def __init__(self, me: str, enemies: list) -> None:
        self._me = me
        self._enemies = enemies

    def to_dict(self) -> dict:
        return {
            "me": self._me, "me_level": 5, "mode": "ARENA",
            "apply_mode_modifiers": False, "allies": [],
            "kill_order": list(self._enemies),
            "danger_order": list(self._enemies),
            "rows": [{"champion_id": c, "champion_name": c, "level": 5}
                     for c in self._enemies],
            "notes": [],
        }


def _compute(calls: list):
    def compute(snapshot, me, enemies, allies, *, mode, apply_mode_modifiers):
        calls.append((me, tuple(enemies)))
        return _Board(me[0], [e[0] for e in enemies])
    return compute


@pytest.fixture(autouse=True)
def _isolated(monkeypatch):
    monkeypatch.delenv(fbl.KILL_SWITCH_ENV, raising=False)
    fbl.reset_for_tests()
    yield
    fbl.reset_for_tests()


def _p(champ: str, team: str, riot_id: str, level: int = 5) -> dict:
    return {"summonerName": riot_id, "riotIdGameName": riot_id.split("#", maxsplit=1)[0],
            "championName": champ, "rawChampionName": "", "team": team,
            "level": level, "items": []}


def _lc(players: list, ap_summ: str = "Me#NA1", ap_game: str = "Me",
        champion: str | None = "Jinx") -> dict:
    lc = {"level": 5, "activePlayer": {"summonerName": ap_summ,
                                       "riotIdGameName": ap_game},
          "allPlayers": players}
    if champion is not None:
        lc["champion"] = champion
    return lc


# -- S144-T-799: the full Riot id wins over a same game name -------------------

def test_full_riot_id_beats_an_enemy_with_my_game_name_listed_first():
    lc = _lc([_p("Zed", "CHAOS", "Me#EUW"), _p("Lux", "CHAOS", "Foe#X"),
              _p("Jinx", "ORDER", "Me#NA1"), _p("Karma", "ORDER", "Duo#X")])
    roster, notes = fbl.roster_from_lc(lc, _CHAMPS)
    assert roster is not None, notes
    assert roster.me[0] == "Jinx"
    assert [a[0] for a in roster.allies] == ["Karma"]
    assert [e[0] for e in roster.enemies] == ["Zed", "Lux"]


def test_full_riot_id_wins_even_without_a_champion_fallback():
    lc = _lc([_p("Zed", "CHAOS", "Me#EUW"), _p("Jinx", "ORDER", "Me#NA1")],
             champion=None)
    roster, notes = fbl.roster_from_lc(lc, _CHAMPS)
    assert roster is not None, notes
    assert roster.me[0] == "Jinx"
    assert [e[0] for e in roster.enemies] == ["Zed"]


def test_full_riot_id_matched_on_the_game_name_key_too():
    # A row whose riotIdGameName carries the full id (an older client shape)
    # still matches the full id exactly.
    zed = _p("Zed", "CHAOS", "Me#EUW")
    jinx = _p("Jinx", "ORDER", "")
    jinx["riotIdGameName"] = "Me#NA1"
    roster, notes = fbl.roster_from_lc(_lc([zed, jinx], champion=None), _CHAMPS)
    assert roster is not None, notes
    assert roster.me[0] == "Jinx"


# -- S144-T-800: an ambiguous or empty game name never picks a player ----------

def test_ambiguous_game_name_falls_through_to_the_unique_champion():
    # No full id on activePlayer (an untagged client): two players share the
    # game name "Me", so the name decides nothing; my champion does.
    lc = _lc([_p("Zed", "CHAOS", "Me#EUW"), _p("Lux", "CHAOS", "Foe#X"),
              _p("Jinx", "ORDER", "Me#NA1")], ap_summ="Me", ap_game="Me")
    roster, notes = fbl.roster_from_lc(lc, _CHAMPS)
    assert roster is not None, notes
    assert roster.me[0] == "Jinx"
    assert [e[0] for e in roster.enemies] == ["Zed", "Lux"]


def test_ambiguous_game_name_without_a_champion_is_no_roster():
    lc = _lc([_p("Zed", "CHAOS", "Me#EUW"), _p("Jinx", "ORDER", "Me#NA1")],
             ap_summ="Me", ap_game="Me", champion=None)
    roster, notes = fbl.roster_from_lc(lc, _CHAMPS)
    assert roster is None
    assert notes == ["no live roster: my player not found in allPlayers"]


def test_unique_game_name_still_matches_when_the_full_id_does_not():
    # activePlayer carries a full id no row spells (rows untagged): the
    # unique game name is still enough (characterization, kept).
    lc = _lc([_p("Zed", "CHAOS", "Foe"), _p("Jinx", "ORDER", "Me")],
             champion=None)
    roster, notes = fbl.roster_from_lc(lc, _CHAMPS)
    assert roster is not None, notes
    assert roster.me[0] == "Jinx"


def test_tag_only_id_never_matches_another_tag_only_name():
    lc = _lc([_p("Zed", "CHAOS", "#EUW"), _p("Jinx", "ORDER", "Me#NA1")],
             ap_summ="#NA1", ap_game="")
    roster, notes = fbl.roster_from_lc(lc, _CHAMPS)
    assert roster is not None, notes
    assert roster.me[0] == "Jinx"           # the champion fallback, not Zed


def test_tag_only_id_and_no_champion_is_no_roster():
    lc = _lc([_p("Zed", "CHAOS", "#EUW"), _p("Jinx", "ORDER", "Me#NA1")],
             ap_summ="#NA1", ap_game="", champion=None)
    roster, _ = fbl.roster_from_lc(lc, _CHAMPS)
    assert roster is None


# -- S144-T-801: a foreign or non-finite ``now`` never poisons the throttle -----

def _arena(level: int) -> dict:
    return _lc([_p("Jinx", "ORDER", "Me#NA1", level),
                _p("Zed", "CHAOS", "Foe#X", level)])


@pytest.mark.parametrize("ahead", [1e12, 10.0 ** 15])
def test_a_finite_now_ahead_of_the_clock_does_not_throttle_later_reads(ahead):
    calls: list = []
    fbl._set_engine_for_tests((_Snap(), _compute(calls)))
    assert fbl.board_for_lc(_arena(5), "arena", now=ahead)["status"] \
        == fbl.STATUS_OK
    # A different roster on the real clock: computed, not throttled.
    out = fbl.board_for_lc(_arena(6), "arena")
    assert out["status"] == fbl.STATUS_OK, out["notes"]
    assert len(calls) == 2


def test_an_infinite_now_throttles_for_one_interval_not_forever():
    calls: list = []
    fbl._set_engine_for_tests((_Snap(), _compute(calls)))
    assert fbl.board_for_lc(_arena(5), "arena", now=math.inf)["status"] \
        == fbl.STATUS_OK
    later = time.monotonic() + fbl.MIN_COMPUTE_INTERVAL_S + 1.0
    out = fbl.board_for_lc(_arena(6), "arena", now=later)
    assert out["status"] == fbl.STATUS_OK, out["notes"]
    assert len(calls) == 2


def test_an_infinite_now_does_not_starve_the_background_worker():
    # The RM-854 worker (real daemon thread) waits a throttled job out; an
    # inf clock made that wait infinite (or raise) and the job never ran.
    calls: list = []
    fbl._set_engine_for_tests((_Snap(), _compute(calls)), inline_worker=False)
    fbl.board_for_lc(_arena(5), "arena", now=math.inf)
    assert fbl.board_for_lc(_arena(7), "arena", background=True)["status"] \
        == fbl.STATUS_PENDING
    assert fbl._wait_worker_idle_for_tests(fbl.MIN_COMPUTE_INTERVAL_S + 5.0)
    out = fbl.board_for_lc(_arena(7), "arena", background=True)
    assert out["status"] == fbl.STATUS_OK, out["notes"]
    assert len(calls) == 2


@pytest.mark.parametrize("bad_now", [math.nan, -math.inf, math.inf])
def test_a_non_finite_now_does_not_switch_the_throttle_off(bad_now):
    calls: list = []
    fbl._set_engine_for_tests((_Snap(), _compute(calls)))
    assert fbl.board_for_lc(_arena(5), "arena", now=bad_now)["status"] \
        == fbl.STATUS_OK
    # Read on the real clock straight after: the throttle still holds.
    out = fbl.board_for_lc(_arena(6), "arena")
    assert out["status"] == fbl.STATUS_THROTTLED
    assert len(calls) == 1


def test_the_throttle_still_holds_on_one_clock():
    calls: list = []
    fbl._set_engine_for_tests((_Snap(), _compute(calls)))
    assert fbl.board_for_lc(_arena(5), "arena", now=100.0)["status"] \
        == fbl.STATUS_OK
    assert fbl.board_for_lc(_arena(6), "arena", now=101.0)["status"] \
        == fbl.STATUS_THROTTLED
    assert fbl.board_for_lc(
        _arena(6), "arena", now=100.0 + fbl.MIN_COMPUTE_INTERVAL_S,
    )["status"] == fbl.STATUS_OK
    assert len(calls) == 2


def test_the_worker_throttle_wait_is_bounded_to_one_interval(monkeypatch):
    # The race the bound closes: the worker reads a throttled answer, then
    # ``_LAST_COMPUTE_AT`` moves far ahead (a caller-clock seam) before the
    # worker computes its wait. The wait must stay within one interval.
    answers = iter([fbl.STATUS_THROTTLED, fbl.STATUS_OK])

    def fake_board(*_a, **_k):
        status = next(answers)
        if status == fbl.STATUS_THROTTLED:
            monkeypatch.setattr(fbl, "_LAST_COMPUTE_AT",
                                time.monotonic() + 1e6)
        return {"status": status}
    monkeypatch.setattr(fbl, "_board_for_roster", fake_board)
    roster = fbl.LiveRoster(("Jinx", 5, ()), (), (("Zed", 5, ()),))
    job = ("ARENA", roster, [], _Snap(), None)
    stop = threading.Event()
    worker = threading.Thread(target=fbl._run_job, args=(job, stop),
                              name="test-s144t801-run-job", daemon=True)
    worker.start()
    worker.join(fbl.MIN_COMPUTE_INTERVAL_S + 3.0)
    finished = not worker.is_alive()
    stop.set()
    worker.join(5.0)
    assert finished, "the worker's throttle wait was not bounded"


def test_the_worker_waits_out_a_throttle_set_on_the_real_clock():
    # The RM-854 worker path (real daemon thread): a throttled background job
    # is computed once the interval passes, never dropped.
    calls: list = []
    fbl._set_engine_for_tests((_Snap(), _compute(calls)), inline_worker=False)
    assert fbl.board_for_lc(_arena(5), "arena")["status"] == fbl.STATUS_OK
    first = fbl.board_for_lc(_arena(6), "arena", background=True)
    assert first["status"] == fbl.STATUS_PENDING
    assert fbl._wait_worker_idle_for_tests(fbl.MIN_COMPUTE_INTERVAL_S + 5.0)
    assert fbl.board_for_lc(_arena(6), "arena", background=True)["status"] \
        == fbl.STATUS_OK
    assert len(calls) == 2
