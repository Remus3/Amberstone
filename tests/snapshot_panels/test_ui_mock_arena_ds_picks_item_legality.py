"""
tests/snapshot_panels/test_ui_mock_arena_ds_picks_item_legality.py.

The Arena Active Match audit page draws Daemon Slayer picks an Arena game
can hold, by the ids the Arena coach's Daemon Slayer call reports
(session 144, lane uiux, S144-U-592, the coach.daemon_slayer_picks half of
S144-U-545).

THE DEFECT. web/data/ui_mock/active_match_arena.json (read by
web/js/panels/active_match.js _amMockLoad under
?ui_mock=1&mode=arena#active-match) carried five hand-authored picks on
Summoner's Rift base ids - 3036 Lord Dominik's Regards, 3094 Rapid
Firecannon, 3072 Bloodthirster, 3033 Mortal Reminder, 3046 Phantom Dancer -
with scorer "carry". DDragon 16.10.1 and 16.22.1 list none of the five on
map 30, and the page drew them: the Daemon Slayer row of the BUILD module
showed five icons at /data/ddragon/<ver>/img/item/30xx.png.

THE MEASUREMENT (data/ds_calibration.jsonl, read-only: the per-tick log
coaches/arena_coach.py writes through core.ds_calibration.log_ds_run from
the same _ds_dispatch.display_rows it stores as coach.daemon_slayer_picks).
710 recorded mode ARENA ticks (Kai'Sa, Caitlyn, Vayne, Viktor, Tristana,
Aphelios) carry 3550 picks: 2912 name a 22xxxx mirror, 592 a 44xxxx Arena
item, 46 a base id (45 Perplexity 4015 and 1 Bloodletter's Curse 4010, both
map-30 legal as base ids); no pick names a base id whose 22-prefixed mirror
exists. The recorded scorer is "dps" on every marksman tick that carries
one (Viktor: "ability"); "carry" is not a scorer the producer emits
(coach_integration/archetype_dispatch._UNIT_SUFFIX keys: dps, ehp, hybrid,
ability, burst, hps, onhit). No Live Client Arena capture carries raw
allPlayers itemIDs, so that half of S144-U-545 stays open.

THE FIX. Values only, the S144-U-557 rule: each pick's base id becomes its
22-prefixed mirror (same item, same name, map-30 legal in DDragon 16.10.1
and 16.22.1, named by the items index) - 223036, 223094, 223072, 223033,
223046 - and each scorer becomes "dps", the recorded marksman scorer. The
pick order, names and delta_dps values stay. The keys stayed item_id /
name / scorer / delta_dps here (the renderer reads id or item_id); since
S144-U-595 they are the producer's id / name / delta_dps / gold / delta /
scorer. The other
three active_match mocks' scorer values are filed S144-U-593. Rejected:
re-rooting the picks on a recorded tick (no Jinx tick is recorded, and it
moves the mock's chosen build); the producer's id-string key shape (a
key-shape change across all four mocks, S144-U-593). No game, match or
player id (RM-906).

The log is not in the tree, so the counts above are the record of the
measurement; the pins below assert the DDragon / index half and the render.
"""
import json
import re
from pathlib import Path

import pytest

from tests.snapshot_panels.test_active_match_view import _open_active_match
from tests.snapshot_panels.test_ui_mock_active_match_ds_pick_keys import _drawn

ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURE = ROOT / "web" / "data" / "ui_mock" / "active_match_arena.json"
INDEX = ROOT / "web" / "data" / "items_index.json"
DD_CURRENT = ROOT / "data" / "meta" / "ddragon_items.json"
DD_MOCK_PATCH = ROOT / "data" / "daemon_slayer" / "16.10.1" / "items.json"
ARENA = "30"

RECORDED = [
    (223036, "Lord Dominik's Regards", 156),
    (223094, "Rapid Firecannon", 102),
    (223072, "Bloodthirster", 78),
    (223033, "Mortal Reminder", 64),
    (223046, "Phantom Dancer", 56),
]

