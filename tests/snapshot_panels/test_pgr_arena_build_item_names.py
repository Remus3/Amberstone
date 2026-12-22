"""
tests/snapshot_panels/test_pgr_arena_build_item_names.py
S144-U-535 (s144 uiux): the Arena Post Game Review mock carries recorded
map-30 builds in item0..item5, and every cell of the "YOUR BUILD - GRADED
BY YOUR CAREER" strip names its item, graded or not, in real headless
Chromium.

WHY. The Arena ui_mock fixture (web/data/ui_mock/last_match_arena.json)
carried Summoner's Rift item ids (3094, 6675, 3031 ...) in every player's
build slots. A recorded Arena game never does: in rewind_history.db
(read-only) the map-30 build slots hold 22xxxx (the Arena mirrors of SR
items, 220000 + the SR id) and 44xxxx (Arena-only) ids. So the mock hid
what an Arena review really draws: web/js/panels/pgr_build_wpa.js
_itemCellHtml took an item's name ONLY from its career item-WPA row, and
the career model (core/item_wpa.py load_legendary_ids, map_id 11) never
holds an Arena id, so every cell of a real Arena build strip was an
anonymous icon over "no data" - title "" and alt "" - and the strip could
not say which six items it was grading. The same held for an SR boot or
component with no career row.

Now each player's item0..item5 is the build of a recorded map-30 row on
the same champion (every id legal on map 30 in DDragon; the row whose
gold_earned is closest to the mock player's gold), item6 stays 3348, and
a strip cell names its item from the career row, else from the items
index (web/data/items_index.json, the ITEMS table), on the cell title and
the icon alt. An id neither source knows stays unnamed (no invented
name). The strip re-draws once on rc:items-ready if it drew before the
index landed.

Drive path: /?ui_mock=1&mode=<m>#last-match with the committed fixtures.
No game, match or player id is used.
"""
import json
from pathlib import Path

import pytest

from core.item_wpa import load_legendary_ids
from tests.snapshot_panels.conftest import _WS_STUB

# s172 (tests/test_wait_for_function_sync_predicate_s172.py): wait_for_function
# never awaits a Promise the predicate returns, so the items index module is
# imported once and a SYNC predicate polls its live ITEMS.ready flag.
_ITEMS_IMPORT = """async () => {
  window.__rcItems = (await import('/js/lib/items_index.js')).ITEMS;
}"""
_ITEMS_READY = "() => !!(window.__rcItems && window.__rcItems.ready)"


def _wait_items_ready(page):
    page.evaluate(_ITEMS_IMPORT)
    page.wait_for_function(_ITEMS_READY, timeout=10_000)


_ROOT = Path(__file__).resolve().parents[2]
_MOCK = _ROOT / "web" / "data" / "ui_mock"
_DDRAGON_ITEMS = _ROOT / "data" / "meta" / "ddragon_items.json"
_INDEX = _ROOT / "web" / "data" / "items_index.json"
_WPA = "pgr-build-wpa-mount"
_VIEWPORTS = [(1920, 1080), (1920, 920)]


def _fixture(name="last_match_arena.json"):
    return json.loads((_MOCK / name).read_text(encoding="utf-8"))


def _names():
    return json.loads(_INDEX.read_text(encoding="utf-8"))["byId"]


def _builds():
    en = _fixture()["match"]["enriched"]
    return en, [r["items"][:6] for r in en["roster"]]


def test_premise_every_arena_build_id_is_a_map_30_item():
    items = json.loads(_DDRAGON_ITEMS.read_text(encoding="utf-8"))["data"]
    names = _names()
    en, builds = _builds()
    assert len(builds) == 12
    seen = set()
    for build in builds:
        for iid in build:
            if not iid:
                continue
            seen.add(iid)
            item = items[str(iid)]
            assert item["maps"]["30"] is True, iid
            assert names[str(iid)] == item["name"], iid
    # the recorded id families: the Arena mirrors and the Arena-only items
    assert any(220000 < i < 230000 for i in seen)
    assert any(440000 < i < 450000 for i in seen)
    # no build slot carries an SR-only id any more
    assert not [i for i in seen if items[str(i)]["maps"]["11"]]
    # the operator's build is its own roster row's
    me = [r for r in en["roster"] if r.get("is_me")]
    assert len(me) == 1 and me[0]["items"] == en["items"]


