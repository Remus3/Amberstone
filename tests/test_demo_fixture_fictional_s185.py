"""s185 - the outward-screenshot demo data is synthetic and carries only fictional names.

data/demo/amberstone_app_demo.json feeds the site and ATLAS screenshots
(tools/capture_amberstone_demo_shots.py). It is public, so it must never carry
a real Riot ID, PUUID or match id. The guards:

- every ``name#tag`` string in the fixture is in the fictional set that
  data/demo/README.md publishes;
- no PUUID-shaped or match-id-shaped string appears;
- no Riot ID found in the local logs/ (gitignored, absent on CI; the scan is
  skip-safe) appears in the fixture;
- the fixture keeps the public-app compliance envelope: no augment and no
  rate keys, no lobby origin;
- the shape matches what the renderer reads (positive control so an empty
  fixture cannot pass);
- the League game (C29, ``lol_post_game``) keeps only the local player's own
  rows, names only fictional players in its events, carries no rank field, and
  uses champion / item / rune / spell names that exist in the tracked DDragon
  data for the fixture's patch.

ASCII only.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEMO_DIR = ROOT / "data" / "demo"
FIXTURE = DEMO_DIR / "amberstone_app_demo.json"
README = DEMO_DIR / "README.md"
LOGS = ROOT / "logs"

FICTIONAL = frozenset({"Lantern#AMB1", "Demo#AMB1", "Hearth#0001", "Pebble#DEMO"})

# Riot ID: game name (3-16 chars, letters, digits, spaces) + '#' + tag (3-5).
_RIOT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._]{1,15}#[A-Za-z0-9]{3,5}\b")
_PUUID = re.compile(r"[A-Za-z0-9_-]{70,90}")
_MATCH_ID = re.compile(r"\b(?:NA1|EUW1|EUN1|KR|BR1|LA1|LA2|OC1|TR1|RU|JP1|SG2|TW2|VN2|ME1)_\d{6,}\b")


def _text() -> str:
    return FIXTURE.read_text(encoding="utf-8")


def _strings(obj: object) -> Iterator[str]:
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield str(k)
            yield from _strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _strings(v)
    elif isinstance(obj, str):
        yield obj


def test_fixture_shape_is_populated():
    data = json.loads(_text())
    assert data["synthetic"] is True
    comps = data["compbook"]["comps"]
    assert len(comps) >= 5
    assert {c["origin"] for c in comps} == {"operator", "own", "solver"}
    pg = data["post_game"]
    assert pg["mode"] == "TFT"
    assert len(pg["board"]) >= 7
    assert all(u["name"] and u["cost"] in (1, 2, 3, 4, 5) for u in pg["board"])
    assert any(t["active"] for t in pg["traits"])


def test_every_riot_id_is_fictional():
    data = json.loads(_text())
    found = {m.group(0).strip() for s in _strings(data) for m in _RIOT_ID.finditer(s)}
    assert found, "positive control: the fixture names its demo player"
    assert found <= FICTIONAL, sorted(found - FICTIONAL)
    assert data["player"]["riot_id"] in FICTIONAL


def test_readme_publishes_the_fictional_set():
    readme = README.read_text(encoding="utf-8")
    assert "synthetic" in readme.lower()
    for name in FICTIONAL:
        assert name in readme


def test_no_puuid_or_match_id():
    text = _text()
    assert not _PUUID.search(text)
    assert not _MATCH_ID.search(text)


def test_no_riot_id_from_local_logs():
    if not LOGS.is_dir():
        return
    logs = sorted(LOGS.glob("*.log"), key=lambda p: p.stat().st_mtime, reverse=True)[:5]
    seen: set[str] = set()
    for log in logs:
        with log.open("rb") as fh:
            chunk = fh.read(4_000_000).decode("utf-8", errors="replace")
        seen.update(m.group(0).strip() for m in _RIOT_ID.finditer(chunk))
    seen -= FICTIONAL
    text = _text().lower()
    leaked = sorted(rid for rid in seen if rid.lower() in text)
    assert not leaked, f"{len(leaked)} Riot ID(s) from logs/ appear in the demo fixture"


def test_public_app_compliance_envelope():
    data = json.loads(_text())
    keys = [k.lower() for k in _iter_keys(data)]
    assert not [k for k in keys if "augment" in k or k.startswith("god_")]
    assert not [k for k in keys if k.endswith("rate") or k in {"top4_games", "avg_placement"}]
    assert all(c["origin"] != "lobby" for c in data["compbook"]["comps"])


DDRAGON = ROOT / "data" / "meta_build" / "ddragon"
# The game names (no tag) the League events may use: the fictional set only.
_FICTIONAL_GAME_NAMES = frozenset(n.split("#", 1)[0] for n in FICTIONAL)


def _lol() -> dict:
    return json.loads(_text())["lol_post_game"]


def _events(lol: dict) -> list[dict]:
    return lol["live_client_data"]["events"]["Events"]


def test_lol_game_shape_is_populated():
    """s185 C29: one GEP-shaped League game, own row only, every review field fed."""
    lol = _lol()
    assert lol["source"] == "gep"
    assert lol["match_state"]["queueId"]
    eg = lol["end_game"]
    assert eg["gameLength"] > 0
    own = [p for t in eg["teams"] for p in t["players"]]
    assert len(own) == 1, "only the local player's end_game row is kept"
    me = own[0]
    for key in (
        "CHAMPIONS_KILLED",
        "NUM_DEATHS",
        "ASSISTS",
        "MINIONS_KILLED",
        "GOLD_EARNED",
        "TOTAL_DAMAGE_DEALT_TO_CHAMPIONS",
        "TOTAL_DAMAGE_TAKEN",
        "VISION_SCORE",
    ):
        assert isinstance(me["stats"][key], int), key
    assert len(me["items"]) == 7
    lcd = lol["live_client_data"]
    assert len(lcd["all_players"]) == 1, "only the local player's live row is kept"
    assert lcd["all_players"][0]["riotId"] == json.loads(_text())["player"]["riot_id"]
    assert lcd["active_player"]["fullRunes"]["keystone"]["displayName"]
    assert len(lol["snapshots"]) >= 10
    kinds = {e["EventName"] for e in _events(lol)}
    assert {"ChampionKill", "DragonKill", "TurretKilled", "GameEnd"} <= kinds


def test_lol_event_names_are_fictional_and_no_rank_or_other_player_field():
    lol = _lol()
    names: set[str] = set()
    for e in _events(lol):
        for key in ("KillerName", "VictimName", "Recipient"):
            if key in e:
                names.add(e[key])
        names.update(e.get("Assisters", []))
    assert names, "positive control: the events name players"
    assert names <= _FICTIONAL_GAME_NAMES, sorted(names - _FICTIONAL_GAME_NAMES)
    keys = {k.lower() for k in _iter_keys(lol)}
    banned = {
        "elochange",
        "league_points",
        "tier",
        "division",
        "rank",
        "puuid",
        "summonerid",
        "gameid",
        "accountid",
        "win_probability",
        "winprobability",
    }
    assert not keys & banned, sorted(keys & banned)


def test_lol_names_are_patch_consistent():
    """Champion, item, rune and spell names exist in the tracked DDragon data for the fixture patch."""
    data = json.loads(_text())
    patch = data["compbook"]["set_content_version"]
    base = DDRAGON / patch
    items = json.loads((base / "item.json").read_text(encoding="utf-8"))["data"]
    champs = json.loads((base / "champion.json").read_text(encoding="utf-8"))["data"]
    spells = json.loads((base / "summoner.json").read_text(encoding="utf-8"))["data"]
    runes = json.loads((base / "runesReforged.json").read_text(encoding="utf-8"))
    rune_names = {r["name"] for t in runes for s in t["slots"] for r in s["runes"]} | {t["name"] for t in runes}
    lol = data["lol_post_game"]
    me = lol["live_client_data"]["all_players"][0]
    champ = next(c for c in champs.values() if c["name"] == me["championName"])
    assert int(champ["key"]) == lol["end_game"]["championId"]
    seen = [it for s in lol["snapshots"] for it in s["items"]] + me["items"]
    assert seen
    for it in seen:
        assert items[str(it["itemID"])]["name"] == it["displayName"], it
    for slot in ("summonerSpellOne", "summonerSpellTwo"):
        assert me["summonerSpells"][slot]["displayName"] in {s["name"] for s in spells.values()}
    fr = lol["live_client_data"]["active_player"]["fullRunes"]
    for r in [fr["keystone"], fr["primaryRuneTree"], fr["secondaryRuneTree"], *fr["generalRunes"]]:
        assert r["displayName"] in rune_names, r


def _iter_keys(obj: object) -> Iterator[str]:
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            yield from _iter_keys(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _iter_keys(v)
