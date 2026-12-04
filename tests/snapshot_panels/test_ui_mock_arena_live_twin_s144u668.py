"""
tests/snapshot_panels/test_ui_mock_arena_live_twin_s144u668.py
S144-U-668 (session 144, lane uiux): a served-shape Arena Active Match
ui_mock twin, ?ui_mock=1&mode=arena_live.

THE GAP. The only Arena audit page, ?ui_mock=1&mode=arena
(web/data/ui_mock/active_match_arena.json), carries an invented coach with
all four directive lines (action / immediate / next / objective) filled.
The Arena coach never serves that: the recorded live row
(tests/snapshot_panels/fixtures/arena_served.json) carries no immediate /
next, every B4 imperative null, the clock as game_time_s seconds only and
an 18-row teams list. Four s144 fixes (S144-U-661 subtitle clock, U-662
CALL pane, U-663 ward strip, U-665 spike curve) were found only on that
served row, and their pins had to splice the ui_mock fixture's Jinx-at-7:24
liveclient under a Vayne-at-18:27 coach. No audit page showed a real Arena
tick.

THE TWIN. web/data/ui_mock/active_match_arena_live.json:
  - coach = the recorded served row's coach, verbatim;
  - liveclient = dashboard/_liveclient.py liveclient_summary() over the
    synthetic :2999-shaped envelope below, which reproduces the served row
    through the REAL Arena parser (coaches/arena_coach.py
    _parse_arena_state): the same 18 champions in the same order, each
    row's item names, dead flags, partner flags, the tracked player's
    level 15 / gold 250 / K/D/A 5/9/5 / hp_pct 3 and alive_teams 6.
The audit fixture active_match_arena.json is unchanged (its directive
lines feed the overlay contrast pins).

Measured, not invented, and where each value comes from:
  - item ids: each served item NAME resolved to the one id DDragon 16.23.1
    marks legal on map 30 (every name resolves to exactly one);
  - team strings: the record measures only "same team as me or not"; the
    six rows it flags as me-or-partner (all six dead) share "ORDER", the
    twelve alive rows "CHAOS" (the coach's own default team id is ORDER);
  - the other seventeen rows' level and K/D/A: one real 16-player queue-1700
    game from data/rewind_history.db (levels from its 18:00 frame, K/D/A
    from CHAMPION_KILL events up to 1 107 716 ms) for rows 2-17 in
    participant order, and the first participant of the next such game for
    row 18 (the record has eighteen rows, the store's lobbies sixteen);
  - HP 57 / 1880 and mana 696 / 696: DDragon Vayne base stats at level 15
    (no item on the row grants HP), 57 the least HP that reads hp_pct 3.
No game id, match id, puuid or Riot ID is copied (RM-906); every name is a
synthetic Sample* string.

Reverses if: the Arena coach starts serving directive lines or a
game_time string (re-record the twin), or the served row is re-recorded
(regenerate this twin from it).
"""
import copy
import json
import time
from pathlib import Path
from unittest import mock

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_HERE = Path(__file__).parent
_ROOT = _HERE.parent.parent
_TWIN = _ROOT / "web" / "data" / "ui_mock" / "active_match_arena_live.json"
_SERVED = _HERE / "fixtures" / "arena_served.json"
_AUDIT = _ROOT / "web" / "data" / "ui_mock" / "active_match_arena.json"

_ME = "SamplePlayer"
# name, championName, DDragon id, team, level, (kills, deaths, assists), dead
_ROWS = [
    (_ME, "Vayne", "Vayne", "ORDER", 15, (5, 9, 5), True),
    ("SampleArena02", "Teemo", "Teemo", "CHAOS", 17, (8, 6, 6), False),
    ("SampleArena03", "Caitlyn", "Caitlyn", "CHAOS", 17, (5, 4, 9), False),
    ("SampleArena04", "Viego", "Viego", "CHAOS", 16, (7, 11, 7), False),
    ("SampleArena05", "Syndra", "Syndra", "ORDER", 16, (7, 7, 7), True),
    ("SampleArena06", "Kai'Sa", "Kaisa", "CHAOS", 17, (6, 5, 10), False),
    ("SampleArena07", "Hwei", "Hwei", "CHAOS", 17, (10, 10, 6), False),
    ("SampleArena08", "Ekko", "Ekko", "CHAOS", 17, (11, 3, 10), False),
    ("SampleArena09", "Renekton", "Renekton", "ORDER", 17, (11, 5, 10), True),
    ("SampleArena10", "Aurora", "Aurora", "CHAOS", 13, (1, 6, 6), False),
    ("SampleArena11", "Pantheon", "Pantheon", "CHAOS", 17, (8, 7, 12), False),
    ("SampleArena12", "Gragas", "Gragas", "CHAOS", 17, (12, 4, 8), False),
    ("SampleArena13", "Nautilus", "Nautilus", "ORDER", 13, (1, 7, 2), True),
    ("SampleArena14", "Draven", "Draven", "CHAOS", 13, (2, 6, 1), False),
    ("SampleArena15", "Renata Glasc", "Renata", "CHAOS", 13, (1, 7, 1),
     False),
    ("SampleArena16", "Seraphine", "Seraphine", "CHAOS", 13, (0, 6, 2),
     False),
    ("SampleArena17", "Jinx", "Jinx", "ORDER", 13, (6, 5, 1), True),
    ("SampleArena18", "Leona", "Leona", "ORDER", 13, (0, 5, 5), True),
]
_ARENA_MAP = "30"
_GAME_TIME = 1107.716796875
# Keys whose value comes from the static build tables (item_advisor and the
# DS next-buy fallback), not from the envelope.
_TABLE_KEYS = ("sr_items", "sr_boots_phase", "sr_boots_swap")


