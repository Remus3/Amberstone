"""
tests/snapshot_panels/test_ui_mock_sr_last_match_item_legality.py.

Every item id the SR Post Game Review ui_mock fixture names is an item a
Summoner's Rift game can hold (session 144, lane uiux, S144-U-555, the
last_match_sr.json half of S144-U-544; the test_ui_mock_sr_aram_item_legality.py
rule on the post-game fixture).

THE DEFECT. web/data/ui_mock/last_match_sr.json (?ui_mock=1&mode=sr#last-match,
a queue 420 game on map 11 at 16.10) gave four roster rows an item no SR game
can hold at the mock's patch or today:
  - row 0 (Aatrox) and row 5 (Darius): slot 0 = 6630 Goredrinker;
  - row 6 (Kha'Zix): slot 0 = 6691 Duskblade of Draktharr;
  - row 9 (Lulu): slot 0 = 3853 Shard of True Ice.
None is on any map in DDragon 16.10.1 or 16.22.1, so the Post Game Review
Team Comp card drew three removed items and a retired support quest item.

THE FIX. Each completed-item slot takes the completed item (no `into`,
total gold >= 2200, not Boots, not Consumable, map-11 legal in DDragon
16.10.1 and 16.22.1, named in the items index, not already in the row) that
recorded queue 400 / 420 participants on the same champion hold most often
at game end in data/rewind_history.db (read-only): Aatrox (36 rows) 6630 ->
6692 Eclipse (17); Darius (38 rows) 6630 -> 6631 Stridebreaker (23);
Kha'Zix (41 rows) 6691 -> 3142 Youmuu's Ghostblade (20). The support slot
takes the support upgrade Lulu holds most often: 69 rows, 3853 -> 3870 Dream
Maker (56; the retired 3853 itself is held in 5 older rows). Values only;
the producer pin tests/snapshot_panels/test_ui_mock_sr_enriched_shape.py
moves its PLAYERS rows with the fixture. No game, match or player id
(RM-906).

The database is not in the tree, so the counts above are the record of the
measurement; the pins below assert the DDragon / index half, which is
tracked. Still open (S144-U-544 residue): replay.json SR matches[0] /
matches[3] snapshots.
"""
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURE = ROOT / "web" / "data" / "ui_mock" / "last_match_sr.json"
INDEX = ROOT / "web" / "data" / "items_index.json"
DD_CURRENT = ROOT / "data" / "meta" / "ddragon_items.json"
DD_MOCK_PATCH = ROOT / "data" / "daemon_slayer" / "16.10.1" / "items.json"
SR = "11"


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _enriched():
    return _load(FIXTURE)["match"]["enriched"]


def _as_id(v):
    if isinstance(v, bool) or not isinstance(v, int):
        raise AssertionError(f"non-id item value {v!r}")
    return v


def _collect(o, where, out):
    """Every value under an `items` key, anywhere in the fixture."""
    if isinstance(o, dict):
        for k, v in o.items():
            if k == "items" and isinstance(v, list):
                out.extend((f"{where}.{k}[{i}]", _as_id(x))
                           for i, x in enumerate(v))
            else:
                _collect(v, f"{where}.{k}", out)
    elif isinstance(o, list):
        for i, v in enumerate(o):
            _collect(v, f"{where}[{i}]", out)


def _slots():
    out = []
    _collect(_load(FIXTURE), "last_match_sr", out)
    return [(w, i) for w, i in out if i]


def test_premise_the_fixture_is_an_sr_game_and_ddragon_is_tracked():
    e = _enriched()
    assert (e["queue_id"], e["map_id"]) == (420, 11)
    assert e["game_version"].startswith("16.10.")
    assert len(e["roster"]) == 10
    slots = _slots()
    assert len(slots) >= 60, len(slots)
    assert sum(1 for w, _ in slots if ".roster[" in w) >= 50
    assert len(_load(DD_MOCK_PATCH)["data"]) > 100
    assert _load(DD_CURRENT)["version"] == _load(INDEX)["version"]


@pytest.mark.parametrize("source", ["mock_patch", "current"])
def test_every_item_id_is_legal_on_summoners_rift(source):
    data = _load(DD_MOCK_PATCH if source == "mock_patch" else DD_CURRENT)["data"]
    bad = [(w, i) for w, i in _slots()
           if not (data.get(str(i)) or {}).get("maps", {}).get(SR)]
    assert bad == []


def test_every_item_id_is_named_by_the_items_index():
    names = _load(INDEX)["byId"]
    assert [(w, i) for w, i in _slots() if not names.get(str(i))] == []


def test_no_row_repeats_an_item_and_the_operator_row_matches_its_build():
    e = _enriched()
    for n, row in enumerate(e["roster"]):
        ids = [i for i in row["items"] if i]
        assert len(ids) == len(set(ids)), (n, row["items"])
    me = [r for r in e["roster"] if r["is_me"]]
    assert len(me) == 1
    assert me[0]["items"] == e["items"]


def test_the_re_rooted_slots_carry_the_recorded_values():
    roster = _enriched()["roster"]
    got = {n: (roster[n]["champion_id"], roster[n]["items"])
           for n in (0, 5, 6, 9)}
    assert got == {
        0: (266, [6692, 3047, 3053, 3071, 3065, 0, 3340]),
        5: (122, [6631, 3047, 3742, 3053, 0, 0, 3340]),
        6: (121, [3142, 3047, 3814, 6694, 0, 0, 3340]),
        9: (117, [3870, 3047, 3158, 6617, 0, 0, 3364]),
    }
