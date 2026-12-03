"""
tests/snapshot_panels/test_ui_mock_replay_sr_item_legality.py.

Every item id the Replay ui_mock fixture's Summoner's Rift matches name is an
item a Summoner's Rift game can hold, and the Replay scrubber names every
one of them (session 144, lane uiux, S144-U-556, the replay.json half of
S144-U-544; the test_ui_mock_sr_last_match_item_legality.py rule on the
Replay fixture).

THE DEFECT. web/data/ui_mock/replay.json (?ui_mock=1#replay) carries two
SR matches, MOCK_NORMAL_DRAFT_WIN (queue 400) and
MOCK_RANKED_SOLO_WIN_ZERO_KDA (queue 420), both at patch 16.10. Their
per-minute snapshots gave 19 slots an item no SR game can hold at the
mock's patch or today:
  - 1041 Hunter's Machete (Lee Sin, Elise at 0 and 10 min) and 3151 (Ekko
    at 10 min): in no tracked DDragon and unnamed by the items index, so
    the scrubber titled the icon "item 1041" / "item 3151" and the icon
    404'd and hid;
  - 3850 Spellthief's Edge and 3858 Relic Shield (Thresh, Blitzcrank at
    every frame; Yuumi at 0 min): the retired support quest starters;
  - 3193 Gargoyle Stoneplate, 3001 Evenshroud, 6630 Goredrinker (30 min):
    removed items, on no map in DDragon 16.10.1 or 16.22.1.

THE FIX. Values only. Each slot takes, from data/rewind_history.db
(read-only), the item recorded queue 400 / 420 map-11 participants on the
same champion hold most often AT THAT MINUTE, folded by core/replay_history
_build_inventory_at (the Replay view's own fold; minute 0 = the first 60 s
of purchases), among items of the removed item's class that are map-11
legal in DDragon 16.10.1 and 16.22.1, named by the index and not already in
the entry; ties go to the lower id:
  - jungle starter -> pet: Lee Sin 1101 Scorchclaw Pup (0 min 28 = 28 of
    69 with 1102, 10 min 28 > 26 of 65); Elise 1101 (9 = 9 of 26 / 25,
    the lower id);
  - support quest starter at 0 min -> 3865 World Atlas (Thresh 58 of 74,
    Blitzcrank 29 of 45, Yuumi 24 of 34); at 10 min -> 3866 Runic Compass
    (Thresh 54 of 72, Blitzcrank 27 of 45);
  - the quest's last step is the player's choice of five and most seats log
    no event naming it, so the fold cannot see it at 20 / 30 min: those
    slots take the support upgrade the champion holds most at game end
    (participants item0..6): Thresh 3869 Celestial Opposition (30 of 74),
    Blitzcrank 3877 Bloodsong (15 of 45);
  - completed item (no `into`, total gold >= 2200, not Boots, not
    Consumable; 3151 is in no tracked DDragon and was a legendary, so it
    takes this class): Ekko 10 min 3152 Hextech Rocketbelt (4 of 43); Lee
    Sin 30 min 3193 -> 6692 Eclipse (18 of 22); Teemo 30 min 6630 -> 3115
    Nashor's Tooth (5 of 6) and 3193 -> 6653 Liandry's Torment (4 of 6, slot
    order); Elise 30 min 3193 -> 4646 Stormsurge (3 of 3); Thresh 30 min
    3001 -> 3190 Locket of the Iron Solari (13 of 17).
The Arena match (matches[1]) is S144-U-545's and is not read here. No game,
match or player id (RM-906).

The database is not in the tree, so the counts above are the record of the
measurement; the pins below assert the DDragon / index half and the render.
"""
import json
import re
from pathlib import Path

import pytest

from tests.snapshot_panels.test_replay_review_r30 import _open_replay

ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURE = ROOT / "web" / "data" / "ui_mock" / "replay.json"
INDEX = ROOT / "web" / "data" / "items_index.json"
DD_CURRENT = ROOT / "data" / "meta" / "ddragon_items.json"
DD_MOCK_PATCH = ROOT / "data" / "daemon_slayer" / "16.10.1" / "items.json"
SR = "11"
SR_MATCHES = ("MOCK_NORMAL_DRAFT_WIN", "MOCK_RANKED_SOLO_WIN_ZERO_KDA")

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


def _matches():
    return {m["match_id"]: m for m in _load(FIXTURE)["matches"]
            if m["match_id"] in SR_MATCHES}


