"""
tests/snapshot_panels/test_ui_mock_active_match_ds_pick_keys.py.

The SR, ARAM, ARAM Mayhem and Arena Active Match audit pages carry their
Daemon Slayer picks in the key shape the producer sends (session 144, lane
uiux, S144-U-595, the key-shape half of the S144-U-593 remainder).

THE DEFECT. coach.daemon_slayer_picks in web/data/ui_mock/active_match_sr.json,
active_match_aram.json, active_match_aram_mayhem.json and
active_match_arena.json (read by web/js/panels/active_match.js _amMockLoad
under ?ui_mock=1&mode=<sr|aram|mayhem|arena>#active-match) carried rows
{name, item_id (int), scorer, delta_dps}. The producer is
coach_integration/archetype_dispatch._build_display_rows, stored as
coach.daemon_slayer_picks by coaches/aram_coach.py, arena_coach.py and
brawl_coach.py: {id (str), name, delta_dps, gold, delta, scorer}. Each
fixture's own note says its coach payload mirrors the coaching file, and the
recorded data/aram_coaching_data.json picks carry exactly that producer shape.
Every consumer reads id first and item_id as a fallback (active_match.js
_dsIcon / _bmIsOwned / the build signature, web/js/lib/item_overrides.js
applyItemOverrides / filterSilenced), so the audit pages drew through the
fallback branch the live state never takes, and a reader of gold
(web/js/panels/item_build.js, "<name> . <delta> . <gold>g") read 0.

THE MEASUREMENT (data/ds_calibration.jsonl, read-only; the per-tick log the
coaches write through core.ds_calibration.log_ds_run, which renames id /
name to item_id / item_name, so the log is not the payload shape). Every
recorded gold for a mock pick id equals DDragon gold.total in the current
data/meta/ddragon_items.json: SR 3031 3500, 3046 2650, 3036 3300, 3072
3400, 3094 2650; ARAM 3036 3300, 3031 3500, 3046 2650, 3072 3400, 3085
2650, 3089 3500, 3135 3000, 3137 3000; Arena 223036 / 223094 / 223033 /
223046 2500. Three mock ids have no recorded gold (ARAM 3157, 3165; Arena
223072); their DDragon gold.total (3250, 2850, 2500) is used, the same rule.

THE FIX. Values and keys only in the four fixtures: each pick row is the row
_build_display_rows emits for {item_id, item_name, gold, delta} under the
mock's scorer, i.e. id = the old item_id as a string, gold = DDragon
gold.total, delta = delta_dps (a float, as round() emits it); ids, names,
order, delta values and scorers unchanged. No JS, CSS, token or markup
changed. The Mayhem delta magnitudes (above every recorded ARAM ability
delta) stay FUTURE under S144-U-593. No game, match or player id (RM-906).

S144-U-669. The producer now also forwards the engine's unique_passive_key,
under that name and as ``family`` ("" for none), so each mock pick carries
both, valued from agents/daemon_slayer ITEM_EFFECTS. The Daemon Slayer row
family-dedupes on ``family`` (active_match.js _bmFamilyDedupe, first member
kept), so the Mayhem page draws Void Staff without Cryptbloom (both
void_pen) and the Arena page Lord Dominik's Regards without Mortal Reminder
(both last_whisper); SR and ARAM carry one member per family and draw all
five.
"""
import json
from pathlib import Path

import pytest

from agents.daemon_slayer.effects import ITEM_EFFECTS
from coach_integration.archetype_dispatch import _build_display_rows
from tests.snapshot_panels.test_active_match_view import _open_active_match

ROOT = Path(__file__).resolve().parent.parent.parent
MOCKS = ROOT / "web" / "data" / "ui_mock"
DD_CURRENT = ROOT / "data" / "meta" / "ddragon_items.json"

# url mode -> (fixture, scorer, rendered unit, [(id, name, delta)])
CASES = {
    "sr": ("active_match_sr.json", "dps", "dps", [
        (3031, "Infinity Edge", 142),
        (3046, "Phantom Dancer", 98),
        (3036, "Lord Dominik's Regards", 76),
        (3072, "Bloodthirster", 64),
        (3094, "Rapid Firecannon", 51),
    ]),
    "aram": ("active_match_aram.json", "dps", "dps", [
        (3036, "Lord Dominik's Regards", 124),
        (3031, "Infinity Edge", 87),
        (3046, "Phantom Dancer", 72),
        (3072, "Bloodthirster", 58),
        (3085, "Runaan's Hurricane", 49),
    ]),
    "mayhem": ("active_match_aram_mayhem.json", "ability", "adps", [
        (3089, "Rabadon's Deathcap", 168),
        (3135, "Void Staff", 121),
        (3157, "Zhonya's Hourglass", 74),
        (3137, "Cryptbloom", 66),
        (3165, "Morellonomicon", 52),
    ]),
    "arena": ("active_match_arena.json", "dps", "dps", [
        (223036, "Lord Dominik's Regards", 156),
        (223094, "Rapid Firecannon", 102),
        (223072, "Bloodthirster", 78),
        (223033, "Mortal Reminder", 64),
        (223046, "Phantom Dancer", 56),
    ]),
}

