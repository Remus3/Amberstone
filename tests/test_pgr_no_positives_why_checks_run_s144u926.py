"""
tests/test_pgr_no_positives_why_checks_run_s144u926.py
The Post Game Review "No standout positives this match" hover note lists
only the checks that ran on this game (session 144, lane uiux, S144-U-926).

THE DEFECT. dashboard/builders_last_match.py _compute_quick_review sends ONE
why for the empty "What went right" column in every mode: "None of the v1
thresholds tripped (S/A grade, KDA>=3, CS/min>=8, KP>=70%, or 10+ kills
with <=5 deaths)." The CS/min>=8 check only runs on a store row whose mode
is SR (the same function's `current.get("mode") == "SR"` gate), so an ARAM,
ARAM Mayhem, Arena or Brawl (URF / One for All / ARURF) game's note claims a
farm check that never ran: an ARAM game at 9.5 CS/min shows "CS/min>=8" in
the list of thresholds it missed. The KP>=70% check likewise only runs when
the row carries a numeric kp_pct. The shipped ?ui_mock=1 Brawl and ARAM
Mayhem Post Game Review fixtures paint the wrong note.

THE FIX. The note is built from the checks the column ran: S/A grade and
KDA>=3 always, CS/min>=8 only for an SR row, KP>=70% only with a numeric
kp_pct, and the 10+ kills line always. An SR row with a KP value keeps the
original sentence byte for byte (control). No threshold moves.
"""
import pytest

FILLER = "No standout positives this match"
SR_WHY = ("None of the v1 thresholds tripped (S/A grade, KDA>=3, "
          "CS/min>=8, KP>=70%, or 10+ kills with <=5 deaths).")


def _row(mode, cspm=5.0, kp=40.0):
    # 2/6/3 = KDA 0.83, grade C, 2 kills: no right-column check trips
    # except the one under test.
    return {"mode": mode, "kills": 2, "deaths": 6, "assists": 3,
            "cs": 100, "cs_per_min": cspm, "grade": "C", "kp_pct": kp}


def _right(row):
    from dashboard.builders_last_match import _compute_quick_review
    return _compute_quick_review(row, [])["right"]


def _filler_why(row):
    right = _right(row)
    assert [r["text"] for r in right] == [FILLER], right
    return right[0]["why"]


def test_sr_row_keeps_the_original_note_byte_for_byte():
    assert _filler_why(_row("SR")) == SR_WHY


def test_sr_row_still_runs_the_farm_check():
    # Control: the CS/min>=8 check is real on SR, so the note may name it.
    right = _right(_row("SR", cspm=9.5))
    assert [r["text"] for r in right] == ["Solid farm (9.5 CS/min)"], right


@pytest.mark.parametrize("mode", ["ARAM", "ARENA", "BRAWL", "", None])
def test_non_sr_note_never_names_the_farm_check(mode):
    why = _filler_why(_row(mode))
    assert "CS/min" not in why, why
    assert why == ("None of the v1 thresholds tripped (S/A grade, KDA>=3, "
                   "KP>=70%, or 10+ kills with <=5 deaths)."), why


@pytest.mark.parametrize("mode", ["ARAM", "ARENA", "BRAWL"])
def test_non_sr_game_with_high_farm_still_reads_the_filler_without_cs(mode):
    # The farm check never ran, so 9.5 CS/min neither trips a row nor is
    # listed as a threshold the game missed.
    why = _filler_why(_row(mode, cspm=9.5))
    assert "CS/min" not in why, why


@pytest.mark.parametrize("kp", [None, "", "70"])
def test_note_never_names_kp_when_the_row_has_no_numeric_kp(kp):
    why = _filler_why(_row("SR", kp=kp))
    assert "KP" not in why, why
    assert why == ("None of the v1 thresholds tripped (S/A grade, KDA>=3, "
                   "CS/min>=8, or 10+ kills with <=5 deaths)."), why


def test_aram_row_with_no_kp_lists_only_the_always_run_checks():
    why = _filler_why(_row("ARAM", kp=None))
    assert why == ("None of the v1 thresholds tripped (S/A grade, KDA>=3, "
                   "or 10+ kills with <=5 deaths)."), why


@pytest.mark.parametrize("mode", ["SR", "ARAM", "ARENA", "BRAWL"])
def test_kp_check_runs_and_is_named_with_a_numeric_kp(mode):
    # Control: a numeric kp_pct runs the KP>=70% check in every mode.
    assert "KP>=70%" in _filler_why(_row(mode, kp=40.0))
    right = _right(_row(mode, kp=75.0))
    assert [r["text"] for r in right] == [
        "High team-fight participation (75% KP)"], right