def _served() -> dict:
    return json.loads(_SERVED.read_text(encoding="utf-8"))


def _twin() -> dict:
    return json.loads(_TWIN.read_text(encoding="utf-8"))


def _arena_item_ids() -> dict:
    """Item name -> the one id DDragon marks legal on the Arena map."""
    ver = (_ROOT / "data" / "daemon_slayer" / "current.txt").read_text(
        encoding="utf-8").strip()
    doc = json.loads((_ROOT / "data" / "daemon_slayer" / ver / "items.json")
                     .read_text(encoding="utf-8"))
    out: dict = {}
    for iid, row in doc.get("data", doc).items():
        if (row.get("maps") or {}).get(_ARENA_MAP):
            out.setdefault(row.get("name"), []).append(int(iid))
    return out


def _raw_envelope() -> dict:
    """A synthetic Live Client allgamedata frame, shaped like :2999's."""
    teams = _served()["coach"]["teams"]
    ids = _arena_item_ids()
    players = []
    for row, served in zip(_ROWS, teams, strict=True):
        name, champ, raw, team, level, (k, d, a), dead = row
        items = []
        for slot, item_name in enumerate(served["items"]):
            (iid,) = ids[item_name]
            items.append({"itemID": iid, "slot": slot,
                          "displayName": item_name})
        players.append({
            "summonerName": name, "riotIdGameName": name,
            "championName": champ,
            "rawChampionName": "game_character_displayname_" + raw,
            "team": team, "level": level, "position": "", "isDead": dead,
            "scores": {"kills": k, "deaths": d, "assists": a,
                       "creepScore": 0},
            "items": items,
        })
    return {
        "activePlayer": {
            "summonerName": _ME, "riotIdGameName": _ME,
            "level": 15, "currentGold": 250,
            "championStats": {
                "currentHealth": 57, "maxHealth": 1880,
                "resourceValue": 696, "resourceMax": 696,
                "resourceType": "MANA",
            },
        },
        "allPlayers": players,
        "events": {"Events": []},
        "gameData": {"gameMode": "CHERRY", "gameTime": _GAME_TIME,
                     "mapNumber": 30},
    }


def _produced() -> dict:
    from core.liveclient_cache import Snapshot
    from dashboard._liveclient import liveclient_summary
    snap = Snapshot(data=_raw_envelope(), ts=time.time())
    with mock.patch("core.liveclient_cache.get", return_value=snap):
        return liveclient_summary()


def _build_twin() -> dict:
    """The twin as this module defines it (used to write the file)."""
    return {
        "mock": True,
        "note": (
            "Active Match Arena SERVED-SHAPE twin (S144-U-668), activated via"
            " ?ui_mock=1&mode=arena_live. coach is the recorded live Arena"
            " row verbatim (tests/snapshot_panels/fixtures/arena_served.json:"
            " no immediate / next, B4 imperatives null, game_time_s only)."
            " liveclient is dashboard/_liveclient.py liveclient_summary()"
            " output over a synthetic Live Client envelope that reproduces"
            " that row through coaches/arena_coach.py _parse_arena_state."
            " Provenance and pins:"
            " tests/snapshot_panels/test_ui_mock_arena_live_twin_s144u668.py."
            " The directive audit fixture is active_match_arena.json."),
        "mode": "arena",
        "phase": "InProgress",
        "coach": copy.deepcopy(_served()["coach"]),
        "liveclient": _produced(),
        "summoner_cooldowns": [],
    }


def _strip(d: dict) -> dict:
    return {k: v for k, v in d.items() if k not in _TABLE_KEYS}


# -- fixture contract ---------------------------------------------------


def test_twin_is_ascii_lf():
    raw = _TWIN.read_bytes()
    assert all(b < 128 for b in raw), "non-ASCII byte in the twin"
    assert b"\r" not in raw, "CR in the twin"


def test_twin_coach_is_the_served_row_verbatim():
    assert _twin()["coach"] == _served()["coach"]
    assert _twin()["mode"] == "arena" and _twin()["phase"] == "InProgress"