_ROW = """() => {
  const row = document.querySelector('#view-active-match .bm-row.bm-live');
  if (!row) return null;
  const strip = row.querySelector('.bm-strip');
  const rr = row.getBoundingClientRect();
  return {
    label: (row.querySelector('.bm-row-label') || {}).textContent || null,
    over: row.scrollWidth - row.clientWidth,
    stripOver: strip ? strip.scrollWidth - strip.clientWidth : null,
    icons: [...row.querySelectorAll('img')].map((i) => {
      const b = i.getBoundingClientRect();
      return {src: i.getAttribute('src'), alt: i.alt, title: i.title,
              inside: b.left >= rr.left - 0.5 && b.right <= rr.right + 0.5};
    }),
  };
}"""


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _picks():
    return _load(FIXTURE)["coach"]["daemon_slayer_picks"]


def _dd(path):
    return _load(path)["data"]


def test_premise_the_fixture_is_the_arena_in_game_mock():
    d = _load(FIXTURE)
    assert d["mode"] == "arena"
    assert d["phase"] == "InProgress"
    assert d["coach"]["champion"] == "Jinx"
    assert len(_picks()) == 5


@pytest.mark.parametrize("dd", [DD_MOCK_PATCH, DD_CURRENT],
                         ids=["ddragon-16.10.1", "ddragon-current"])
def test_every_pick_id_is_map_30_legal(dd):
    data = _dd(dd)
    bad = []
    for p in _picks():
        # S144-U-595: the producer's id is a digit string.
        assert isinstance(p["id"], str) and p["id"].isdigit(), p
        i = int(p["id"])
        entry = data.get(str(i))
        if entry is None or entry.get("maps", {}).get(ARENA) is not True:
            bad.append(i)
    assert not bad, f"map-30 illegal pick ids in {dd.name}: {bad}"


def test_every_pick_is_named_by_the_index_with_its_own_name():
    by_id = _load(INDEX)["byId"]
    for p in _picks():
        assert by_id.get(p["id"]) == p["name"], p


def test_the_picks_carry_the_recorded_values():
    got = [(int(p["id"]), p["name"], p["delta_dps"]) for p in _picks()]
    assert got == RECORDED
    assert {p["scorer"] for p in _picks()} == {"dps"}
    # S144-U-595: the producer's key shape (pinned whole in
    # test_ui_mock_active_match_ds_pick_keys.py).
    # S144-U-669: plus the engine family under both names.
    assert all(set(p) == {"id", "name", "delta_dps", "gold", "delta",
                          "scorer", "unique_passive_key", "family"}
               for p in _picks())


@pytest.mark.parametrize("height", [1080, 920])
def test_the_arena_page_draws_the_recorded_picks(height, mock_server, pw_browser):
    # S144-U-669: one tile per engine family - Mortal Reminder shares
    # last_whisper with Lord Dominik's Regards, ranked first, so it is not
    # drawn.
    drawn = [r for r in RECORDED if r[0] in _drawn(RECORDED)]
    ctx, page, errors = _open_active_match(pw_browser, mock_server, "arena")
    try:
        page.set_viewport_size({"width": 1920, "height": height})
        page.wait_for_function(
            "document.querySelectorAll("
            "'#view-active-match .bm-row.bm-live img').length"
            f" >= {len(drawn)}",
            timeout=10_000)
        got = page.evaluate(_ROW)
    finally:
        page.close()
        ctx.close()
    assert got is not None
    assert got["label"] == "Daemon Slayer"
    assert got["over"] <= 0 and got["stripOver"] <= 0, got
    ids = [int(re.search(r"/img/item/(\d+)\.png$", ic["src"]).group(1))
           for ic in got["icons"]]
    assert len(drawn) == len(RECORDED) - 1
    assert ids == [i for i, _, _ in drawn]
    for ic, (_, name, delta) in zip(got["icons"], drawn):
        assert ic["alt"] == name
        assert ic["title"] == f"{name} (+{delta}dps)"
        assert ic["inside"], ic
    assert not errors, errors[:3]


def test_touched_files_are_ascii_and_lf():
    for path in (FIXTURE, Path(__file__)):
        raw = path.read_bytes()
        assert all(b < 0x80 for b in raw), path.name
        assert b"\r" not in raw, path.name
