"""Pin the ui_mock Lobby YOUR MAINS card to the lobby fixture's own rows.

tests/snapshot_panels/test_lobby_mains_ui_mock_fixture_s144u797.py
S144-U-797 (s144 uiux): every other Lobby card on the ?ui_mock=1 page reads
web/data/ui_mock/lobby.json through _lobbyResolveLcu (web/js/main.js), but
_renderMains read only state.latest.lcu and then asked /api/mains. So the
audit page's YOUR MAINS card never showed the fixture:
  - with no live server behind it (a static server, the snapshot mock) it
    painted "Main champions unavailable.";
  - on the live dashboard it painted the operator's LIVE mains into a mock
    page.
The fixture's own block ("mains": {"tab", "you": [...]}) was read by nothing,
and its row shape ({"champion", "recent_result", "games", ...}) was not the
shape /api/mains serves ({"name", "last_match", "overall", "averaged"},
dashboard/routes_lobby_aux.py), so it could not have rendered anyway.
Measured on the parent (headless Chromium, ?ui_mock=1#lobby, 1920x920): the
list held one li, "Main champions unavailable.", and the page asked
/api/mains.

Contract pinned here:
  - lobby.json carries "main_champs" in the served /api/mains row shape, and
    no stale "mains" block; each row is internally consistent (wins + losses
    = games, a K/D/A total, a WIN / LOSS last match) and names no puuid;
  - on ?ui_mock=1#lobby with an empty state envelope the YOUR MAINS list
    paints the fixture's first four rows in fixture order (the renderer's
    four-row cap), with their RECENT result and KDA. Since S144-U-798 the
    mock page opens on PARTY MAINS (lobby.json is a party of 3, and the
    tab default follows the party size), so these pins select YOUR MAINS
    first, as the operator does;
  - the mock page never asks /api/mains (its answer would be live data);
  - an lcu.main_champs the state envelope carries still wins (the sim-fixture
    path every other lobby snapshot test seeds).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

VIEWPORT = {"width": 1920, "height": 920}
_FIXTURE = (Path(__file__).resolve().parents[2]
            / "web" / "data" / "ui_mock" / "lobby.json")
_ROW_KEYS = {"name", "champion_id", "icon", "last_match", "overall",
             "averaged"}
_AVG_KEYS = {"kp", "cs", "vision", "dmg", "cs_per_min", "avg5"}

_ROWS = """() => {
  const list = document.getElementById('lv-mainchamps-list');
  if (!list) return null;
  return [...list.querySelectorAll('li')].map((li) => {
    const img = li.querySelector('.lv-mc-icon img');
    const res = li.querySelector('.lv-mc-result');
    const kda = li.querySelector('.lv-mc-kda');
    return {
      cls: li.className,
      name: img ? img.getAttribute('alt') : null,
      result: res ? res.textContent.trim() : null,
      kda: kda ? kda.textContent.replace(/\\s+/g, '') : null,
      text: li.textContent.trim(),
    };
  });
}"""


def _fixture() -> dict:
    return json.loads(_FIXTURE.read_text(encoding="utf-8"))


def _open(pw_browser, mock_server, state):
    mock_server._store["data"] = state
    ctx = pw_browser.new_context(ignore_https_errors=True, viewport=VIEWPORT)
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    asked: list[str] = []
    page.on("request", lambda r: asked.append(r.url))
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + "/?ui_mock=1#lobby",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function("document.body.dataset.view === 'lobby'",
                           timeout=10_000)
    # S144-U-798: the mock lobby is a party of 3, so PARTY MAINS opens.
    page.click("#lv-mc-tab-you")
    return ctx, page, asked, errors


def _wait_rows(page, names):
    page.wait_for_function(
        "(want) => { const l = document.getElementById('lv-mainchamps-list');"
        " if (!l) return false;"
        " const got = [...l.querySelectorAll('.lv-mc-row .lv-mc-icon img')]"
        "   .map((i) => i.getAttribute('alt'));"
        " return JSON.stringify(got) === JSON.stringify(want); }",
        arg=names, timeout=10_000)


def test_fixture_carries_served_main_champs_rows():
    """lobby.json speaks /api/mains: main_champs rows, no stale block."""
    fx = _fixture()
    assert "mains" not in fx, "stale pre-/api/mains block still present"
    rows = fx.get("main_champs")
    assert isinstance(rows, list) and len(rows) >= 4
    for r in rows:
        assert set(r) == _ROW_KEYS, r
        assert isinstance(r["name"], str) and r["name"]
        assert isinstance(r["champion_id"], int) and r["champion_id"] > 0
        assert r["icon"] == "/icons/champions/" + r["name"] + ".png"
        lm = r["last_match"]
        assert set(lm) == {"result", "kda"}, lm
        assert lm["result"] in ("WIN", "LOSS")
        assert re.fullmatch(r"\d+/\d+/\d+", lm["kda"])
        ov = r["overall"]
        assert set(ov) == {"games", "wins", "losses", "total_kda"}
        assert ov["wins"] + ov["losses"] == ov["games"] > 0
        assert re.fullmatch(r"\d+/\d+/\d+", ov["total_kda"])
        assert set(r["averaged"]) == _AVG_KEYS
        assert r["averaged"]["avg5"] in ("A", "B", "C", "D", "F")
    # served order: most games first (routes_lobby_aux _query_mains_for_puuid)
    games = [r["overall"]["games"] for r in rows]
    assert games == sorted(games, reverse=True)
    blob = json.dumps(rows)
    assert "puuid" not in blob


def test_ui_mock_your_mains_paints_fixture_rows(pw_browser, mock_server):
    """Empty envelope: YOUR MAINS paints the fixture rows, never /api/mains."""
    rows = _fixture()["main_champs"][:4]
    names = [r["name"] for r in rows]
    ctx, page, asked, errors = _open(pw_browser, mock_server, {})
    try:
        _wait_rows(page, names)
        # let any late hydrate land before reading
        page.wait_for_timeout(1500)
        got = page.evaluate(_ROWS)
        assert [g["name"] for g in got] == names, got
        assert all(g["cls"] == "lv-mc-row" for g in got), got
        assert [g["result"] for g in got] == [
            r["last_match"]["result"] for r in rows]
        assert [g["kda"] for g in got] == [
            r["last_match"]["kda"] for r in rows]
        assert not any("unavailable" in g["text"] for g in got), got
        mains_asks = [u for u in asked if "/api/mains" in u]
        assert mains_asks == [], mains_asks
        assert errors == []
    finally:
        ctx.close()


def test_ui_mock_state_main_champs_still_win(pw_browser, mock_server):
    """An lcu.main_champs the envelope carries beats the lobby fixture."""
    seeded = [{"name": "Ashe", "champion_id": 22,
               "icon": "/icons/champions/Ashe.png",
               "last_match": {"result": "WIN", "kda": "3/1/9"},
               "overall": {"games": 5, "wins": 3, "losses": 2,
                           "total_kda": "20/9/41"},
               "averaged": {"kp": 50.0, "cs": 150, "vision": 10.0,
                            "dmg": 20000, "cs_per_min": 6.0, "avg5": "B"}}]
    ctx, page, _asked, errors = _open(
        pw_browser, mock_server, {"lcu": {"main_champs": seeded}})
    try:
        _wait_rows(page, ["Ashe"])
        page.wait_for_timeout(1500)
        got = page.evaluate(_ROWS)
        assert [g["name"] for g in got] == ["Ashe"], got
        assert errors == []
    finally:
        ctx.close()