def test_twin_liveclient_is_what_the_producer_sends():
    want = _produced()
    got = _twin()["liveclient"]
    # Anchor: the producer really ran (an empty dict is its failure value).
    assert want.get("hp_max") == 1880 and len(want.get("allPlayers")) == 18
    assert want.get("game_mode") == "CHERRY"
    assert want.get("game_time_s") == 1107
    assert _strip(got) == _strip(want)
    assert sorted(k for k in got if k in _TABLE_KEYS) == sorted(
        k for k in want if k in _TABLE_KEYS)
    for row in got.get("sr_items", []):
        assert set(row) == {"name", "owned", "next"}, row


def test_twin_carries_no_raw_envelope_key():
    from dashboard._liveclient import _lean_roster
    lc = _twin()["liveclient"]
    assert "gameData" not in lc
    assert set(lc["activePlayer"]) == {"summonerName", "riotIdGameName"}
    lean = set(_lean_roster([{}])[0])
    for row in lc["allPlayers"]:
        assert set(row) == lean, row


def test_envelope_reproduces_the_served_row_through_the_arena_parser():
    from coaches.arena_coach import _parse_arena_state
    st = _parse_arena_state(_raw_envelope())
    coach = _served()["coach"]
    got = [{k: t[k] for k in ("name", "hp_pct", "is_you", "is_partner",
                              "is_dead", "is_next_opponent", "items")}
           for t in st["teams"]]
    assert got == coach["teams"]
    assert (st["champion"], st["level"], st["gold"], st["kda"]) == (
        coach["champion"], coach["level"], coach["gold"], coach["kda"])
    assert st["hp_pct"] == coach["hp_pct"]
    assert st["alive_teams"] == coach["alive_teams"]
    assert st["game_seconds"] == pytest.approx(coach["game_time_s"])


def test_every_served_item_name_has_one_arena_id():
    ids = _arena_item_ids()
    for t in _served()["coach"]["teams"]:
        for name in t["items"]:
            assert len(ids.get(name, [])) == 1, (name, ids.get(name))


def test_twin_names_are_synthetic():
    names = {r["summonerName"] for r in _twin()["liveclient"]["allPlayers"]}
    names |= {r["riotIdGameName"]
              for r in _twin()["liveclient"]["allPlayers"]}
    assert names and all(n.startswith("Sample") for n in names), names


def test_audit_fixture_still_carries_the_directive_lines():
    coach = json.loads(_AUDIT.read_text(encoding="utf-8"))["coach"]
    for k in ("action", "immediate", "next", "objective"):
        assert coach.get(k), k


# -- headless render ----------------------------------------------------


_PROBE = """() => {
  const txt = (id) => ((document.getElementById(id) || {}).textContent
    || '').replace(/\\s+/g, ' ').trim();
  const shown = (id) => { const el = document.getElementById(id);
    return !!el && el.checkVisibility(); };
  return {
    sub: txt('am-sub'),
    call: txt('am-call-body'),
    ward: shown('am-ward-heat'),
    curve: shown('am-spike-curve'),
    overflow: document.documentElement.scrollWidth
      - document.documentElement.clientWidth,
  };
}"""


def _render(pw_browser, mock_server, query, viewport):
    mock_server._store["data"] = {}
    w, h = viewport
    ctx = pw_browser.new_context(viewport={"width": w, "height": h})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list = []
    asked: list = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.on("request", lambda req: asked.append(req.url))
    try:
        page.goto(mock_server.url + "/" + query + "#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(document.getElementById('am-sub')?.textContent || '')"
            ".indexOf('InProgress') >= 0"
            " && document.querySelector('#view-active-match .am-map-shell')",
            timeout=10_000)
        page.wait_for_timeout(1200)
        got = page.evaluate(_PROBE)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return got, asked


@pytest.mark.parametrize("viewport", [(1920, 920), (1920, 1080)])
def test_twin_renders_the_served_arena_tick(mock_server, pw_browser,
                                            viewport):
    got, asked = _render(pw_browser, mock_server,
                         "?ui_mock=1&mode=arena_live", viewport)
    assert any("active_match_arena_live.json" in u for u in asked), asked
    # U-661: the subtitle names the served clock (18:27.7 -> 18:28).
    assert got["sub"] == "ARENA - Vayne - 18:28 - phase InProgress", got
    # U-662: a ticked Arena row never claims to be waiting for a tick. The
    # B4 client gate (live_directive_gate.js directivesAllowed) reads the
    # page's /api/state, which is empty under ui_mock, so the twin shows the
    # no-feed wording; a real live tick reads "live calls are off in game"
    # (pinned on the served row by test_arena_served_call_pane_s144u662.py).
    assert "waiting for coach tick" not in got["call"].lower(), got
    assert got["call"] == "COACHrunning - no call this tick", got
    # U-663 / U-665: no ward strip, no spike curve in Arena.
    assert not got["ward"], got
    assert not got["curve"], got
    assert got["overflow"] <= 0, got
