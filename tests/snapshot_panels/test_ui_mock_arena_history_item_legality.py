"""
tests/snapshot_panels/test_ui_mock_arena_history_item_legality.py.

The Arena history mocks (the Replay match and the Home recent row) name
only items an Arena game can hold, by the ids an Arena game reports
(session 144, lane uiux, S144-U-557, the history half of S144-U-545).

THE DEFECT. web/data/ui_mock/replay.json (?ui_mock=1#replay) matches[1]
(queue 1700, patch 16.10) and web/data/ui_mock/home.json recent[3]
(RenataGlasc, mode "Arena") carried Summoner's Rift BASE ids: 3742, 3107,
3504, 3001, 3094, 1042, 6675, 3046, 1037. On map 30 DDragon 16.10.1 and
16.22.1 list none of them: an Arena game sells the 22-prefixed mirror of an
SR item (223742 Dead Man's Plate, ...) and no components at all.

THE MEASUREMENT (data/rewind_history.db, read-only, 161 map-30 games with
timelines): every ITEM_PURCHASED row of a map-30 game names the mirror,
never the base id, for the nine ids above (mirrors 223742 13, 223107 30,
223504 44, 223094 36, 226675 47, 223046 57, 223001 6 purchases; base ids 0),
no map-30 game purchases a 1000-1099 component, and no map-30 participant
ends holding a base id. So the Replay fold (core/replay_history
_build_inventory_at) and the Home recent card (builders_home.py over the
same match history) only ever see mirror ids for an Arena game.

THE FIX. Values only. A base id whose 22-prefixed mirror is map-30 legal in
DDragon 16.10.1 and 16.22.1 and named by the items index becomes that
mirror (same item, same name). A slot with no such mirror (3001 Evenshroud:
223001 is not map-30 legal; 1042 Dagger and 1037 Pickaxe: no mirror) takes
the item recorded map-30 participants on the same champion hold most often
at that minute, folded by _build_inventory_at, among ids that are map-30
legal in both files, named by the index, not an anvil token (220000-220999:
"Stat Bonus", "Legendary Marksman Item", "Prismatic Item"), not already in
the entry and not a second Boots; ties to the lower id:
  - RenataGlasc (12 games) 10 min 3001 -> 223158 Ionian Boots of Lucidity
    (5 of 12; Guardian's Amulet 2049 is held more but is not map-30 legal);
  - Ashe (20 games) 5 min 1042 and 10 min 1037 -> 223006 Berserker's
    Greaves (14 of 20 at both minutes).
Home recent[3] holds three mirrored ids (223742, 223107, 223504). The
minute-0 entries stay empty. Rejected: re-rooting every slot on the
recorded build (moves the mock's chosen build and its icon counts). The
live / champ-select Arena fixtures stay open under S144-U-545 (they need a
measured ruling on what Live Client allPlayers reports). No game, match or
player id (RM-906).

S144-U-658 re-rooted home.json on the store's vocabulary: the row is now
recent[2], champion "Renata Glasc" (the display name the store writes), mode
"ARENA", and its items carry the builder's six slots (0 = empty).

The database is not in the tree, so the counts above are the record of the
measurement; the pins below assert the DDragon / index half and the render.
Home draws three recent cards, so recent[3] is pinned by value only.
"""
import json
import re
from pathlib import Path

import pytest

from tests.snapshot_panels.test_replay_review_r30 import _open_replay

ROOT = Path(__file__).resolve().parent.parent.parent
REPLAY = ROOT / "web" / "data" / "ui_mock" / "replay.json"
HOME = ROOT / "web" / "data" / "ui_mock" / "home.json"
INDEX = ROOT / "web" / "data" / "items_index.json"
DD_CURRENT = ROOT / "data" / "meta" / "ddragon_items.json"
DD_MOCK_PATCH = ROOT / "data" / "daemon_slayer" / "16.10.1" / "items.json"
ARENA = "30"
ARENA_QUEUES = {1700, 1710, 1750}

_SETTLE = (
    "() => new Promise((ok) => setTimeout(() =>"
    " requestAnimationFrame(() => requestAnimationFrame(ok)), 150))"
)
_LOADED = (
    "(id) => {"
    " const m = document.getElementById('replay-meta').textContent;"
    " return m.startsWith(id + ' - ') && / - patch /.test(m); }"
)
_DRAG = """(v) => {
  const s = document.getElementById('replay-slider');
  s.value = String(v);
  s.dispatchEvent(new Event('input', { bubbles: true }));
}"""
_ROWS = """() => {
  const rows = [...document.querySelectorAll('#replay-grid-body tr')];
  return rows.map((tr) => {
    const cell = tr.querySelector('td.replay-col-items');
    return {
      over: tr.scrollWidth - tr.clientWidth,
      cellOver: cell ? cell.scrollWidth - cell.clientWidth : null,
      icons: cell ? [...cell.querySelectorAll('img.replay-item-icon')].map(
        (i) => ({src: i.getAttribute('src'), alt: i.alt, title: i.title})) : null,
    };
  });
}"""


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _id(i):
    if isinstance(i, bool) or not isinstance(i, int):
        raise AssertionError(f"non-id item value {i!r}")
    return i


