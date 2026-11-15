"""
tests/snapshot_panels/test_pgr_chart_vision_row.py
The Post Game Review team chart drops a "Vision 0 vs 0" row on a map where
no ward can be placed (session 144, lane uiux, S144-U-513, closes
S144-U-512).

web/js/panels/last_match.js _setChart drew a "Vision" row for every game,
so every ARAM and Arena Post Game Review compared "0 vs 0" vision as if the
teams had tied on it. Measured over the real match store
(data/rewind_history.db, read-only): 0 of the 20804 map-12 (Howling Abyss)
rows and 0 of the 2414 map-30 (Arena) rows place a ward or a control ward,
and 1575 of the 2081 map-12 games and 136 of the 161 map-30 games carry a
vision score of 0 on every player, so the row was empty on most of them.
A vision score does still appear on a few of those games (553 map-12 rows,
team totals up to 44), so the row is dropped only when BOTH totals are 0.

Rule pinned here:
- map 12 / map 30 (or, with no map_id, an ARAM / Mayhem / Arena queue or
  game mode) with both vision totals 0: no Vision row;
- the same maps with a non-zero total keep the row;
- Summoner's Rift keeps the row even at 0 vs 0 (wards are placeable there,
  so a 0 is a real signal).

Drive path: the SR / ARAM / Arena ui_mock fixtures under web/data/ui_mock/,
rewritten in flight by page.route where a case needs an edit. No id is
copied (RM-906).
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
MOCK = ROOT / "web" / "data" / "ui_mock"
SR = MOCK / "last_match_sr.json"
ARAM = MOCK / "last_match_aram.json"
ARENA = MOCK / "last_match_arena.json"

_CHART = """() => Array.from(
  document.querySelectorAll("#lm-chart-list > .lm-chart-row")
).map((r) => [
  r.querySelector(".lm-chart-label").textContent.trim(),
  r.querySelector(".lm-chart-bar-ally .lm-chart-bar-value").textContent.trim(),
  r.querySelector(".lm-chart-bar-enemy .lm-chart-bar-value").textContent.trim(),
])"""

_VIEWPORTS = [(1920, 1080), (1920, 920)]


def _identity(payload):
    return payload


def _vision_totals(fixture):
    e = json.loads(fixture.read_text(encoding="utf-8"))["match"]["enriched"]
    me = e["team_id"]
    ally = sum(r["vision_score"] for r in e["roster"] if r["team_id"] == me)
    enemy = sum(r["vision_score"] for r in e["roster"] if r["team_id"] != me)
    return ally, enemy


def _chart(mock_server, pw_browser, mode, fixture, edit, viewport):
    body = json.dumps(edit(json.loads(fixture.read_text(encoding="utf-8"))))
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True,
        viewport={"width": viewport[0], "height": viewport[1]},
    )
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route(
        "**/data/ui_mock/" + fixture.name + "*",
        lambda route: route.fulfill(
            status=200, content_type="application/json", body=body),
    )
    try:
        page.goto(mock_server.url + f"/?ui_mock=1&mode={mode}#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(() => document.querySelectorAll("
            "'#lm-chart-list > .lm-chart-row').length > 0)()",
            timeout=10_000,
        )
        rows = page.evaluate(_CHART)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return {label: (a, b) for label, a, b in rows}, [r[0] for r in rows]


def _set_ally_vision(score):
    def edit(payload):
        e = payload["match"]["enriched"]
        mine = [r for r in e["roster"] if r["team_id"] == e["team_id"]]
        mine[0]["vision_score"] = score
        return payload
    return edit


def _zero_vision(payload):
    for r in payload["match"]["enriched"]["roster"]:
        r["vision_score"] = 0
    return payload


def _no_map(queue_id, game_mode):
    def edit(payload):
        e = payload["match"]["enriched"]
        e.pop("map_id", None)
        e["queue_id"] = queue_id
        e["game_mode"] = game_mode
        return payload
    return edit


def test_fixture_premises():
    # The cases below lean on these recorded fixture values; a refreshed
    # fixture that breaks one must fail here, not pass a case vacuously.
    assert _vision_totals(ARAM) == (0, 0)
    assert _vision_totals(ARENA) == (0, 0)
    sr_ally, sr_enemy = _vision_totals(SR)
    assert sr_ally > 0 and sr_enemy > 0
    aram = json.loads(ARAM.read_text(encoding="utf-8"))["match"]["enriched"]
    arena = json.loads(ARENA.read_text(encoding="utf-8"))["match"]["enriched"]
    assert aram["map_id"] == 12 and aram["queue_id"] == 450
    assert arena["map_id"] == 30 and arena["queue_id"] == 1750


@pytest.mark.parametrize("viewport", _VIEWPORTS)
def test_aram_mock_chart_draws_no_vision_row(mock_server, pw_browser,
                                             viewport):
    chart, labels = _chart(mock_server, pw_browser, "aram", ARAM, _identity,
                           viewport)
    assert "Vision" not in chart, labels
    assert labels == ["Kills", "Deaths", "Assists", "Damage", "Damage Tkn",
                      "Gold", "Towers"]
    assert chart["Kills"] == ("40", "25")
    assert chart["Towers"] == ("4", "3")


@pytest.mark.parametrize("viewport", _VIEWPORTS)
def test_arena_mock_chart_draws_no_vision_row(mock_server, pw_browser,
                                              viewport):
    chart, labels = _chart(mock_server, pw_browser, "arena", ARENA,
                           _identity, viewport)
    assert "Vision" not in chart, labels
    assert "Kills" in chart and "Gold" in chart, labels


def test_aram_game_with_a_vision_score_keeps_the_row(mock_server, pw_browser):
    # 553 recorded map-12 rows carry a vision score; that is real data.
    chart, labels = _chart(mock_server, pw_browser, "aram", ARAM,
                           _set_ally_vision(3), _VIEWPORTS[0])
    assert chart["Vision"] == ("3", "0"), labels
    assert labels.index("Vision") == labels.index("Gold") + 1


@pytest.mark.parametrize(
    "queue_id, game_mode",
    [(450, "ARAM"), (2400, "KIWI"), (1750, "CHERRY")],
)
def test_no_map_id_falls_back_to_the_queue(mock_server, pw_browser,
                                           queue_id, game_mode):
    # rewind_history holds a queue-2400 KIWI game with no mapId; the queue /
    # mode must carry the gate when the map is absent.
    chart, labels = _chart(mock_server, pw_browser, "aram", ARAM,
                           _no_map(queue_id, game_mode), _VIEWPORTS[0])
    assert "Vision" not in chart, labels


def test_sr_mock_keeps_the_vision_row(mock_server, pw_browser):
    ally, enemy = _vision_totals(SR)
    chart, labels = _chart(mock_server, pw_browser, "sr", SR, _identity,
                           _VIEWPORTS[0])
    assert chart["Vision"] == (str(ally), str(enemy)), labels


def test_sr_game_at_zero_vision_keeps_the_row(mock_server, pw_browser):
    # Wards are placeable on the Rift, so 0 vs 0 there is a real signal.
    chart, labels = _chart(mock_server, pw_browser, "sr", SR, _zero_vision,
                           _VIEWPORTS[0])
    assert chart["Vision"] == ("0", "0"), labels


def test_sr_payload_without_map_id_keeps_the_row(mock_server, pw_browser):
    chart, labels = _chart(mock_server, pw_browser, "sr", SR,
                           _no_map(420, "CLASSIC"), _VIEWPORTS[0])
    assert "Vision" in chart, labels
