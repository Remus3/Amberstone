"""
tests/snapshot_panels/test_ui_mock_aram_item_legality.py.

Every item the ARAM Post Game Review ui_mock fixture builds is an item an
ARAM game can hold (session 144, lane uiux, S144-U-541, closes S144-U-540).

THE DEFECT. web/data/ui_mock/last_match_aram.json claims an ARAM game on
patch 16.10 (game_version 16.10.715.4372, queueId 450, mapId 12), but eight
of its build slots (item0..item5) held ids no Howling Abyss game can carry:
  - 3194 (HookKing / Thresh): in no tracked DDragon item.json (16.10.1 ..
    16.22.1) and not in web/data/items_index.json, so its Team Comp icon was
    unnamed and its local image and CDN fallback both missed;
  - 3001 Evenshroud (Thresh, Blitzcrank, Nautilus) and 3193 Gargoyle
    Stoneplate (Thresh, Lee Sin, Blitzcrank): maps {} in both 16.10.1 and
    16.22.1 (purchasable on no map);
  - 3026 Guardian Angel (the operator's Jinx): map 11 only, never 12.
Measured read-only over the queue-450 participant rows in
data/rewind_history.db: 3194 and 3026 are never recorded in a build slot,
3001 in 6 and 3193 in 8 of the 112421 filled slots (20730 rows).

THE FIX. Each illegal slot takes, in slot order, the item a recorded
queue-450 participant on the same champion holds most often among the
completed items (no `into`, total gold >= 2200, not Boots, not Consumable)
that are map-12 legal in DDragon 16.10.1 and 16.22.1, named in the items
index and not already in that row: Jinx 3026 -> 3031 Infinity Edge (165
rows); Thresh 3001 -> 3121 Fimbulwinter (141), 3194 -> 3084 Heartsteel
(138), 3193 -> 2502 Unending Despair (74); Lee Sin 3193 -> 6692 Eclipse
(115); Blitzcrank 3193 -> 3121 Fimbulwinter (110), 3001 -> 3083 Warmog's
Armor (69); Nautilus 3001 -> 3084 Heartsteel (102). Every other value is
unchanged; match.enriched stays exactly _enrich_from_lcu() over
test_ui_mock_aram_enriched_shape.py's synthetic detail. Values only, no
game, match or player id (RM-906).

The database is not in the tree, so the counts above are the record of the
measurement; the pins below assert the DDragon / index half, which is
tracked.
"""
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURE = ROOT / "web" / "data" / "ui_mock" / "last_match_aram.json"
INDEX = ROOT / "web" / "data" / "items_index.json"
DD_CURRENT = ROOT / "data" / "meta" / "ddragon_items.json"
ARAM_MAP = "12"


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _fixture():
    return _load(FIXTURE)


def _mock_patch_items():
    """DDragon item.json at the patch the fixture's game_version names."""
    ver = _fixture()["match"]["enriched"]["game_version"]
    major, minor = ver.split(".")[:2]
    path = ROOT / "data" / "daemon_slayer" / f"{major}.{minor}.1" / "items.json"
    return path, _load(path)["data"]


def _rows():
    e = _fixture()["match"]["enriched"]
    rows = [(r["game_name"], r["items"]) for r in e["roster"]]
    rows.append(("enriched.items", e["items"]))
    return rows


def test_premise_the_fixture_is_an_aram_game_on_a_tracked_patch():
    e = _fixture()["match"]["enriched"]
    assert e["game_version"].startswith("16.10."), e["game_version"]
    path, data = _mock_patch_items()
    assert path.exists() and len(data) > 100
    assert _load(DD_CURRENT)["version"] == _load(INDEX)["version"]
    assert len(e["roster"]) == 10
    assert all(len(items) == 7 for _, items in _rows())


@pytest.mark.parametrize("source", ["mock_patch", "current"])
def test_every_build_slot_holds_an_item_legal_on_howling_abyss(source):
    data = (_mock_patch_items()[1] if source == "mock_patch"
            else _load(DD_CURRENT)["data"])
    bad = []
    for who, items in _rows():
        for slot, i in enumerate(items):
            if not i:
                continue
            entry = data.get(str(i))
            if entry is None or not entry.get("maps", {}).get(ARAM_MAP):
                bad.append((who, slot, i))
    assert bad == []


def test_every_build_item_is_named_by_the_items_index():
    names = _load(INDEX)["byId"]
    missing = [(who, i) for who, items in _rows() for i in items
               if i and not names.get(str(i))]
    assert missing == []


def test_no_row_repeats_a_completed_item():
    for who, items in _rows():
        built = [i for i in items[:6] if i]
        assert len(built) == len(set(built)), (who, items)


def test_the_re_rooted_slots_carry_the_recorded_values():
    want = {
        "SamplePlayer": [3094, 3006, 3046, 6675, 3072, 3031, 2052],
        "HookKing": [3107, 3047, 3121, 3050, 3084, 2502, 2052],
        "InsecMain": [3074, 3047, 3071, 3053, 6692, 3742, 2052],
        "GrabBot": [3068, 3110, 3121, 3083, 3050, 0, 2052],
        "AnchorDrop": [3107, 3047, 3084, 3050, 0, 0, 2052],
    }
    got = {who: items for who, items in _rows() if who in want}
    assert got == want
    assert _fixture()["match"]["enriched"]["items"] == want["SamplePlayer"]
