"""
tests/test_pgr_chronic_deaths_family_s144u924.py
The Post Game Review "Deaths above your average" line compares a game with
the operator's own games of the same mode (session 144, lane uiux,
S144-U-924).

THE DEFECT. dashboard/builders_last_match.py _compute_quick_review took the
median deaths over the whole non-TFT history window (the last 20 games of
every mode) and flagged a game 3+ deaths above it. Measured read-only in
data/match_history.db on 2026-12-16 (243 ARAM, 83 SR, 28 ARENA rows; ARAM
median 12 deaths, SR and ARENA median 7): an ARAM game was compared with a
window that holds SR games, an SR game after an ARAM run with an ARAM-heavy
median. Replayed over the store with the 20-game window, the mixed median
flagged 21.5 pct of ARAM games and 8.4 pct of SR games - it over-flagged
ARAM and hid real SR death spikes.

THE FIX. The median reads only the window's games whose store mode word
(SR / ARAM / ARENA / BRAWL) matches this game's, and only when there are
at least 3 of them (the grade-slump line's own floor). Replayed the same
way: ARAM 13.2 pct, SR 16.9 pct, ARENA 3.6 pct. The line and its why name
the mode and the count of games the median came from. A window of one mode
keeps the original median (control).
"""

ABOVE = "Deaths above your"


def _row(mode, deaths, grade="B"):
    return {"mode": mode, "grade": grade, "kills": 3, "deaths": deaths,
            "assists": 5, "cs": 0, "cs_per_min": 0.0}


def _chronic(mode, deaths, history):
    from dashboard.builders_last_match import _compute_quick_review
    qr = _compute_quick_review(_row(mode, deaths), history)
    return [r for r in qr["my_chronic"] if r["text"].startswith(ABOVE)]


def test_an_sr_spike_after_an_aram_run_is_flagged_against_sr_games():
    # 15 ARAM games at 12 deaths and 5 SR games at 6: the mixed median is
    # 12, so 11 SR deaths read as normal; the SR median is 6.
    history = [_row("ARAM", 12)] * 15 + [_row("SR", 6)] * 5
    rows = _chronic("SR", 11, history)
    assert [r["text"] for r in rows] == [
        "Deaths above your SR average (11 vs ~6 median)"]
    why = rows[0]["why"]
    assert "last 5 SR games" in why
    assert "median deaths is 6" in why
    assert "non-TFT" not in why


def test_an_ordinary_aram_game_is_not_flagged_against_sr_games():
    # 14 SR games at 6 deaths and 6 ARAM games at 14: the mixed median is
    # 6, so 16 ARAM deaths tripped; the ARAM median is 14.
    history = [_row("SR", 6)] * 14 + [_row("ARAM", 14)] * 6
    assert _chronic("ARAM", 16, history) == []


def test_an_aram_spike_is_still_flagged_against_aram_games():
    history = [_row("SR", 6)] * 10 + [_row("ARAM", 11)] * 10
    rows = _chronic("ARAM", 16, history)
    assert [r["text"] for r in rows] == [
        "Deaths above your ARAM average (16 vs ~11 median)"]
    assert "last 10 ARAM games" in rows[0]["why"]


def test_fewer_than_three_same_mode_games_draw_no_line():
    history = [_row("ARAM", 12)] * 18 + [_row("SR", 4)] * 2
    assert _chronic("SR", 15, history) == []
    history = [_row("ARAM", 12)] * 17 + [_row("SR", 4)] * 3
    assert [r["text"] for r in _chronic("SR", 15, history)] == [
        "Deaths above your SR average (15 vs ~4 median)"]


def test_the_mode_word_matches_case_and_space_blind():
    history = [_row(" aram ", 8)] * 4
    assert [r["text"] for r in _chronic("ARAM", 13, history)] == [
        "Deaths above your ARAM average (13 vs ~8 median)"]


def test_arena_and_brawl_games_name_their_own_mode():
    arena = _chronic("ARENA", 12, [_row("ARENA", 6)] * 5)
    assert [r["text"] for r in arena] == [
        "Deaths above your Arena average (12 vs ~6 median)"]
    assert "last 5 Arena games" in arena[0]["why"]
    brawl = _chronic("BRAWL", 12, [_row("BRAWL", 6)] * 5)
    assert [r["text"] for r in brawl] == [
        "Deaths above your rotating-mode average (12 vs ~6 median)"]


def test_a_game_with_no_mode_word_draws_no_line():
    history = [_row("SR", 4)] * 20
    assert _chronic("", 15, history) == []
    assert _chronic(None, 15, history) == []


def test_a_one_mode_window_keeps_the_original_median():
    # Control: the same window and game the old code saw give the same
    # median and the same trip decision.
    history = [_row("SR", d) for d in (2, 3, 4, 5, 5, 6, 7, 8, 9, 10)]
    # The old code's median is the upper middle of the sorted list: 6.
    rows = _chronic("SR", 10, history)
    assert [r["text"] for r in rows] == [
        "Deaths above your SR average (10 vs ~6 median)"]
    assert _chronic("SR", 9, history) == []


def test_a_zero_median_still_draws_no_line():
    assert _chronic("SR", 9, [_row("SR", 0)] * 5) == []


def test_other_chronic_lines_still_read_the_whole_window():
    # The grade slump keeps the whole mixed window (it is mode-blind by
    # design); only the deaths median is per mode.
    from dashboard.builders_last_match import _compute_quick_review
    history = ([_row("ARAM", 12, grade="D")] * 10
               + [_row("SR", 6, grade="B")] * 10)
    qr = _compute_quick_review(_row("SR", 5), history)
    assert [r["text"] for r in qr["my_chronic"]] == [
        "Recent grade slump (10/20 at D/F)"]
