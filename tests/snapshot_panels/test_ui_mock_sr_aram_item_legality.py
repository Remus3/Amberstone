"""
tests/snapshot_panels/test_ui_mock_sr_aram_item_legality.py.

Every item id the Summoner's Rift and ARAM ui_mock fixtures name is an item
their mode's map can hold (session 144, lane uiux, S144-U-543, the SR / ARAM
live, champ-select and Home half of S144-U-542; generalises
test_ui_mock_aram_item_legality.py).

THE DEFECT. Five fixtures carried an id no game on their map can hold:
  - active_match_sr.json and active_match_complete.json (ranked SR, map 11):
    BotDC (Kaisa) slot 0 = 6671 Galeforce, in liveclient.allPlayers and in
    enemy_item_ids; Galeforce is on no map in DDragon 16.10.1 or 16.22.1;
  - active_match_aram_mayhem.json (Howling Abyss, map 12): EnemyOne (Sett)
    slot 0 = 6630 Goredrinker, in allPlayers and enemy_item_ids; on no map;
  - champ_select_aram.json (queue 450): build_variants["Jinx|aram"][0]
    item_ids[5] = 3026 Guardian Angel, map 11 only;
  - home.json recent[1] (ARAM, Senna): items[3] = 3001 Evenshroud, on no
    map.
So the in-game overlay, the Active Match enemy-threat reads, the ARAM
champ-select build row and the Home recent card each drew an item the mode
cannot sell.

THE FIX. Each slot takes the completed item (no `into`, total gold >= 2200,
not Boots, not Consumable, map-legal in DDragon 16.10.1 and 16.22.1, named
in the items index, not already in that row) that recorded participants on
the same champion and queue hold most often in data/rewind_history.db
(read-only): Kaisa queue 420 (71 rows) 6671 -> 3124 Guinsoo's Rageblade
(39); Sett 6630 -> 3084 Heartsteel (queue 450, 84 of 133 rows: the store
holds one queue-2400 game and no Sett row in it, and Mayhem is played on
the same map); Jinx queue 450 (254 rows) 3026 -> 3085 Runaan's Hurricane
(137); Senna queue 450 (206 rows) 3001 -> 6676 The Collector (100). Values
only; the enemy_item_ids / ally_item_ids projections move with allPlayers.
No game, match or player id (RM-906).

The database is not in the tree, so the counts above are the record of the
measurement; the pins below assert the DDragon / index half, which is
tracked. S144-U-658 re-rooted home.json on the store's vocabulary (modes
SR / ARAM / ARENA, three recent rows, six item slots with 0 = empty), so the
Senna row is now recent[0] and its five ids carry a trailing empty slot.
Still open (S144-U-542 residue, filed as S144-U-544 and S144-U-545):
last_match_sr.json, replay.json and every Arena fixture.
"""
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
MOCK = ROOT / "web" / "data" / "ui_mock"
INDEX = ROOT / "web" / "data" / "items_index.json"
DD_CURRENT = ROOT / "data" / "meta" / "ddragon_items.json"
DD_MOCK_PATCH = ROOT / "data" / "daemon_slayer" / "16.10.1" / "items.json"

SR, HA = "11", "12"
# fixture -> the map its game is played on
FIXTURE_MAP = {
    "active_match_sr": SR,
    "active_match_complete": SR,
    "champ_select_sr": SR,
    "active_match_aram": HA,
    "active_match_aram_mayhem": HA,
    "champ_select_aram": HA,
}
HOME_MODE_MAP = {"ARAM": HA, "SR": SR}
SCALAR_KEYS = {"itemID", "item_id"}
LIST_KEYS = {"item_ids", "owned_item_ids", "enemy_item_ids", "ally_item_ids"}
LIVE = ("active_match_sr", "active_match_complete", "active_match_aram",
        "active_match_aram_mayhem")


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _fixture(name):
    return _load(MOCK / f"{name}.json")


def _as_id(v):
    if isinstance(v, bool):
        raise AssertionError(f"bool item id {v!r}")
    if isinstance(v, int):
        return v
    if isinstance(v, str) and v.isdigit():
        return int(v)
    raise AssertionError(f"non-id item value {v!r}")