def _slots():
    out = []
    for mid, m in _matches().items():
        for s in m["snapshots"]:
            for e in s["entries"]:
                for k, i in enumerate(e["items"]):
                    if isinstance(i, bool) or not isinstance(i, int):
                        raise AssertionError(f"non-id item value {i!r}")
                    out.append(((mid, s["minute"], e["participant_id"], k), i))
    return out


def test_premise_both_sr_matches_are_present_and_ddragon_is_tracked():
    ms = _matches()
    assert sorted(ms) == sorted(SR_MATCHES)
    assert {m["queue_id"] for m in ms.values()} == {400, 420}
    assert {m["patch"] for m in ms.values()} == {"16.10"}
    assert len(_slots()) >= 70, len(_slots())
    assert len(_load(DD_MOCK_PATCH)["data"]) > 100
    assert _load(DD_CURRENT)["version"] == _load(INDEX)["version"]


@pytest.mark.parametrize("source", ["mock_patch", "current"])
def test_every_snapshot_item_is_legal_on_summoners_rift(source):
    data = _load(DD_MOCK_PATCH if source == "mock_patch" else DD_CURRENT)["data"]
    bad = [(w, i) for w, i in _slots()
           if not (data.get(str(i)) or {}).get("maps", {}).get(SR)]
    assert bad == []


def test_every_snapshot_item_is_named_by_the_items_index():
    names = _load(INDEX)["byId"]
    assert [(w, i) for w, i in _slots() if not names.get(str(i))] == []


def test_no_snapshot_entry_repeats_an_item():
    for mid, m in _matches().items():
        for s in m["snapshots"]:
            for e in s["entries"]:
                assert len(e["items"]) == len(set(e["items"])), (mid, s["minute"], e)


def test_the_re_rooted_slots_carry_the_recorded_values():
    ms = _matches()

    def items(mid, minute, pid):
        snap = [s for s in ms[mid]["snapshots"] if s["minute"] == minute]
        assert len(snap) == 1, (mid, minute)
        row = [e for e in snap[0]["entries"] if e["participant_id"] == pid]
        assert len(row) == 1, (mid, minute, pid)
        return row[0]["items"]

    w, r = SR_MATCHES
    got = {(m, t, p): items(m, t, p) for m, t, p in (
        (w, 0, 2), (w, 0, 5), (w, 0, 7), (w, 0, 10),
        (w, 10, 2), (w, 10, 5), (w, 10, 7), (w, 10, 8), (w, 10, 10),
        (w, 20, 5), (w, 20, 10),
        (w, 30, 2), (w, 30, 5), (w, 30, 6), (w, 30, 7), (w, 30, 10),
        (r, 0, 1),
    )}
    assert got == {
        (w, 0, 2): [1101], (w, 0, 5): [3865], (w, 0, 7): [1101],
        (w, 0, 10): [3865],
        (w, 10, 2): [1101, 1036, 1031], (w, 10, 5): [3866, 3158],
        (w, 10, 7): [1101, 1029], (w, 10, 8): [3152],
        (w, 10, 10): [3866, 3047],
        (w, 20, 5): [3869, 3107, 3158, 3504], (w, 20, 10): [3877, 3107, 3047],
        (w, 30, 2): [3110, 3047, 6692, 3742],
        (w, 30, 5): [3869, 3107, 3504, 3190],
        (w, 30, 6): [3047, 3115, 3083, 6653],
        (w, 30, 7): [3110, 4646, 3067],
        (w, 30, 10): [3877, 3107, 3047, 3504],
        (r, 0, 1): [3865],
    }


@pytest.mark.parametrize("height", [1080, 920])
def test_the_scrubber_names_every_snapshot_item(pw_browser, mock_server, height):
    names = _load(INDEX)["byId"]
    ctx, page, errors = _open_replay(pw_browser, mock_server, 1920, height)
    try:
        for mid, m in _matches().items():
            page.locator(
                f'#replay-match-list .replay-match-row[data-match-id="{mid}"]'
            ).click()
            page.wait_for_function(_LOADED, arg=mid, timeout=10_000)
            page.evaluate(_SETTLE)
            for n, s in enumerate(m["snapshots"]):
                page.evaluate(_DRAG, n)
                page.evaluate(_SETTLE)
                rows = page.evaluate(_ROWS)
                assert len(rows) == len(s["entries"]), (mid, n)
                for e, row in zip(s["entries"], rows):
                    where = (mid, s["minute"], e["participant_id"])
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
        assert errors == []
    finally:
        ctx.close()
