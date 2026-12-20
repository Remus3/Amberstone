"""
tests/snapshot_panels/test_tft_unavailable_mock_none_block_s144u811.py
S144-U-811: the ?ui_mock=1&mode=tft (Unavailable) audit page carries the
provenance block the current server serves, and that block paints exactly
the Unavailable state the pre-S134-P0 row painted.

web/data/ui_mock/active_match_tft.json was the verbatim pre-P0 row, with no
coach.tft_live at all. The current server stamps coach.tft_live on EVERY TFT
envelope (dashboard/_state_builder.py, tft/tft_standalone.py tft_live_status);
for a TFT game whose standalone client RC does not detect it serves the
"none" block {source none, live_api false, eog false, "TFT: no live data
source."} beside liveclient {}. No surface could be audited against that
shape. The fixture now carries the producer's own block (pinned by
tests/test_active_match_mock_fixtures.py).

Both readers of the block (active_match.js _amTftVisionOnly, S144-U-808, and
overlay_tft.js _visionOnly, S144-U-809) key on source "tft_standalone", so a
"none" block is not vision-only provenance. Pinned here on the headless
render: the dashboard Active Match view and the overlay TFT field paint the
same text, cells and widget boxes with the served block as without it (the
pre-P0 row), at the dashboard baseline and both overlay sizes. A positive
control swaps in the vision-only block and must change the painted status, so
the comparison is not blind.
"""
import copy
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_overlay_tft_view import _VISIBLE_WIDGETS_JS
from tests.snapshot_panels.test_tft_overlay_active_match import (
    _SCALES,
    _WAIT_TFT_FIELD,
    wait_comp_book_fitted,
)

_FIXTURE = (Path(__file__).resolve().parents[2]
            / "web" / "data" / "ui_mock" / "active_match_tft.json")
_ROUTE = "**/data/ui_mock/active_match_tft.json"

_LIVE_FIXTURE = _FIXTURE.with_name("active_match_tft_live.json")

_NONE_BLOCK = {"source": "none", "live_api": False, "eog": False,
               "line": "TFT: no live data source."}
_VISION_BLOCK = {"source": "tft_standalone", "live_api": False, "eog": False,
                 "line": "TFT standalone client: live data unavailable - vision only."}

_DASH_READ = """() => {
  const v = document.getElementById('view-active-match');
  const cells = Array.from(v.querySelectorAll('.am-tft-stat')).map(c => {
    const r = c.getBoundingClientRect();
    return [c.innerText, c.className,
            Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)];
  });
  return {text: v.innerText, cells};
}"""

_OV_READ = """() => {
  const h = document.getElementById('ovt-hud');
  const b = document.getElementById('ovt-board');
  return {hud: h ? h.innerText : null, board: b ? b.innerText : null,
          src: (h && h.querySelector('.ovt-src') || {}).textContent || ''};
}"""


def _variant(block, liveclient=None):
    data = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    if liveclient is not None:
        data["liveclient"] = copy.deepcopy(liveclient)
    coach = data["coach"]
    coach.pop("tft_live", None)
    if block is not None:
        coach["tft_live"] = copy.deepcopy(block)
    return data


def _live_liveclient():
    return json.loads(_LIVE_FIXTURE.read_text(encoding="utf-8"))["liveclient"]


def _page(pw_browser, mock_server, viewport, query, data):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport=viewport)
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route(f"{_ROUTE}", lambda route: route.fulfill(
        status=200, content_type="application/json", body=json.dumps(data)))
    page.goto(mock_server.url + "/?ui_mock=1&mode=tft" + query,
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "(document.getElementById('am-sub')?.dataset.amState || '')"
        " === 'live'",
        timeout=10_000,
    )
    return ctx, page, errors


def _dash(pw_browser, mock_server, block):
    ctx, page, errors = _page(pw_browser, mock_server,
                              {"width": 1920, "height": 920}, "#active-match",
                              _variant(block))
    try:
        page.evaluate("async () => { await document.fonts.ready;"
                      " await new Promise(r => requestAnimationFrame(() => r())); }")
        got = page.evaluate(_DASH_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    return got


def _overlay(pw_browser, mock_server, scale, block, liveclient=None):
    viewport, extra = _SCALES[scale]
    ctx, page, errors = _page(pw_browser, mock_server, viewport,
                              "&overlay=1" + extra, _variant(block, liveclient))
    try:
        page.wait_for_function(_WAIT_TFT_FIELD, timeout=10_000)
        wait_comp_book_fitted(page)  # S144-U-1026: the boxes below include its card
        got = page.evaluate(_OV_READ)
        got["widgets"] = {k: [round(v, 1) for v in box]
                          for k, box in page.evaluate(_VISIBLE_WIDGETS_JS).items()}
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [{scale}]: {errors[:3]}"
    return got


def test_fixture_serves_the_none_block():
    # The file on disk is the served shape (the producer pin lives in
    # tests/test_active_match_mock_fixtures.py); the variants below vary
    # only coach.tft_live.
    data = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    assert data["coach"].get("tft_live") == _NONE_BLOCK
    assert data["liveclient"] == {}


def test_dashboard_none_block_paints_the_pre_p0_unavailable_state(mock_server, pw_browser):
    served = _dash(pw_browser, mock_server, _NONE_BLOCK)
    pre_p0 = _dash(pw_browser, mock_server, None)
    # The read is not blind: it carries the Unavailable sub, status and the
    # four "-" cells (test_tft_ui_mock_active_match.py _EXPECT["tft"]).
    assert "TFT - Game in progress - live data unavailable" in served["text"]
    assert "Unavailable - no live feed from the TFT client yet." in served["text"]
    assert [c[0].split("\n")[:2] for c in served["cells"]] == [
        ["STAGE", "-"], ["LEVEL", "-"], ["HP", "-"], ["GOLD", "-"]]
    assert all("is-empty" in c[1] for c in served["cells"])
    assert served == pre_p0


@pytest.mark.parametrize("scale", sorted(_SCALES))
def test_overlay_none_block_paints_the_pre_p0_field(scale, mock_server, pw_browser):
    served = _overlay(pw_browser, mock_server, scale, _NONE_BLOCK)
    pre_p0 = _overlay(pw_browser, mock_server, scale, None)
    assert served["src"] == ""
    assert served == pre_p0
    # Positive control: the overlay reads the block only beside a standalone
    # liveclient (overlay_tft.js keys the tag on liveclient.source first), so
    # the served vision-only pair (active_match_tft_live.json's liveclient
    # and block) must tag the Vitals head - the read sees the tag.
    vision = _overlay(pw_browser, mock_server, scale, _VISION_BLOCK,
                      _live_liveclient())
    assert vision["src"] == "SCREEN READ", (scale, vision["src"])
    assert vision["hud"] != served["hud"]
