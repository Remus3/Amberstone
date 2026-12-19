"""S144-U-1085: the Home card's bars measure only what the map offers.

The Home player-snapshot card draws four bars, INCOME / COMBAT / OBJECTIVES /
VISION, each a score against the operator's own games. A score of 50 is a
typical game, and that is also what an axis nobody can play for reads: every
game ties at zero. So the Arena card printed OBJECTIVES 50 and VISION 50,
always, on a map with no ward, tower or neutral objective, and averaged a
farming score from a map with no minion waves into INCOME. The ARAM card
printed a VISION score on a map where no ward can be placed.

MEASURED on the operator's stored games, one 24 h window ending at each: all
159 Arena windows read OBJECTIVES 50 and VISION 50, and 1039 of 2004 ARAM
windows read VISION 46, the score of a window with no vision at all.

THE FIX (dashboard/routes_player_snapshot.py): a bar is the mean of its axes
that the mode's map gives the operator something to do about, the same list
that keeps an axis out of the tags and the tip. A bar with none left has no
score, and the card paints its "-" with an empty track (S144-U-729). The bar
keeps its row, so the card keeps its height.

Every payload here is graded by the real scorer over an in-memory store.
"""
import json

import pytest

from core import player_gpi
from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_home_snapshot_tags_true_of_the_median_s144u1081 import (
    HOME,
    _payloads,
)

_AXES_OF = {"income": ("farming", "tempo"), "combat": ("aggression",),
            "objectives": ("objectives",), "vision": ("vision",)}
_NOT_PLAYED = {"sr": set(), "aram": {"vision"},
               "arena": {"vision", "farming", "objectives"}}
_LEVELS = {"aggression": 31, "farming": 5, "vision": 33, "objectives": 9,
           "tempo": 35}


def _expected(mode, radar):
    score = {a["key"]: a["score"] for a in radar["axes"]}
    out = {}
    for bar, axes in _AXES_OF.items():
        played = [score[a] for a in axes if a not in _NOT_PLAYED[mode]]
        out[bar] = round(sum(played) / len(played), 1) if played else None
    return out


@pytest.mark.parametrize("mode", sorted(_NOT_PLAYED))
def test_a_bar_scores_only_axes_the_map_offers(mode):
    model, radar = _payloads(mode, **_LEVELS)
    assert len(radar["axes"]) == 8, "the radar still draws every axis"
    got = {b["key"]: b["score"] for b in model["bars"]}
    assert got == _expected(mode, radar)
    assert [b["key"] for b in model["bars"]] == list(_AXES_OF)


def test_the_list_is_the_one_the_tags_use():
    for mode, axes in _NOT_PLAYED.items():
        assert set(player_gpi.unplayed_axes(mode)) == axes
    assert player_gpi.unplayed_axes("no such mode") == ()


_READ = """() => {
  const card = document.getElementById("home-snapshot-card");
  return {
    height: card.getBoundingClientRect().height,
    bars: [...card.querySelectorAll(".ps-bar")].map((b) => ({
      key: b.dataset.key,
      text: b.querySelector(".ps-bar-value").textContent,
      fill: b.querySelector(".ps-bar-fill").getBoundingClientRect().width,
      row: b.getBoundingClientRect().height,
    })),
  };
}"""


def _card(mock_server, pw_browser, mode, width, height, model):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": width, "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))

    def _answer(pattern, body):
        page.route(pattern, lambda route: route.fulfill(
            status=200, content_type="application/json", body=body))

    home = HOME.read_text(encoding="utf-8")
    _answer("**/data/ui_mock/home.json", home)
    _answer("**/api/home/summary*", home)
    _answer("**/api/player-snapshot*", json.dumps(model))
    try:
        page.goto(f"{mock_server.url}/?ui_mock=1#home",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "!!(document.getElementById('home-overlay') || {dataset: {}})"
            ".dataset.modeTab", timeout=10_000)
        page.locator(f'.home-mode-tab[data-hmode="{mode.upper()}"]').click()
        page.wait_for_selector("#home-snapshot-card:not(.ps-is-empty) .ps-bar",
                               timeout=10_000)
        out = page.evaluate(_READ)
    finally:
        ctx.close()
    assert errors == []
    return out


@pytest.mark.parametrize(("width", "height"), [(1920, 920), (480, 900)])
@pytest.mark.parametrize("mode", sorted(_NOT_PLAYED))
def test_the_page_prints_a_dash_and_keeps_its_height(
        mock_server, pw_browser, mode, width, height):
    model, radar = _payloads(mode, **_LEVELS)
    got = _card(mock_server, pw_browser, mode, width, height, model)
    want = _expected(mode, radar)
    assert [b["key"] for b in got["bars"]] == list(_AXES_OF)
    for bar in got["bars"]:
        score = want[bar["key"]]
        if score is None:
            assert (bar["text"], bar["fill"]) == ("-", 0), bar
        else:
            # Math.round: a half goes up.
            assert bar["text"] == str(int(score + 0.5)), bar
            assert bar["fill"] > 0, bar
    scored = {**model, "bars": [{**b, "score": 50.0} for b in model["bars"]]}
    full = _card(mock_server, pw_browser, mode, width, height, scored)
    assert got["height"] == full["height"]
    assert [b["row"] for b in got["bars"]] == [b["row"] for b in full["bars"]]
