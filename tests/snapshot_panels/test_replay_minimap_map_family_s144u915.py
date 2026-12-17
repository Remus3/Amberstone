"""Pin the Replay minimap's map to the game's family, on the headless render.

tests/snapshot_panels/test_replay_minimap_map_family_s144u915.py
S144-U-915 (s144 uiux). web/js/panels/replay_minimap.js mapKindForQueue
hand-kept ARAM 100 / 450 / 920 and no-map 2400 / 1700 / 1750, read from the
queue id alone. MEASURED 2026-12-16 in data/rewind_history.db (matches joined
to timeline_frames with a stored position): 7 ARAM Clash (720) games and 1
custom ARAM game (queue 0, game mode ARAM) on map 12, 3 legacy Arena (1710)
games on map 30 and 4 Nexus Blitz (1300) games on map 21 - every one of them
read "sr", so the Replay page drew its positions on the Summoner's Rift art.

Ruling pinned here (the pure-logic half is in
web/js/panels/replay_minimap.test.mjs, run by
tests/test_replay_minimap_crosscheck.py):
  - the map reads web/js/lib/match_family.js matchFamily over the match's queue id
    AND its stored game mode (core/replay_history.py match_detail serves
    both): an ARAM family game draws the ARAM art, an Arena game has no map;
  - Nexus Blitz (1300 / NEXUSBLITZ) and ARAM Mayhem (every id the queue
    table names ARAM Mayhem / KIWI) have no map, as 2400 had before;
  - an SR game keeps the Rift art (control).

Driven from the ?ui_mock=1 Replay fixture: the SR draft win (the one mock
match with stored positions) is served with its queue id and game mode
rewritten, so the positions are the fixture's own and only the family moves.
"""
from __future__ import annotations

import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_replay_list_table_names_s144u776 import (
    _DRAFT, _DRAFT_EVENTS, VIEWPORT, _pick)

_MAP_ART = ("/img/map/", "-minimap.svg")


def _open_as(pw_browser, mock_server, queue_id, game_mode):
    """The Replay page with the SR draft win served as (queue_id, game_mode).
    Returns (ctx, page, errors, art) - art collects every map art URL asked."""
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True, viewport=VIEWPORT)
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    art: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.on("request", lambda req: art.append(req.url)
            if any(s in req.url for s in _MAP_ART) else None)

    def _rewrite(route):
        resp = route.fetch()
        data = json.loads(resp.text())
        m = data["matches"][_DRAFT]
        m["queue_id"] = queue_id
        m["game_mode"] = game_mode
        route.fulfill(response=resp, body=json.dumps(data),
                      headers={**resp.headers,
                               "content-type": "application/json"})

    page.route("**/data/ui_mock/replay.json", _rewrite)
    page.goto(mock_server.url + "/?ui_mock=1#replay",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_selector("#replay-match-list .replay-match-row",
                           timeout=10_000)
    return ctx, page, errors, art


def _figure_hidden(page):
    return page.evaluate(
        "() => document.getElementById('replay-map-figure').hidden")


@pytest.mark.parametrize(("queue_id", "game_mode"), [
    (720, "ARAM"),       # ARAM Clash
    (720, ""),           # ARAM Clash, blank stored mode: the queue reads it
    (0, "ARAM"),         # custom game on Howling Abyss: the mode reads it
])
def test_aram_family_game_draws_the_aram_map(pw_browser, mock_server,
                                             queue_id, game_mode):
    ctx, page, errors, art = _open_as(pw_browser, mock_server,
                                      queue_id, game_mode)
    try:
        _pick(page, _DRAFT, _DRAFT_EVENTS)
        page.wait_for_function(
            "() => !document.getElementById('replay-map-figure').hidden"
            " && /^Map at /.test(document.getElementById('replay-map-clock')"
            ".textContent)", timeout=10_000)
        page.wait_for_timeout(200)
        assert art, "no map art requested"
        assert all(("map12" in u or "aram-minimap" in u) for u in art), art
        assert not any(("map11" in u or "sr-minimap" in u) for u in art), art
        assert not errors, f"page errors: {errors}"
    finally:
        ctx.close()


@pytest.mark.parametrize(("queue_id", "game_mode"), [
    (1710, "CHERRY"),     # legacy Arena queue the old list missed
    (1750, ""),           # live Arena queue, blank stored mode
    (0, "CHERRY"),        # Arena read from the stored mode alone
    (1300, "NEXUSBLITZ"), # Nexus Blitz, map 21
    (2405, "KIWI"),       # an ARAM Mayhem variant
])
def test_no_art_family_game_hides_the_map(pw_browser, mock_server,
                                          queue_id, game_mode):
    ctx, page, errors, art = _open_as(pw_browser, mock_server,
                                      queue_id, game_mode)
    try:
        _pick(page, _DRAFT, _DRAFT_EVENTS)
        page.wait_for_timeout(300)
        assert _figure_hidden(page) is True
        assert art == [], art
        assert not errors, f"page errors: {errors}"
    finally:
        ctx.close()


def test_sr_game_keeps_the_rift_map(pw_browser, mock_server):
    ctx, page, errors, art = _open_as(pw_browser, mock_server, 400, "CLASSIC")
    try:
        _pick(page, _DRAFT, _DRAFT_EVENTS)
        page.wait_for_function(
            "() => !document.getElementById('replay-map-figure').hidden",
            timeout=10_000)
        page.wait_for_timeout(200)
        assert art, "no map art requested"
        assert all(("map11" in u or "sr-minimap" in u) for u in art), art
        assert not errors, f"page errors: {errors}"
    finally:
        ctx.close()
