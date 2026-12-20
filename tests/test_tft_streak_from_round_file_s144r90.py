"""S144-R-90: the TFT coach prompt states a real streak, or says it is unknown.

Every standalone read said ``Streak: NEUTRAL  Rounds won/lost: 0/0``: the reader
took the streak from ``scores``, which the standalone source fills with zeros.
The local player's health at each observed round start (the per-round file) gives
the outcome of the round before it: a drop is a loss, no drop a win.

PvE and carousel rounds are not scored. Nor is the extra write the client makes
when a player is eliminated: it lands 25-40 s after the round start (two recorded
s136 games), where two starts of a PvP round were never closer than 47 s.
"""
from __future__ import annotations

import threading

import pytest

from tft import tft_coach_engine as eng
from tft import tft_set
from tft import tft_standalone
from tft import tft_state_reader as tsr

GAME = "1000000913"
ROWS = {f"{s}-{r}": ms for ms, s, r in tsr._TIME_TO_ROUND_SET18}


@pytest.fixture(autouse=True)
def _set18(monkeypatch):
    monkeypatch.setenv(tft_set.ENV_PIN, "18")
    tft_set.clear_live_set()
    monkeypatch.setattr(eng, "_live_data", dict)
    yield
    tft_set.clear_live_set()


def _reader():
    rdr = object.__new__(tsr.TftStateReader)  # skip __init__ (OCR thread)
    rdr._my_name = ""
    rdr._last_level = 1
    rdr._confirmed_stage = 1
    rdr._confirmed_round = 1
    rdr._ocr_cache = {}
    rdr._ocr_lock = threading.Lock()
    return rdr


def _raw(start, hp, *, game=GAME, opening=False, age=5.0, local=0):
    """One standalone read ``age`` s after a per-round write at ``start``."""
    players = []
    for i, h in enumerate(hp):
        row = {"summonerName": (tft_standalone.LOCAL_NAME if i == local
                                else f"opponent-{i}"),
               "isDead": h is not None and h <= 0,
               "scores": {"kills": 0, "deaths": 0}, "items": []}
        if h is not None:
            row["health"] = h
        players.append(row)
    return {
        "gameData": {"gameMode": "TFT", "gameTime": start + age, "queueId": 1090},
        "activePlayer": {"summonerName": tft_standalone.LOCAL_NAME},
        "allPlayers": players,
        "events": {"Events": []},
        "rc_source": tft_standalone.SOURCE_TAG,
        "rc_standalone": {"eog": True, "game_id": game, "game_length_s": start,
                          "eog_age_s": age, "local": {}, "opening": opening},
    }


def _line(state):
    rows = [ln for ln in eng._build_prompt(state).splitlines()
            if ln.startswith("Streak:")]
    assert len(rows) == 1, rows
    assert tsr.TftStateReader.to_tft_snapshot(state) is not None
    return rows[0]


def _seen(state):
    """(streak_known, streak, rounds won, rounds lost) of a state."""
    return (state["streak_known"], state["streak"], state["kills"], state["deaths"])


UNKNOWN = (False, 0, 0, 0)


def _play(rdr, rounds, **kw):
    """Feed (start, healths) rows, each polled twice as the live loop does."""
    out = []
    for start, hp in rounds:
        rdr._parse(_raw(start, hp, **kw))
        out.append(rdr._parse(_raw(start, hp, age=9.0, **kw)))
    return out


# the row's ground truth (d): six starts 600..950 s, a five-round loss run. The
# second player loses every round too, so no round can read as PvE.
DROPS = [(600.0 + 70 * i, (h, 90 - i, 80)) for i, h in
         enumerate((100, 92, 84, 75, 66, 55))]


def _from(label, outcomes, *, hp=100, gap=70.0):
    """Starts from ``label``: each outcome is the local health change."""
    t, others, rows = float(ROWS[label]), 90, [(float(ROWS[label]), (hp, 90, 80))]
    for delta in outcomes:
        t, hp, others = t + gap, hp + delta, others - 3
        rows.append((t, (hp, others, 80)))
    return rows


# -- (i) unknown until a round has been scored ------------------------------------

