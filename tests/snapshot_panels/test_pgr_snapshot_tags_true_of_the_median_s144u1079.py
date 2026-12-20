"""S144-U-1079: the Post Game Review snapshot tags are true of the role median.

The player-snapshot card names the game's strongest axis in green ("Sharp
Combat") and its weakest in red ("Combat Shy"). Each axis is graded against
the median of the player's lane role, and reads 50 at that median. The card
took the highest and the lowest axis whatever they read, so a good game was
still called weak at something it did better than the median, and a poor game
strong at something it did worse.

MEASURED with the route's own scorer on the operator's stored games: of 626
Rift games, 113 had a weak tag on an axis at or above the median and 55 a
strong tag on one below it. A game with no lane roles is graded as a mid
laner, so all 2081 ARAM games carried the role tag "MID", and 1522 of them
read "Visionless" on a map where no ward can be placed.

THE FIX (web/js/panels/last_match.js _buildPgrSnapshotModel): the strong tag
needs an axis above 50 and the weak tag one below 50. In a game with no lane
roles (ARAM, Arena, URF, Nexus Blitz) the card claims no role, strength or
weakness, and the neutral tag reads "This Match". The dial and the bars do
not change.

Drive path: /?ui_mock=1&mode=<m>#last-match with the rubric route fulfilled
by page.route, as in test_pgr_snapshot_ungraded_axis_s144u729.py.
"""
import json

import pytest

from core.post_game_rubric import _DEFAULT_WEIGHTS, _ROLE_BASELINES, compute_role_grade
from tests.snapshot_panels.conftest import _WS_STUB

_AXES = ("kda", "cs_per_min", "obj_participation", "vision_score", "damage_per_min")


def _rubric(position, **times_median):
    """The route's payload for a 30 minute game at these multiples of the
    role median (1.0 when not named), graded by the real scorer."""
    role = compute_role_grade({}, position)["role"]
    base = _ROLE_BASELINES[role]
    raw = {a: base[a] * times_median.get(a, 1.0) for a in _AXES}
    graded = compute_role_grade({
        "kills": raw["kda"], "deaths": 1, "assists": 0,
        "cs": raw["cs_per_min"] * 30, "game_time_s": 1800,
        "vision_score": raw["vision_score"],
        "damage_dealt_to_champions": raw["damage_per_min"] * 30,
        "obj_participation_pct": raw["obj_participation"],
    }, position)
    weights = _DEFAULT_WEIGHTS[role]
    return {"ok": True, "match_id": "MOCK_1", **graded,
            "weights_used": {a: getattr(weights, a) for a in _AXES}}


def _tags(mock_server, pw_browser, payload, mode):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920}
    )
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route(
        "**/api/post-game-rubric**",
        lambda route: route.fulfill(
            status=200, content_type="application/json",
            body=json.dumps(payload),
        ),
    )
    try:
        page.goto(f"{mock_server.url}/?ui_mock=1&mode={mode}#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_selector(
            "#pgr-snapshot-card:not(.ps-is-empty) .ps-bar", timeout=10_000
        )
        out = page.evaluate(
            """() => ({
              tags: [...document.querySelectorAll(
                '#pgr-snapshot-card > .ps-tags .ps-tag')]
                .map((t) => [t.dataset.tone, t.textContent.trim()]),
              dial: document.querySelector(
                '#pgr-snapshot-card .ps-dial-value').textContent.trim(),
              bars: document.querySelectorAll(
                '#pgr-snapshot-card > .ps-bars .ps-bar').length,
            })"""
        )
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert out["bars"] == 4
    assert out["dial"] == str(round(payload["total_score"]))
    return out["tags"]


def test_one_axis_each_side_of_the_median_keeps_both_tags(mock_server, pw_browser):
    payload = _rubric("TOP", kda=1.6, vision_score=0.4)
    assert _tags(mock_server, pw_browser, payload, "sr") == [
        ["strong", "Sharp Combat"], ["neutral", "TOP"], ["weak", "Visionless"],
    ]


def test_a_game_above_the_median_everywhere_is_weak_at_nothing(mock_server, pw_browser):
    payload = _rubric("TOP", kda=1.6, cs_per_min=1.1, obj_participation=1.5,
                      vision_score=1.3, damage_per_min=1.4)
    assert _tags(mock_server, pw_browser, payload, "sr") == [
        ["strong", "Sharp Combat"], ["neutral", "TOP"],
    ]


def test_a_game_below_the_median_everywhere_is_strong_at_nothing(mock_server, pw_browser):
    payload = _rubric("BOTTOM", kda=0.3, cs_per_min=0.9, obj_participation=0.4,
                      vision_score=0.5, damage_per_min=0.6)
    assert _tags(mock_server, pw_browser, payload, "sr") == [
        ["neutral", "ADC"], ["weak", "Combat Shy"],
    ]


@pytest.mark.parametrize("mode", ["aram", "arena", "brawl"])
def test_a_game_with_no_lane_roles_claims_none(mock_server, pw_browser, mode):
    # The route sends these games the blank position the store holds.
    payload = _rubric("", kda=1.5, obj_participation=0.0, vision_score=0.0,
                      damage_per_min=1.9)
    assert payload["role"] == "MID"
    assert _tags(mock_server, pw_browser, payload, mode) == [
        ["neutral", "This Match"],
    ]
