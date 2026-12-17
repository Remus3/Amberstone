"""
tests/test_pgr_kp_standout_band_s144u927.py
The Post Game Review "High team-fight participation" standout never
contradicts the page's own KP benchmark band (session 144, lane uiux,
S144-U-927).

THE DEFECT. dashboard/builders_last_match.py _compute_quick_review puts
"High team-fight participation (<kp>% KP)" in the "What went right" column
at KP >= 70 in every mode. The same payload's carry_normalized.kp_pct block
(built by _carry_normalized from data/coach_reference/carry_benchmarks.json)
bands that KP against its own mode's corpus, and the page paints the band
under the KP stat (web/js/panels/last_match.js _setBenchSub, #lm-kp-bench).
The ARAM corpus p75 is 73.0 to 77.1 by duration bucket (ARAM|all p50 68.2),
so an ARAM game at 70 to 77 percent KP painted "AVG - p50 69" under the
stat and "High team-fight participation" in the column. Measured read-only
over data/match_history.db on 2026-12-16: 15 of the 35 benchmarked ARAM
games at KP >= 70 painted that contradiction.

THE FIX. The standout keeps its 70 floor and also needs the payload's own
band not to read "avg" or "low". Every SR benchmark p75 is below 70, so an
SR game is never vetoed (pinned below against the tracked benchmark file);
a game with no band (no benchmark resolved) keeps the 70 line; ARAM
Mayhem is banded against the ARAM corpus since S144-U-928. When the band
vetoes a KP at or above 70, the "No standout positives" note names the
benchmark check it ran, so it never reads as a KP >= 70 miss for a game at
74.
"""
import json
import math
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BENCH = ROOT / "data" / "coach_reference" / "carry_benchmarks.json"
MOCKS = ROOT / "web" / "data" / "ui_mock"
STANDOUT = "High team-fight participation"
FILLER = "No standout positives this match"
SR_WHY = ("None of the v1 thresholds tripped (S/A grade, KDA>=3, "
          "CS/min>=8, KP>=70%, or 10+ kills with <=5 deaths).")


def _row(mode, kp, band=None, p75=None, quiet=True):
    # quiet: 2/6/3 = KDA 0.83, grade C, 2 kills - no other right-column
    # check trips, so the column holds the KP line or the filler.
    if quiet:
        stats = {"kills": 2, "deaths": 6, "assists": 3, "grade": "C"}
    else:
        stats = {"kills": 12, "deaths": 4, "assists": 22, "grade": "S"}
    row = {"mode": mode, "cs": 100, "cs_per_min": 5.0, "kp_pct": kp,
           **stats}
    if band is not None or p75 is not None:
        row["carry_normalized"] = {
            "bench_key": "ARAM|short",
            "kp_pct": {"value": kp, "p25": 60.5, "p50": 68.8, "p75": p75,
                       "n": 12274, "band": band},
        }
    return row


def _right(row):
    from dashboard.builders_last_match import _compute_quick_review
    return _compute_quick_review(row, [])["right"]


def _texts(row):
    return [r["text"] for r in _right(row)]


def _has_standout(row):
    return any(t.startswith(STANDOUT) for t in _texts(row))


# -- the veto --------------------------------------------------------------

@pytest.mark.parametrize("kp", [70.0, 74.0, 77.1])
@pytest.mark.parametrize("band", ["avg", "low"])
def test_a_kp_the_page_bands_below_high_is_never_a_standout(kp, band):
    assert not _has_standout(_row("ARAM", kp, band=band, p75=77.1))


@pytest.mark.parametrize("quiet", [True, False])
def test_the_veto_holds_beside_other_standouts(quiet):
    texts = _texts(_row("ARAM", 74.0, band="avg", p75=77.1, quiet=quiet))
    assert not any(t.startswith(STANDOUT) for t in texts), texts
    if not quiet:
        assert texts[0].startswith("Top-tier performance"), texts


# -- controls: the line still trips where the page agrees ------------------

def test_an_aram_kp_the_page_bands_high_is_a_standout():
    right = _right(_row("ARAM", 85.0, band="high", p75=77.1))
    assert [r["text"] for r in right] == [f"{STANDOUT} (85% KP)"], right
    assert right[0]["why"] == (
        "You took part in 85% of team kills - strong presence in "
        "skirmishes / objective fights."), right


@pytest.mark.parametrize("mode", ["ARAM", "SR", "ARENA", "BRAWL", ""])
def test_no_band_keeps_the_70_line(mode):
    # Every row with no benchmark carries band None: nothing on the page
    # contradicts the 70 line (ARAM Mayhem is banded since S144-U-928).
    assert _has_standout(_row(mode, 72.0))
    assert _has_standout(_row(mode, 72.0, band=None, p75=None))
    assert not _has_standout(_row(mode, 69.9))