def test_before_any_round_file_the_streak_is_unknown():
    raw = _raw(0.0, ())
    raw["rc_standalone"].update(eog=False, game_length_s=None)
    state = _reader()._parse(raw)
    assert _seen(state) == UNKNOWN
    assert _line(state) == "Streak: unknown"


def test_one_round_start_scores_nothing():
    state = _play(_reader(), DROPS[:1])[-1]
    assert _seen(state) == UNKNOWN
    assert _line(state) == "Streak: unknown"


def test_a_live_client_read_is_unknown_not_a_difference():
    raw = {"activePlayer": {"summonerName": "Me", "level": 5},
           "allPlayers": [{"summonerName": "Me", "items": [],
                           "scores": {"kills": 5, "deaths": 2}}],
           "gameData": {"gameMode": "TFT", "gameTime": 700.0, "mapNumber": 22}}
    state = _reader()._parse(raw)
    assert (state["streak_known"], state["streak"]) == (False, 0)
    assert _line(state) == "Streak: unknown"


def test_a_state_that_says_nothing_about_the_streak_is_unknown():
    assert "Streak: unknown" in eng._build_prompt({"stage": 3, "round": 2, "streak": 4})


# -- (ii) / (iii) the run ------------------------------------------------------------

def test_five_drops_read_as_a_five_round_loss_streak():
    rdr = _reader()
    states = _play(rdr, DROPS)
    assert [s["streak"] for s in states] == [0, -1, -2, -3, -4, -5]
    assert _seen(states[-1]) == (True, -5, 0, 5)
    assert _line(states[-1]) == "Streak: LOSS-5  Rounds won/lost: 0/5"


def test_no_drop_is_a_win_and_a_win_after_losses_starts_a_new_run():
    states = _play(_reader(), _from("3-1", (-8, -8, 0)))
    assert _seen(states[-1]) == (True, 1, 1, 2)
    assert _line(states[-1]) == "Streak: WIN+1  Rounds won/lost: 1/2"


def test_a_loss_after_wins_starts_a_new_run():
    states = _play(_reader(), _from("3-1", (0, 0, -8)))
    assert [s["streak"] for s in states] == [0, 1, 2, -1]


def test_the_local_row_is_scored_not_the_first_row():
    rdr = _reader()
    state = _play(rdr, [(700.0, (90, 80, 70)), (770.0, (80, 80, 70))], local=2)[-1]
    assert _seen(state) == (True, 1, 1, 0)


# -- (iv) PvE and carousel rounds -----------------------------------------------------

def test_a_pve_round_between_two_pvp_rounds_leaves_the_run_alone():
    rounds = _from("2-5", (-5, -5))  # starts of 2-5, 2-6, 2-7
    t, (hp, other, _) = rounds[-1]
    rounds += [(t + 60, (hp, other, 80)),             # 2-7, everyone held
               (t + 130, (hp - 6, other - 3, 80))]    # 3-1, lost
    states = _play(_reader(), rounds)
    assert [s["stage_round"] for s in states] == ["2-5", "2-6", "2-7", "3-1", "3-2"]
    assert [s["streak"] for s in states] == [0, -1, -2, -2, -3]


def test_losing_to_the_pve_round_is_not_a_loss():
    states = _play(_reader(), _from("2-5", (-5, -5, -4, -6)))
    assert [s["stage_round"] for s in states] == ["2-5", "2-6", "2-7", "3-1", "3-2"]
    assert [s["streak"] for s in states] == [0, -1, -2, -2, -3]


def test_a_round_nobody_lost_is_pve_even_when_a_player_healed():
    """s136 game 2, 697 -> 753 s: one health rose by 2 and none fell."""
    rounds = [(700.0, (96, 85, 70)), (760.0, (96, 87, 70))]
    assert _seen(_play(_reader(), rounds)[-1]) == UNKNOWN


def test_the_opening_rounds_are_not_scored():
    rdr = _reader()
    rdr._parse(_raw(65.0, (None, None, None), opening=True))
    full = (100, 100, 100)
    states = _play(rdr, [(108.0, full), (150.0, full), (217.0, full), (298.0, full),
                         (375.0, (96, 100, 100))])
    assert [s["streak_known"] for s in states] == [False] * 4 + [True]
    assert states[-1]["streak"] == -1


