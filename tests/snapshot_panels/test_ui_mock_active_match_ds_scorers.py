"""
tests/snapshot_panels/test_ui_mock_active_match_ds_scorers.py.

The SR, ARAM and ARAM Mayhem Active Match audit pages draw Daemon Slayer
picks under the scorer the producer reports for the mock's champion, and a
pick drawn as a fallback tile names that scorer's unit too (session 144,
lane uiux, S144-U-594, the scorer half of S144-U-593).

THE DEFECT, fixture half. web/data/ui_mock/active_match_sr.json (Jinx) and
active_match_aram.json (Senna) carried scorer "carry" on every
coach.daemon_slayer_picks row, and active_match_aram_mayhem.json (Ziggs)
scorer "mage". Those are ARCHETYPE names (core.archetype_picks
get_archetype_for: Jinx carry, Senna carry, Ziggs mage), not scorers: the
producer (core.daemon_slayer_client.rank_for_primary_archetype, carried
into coach_integration/archetype_dispatch._build_display_rows) emits one of
dps, ehp, hybrid, ability, burst, hps, onhit, and routes carry to "dps" and
mage to "ability". web/js/lib/scorer_units.js maps an unknown scorer to
"dps", so the Mayhem page titled every Ziggs pick "+<N>dps" where the
producer's "ability" reads "+<N>adps".

THE DEFECT, renderer half. web/js/panels/active_match.js _dsIconFallback
(the labelled tile a pick draws when it has no id, or when both DDragon
icon paths 404) titled the tile "<name> (+<N>dps)" whatever the scorer,
while the icon it replaces titles "<name> (+<N><scorerUnit>)": a mage pick
read "adps" as an icon and "dps" as a tile.

THE MEASUREMENT (data/ds_calibration.jsonl, read-only, the per-tick log the
coaches write through core.ds_calibration.log_ds_run). Jinx on SR: 475
ticks, 1695 picks scored "dps" and 680 (older rows) with no scorer, none
other. Senna on ARAM: 243 ticks, 1215 picks, every one "dps". No Ziggs tick
is recorded; recorded ARAM mage ticks (Viktor, Syndra, Vel'Koz, Lux, ...)
score "ability" on every pick. No pick in the log carries "carry" or
"mage".

THE FIX. Values only in the three fixtures: scorer "carry" -> "dps",
"mage" -> "ability"; ids, names, order and delta_dps unchanged (the ids were
already map-legal, S144-U-557). _dsIconFallback takes the unit the icon
uses; the defensive row's tile (no delta) keeps its "dps" default. No CSS,
token or markup changed. The producer key shape (id string, gold, delta)
stays FUTURE: the log records item_id / item_name rows, so which key set a
mock should mirror needs its own ruling. No game, match or player id
(RM-906).
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.test_active_match_view import _open_active_match
from tests.snapshot_panels.test_ui_mock_active_match_ds_pick_keys import _drawn

ROOT = Path(__file__).resolve().parent.parent.parent
MOCKS = ROOT / "web" / "data" / "ui_mock"
JS = ROOT / "web" / "js" / "panels" / "active_match.js"

# url mode -> (fixture, champion, producer scorer, rendered unit, picks)
CASES = {
    "sr": ("active_match_sr.json", "Jinx", "dps", "dps", [
        (3031, "Infinity Edge", 142),
        (3046, "Phantom Dancer", 98),
        (3036, "Lord Dominik's Regards", 76),
        (3072, "Bloodthirster", 64),
        (3094, "Rapid Firecannon", 51),
    ]),
    "aram": ("active_match_aram.json", "Senna", "dps", "dps", [
        (3036, "Lord Dominik's Regards", 124),
        (3031, "Infinity Edge", 87),
        (3046, "Phantom Dancer", 72),
        (3072, "Bloodthirster", 58),
        (3085, "Runaan's Hurricane", 49),
    ]),
    "mayhem": ("active_match_aram_mayhem.json", "Ziggs", "ability", "adps", [
        (3089, "Rabadon's Deathcap", 168),
        (3135, "Void Staff", 121),
        (3157, "Zhonya's Hourglass", 74),
        (3137, "Cryptbloom", 66),
        (3165, "Morellonomicon", 52),
    ]),
}

PRODUCER_SCORERS = {"dps", "ehp", "hybrid", "ability", "burst", "hps", "onhit"}


def _fixture(mode):
    name = CASES[mode][0]
    return json.loads((MOCKS / name).read_text(encoding="utf-8"))


def _picks(mode):
    return _fixture(mode)["coach"]["daemon_slayer_picks"]


@pytest.mark.parametrize("mode", sorted(CASES))
def test_premise_the_mock_plays_the_named_champion(mode):
    d = _fixture(mode)
    assert d["phase"] == "InProgress"
    assert d["coach"]["champion"] == CASES[mode][1]
    assert len(_picks(mode)) == 5


@pytest.mark.parametrize("mode", sorted(CASES))
def test_every_pick_carries_the_producer_scorer(mode):
    scorers = {p["scorer"] for p in _picks(mode)}
    assert scorers <= PRODUCER_SCORERS, scorers
    assert scorers == {CASES[mode][2]}


@pytest.mark.parametrize("mode", sorted(CASES))
def test_ids_names_and_deltas_are_unchanged(mode):
    # S144-U-595: the rows carry the producer's key shape (id as a string,
    # gold, delta); test_ui_mock_active_match_ds_pick_keys.py pins it.
    got = [(int(p["id"]), p["name"], p["delta_dps"]) for p in _picks(mode)]
    assert got == CASES[mode][4]
    # S144-U-669: plus the engine family under both names.
    assert all(set(p) == {"id", "name", "delta_dps", "gold", "delta",
                          "scorer", "unique_passive_key", "family"}
               for p in _picks(mode))


def test_the_scorer_is_the_one_the_archetype_routes_to():
    from core.archetype_picks import get_archetype_for

    route = {"carry": "dps", "mage": "ability"}
    for mode, (_, champ, scorer, _, _) in CASES.items():
        assert route[get_archetype_for(champ)["primary"]] == scorer, mode


_ROW = """() => {
  const row = document.querySelector('#view-active-match .bm-row.bm-live');
  if (!row) return null;
  return {
    label: (row.querySelector('.bm-row-label') || {}).textContent || null,
    over: row.scrollWidth - row.clientWidth,
    titles: [...row.querySelectorAll('img')].map((i) => i.title),
  };
}"""


@pytest.mark.parametrize("mode", sorted(CASES))
def test_the_page_titles_each_pick_in_the_scorer_unit(
        mode, mock_server, pw_browser):
    drawn = _drawn(CASES[mode][4])
    ctx, page, errors = _open_active_match(pw_browser, mock_server, mode)
    try:
        page.set_viewport_size({"width": 1920, "height": 920})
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
    assert got["over"] <= 0, got
    unit = CASES[mode][3]
    # S144-U-669: one tile per engine family (Mayhem drops Cryptbloom).
    assert got["titles"] == [f"{n} (+{d}{unit})"
                             for i, n, d in CASES[mode][4] if i in drawn]
    assert not errors, errors[:3]


_TILES = """async () => {
  const m = await import('/js/panels/active_match.js');
  const out = {};
  const scorers = ['dps', 'ability', 'ehp', 'hps', 'hybrid', 'burst', ''];
  for (const s of scorers) {
    const el = document.createElement('div');
    document.body.appendChild(el);
    const row = { name: 'Void Staff', item_id: 0, delta_dps: 42 };
    if (s) row.scorer = s;
    m._renderAmBuildBody(el, { champion: 'Ziggs', level: 11,
      daemon_slayer_picks: [row] }, { mode: 'aram' }, null, []);
    const live = el.querySelector('.bm-row.bm-live');
    const tile = live && live.querySelector('[title^="Void Staff"]');
    out[s || 'none'] = tile ? tile.title : null;
    el.remove();
  }
  return out;
}"""


def test_a_fallback_tile_names_the_scorer_unit(mock_server, pw_browser):
    ctx, page, errors = _open_active_match(pw_browser, mock_server, "mayhem")
    try:
        got = page.evaluate(_TILES)
    finally:
        page.close()
        ctx.close()
    assert got == {
        "dps": "Void Staff (+42dps)",
        "ability": "Void Staff (+42adps)",
        "ehp": "Void Staff (+42ehp)",
        "hps": "Void Staff (+42hps)",
        "hybrid": "Void Staff (+42%)",
        "burst": "Void Staff (+42burst)",
        "none": "Void Staff (+42dps)",
    }, got
    assert not errors, errors[:3]


def test_touched_files_are_ascii_and_lf():
    paths = [MOCKS / c[0] for c in CASES.values()] + [JS, Path(__file__)]
    for path in paths:
        raw = path.read_bytes()
        assert all(b < 0x80 for b in raw), path.name
        assert b"\r" not in raw, path.name
