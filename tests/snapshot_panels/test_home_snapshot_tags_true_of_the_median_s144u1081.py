"""S144-U-1081: the Home snapshot tags and the radar tip are true of the median.

The Home player-snapshot card names the window's strongest axis in green
("Snowballer") and its weakest in red ("Visionless"), and the View Profile
radar turns the weakest axis into a tip ("Farm tighter - your CS per minute
is below your baseline"). Each axis is graded against the operator's own
history and reads 50 at a typical game. core/player_gpi.py took the highest
and the lowest axis whatever they read, so a good day was still called weak
at something it did better than usual, and a poor day strong at something it
did worse. It also named vision in ARAM, on a map where no ward can be
placed.

MEASURED on the operator's stored games, one 24 h window ending at each game:
of 634 Rift windows 48 had a strong tag on an axis at or below 50 and 26 a
weak tag on one at or above it; of 2004 ARAM windows 138 and 91, and 455
named vision one way or the other. Over rolling 20-game windows the radar
told an ARAM player to ward more 225 times in 1985.

THE FIX (core/player_gpi.py compute_gpi): the strongest axis must read above
50 and the weakest below it, and vision is named only where wards exist. The
scores, the dial, the bars and the radar's polygon do not change.

Every payload here is graded by the real scorer over an in-memory store.
"""
import json
from pathlib import Path

import pytest

from core import player_gpi
from dashboard.routes_player_snapshot import _build_snapshot_model
from tests.snapshot_panels.conftest import _WS_STUB
from tests.test_player_gpi import _Builder

HOME = (Path(__file__).resolve().parents[2]
        / "web" / "data" / "ui_mock" / "home.json")

_MAPS = {"sr": 11, "aram": 12, "arena": 30}
_OLDER = 20
_WINDOW = 3
# 20 older games step evenly along every axis (levels 0, 2, .. 38), so a
# window level L beats the older games under it: 19 is exactly typical.
_TYPICAL_LEVEL = 19


def _game(level):
    return {"dmg": 9000 + 500 * level["aggression"],
            "cs": 90 + 3 * level["farming"],
            "vis": level["vision"],
            "obj": level["objectives"],
            "deaths": 45 - level["survival"],
            "gold": 9000 + 200 * level["tempo"]}


def _store(mode, **levels):
    """20 older games, then a window of 3 at these levels (19 = typical)."""
    keys = [spec[0] for spec in player_gpi._RELATIVE_AXES]
    db = _Builder()
    for i in range(_OLDER):
        db.add(map_id=_MAPS[mode], **_game(dict.fromkeys(keys, 2 * i)))
    window = {k: levels.get(k, _TYPICAL_LEVEL) for k in keys}
    for _ in range(_WINDOW):
        db.add(map_id=_MAPS[mode], **_game(window))
    return db


def _payloads(mode, **levels):
    """(the card's model, the radar's payload), both from the real scorer."""
    db = _store(mode, **levels)
    try:
        card = player_gpi.compute_gpi(mode=mode, conn=db.conn,
                                      since_ts=_OLDER + 1)
        radar = player_gpi.compute_gpi(mode=mode, conn=db.conn, window=_WINDOW)
    finally:
        db.close()
    assert card["window_n"] == _WINDOW
    return _build_snapshot_model(card, mode, 24), {**radar, "champions": []}


_GOOD_DAY = {"aggression": 39, "farming": 33, "vision": 29, "objectives": 25,
             "survival": 31, "tempo": 35}
_POOR_DAY = {"aggression": 1, "farming": 7, "vision": 11, "objectives": 15,
             "survival": 9, "tempo": 5}


@pytest.mark.parametrize(("mode", "levels", "strongest", "weakest"), [
    ("sr", {"tempo": 35, "vision": 3}, "tempo", "vision"),
    ("sr", _GOOD_DAY, "aggression", None),
    ("sr", _POOR_DAY, None, "aggression"),
    ("sr", {"tempo": 21}, "tempo", None),
    ("sr", {"tempo": 17}, None, "tempo"),
    ("sr", {}, None, None),
    ("aram", {"vision": 1, "farming": 9, "tempo": 35}, "tempo", "farming"),
    ("aram", {"vision": 39, "farming": 9, "tempo": 35}, "tempo", "farming"),
    ("aram", {"vision": 1}, None, None),
    ("arena", {"vision": 39, "survival": 5}, None, "survival"),
])
def test_an_axis_is_named_only_for_what_it_reads(mode, levels, strongest, weakest):
    db = _store(mode, **levels)
    try:
        out = player_gpi.compute_gpi(mode=mode, conn=db.conn, window=_WINDOW)
    finally:
        db.close()
    assert len(out["axes"]) == 8, "every axis still draws"
    assert (out["strongest_axis"], out["weakest_axis"]) == (strongest, weakest)
    assert out["tip"] == (player_gpi._axis_tip(mode, weakest) if weakest else None)


def _paint(mock_server, pw_browser, mode, levels, with_text=False):
    """The card's tags, then the radar's tip axis after View Profile.

    ``with_text`` adds the tip's own line.
    """
    model, radar = _payloads(mode, **levels)
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920}
    )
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
    _answer("**/api/player-profile*", json.dumps(radar))
    try:
        page.goto(f"{mock_server.url}/?ui_mock=1#home",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "!!(document.getElementById('home-overlay') || {dataset: {}})"
            ".dataset.modeTab", timeout=10_000)
        page.locator(f'.home-mode-tab[data-hmode="{mode.upper()}"]').click()
        page.wait_for_selector(
            "#home-snapshot-card:not(.ps-is-empty) > .ps-tags", timeout=10_000)
        tags = page.evaluate(
            """() => [...document.querySelectorAll(
                 '#home-snapshot-card > .ps-tags .ps-tag')]
                 .map((t) => [t.dataset.tone, t.textContent.trim()])
                 .filter((t) => t[0] !== 'neutral')""")
        page.locator("#home-snapshot-card > .ps-viewprofile").click()
        page.wait_for_selector("#home-gpi-radar .gpi-radar-wrap svg",
                               timeout=10_000)
        tip, text = page.evaluate(
            """() => ['axis', 'text'].map((part) => {
              const el = document.querySelector('#home-gpi-radar .gpi-tip-' + part);
              return el ? el.textContent.trim() : null;
            })""")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return (tags, tip, text) if with_text else (tags, tip)


@pytest.mark.parametrize(("mode", "levels", "tags", "tip"), [
    ("sr", {"tempo": 35, "vision": 3},
     [["strong", "Snowballer"], ["weak", "Visionless"]], "Vision"),
    ("sr", _GOOD_DAY, [["strong", "Aggressive"]], None),
    ("sr", _POOR_DAY, [["weak", "Passive"]], "Aggression"),
    ("aram", {"vision": 1, "farming": 9, "tempo": 35},
     [["strong", "Snowballer"], ["weak", "Weak Farm"]], "Farming"),
], ids=["both-sides", "good-day", "poor-day", "aram-no-wards"])
def test_the_page_says_only_what_the_axes_read(
        mock_server, pw_browser, mode, levels, tags, tip):
    assert _paint(mock_server, pw_browser, mode, levels) == (tags, tip)