def _collect(o, where, out):
    if isinstance(o, dict):
        for k, v in o.items():
            # S144-U-595: a Daemon Slayer pick row names its item by the
            # producer's "id" key (a digit string); "id" counts only there.
            if k in SCALAR_KEYS or (
                    k == "id" and ".daemon_slayer_picks[" in where):
                out.append((f"{where}.{k}", _as_id(v)))
            elif k in LIST_KEYS:
                out.extend((f"{where}.{k}[{i}]", _as_id(x))
                           for i, x in enumerate(v))
            else:
                _collect(v, f"{where}.{k}", out)
    elif isinstance(o, list):
        for i, v in enumerate(o):
            _collect(v, f"{where}[{i}]", out)


def _slots():
    """(where, map, item id) for every nonzero item id in the SR / ARAM set."""
    rows = []
    for name, mp in FIXTURE_MAP.items():
        out = []
        _collect(_fixture(name), name, out)
        rows.extend((w, mp, i) for w, i in out if i)
    for n, r in enumerate(_fixture("home")["recent"]):
        mp = HOME_MODE_MAP.get(r["mode"])
        if mp is None:
            continue  # Arena rows: S144-U-542 residue
        rows.extend((f"home.recent[{n}].items[{s}]", mp, _as_id(i))
                    for s, i in enumerate(r["items"]) if i)
    return rows


def test_premise_every_fixture_names_item_ids_and_ddragon_is_tracked():
    per = {}
    for w, _mp, _i in _slots():
        per[w.split(".")[0].split("[")[0]] = per.get(
            w.split(".")[0].split("[")[0], 0) + 1
    for name in FIXTURE_MAP:
        assert per.get(name, 0) >= 6, (name, per)
    # S144-U-658: three recent rows (the builder's LIMIT 3), one of them
    # Arena, so 5 (Senna) + 6 (Kai'Sa) ids.
    assert per.get("home", 0) >= 11, per
    modes = {r["mode"] for r in _fixture("home")["recent"]}
    assert {"ARAM", "SR"} <= modes, modes
    assert len(_load(DD_MOCK_PATCH)["data"]) > 100
    assert _load(DD_CURRENT)["version"] == _load(INDEX)["version"]


@pytest.mark.parametrize("source", ["mock_patch", "current"])
def test_every_item_id_is_legal_on_its_fixtures_map(source):
    data = _load(DD_MOCK_PATCH if source == "mock_patch" else DD_CURRENT)["data"]
    bad = [(w, mp, i) for w, mp, i in _slots()
           if not (data.get(str(i)) or {}).get("maps", {}).get(mp)]
    assert bad == []


def test_every_item_id_is_named_by_the_items_index():
    names = _load(INDEX)["byId"]
    assert [(w, i) for w, _mp, i in _slots() if not names.get(str(i))] == []


@pytest.mark.parametrize("name", LIVE)
def test_enemy_and_ally_id_lists_project_all_players(name):
    d = _fixture(name)
    out = []
    _collect(d, name, out)
    lists = {}
    for w, i in out:
        for key in ("enemy_item_ids", "ally_item_ids"):
            if f".{key}[" in w:
                lists.setdefault(key, []).append(i)
    players = d["liveclient"]["allPlayers"]

    def team(t):
        return [_as_id(it["itemID"]) for p in players if p["team"] == t
                for it in p["items"]]

    assert lists["enemy_item_ids"] == team("CHAOS")
    assert lists["ally_item_ids"] == team("ORDER")


def _items_of(name, who):
    for p in _fixture(name)["liveclient"]["allPlayers"]:
        if p["summonerName"] == who:
            return [it["itemID"] for it in p["items"]]
    raise AssertionError((name, who))


def test_the_re_rooted_slots_carry_the_recorded_values():
    assert _items_of("active_match_sr", "BotDC") == [3124, 3006]
    assert _items_of("active_match_complete", "BotDC") == [3124, 3006, 3094]
    assert _items_of("active_match_aram_mayhem", "EnemyOne") == [3084, 3047, 3053]
    jinx = _fixture("champ_select_aram")["build_variants"]["Jinx|aram"][0]
    assert jinx["item_ids"] == [3094, 3153, 3031, 3036, 3072, 3085]
    senna = _fixture("home")["recent"][0]
    assert (senna["champion"], senna["mode"]) == ("Senna", "ARAM")
    assert senna["items"] == [3107, 3504, 3158, 6676, 3050, 0]