def test_an_sr_row_is_unchanged():
    # SR at 72 with its role band high: the line and its why are the
    # pre-change bytes.
    right = _right(_row("SR", 72.0, band="high", p75=61.1))
    assert [r["text"] for r in right] == [f"{STANDOUT} (72% KP)"], right
    assert right[0]["why"] == (
        "You took part in 72% of team kills - strong presence in "
        "skirmishes / objective fights."), right


def test_the_floor_stays_70_even_when_the_band_reads_high():
    # Brawl (URF bench p75 54.4) at 60: HIGH under the stat, but below the
    # 70 floor - not a standout, as before.
    assert not _has_standout(_row("BRAWL", 60.0, band="high", p75=54.4))


# -- the filler note names the check that ran ------------------------------

def test_a_vetoed_kp_filler_note_names_the_benchmark_check():
    right = _right(_row("ARAM", 74.0, band="avg", p75=77.1))
    assert [r["text"] for r in right] == [FILLER], right
    why = right[0]["why"]
    assert "KP>=70% and above its p75 of 77.1%" in why, why
    assert "CS/min" not in why, why
    assert why.isascii(), why


def test_an_sr_filler_note_is_byte_for_byte_unchanged():
    right = _right(_row("SR", 40.0, band="low", p75=57.9))
    assert [r["text"] for r in right] == [FILLER], right
    assert right[0]["why"] == SR_WHY, right


def test_a_kp_below_70_keeps_the_plain_kp_check_in_the_note():
    # Below the floor the KP check failed on 70 alone; the band clause is
    # only named when the band is what vetoed the game.
    why = _right(_row("ARAM", 60.0, band="avg", p75=77.1))[0]["why"]
    assert "KP>=70%" in why and "p75" not in why, why


# -- adversarial payload shapes --------------------------------------------

@pytest.mark.parametrize("cn", [
    None, "high", [], {}, {"kp_pct": None}, {"kp_pct": "avg"},
    {"kp_pct": {"band": "AVG"}}, {"kp_pct": {"band": 1}},
    {"kp_pct": {"band": None, "p75": 77.1}},
])
def test_an_unreadable_band_keeps_the_70_line(cn):
    row = _row("ARAM", 72.0)
    row["carry_normalized"] = cn
    assert _has_standout(row)


@pytest.mark.parametrize("p75", [None, "77", True, float("nan"),
                                 float("inf")])
def test_a_vetoed_note_with_an_unreadable_p75_still_reads(p75):
    row = _row("ARAM", 74.0, band="avg", p75=p75)
    right = _right(row)
    assert [r["text"] for r in right] == [FILLER], right
    why = right[0]["why"]
    head = "None of the v1 thresholds tripped ("
    assert why.startswith(head), why
    checks = why[len(head):]
    assert "KP>=70% and above its benchmark p75," in checks, why
    for junk in ("None", "nan", "inf", "True", "77"):
        assert junk not in checks, why


# -- the tracked benchmark keeps SR out of the veto ------------------------

SR_GROUPS = ("CLASSIC", "TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY")


def test_every_sr_benchmark_p75_is_below_the_70_floor():
    groups = json.loads(BENCH.read_text(encoding="utf-8"))["groups"]
    seen = 0
    for key, grp in groups.items():
        if key.split("|")[0] not in SR_GROUPS:
            continue
        p75 = grp["metrics"]["kp_pct"]["p75"]
        assert math.isfinite(p75) and p75 < 70, (key, p75)
        seen += 1
    assert seen >= len(SR_GROUPS), seen


def test_the_aram_benchmark_p75_is_above_the_70_floor():
    # The premise of the defect: an ARAM KP in [70, p75] bands AVG.
    groups = json.loads(BENCH.read_text(encoding="utf-8"))["groups"]
    p75s = [g["metrics"]["kp_pct"]["p75"] for k, g in groups.items()
            if k.split("|")[0] == "ARAM"]
    assert p75s and min(p75s) > 70, p75s


# -- the shipped mocks agree with the producer -----------------------------

@pytest.mark.parametrize("mode", ["aram", "arena", "brawl", "mayhem", "sr"])
def test_no_shipped_mock_paints_a_standout_its_band_contradicts(mode):
    fx = json.loads((MOCKS / f"last_match_{mode}.json").read_text(
        encoding="utf-8"))
    m = fx["match"]
    texts = [r["text"] for r in fx["quick_review"]["right"]]
    band = ((m.get("carry_normalized") or {}).get("kp_pct") or {}).get(
        "band")
    if band in ("avg", "low"):
        assert not any(t.startswith(STANDOUT) for t in texts), texts
    assert texts == _texts(m), (texts, _texts(m))
