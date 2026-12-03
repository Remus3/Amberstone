"""
tests/snapshot_panels/test_ui_mock_arena_augment_ids.py.

The Arena Post Game Review mock carries the augment ids an Arena game
reports (session 144, lane uiux, S144-U-558, the augment half of
S144-U-527).

THE DEFECT. web/data/ui_mock/last_match_arena.json (?ui_mock=1&mode=arena
#last-match, queue 1750, map 30, 16.10) gave every roster row four augments
from eight 1000+ ids: 1018, 1062, 1086, 1156, 1162, 1308, 1402, 1408.
  - 1162 and 1408 are in neither cherry_augments.json (DS 16.10.1 nor the
    current 16.22.1, the table /api/dictionary/augments serves), so the
    roster strip (last_match.js _augIconsHtml) drew NO icon for them: nine
    rows showed three icons or two instead of four, 37 of 48.
  - The other six are named, but they are not what an Arena game reports:
    in data/rewind_history.db (read-only) the 2414 recorded map-30
    participant rows name these eight ids 0 times (1018 and 1156 occur once
    each, in queue 2400 ARAM Mayhem rows). 1018 is a second "Courage of the
    Colossus" beside the Arena id 18, and five of the six named ids are
    kPrismatic, against the fixture note's "kBronze / kSilver / kGold +
    occasional kPrismatic".

THE FIX. Values only. S144-U-535 already re-rooted each roster row's
items0-5 on one recorded map-30 participant on the same champion; each of
those twelve rows matches exactly one recorded participant by champion and
all six item slots. Each row's augments are now that same participant's
augments, in pick order. Three of them picked three (Vex 122, Nilah 412,
Blitzcrank 53); their fourth slot takes the augment recorded map-30
participants on the same champion pick most often, named in both
dictionaries and not already in the row, ties to the lower id: Vex 84
Thread the Needle (5 of 22), Nilah 18 Courage of the Colossus (2 of 8, tie
to the lower id), Blitzcrank 103 Bread And Butter (4 of 15). Four
augments per row, the two trailing 0 pads and enriched.arena_augments (the
operator row, Jinx 222) move with it. Every new id is named in both
dictionaries, with an icon, under the same name.
Rejected: keeping three augments on those rows (a duo picks at the same
rounds, so the partner rows' four would disagree) and the most-picked set
per champion for every row (it splits items and augments across different
recorded games).

The database is not in the tree, so the counts above are the record of the
measurement; the pins below assert the dictionary half, the values and the
render (the roster strip and the LOADOUT card, through the real 16.22.1
dictionary shaped as dashboard/routes_dictionary.py _serve_augments shapes
it, icons stubbed offline). Augment ids are public game constants; no game,
match or player id (RM-906).
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURE = ROOT / "web" / "data" / "ui_mock" / "last_match_arena.json"
DICT_MOCK_PATCH = ROOT / "data" / "daemon_slayer" / "16.10.1" / "cherry_augments.json"
DICT_CURRENT = ROOT / "data" / "daemon_slayer" / "16.22.1" / "cherry_augments.json"

# participant_id -> the re-rooted augments (pick order).
WANT = {
    1: [181, 23, 151, 48],
    2: [17, 67, 138, 84],
    3: [1, 71, 82, 84],
    4: [65, 30, 50, 103],
    5: [51, 150, 170, 250],
    6: [76, 180, 98, 21],
    7: [154, 310, 13, 211],
    8: [23, 195, 138, 52],
    9: [79, 87, 28, 41],
    10: [227, 226, 58, 18],
    11: [71, 48, 29, 103],
    12: [57, 26, 310, 94],
}
ME_PID = 5
OLD_IDS = {1018, 1062, 1086, 1156, 1162, 1308, 1402, 1408}

# A 1x1 PNG, so a stubbed augment icon loads offline and keeps its box.
_PNG = ("data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAf"
        "FcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")


def _fixture():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _enriched():
    return _fixture()["match"]["enriched"]


def _dict(path):
    return json.loads(path.read_text(encoding="utf-8"))["augments"]


def _rows():
    return _enriched()["roster"]


def test_premise_fixture_is_the_arena_game_and_both_dictionaries_exist():
    en = _enriched()
    assert en["map_id"] == 30 and en["queue_id"] == 1750, en["queue_id"]
    assert str(en["game_version"]).startswith("16.10."), en["game_version"]
    assert DICT_MOCK_PATCH.is_file() and DICT_CURRENT.is_file()
    # The live patch moved on (16.23.1 at the s180 landing); the 16.22.1 table the
    # fixture is pinned to ships alongside it, so "current" is "at or past 16.22.1".
    live = (ROOT / "data" / "daemon_slayer" / "current.txt").read_text(
        encoding="utf-8").strip()
    assert tuple(int(x) for x in live.split(".")) >= (16, 22, 1), live
    assert sorted(r["participant_id"] for r in _rows()) == sorted(WANT)


def test_every_roster_augment_is_named_with_an_icon_in_both_dictionaries():
    old, cur = _dict(DICT_MOCK_PATCH), _dict(DICT_CURRENT)
    missing = []
    for r in _rows():
        for a in r["augments"]:
            if not a:
                continue
            for label, table in (("16.10.1", old), ("16.22.1", cur)):
                row = table.get(str(a)) or {}
                if not row.get("name") or not row.get("icon"):
                    missing.append((r["participant_id"], a, label))
            if (str(a) in old and str(a) in cur
                    and old[str(a)].get("name") != cur[str(a)].get("name")):
                missing.append((r["participant_id"], a, "renamed"))
    assert not missing, missing


def test_rows_carry_four_distinct_augments_and_two_pads():
    cur = _dict(DICT_CURRENT)
    bad = []
    for r in _rows():
        augs = r["augments"]
        live = [a for a in augs if a]
        names = [cur.get(str(a), {}).get("name") for a in live]
        if len(augs) != 6 or augs[4:] != [0, 0] or len(live) != 4:
            bad.append((r["participant_id"], "shape", augs))
        if len(set(live)) != 4 or len(set(names)) != 4:
            bad.append((r["participant_id"], "repeat", augs))
        if set(live) & OLD_IDS:
            bad.append((r["participant_id"], "old id", augs))
    assert not bad, bad


def test_reroot_values_and_the_operator_loadout_row():
    got = {r["participant_id"]: r["augments"] for r in _rows()}
    assert got == {pid: augs + [0, 0] for pid, augs in WANT.items()}, got
    me = [r for r in _rows() if r["is_me"]]
    assert [r["participant_id"] for r in me] == [ME_PID]
    assert _enriched()["arena_augments"] == WANT[ME_PID] + [0, 0]


def _served_body():
    """The 16.22.1 table shaped as _serve_augments shapes it, icon stubbed."""
    out = {}
    for aid, row in _dict(DICT_CURRENT).items():
        if not isinstance(row, dict):
            continue
        out[str(aid)] = {"name": str(row.get("name") or ""),
                         "rarity": str(row.get("rarity") or ""),
                         "icon_url": _PNG}
    return json.dumps({"patch": "16.22.1", "augments": out})


_READ = """() => {
  const t = document.getElementById('lm-tc-table');
  const rows = [...t.querySelectorAll('.lm-tc-row')].map((li) => ({
    name: (li.querySelector('.lm-tc-name') || {}).textContent || '',
    icons: [...li.querySelectorAll('img.lm-tc-aug')].map((i) => ({
      title: i.getAttribute('title'),
      rarity: i.getAttribute('data-rarity'),
      w: i.getBoundingClientRect().width,
    })),
  }));
  const host = document.getElementById('pgr-loadout-mount');
  const pld = host ? [...host.querySelectorAll('.pld-aug')].map((d) => ({
    title: d.getAttribute('title'),
    rarity: d.getAttribute('data-rarity'),
    name: (d.querySelector('.pld-aug-name') || {}).textContent || '',
  })) : [];
  const first = t.querySelector('.lm-tc-row');
  return {
    aug: t.dataset.aug || '',
    rows,
    pld,
    page: document.documentElement.scrollWidth
      - document.documentElement.clientWidth,
    table: t.scrollWidth - t.clientWidth,
    text: first ? parseFloat(getComputedStyle(first).fontSize) : 0,
    controls: t.querySelectorAll(
      '.lm-tc-augs button, .lm-tc-augs a, .lm-tc-augs [tabindex]').length,
  };
}"""


def _rar(rarity):
    r = str(rarity or "").removeprefix("k")
    return "Event" if r == "EventChoice" else r


@pytest.mark.parametrize("height", [1080, 920])
def test_roster_and_loadout_draw_every_augment_by_name(
        mock_server, pw_browser, height):
    cur = _dict(DICT_CURRENT)
    body = _served_body()
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.route("**/data/ddragon/**", lambda r: r.fulfill(status=404, body=""))
    page.route("https://ddragon.leagueoflegends.com/**",
               lambda r: r.fulfill(status=404, body=""))
    page.route("**/api/dictionary/augments*",
               lambda r: r.fulfill(status=200,
                                   content_type="application/json",
                                   body=body))
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=arena#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(() => { const t = document.getElementById('lm-mode-tag');"
            " return t && t.textContent.trim() !== '-'; })()",
            timeout=10_000)
        page.locator(".lm-tab[data-tab=build]").click()
        page.wait_for_function(
            "document.querySelectorAll('#lm-tc-table img.lm-tc-aug')"
            ".length > 0", timeout=10_000)
        page.wait_for_timeout(500)
        got = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()

    assert not errors, errors[:3]
    assert got["aug"] == "1", got["aug"]
    roster = _rows()
    assert len(got["rows"]) == len(roster), len(got["rows"])
    # Each drawn row is matched to its fixture row by the drawn name.
    by_name = {r["game_name"]: r for r in roster}
    seen = set()
    for row in got["rows"]:
        hit = [n for n in by_name if row["name"].startswith(n)]
        assert len(hit) == 1, (row["name"], hit)
        fx = by_name[hit[0]]
        seen.add(fx["participant_id"])
        live = [a for a in fx["augments"] if a]
        assert len(row["icons"]) == len(live), (row["name"], row["icons"],
                                                live)
        want = [f"{cur[str(a)]['name']} ({_rar(cur[str(a)]['rarity'])})"
                for a in live]
        assert [i["title"] for i in row["icons"]] == want, (row, want)
        assert [i["rarity"] for i in row["icons"]] == [
            _rar(cur[str(a)]["rarity"]).lower() for a in live], row
        assert all(i["w"] > 0 for i in row["icons"]), row
    assert seen == set(WANT), seen
    # The LOADOUT card names the operator's augments.
    me = WANT[ME_PID]
    assert [d["title"] for d in got["pld"]] == [
        cur[str(a)]["name"] for a in me], got["pld"]
    assert [d["name"] for d in got["pld"]] == [
        cur[str(a)]["name"] for a in me], got["pld"]
    # 5-phase audit numbers.
    assert got["page"] <= 0, got["page"]
    assert got["table"] <= 0, got["table"]
    assert got["text"] >= 16, got["text"]
    assert got["controls"] == 0, got["controls"]
