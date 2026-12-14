"""
tests/snapshot_panels/test_tft_live_mock_served_liveclient_s144u810.py
S144-U-810: the ?ui_mock=1&mode=tft_live audit page renders the overlay the
way the served envelope does.

web/data/ui_mock/active_match_tft_live.json carried the served vision-only
coach.tft_live block (S144-U-808) beside liveclient {}. The current server
never sends that pair: dashboard/_state_builder.py serves the standalone
summary (tft/tft_standalone.py standalone_liveclient_summary - game_mode,
source tft_standalone, live_api false, game_time_s, game_time) on every TFT
envelope whose coach.tft_live is the standalone block, and every such row of
the 7 recorded s136 runs carries it. The empty block hid the overlay Vitals
source tag (overlay_tft.js keys it on liveclient.source), so the audit page
showed no tag where the live overlay shows "SCREEN READ" (S144-U-809).

MEASURED before the refresh (headless Chromium, 1920x1080, &overlay=1): the
Vitals head read "TFT VITALS" + clock with an empty .ovt-src; after it, the
same head reads "TFT VITALS SCREEN READ 19:49" and nothing else on the page
changes (the dashboard view's text is identical).

Pinned here, at the 1080p design field and the 1440p pseudo-screen: the
populated fixture's tag reads "SCREEN READ", fits its head without clipping
or meeting the clock, the clock and vitals are unchanged; the Unavailable
fixture (?mode=tft, the pre-P0 row, liveclient {}) keeps no tag; the HUD
widget box is the same for both (no reflow).
"""
import pytest

from tests.snapshot_panels.test_tft_overlay_active_match import _SCALES, _open

_READ = """() => {
  const z = parseFloat(getComputedStyle(document.body).zoom) || 1;
  const h = document.getElementById('ovt-hud');
  const head = h.querySelector('.ovt-head');
  const src = head.querySelector('.ovt-src');
  const clock = head.querySelector('.ovt-time');
  const box = (e) => { const r = e.getBoundingClientRect();
    return [r.left / z, r.top / z, r.width / z, r.height / z]; };
  const vals = {};
  for (const c of h.querySelectorAll('.ovt-cell[data-k]')) {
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

_LIVE_VALS = {"hp": "100", "place": "-", "alive": "-",
              "stage": "4-2", "level": "8", "gold": "57"}


def _read(pw_browser, mock_server, mode, scale, wait_src):
    ctx, page, errors = _open(pw_browser, mock_server, mode, scale)
    try:
        if wait_src:
            page.wait_for_function(
                "() => (document.querySelector('#ovt-hud .ovt-src') || {})"
                ".textContent !== ''",
                timeout=15_000,
            )
        got = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [{mode} {scale}]: {errors[:3]}"
    return got


@pytest.mark.parametrize("scale", sorted(_SCALES))
def test_tft_live_mock_overlay_tags_the_screen_read(scale, mock_server, pw_browser):
    live = _read(pw_browser, mock_server, "tft_live", scale, True)
    assert live["src"] == "SCREEN READ", (scale, live["src"])
    assert live["clock"] == "19:49", (scale, live["clock"])
    assert live["vals"] == _LIVE_VALS, (scale, live["vals"])
    assert live["headFits"] and live["srcFits"], (scale, live)
    src_right = live["srcBox"][0] + live["srcBox"][2]
    assert src_right <= live["clockBox"][0] + 0.5, (scale, live["srcBox"], live["clockBox"])

    empty = _read(pw_browser, mock_server, "tft", scale, False)
    assert empty["src"] == "", (scale, empty["src"])
    # No reflow: the tag appearing moves no HUD edge.
    assert [round(v, 1) for v in empty["hud"]] == [round(v, 1) for v in live["hud"]], (
        scale, empty["hud"], live["hud"])