def test_premise_the_career_model_never_grades_an_arena_id():
    legendary = load_legendary_ids(_DDRAGON_ITEMS, map_id=11)
    assert legendary, "the SR legendary set must not be empty"
    en, _ = _builds()
    assert not [i for i in en["items"][:6] if i in legendary]


_READ = """(id) => {
  const host = document.getElementById(id);
  const cells = [...host.querySelectorAll('.pbw-item-row .pbw-item')];
  const card = host.querySelector('.pbw-card');
  const row = host.querySelector('.pbw-item-row');
  return {
    hidden: host.hidden,
    cells: cells.map((c) => {
      const img = c.querySelector('img');
      const m = img ? /[/]img[/]item[/](\\d+)[.]png/.exec(
        img.getAttribute('src') || '') : null;
      const chip = c.querySelector('.pbw-chip');
      return {
        id: m ? Number(m[1]) : null,
        title: c.getAttribute('title'),
        alt: img ? img.getAttribute('alt') : null,
        chip: chip ? chip.textContent.trim() : null,
      };
    }),
    cardOver: card ? card.scrollWidth - card.clientWidth : null,
    rowOver: row ? row.scrollWidth - row.clientWidth : null,
    page: document.documentElement.scrollWidth
      - document.documentElement.clientWidth,
  };
}"""


def _render(mock_server, pw_browser, mode, vw, vh, career="[]"):
    ctx = pw_browser.new_context(viewport={"width": vw, "height": vh})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/item-wpa*", lambda r: r.fulfill(
        status=200, content_type="application/json",
        body='{"ok": true, "items": ' + career + "}"))
    page.route("**/api/skill-wpa*", lambda r: r.fulfill(
        status=200, content_type="application/json",
        body='{"ok": true, "items": []}'))
    page.route("https://ddragon.leagueoflegends.com/**",
               lambda r: r.fulfill(status=404, body=""))
    try:
        page.goto(mock_server.url + f"/?ui_mock=1&mode={mode}#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(id) => { const h = document.getElementById(id);"
            " return h && !h.hidden && !h.hasAttribute('aria-busy')"
            " && !!h.querySelector('.pbw-card'); }",
            arg=_WPA, timeout=10_000)
        page.wait_for_function(
            "() => !!document.querySelector('#view-last-match')", timeout=5_000)
        page.wait_for_timeout(400)
        out = page.evaluate(_READ, _WPA)
    finally:
        page.close()
        ctx.close()
    return out, errors


@pytest.mark.parametrize("vw,vh", _VIEWPORTS)
def test_every_arena_strip_cell_names_its_recorded_item(
        vw, vh, mock_server, pw_browser):
    en, _ = _builds()
    names = _names()
    want = [i for i in en["items"][:6] if i]
    out, errors = _render(mock_server, pw_browser, "arena", vw, vh)
    assert errors == []
    assert out["hidden"] is False
    assert [c["id"] for c in out["cells"]] == want
    for cell in out["cells"]:
        name = names[str(cell["id"])]
        assert cell["title"] == name, cell
        assert cell["alt"] == name, cell
        assert cell["chip"] == "no data", cell
    assert out["cardOver"] == 0
    assert out["rowOver"] == 0
    assert out["page"] == 0


