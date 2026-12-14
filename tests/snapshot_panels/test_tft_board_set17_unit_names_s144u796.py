"""S144-U-796: a Set 17 board paints the game's unit names, never "TFT".

Every unit id before Set 18 is TFT<n>_<Name>, and the producer
(tft/tft_standalone.py clean_unit_name) served every one as "TFT", so a
Set 17 revival board (queue 6110) painted nine identical "TFT" chips on the
dashboard Active Match board and on the overlay Board widget. The producer
now reads set 17's own roster (data/meta/tft_set17_meta.json
champions_set17): "Twisted Fate", "Nunu & Willump", "The Mighty Mech".
Those are new names on both surfaces: "The Mighty Mech" (15 chars, three
words) and "Nunu & Willump" (an ampersand) were never measured there.

Contract pinned here, headless, names taken from the producer so a roster
rename re-measures:
  - dashboard chip (web/js/panels/active_match.js): the eight longest Set 17
    names, at 3 stars, render whole inside their chip at every RM-1766 size,
    text exactly the producer's, title / aria-label carry it, and the
    1920x920 control keeps five columns and the 252 px box;
  - the text is escaped, not parsed: "Nunu & Willump" paints its ampersand;
  - overlay Board widget (web/js/lib/overlay_tft.js #ovt-board): every one
    of the 63 roster names paints whole in its 98 px name box at 3 stars.
"""
import copy
import json
from pathlib import Path

import pytest

from tests.snapshot_panels import test_tft_board_unit_names_whole as whole
from tests.snapshot_panels.conftest import _WS_STUB
from tft import tft_standalone as ts

_ROOT = Path(__file__).resolve().parents[2]
_FIXTURE = _ROOT / "web" / "data" / "ui_mock" / "active_match_tft_round.json"
_META17 = _ROOT / "data" / "meta" / "tft_set17_meta.json"


def _roster() -> list:
    return json.loads(_META17.read_text(encoding="utf-8"))["champions_set17"]


def _id(name: str) -> str:
    return "TFT17_" + "".join(c for c in name if c.isalnum())


_LONGEST = sorted(_roster(), key=lambda s: (-len(s), s))[:8]
_BOARD = [{"name": ts.clean_unit_name(_id(n)), "star": 3,
           "items": ["Infinity Edge"] if i == 0 else []}
          for i, n in enumerate(_LONGEST)]


def test_the_board_carries_the_producers_names():
    assert [b["name"] for b in _BOARD] == _LONGEST, _BOARD
    assert "TFT" not in [b["name"] for b in _BOARD]
    assert {"The Mighty Mech", "Nunu & Willump"} <= set(_LONGEST)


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
    assert [u["star"] for u in m["units"]] == ["***"] * len(_BOARD)
    return m


@pytest.mark.parametrize(("w", "h"), whole._SIZES)
def test_every_set17_name_is_whole_inside_its_chip(
        w, h, mock_server, pw_browser, payload):
    m = _measure(pw_browser, mock_server, payload, w, h)
    bad = []
    for u in m["units"]:
        if u["cutX"] > 0 or u["cutY"] > 0:
            bad.append((u["name"], "cut", u["cutX"], u["cutY"]))
        if u["nL"] < u["inL"] - 0.5 or u["nR"] > u["inR"] + 0.5:
            bad.append((u["name"], "name outside chip"))
        if not u["sVisible"] or u["sL"] < u["inL"] - 0.5 or (
                u["sR"] > u["inR"] + 0.5):
            bad.append((u["name"], "star outside chip"))
        if not u["title"].startswith(u["name"] + ", ") or (
                u["label"] != u["title"]):
            bad.append((u["name"], "title", u["title"], u["label"]))
    assert not bad, (w, h, m["cols"], bad)
    assert not m["docOverflow"], f"{w}x{h}: horizontal page overflow"


def test_baseline_control_keeps_five_columns_and_the_box(
        mock_server, pw_browser, payload):
    m = _measure(pw_browser, mock_server, payload, 1920, 920)
    assert m["cols"] == 5, m["cols"]
    assert m["wrapH"] == 252, m["wrapH"]


_OVERLAY_MEASURE = r"""
() => [...document.querySelectorAll('#ovt-board .ovt-unit')]
  .map(u => { const n = u.querySelector('.ovt-unit-name');
              return {name: n.textContent, cut: n.scrollWidth - n.clientWidth,
                      label: u.getAttribute('aria-label')}; })
  .filter(r => r.name)
"""


def test_overlay_board_paints_every_set17_name_whole(mock_server, pw_browser):
    from tests.snapshot_panels.test_overlay_tft_view import (
        _fixture,
        _open,
        _wait_tft,
    )
    names = sorted({ts.clean_unit_name(_id(n)) for n in _roster()})
    assert len(names) == len(_roster()) >= 60, len(names)
    assert "TFT" not in names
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
    cut = sorted(r["name"] for r in rows if r["cut"] > 0)
    assert not cut, cut
    assert all(r["label"] == f"{r['name']}, 3 star" for r in rows), [
        r for r in rows if r["label"] != f"{r['name']}, 3 star"]
