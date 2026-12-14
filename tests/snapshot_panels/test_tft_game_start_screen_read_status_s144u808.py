"""
tests/snapshot_panels/test_tft_game_start_screen_read_status_s144u808.py
S144-U-808: the Active Match TFT status line never calls a screen read "Live".

MEASURED (headless Chromium, 1920x920, this lane, before the fix): the
recorded s136 run ops/runtime/tft_qa/20261025-162857 opens with four rows
(game clock 0:28-1:28) of one shape - the standalone TFT client, no round
file yet, the coach's stage / level / HP / gold read from the screen and the
served provenance block coach.tft_live = {source tft_standalone, live_api
false, eog false, line "TFT standalone client: live data unavailable - vision
only."}. The two recorded runs of the current server shape (20261025-153652
and -162857) open with 1 and 4 such rows (game clock 0:23 to 1:28).
The dashboard painted that state "TFT LIVE DATA / Live": the strip values were
vision reads and the server itself said live data was unavailable. The fix
(web/js/panels/active_match.js _amTftVisionOnly / amLiveFallbackModel) reads
the served block: a vision-only source (live_api false) with no round file
(eog false) and no as-of says "Screen read - board and lobby after the first
round". The round file's as-of line still wins once it lands, and a Live
Client source keeps "Live".

The payload below is recorded row 4 (coach and liveclient as served, the
tft_context and lcu phase as served) with every identifier dropped (RM-906):
no game id, no summoner id, no team context.
"""
import copy
import json

from tests.snapshot_panels.conftest import _WS_STUB

_TICK_MS = 20_000
_HEAD = "#am-call-body [data-am-fallback]"
_SCREEN_READ = "Screen read - board and lobby after the first round"

_VISION_ONLY = {
    "source": "tft_standalone", "live_api": False, "eog": False,
    "line": "TFT standalone client: live data unavailable - vision only.",
}

# Recorded row 4 of run 20261025-162857 (gt 88.4), identifiers dropped.
_ROW4 = {
    "mode_key": "tft",
    "tft_context": {"active": True, "phase": "match", "queue_id": 1090,
                    "source": "standalone"},
    "coach": {
        "mode": "tft", "game_time_s": 83.8, "stage": 1, "round": 3,
        "level": 1, "gold": 0, "health": 100, "stage_round": "1-3",
        "kills": 0, "deaths": 0, "alive_others": None, "items_str": "none",
        "traits_str": "", "board_str": "", "bench_str": "", "shop_str": "",
        "variant": "standard", "partner_hp": None, "action": None,
        "board": "", "econ": "", "rolldown": "", "items": "",
        "god_pick": "", "placement": "", "upgrade": "", "risk": None,
        "game_time": "1:28", "tft_live": _VISION_ONLY,
        "team_context": None, "choices": [], "immediate": None,
        "fight_rule": None,
    },
    "liveclient": {"game_mode": "TFT", "source": "tft_standalone",
                   "live_api": False, "game_time_s": 88.4,
                   "game_time": "1:28"},
    "lcu": {"phase": "InProgress", "game_queue_id": 1090,
            "game_queue_mode": "TFT"},
}


def _open(mock_server, pw_browser, data: dict):
    mock_server._store["data"] = data
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + "/", wait_until="domcontentloaded",
              timeout=15_000)
    page.wait_for_function(
        f"() => document.querySelector({json.dumps(_HEAD)})"
        "?.dataset.amFallback === 'tft'"
        " && document.querySelectorAll('#am-call-body .am-tft-stat').length === 4",
        timeout=_TICK_MS,
    )
    return ctx, page, errors


def _status(page) -> list:
    """[head text, visible] of the fallback status row."""
    head = page.locator(_HEAD)
    return [head.inner_text(), head.is_visible()]


def _cells(page) -> list:
    return page.evaluate(
        "() => [...document.querySelectorAll('#am-call-body .am-tft-stat')]"
        ".map(c => [c.querySelector('.am-tft-stat-label').textContent,"
        " [...c.querySelector('.am-tft-stat-value').childNodes]"
        ".filter(n => !(n.classList && n.classList.contains('am-tft-sr')))"
        ".map(n => n.textContent).join('')])"
    )


def test_recorded_game_start_screen_read_is_not_called_live(mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser, copy.deepcopy(_ROW4))
    try:
        text, visible = _status(page)
        assert visible
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        assert lines == ["TFT LIVE DATA", _SCREEN_READ], lines
        assert _cells(page) == [["STAGE", "1-3"], ["LEVEL", "1"],
                                ["HP", "100"], ["GOLD", "0"]]
        assert page.evaluate(
            "() => document.getElementById('am-sub').innerText"
        ) == "TFT - stage 1-3 - phase InProgress"
        # The status line fits its row: no clipped or wrapped status text
        # at the 1920 baseline.
        fit = page.evaluate(
            f"() => {{ const h = document.querySelector({json.dumps(_HEAD)});"
            " return [h.scrollWidth <= h.clientWidth + 1,"
            " document.documentElement.scrollWidth"
            " <= document.documentElement.clientWidth]; }"
        )
        assert fit == [True, True], fit
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


def test_round_file_as_of_and_live_client_keep_their_lines(mock_server, pw_browser):
    # Recorded row 5 (gt 106.1): the first round file landed (as of 1:38),
    # served eog true - the as-of line wins over the screen-read line.
    row5 = copy.deepcopy(_ROW4)
    row5["coach"]["tft_as_of"] = {"game_s": 98, "clock": "1:38",
                                  "age_s": 8.1, "basis": "combat_start"}
    row5["coach"]["tft_live"] = dict(
        _VISION_ONLY, eog=True,
        line=("TFT standalone client: no Live Client API - vision only, "
              "board/HP from the per-round stats file."))
    # A Live Client source (tft_live_status live_api True) keeps "Live".
    live = copy.deepcopy(_ROW4)
    live["coach"]["tft_live"] = {"source": "live_client", "live_api": True,
                                 "eog": False,
                                 "line": "TFT: Live Client API connected."}
    want = {
        "row5": "Board, HP and placement as of 1:38 (last combat start)",
        "live": "Live",
    }
    for key, data in (("row5", row5), ("live", live)):
        ctx, page, errors = _open(mock_server, pw_browser, data)
        try:
            text, visible = _status(page)
            assert visible
            lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
            assert lines == ["TFT LIVE DATA", want[key]], (key, lines)
        finally:
            page.close()
            ctx.close()
        assert not errors, f"JS errors [{key}]: {errors[:3]}"
