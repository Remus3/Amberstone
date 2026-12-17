"""
tests/snapshot_panels/test_overlay_tft_screen_read_source_s144u809.py
S144-U-809: the overlay TFT Vitals source tag never calls a screen read
"ROUND FEED". The overlay twin of S144-U-808 (the Active Match status line).

MEASURED (headless Chromium, the live TFT overlay route ?overlay=1, this
lane, before the fix): the recorded s136 run ops/runtime/tft_qa/
20261025-162857 opens with rows 0-4 (game clock 0:03 to 1:28) of one shape -
the standalone TFT client, no per-round file yet (liveclient carries no
as_of, hp or standing), the coach's stage / level / health / gold read from
the screen, and the served provenance block coach.tft_live = {source
tft_standalone, live_api false, eog false, line "TFT standalone client: live
data unavailable - vision only."}. The vitals head painted "ROUND FEED"
beside "HP 100 / STAGE 1-3 / LEVEL 1 / GOLD 0": web/js/lib/overlay_tft.js
tftOverlayModel keyed the tag on liveclient.source alone, so the overlay
said the vitals came from the round file while the server said there was
none. The fix reads the same served block the dashboard does: vision-only
with no round file and no as-of clock reads "SCREEN READ"; the first round
file (row 5, eog true, as of 1:38) reads "ROUND FEED" as before.

Also pinned: the longer tag fits the vitals head (nowrap flex row) without
clipping or meeting the clock, and the widget box is the same for both tags
(no reflow) at 1920x1080 and 2560x1440 ovscale 1.33.

The payload is recorded row 4 (coach and liveclient as served) with every
identifier dropped (RM-906); health / lcu are the sentinel fixture's.
"""
import copy

from tests.snapshot_panels.test_overlay_tft_view import _fixture, _open, _wait_tft

_VISION_ONLY = {
    "source": "tft_standalone", "live_api": False, "eog": False,
    "line": "TFT standalone client: live data unavailable - vision only.",
}
_ROUND_FILE = {
    "source": "tft_standalone", "live_api": False, "eog": True,
    "line": ("TFT standalone client: no Live Client API - vision only, "
             "board/HP from the per-round stats file."),
}
_AS_OF = {"game_s": 98, "clock": "1:38", "age_s": 8.1, "basis": "combat_start"}

_VIEWS = (((1920, 1080), "?overlay=1"), ((2560, 1440), "?overlay=1&ovscale=1.33"))


def _row4() -> dict:
    base = _fixture("tft_overlay_sentinel")
    return {
        "mode_key": "tft",
        "health": copy.deepcopy(base["health"]),
        "lcu": copy.deepcopy(base["lcu"]),
        "liveclient": {"game_mode": "TFT", "source": "tft_standalone",
                       "live_api": False, "game_time_s": 88.4,
                       "game_time": "1:28"},
        "coach": {
            "mode": "tft", "game_time_s": 83.8, "stage": 1, "round": 3,
            "level": 1, "gold": 0, "health": 100, "stage_round": "1-3",
            "game_time": "1:28", "board_str": "", "bench_str": "",
            "tft_live": dict(_VISION_ONLY),
        },
    }


def _row5() -> dict:
    s = _row4()
    s["liveclient"].update({"game_time_s": 106.1, "game_time": "1:46",
                            "hp": None, "standing": None, "board_size": 0,
                            "players_alive": None, "as_of": dict(_AS_OF)})
    s["coach"].update({"stage_round": "1-4", "tft_as_of": dict(_AS_OF),
                       "tft_live": dict(_ROUND_FILE)})
    return s


_READ = """() => {
  const z = parseFloat(getComputedStyle(document.body).zoom) || 1;
  const h = document.getElementById('ovt-hud');
  const head = h.querySelector('.ovt-head');
  const src = head.querySelector('.ovt-src');
  const clock = head.querySelector('.ovt-time');
  const box = (e) => { const r = e.getBoundingClientRect();
    return [r.left / z, r.top / z, r.width / z, r.height / z]; };
  const vals = {};
  for (const c of h.querySelectorAll('.ovt-cell')) {
    vals[c.dataset.k] = c.querySelector('.ovt-val').textContent;
  }
  return {
    src: src.textContent, clock: clock.textContent,
    srcBox: box(src), clockBox: box(clock), hud: box(h),
    headFits: head.scrollWidth <= head.clientWidth + 1,
    srcFits: src.scrollWidth <= src.clientWidth + 1,
    vals,
  };
}"""


def _read(pw_browser, mock_server, data, vp, query):
    ctx, page, errors = _open(pw_browser, mock_server, data, viewport=vp, query=query)
    try:
        _wait_tft(page)
        page.wait_for_function(
            "() => (document.querySelector('#ovt-hud .ovt-src') || {}).textContent !== ''",
            timeout=15_000,
        )
        got = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    return got


def test_recorded_game_start_screen_read_is_not_a_round_feed(mock_server, pw_browser):
    for vp, query in _VIEWS:
        got = _read(pw_browser, mock_server, _row4(), vp, query)
        assert got["src"] == "SCREEN READ", (vp, got["src"])
        assert got["clock"] == "1:28", (vp, got["clock"])
        assert got["vals"] == {"hp": "100", "place": "-", "alive": "-",
                               "stage": "1-3", "level": "1", "gold": "0"}, (vp, got["vals"])
        # The longer tag fits its head: no clipped head, and the tag ends
        # before the clock starts.
        assert got["headFits"] and got["srcFits"], (vp, got)
        src_right = got["srcBox"][0] + got["srcBox"][2]
        assert src_right <= got["clockBox"][0] + 0.5, (vp, got["srcBox"], got["clockBox"])


def test_first_round_file_keeps_round_feed_and_the_same_box(mock_server, pw_browser):
    for vp, query in _VIEWS:
        screen = _read(pw_browser, mock_server, _row4(), vp, query)
        feed = _read(pw_browser, mock_server, _row5(), vp, query)
        assert feed["src"] == "ROUND FEED", (vp, feed["src"])
        assert feed["vals"]["stage"] == "1-4", (vp, feed["vals"])
        # No reflow: the source tag changing words moves no widget edge.
        assert [round(v, 1) for v in screen["hud"]] == [round(v, 1) for v in feed["hud"]], (
            vp, screen["hud"], feed["hud"])
