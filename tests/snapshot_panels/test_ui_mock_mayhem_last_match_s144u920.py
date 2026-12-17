"""
tests/snapshot_panels/test_ui_mock_mayhem_last_match_s144u920.py
The Post Game Review has an ARAM Mayhem mock (session 144, lane uiux,
S144-U-920).

THE GAP. The ?ui_mock=1&mode=<x>#last-match audit path had fixtures for
SR, ARAM, Arena, TFT and Brawl, none for ARAM Mayhem (queue 2400, game mode
KIWI, stored by performance_tracker.save_rating as mode ARAM). Mayhem is the
one ARAM game that carries augments and no rune page, so the loadout card's
augment branch (web/js/panels/pgr_loadout.js _isAugmentMode reading
enriched.arena_augments) and the roster's augment column
(web/js/panels/last_match.js rosterHasAug) on an ARAM roster had no audit
render and no pin. 173 of the recorded queue-2400 games in
match_history.db carry a full LCU detail: every participant picked four
augments (playerAugment1-4, 5-6 zero) and every perk / style id is 0.

THE FIX. ?ui_mock=1&mode=mayhem loads web/data/ui_mock/last_match_mayhem.json,
which is exactly dashboard/builders_last_match.py _build_last_match() over a
temporary store holding one real Mayhem game the way save_rating stored it
(the newest recorded queue-2400 row: mode ARAM, Caitlyn 13/13/15, 17:13,
CS 50 at 2.9, unspent gold 286 at 17 per minute, KP 55, grade D, coach
action "POKE PHASE"), its enriched block built by the REAL _enrich_from_lcu
over a synthetic LCU detail carrying that game's own numbers (champions,
spells, items, augments, damage, team rows, mutator, version), and the same
real 20-game Quick Review baseline the SR / ARAM / Brawl pins use. Every
name, puuid and the game id are synthetic (RM-906); the stamps are moved to
a synthetic date.

Pinned here:
  - the fixture equals the producer's payload for that store (enricher not
    stubbed), key order included;
  - the store value shapes, the KIWI / 2400 / map 12 enriched header, four
    augments on every roster row and an all-zero rune page;
  - under ?ui_mock=1&mode=mayhem#last-match, with the augment dictionary
    the live route builds from the tracked cherry_augments.json, the
    loadout card headlines the four augments by name (no rune row), every
    roster row draws its four augment icons, the hero reads the producer's
    grade / KP / CS per minute, at 1920x1080 and 1920x920 with no page
    error and no horizontal overflow.
"""
import calendar
import json
import re
import sqlite3
import time
import types
from datetime import datetime, timezone
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_ui_mock_brawl_last_match_shape import (
    _SCHEMA,
    HISTORY,
)

ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURE = ROOT / "web" / "data" / "ui_mock" / "last_match_mayhem.json"

TRACKED = "synthetic-tracked-player"
ME_PID = 4
GAME_ID = 9006
CREATION_DATE = "2026-10-27T16:00:00.000Z"
DURATION_S = 1033
# The store stamps the game end in local time (UTC-5 here, synthetic).
STORE_STAMP = "2026-10-27 11:17:13"
STORE_UTC_OFFSET_S = -5 * 3600
INGESTED_AT = "2026-10-27T11:18:20"

# The recorded store row's own scalars (save_rating: the Live Client CS,
# the unspent end-of-game gold and a whole gold per minute from it).
STORE_CS = 50
STORE_CS_PER_MIN = 2.9
STORE_GOLD = 286
COACH_ACTION = "POKE PHASE"

