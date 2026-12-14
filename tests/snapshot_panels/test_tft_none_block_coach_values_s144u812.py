"""
tests/snapshot_panels/test_tft_none_block_coach_values_s144u812.py
S144-U-812: TFT coach values served under the "none" provenance block are
never called "Live" on the Active Match status line.

REACHABILITY (measured from source, this lane):
- dashboard/_state_builder.py stamps coach.tft_live on every TFT envelope
  from tft/tft_standalone.py tft_live_status. When the server sees no
  in-game TFT phase or no standalone client process it is the "none" block
  {source none, live_api false, eog false, "TFT: no live data source."}.
- mode_key stays "tft" on the RC app's own health.tft_mode
  (resolve_mode_key), and the coach is then the RAW TFT coach file: the
  standalone fill (tft_coach_for_standalone, with its stale-file gate and the
  tft_as_of clock) runs only when the server itself builds the standalone
  summary, so the file's stage / level / health / gold are served as they
  are, beside liveclient {}.
- The dashboard holds InProgress through a blank LCU phase
  (active_match.js amStickyPhase); dashboard/_liveclient.lcu_summary
  discards a snapshot older than 5 s, which is the same blink that makes the
  producer return "none".
Before the fix the status line read "TFT LIVE DATA / Live" in that state,
while the server's own line said there was no live data source. The overlay
already paints no source tag there (overlay_tft.js keys its tag on
liveclient.source); that is pinned below so the two screens stay honest
together.

Payload: recorded row 4 of run 20261025-162857 (the S144-U-808 payload,
identifiers dropped, RM-906) with the producer's own "none" block, an empty
liveclient and a blank LCU phase, served one tick after the recorded row so
the dashboard's sticky InProgress is the real path.
"""
import copy
import json
import re
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_tft_game_start_screen_read_status_s144u808 import (
    _HEAD,
    _ROW4,
    _SCREEN_READ,
    _TICK_MS,
    _cells,
    _status,
)
from tests.snapshot_panels.test_tft_overlay_active_match import (
    _SCALES,
    _WAIT_TFT_FIELD,
)
from tft import tft_standalone

_NO_SOURCE = "No live source detected - last saved read"

_NONE_BLOCK = {"source": "none", "live_api": False, "eog": False,
               "line": "TFT: no live data source."}


def _producer_none_block() -> dict:
    # A TFT in-game LCU snapshot with no standalone client process: the
    # producer's "none" branch, with no process walk and no file read.
    return tft_standalone.tft_live_status(
        {"phase": "InProgress", "game_queue_mode": "TFT"},
        running=False, live_api=False, eog=None)


def _none_row() -> dict:
    data = copy.deepcopy(_ROW4)
    data["coach"]["tft_live"] = _producer_none_block()
    data["liveclient"] = {}
    data["lcu"] = {}
    return data


def test_producer_serves_the_none_block():
    assert _producer_none_block() == _NONE_BLOCK


def test_dashboard_none_block_with_coach_values_is_not_called_live(
        mock_server, pw_browser):
    mock_server._store["data"] = copy.deepcopy(_ROW4)
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(mock_server.url + "/", wait_until="domcontentloaded",
                  timeout=15_000)
        # Tick 1: the recorded row (standalone vision-only block, InProgress).
        page.wait_for_function(
            f"() => (document.querySelector({json.dumps(_HEAD)})?.innerText"
            f" || '').indexOf({json.dumps(_SCREEN_READ)}) >= 0",
            timeout=_TICK_MS,
        )
        before = _cells(page)
        # Next ticks: the LCU blink - blank phase, the server's none block
        # and the raw coach values. The status must leave the screen-read
        # line for the no-source line, never for "Live".
        mock_server._store["data"] = _none_row()
        page.wait_for_function(
            f"() => (document.querySelector({json.dumps(_HEAD)})?.innerText"
            f" || '').indexOf({json.dumps(_SCREEN_READ)}) < 0",
            timeout=_TICK_MS,
        )
        text, visible = _status(page)
        assert visible
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        assert lines == ["TFT LIVE DATA", _NO_SOURCE], lines
        # The sticky phase held: same fallback panes, same values, no reflow.
        assert _cells(page) == before == [["STAGE", "1-3"], ["LEVEL", "1"],
                                          ["HP", "100"], ["GOLD", "0"]]
        assert page.evaluate(
            "() => document.getElementById('am-sub').innerText"
        ) == "TFT - stage 1-3 - phase InProgress"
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


_ROUTE = "**/data/ui_mock/active_match_tft.json"
_FIXTURE = (Path(__file__).resolve().parents[2]
            / "web" / "data" / "ui_mock" / "active_match_tft.json")


@pytest.mark.parametrize("scale", sorted(_SCALES))
def test_overlay_none_block_with_coach_values_paints_no_source_tag(
        scale, mock_server, pw_browser):
    # The overlay pair of the same state: no LIVE / ROUND FEED / SCREEN READ
    # tag (liveclient {}), the coach values still in the vitals. Served
    # through the ui_mock active-match fixture shape (mode / phase /
    # liveclient / coach), its coach swapped for the none row's.
    data = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    data["coach"] = _none_row()["coach"]
    data["liveclient"] = {}
    body = json.dumps(data)
    mock_server._store["data"] = {}
    viewport, extra = _SCALES[scale]
    ctx = pw_browser.new_context(viewport=viewport)
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route(_ROUTE, lambda route: route.fulfill(
        status=200, content_type="application/json", body=body))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=tft&overlay=1" + extra,
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(_WAIT_TFT_FIELD, timeout=10_000)
        got = page.evaluate(
            "() => { const h = document.getElementById('ovt-hud');"
            " return {hud: h ? h.innerText : '',"
            " src: (h && h.querySelector('.ovt-src') || {}).textContent || ''}; }"
        )
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [{scale}]: {errors[:3]}"
    assert got["src"] == "", (scale, got["src"])
    hud = got["hud"]
    # Whole words: the vitals' own "ALIVE" cell label is not a tag.
    for word in ("LIVE", "ROUND FEED", "SCREEN READ"):
        assert not re.search(rf"\b{word}\b", hud.upper()), (scale, word, hud)
    assert re.search(r"\bALIVE\b", hud.upper()), (scale, hud)
    # Not blind: the coach values reach the vitals.
    assert "1-3" in hud and "100" in hud, (scale, hud)