# The gold the calibration log recorded for each mock pick id (the record of
# the measurement above; the log is not in the tree). Absent = no record.
RECORDED_GOLD = {
    3031: 3500, 3046: 2650, 3036: 3300, 3072: 3400, 3094: 2650, 3085: 2650,
    3089: 3500, 3135: 3000, 3137: 3000,
    223036: 2500, 223094: 2500, 223033: 2500, 223046: 2500,
}

_ROW = """() => {
  const row = document.querySelector('#view-active-match .bm-row.bm-live');
  if (!row) return null;
  const rr = row.getBoundingClientRect();
  const de = document.documentElement;
  return {
    label: (row.querySelector('.bm-row-label') || {}).textContent || null,
    over: row.scrollWidth - row.clientWidth,
    pageOver: de.scrollWidth - de.clientWidth,
    ids: [...row.querySelectorAll('[data-radial-item]')]
      .map((n) => n.getAttribute('data-radial-item')),
    imgs: [...row.querySelectorAll('img')].map((i) => {
      const b = i.getBoundingClientRect();
      return {src: i.getAttribute('src'), title: i.title,
              inside: b.left >= rr.left - 0.5 && b.right <= rr.right + 0.5};
    }),
  };
}"""


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _picks(mode):
    return _load(MOCKS / CASES[mode][0])["coach"]["daemon_slayer_picks"]


def _dd_gold(item_id):
    return _load(DD_CURRENT)["data"][str(item_id)]["gold"]["total"]


def _engine_family(item_id):
    eff = ITEM_EFFECTS.get(str(item_id))
    return (eff.unique_passive_key or "") if eff is not None else ""


def _producer_row(item_id, name, delta, scorer):
    return _build_display_rows([{
        "item_id": str(item_id), "item_name": name,
        "gold": _dd_gold(item_id), "delta": float(delta),
        "unique_passive_key": _engine_family(item_id),
    }], scorer)[0]


def _drawn(rows):
    """The ids the Daemon Slayer row draws: one per engine family, the
    first member kept (active_match.js _bmFamilyDedupe), engine order."""
    seen, out = set(), []
    for item_id, _n, _d in rows:
        fam = _engine_family(item_id)
        if fam and fam in seen:
            continue
        if fam:
            seen.add(fam)
        out.append(item_id)
    return out


def test_mayhem_and_arena_rows_carry_one_same_family_pair():
    """The premise of the draw expectations below, measured on the engine."""
    assert [len(_drawn(CASES[m][3])) for m in sorted(CASES)] == [5, 4, 4, 5]
    assert sorted(CASES) == ["aram", "arena", "mayhem", "sr"]


def test_premise_the_recorded_gold_is_ddragon_gold():
    for item_id, gold in RECORDED_GOLD.items():
        assert _dd_gold(item_id) == gold, item_id
    unrecorded = sorted({i for c in CASES.values() for i, _, _ in c[3]}
                        - set(RECORDED_GOLD))
    assert unrecorded == [3157, 3165, 223072]


@pytest.mark.parametrize("mode", sorted(CASES))
def test_every_pick_is_the_row_the_producer_emits(mode):
    _fx, scorer, _unit, rows = CASES[mode]
    picks = _picks(mode)
    want = [_producer_row(i, n, d, scorer) for i, n, d in rows]
    assert picks == want
    # Key ORDER too: the mock reads like the coaching file it mirrors.
    assert [list(p) for p in picks] == [list(w) for w in want]
    for p in picks:
        assert isinstance(p["id"], str) and p["id"].isdigit(), p
        assert isinstance(p["gold"], int) and p["gold"] > 0, p
        assert p["delta"] == p["delta_dps"], p


@pytest.mark.parametrize("height", [1080, 920])
@pytest.mark.parametrize("mode", sorted(CASES))
def test_the_page_draws_each_pick_by_its_id(mode, height, mock_server,
                                            pw_browser):
    ctx, page, errors = _open_active_match(pw_browser, mock_server, mode)
    try:
        page.set_viewport_size({"width": 1920, "height": height})
        want_n = len(_drawn(CASES[mode][3]))
        page.wait_for_function(
            "document.querySelectorAll("
            f"'#view-active-match .bm-row.bm-live img').length >= {want_n}",
            timeout=10_000)
        got = page.evaluate(_ROW)
    finally:
        page.close()
        ctx.close()
    _fx, _scorer, unit, all_rows = CASES[mode]
    drawn = _drawn(all_rows)
    rows = [r for r in all_rows if r[0] in drawn]
    assert got is not None
    assert got["label"] == "Daemon Slayer"
    assert got["over"] <= 0, got
    assert got["pageOver"] <= 0, got
    assert got["ids"] == [str(i) for i, _, _ in rows]
    assert [g["title"] for g in got["imgs"]] == [
        f"{n} (+{d}{unit})" for _, n, d in rows]
    assert all(g["src"].endswith(f"/img/item/{i}.png")
               for g, (i, _, _) in zip(got["imgs"], rows)), got["imgs"]
    assert all(g["inside"] for g in got["imgs"]), got["imgs"]
    assert not errors, errors[:3]


def test_touched_files_are_ascii_and_lf():
    paths = [MOCKS / c[0] for c in CASES.values()] + [Path(__file__)]
    for path in paths:
        raw = path.read_bytes()
        assert all(b < 0x80 for b in raw), path.name
        assert b"\r" not in raw, path.name
