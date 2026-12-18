"""S144-U-793: the game's unit names fit the Active Match TFT board chip.

The live board now carries the set data's unit names (tft/tft_standalone.py
clean_unit_name): "Lux (Blackthorn)", "Elder Dragon", "Mama Beak",
"Kha'Zix", where it carried the id's split ("Lux", "ElderDragon",
"CrimsonRaptor", "KhaZix"). The longest is "Lux (Blackthorn)", 16 chars
with a space and parentheses, 3 longer than the "CrimsonRaptor" the
S144-U-300 whole-name pin was measured on. This pins, headless, at the
RM-1766 sizes: each of these names renders whole inside its chip (no
cut, star inside), the chip's text is exactly the producer's name, its
title and aria-label carry it, and the 1920x920 control keeps five columns
and the 252 px box. The names are taken from the producer, so a later
rename in the set data re-measures here.
"""
import json
import sys
from pathlib import Path

import pytest

from tests.snapshot_panels import _webfont_stub
from tests.snapshot_panels import test_tft_board_unit_names_whole as whole
from tests.snapshot_panels.conftest import _WS_STUB
from tft import tft_standalone as ts

_FIXTURE = (Path(__file__).resolve().parents[2]
            / "web" / "data" / "ui_mock" / "active_match_tft_round.json")

# The renamed units with the longest names, at the star levels that are
# widest (a 3-star row is the widest star run), as the producer names them.
_IDS = [
    ("DA_Lux18_Blackthorn", 3, "Lux (Blackthorn)"),
    ("DA_18_Lux_Elderwood", 3, "Lux (Elderwood)"),
    ("DA_18_ElderDragon", 2, "Elder Dragon"),
    ("DA_CrimsonRaptor18", 3, "Mama Beak"),
    ("DA_18_MasterYi_AD", 3, "Master Yi"),
    ("DA_18_KhaZix", 3, "Kha'Zix"),
    ("DA_18_Sentry", 1, "Pebbles"),
]
_BOARD = [{"name": ts.clean_unit_name(api), "star": star,
           "items": ["Infinity Edge"] if i == 0 else []}
          for i, (api, star, _name) in enumerate(_IDS)]


def test_the_board_carries_the_producers_names():
    """Anchor: the names measured below are the producer's, not literals
    that could drift from it."""
    assert [b["name"] for b in _BOARD] == [n for _a, _s, n in _IDS]


@pytest.fixture(scope="module")
def payload():
    data = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    assert isinstance(data["coach"]["tft_board"], list)
    data["coach"]["tft_board"] = _BOARD
    return json.dumps(data)


def _measure(pw_browser, mock_server, payload, w: int, h: int) -> dict:
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": w, "height": h})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    hits: list[str] = []

    def _serve(route):
        hits.append(route.request.url)
        route.fulfill(status=200, content_type="application/json",
                      body=payload)

    page.route("**/ui_mock/active_match_tft_round.json*", _serve)
    page.route("**/api/minimap-crop*",
               lambda r: r.fulfill(status=404, body=""))
    page.route("**/api/vision-state*", lambda r: r.fulfill(
        status=503, content_type="application/json", body="{}"))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=tft_round#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "document.querySelectorAll('#am-build-body .am-tft-unit').length"
            f" === {len(_BOARD)}", timeout=10_000)
        m = page.evaluate(whole._MEASURE)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors at {w}x{h}: {errors[:3]}"
    assert hits, "the routed fixture was never fetched"
    assert m["fsSm"] == 18, m["fsSm"]
    assert [u["name"] for u in m["units"]] == [b["name"] for b in _BOARD], (
        m["units"])
    assert [u["star"] for u in m["units"]] == ["*" * b["star"] for b in _BOARD]
    return m


@pytest.mark.parametrize(("w", "h"), whole._SIZES)
def test_every_game_unit_name_is_whole_inside_its_chip(
        w, h, mock_server, pw_browser, payload):
    m = _measure(pw_browser, mock_server, payload, w, h)
    bad = []
    for u in m["units"]:
        if u["cutX"] > 0 or u["cutY"] > 0:
            bad.append((u["name"], "cut", u["cutX"], u["cutY"]))
        if u["nL"] < u["inL"] - 0.5 or u["nR"] > u["inR"] + 0.5:
            bad.append((u["name"], "name outside chip",
                        round(u["nL"] - u["inL"], 1),
                        round(u["inR"] - u["nR"], 1)))
        if not u["sVisible"] or u["sL"] < u["inL"] - 0.5 or (
                u["sR"] > u["inR"] + 0.5):
            bad.append((u["name"], "star outside chip",
                        round(u["sR"] - u["inR"], 1)))
        # the hover and the accessible name carry the game's name
        if not u["title"].startswith(u["name"] + ", ") or (
                u["label"] != u["title"]):
            bad.append((u["name"], "title", u["title"], u["label"]))
    assert not bad, (w, h, m["cols"], bad)
    assert not m["docOverflow"], f"{w}x{h}: horizontal page overflow"