# One row per participant, in participant order (the recorded game):
# (pid, team, champ, name, level, k, d, a, minions, gold_earned,
#  dmg_to_champs, dmg_taken, vision, items0-6, spell1, spell2, augments1-6,
#  lane, role)
PLAYERS = [
    (1, 100, 9, "SampleOne", 17, 3, 12, 18, 14, 13896, 21080, 26325, 5,
     [3118, 3157, 3020, 3089, 1058, 3145, 3330], 4, 21,
     [1030, 2132, 1211, 1018, 0, 0], "SUPPORT"),
    (2, 100, 50, "SampleTwo", 18, 3, 12, 20, 16, 13973, 9722, 68324, 0,
     [6657, 3111, 3116, 3065, 4633, 1031, 2052], 4, 32,
     [1041, 2137, 1020, 2087, 0, 0], "SUPPORT"),
    (3, 100, 24, "SampleThree", 18, 17, 17, 19, 21, 17913, 38148, 52594, 0,
     [3078, 3111, 6610, 3053, 3091, 3161, 2052], 14, 4,
     [1058, 1063, 1068, 1332, 0, 0], "SUPPORT"),
    (4, 100, 51, "SamplePlayer", 18, 13, 13, 15, 58, 16583, 30824, 28312, 0,
     [6676, 2523, 3046, 3153, 6672, 1043, 0], 4, 32,
     [2072, 1328, 1133, 1048, 0, 0], "SUPPORT"),
    (5, 100, 203, "SampleFive", 18, 15, 12, 16, 65, 18324, 32206, 31578, 0,
     [6672, 3031, 3006, 3153, 3091, 3065, 2052], 4, 6,
     [1019, 1079, 1336, 1225, 0, 0], "DUO"),
    (6, 200, 68, "MockFoeA", 18, 16, 12, 28, 27, 17144, 44709, 29569, 0,
     [6653, 3157, 4645, 3116, 3008, 4633, 2052], 4, 6,
     [1045, 1129, 1238, 1332, 0, 0], "SUPPORT"),
    (7, 200, 90, "MockFoeB", 18, 1, 11, 35, 57, 15221, 21763, 27274, 0,
     [3070, 3118, 6653, 2503, 3089, 0, 2052], 21, 4,
     [1030, 1390, 1074, 1045, 0, 0], "SUPPORT"),
    (8, 200, 79, "MockFoeC", 18, 12, 12, 24, 25, 15714, 24776, 46155, 0,
     [3152, 4645, 6655, 3003, 3145, 3113, 2052], 32, 4,
     [2006, 1311, 1375, 1041, 0, 0], "SUPPORT"),
    (9, 200, 112, "MockFoeD", 18, 20, 7, 35, 21, 18200, 66804, 20087, 0,
     [228002, 2503, 3158, 4645, 3165, 0, 2052], 4, 32,
     [1156, 2083, 1084, 1389, 0, 0], "SUPPORT"),
    (10, 200, 523, "MockFoeE", 18, 17, 9, 25, 86, 17900, 33673, 24341, 0,
     [6676, 3006, 3031, 3153, 6672, 0, 2052], 32, 4,
     [1225, 1356, 2010, 1115, 0, 0], "SUPPORT"),
]

# The operator's own stat keys beyond the roster columns. The recorded
# Mayhem detail sends no totalHealsOnTeammates /
# totalDamageShieldedOnTeammates key, so neither is sent here.
ME_EXTRA = {
    "physicalDamageDealtToChampions": 29298,
    "magicDamageDealtToChampions": 893,
    "trueDamageDealtToChampions": 632,
    "damageSelfMitigated": 8008, "damageDealtToObjectives": 4264,
    "damageDealtToTurrets": 4264, "totalHeal": 1833,
    "totalUnitsHealed": 1, "wardsPlaced": 0, "wardsKilled": 0,
    "visionWardsBoughtInGame": 0,
    "gameEndedInSurrender": False, "gameEndedInEarlySurrender": False,
}

# (teamId, win, firstBlood, firstTower, firstInhibitor, inhib, tower)
TEAMS = [
    (100, "Fail", False, False, True, 1, 4),
    (200, "Win", True, True, False, 1, 4),
]


def _creation_ms():
    dt = datetime.strptime(CREATION_DATE, "%Y-%m-%dT%H:%M:%S.%fZ")
    return int(dt.replace(tzinfo=timezone.utc).timestamp() * 1000)