@pytest.mark.parametrize("vw,vh", _VIEWPORTS)
def test_a_career_row_name_still_wins_and_an_ungraded_sr_item_is_named(
        vw, vh, mock_server, pw_browser):
    en = _fixture("last_match_sr.json")["match"]["enriched"]
    names = _names()
    want = [i for i in en["items"][:6] if i]
    graded = want[0]
    career = json.dumps([{"item_id": graded, "name": "Career Name",
                          "wpa": 0.031, "n": 24}])
    out, errors = _render(mock_server, pw_browser, "sr", vw, vh, career)
    assert errors == []
    assert [c["id"] for c in out["cells"]] == want
    first, rest = out["cells"][0], out["cells"][1:]
    assert first["title"] == "Career Name" and first["alt"] == "Career Name"
    assert first["chip"].startswith("+3.1")
    for cell in rest:
        assert cell["title"] == names[str(cell["id"])], cell
        assert cell["alt"] == names[str(cell["id"])], cell
        assert cell["chip"] == "no data", cell
    assert out["page"] == 0


_UNIT = """async () => {
  const w = await import('/js/panels/pgr_build_wpa.js');
  const ix = await import('/js/lib/items_index.js');
  const read = (html) => {
    const d = document.createElement('div');
    d.innerHTML = html;
    const c = d.querySelector('.pbw-item');
    return { title: c.getAttribute('title'),
             alt: c.querySelector('img').getAttribute('alt') };
  };
  const saved = ix.ITEMS.byId;
  ix.ITEMS.byId = Object.assign({}, saved, {
    '990001': 'Quote "and" <tag>',
  });
  const out = {
    unknown: read(w.__test._itemCellHtml(990002, {})),
    escaped: read(w.__test._itemCellHtml(990001, {})),
    blankCareer: read(w.__test._itemCellHtml(223031,
      { 223031: { item_id: 223031, name: '  ', wpa: 0.01, n: 3 } })),
  };
  ix.ITEMS.byId = saved;
  return out;
}"""


def test_the_name_rule_in_page(mock_server, pw_browser):
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=arena#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        _wait_items_ready(page)
        out = page.evaluate(_UNIT)
    finally:
        page.close()
        ctx.close()
    # an id no source knows stays unnamed: nothing is invented
    assert out["unknown"] == {"title": "", "alt": ""}
    # the index name is escaped into both attributes, verbatim when read
    assert out["escaped"] == {"title": 'Quote "and" <tag>',
                              "alt": 'Quote "and" <tag>'}
    # a blank career name falls through to the index name
    assert out["blankCareer"] == {"title": "Infinity Edge",
                                  "alt": "Infinity Edge"}


_LATE = """async (id) => {
  const w = await import('/js/panels/pgr_build_wpa.js');
  const ix = await import('/js/lib/items_index.js');
  const res = await fetch('/data/ui_mock/last_match_arena.json');
  const data = await res.json();
  data.match.enriched.career_item_wpa = [{ item_id: 1, name: 'x',
                                           wpa: 0, n: 1 }];
  const saved = ix.ITEMS.byId;
  ix.ITEMS.byId = {};
  w.renderPgrBuildWpa(data);
  const host = document.getElementById(id);
  const titles = () => [...host.querySelectorAll('.pbw-item')]
    .map((c) => c.getAttribute('title'));
  const before = titles();
  ix.ITEMS.byId = saved;
  document.dispatchEvent(new CustomEvent('rc:items-ready'));
  await new Promise((r) => setTimeout(r, 50));
  return { before, after: titles() };
}"""


def test_the_strip_redraws_when_the_items_index_lands(
        mock_server, pw_browser):
    en, _ = _builds()
    names = _names()
    want = [names[str(i)] for i in en["items"][:6] if i]
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    # The app draws the strip on the same mount from the live routes, and an
    # unanswered route hides it (S144-T-2961), so answer both with no rows.
    for route in ("**/api/item-wpa*", "**/api/skill-wpa*"):
        page.route(f"{route}", lambda r: r.fulfill(  # s201 landing merge: a string glob (RM-1506)
            status=200, content_type="application/json",
            body='{"ok": true, "items": []}'))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=arena#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        _wait_items_ready(page)
        out = page.evaluate(_LATE, _WPA)
    finally:
        page.close()
        ctx.close()
    assert out["before"] == [""] * len(want)
    assert out["after"] == want