# The overlay Board widget (web/js/lib/overlay_tft.js, #ovt-board) paints
# a unit name on ONE line in a fixed 24 px row at the 13 px --fs-ov-chip
# floor, ellipsised (98 px name box at 1920x1080 and at 2560x1440). MEASURED
# over all 74 Set 18 names: two Lux forms are 2 px and 8 px too wide. They
# were "Lux_Elderwood" (whole, the underscore painted as a space) and a bare
# "Lux" (whole, and the wrong unit) before this slice. Their chip's
# aria-label carries the whole name. Fixed in S144-U-794: the star pips
# stack in a column, which gives the name 14 px back, so no name is cut
# (pinned at both scales in test_overlay_tft_board_chip_names_whole_s144u794).
_OVERLAY_CUT: set = set()

_OVERLAY_MEASURE = r"""
() => [...document.querySelectorAll('#ovt-board .ovt-unit')]
  .map(u => { const n = u.querySelector('.ovt-unit-name');
              return {name: n.textContent, cut: n.scrollWidth - n.clientWidth,
                      label: u.getAttribute('aria-label')}; })
  .filter(r => r.name)
"""


def test_overlay_board_paints_every_game_unit_name_whole_but_the_recorded(
        mock_server, pw_browser):
    import copy

    from tests.snapshot_panels.test_overlay_tft_view import (
        _fixture, _open, _wait_tft)
    data = json.loads((Path(__file__).resolve().parents[2] / "data" / "meta"
                       / "tft_set18_cdragon.json").read_text(encoding="utf-8"))
    names = sorted({ts.clean_unit_name(u["apiName"]) for u in data["units"]})
    assert len(names) >= 70, len(names)
    rows = []
    for i in range(0, len(names), 11):
        feed = copy.deepcopy(_fixture("tft_overlay_feed"))
        batch = names[i:i + 11]
        feed["liveclient"]["board"] = [{"name": n, "star": 3, "items": []}
                                       for n in batch]
        ctx, page, errors = _open(pw_browser, mock_server, feed)
        try:
            _wait_tft(page)
            page.wait_for_function(
                "() => document.querySelector('#ovt-board .ovt-unit-name')"
                f".textContent === {json.dumps(batch[0])}", timeout=10_000)
            got = page.evaluate(_OVERLAY_MEASURE)
        finally:
            ctx.close()
        assert not errors, errors[:3]
        assert [r["name"] for r in got] == batch, got
        rows += got
    cut = {r["name"] for r in rows if r["cut"] > 0}
    assert cut == _OVERLAY_CUT, sorted(cut)
    assert all(r["label"] == f"{r['name']}, 3 star" for r in rows), [
        r for r in rows if r["label"] != f"{r['name']}, 3 star"]


@pytest.mark.parametrize("advance", [538, 550])
def test_overlay_board_names_stay_whole_on_a_wider_face(
        advance, mock_server, pw_browser, monkeypatch):
    """RM-2212: the hosted Linux runner draws 13 px stub text at whole 7 px
    advances (Windows: 6.37), and "Lux (Blackthorn)" needed 117 px of a 112 px
    name box (CI run 50034256033). 538 units is 6.99 px at 13 px, the runner's
    width on Windows; 550 is past it, so the fit is slack and not a tie. Off
    Windows the host's own advance already rounds up: the face is left alone."""
    if sys.platform == "win32":
        monkeypatch.setattr(_webfont_stub, "ADVANCE", advance)
    test_overlay_board_paints_every_game_unit_name_whole_but_the_recorded(
        mock_server, pw_browser)


def test_baseline_control_keeps_five_columns_and_the_box(
        mock_server, pw_browser, payload):
    m = _measure(pw_browser, mock_server, payload, 1920, 920)
    assert m["cols"] == 5, m["cols"]
    assert m["wrapH"] == 252, m["wrapH"]