def _detail():
    """A synthetic LCU match detail carrying the recorded Mayhem game."""
    idents, parts = [], []
    for (pid, team, champ, name, lvl, k, d, a, mins, gold, dmg, taken, vis,
         items, sp1, sp2, augs, role) in PLAYERS:
        idents.append({"participantId": pid, "player": {
            "gameName": name, "tagLine": "MOCK", "summonerName": "",
            "puuid": (TRACKED if pid == ME_PID
                      else f"synthetic-player-{pid}"),
            "platformId": "MOCK"}})
        stats = {"participantId": pid, "win": team == 200,
                 "champLevel": lvl, "kills": k, "deaths": d, "assists": a,
                 "totalMinionsKilled": mins, "neutralMinionsKilled": 0,
                 "goldEarned": gold, "totalDamageDealtToChampions": dmg,
                 "totalDamageTaken": taken, "visionScore": vis}
        stats.update({f"item{i}": v for i, v in enumerate(items)})
        # ARAM Mayhem has no rune page: every perk and style id is 0.
        stats.update({f"perk{i}": 0 for i in range(6)})
        stats.update({"perkPrimaryStyle": 0, "perkSubStyle": 0})
        stats.update({f"playerAugment{i + 1}": v for i, v in enumerate(augs)})
        stats.update({"playerSubteamId": 0, "subteamPlacement": 0})
        if pid == ME_PID:
            stats.update(ME_EXTRA)
        parts.append({"participantId": pid, "teamId": team,
                      "championId": champ, "spell1Id": sp1, "spell2Id": sp2,
                      "stats": stats,
                      "timeline": {"lane": "NONE", "role": role}})
    teams = []
    for (tid, win, fb, ft, finh, inh, tw) in TEAMS:
        teams.append({
            "teamId": tid, "win": win, "firstBlood": fb, "firstTower": ft,
            "firstBaron": False, "firstDargon": False,
            "firstInhibitor": finh, "baronKills": 0, "dragonKills": 0,
            "towerKills": tw, "inhibitorKills": inh, "riftHeraldKills": 0,
            "hordeKills": 0, "vilemawKills": 0,
            "dominionVictoryScore": 0, "bans": []})
    return {
        "gameId": GAME_ID, "platformId": "MOCK", "gameMode": "KIWI",
        "gameType": "MATCHED_GAME", "queueId": 2400, "mapId": 12,
        "seasonId": 0, "gameDuration": DURATION_S,
        "gameCreation": _creation_ms(), "gameCreationDate": CREATION_DATE,
        "gameVersion": "16.15.801.3452",
        "gameModeMutators": ["mapskin_map12_bloom"],
        "endOfGameResult": "GameComplete",
        "participantIdentities": idents, "participants": parts,
        "teams": teams,
    }


def _store_row():
    """The match_history.db row save_rating wrote for the recorded game
    (ARAM branch: Mayhem is stored as mode ARAM)."""
    import performance_tracker as pt

    det = _detail()
    me = next(p for p in PLAYERS if p[0] == ME_PID)
    kills, deaths, assists = me[5], me[6], me[7]
    team_kills = sum(p[5] for p in PLAYERS if p[1] == me[1])
    game_mins = max(1.0, DURATION_S / 60)
    gpm = round(STORE_GOLD / game_mins)
    stats = {"cs_per_min": STORE_CS_PER_MIN, "deaths": deaths,
             "kills": kills, "assists": assists, "game_mins": game_mins,
             "ally_kills_total": team_kills, "gold_per_min": gpm}
    grade, _notes = pt.calculate_aram_rating(stats)
    kp = round((kills + assists) / max(1, team_kills) * 100)
    raw = {"coach_action": COACH_ACTION, "game_mode": "KIWI",
           "lcu_match_detail": det, "tracked_puuid": TRACKED,
           "lcu_ingested_at": INGESTED_AT}
    return {
        "id": GAME_ID, "timestamp": STORE_STAMP, "mode": "ARAM",
        "champion": "Caitlyn", "grade": grade,
        "kda_str": f"{kills}/{deaths}/{assists}",
        "game_time_s": float(DURATION_S), "kills": kills, "deaths": deaths,
        "assists": assists, "cs": STORE_CS, "cs_per_min": STORE_CS_PER_MIN,
        "gold": STORE_GOLD, "gold_per_min": gpm, "kp_pct": kp,
        "label": pt.GRADE_LABEL[grade], "raw_data": json.dumps(raw),
    }