# -- the extra write on an elimination --------------------------------------------------

def test_an_elimination_write_is_not_a_round():
    """s136 game 1, 1460 / 1490 / 1507 s in shape: the write at +30 s carries
    the newly dead player, and the local health has not moved yet."""
    rdr = _reader()
    _play(rdr, [(1300.0, (50, 8, 70)), (1370.0, (40, 8, 60))])
    mid = _play(rdr, [(1400.0, (40, 0, 60))])[-1]
    assert _seen(mid) == (True, -1, 0, 1)
    done = _play(rdr, [(1435.0, (28, 0, 60))])[-1]
    assert _seen(done) == (True, -2, 0, 2)


def test_a_loss_split_by_an_elimination_write_counts_once():
    """s136 game 2, 1603 / 1628 / 1667 s: local health 36, 33, 26, one loss."""
    rdr = _reader()
    _play(rdr, [(1533.0, (50, 16, 70)), (1603.0, (36, 4, 70)),
                (1628.0, (33, 0, 70))])
    assert _seen(_play(rdr, [(1667.0, (26, 0, 70))])[-1]) == (True, -2, 0, 2)


def test_two_eliminations_in_one_round_are_both_skipped():
    rdr = _reader()
    _play(rdr, [(1300.0, (50, 8, 9, 70)), (1370.0, (40, 8, 9, 70)),
                (1395.0, (40, 0, 9, 70)), (1405.0, (40, 0, 0, 70))])
    assert _seen(_play(rdr, [(1440.0, (40, 0, 0, 60))])[-1]) == (True, 1, 1, 1)


def test_an_elimination_write_does_not_move_the_round():
    rdr = _reader()
    first = _play(rdr, [(float(ROWS["5-1"]), (50, 8, 70))])[-1]
    mid = _play(rdr, [(ROWS["5-1"] + 30.0, (50, 0, 70))])[-1]
    after = _play(rdr, [(ROWS["5-1"] + 65.0, (50, 0, 60))])[-1]
    assert [s["stage_round"] for s in (first, mid, after)] == ["5-1", "5-1", "5-2"]


def test_a_player_first_seen_dead_at_the_next_start_is_a_normal_round():
    rdr = _reader()
    _play(rdr, [(1300.0, (50, 8, 70)), (1370.0, (50, 0, 60))])
    assert _seen(rdr._parse(_raw(1370.0, (50, 0, 60)))) == (True, 1, 1, 0)


def test_joining_on_an_elimination_write_scores_no_half_round():
    """The first write RC sees may be mid-round: the next start is then less
    than a PvP round away, so what that round was is not knowable."""
    rdr = _reader()
    t = float(ROWS["5-1"])  # 5-1 and 5-2, both PvP
    rounds = [(t, (40, 0, 60)), (t + 35, (30, 0, 50))]
    assert _seen(_play(rdr, rounds)[-1]) == UNKNOWN
    # ... and that start is where the count begins: 30 held, not 40 lost
    assert _seen(_play(rdr, [(t + 100, (30, 0, 40))])[-1]) == (True, 1, 1, 0)


# -- (v) / (vi) when it cannot tell ------------------------------------------------------

def test_missed_rounds_reset_to_unknown():
    rdr = _reader()
    assert _play(rdr, DROPS)[-1]["streak_known"] is True
    late = DROPS[-1][0] + tsr._MISSED_GAP_S + 1
    assert _seen(_play(rdr, [(late, (30, 60, 80))])[-1]) == UNKNOWN
    assert _seen(_play(rdr, [(late + 70, (20, 50, 80))])[-1]) == (True, -1, 0, 1)


def test_a_round_file_gone_stale_stops_naming_a_streak():
    rdr = _reader()
    _play(rdr, DROPS)
    state = rdr._parse(_raw(*DROPS[-1], age=tsr._MISSED_GAP_S + 1))
    assert _seen(state) == UNKNOWN


