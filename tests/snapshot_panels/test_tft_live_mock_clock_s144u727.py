"""
tests/snapshot_panels/test_tft_live_mock_clock_s144u727.py
S144-U-727: the populated TFT audit fixture names a game clock its stage can
have, so the overlay HUD clock never reads "0:00" beside STAGE 4-2.

MEASURED before the fix (headless Chromium, ?ui_mock=1&mode=tft_live&overlay=1):
web/data/ui_mock/active_match_tft_live.json carried coach game_time_s 0 - the
tft/tft_coach_engine.py default (state.get("game_time_s", 0)) its note kept
because the clock "was not read at 4-2" - and an empty liveclient, so
web/js/lib/overlay_tft.js fmtClock(0) painted the HUD head clock "0:00" and
its screen-reader line "Game clock 0:00" over STAGE 4-2, LEVEL 8, GOLD 57.
Round 4-2 is about twenty minutes into a game; no TFT HUD reads 0:00 there.

The clock now comes from the same recorded game the fixture's vitals came
from (ops/runtime/tft_qa/20261025-070350/QA_REPORT.md, read-only evidence):
LCU EOG gameLength 2097 s puts game clock zero at about 12:03:00 UTC, and the
HUD first showed 4-2 at 12:22:49 UTC (the round-timing table), so the 4-2
read is game_time_s 1189 ("19:49"). The measured Set 18 gameTime -> round
table (tft/tft_state_reader.py _TIME_TO_ROUND_SET18) places 1189 in 4-2.

Ruling recorded with this unit (docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md): the
TFT Active Match subtitle keeps naming the stage, not an elapsed clock - the
stage is the clock a TFT player reads, and the header pill names the elapsed
clock. test_tft_ui_mock_active_match.py already pins the clock-carrying
tft_round row's subtitle without one.
"""
import json
from pathlib import Path

from tft.tft_state_reader import _estimate_round
from tests.snapshot_panels.test_tft_overlay_active_match import _open

_ROOT = Path(__file__).resolve().parents[2]
_UI_MOCK = _ROOT / "web" / "data" / "ui_mock"
_SNAP_FIX = _ROOT / "tests" / "snapshot_panels" / "fixtures"

# The recorded game's read (module docstring): 12:22:49 - 12:03:00 UTC.
_LIVE_CLOCK_S = 1189
_LIVE_CLOCK = "19:49"


def _tft_fixtures() -> list[Path]:
    paths = sorted(_UI_MOCK.glob("active_match_tft*.json"))
    paths += sorted(_SNAP_FIX.glob("tft*.json"))
    assert len(paths) >= 4, paths  # an empty glob must not pass
    return paths


def _stage(coach: dict) -> tuple[int, int] | None:
    s, r = coach.get("stage"), coach.get("round")
    if isinstance(s, int) and isinstance(r, int):
        return (s, r)
    return None


def test_tft_live_fixture_clock_is_the_recorded_4_2_read():
    coach = json.loads(
        (_UI_MOCK / "active_match_tft_live.json").read_text(encoding="utf-8")
    )["coach"]
    assert coach["stage_round"] == "4-2"
    assert coach["game_time_s"] == _LIVE_CLOCK_S
    # Set 18 is the set the recorded game ran (its QA report, section 2).
    assert _estimate_round(coach["game_time_s"], 18) == (4, 2)


def test_no_tft_fixture_pairs_a_zero_clock_with_a_later_stage():
    """A clock of 0 beside a stage past 1-1 is the engine's unread default,
    not a clock: every TFT fixture that names a later stage names a clock
    above 0 on whichever of coach / liveclient carries one."""
    checked = 0
    for path in _tft_fixtures():
        data = json.loads(path.read_text(encoding="utf-8"))
        coach = data.get("coach") or {}
        stage = _stage(coach)
        if stage is None or stage <= (1, 1):
            continue
        for block in (coach, data.get("liveclient") or {}):
            if "game_time_s" in block:
                checked += 1
                assert block["game_time_s"] > 0, (path.name, stage, block["game_time_s"])
    assert checked >= 2, checked  # tft_live and tft_round at least


def test_overlay_hud_clock_reads_the_fixture_clock_not_zero(
    mock_server, pw_browser
):
    ctx, page, errors = _open(pw_browser, mock_server, "tft_live")
    try:
        got = page.evaluate(
            "() => { const h = document.getElementById('ovt-hud');"
            " return [h.querySelector('.ovt-time').textContent,"
            " h.querySelector('.ovt-head > .ovt-sr').textContent,"
            " h.querySelector('.ovt-cell[data-k=\"stage\"] .ovt-val').textContent]; }"
        )
        assert got[0] == _LIVE_CLOCK, got
        assert got[1].endswith(" " + _LIVE_CLOCK), got
        assert got[2] == "4-2", got
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