def _producer(tmp_path, monkeypatch):
    from dashboard import builders_last_match as blm

    row = _store_row()
    db = tmp_path / "data" / "match_history.db"
    db.parent.mkdir(parents=True)
    conn = sqlite3.connect(db)
    conn.execute(_SCHEMA)
    cols = ("id, timestamp, mode, champion, grade, kda_str, game_time_s, "
            "kills, deaths, assists, cs, cs_per_min, gold, gold_per_min, "
            "kp_pct, label, raw_data")
    conn.execute(f"INSERT INTO matches ({cols}) VALUES "
                 f"({', '.join('?' * 17)})",
                 tuple(row[c.strip()] for c in cols.split(",")))
    for i, (mode, grade, k, d, a, cs, cspm) in enumerate(HISTORY):
        conn.execute(
            "INSERT INTO matches (id, timestamp, mode, champion, grade, "
            "kills, deaths, assists, cs, cs_per_min) VALUES "
            "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (row["id"] - 1 - i, f"2026-05-{24 - i // 6:02d} "
             f"{20 - (i % 6) * 3:02d}:00:00", mode, "Synthetic", grade,
             k, d, a, cs, cspm))
    conn.commit()
    conn.close()

    monkeypatch.setattr(blm, "_APP_DIR", tmp_path)
    monkeypatch.setattr(blm, "_latest_tft_record", lambda: None)
    monkeypatch.setattr(blm, "_attach_match_timeline", lambda *a, **k: None)
    # S144-U-929: the later-game guard reads the row stamp on the box's own
    # clock; this fixture's stamp is UTC-5 by declaration, so the guard is
    # run on that clock (else a UTC CI box reads the row as saved 5 h
    # before its own game and drops the detail).
    from dashboard import builders_lcu_enrich as ble
    monkeypatch.setattr(ble, "time", types.SimpleNamespace(
        strptime=time.strptime,
        mktime=lambda st: calendar.timegm(st) - STORE_UTC_OFFSET_S))
    try:
        out = blm._build_last_match(20)
    finally:
        cached = getattr(blm._DB_CONN_LOCAL, "conns", {}).pop(str(db), None)
        if cached is not None:
            cached.close()
    return out


def _fixture():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_the_fixture_is_the_producer_payload(tmp_path, monkeypatch):
    fx = _fixture()
    out = _producer(tmp_path, monkeypatch)
    want = {k: v for k, v in fx.items() if k not in ("mock", "note")}
    assert list(fx)[:2] == ["mock", "note"]
    assert fx["mock"] is True
    assert list(want) == list(out), (list(want), list(out))
    assert list(want["match"]) == list(out["match"])
    # json.dumps keeps key order, so order drift fails too.
    assert json.dumps(want["match"]["enriched"]) == json.dumps(
        out["match"]["enriched"])
    assert want == out


def test_the_recorded_grade_is_the_store_grade():
    # The recorded row was graded D by calculate_aram_rating; the
    # derivation above must agree, or the store row is not the record.
    assert _store_row()["grade"] == "D"
    assert _store_row()["kp_pct"] == 55
    assert _store_row()["gold_per_min"] == 17


def test_the_match_scalars_carry_the_store_value_shapes():
    m = _fixture()["match"]
    assert m["mode"] == "ARAM"
    assert re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d", m["timestamp"])
    assert (m["cs"], m["cs_per_min"], m["gold"]) == (
        STORE_CS, STORE_CS_PER_MIN, STORE_GOLD)
    assert m["kda_str"] == f"{m['kills']}/{m['deaths']}/{m['assists']}"
    assert m["match_id"] == f"MOCK_{GAME_ID}"
    e = m["enriched"]
    assert (e["queue_id"], e["map_id"], e["game_mode"]) == (2400, 12, "KIWI")
    assert e["game_duration_s"] == m["duration_s"] == DURATION_S
    assert e["game_creation_ts"] == _creation_ms()


