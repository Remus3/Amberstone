"""S144-U-1087: the review card's bars measure only what the map offers.

The Post Game Review player-snapshot card draws INCOME / COMBAT / OBJECTIVES /
VISION, each a score against the median game of a lane role. ARAM and Arena
send no role, so the rubric grades them as a mid laner's game, and an axis the
map has nothing for reads a measured 0: a failure the player could not avoid.

MEASURED with the route's own scorer on the operator's stored games: VISION
read 0 in 1931 of 2081 ARAM games, where no ward can be placed. OBJECTIVES and
VISION read 0 in all 134 Arena games, and INCOME, which is minion kills per
minute here, never read above 3 on a map with no minion waves.

THE FIX (web/js/panels/last_match.js _buildPgrSnapshotModel): an axis the map
does not offer has no score, by the list the Home card uses
(core/player_gpi.py unplayed_axes, S144-U-1085), and the card paints its "-"
with an empty track (S144-U-729). The bar keeps its row, so the card keeps its
height. The dial, the tags and the Rift do not change.

Drive path: /?ui_mock=1&mode=<m>#last-match with the rubric route fulfilled by
page.route, graded by the real scorer.
"""
import json

import pytest

from core import player_gpi
from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_pgr_snapshot_tags_true_of_the_median_s144u1079 import (
    _rubric,
)

_BARS = ["income", "combat", "objectives", "vision"]
_DASHED = {"sr": set(), "brawl": set(), "aram": {"vision"},
           "arena": {"income", "objectives", "vision"}}
# The review's INCOME is minion kills alone, so it is the farming axis here.
_BAR_OF_AXIS = {"farming": "income", "aggression": "combat",
                "objectives": "objectives", "vision": "vision"}

_READ = """() => {
  const card = document.getElementById("pgr-snapshot-card");
  return {
    height: card.getBoundingClientRect().height,
    dial: card.querySelector(".ps-dial-value").textContent.trim(),
    tags: [...card.querySelectorAll(":scope > .ps-tags .ps-tag")]
      .map((t) => t.textContent.trim()),
    bars: [...card.querySelectorAll(":scope > .ps-bars .ps-bar")].map((b) => ({
      key: b.dataset.key,
      ungraded: b.dataset.ungraded || null,
      text: b.querySelector(".ps-bar-value").textContent.trim(),
      fill: b.querySelector(".ps-bar-fill").getBoundingClientRect().width,
      row: b.getBoundingClientRect().height,
    })),
  };
}"""


def _card(mock_server, pw_browser, mode, payload, width=1920, height=920):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": width, "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/post-game-rubric**", lambda route: route.fulfill(
        status=200, content_type="application/json", body=json.dumps(payload)))
    try:
        page.goto(f"{mock_server.url}/?ui_mock=1&mode={mode}#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_selector("#pgr-snapshot-card:not(.ps-is-empty) .ps-bar",
                               timeout=10_000)
        out = page.evaluate(_READ)
    finally:
        ctx.close()
    assert errors == []
    assert [b["key"] for b in out["bars"]] == _BARS
    return out


@pytest.mark.parametrize(("width", "height"), [(1920, 920), (480, 900)])
@pytest.mark.parametrize("mode", sorted(_DASHED))
def test_a_bar_the_map_has_nothing_for_reads_a_dash(
        mock_server, pw_browser, mode, width, height):
    # Every axis is at the median, so a bar that is scored at all reads 50.
    payload = _rubric("MIDDLE" if mode == "sr" else "")
    got = _card(mock_server, pw_browser, mode, payload, width, height)
    for bar in got["bars"]:
        if bar["key"] in _DASHED[mode]:
            assert (bar["text"], bar["fill"], bar["ungraded"]) == ("-", 0, "true"), bar
        else:
            assert (bar["text"], bar["ungraded"]) == ("50", None), bar
            assert bar["fill"] > 0, bar
    assert got["dial"] == str(round(payload["total_score"]))
    assert len({b["row"] for b in got["bars"]}) == 1, "a dashed bar keeps its row"


@pytest.mark.parametrize("mode", ["aram", "arena"])
def test_a_zero_the_map_explains_is_not_a_measured_zero(
        mock_server, pw_browser, mode):
    payload = _rubric("", kda=1.2, cs_per_min=0.0, obj_participation=0.0,
                      vision_score=0.0, damage_per_min=1.8)
    got = _card(mock_server, pw_browser, mode, payload)
    zeros = {b["key"] for b in got["bars"] if b["text"] == "0"}
    # ARAM has minion waves and towers, so those two stay a measured 0 there.
    assert zeros == {"income", "objectives"} - _DASHED[mode]
    assert got["tags"] == ["This Match"]


def test_the_list_is_the_home_cards():
    for mode in ("sr", "aram", "arena"):
        dashed = {_BAR_OF_AXIS[a] for a in player_gpi.unplayed_axes(mode)}
        assert dashed == _DASHED[mode], mode