def test_a_new_game_resets_to_unknown():
    rdr = _reader()
    _play(rdr, DROPS)
    start = DROPS[-1][0] + 70
    assert _seen(_play(rdr, [(start, (50, 60, 80))], game="1000000914")[-1]) == UNKNOWN


def test_a_new_games_first_write_is_never_an_elimination_write():
    """The new game's clock may sit seconds after the old one's last start."""
    rdr = _reader()
    _play(rdr, [(1300.0, (50, 8, 70))])
    _play(rdr, [(1330.0, (90, 0, 70)), (1400.0, (80, 0, 60))], game="1000000914")
    state = rdr._parse(_raw(1400.0, (80, 0, 60), game="1000000914"))
    assert _seen(state) == (True, -1, 0, 1)


@pytest.mark.parametrize("healths", [(50, 60, 80), (50, 0, 80)])
def test_a_clock_that_goes_back_resets_to_unknown(healths):
    rdr = _reader()
    _play(rdr, DROPS)  # ends at the start of 3-7, a PvE round
    assert _seen(_play(rdr, [(DROPS[-1][0] - 50, healths)])[-1]) == UNKNOWN


def test_a_new_game_before_its_first_write_is_unknown():
    rdr = _reader()
    _play(rdr, DROPS)
    raw = _raw(20.0, (), game="1000000914")
    raw["rc_standalone"].update(eog=False, game_length_s=None)
    assert _seen(rdr._parse(raw)) == UNKNOWN


def test_one_unread_poll_of_the_same_game_keeps_the_streak():
    rdr = _reader()
    _play(rdr, DROPS)
    raw = _raw(*DROPS[-1])
    raw["rc_standalone"].update(eog=False, game_length_s=None)
    assert _seen(rdr._parse(raw)) == (True, -5, 0, 5)


def test_the_opening_placeholder_write_resets_to_unknown():
    rdr = _reader()
    _play(rdr, DROPS)
    start = DROPS[-1][0] + 70
    state = rdr._parse(_raw(start, (None, None, None), opening=True))
    assert _seen(state) == UNKNOWN


def test_an_unread_local_health_resets_to_unknown():
    rdr = _reader()
    _play(rdr, DROPS[:-1])  # the last start here is 3-6, a PvP round
    start = DROPS[-2][0]
    assert _seen(_play(rdr, [(start + 70, (None, 60, 80))])[-1]) == UNKNOWN
    # 3-7 (PvE) is not scored; 4-1 is, from the health read at its start
    assert _seen(_play(rdr, [(start + 140, (40, 50, 80))])[-1]) == UNKNOWN
    assert _seen(_play(rdr, [(start + 210, (30, 40, 80))])[-1]) == (True, -1, 0, 1)


def test_an_unread_health_at_the_start_of_a_pvp_round_leaves_it_unscored():
    rdr = _reader()
    _play(rdr, _from("3-1", (-8,)) + [(ROWS["3-1"] + 140.0, (None, 80, 80))])
    start = ROWS["3-1"] + 250.0
    assert _seen(_play(rdr, [(start, (70, 70, 80))])[-1]) == UNKNOWN


def test_an_eliminated_player_wins_nothing_more():
    rdr = _reader()
    states = _play(rdr, _from("5-1", (-8, -92, 0)))
    assert [_seen(s) for s in states[-2:]] == [(True, -2, 0, 2)] * 2


def test_a_set_without_a_known_pve_round_never_names_a_streak(monkeypatch):
    neutral = tsr.RoundSchedule(18, tsr.SCHEDULE_NEUTRAL, {}, frozenset(),
                                frozenset(), {})
    monkeypatch.setattr(tsr, "round_schedule", lambda *a, **k: neutral)
    state = _play(_reader(), DROPS)[-1]
    assert _seen(state) == UNKNOWN
    assert _line(state) == "Streak: unknown"


def test_another_sets_game_never_names_a_streak(monkeypatch):
    monkeypatch.setattr(tft_set, "resolve_set", lambda *a, **k: 17)
    assert _seen(_play(_reader(), DROPS)[-1]) == UNKNOWN