def test_every_row_picked_four_augments_and_no_rune_page():
    e = _fixture()["match"]["enriched"]
    assert len(e["roster"]) == 10
    for r in e["roster"]:
        assert len(r["augments"]) == 6, r
        assert all(x > 0 for x in r["augments"][:4]), r
        assert r["augments"][4:] == [0, 0], r
    assert e["arena_augments"] == [2072, 1328, 1133, 1048, 0, 0]
    runes = e["runes"]
    assert runes["keystone"] == 0 and runes["primary_style"] == 0
    assert not any(runes["primary"]) and not any(runes["secondary"])
    for t in e["teams"]:
        assert t["bans"] == [], t


def _augment_dict_body():
    """What GET /api/dictionary/augments sends: the live route handler
    over the tracked current-patch cherry_augments.json."""
    from dashboard import routes_dictionary as rd

    sent = {}

    class _H:
        def _send(self, code, body, ctype, **_kw):
            sent["code"], sent["body"] = code, body

    rd._serve_augments(_H())
    assert sent["code"] == 200, sent
    return sent["body"]


def test_every_recorded_augment_resolves_in_the_dictionary():
    augs = json.loads(_augment_dict_body())["augments"]
    e = _fixture()["match"]["enriched"]
    for r in e["roster"]:
        for aid in r["augments"][:4]:
            assert augs.get(str(aid), {}).get("name"), aid


_READ = """() => {
  const txt = (id) => {
    const el = document.getElementById(id);
    return el ? el.textContent.trim() : null;
  };
  const host = document.getElementById('pgr-loadout-mount');
  const sub = host ? host.querySelector('.pld-sub') : null;
  const rows = Array.from(document.querySelectorAll('.lm-tc-augs'));
  return {
    tag: txt('lm-mode-tag'),
    grade: txt('lm-grade-badge'),
    kp: txt('lm-kp'),
    cspm: txt('lm-cs-per-min'),
    sub: sub ? sub.textContent.trim() : null,
    runeRow: !!(host && host.querySelector('.pld-row-runes')),
    augTitles: host ? Array.from(host.querySelectorAll('.pld-aug'))
      .map((a) => a.getAttribute('title') || a.textContent.trim()) : [],
    labels: host ? Array.from(host.querySelectorAll('.pld-label'))
      .map((l) => l.textContent.trim()) : [],
    rosterAugCells: rows.length,
    rosterAugIcons: rows.map((r) => r.querySelectorAll('img').length),
    pageOverflow: document.documentElement.scrollWidth - window.innerWidth,
  };
}"""


@pytest.mark.parametrize("height", [1080, 920])
def test_the_mayhem_mock_headlines_augments_on_card_and_roster(
        mock_server, pw_browser, height):
    fx = _fixture()
    m = fx["match"]
    body = _augment_dict_body()
    names = json.loads(body)["augments"]
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/dictionary/augments",
               lambda r: r.fulfill(status=200, content_type="application/json",
                                   body=body))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=mayhem#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(() => { const h = document.getElementById('pgr-loadout-mount');"
            " return !!(h && !h.hidden && h.querySelector('.pld-aug'))"
            " && document.querySelectorAll('.lm-tc-augs img').length > 0;"
            " })()",
            timeout=10_000,
        )
        r = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert r["grade"] == m["grade"], r
    assert r["kp"] == f"{int(m['kp_pct'])}%", r
    assert r["cspm"] == f"{m['cs_per_min']:.1f}", r
    assert r["sub"] == "Caitlyn . augments + spells (descriptive)", r
    assert r["runeRow"] is False, r
    assert r["labels"] == ["Augments", "Spells"], r
    want = [names[str(a)]["name"] for a in m["enriched"]["arena_augments"]
            if a]
    assert len(want) == 4
    for name, title in zip(want, r["augTitles"], strict=True):
        assert name in title, (name, title)
    assert r["rosterAugCells"] == 10, r
    assert r["rosterAugIcons"] == [4] * 10, r
    assert r["pageOverflow"] <= 0, r