def _arena_matches():
    return [m for m in _load(REPLAY)["matches"] if m["queue_id"] in ARENA_QUEUES]


def _arena_home_rows():
    return [(n, r) for n, r in enumerate(_load(HOME)["recent"])
            if r["mode"] == "ARENA"]


def _slots():
    out = []
    for m in _arena_matches():
        for s in m["snapshots"]:
            for e in s["entries"]:
                out.extend(((m["match_id"], s["minute"], e["participant_id"], k),
                            _id(i)) for k, i in enumerate(e["items"]))
    for n, r in _arena_home_rows():
        out.extend(((f"home.recent[{n}]", k), _id(i))
                   for k, i in enumerate(r["items"]) if i)
    return out


def test_premise_the_arena_history_rows_are_present():
    ms = _arena_matches()
    assert len(ms) == 1 and ms[0]["queue_id"] == 1700, ms
    assert ms[0]["patch"] == "16.10"
    assert [n for n, _r in _arena_home_rows()] == [2]
    assert len(_slots()) >= 15, len(_slots())
    assert len(_load(DD_MOCK_PATCH)["data"]) > 100
    assert _load(DD_CURRENT)["version"] == _load(INDEX)["version"]


@pytest.mark.parametrize("source", ["mock_patch", "current"])
def test_every_arena_history_item_is_legal_on_the_arena_map(source):
    data = _load(DD_MOCK_PATCH if source == "mock_patch" else DD_CURRENT)["data"]
    bad = [(w, i) for w, i in _slots()
           if not (data.get(str(i)) or {}).get("maps", {}).get(ARENA)]
    assert bad == []


def test_every_arena_history_item_is_named_and_not_an_anvil_token():
    names = _load(INDEX)["byId"]
    assert [(w, i) for w, i in _slots() if not names.get(str(i))] == []
    assert [(w, i) for w, i in _slots() if 220000 <= i < 221000] == []


def test_no_entry_repeats_an_item_or_holds_two_boots():
    tags = _load(DD_CURRENT)["data"]
    rows = [e["items"] for m in _arena_matches() for s in m["snapshots"]
            for e in s["entries"]]
    rows += [[i for i in r["items"] if i] for _n, r in _arena_home_rows()]
    for items in rows:
        assert len(items) == len(set(items)), items
        boots = [i for i in items
                 if "Boots" in (tags.get(str(i)) or {}).get("tags", [])]
        assert len(boots) <= 1, items


def test_the_re_rooted_slots_carry_the_recorded_values():
    (m,) = _arena_matches()
    got = {(s["minute"], e["participant_id"]): e["items"]
           for s in m["snapshots"] for e in s["entries"]}
    assert got == {
        (0, 1): [], (0, 2): [],
        (5, 1): [223742, 223107], (5, 2): [223094, 223006],
        (10, 1): [223742, 223107, 223504, 223158],
        (10, 2): [223094, 226675, 223046, 223006],
    }
    ((_n, renata),) = _arena_home_rows()
    assert renata["champion"] == "Renata Glasc"
    assert renata["items"] == [223742, 223107, 223504, 0, 0, 0]


@pytest.mark.parametrize("height", [1080, 920])
def test_the_scrubber_names_every_arena_snapshot_item(pw_browser, mock_server, height):
    names = _load(INDEX)["byId"]
    (m,) = _arena_matches()
    mid = m["match_id"]
    ctx, page, errors = _open_replay(pw_browser, mock_server, 1920, height)
    try:
        page.locator(
            f'#replay-match-list .replay-match-row[data-match-id="{mid}"]'
        ).click()
        page.wait_for_function(_LOADED, arg=mid, timeout=10_000)
        page.evaluate(_SETTLE)
        drawn = 0
        for n, s in enumerate(m["snapshots"]):
            page.evaluate(_DRAG, n)
            page.evaluate(_SETTLE)
            rows = page.evaluate(_ROWS)
            assert len(rows) == len(s["entries"]), (n, rows)
            for e, row in zip(s["entries"], rows):
                where = (s["minute"], e["participant_id"])
                assert row["over"] <= 0 and row["cellOver"] <= 0, (where, row)
                ids = []
                for icon in row["icons"]:
                    hit = re.search(r"/(\d+)\.png$", icon["src"] or "")
                    assert hit, (where, icon)
                    ids.append(int(hit.group(1)))
                    name = names.get(hit.group(1))
                    assert name, (where, icon)
                    assert (icon["alt"], icon["title"]) == (name, name), (where, icon)
                assert ids == e["items"], (where, ids)
                drawn += len(ids)
        assert drawn == 12, drawn
        assert errors == []
    finally:
        ctx.close()
